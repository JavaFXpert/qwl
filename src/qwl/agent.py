"""What an AI agent can do with a workload: the operations behind the MCP tools.

Every function takes plain data and returns plain data, so the same operations
can be exposed through MCP, called from Python, or driven from a shell.

The one operation that can spend money is :func:`submit`. It runs only when the
person who started the server allowed it, and only for the exact document that
:func:`plan` described (its ``approval_code``), so an agent cannot plan one
workload and submit another.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import time

import yaml

from . import __version__, report, runs, targets
from .loader import QwlError, load
from .validate import analyze

ALLOW_SUBMIT = False        # set by `qwl mcp --allow-submit`
STARTED = datetime.datetime.now().astimezone().isoformat(timespec="seconds")    # when this process started


class ToolError(Exception):
    """A problem the agent can fix or must report; its text is the whole message."""


def home() -> pathlib.Path:
    return pathlib.Path(os.environ.get("QWL_HOME", "~/.qwl/agent")).expanduser()


def card() -> str:
    """The short description of the language, with worked examples."""
    return (pathlib.Path(__file__).parent / "data" / "card.md").read_text(encoding="utf-8")


# ------------------------------------------------------------------ documents
def _source(document, path) -> pathlib.Path:
    if (document is None) == (path is None):
        raise ToolError("give exactly one of 'document' (the workload as YAML text) or 'path' (a file on this machine)")
    if path is not None:
        p = pathlib.Path(path).expanduser()
        if not p.is_file():
            raise ToolError(f"no such file: {p}")
        return p
    name = "draft"
    try:
        parsed = yaml.safe_load(document)
        if isinstance(parsed, dict) and re.fullmatch(r"[a-z0-9][a-z0-9_-]*", str(parsed.get("name", ""))):
            name = parsed["name"]
    except yaml.YAMLError:
        pass                      # the loader reports it properly
    folder = home() / "workloads" / name
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{name}.qwl.yaml"
    p.write_text(document, encoding="utf-8")
    return p


def _analysis(document, path, inputs, backend=None, simulator=None):
    """-> (source path, Analysis); raises QwlError with every problem found."""
    src = _source(document, path)
    a = analyze(load(src, sets=dict(inputs) if inputs else None, backend=backend, simulator=simulator))
    if not a.ok:
        raise QwlError(a.errors)
    return src, a


def _guard(fn):
    """Turn language errors into a result the agent can read, instead of an exception."""
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except QwlError as e:
            return report.from_error(e)
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


# ----------------------------------------------------------------- inspection
@_guard
def validate(document=None, path=None, inputs=None, backend=None, simulator=None) -> dict:
    """Check a workload without running anything."""
    _, a = _analysis(document, path, inputs, backend, simulator)
    return report.describe(a)


# ------------------------------------------------------------------- backends
def account_configured() -> bool:
    """Whether IBM credentials appear to be set up here (checked without contacting IBM or importing Qiskit)."""
    if os.environ.get("QISKIT_IBM_TOKEN"):
        return True
    try:                                    # the client library leaves an empty file behind; that is not an account
        saved = json.loads((pathlib.Path.home() / ".qiskit" / "qiskit-ibm.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(saved, dict) and bool(saved)


def _shape(value):
    """What is wrong with a credential's form, in words that never reveal the credential; None if it looks fine."""
    if not value:
        return "is not set"
    if value != value.strip():
        return "has spaces or a line break at the start or end"
    if value.startswith("$") or (value.startswith("{") and value.endswith("}")):
        return "looks like a placeholder that was never filled in (text such as ${NAME} instead of the value)"
    if value[0] in "\"'{" or value[-1] in "\"'}":
        return "has quotes or braces around it"
    if any(c.isspace() for c in value):
        return "contains spaces"
    return None


