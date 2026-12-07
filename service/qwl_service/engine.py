"""The engine: how the service asks QWL to do things. Everything QWL does for the service goes through here.

This version starts the ``qwl`` command line for each request (about 1.5 s each, mostly importing Qiskit) and
reads its ``--json`` answer. A warm, in-process engine can replace it later by offering the same methods.

Every command runs with the service's QWL home as its working directory and as ``QWL_HOME``. That matters:
``qwl run`` keeps its simulations under ``./.qwl``, ``qwl plan`` saves plans under ``QWL_HOME/plans``, and a plan
looks in both places for a simulation of the same document to tell whether it bore out the workload's
``expect:`` section. Its standard input is never a terminal, so QWL never asks a yes/no question: a hardware run
goes ahead only with the approval code of a plan.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import pathlib
import re
import sys

from .config import SECRET_VARIABLES, Config, redact

INPUT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
RUN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}")
# A local simulator: ideal, aer, or one of Qiskit's fake backends, such as FakeManilaV2.
SIMULATOR = re.compile(r"ideal|aer|Fake[A-Za-z0-9]{1,64}")
# A backend by name. 'least_busy' is not accepted: a plan has to name the machine a person approves.
BACKEND = re.compile(r"[a-z][a-z0-9_]{1,63}")
APPROVAL_CODE = re.compile(r"[0-9a-f]{12}")


class EngineError(Exception):
    """QWL could not do what was asked; ``status`` is the HTTP status the service answers with."""

    def __init__(self, message: str, status: int = 422, detail=None):
        super().__init__(redact(message))
        self.status, self.detail = status, redact(detail)


def set_arguments(inputs: dict | None) -> list:
    """``--set NAME=VALUE`` for each input, written the way ``qwl`` reads them. The same inputs always give the
    same arguments, so a plan and the submission it approves see the same document."""
    out = []
    for name, value in sorted((inputs or {}).items()):
        if not isinstance(name, str) or not INPUT_NAME.fullmatch(name):
            raise EngineError(f"'{name}' is not an input name")
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                raise EngineError(f"input '{name}': {value} is not a finite number")
            text = repr(value)
        elif isinstance(value, str):
            if "\x00" in value:
                raise EngineError(f"input '{name}' contains a NUL character")
            text = value
        elif isinstance(value, (list, dict)):
            text = json.dumps(value)
        else:
            raise EngineError(f"input '{name}': a value of type {type(value).__name__} cannot be passed to qwl")
        out += ["--set", f"{name}={text}"]
    return out


def _problem(stderr: str, stdout: str = "") -> str:
    """What went wrong, from what qwl printed: its 'error:' lines, else the end of its output."""
    errors = [line[len("error: "):] for line in stderr.splitlines() if line.startswith("error: ")]
    return "\n".join(errors) or (stderr.strip() or stdout.strip() or "qwl failed and said nothing")[-1500:]


def _json(stdout: str):
    try:
        return json.loads(stdout)
    except ValueError:
        return None


def public(state):
    """A QWL answer as the service returns it: without paths on the server."""
    if isinstance(state, dict):
        return {k: v for k, v in state.items() if k not in ("files", "home")}
    return state


class CliEngine:
    """QWL through its command line."""

    def __init__(self, config: Config):
        self.config = config
        self._simulating = None      # made in the event loop that uses it

    # ------------------------------------------------------------------ plumbing
    def _env(self, account: bool) -> dict:
        env = dict(os.environ, QWL_HOME=str(self.config.home), PYTHONDONTWRITEBYTECODE="1",
                   QWL_SETTLE=str(self.config.settle))
        if not account:              # a simulation cannot reach IBM's account even by mistake
            for name in (*SECRET_VARIABLES, "QISKIT_IBM_CHANNEL", "QISKIT_IBM_URL"):
                env.pop(name, None)
        return env

    async def _qwl(self, *args, timeout: float, account: bool):
        return await self._run(self.config.qwl, *args, timeout=timeout, account=account)

    def _ibm_command(self) -> tuple:
        """QWL's read-only questions to IBM (``python -m qwl.ibm``), with the Python the qwl command runs on."""
        qwl = tuple(self.config.qwl)
        return (*qwl[:-1], "qwl.ibm") if qwl[-2:] == ("-m", "qwl.cli") else (sys.executable, "-m", "qwl.ibm")

    async def _run(self, command, *args, timeout: float, account: bool):
        self.config.home.mkdir(parents=True, exist_ok=True)
        proc = await asyncio.create_subprocess_exec(
            *command, *map(str, args), cwd=self.config.home, env=self._env(account),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.CancelledError:      # nobody wants the answer any more (a question asked alongside)
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            raise
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()          # a run qwl started on its own goes on: it is in a session of its own
            await proc.wait()
            raise EngineError(f"{command[-1]} {args[0]} did not answer within {timeout:.0f} s", status=504) from None
        return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")

    # ------------------------------------------------------------------ simulators: never contact IBM
    async def validate(self, path: pathlib.Path, inputs: dict | None) -> dict:
        rc, out, err = await self._qwl("validate", path, *set_arguments(inputs), "--json",
                                       timeout=self.config.simulate_timeout, account=False)
        found = _json(out)
        if not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=500)
        return found

    def _local_runs(self) -> set:
        return {p.name for p in self.config.home.glob(".qwl/*/runs/*") if p.is_dir()}

    async def simulate(self, path: pathlib.Path, inputs: dict | None, simulator: str, seed: int | None = None) -> dict:
        if not SIMULATOR.fullmatch(simulator or ""):
            raise EngineError(f"'{simulator}' is not a simulator: use ideal, aer, or a fake backend such as FakeManilaV2")
        if self._simulating is None:
            self._simulating = asyncio.Lock()
        # One at a time: 'qwl run' shares a build folder per workload, and the run's ID is found by what is new.
        async with self._simulating:
            before = self._local_runs()
            extra = [] if seed is None else ["--seed", seed]
            rc, out, err = await self._qwl("run", path, "--simulator", simulator, *set_arguments(inputs), *extra,
                                           "--json", "--allow-failed-expect",
                                           timeout=self.config.simulate_timeout, account=False)
            new = sorted(self._local_runs() - before)
            if rc != 0:
                raise EngineError(_problem(err, out), detail={"run_id": new[0] if len(new) == 1 else None})
            if len(new) != 1:
                raise EngineError("the simulation ran, but its run record was not found", status=500)
            return await self.collect(new[0], account=False)

    # ------------------------------------------------------------------ IBM: read only
    async def status(self) -> dict:
        """What 'qwl status' reports: versions, and whether an IBM account is set up, in words. Contacts nobody."""
        rc, out, err = await self._qwl("status", timeout=60, account=True)
        found = _json(out)
        if rc != 0 or not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=500)
        return found

    async def backends(self) -> list:
        rc, out, err = await self._qwl("backends", "--json", timeout=self.config.ibm_timeout, account=True)
        found = _json(out)
        if rc != 0 or not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=502)
        return found["backends"]

    async def backend(self, name: str) -> dict:
        """How one backend stands now: one question to IBM about that machine, as 'qwl plan' asks it
        (python -m qwl.ibm backends --name NAME), rather than the status of every machine. Raises EngineError
        with status 409 when the account cannot use a machine of that name."""
        if not BACKEND.fullmatch(name or "") or name == "least_busy":
            raise EngineError(f"'{name}' is not a backend name")
        rc, out, err = await self._run(self._ibm_command(), "backends", "--name", name,
                                       timeout=self.config.ibm_timeout, account=True)
        lines = out.strip().splitlines()
        found = _json(lines[-1]) if lines else None
        if not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=502)
        if "error" in found:
            if "BackendNotFound" in found["error"] or "No backend matches" in found["error"]:
                raise EngineError(f"{name} is not among the backends this IBM account can use now", status=409)
            raise EngineError(found["error"], status=502)
        rows = found.get("backends") or []
        if len(rows) != 1 or rows[0].get("name") != name:
            raise EngineError(f"IBM's answer about {name} could not be read", status=502)
        return rows[0]

    async def plan(self, path: pathlib.Path, inputs: dict | None, backend: str) -> dict:
        """The plan of a run on ``backend``, with its approval code unless QWL refuses one. Uses no QPU time."""
        rc, out, err = await self._qwl("plan", path, "--backend", backend, *set_arguments(inputs), "--json",
                                       timeout=self.config.ibm_timeout, account=True)
        found = _json(out)
        if not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=502)
        return found

    # ------------------------------------------------------------------ IBM: uses QPU time
    async def submit(self, path: pathlib.Path, inputs: dict | None, backend: str, approval_code: str) -> dict:
        """Submit a run that a person approved. QWL checks the code against the plan it saved, and refuses a
        code that does not cover this exact document, these inputs, this backend and these circuits."""
        if not APPROVAL_CODE.fullmatch(approval_code or ""):
            raise EngineError("an approval code is twelve hexadecimal digits, as the plan gives it", status=403)
        rc, out, err = await self._qwl("submit", path, "--backend", backend, "--approve", approval_code,
                                       *set_arguments(inputs), "--json", "--home", self.config.home,
                                       timeout=self.config.settle + 180, account=True)
        found = _json(out)
        if not isinstance(found, dict) or not found.get("run_id"):
            raise EngineError(_problem(err, out), status=403 if "approv" in err else 422)
        return found

    async def submit_templated(self, path: pathlib.Path, inputs: dict | None, backend: str, template: str,
                               requester: str) -> dict:
        """Submit a run under a template that a person approved at a terminal. QWL checks the template is active,
        that it covers this workload as it is now, this backend and these inputs, hands the run the circuits approved
        with it, and reserves its budget, all before anything reaches IBM."""
        if not APPROVAL_CODE.fullmatch(template or ""):
            raise EngineError("a template's code is twelve hexadecimal digits, as 'qwl template plan' gives it",
                              status=403)
        rc, out, err = await self._qwl("submit", path, "--backend", backend, "--template", template,
                                       "--requester", requester, *set_arguments(inputs), "--json",
                                       "--home", self.config.home, timeout=self.config.settle + 180, account=True)
        found = _json(out)
        if not isinstance(found, dict) or not found.get("run_id"):
            problem = _problem(err, out)
            raise EngineError(problem, status=403 if ("not submitted" in problem or "template" in problem) else 422)
        return found

    async def templates(self) -> list:
        """The templates approved under the service's QWL home, each with its state, budget and the UTC day's use
        so far. Reads local files; contacts nobody."""
        rc, out, err = await self._qwl("template", "list", "--json", timeout=60, account=False)
        found = _json(out)
        if rc != 0 or not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=500)
        listed = []
        for t in found.get("templates") or []:
            shown = await self.template(t["code"])
            listed.append({**t, "workload": shown.get("workload"), "inputs": shown.get("inputs"),
                           "combinations": shown.get("combinations"), "today": shown.get("today")})
        return listed

    async def template(self, code: str) -> dict:
        """One approved template, without its ledger. Reads local files."""
        if not APPROVAL_CODE.fullmatch(code or ""):
            raise EngineError(f"'{code}' is not a template's code", status=404)
        rc, out, err = await self._qwl("template", "show", code, timeout=60, account=False)
        found = _json(out)
        if rc != 0 or not isinstance(found, dict):
            raise EngineError(_problem(err, out), status=404 if "no template" in err else 500)
        workload = pathlib.Path(found.get("workload") or "").name
        return {**{k: v for k, v in found.items() if k not in ("ledger", "template_file", "profiles")},
                "workload": workload[:-len(".qwl.yaml")] if workload.endswith(".qwl.yaml") else workload}

    async def revoke_template(self, code: str, cancel: bool = False) -> dict:
        """Stop a template now: nothing more is submitted under it. With ``cancel``, the jobs of its runs still at
        IBM are cancelled as well (this asks IBM). Revoking is not undone."""
        await self.template(code)
        rc, out, err = await self._qwl("template", "revoke", code, *(["--cancel"] if cancel else []),
                                       timeout=self.config.ibm_timeout if cancel else 60, account=cancel)
        if rc != 0 and "already revoked" not in err:
            raise EngineError(_problem(err, out), status=409 if "revoked" in err else 500)
        return {**await self.template(code), "said": out.strip().splitlines()}

    async def collect(self, run_id: str, account: bool = True) -> dict:
        """Where a run stands. For a run that waits on IBM this asks IBM about its job, fetches the result once
        the job has ended, and carries the run on: the approval code was the gate when it was submitted. Each
        minimize task's steps so far come with it (``minimize.TASK.steps``), read from the run's own record."""
        if not RUN_ID.fullmatch(run_id or ""):
            raise EngineError(f"'{run_id}' is not a run ID", status=404)
        rc, out, err = await self._qwl("collect", run_id, "--json", "--steps", "--home", self.config.home,
                                       timeout=self.config.settle + 180, account=account)
        found = _json(out)
        if not isinstance(found, dict) or "status" not in found:
            raise EngineError(_problem(err, out), status=404 if "no run" in err else 502)
        return found