def credentials() -> dict:
    """Whether IBM credentials are present where this process runs and look well formed. Never their values."""
    token, instance = os.environ.get("QISKIT_IBM_TOKEN"), os.environ.get("QISKIT_IBM_INSTANCE")
    try:
        saved = json.loads((pathlib.Path.home() / ".qiskit" / "qiskit-ibm.json").read_text())
        saved = len(saved) if isinstance(saved, dict) else 0
    except (OSError, ValueError):
        saved = 0
    token_problem = _shape(token)
    instance_problem = _shape(instance) if instance else None
    out = {"QISKIT_IBM_TOKEN": "set and well formed" if token_problem is None else token_problem,
           "QISKIT_IBM_INSTANCE": ("not set (the client will look the instance up)" if not instance
                                   else "set and well formed" if instance_problem is None else instance_problem),
           "saved_accounts": saved}
    if token:                                  # the IBM client uses the environment before any saved account
        out["source"] = "environment variables"
        out["usable"] = token_problem is None and instance_problem is None
    else:
        out["source"] = "saved account" if saved else "none"
        out["usable"] = bool(saved)
    if not out["usable"]:
        out["what_to_do"] = ("This is fixed by the person, where QWL runs: they set QISKIT_IBM_TOKEN there (a secret on "
                             "the qwl server entry, or a variable of the environment), or save an IBM Quantum account, "
                             "and restart. Do not read, print or repair the key yourself.")
    return out


def _require_credentials():
    """Stop before contacting IBM when the credentials here cannot work, and say why in plain words."""
    found = credentials()
    if found["usable"]:
        return
    if found["source"] == "none":
        raise ToolError("No IBM Quantum account is set up where QWL runs. " + found["what_to_do"])
    problems = [f"{name} {found[name]}" for name in ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE")
                if found[name] not in ("set and well formed", "not set (the client will look the instance up)")]
    raise ToolError("The IBM credentials this server process was started with cannot be used: "
                    + "; ".join(problems) + f". (Server process {os.getpid()}, started {STARTED}.) " + found["what_to_do"])


def _network(error: str) -> bool:
    """Whether an IBM client error reads like a blocked or missing network path and not a bad credential."""
    signs = ("Unable to retrieve instances", "ProxyError", "Tunnel connection failed", "Max retries exceeded",
             "ConnectionError", "Connection refused", "Name or service not known", "timed out")
    return any(sign in error for sign in signs)


def _ask_ibm(arguments, timeout=90) -> list:
    """Run one read-only question in its own process; -> rows, or ToolError with what went wrong."""
    _require_credentials()
    try:
        proc = subprocess.run([sys.executable, "-m", "qwl.ibm", "backends", *arguments], capture_output=True,
                              text=True, timeout=timeout, env=dict(os.environ, PYTHONWARNINGS="ignore"))
        answer = json.loads(proc.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        raise ToolError(f"IBM Quantum did not answer within {timeout} seconds") from None
    except (ValueError, IndexError):
        raise ToolError("could not read IBM Quantum's answer: " + (proc.stderr.strip()[-500:] or "no output")) from None
    if "error" in answer:
        hint = ""
        if "AccountNotFound" in answer["error"]:
            hint = (" No IBM Quantum account is set up where QWL runs. The person sets QISKIT_IBM_TOKEN and "
                    "QISKIT_IBM_INSTANCE there, or saves an account; do not ask for the key in the conversation.")
        elif "No module named" in answer["error"]:
            hint = ' Install the IBM client here: pip install "qiskit-ibm-runtime>=0.52".'
        elif _network(answer["error"]):
            hint = NETWORK_HINT
        raise ToolError(answer["error"] + hint)
    return answer["backends"]


def backends(min_qubits=None) -> dict:
    """The IBM backends this account can use, least busy first. Read-only: nothing is submitted."""
    arguments = ["--min-qubits", str(int(min_qubits))] if min_qubits else []
    return {"backends": _ask_ibm(arguments),
            "note": "Machines that are ready (operational, and status 'active') come first, sorted by jobs waiting. "
                    "A machine that is operational with another status, such as 'maintenance', accepts a job but may "
                    "hold it until that ends. Queue lengths and statuses change from minute to minute."}


def _queue(a) -> dict:
    """How busy the planned backend is right now; never fails the plan."""
    target = a.doc["target"]
    name = target.get("backend")
    if not account_configured():
        return {"checked": False, "reason": "no IBM Quantum account is set up where QWL runs"}
    if not credentials()["usable"]:
        return {"checked": False, "reason": "the IBM credentials here cannot be used; call qwl_status for what is wrong"}
    arguments = ["--name", name] + (["--min-qubits", str(target["min_qubits"])] if "min_qubits" in target else [])
    try:
        found = _ask_ibm(arguments, timeout=60)
    except ToolError as e:
        return {"checked": False, "reason": str(e)[:300]}
    if not found:
        return {"checked": False, "reason": "no operational backend matched"}
    row = found[0]
    out = {"checked": True, "backend": row["name"], "qubits": row["qubits"], "operational": row["operational"],
           "pending_jobs": row["pending_jobs"], "status": row["status"], "ready": row.get("ready")}
    if name == "least_busy":
        out["note"] = "the least busy backend at this moment; the one used is chosen again when the run starts"
    if row["operational"] and not row.get("ready"):
        out["warning"] = (f"{row['name']} is operational but its status is '{row['status']}', not 'active': it "
                          "accepts a job and may hold it until that ends. Tell the person before they approve.")
    return out


@_guard
def plan(document=None, path=None, inputs=None, backend=None, simulator=None) -> dict:
    """What would run, where and in what order, and the approval code a QPU submission needs."""
    _, a = _analysis(document, path, inputs, backend, simulator)
    out = report.describe(a)
    out["plan"] = targets.plan(a)
    if a.access == "cloud":
        out["queue"] = _queue(a)
    if out["uses_qpu"]:
        out["next"] = ("Show this plan to the person and wait for their explicit approval. Only then call "
                       "qwl_submit with the same document, inputs and backend, and this approval_code.")
    return out


@_guard
def draw(document=None, path=None, inputs=None, circuit=None, compiled=False, simulator=None) -> dict:
    """Text drawings of the workload's circuits."""
    from .cli import _missing, _module

    _, a = _analysis(document, path, inputs, None, simulator)
    names = [circuit] if circuit else list(a.circuits)
    for name in names:
        if name not in a.circuits:
            raise ToolError(f"no circuit named '{name}'; circuits are {sorted(a.circuits)}")
    _require(a, _missing)
    mod = _module(a)
    return {"circuits": {name: str((mod._isa(name) if compiled else mod._circuit(name)).draw(output="text", fold=100))
                         for name in names}}


def _require(a, missing):
    lacking = missing(a)
    if lacking:
        raise ToolError("this workload needs packages that are not installed here: " + ", ".join(lacking)
                        + "; install them with: pip install " + " ".join(f'"{m}{a.packages[m]}"' for m in lacking))


# ------------------------------------------------------------------ execution
def _build(a, run_dir):
    from .cli import write

    if a.runtime != "client":
        raise ToolError(f"this workload's runtime is '{a.runtime}': it is compiled with 'qwl compile' and submitted "
                        "to that system, not run from here")
    write(a, run_dir / "build")
    return [sys.executable, str(run_dir / "build" / "workload.py")]


def _env(run_dir):
    return dict(os.environ, QWL_STATE_DIR=str(run_dir / "state"), QWL_RUN_ID=run_dir.name, QWL_QUIET="1",
                QWL_BRIEF_ERRORS="1", PYTHONWARNINGS="ignore")


def _note_run(a, run_dir, **more):
    """Record a run that is not a hardware submission (a simulation, a dry run), so that it is listed with the others."""
    record = {"run_id": run_dir.name, "name": a.doc["name"], "backend": None if a.local else a.doc["target"].get("backend"),
              "target": report.describe(a)["target"]["description"],
              "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), **more}
    (run_dir / "run.json").write_text(json.dumps(record, indent=2))


def _new_run(a) -> pathlib.Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = home() / "runs" / f"{a.doc['name']}-{stamp}-{secrets.token_hex(2)}"
    run_dir.mkdir(parents=True)
    return run_dir


def _slurm(a, timeout, seed=None):
    """A workload for Slurm, on a simulator: its jobs are run by this machine's scheduler or by the stand-in."""
    from . import slurm_run
    from .cli import _missing, write

    _require(a, _missing)
    run_dir = _new_run(a)
    _note_run(a, run_dir, kind="simulation")
    env = _env(run_dir)
    if seed is not None:
        env.update(QWL_SEED=str(seed), QWL_SEED_FROM="--seed")
    try:
        result = slurm_run.run(a, run_dir / "build", run_dir / "state", env, timeout=timeout, write=write)
    except slurm_run.SlurmRunError as e:
        raise ToolError(str(e)[-3000:]) from None
    return run_dir, result


def _foreground(a, extra, timeout):
    from .cli import _missing

    _require(a, _missing)
    run_dir = _new_run(a)
    _note_run(a, run_dir, kind="dry run" if "--dry-run" in extra else "simulation")
    try:
        proc = subprocess.run(_build(a, run_dir) + extra, env=_env(run_dir), capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolError(f"still running after {timeout} seconds; it was stopped. Reduce the problem, "
                        "or raise 'timeout_seconds'") from None
    if proc.returncode != 0:
        raise ToolError((proc.stderr.strip() or proc.stdout.strip() or "the run failed")[-3000:])
    return run_dir, json.loads(proc.stdout)


def _seed_of(run_dir):
    """The seed a run recorded, so that it can be repeated."""
    try:
        return json.loads((run_dir / "state" / "run.json").read_text()).get("seed")
    except (OSError, ValueError):
        return None


@_guard
def simulate(document=None, path=None, inputs=None, simulator=None, timeout_seconds=300, seed=None) -> dict:
    """Run the workload on a local simulator and return its outputs. Never contacts IBM."""
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 32):
        raise ToolError("'seed' is a whole number from 0 to 4294967295")
    src = _source(document, path)
    surface = load(src, sets=dict(inputs) if inputs else None)
    named = (surface.get("target") or {})
    chosen = simulator or (None if "backend" not in named else "ideal")
    _, a = _analysis(None, str(src), inputs, None, chosen)
    if not a.local:
        raise ToolError("simulate runs on a simulator only")
    if a.runtime == "slurm":
        run_dir, ran = _slurm(a, timeout_seconds, seed)
        return {"ok": True, "simulator": report.describe(a)["target"]["description"], "outputs": ran["outputs"],
                "run_id": run_dir.name, "seed": _seed_of(run_dir),
                "slurm": {"scheduler": ran["scheduler"], "jobs": ran["jobs"], "job_files": ran["job_files"]},
                "notes": list(a.warnings), "files": str(run_dir)}
    run_dir, outputs = _foreground(a, [] if seed is None else ["--seed", str(seed)], timeout_seconds)
    return {"ok": True, "simulator": report.describe(a)["target"]["description"], "outputs": outputs,
            "run_id": run_dir.name, "seed": _seed_of(run_dir), "notes": list(a.warnings), "files": str(run_dir)}


@_guard
def dry_run(document=None, path=None, inputs=None, backend=None, timeout_seconds=600) -> dict:
    """Ask IBM to validate and price the workload's quantum jobs without running them (no QPU time is used)."""
    _, a = _analysis(document, path, inputs, backend, None)
    if a.access != "cloud":
        raise ToolError("a dry run prices jobs on an IBM backend: name one with 'backend'")
    if "account" not in a.doc["target"]:        # a workload that names its own account is checked when it runs
        _require_credentials()
    run_dir, usage = _foreground(a, ["--dry-run"], timeout_seconds)
    return {"ok": True, **_machine(a.doc["target"].get("backend"), _events(run_dir / "state")), "usage": usage,
            "approval_code": report.approval_code(a), "files": str(run_dir)}


@_guard
def submit(document=None, path=None, inputs=None, backend=None, approval_code=None) -> dict:
    """Submit the workload to an IBM backend without waiting for it. This is the step that uses QPU time."""
    _, a = _analysis(document, path, inputs, backend, None)
    if a.access != "cloud":
        raise ToolError("submit is for IBM backends; use qwl_simulate for simulators")
    if not ALLOW_SUBMIT:
        raise ToolError("submitting to a QPU is switched off on this server. The person who runs it turns it on by "
                        "starting it with 'qwl mcp --allow-submit'. Tell them; do not look for another way to run it.")
    if approval_code != report.approval_code(a):
        raise ToolError("approval_code does not match this document, inputs and backend. Call qwl_plan with exactly "
                        "what you intend to run, show the person the plan, and submit only after they approve it.")
    return start(a)


def start(a) -> dict:
    """Submit a workload that has been checked and approved; -> where its run stands. Callers do the approving."""
    from .cli import _missing

    if a.access != "cloud":
        raise ToolError("submit is for IBM backends; simulators run at once and need no submitting")
    if "account" not in a.doc["target"]:
        _require_credentials()
    _require(a, _missing)
    run_dir = _new_run(a)
    record = {"run_id": run_dir.name, "name": a.doc["name"], "backend": a.doc["target"].get("backend"),
              "kind": "hardware", "target": report.describe(a)["target"]["description"],
              "approval_code": report.approval_code(a),
              "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "command": _build(a, run_dir)}
    _launch(run_dir, record, ["--detach"])
    _settle(record["pid"])                    # long enough to submit; nobody waits here for the queue
    state = _state(run_dir.name)
    state["ok"] = state["status"] != "failed"
    return state


def _events(state_dir) -> list:
    """What the generated script recorded about itself as it ran."""
    log = pathlib.Path(state_dir) / "events.jsonl"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def _machine(requested, events) -> dict:
    """The backend a run is on. When the workload asked for the least busy one, that is the machine the script chose."""
    chosen = [e["backend"] for e in events if e["event"] == "backend_selected"]
    if not chosen or chosen[-1] == requested:
        return {"backend": requested}
    return {"backend": chosen[-1], "backend_requested": requested}


def _launch(run_dir, record, extra):
    """Start the generated script detached from this process, so it outlives the conversation."""
    with open(run_dir / "stdout.json", "w") as out, open(run_dir / "log.txt", "a") as log:
        proc = subprocess.Popen(record["command"] + extra, env=_env(run_dir), stdout=out, stderr=log,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    record["pid"] = proc.pid
    (run_dir / "run.json").write_text(json.dumps(record, indent=2))


def _alive(pid) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, TypeError):
        return False
    try:                                    # a finished child we have not reaped yet is not running
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


SETTLE = float(os.environ.get("QWL_SETTLE", "90"))    # seconds a tool waits for a step of a run before returning


def _settle(pid, seconds=None):
    """Wait for a step of a run to end, but not for long: a step that keeps working is left to it."""
    deadline = time.monotonic() + (SETTLE if seconds is None else seconds)
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)


def _locate(run_id):
    """-> (the run's folder, where its script kept its state, what was recorded when it was started).

    Runs the tools and ``qwl submit`` start live under QWL's home, with the script's state in ``state``. Runs
    that ``qwl run`` made from the current directory live under ``.qwl/<name>/runs``; there the folder is the state.
    """
    hosted = home() / "runs"
    run_dir = hosted / str(run_id)
    if run_dir.parent == hosted and (run_dir / "run.json").is_file():
        return run_dir, run_dir / "state", json.loads((run_dir / "run.json").read_text())
    local = runs.find_local(run_id)
    if local is not None:
        local = local.resolve()
        return local, local, None
    raise ToolError(f"no run '{run_id}'; call qwl_collect without a run_id to list runs")


def _own(state_dir) -> dict:
    """The record the generated script keeps of its run (run.json in its state directory)."""
    try:
        found = json.loads((pathlib.Path(state_dir) / "run.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _state(run_id) -> dict:
    """Where a run stands, from what it recorded about itself. Reads files only."""
    run_dir, state_dir, record = _locate(run_id)
    own = _own(state_dir)
    local = record is None                  # made by 'qwl run' in this directory, not started by a tool
    record = record or {"name": own.get("workload"), "backend": (own.get("target") or {}).get("backend"),
                        "started": own.get("started"), "pid": own.get("pid")}
    events = _events(state_dir)
    kinds = [e["event"] for e in events]
    starts = [i for i, kind in enumerate(kinds) if kind == "run_started"]
    latest = events[starts[-1]:] if starts else events        # what the most recent step of the run recorded
    jobs = []
    for e in events:                        # one line per job, however many times the run was continued
        job = {"task": e.get("task"), "job_id": e.get("job_id")}
        if e["event"] == "job_submitted" and job not in jobs:
            jobs.append(job)
    done = []
    for e in events:
        if e["event"] == "task_completed" and e["task"] not in done:
            done.append(e["task"])
    target = own.get("target") or {}
    where = record.get("target") or ({"ideal": "ideal simulator", "device": f"device simulator ({target.get('simulator')})"}
                                     .get(target.get("kind")) or (f"IBM backend {target.get('backend')}" if target else None))
    kind = record.get("kind") or ("simulation" if target.get("kind") in ("ideal", "device") else "hardware")
    out = {"run_id": run_id, "name": record.get("name"), **_machine(record.get("backend"), events),
           "kind": kind, "target": where, "started": record.get("started"), "finished": own.get("finished"),
           "seed": own.get("seed"), "inputs": own.get("inputs"), "jobs": jobs, "tasks_completed": done,
           "files": str(run_dir)}
    waiting = [e for e in latest if e["event"] == "run_waiting"]
    resume = (f"Continue it from the directory it was started in with: qwl run <the workload file> --resume {run_id}"
              if local else "Call qwl_collect with resume=true to continue: finished tasks are kept and jobs already "
                            "submitted are fetched by ID, not submitted again.")
    if "run_completed" in kinds and (state_dir / "outputs.json").exists():
        out.update(status="completed", outputs=json.loads((state_dir / "outputs.json").read_text()))
    elif "run_completed" in kinds and (state_dir / "dry-run.json").exists() and kinds[-1] == "run_completed":
        out.update(status="completed", dry_run=json.loads((state_dir / "dry-run.json").read_text()))
    elif _alive(record.get("pid")):
        out.update(status="running")
    elif waiting:
        out.update(status="waiting",
                   waiting_for={k: waiting[-1].get(k) for k in ("task", "job_id", "job_status")},
                   next=(f"The job is in IBM's queue or running. Check it from the directory the run was started in "
                         f"with: qwl run <the workload file> --resume {run_id} --detach") if local else
                        "The job is in IBM's queue or running, and nothing here is waiting on it. Call qwl_collect "
                        "with this run_id again later: each call checks the job and, once it has finished, fetches "
                        "the result and carries on.")
    else:
        log = run_dir / "log.txt"
        tail = log.read_text()[-1500:].strip() if log.exists() else (own.get("error") or "")
        failed = any(e["event"] in ("run_failed", "task_failed") for e in latest)
        out.update(status="failed" if failed else "interrupted", error=tail or None, next=resume if events else None)
    return out


def _continue(run_id):
    """Take a stopped run one step further: collect what has finished, submit what comes next, stop at the next wait."""
    run_dir = home() / "runs" / str(run_id)
    record = json.loads((run_dir / "run.json").read_text())
    record["command"][0] = sys.executable   # the interpreter of today: the one that started the run may be gone
    script = pathlib.Path(record["command"][1])
    knows = script.is_file() and '"--detach"' in script.read_text()     # a run started by an earlier version waits
    _launch(run_dir, record, ["--resume", "--detach"] if knows else ["--resume"])
    _settle(record["pid"])
    return _state(run_id)


def collect(run_id=None, resume=False) -> dict:
    """Progress and results of a run; with no run_id, the recent runs: those the tools started and those
    'qwl run' made in the current directory, simulations and hardware runs alike."""
    if run_id is None:                      # a listing reads the records only: it contacts nobody
        found = list((home() / "runs").glob("*/run.json"))
        for root in runs.local_roots():
            found += list(root.glob("runs/*/run.json"))
        found = sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:30]
        return {"runs": [_state(p.parent.name) for p in found]}
    out = _state(run_id)
    if _locate(run_id)[2] is None:          # a run 'qwl run' made here: it is continued by 'qwl run --resume'
        if resume:
            raise ToolError(out.get("next") or f"run {run_id} has finished; there is nothing to continue")
        return out
    stopped = out["status"] in ("failed", "interrupted")
    if out["status"] == "waiting" or (resume and stopped):
        if not ALLOW_SUBMIT:
            if resume and stopped:
                raise ToolError("resuming may submit the remaining jobs, and submitting is switched off on this server")
            out["note"] = ("not checked: continuing a run may submit its remaining jobs, and submitting is switched "
                           "off on this server")
            return out
        out = _continue(run_id)
        if out["status"] == "running":
            out["note"] = "continuing: finished tasks are kept and submitted jobs are fetched by ID"
    return out


# What IBM's client contacts: the service, sign-in, and the two lookups it uses to find the account's instances.
IBM_HOSTS = ("quantum.cloud.ibm.com", "iam.cloud.ibm.com",
             "api.global-search-tagging.cloud.ibm.com", "globalcatalog.cloud.ibm.com")
NETWORK_HINT = (" This has two common causes. If this machine limits which sites it can reach, IBM's client needs all "
                "of these allowed: " + ", ".join(IBM_HOSTS) + ". Otherwise the key or the instance is wrong. Either "
                "way it is for the person to fix; do not read or repair the key yourself.")


def status(server=True) -> dict:
    """What is installed here and whether it is set up for IBM. Reports no secret values, and contacts nobody."""
    from importlib import metadata

    def version(package):
        try:
            return metadata.version(package)
        except metadata.PackageNotFoundError:
            return None

    packages = {p: version(p) for p in ("qiskit", "qiskit-aer", "qiskit-ibm-runtime", "samplomatic")}
    runs = home() / "runs"
    out = {"qwl": __version__, "language": "0.3"}
    if server:                                  # which process answered, and whether its tools may submit
        out.update(process={"pid": os.getpid(), "started": STARTED}, submit_enabled=ALLOW_SUBMIT)
    else:
        out["hardware_runs"] = ("'qwl run' on an IBM backend needs --approve CODE, the approval code 'qwl plan' "
                                "prints, or a yes typed by a person at a terminal")
    out.update({
        "can_simulate": bool(packages["qiskit"] and packages["qiskit-aer"]),
        "ibm_set_up": bool(packages["qiskit-ibm-runtime"]) and credentials()["usable"],
        "ibm_reachable": "not checked: this report contacts nobody. Listing backends is the first step that does.",
        "ibm_hosts": list(IBM_HOSTS),
        "ibm_account": credentials(),
        "packages": packages,
        "home": str(home()),
        "runs_recorded": len(list(runs.glob("*/run.json"))) if runs.is_dir() else 0})
    return out
