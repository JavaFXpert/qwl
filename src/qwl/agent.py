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
import math
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import time

import yaml

from . import __version__, build, hosts, report, runs, targets
from .loader import QwlError, load
from .validate import analyze

ALLOW_SUBMIT = False        # set by `qwl mcp --allow-submit`
ALLOW_TEMPLATES = False     # set by `qwl mcp --allow-templates`: runs under an approved template, and nothing else
ALLOW_COURSE_CODE = False   # set by `qwl mcp --allow-course-code`: teach a course whose workloads name code
# The managed-workflow stand-in qwl_simulate runs managed workflows on ('qwl mcp --managed-standin DIR'); None:
# a managed workflow is not simulated here.
MANAGED_STANDIN = None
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


def _analysis(document, path, inputs, backend=None, simulator=None, built=False, compiled=False):
    """-> (source path, Analysis); raises QwlError with every problem found. With ``built`` the circuits are
    built as well (in a process of their own), and what that finds counts: a circuit that cannot be built, or
    one that changes from one build to the next."""
    src = _source(document, path)
    a = analyze(load(src, sets=dict(inputs) if inputs else None, backend=backend, simulator=simulator))
    if a.ok and built:
        build.check(a, compiled=compiled)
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
    _, a = _analysis(document, path, inputs, backend, simulator, built=True)
    return described(a)


def described(a) -> dict:
    """What a workload is, as 'validate' answers: with what it says to expect, and whether a simulation bore it out."""
    out = report.describe(a)
    if out["valid"]:
        _expected(a, out)
    return out


def _simulated(a):
    """The record of the latest finished simulator run of this same document (the workload and its inputs,
    whatever the target) that checked expectations; None if there is none here."""
    from .codegen import document_id

    wanted, found = document_id(a), []
    places = list((home() / "runs").glob("*/state/run.json")) + list((home() / "runs").glob("*/managed.json"))
    for root in runs.local_roots():
        places += list(root.glob("runs/*/run.json"))
    for place in places:
        try:
            record = json.loads(place.read_text())
        except (OSError, ValueError):
            continue
        if place.name == "managed.json":    # a managed run: what its job said about itself, when it was collected
            standin = str(record.get("job_id") or "").startswith("standin-")
            record = {**record["run"], "run_id": place.parent.name, **({"standin": True} if standin else {})} \
                if isinstance(record.get("run"), dict) else None
        if isinstance(record, dict) and record.get("document") == wanted and record.get("status") == "completed" \
                and (record.get("target") or {}).get("kind") in ("ideal", "device") and "expectations" in record:
            found.append(record)
    return max(found, key=lambda r: str(r.get("finished") or ""), default=None)


def _expected(a, out, allow=False):
    """Add what the workload says to expect to a description or plan. For hardware: if the latest simulator run
    of this document failed its expectations, no approval code is given, unless that was explicitly allowed."""
    declared = a.doc.get("expect") or []
    if not declared:
        return
    info = out["expectations"] = {"declared": len(declared)}
    last, many = _simulated(a), f"{len(declared)} expectation{'' if len(declared) == 1 else 's'}"
    if last is None:
        info["statement"] = (f"This workload states {many}. No finished simulator run of this same document was "
                             "found here, so it is not known whether a simulation bears them out. Simulate it first.")
    else:
        results = last["expectations"]
        failed = [r for r in results if r["status"] == "failed"]
        skipped = [r for r in results if r["status"] == "not evaluated"]
        info["simulated"] = {"run_id": last.get("run_id"), "finished": last.get("finished"),
                             "target": (last.get("target") or {}).get("simulator"), "passed": not failed,
                             "results": results, **({"standin": True} if last.get("standin") else {})}
        which = (f"The latest simulator run of this document ({last.get('run_id')}, finished {str(last.get('finished'))[:19]}"
                 + (", on the managed-workflow stand-in" if last.get("standin") else "") + ")")
        if not failed:
            info["statement"] = (f"{which} passed {'all ' if not skipped else ''}{len(results) - len(skipped)} of its {many}"
                                 + (f"; {len(skipped)} could not be evaluated" if skipped else "") + ".")
        else:
            info["statement"] = (f"{which} FAILED {len(failed)} of its {many}: "
                                 + "; ".join(report.expectation_line(r) for r in failed) + ".")
            if out.get("uses_qpu") and allow:
                info["statement"] += (" The approval code is given all the same, because that was explicitly asked "
                                      "for (--allow-failed-expect). Make sure the person knows.")
            elif out.get("uses_qpu"):
                out.pop("approval_code", None)
                out["refused"] = ("No approval code is given for this hardware run. " + info["statement"] + " A run "
                                  "that fails on a simulator what the workload itself says to expect is not ready "
                                  "for a quantum computer: fix the workload and simulate it again. If the person "
                                  "decides to run it all the same, plan again with --allow-failed-expect "
                                  "(allow_failed_expect: true for the qwl_plan tool).")
    out["notes"] = list(out.get("notes") or []) + [info["statement"]]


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
    return bool(hosts.network_hint(error))


def _ask_ibm(arguments, timeout=90, question="backends"):
    """Run one read-only question in its own process; -> rows (for 'account': what the account can use), or
    ToolError with what went wrong."""
    _require_credentials()
    try:
        proc = subprocess.run([sys.executable, "-m", "qwl.ibm", question, *arguments], capture_output=True,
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
        elif _network(answer["error"]):         # say which host was not reached, before what IBM's client made of it
            raise ToolError(hosts.network_hint(answer["error"]) + " (IBM's client reported: "
                            + answer["error"][:400] + ")")
        raise ToolError(answer["error"] + hint)
    return answer[question]


def backends(min_qubits=None, details=False) -> dict:
    """The IBM backends this account can use, least busy first, each with its processor (family and revision),
    two-qubit gate, speed and dynamic-circuit support; with ``details``, also the medians of its latest
    calibration. Read-only: nothing is submitted."""
    arguments = (["--min-qubits", str(int(min_qubits))] if min_qubits else []) + (["--details", "1"] if details else [])
    return {"backends": _ask_ibm(arguments, timeout=180 if details else 90),
            "note": "Machines that are ready (operational, and status 'active') come first, sorted by jobs waiting. "
                    "A machine that is operational with another status, such as 'maintenance', accepts a job but may "
                    "hold it until that ends. Queue lengths and statuses change from minute to minute."}


def _queue(a) -> tuple:
    """How busy the planned backend is right now, and what it makes of the built circuits; never fails the plan.

    -> (queue, machine). One question to IBM answers both: ``machine`` says, for each circuit, what the backend's
    Target does not support and how large the circuit is once compiled for it.
    """
    target = a.doc["target"]
    name = target.get("backend")
    no = lambda reason: ({"checked": False, "reason": reason}, {"checked": False, "reason": reason})  # noqa: E731
    if not account_configured():
        return no("no IBM Quantum account is set up where QWL runs")
    if not credentials()["usable"]:
        return no("the IBM credentials here cannot be used; call qwl_status for what is wrong")
    arguments = ["--name", name] + (["--min-qubits", str(target["min_qubits"])] if "min_qubits" in target else [])
    built = build.ensure(a)
    if built["built"]:
        tp = {c: {**(target.get("transpile") or {}), **(a.doc["circuits"][c].get("transpile") or {})} for c in a.circuits}
        if "seed" in target:
            tp = {c: {"seed_transpiler": target["seed"], **options} for c, options in tp.items()}
        spec = pathlib.Path(built["file"]).with_name("machine.json")
        options = {"use_fractional_gates": True} if target.get("use_fractional_gates") else {}
        spec.write_text(json.dumps({"transpile": tp, "backend_options": options}))
        arguments += ["--circuits", built["file"], "--spec", str(spec)]
    try:
        found = _ask_ibm(arguments, timeout=180 if built["built"] else 60)
    except ToolError as e:
        return no(str(e)[:300])
    if not found:
        return no("no operational backend matched")
    row = found[0]
    out = {"checked": True, "backend": row["name"], "qubits": row["qubits"], "operational": row["operational"],
           "pending_jobs": row["pending_jobs"], "status": row["status"], "ready": row.get("ready"),
           **({"processor": row["processor"]} if row.get("processor") else {})}
    if name == "least_busy":
        out["note"] = "the least busy backend at this moment; the one used is chosen again when the run starts"
    if row["operational"] and not row.get("ready"):
        out["warning"] = (f"{row['name']} is operational but its status is '{row['status']}', not 'active': it "
                          "accepts a job and may hold it until that ends. Tell the person before they approve.")
    if "circuits" in row:
        machine = {"checked": True, "backend": row["name"], "circuits": row["circuits"]}
    else:
        machine = {"checked": False, "reason": row.get("circuits_not_checked") or built.get("reason")
                   or "the backend's answer did not include a check of the circuits"}
    return out, machine


def _save_plan(a, code, queue=None):
    """Keep the circuits a plan was made from, under its approval code, so that the run it approves is given
    those circuits and not new ones, and how many jobs were waiting on the backend then (``queue``), which spaces
    the check-backs on the run. Nothing secret is written, and the approval code does not cover the queue."""
    built = build.ensure(a)
    if not built["built"]:
        return None
    folder = home() / "plans" / code
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built["file"], folder / "circuits.pkl")
    manifest = {"approval_code": code, "name": a.doc["name"], "backend": a.doc["target"].get("backend"),
                "made": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "circuits": {n: c["sha256"] for n, c in built["circuits"].items()},
                "file_sha256": built["file_sha256"], "files": report.files_of(a)}
    if (queue or {}).get("checked") and isinstance(queue.get("pending_jobs"), int):
        manifest["pending_jobs"] = queue["pending_jobs"]
    (folder / "plan.json").write_text(json.dumps(manifest, indent=2))
    return folder


MISMATCH = ("does not match this document, inputs and backend, the files the workload names, or the circuits it "
            "builds")


def approved_circuits(a, code, problem=None) -> dict | None:
    """Check an approval code against the workload as it is now; -> the circuits to run, or None where circuits
    cannot be built here. Raises ToolError (``problem`` is its text) when the code does not cover this run.

    The circuits a plan saved under the code are used as they are, after checking that they are the ones the
    code covers. Without a saved plan the circuits are built now, and the code has to cover what was built.
    """
    problem = problem or ("approval_code " + MISMATCH + ". Call qwl_plan with exactly what you intend to run, show "
                          "the person the plan, and submit only after they approve it.")
    folder = home() / "plans" / str(code)
    if re.fullmatch(r"[0-9a-f]{12}", str(code or "")) and (folder / "plan.json").is_file():
        try:
            manifest = json.loads((folder / "plan.json").read_text())
            data = (folder / "circuits.pkl").read_bytes()
        except (OSError, ValueError):
            manifest, data = None, b""
        if manifest is not None:
            if report.approval_code(a, circuits=manifest.get("circuits")) != code:
                raise ToolError(problem)            # the document, an input, the backend or a file has changed since
            import hashlib

            differ = build.verify(folder / "circuits.pkl", manifest["circuits"]) \
                if hashlib.sha256(data).hexdigest() == manifest.get("file_sha256") else ["the saved file"]
            if differ:
                raise ToolError("the circuits saved with this plan are no longer the ones the plan described "
                                f"({', '.join(differ)}). Plan again, and approve the new plan.")
            return {"code": code, "file": str(folder / "circuits.pkl"), "sha256": manifest["file_sha256"],
                    "digests": dict(manifest["circuits"]), "from": f"the plan made {manifest.get('made')}",
                    "pending_jobs": manifest.get("pending_jobs")}
    if code is None or report.approval_code(a) != code:
        raise ToolError(problem)
    if not a.built or not a.built["built"]:
        return None
    return {"code": code, "file": a.built["file"], "sha256": a.built["file_sha256"],
            "digests": {n: c["sha256"] for n, c in a.built["circuits"].items()}, "from": "built for this run"}


def plan_of(a, allow_failed_expect=False) -> dict:
    """What would run, where and in what order, with the circuits as built and, for an IBM backend, what the
    machine makes of them and the approval code. The same answer for the command line and for the tools."""
    build.check(a, compiled=a.access == "device")
    if not a.ok:
        return report.invalid(a.errors)
    out = report.describe(a)
    built = a.built
    if a.access == "cloud":
        out["queue"], out["machine"] = _queue(a)
        refused = []
        for name, found in (out["machine"].get("circuits") or {}).items():
            where = out["machine"]["backend"]
            refused += [{"where": f"circuits.{name}", "message": f"circuit '{name}' {problem}"}
                        for problem in found.get("errors") or []]
            if found.get("compiled") and name in built["circuits"]:
                built["circuits"][name]["compiled"] = found["compiled"]
                built["circuits"][name]["compiled_for"] = where
        if refused:                         # the machine would refuse this: no plan to approve
            return {"valid": False, "errors": refused, "notes": out["notes"], "queue": out["queue"],
                    "machine": out["machine"]}
        out["circuit_details"] = report._details(a)
    if not a.local and not (out.get("machine") or {}).get("checked"):
        why = (out.get("machine") or {}).get("reason") or "this plan does not reach the machine"
        for name, found in built["circuits"].items():
            loops = sorted(op for op in (found.get("operations") or {}) if op in build.CONTROL_FLOW and op != "if_else")
            if loops:
                out["notes"].append(f"circuits.{name}: uses {', '.join(loops)}, which IBM machines generally refuse. "
                                    f"It was not checked against {a.doc['target'].get('backend')} ({why})")
    _expected(a, out, allow=allow_failed_expect)
    if a.runtime == "managed_workflow":
        out["upload"] = targets.upload_of(a)        # what deploying it sends to IBM: said before anything is sent
    out["plan"] = targets.plan(a, notes=out["notes"])
    if "refused" in out:
        out["next"] = out["refused"]
    elif out["uses_qpu"] and a.runtime == "managed_workflow":
        _save_plan(a, out["approval_code"], out.get("queue"))
        out["next"] = ("Show this plan to the person, with what would be uploaded, and wait for their explicit "
                       "approval. Only then is the workflow run: 'qwl deploy' with the same workload, inputs and "
                       "backend and --approve with this approval_code. The tools do not deploy managed workflows.")
    elif out["uses_qpu"] and a.runtime in ("client", "slurm"):
        _save_plan(a, out["approval_code"], out.get("queue"))
        out["next"] = ("Show this plan to the person and wait for their explicit approval. Only then call "
                       "qwl_submit with the same document, inputs and backend, and this approval_code.")
    return out


@_guard
def plan(document=None, path=None, inputs=None, backend=None, simulator=None, allow_failed_expect=False) -> dict:
    """What would run, where and in what order, and the approval code a QPU submission needs."""
    _, a = _analysis(document, path, inputs, backend, simulator)
    return plan_of(a, allow_failed_expect=bool(allow_failed_expect))


_CIRCUITS_NEED = ("qwl", "name", "inputs", "circuits", "target", "requires", "x-source")
NOT_VALID_BUT_DRAWN = ("This document is not valid, so it cannot be run yet: 'errors' says why. Its circuits are sound, "
                       "and they are drawn as they are written.")


def circuits_alone(surface):
    """For a document that is not valid: the analysis of its circuits by themselves, if they are sound, so that
    they can be drawn before the document can be run (it has no task yet, or a task of it is refused). None when
    the circuits are at fault. What a circuit is built from is kept (inputs, the target, what the workload
    requires); the tasks, outputs and expectations are left out, and one task that is never run stands in for
    them, since a document has to have one."""
    if not isinstance(surface, dict) or not isinstance(surface.get("circuits"), dict) or not surface["circuits"]:
        return None
    kept = {key: surface[key] for key in _CIRCUITS_NEED if key in surface}
    kept["tasks"] = {"drawn_not_run": {"launch": ["true"]}}
    a = analyze(kept)
    return a if a.ok else None


def drawable(surface) -> tuple:
    """-> (the analysis to draw from, the problems that keep the document from running or None). Raises QwlError
    when nothing can be drawn: the circuits themselves are at fault."""
    a = analyze(surface)
    if a.ok:
        return a, None
    whole = QwlError(a.errors)
    alone = circuits_alone(surface)
    if alone is None:
        raise whole
    return alone, whole.problems


@_guard
def draw(document=None, path=None, inputs=None, circuit=None, compiled=False, simulator=None, image=None,
         style="bw") -> dict:
    """Drawings of the workload's circuits: text always, and with ``image`` ("svg" or "png") a picture of each,
    saved as a file under the QWL home, whose path is returned for the agent to show the person. ``style``:
    "bw" (black and white, the default) or "color" (Qiskit's colored drawing). A document that is not valid is
    drawn all the same where its circuits are sound: the result then has ``valid: false`` and the errors beside
    the drawings."""
    from .cli import _missing, _module

    if image not in (None, "", "svg", "png"):
        raise ToolError(f"image must be 'svg' or 'png', not {image!r}")
    if style not in PICTURE_STYLES:
        raise ToolError(f"style must be one of {sorted(PICTURE_STYLES)}, not {style!r}")
    src = _source(document, path)
    a, problems = drawable(load(src, sets=dict(inputs) if inputs else None, simulator=simulator))
    names = [circuit] if circuit else list(a.circuits)
    for name in names:
        if name not in a.circuits:
            raise ToolError(f"no circuit named '{name}'; circuits are {sorted(a.circuits)}")
    _require(a, _missing)
    mod = _module(a)
    built = {name: (mod._isa(name) if compiled else mod._circuit(name)) for name in names}
    out = {"circuits": {name: str(qc.draw(output="text", fold=100)) for name, qc in built.items()}}
    if image:
        folder = home() / "drawings"
        try:
            out["images"] = {name: str(save_picture(qc, folder / f"{a.doc['name']}-{name}"
                                                    f"{'-compiled' if compiled else ''}.{image}", style))
                             for name, qc in built.items()}
            out["next"] = ("Show the person each file in 'images' as a picture they see at once: send it displayed "
                           "(rendered in the conversation or a side panel), not as an attachment to open, where this "
                           "client can show files. Give the text drawing in 'circuits' only where it cannot.")
        except ImportError as e:
            out["images_unavailable"] = (f"pictures need matplotlib and pylatexenc, which are not installed here "
                                         f"({e}); install qwl[ibm] to have them. The text drawings are in 'circuits'.")
    if problems:
        out = {**report.invalid(problems), **out, "drawn": NOT_VALID_BUT_DRAWN}
        out["next"] = ((out["next"] + " " if "next" in out else "")
                       + "Tell the person that this document cannot be run yet, and what 'errors' says is missing "
                         "or wrong.")
    return out


PICTURE_STYLES = {"bw": "bw", "color": "iqp"}     # QWL's names -> Qiskit's matplotlib styles


def save_picture(qc, path, style="bw") -> pathlib.Path:
    """Draw a circuit as a picture (Qiskit's matplotlib drawer) and save it as SVG or PNG; -> the file's path.
    ``style``: "bw" (black and white) or "color". Raises ImportError where matplotlib or pylatexenc is missing."""
    import matplotlib

    matplotlib.use("Agg")                     # a machine with no display: draw to files only
    import pylatexenc  # noqa: F401  -- Qiskit's drawer needs it; fail here with a clear ImportError
    from matplotlib import pyplot

    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure = qc.draw(output="mpl", fold=20, style=PICTURE_STYLES[style])
    try:
        figure.savefig(path, format=path.suffix.lstrip("."), bbox_inches="tight", dpi=150)
    finally:
        pyplot.close(figure)
    return path


@_guard
def code(document=None, path=None, inputs=None, backend=None) -> dict:
    """The short Qiskit listing of a workload: the code a person would write to do what it does, for reading (it
    is not what QWL runs). With ``backend``, the listing runs on that IBM machine instead of the document's target."""
    from .listing import Unsupported, listing

    _, a = _analysis(document, path, inputs, backend, None)
    try:
        text = listing(a, inputs)
    except Unsupported as e:
        raise ToolError(f"qwl_code does not cover this workload: {e}. It covers workloads whose tasks sample or "
                        "estimate, with circuits written as ops or OpenQASM.") from None
    return {"language": "python", "code": text,
            "next": "Show the person this code in full as a python code block, in the conversation."}


# ------------------------------------------------------------------ courses
@_guard
def course_now(course=None) -> dict:
    """Where a student is in a course, and the step in hand; without a course, the courses in reach."""
    from . import companion

    companion.ALLOW_CODE = ALLOW_COURSE_CODE
    try:
        return companion.now(course)
    except companion.Refused as e:
        raise ToolError(str(e)) from None


@_guard
def course_step(course=None, begin=False, document=None, choice=None, met=None, answer=None, lesson=None,
                hint=False) -> dict:
    """Report what happened in the step in hand of a course, and be told what follows."""
    from . import companion

    if not course:
        raise ToolError("name the course; qwl_course lists them")
    companion.ALLOW_CODE = ALLOW_COURSE_CODE
    try:
        return companion.step(course, begin=bool(begin), document=document, choice=choice, met=met, answer=answer,
                              lesson=lesson, hint=bool(hint))
    except companion.Refused as e:
        raise ToolError(str(e)) from None


_SHOW_PICTURE = ("Show the person the file in 'image' as a picture they see at once: send it displayed (rendered in "
                 "the conversation or a side panel), not as an attachment to open, where this client can show files.")


@_guard
def plot(kind=None, document=None, path=None, inputs=None, circuit=None, run_id=None, output=None, counts=None,
         backend=None, videos=None, outcome=None, series=None, x=None, x_label=None) -> dict:
    """One of Qiskit's pictures, saved as a PNG file under the QWL home, whose path is returned for the agent to
    show the person. ``kind``: a picture of the ideal state a circuit prepares (bloch, qsphere, city, hinton,
    paulivec); a histogram of counts (a sweep's list of counts: grouped bars, one color per point), from a
    finished run (run_id, output) or given (counts); a sweep, QWL's own picture: the numbers of a finished run's
    sweep against the values swept (run_id, output; for counts, the share of ``outcome``), or of ``series`` given
    (against ``x``), or both, the given ones drawn beside the run's; or a machine's
    gate_map or error_map (backend: an IBM machine, read from IBM, or a fake device such as fake_manila); or
    'videos', up to three recommended videos' thumbnails side by side, numbered, for a numbered list of links."""
    from . import plots

    if kind not in plots.KINDS:
        raise ToolError(f"kind must be one of {list(plots.KINDS)}, not {kind!r}")
    folder = home() / "drawings"
    try:
        if kind in plots.STATE_KINDS:
            out = _plot_state(plots, kind, document, path, inputs, circuit, folder)
        elif kind == "histogram":
            out = _plot_counts(plots, run_id, output, counts, folder)
        elif kind == "sweep":
            out = _plot_sweep(plots, run_id, output, outcome, series, x, x_label, folder)
        elif kind == "videos":
            image = plots.save_videos(videos, folder / f"videos-{secrets.token_hex(3)}.png", folder)
            out = {"image": str(image), "kind": "videos", "videos": len(videos),
                   "then": "Right under the picture, write the numbered list: for each video, its number as in the "
                           "picture, its title as a clickable link to the video, and its description."}
        else:
            out = _plot_machine(plots, kind, backend, folder)
    except plots.PlotError as e:
        raise ToolError(str(e)) from None
    except ImportError as e:
        raise ToolError(f"these pictures need matplotlib and seaborn, which are not installed here ({e}); install "
                        "qwl[ibm] to have them") from None
    out["next"] = _SHOW_PICTURE
    return out


def _plot_state(plots, kind, document, path, inputs, circuit, folder) -> dict:
    from .cli import _missing, _module

    if not (document or path):
        raise ToolError(f"a {plots.STATE_NAMES[kind]} is drawn from a workload's circuit: give the workload "
                        "(document or path) and, if it has more than one circuit, the circuit")
    _, a = _analysis(document, path, inputs, None, None)
    if circuit is None:
        if len(a.circuits) != 1:
            raise ToolError(f"name the circuit to draw; circuits are {sorted(a.circuits)}")
        circuit = next(iter(a.circuits))
    if circuit not in a.circuits:
        raise ToolError(f"no circuit named '{circuit}'; circuits are {sorted(a.circuits)}")
    _require(a, _missing)
    state = plots.ideal_state(_module(a)._circuit(circuit))
    title = f"{a.doc['name']} / {circuit}: ideal state"
    image = plots.save_state(state, kind, folder / f"{a.doc['name']}-{circuit}-{kind}.png", title)
    out = {"image": str(image), "kind": kind, "circuit": circuit, "qubits": state.num_qubits,
           "shows": "the state an ideal, noiseless machine prepares, with the circuit's final measurements left "
                    "out; a run on a real machine samples this state with noise. Say so with the picture."}
    if kind == "bloch":
        entangled = [q for q, length in enumerate(plots.bloch_lengths(state)) if length < 0.99]
        if entangled:
            out["entangled_qubits"] = entangled
            out["shows"] += (f" Qubits {entangled} are entangled with others: a Bloch sphere shows each qubit on "
                             "its own, so theirs have a short arrow, or none when fully entangled. Say so, and "
                             "offer the Q-sphere or the state city, which show the whole state.")
    return out


def _plot_counts(plots, run_id, output, counts, folder) -> dict:
    if counts is None:
        if not run_id:
            raise ToolError("a histogram is drawn from counts: give 'counts', or the run_id of a finished run")
        _, state_dir, _ = _locate(run_id)
        found = pathlib.Path(state_dir) / "outputs.json"
        if not found.is_file():
            raise ToolError(f"run '{run_id}' has no results here yet; call qwl_collect for it first")
        outputs = json.loads(found.read_text())
        counted = [name for name, value in outputs.items() if _is_counts(value)
                   or (isinstance(value, list) and value and all(_is_counts(v) for v in value))]
        if output is None:
            if len(counted) != 1:
                raise ToolError(f"name the output to draw; outputs with counts are {counted}")
            output = counted[0]
        if output not in counted:
            raise ToolError(f"output '{output}' of run '{run_id}' holds no counts; outputs with counts are {counted}")
        counts = outputs[output]
    label = f"{run_id}-{output}" if run_id else f"counts-{secrets.token_hex(2)}"
    image, shown = plots.save_histogram(counts, folder / f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', label)}.png")
    out = {"image": str(image), "kind": "histogram", **shown,
           **({"run_id": run_id, "output": output} if run_id else {})}
    if "kept" in shown:
        out["note"] = (f"the picture shows the 16 most frequent of {shown['outcomes']} outcomes, and the others "
                       "together as one bar, 'rest'; say so")
    return out


def _is_counts(value) -> bool:
    return isinstance(value, dict) and bool(value) and all(isinstance(c, int) for c in value.values())


def _is_numbers(value) -> bool:
    return (isinstance(value, list) and bool(value)
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value))


def _span(start, stop, points=None, step=None, log=False) -> list:
    """The values of a range, as a generated script works them out (codegen's ``_span``): both ends included."""
    if step is not None:
        return [start + step * i for i in range(math.floor((stop - start) / step + 1e-9) + 1)]
    points = int(points)
    if points == 1:
        return [float(start)]
    if log:
        return [start * (stop / start) ** (i / (points - 1)) for i in range(points)]
    return [start + (stop - start) * i / (points - 1) for i in range(points)]


def _swept(run_dir, state_dir, output):
    """What a finished run swept for the task one of its outputs comes from: -> (the parameter's name, its
    values), or (None, why not, in words) where the picture's points can only be numbered. The workload writes
    such an output as one reference to a task's result (``${tasks.scan.counts}``)."""
    from .refs import RefError, whole_ref
    from .validate import _calc

    try:
        surface = json.loads((pathlib.Path(run_dir) / "build" / "workload.json").read_text())
        ref = whole_ref((surface.get("outputs") or {}).get(output))
    except (OSError, ValueError, RefError, AttributeError):
        return None, "the run kept no workload to read its sweep from"
    task = (surface.get("tasks") or {}).get(ref.head) if ref is not None and ref.root == "tasks" else None
    bind = task.get("bind") if isinstance(task, dict) else None
    if not isinstance(bind, dict):
        return None, "the output does not come straight from a task that binds values"
    given = {**{k: v.get("default") for k, v in (surface.get("inputs") or {}).items() if isinstance(v, dict)},
             **(_own(state_dir).get("inputs") or {})}

    def number(v):
        try:
            at = whole_ref(v)
        except RefError:
            return None
        if at is not None:
            v = given.get(at.head) if at.root == "inputs" and len(at.path) == 1 else None
        if isinstance(v, str):
            v = _calc(v)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    swept = {}
    for name, value in bind.items():
        try:
            at = whole_ref(value)
        except RefError:
            return None, f"the values of '{name}' could not be read"
        if at is not None and at.root == "inputs" and len(at.path) == 1 and isinstance(given.get(at.head), list):
            value = given[at.head]
        if isinstance(value, dict):
            ends = {k: number(value[k]) for k in ("from", "to", "points", "step") if k in value}
            if None in ends.values() or "from" not in ends or "to" not in ends:
                return None, f"the range of '{name}' is only known when the workload runs"
            try:
                swept[name] = _span(ends["from"], ends["to"], ends.get("points"), ends.get("step"),
                                    value.get("spacing") == "log")
            except (ValueError, ZeroDivisionError, OverflowError):
                return None, f"the range of '{name}' could not be worked out"
        elif isinstance(value, list):
            if any(isinstance(v, list) for v in value):
                continue                                # a vector of parameters, or a sweep of vectors
            values = [number(v) for v in value]
            if None in values:
                return None, f"the values of '{name}' are only known when the workload runs"
            swept[name] = values
    if len(swept) != 1:
        return None, ("the task binds single values" if not swept else
                      f"the task sweeps {len(swept)} parameters ({', '.join(swept)})")
    return next(iter(swept.items()))


def _plot_sweep(plots, run_id, output, outcome, series, x, x_label, folder) -> dict:
    """A sweep's numbers against the values swept: a finished run's (its outputs that are lists of numbers, or
    the share of one outcome in an output that is a list of counts), series given, or both."""
    if series is not None and not isinstance(series, list):
        raise ToolError("'series' is a list, each entry with a 'name' and its 'values'")
    drawn, out, name, title, note = [], {"kind": "sweep"}, None, None, None
    if run_id:
        run_dir, state_dir, recorded = _locate(run_id)
        found = pathlib.Path(state_dir) / "outputs.json"
        if not found.is_file():
            raise ToolError(f"run '{run_id}' has no results here yet; call qwl_collect for it first")
        outputs = json.loads(found.read_text())
        numeric = [k for k, v in outputs.items() if _is_numbers(v)]
        counted = [k for k, v in outputs.items() if isinstance(v, list) and v and all(_is_counts(c) for c in v)]
        if output is not None:
            if output not in numeric + counted:
                raise ToolError(f"output '{output}' of run '{run_id}' is not a sweep's list of numbers or of counts; "
                                f"the outputs that are: {numeric + counted}")
            chosen = [output]
        elif outcome is None and numeric:
            chosen = [k for k in numeric if len(outputs[k]) == len(outputs[numeric[0]])]
            if len(chosen) != len(numeric):
                raise ToolError(f"name the output to draw; the lists of numbers of run '{run_id}' have different "
                                f"lengths: {numeric}")
        elif len(counted) == 1:
            chosen = counted
        elif counted:
            raise ToolError(f"name the output to draw; outputs with a sweep's counts are {counted}")
        else:
            raise ToolError(f"run '{run_id}' has no output that is a sweep: a list of numbers, or a list of counts")
        y_label = None
        if chosen[0] in counted:
            points = [{k.replace(" ", ""): c for k, c in one.items()} for one in outputs[chosen[0]]]
            seen = sorted(set().union(*points))
            if outcome is None:
                if any(len(k) != 1 for k in seen):
                    raise ToolError("give 'outcome': the outcome whose share of the shots is drawn at each point; "
                                    f"the outcomes that occurred are {seen}")
                outcome = "1"
            outcome = str(outcome).replace(" ", "")
            if not re.fullmatch("[01]+", outcome) or len(outcome) != len(seen[0]):
                raise ToolError(f"'outcome' is one outcome of the run, such as {seen[0]!r}, not {outcome!r}")
            drawn.append({"name": f"share of {outcome}",
                          "values": [one.get(outcome, 0) / (sum(one.values()) or 1) for one in points]})
            y_label = f"share of shots that gave {outcome}"
            out["outcome"] = outcome
        else:
            if outcome is not None:
                raise ToolError(f"'outcome' goes with an output that is counts; '{chosen[0]}' is a list of numbers")
            drawn += [{"name": k, "values": outputs[k]} for k in chosen]
            y_label = chosen[0] if len(chosen) == 1 else None
        if x is None:
            name, values = _swept(run_dir, state_dir, chosen[0])
            if name is None:
                note = (f"the points are numbered from 0, because {values}; give 'x' with the values swept to have "
                        "them on the picture")
            elif len(values) != len(drawn[0]["values"]):
                name, note = None, "the points are numbered from 0: the run has another number of points than its sweep"
            else:
                x = values
        workload = (recorded or {}).get("name") or _own(state_dir).get("workload") or str(run_id)
        target = (recorded or {}).get("target")
        title = f"{workload}: a sweep of {len(drawn[0]['values'])} points" + (f" ({target})" if target else "")
        out.update(run_id=run_id, outputs=chosen)
        if any(not isinstance(one, dict) for one in series or []):
            raise ToolError("each entry of 'series' has a 'name' and its 'values'")
        drawn += [{**one, "beside": True} for one in series or []]
    elif series:
        if outcome is not None or output is not None:
            raise ToolError("'output' and 'outcome' go with a run; with 'series' alone, the numbers are the ones given")
        drawn, y_label = series, None
    else:
        raise ToolError("a sweep is drawn from a finished run (run_id) or from 'series' given, each with a 'name' "
                        "and its 'values'")
    label = f"{run_id}-sweep" + (f"-{output}" if output else "") if run_id else f"sweep-{secrets.token_hex(2)}"
    image, shown = plots.save_sweep(drawn, folder / f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', label)}.png", x=x,
                                    x_name=x_label or name, y_label=y_label, title=title,
                                    shares="outcome" in out)
    out.update(image=str(image), points=len(shown["x"]),
               x={"name": x_label or name, "values": shown["x"], "labels": shown["labels"]}, series=shown["series"])
    if note:
        out["note"] = note
    out["then"] = ("Under the picture, give a table with a row for each value swept: the value as 'x.labels' "
                   "writes it, and each series' number there.")
    return out


def _plot_machine(plots, kind, backend, folder) -> dict:
    if not backend:
        raise ToolError(f"a {kind.replace('_', ' ')} is of a machine: give 'backend', an IBM machine's name or a fake "
                        "device such as fake_manila")
    if backend == "least_busy":
        raise ToolError("name the machine to draw; qwl_backends lists them")
    target = folder / f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', str(backend))}-{kind}.png"
    fake = plots.fake_backend(backend)
    if fake is not None:
        image, source = plots.save_map(fake, kind, target), "a fake device from qiskit-ibm-runtime, offline"
    else:
        image = _ask_ibm(["--name", str(backend), "--kind", kind, "--path", str(target)], timeout=120,
                         question="map")["path"]
        source = "IBM Quantum, read only: nothing was submitted"
    return {"image": str(image), "kind": kind, "backend": str(backend), "source": source}


def _require(a, missing):
    lacking = missing(a)
    if lacking:
        raise ToolError("this workload needs packages that are not installed here: " + ", ".join(lacking)
                        + "; install them with: pip install " + " ".join(f'"{m}{a.packages[m]}"' for m in lacking))


# ------------------------------------------------------------------ execution
def _build(a, run_dir):
    from .cli import write

    if a.runtime == "managed_workflow":
        raise ToolError("this workload is an IBM managed workflow (runtime: managed_workflow). It is not run by this "
                        "tool: the person deploys it with 'qwl deploy', which for a quantum computer needs the "
                        "approval code of its plan, and 'qwl collect' (or qwl_collect) then follows its run. To try "
                        "it on this machine first, without IBM: 'qwl managed-standin DIR', then 'qwl deploy FILE "
                        "--standin DIR'.")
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
              "target": report.where(a),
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
        told = "\n\n" + slurm_run.report(e.result) if getattr(e, "result", None) else ""
        raise ToolError(str(e)[-3000:] + told) from None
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
    return _own(run_dir / "state").get("seed")


def _checked(run_dir) -> dict:
    """What a finished run's expectations came to, to go with its outputs: {} when the workload states none."""
    return _judged(_own(run_dir / "state").get("expectations"))


def _judged(results) -> dict:
    if results is None:
        return {}
    return {"expectations": results, "expectations_passed": not any(r["status"] == "failed" for r in results)}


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
    if a.runtime == "managed_workflow":
        return _simulate_managed(a, timeout_seconds, seed)
    if a.runtime == "slurm":
        run_dir, ran = _slurm(a, timeout_seconds, seed)
        return {"ok": True, "simulator": report.where(a), "outputs": ran["outputs"],
                "run_id": run_dir.name, "seed": _seed_of(run_dir), **_checked(run_dir),
                "slurm": {"scheduler": ran["scheduler"], "jobs": ran["jobs"], "job_files": ran["job_files"],
                          **({"not_tested": ran["not_tested"], "memory_requests": ran["memory_requests"]}
                             if ran.get("not_tested") else {})},
                "notes": list(a.warnings), "files": str(run_dir)}
    run_dir, outputs = _foreground(a, [] if seed is None else ["--seed", str(seed)], timeout_seconds)
    return {"ok": True, "simulator": report.where(a), "outputs": outputs,
            "run_id": run_dir.name, "seed": _seed_of(run_dir), **_checked(run_dir), "notes": list(a.warnings),
            "files": str(run_dir)}


def simulation_standin():
    """The managed-workflow stand-in this server simulates managed workflows on; -> (its folder, its settings)."""
    if not MANAGED_STANDIN:
        raise ToolError("this workload is an IBM managed workflow (runtime: managed_workflow). This server simulates "
                        "one only on the managed-workflow stand-in, and was started without one. The person who "
                        "runs it sets one up with 'qwl managed-standin DIR' and starts the server with 'qwl mcp "
                        "--managed-standin DIR'. Tell them; do not look for another way to run it.")
    root, settings = _standin(MANAGED_STANDIN)
    if settings.get("qpu"):
        raise ToolError(f"the managed-workflow stand-in in {root} was set up with a QPU "
                        f"({', '.join(settings['qpu'])}), so its jobs can reach IBM. A simulation never does: the "
                        "person sets up a stand-in without --qpu for the server.")
    return root, settings


def _simulate_managed(a, timeout_seconds, seed) -> dict:
    """Run a managed workflow on the stand-in, as 'qwl deploy --standin' does, and wait for its result."""
    if seed is not None:
        raise ToolError("a managed workflow takes no 'seed' here: it chooses one and returns it. To repeat a run, put "
                        "the seed it returned in the document (target.seed)")
    root, _ = simulation_standin()
    state = deploy(a, run=True, standin=str(root))
    deadline = time.time() + timeout_seconds
    while state["status"] == "waiting" and time.time() < deadline:
        time.sleep(0.5)
        state = collect(state["run_id"])
    if state["status"] == "waiting":
        _standin_cancel(root, state["waiting_for"]["job_id"])
        raise ToolError(f"still running on the managed-workflow stand-in after {timeout_seconds} seconds; its job was "
                        "cancelled. Reduce the problem, or raise 'timeout_seconds'")
    if state["status"] != "completed":
        raise ToolError("the workflow did not complete on the managed-workflow stand-in: "
                        + str(state.get("error") or state["status"])[-3000:])
    return {"ok": True, "simulator": report.where(a), "outputs": state["outputs"], "run_id": state["run_id"],
            "seed": state.get("seed"), **{k: state[k] for k in ("expectations", "expectations_passed") if k in state},
            "managed_standin": state["standin"],
            "notes": list(a.warnings) + ["Run as a managed workflow on the managed-workflow stand-in, on this machine, "
                                         "not at IBM: see managed_standin.not_tested."],
            "files": state["files"]}


def _standin_cancel(root, job_id):
    """Ask the stand-in to end a job, as its client's cancel does."""
    import signal

    folder = pathlib.Path(root) / "jobs" / job_id
    try:
        (folder / "cancel").write_text("requested\n")
        pid = json.loads((folder / "job.json").read_text()).get("pid")
        if pid:
            os.killpg(pid, signal.SIGTERM)
    except (OSError, ValueError, ProcessLookupError):
        pass


@_guard
def dry_run(document=None, path=None, inputs=None, backend=None, timeout_seconds=600) -> dict:
    """Ask IBM to validate and price the workload's quantum jobs without running them (no QPU time is used)."""
    _, a = _analysis(document, path, inputs, backend, None)
    if a.access != "cloud":
        raise ToolError("a dry run prices jobs on an IBM backend: name one with 'backend'")
    if "account" not in a.doc["target"]:        # a workload that names its own account is checked when it runs
        _require_credentials()
    run_dir, usage = _foreground(a, ["--dry-run"], timeout_seconds)
    out = {"ok": True, **_machine(a.doc["target"].get("backend"), _events(run_dir / "state")), "usage": usage,
           "approval_code": report.approval_code(a), "uses_qpu": True, "files": str(run_dir)}
    _expected(a, out)                       # a dry run does not hand out a code that a plan would refuse
    out.pop("uses_qpu")
    return out


@_guard
def submit(document=None, path=None, inputs=None, backend=None, approval_code=None, template=None,
           requester=None) -> dict:
    """Submit the workload to an IBM backend without waiting for it. This is the step that uses QPU time. It takes
    the approval code of a plan the person saw, or the code of a template a person approved (``template``)."""
    if (approval_code is None) == (template is None):
        raise ToolError("give exactly one of 'approval_code' (from qwl_plan, approved by the person) or 'template' "
                        "(an approved template, from qwl_templates)")
    if template is not None:
        return _submit_templated(document, path, inputs, backend, str(template), requester)
    if requester is not None:
        raise ToolError("'requester' is recorded with runs under a template only")
    _, a = _analysis(document, path, inputs, backend, None)
    if a.access != "cloud":
        raise ToolError("submit is for IBM backends; use qwl_simulate for simulators")
    if not ALLOW_SUBMIT:
        raise ToolError("submitting to a QPU is switched off on this server. The person who runs it turns it on by "
                        "starting it with 'qwl mcp --allow-submit'. Tell them; do not look for another way to run it.")
    return start(a, approved_circuits(a, approval_code), approval_code)


def _submit_templated(document, path, inputs, backend, code, requester) -> dict:
    """A run under an approved template: the template is the approval, and every one of its checks is made."""
    from . import templates

    if not ALLOW_TEMPLATES:
        raise ToolError("runs under a template are switched off on this server. The person who runs it turns them on "
                        "by starting it with 'qwl mcp --allow-templates'. Tell them; do not look for another way to "
                        "run it.")
    if requester is not None and (not isinstance(requester, str) or len(requester) > 200):
        raise ToolError("'requester' is a short text (at most 200 characters) saying who asked for the run")
    given = dict(inputs or {})
    if document is None and path is None:       # the template's own workload, with its profiles
        a = templates.workload_of(code, given, backend)
    else:
        _, a = _analysis(document, path, given, backend, None)
    if a.access != "cloud":
        raise ToolError("a template is for runs on an IBM backend: name one of the template's with 'backend'")
    try:
        return templates.submit(code, a, given, start, requester=requester)
    except templates.Refused as exc:
        raise ToolError(str(exc)) from None


def templates_listed() -> dict:
    """The approved templates, for an agent: what each lets a run set, where, and how much of today's budget is
    left. Reads files only; approves, changes and submits nothing."""
    from . import templates

    out = []
    for item in templates.listed():
        folder, record = templates.find(item["code"])
        today, budget = templates.spent(folder), record["budget"]
        left = {"seconds": max(0, budget["per_day_seconds"] - today["seconds"])}
        if budget.get("per_day_runs"):
            left["runs"] = max(0, budget["per_day_runs"] - today["runs"])
        out.append({"code": record["code"], "name": record["name"], "state": item["state"],
                    "workload": record["workload"], "profiles": record["profiles"], "inputs": record["inputs"],
                    "fixed": record["fixed"], "backends": record["backends"], "budget": budget,
                    "expires": record["expires"], "today": today, "left_today": left})
    return {"enabled": ALLOW_TEMPLATES, "templates": out}


def start(a, circuits=None, code=None, template=None) -> dict:
    """Submit a workload that has been checked and approved; -> where its run stands. Callers do the approving:
    ``circuits`` is what ``approved_circuits`` gave for the approval ``code``, and those circuits are the ones sent."""
    from .cli import _missing

    if a.access != "cloud":
        raise ToolError("submit is for IBM backends; simulators run at once and need no submitting")
    if "account" not in a.doc["target"]:
        _require_credentials()
    _require(a, _missing)
    run_dir = _new_run(a)
    record = {"run_id": run_dir.name, "name": a.doc["name"], "backend": a.doc["target"].get("backend"),
              "kind": "hardware", "target": report.where(a),
              "approval_code": code if code is not None else report.approval_code(a),
              "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "mode": a.doc["target"].get("mode", "job"), "command": _build(a, run_dir)}
    if template:                              # a run under an approval template: which, and what it reserved
        record["template"] = template
    if isinstance((circuits or {}).get("pending_jobs"), int):   # jobs waiting on the backend when it was planned
        record["pending_jobs_at_plan"] = circuits["pending_jobs"]
    if circuits and circuits.get("file"):     # the circuits of the approved plan travel with the run
        kept = run_dir / "build" / "circuits.pkl"
        shutil.copyfile(circuits["file"], kept)
        record["circuits"] = {"file": str(kept), "sha256": circuits["sha256"], "from": circuits["from"]}
    _launch(run_dir, record, [] if _holds(record) else ["--detach"])
    _settle(record["pid"])                    # long enough to submit; nobody waits here for the queue
    state = _state(run_dir.name, just_submitted=True)
    state["ok"] = state["status"] != "failed"
    return state


DEPLOY_TIMEOUT = float(os.environ.get("QWL_DEPLOY_TIMEOUT", "900"))   # seconds an upload, or a look at a job, may take


def _standin(directory):
    """A managed-workflow stand-in that 'qwl managed-standin' set up; -> (its folder, its settings)."""
    root = pathlib.Path(directory).expanduser().resolve()
    try:
        settings = json.loads((root / "standin.json").read_text())
    except (OSError, ValueError):
        raise ToolError(f"{root} is not a managed-workflow stand-in: set one up with 'qwl managed-standin "
                        f"{directory}'") from None
    return root, settings


def deploy(a, approval=None, run=True, standin=None) -> dict:
    """Upload a workload as an IBM managed workflow and, unless ``run`` is False, start it; -> where its run
    stands. Callers do the approving: ``approval`` ({"code", "digests"}) is what ``approved_circuits`` gave for
    the plan's code, and a workflow whose quantum tasks use QPU time is not run without it.

    It returns as soon as the job exists: the run's ID and the job's ID are on record, and ``collect`` asks
    IBM where the job stands and downloads the result once it is there.

    ``standin``: the folder of a managed-workflow stand-in ('qwl managed-standin'), which the workflow goes to
    instead of IBM. The approval code is needed all the same.
    """
    from .cli import _missing, write

    if a.runtime != "managed_workflow":
        raise ToolError("deploy is for workloads with runtime: {type: managed_workflow}")
    target = a.doc["target"]
    qpu = a.access == "cloud" and not target.get("dry_run")
    if run and qpu and not (approval or {}).get("code"):
        raise ToolError("running this workflow uses QPU time, so it needs the approval code of its plan")
    root = None
    if standin:
        root, settings = _standin(standin)
        if qpu and target.get("backend") not in (settings.get("qpu") or []):
            raise ToolError(f"the managed-workflow stand-in in {root} was not set up with {target.get('backend')}, so "
                            "a job there cannot use it. Simulate the workflow there (name no backend), or set the "
                            f"stand-in up with 'qwl managed-standin {standin} --qpu {target.get('backend')}'.")
    if "account" not in target and (root is None or qpu):
        _require_credentials()
    _require(a, _missing)
    run_dir = _new_run(a)
    build_dir = run_dir / "build"
    write(a, build_dir, approval=approval if qpu else None)
    record = {"run_id": run_dir.name, "name": a.doc["name"], "kind": "managed workflow",
              "backend": target.get("backend") if qpu else None, "target": report.where(a),
              "title": (a.doc.get("runtime") or {}).get("title", a.doc["name"]),
              "approval_code": (approval or {}).get("code") if qpu else None, "run": bool(run),
              "tasks": list(a.order), **({"standin": str(root)} if root else {}),
              "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    (run_dir / "run.json").write_text(json.dumps(record, indent=2))
    _managed_step(run_dir, ["--no-wait" if run else "--no-run"])
    return _state(run_dir.name, just_submitted=bool(run))


def _managed_step(run_dir, arguments):
    """Run the generated deploy.py for one step of a managed run (upload and start, or a look at its job). What
    it does goes on record in managed.json as it happens, and what it says into the run's log."""
    command = [sys.executable, str(run_dir / "build" / "deploy.py"), "--record", str(run_dir / "managed.json"), *arguments]
    env = dict(os.environ)
    try:
        standin = json.loads((run_dir / "run.json").read_text()).get("standin")
    except (OSError, ValueError):
        standin = None
    if standin:             # the stand-in's qiskit_ibm_catalog first: deploy.py, unchanged, meets it instead of IBM
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(pathlib.Path(standin) / "lib"), env.get("PYTHONPATH")]))
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=DEPLOY_TIMEOUT,   # warnings stay in the log
                              env=env, stdin=subprocess.DEVNULL)
        said = proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        said = f"deploy.py {' '.join(arguments)} was stopped after {DEPLOY_TIMEOUT:.0f} seconds\n"
    with open(run_dir / "log.txt", "a") as log:
        log.write(said)


LONG_QUEUE = 20       # more jobs than this waiting when a run was planned: a queued job is checked less often


def _check_back(job_status, pending) -> str:
    """When to look again: in 1 minute, so that a finished job is reported about a minute after it ends; in 10
    while the job is still queued behind a long queue (more than LONG_QUEUE jobs waiting when it was planned).
    IBM's client gives no place in the queue and no start time, so the plan's queue length is the only measure."""
    queued = str(job_status or "").split(":")[0].strip().upper() in ("QUEUED", "INITIALIZING", "SUBMITTED", "")
    if queued and isinstance(pending, int) and pending > LONG_QUEUE:
        return (f"in 10 minutes: it is still queued, and {pending} jobs were waiting on the machine when it was "
                f"planned. Once it is running, check every minute")
    return "in 1 minute"


def _waiting_next(started, just_submitted, where="the job is in IBM's queue", tool="qwl_collect", job_status=None,
                  pending=None) -> str:
    """What to do about a run that is waiting on a job: worded for the call that just submitted it, or for a check.
    A check says how long the run has waited; both say when to look again (``_check_back``)."""
    when = _check_back(job_status, pending)
    if just_submitted:
        return (f"Submitted; {where}. Check it once now with {tool}. If it is still waiting and you can schedule "
                f"check-backs in this conversation, schedule the next one {when}, and tell the person how to "
                f"cancel; otherwise tell them when to ask. Never resubmit a waiting job.")
    since = ""
    try:
        began = datetime.datetime.fromisoformat(str(started))
        if began.tzinfo is None:
            began = began.astimezone()
        minutes = max(0, int((datetime.datetime.now().astimezone() - began).total_seconds() // 60))
        since = f" (submitted {minutes} minute{'' if minutes == 1 else 's'} ago)"
    except (TypeError, ValueError):
        pass                                # no start time on record: say nothing about how long
    return (f"Still waiting{since}. Do not call {tool} again in this turn. If you can schedule check-backs, schedule "
            f"the next one {when}. Otherwise tell the person when to ask. Never resubmit a waiting job.")


def _managed_state(run_id, run_dir, record, just_submitted=False) -> dict:
    """Where a managed workflow run stands, from what deploy.py put on record. Reads files only."""
    try:
        told = json.loads((run_dir / "managed.json").read_text())
    except (OSError, ValueError):
        told = {}
    job_id, job_status = told.get("job_id"), str(told.get("job_status") or "")
    out = {"run_id": run_id, "name": record.get("name"), "backend": record.get("backend"), "kind": "managed workflow",
           "target": record.get("target"), "started": record.get("started"), "title": record.get("title"),
           "uploaded": told.get("uploaded"), "jobs": [{"task": "(workflow)", "job_id": job_id}] if job_id else [],
           "tasks_completed": [], "files": str(run_dir)}
    if record.get("backend"):               # its jobs are submitted at IBM: no job_usage events come back here
        out["usage_not_reported"] = ("QWL does not fetch the QPU usage of a managed workflow: its jobs are submitted "
                                     "at IBM, not from here.")
    log = run_dir / "log.txt"
    tail = log.read_text()[-1500:].strip() if log.exists() else ""
    if "result" in told:
        # The tasks report their progress at IBM, not here; a workflow that completed has run every one of them.
        out.update(status="completed", outputs=told["result"], tasks_completed=list(record.get("tasks") or []))
        facts = told.get("run") if isinstance(told.get("run"), dict) else {}
        if "seed" in facts:
            out["seed"] = facts["seed"]
        out.update(_judged(facts.get("expectations")))
    elif job_id and job_status.split(":")[0].strip().upper() in ("ERROR", "FAILED", "CANCELED", "CANCELLED"):
        out.update(status="failed", error=told.get("error") or tail or None)
    elif job_id:
        out.update(status="waiting", waiting_for={"task": "(workflow)", "job_id": job_id,
                                                  "job_status": job_status or "submitted"},
                   next=_waiting_next(record.get("started"), just_submitted, "the workflow's job is at IBM",
                                      "qwl_collect (qwl collect)", job_status=job_status))
        if told.get("error"):                # the last look did not get the result: it is still there to fetch
            out["error"] = told["error"]
    elif told.get("uploaded") and not record.get("run", True):
        out.update(status="uploaded", next="The workflow is uploaded and was not run, as asked.")
    else:
        out.update(status="failed", error=told.get("error") or tail or "nothing was uploaded")
    if record.get("standin") or str(job_id or "").startswith("standin-"):
        out["standin"] = _standin_report(record.get("standin"), job_id)
        if out.get("usage_not_reported"):   # its QPU jobs were submitted from here, by the stand-in's job
            out["usage_not_reported"] = ("QWL does not fetch the QPU usage of a managed workflow's jobs. On the "
                                         "stand-in they were submitted from this machine; IBM has the usage of each, "
                                         "by its ID (standin.qpu_jobs).")
        if out.get("status") == "waiting":
            out["next"] = _waiting_next(record.get("started"), just_submitted,
                                        "the workflow's job is on the managed-workflow stand-in, on this machine",
                                        "qwl_collect (qwl collect)")
    return out


def _standin_report(directory, job_id) -> dict:
    """What a run on the managed-workflow stand-in has and has not shown, and what its job used."""
    from . import managed_standin

    told = {"directory": directory, "note": "Run on this machine by the managed-workflow stand-in, not at IBM.",
            "not_tested": list(managed_standin.NOT_TESTED)}
    if directory and job_id:
        try:
            usage = json.loads((pathlib.Path(directory) / "jobs" / job_id / "usage.json").read_text())
        except (OSError, ValueError):
            usage = None
        if usage:
            told["usage"] = {k: usage.get(k) for k in ("cpu_seconds", "wall_seconds", "peak_memory_bytes",
                                                        "average_cpus", "requested", "notes")}
            told["not_tested"] = usage.get("not_tested") or told["not_tested"]
        events = _events(pathlib.Path(directory) / "jobs" / job_id / "state")
        chosen = [e["backend"] for e in events if e["event"] == "backend_selected"]
        submitted = [{"task": e.get("task"), "job_id": e.get("job_id"), "backend": chosen[-1] if chosen else None}
                     for e in events if e["event"] == "job_submitted"]
        if submitted:                       # the QPU jobs the workflow's job submitted, from this machine
            told["qpu_jobs"] = submitted
    return told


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
    env = _env(run_dir)
    if record.get("circuits"):                # also when the run is continued: the same circuits, checked again
        env.update(QWL_CIRCUITS=record["circuits"]["file"], QWL_CIRCUITS_SHA256=record["circuits"]["sha256"])
    with open(run_dir / "stdout.json", "w") as out, open(run_dir / "log.txt", "a") as log:
        proc = subprocess.Popen(record["command"] + extra, env=env, stdout=out, stderr=log,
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


def _loops(state_dir) -> dict:
    """How far each minimize of a run has got, from the evaluations it recorded as they completed: how many,
    the best value so far, and on a quantum computer the IDs of the jobs."""
    out = {}
    for path in sorted(pathlib.Path(state_dir).glob("*.evals.jsonl")):
        values, jobs = [], []
        for line in path.read_text().splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue                    # a line cut short when the run was interrupted
            if "value" in record:
                values.append(record["value"])
            if record.get("job_id") and record["job_id"] not in jobs:
                jobs.append(record["job_id"])
        out[path.name[:-len(".evals.jsonl")]] = {"evaluations": len(values),
                                                 "best_value": min(values) if values else None, "job_ids": jobs}
    return out


STEP_FIELDS = ("index", "iteration", "x", "value", "std_error", "job_id")


def steps(run_id) -> dict:
    """Each evaluation a run's minimize tasks recorded, in the order they completed: its number, the parameter
    values, the value, its standard error and, on a quantum computer, the job's ID. Reads files only.
    -> {task: [step, ...]}; a run with no minimize task (or a managed workflow, whose steps stay at IBM) has none."""
    found = {}
    for path in sorted(pathlib.Path(_locate(run_id)[1]).glob("*.evals.jsonl")):
        listed = []
        for line in path.read_text().splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue                    # a line cut short when the run was interrupted
            if isinstance(record, dict) and "value" in record:  # a job submitted but not yet answered is in 'jobs'
                listed.append({k: record[k] for k in STEP_FIELDS if record.get(k) is not None})
        found[path.name[:-len(".evals.jsonl")]] = listed
    return found


def _state(run_id, just_submitted=False) -> dict:
    """Where a run stands, from what it recorded about itself. Reads files only. ``just_submitted``: the caller
    has just submitted the run (qwl_submit, deploy), which changes what ``next`` says about a waiting job."""
    run_dir, state_dir, record = _locate(run_id)
    if (record or {}).get("kind") == "managed workflow":
        return _managed_state(run_id, run_dir, record, just_submitted)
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
    if _loops(state_dir):
        out["minimize"] = _loops(state_dir)
    charged = _charged(events, jobs, record.get("mode"))
    if charged:
        out["usage"] = charged
    waiting = [e for e in latest if e["event"] == "run_waiting"]
    resume = (f"Continue it from the directory it was started in with: qwl run <the workload file> --resume {run_id}"
              if local else "Call qwl_collect with resume=true to continue: finished tasks are kept and jobs already "
                            "submitted are fetched by ID, not submitted again.")
    if "run_completed" in kinds and (state_dir / "outputs.json").exists():
        out.update(status="completed", outputs=json.loads((state_dir / "outputs.json").read_text()))
        if own.get("expectations") is not None:
            out.update(expectations=own["expectations"],
                       expectations_passed=not any(r["status"] == "failed" for r in own["expectations"]))
    elif "run_completed" in kinds and (state_dir / "dry-run.json").exists() and kinds[-1] == "run_completed":
        out.update(status="completed", dry_run=json.loads((state_dir / "dry-run.json").read_text()))
    elif _alive(record.get("pid")):
        out.update(status="running")
    elif waiting:
        out.update(status="waiting",
                   waiting_for={k: waiting[-1].get(k) for k in ("task", "job_id", "job_status")},
                   next=(f"The job is in IBM's queue or running. Check it from the directory the run was started in "
                         f"with: qwl run <the workload file> --resume {run_id} --detach") if local else
                        _waiting_next(record.get("started"), just_submitted, job_status=waiting[-1].get("job_status"),
                                      pending=record.get("pending_jobs_at_plan")))
    else:
        log = run_dir / "log.txt"
        tail = log.read_text()[-1500:].strip() if log.exists() else (own.get("error") or "")
        failed = any(e["event"] in ("run_failed", "task_failed") for e in latest)
        out.update(status="failed" if failed else "interrupted", error=tail or None, next=resume if events else None)
    return out


def _charged(events, jobs, mode=None) -> dict | None:
    """What IBM charged for the run, as the script recorded it once each result was in: QPU seconds in all, and what
    IBM had not finished or did not give. A job records its own figure (job_usage). A run in a session or a batch is
    charged for the session as IBM reports it (session_usage): a session holds the machine between its jobs, and on
    ibm_kingston a run's 31 jobs reported 63 s while its session was charged 291 s. Such a run whose session has no
    figure counts as not reported, never at its jobs' smaller sum."""
    last = {e["job_id"]: e for e in events if e["event"] == "job_usage"}
    sessions = {e["session_id"]: e for e in events if e["event"] == "session_usage" and e.get("session_id")}
    if not last and not sessions:
        return None
    jobs_seconds = sum(e["seconds"] for e in last.values() if e.get("seconds") is not None)
    if mode not in ("session", "batch") and not sessions:
        return {"qpu_seconds": jobs_seconds, "jobs": len(last),
                "not_reported": [j["job_id"] for j in jobs if (last.get(j["job_id"]) or {}).get("seconds") is None]}
    held = {e.get("session_id") for e in last.values() if e.get("session_id")} | set(sessions)
    missing = [f"session {sid}" for sid in sorted(held) if (sessions.get(sid) or {}).get("seconds") is None]
    if not held:                                # the jobs did not say which session ran them: the script is older
        missing = ["the session (this run's script does not record it)"]
    return {"qpu_seconds": sum(e["seconds"] for e in sessions.values() if e.get("seconds") is not None),
            "basis": "session", "sessions": len(held), "jobs": len(last), "jobs_seconds": jobs_seconds,
            "not_reported": missing}


def _settle_template(run_id, out) -> dict:
    """A run under an approval template counts in the template's ledger at the seconds it reserved, until IBM's usage
    is in for each of its jobs: then it counts at that. Local files only; nothing is asked of IBM."""
    from . import templates

    held = (_locate(run_id)[2] or {}).get("template")
    if not held:
        return out
    usage = out.get("usage")                # a run that failed before any job was on record is not settled at 0:
    done = templates.settled(held["code"], held["reservation"])     # continuing it would submit that job
    if (done is None and usage and out["jobs"] and not usage["not_reported"]
            and out["status"] in ("completed", "failed")):
        done = templates.settle(held["code"], held["reservation"], usage["qpu_seconds"], run_id)
    if out["status"] == "completed" and "expectations_passed" in out:      # three failures in a row suspend it
        templates.judge(held["code"], run_id, out["expectations_passed"],
                        [r["name"] for r in out["expectations"] if r["status"] == "failed"])
    out["template"] = {"code": held["code"], "reservation": held["reservation"],
                       "reserved_seconds": held.get("reserved_seconds"),
                       "settled_seconds": done.get("seconds") if done and done["event"] == "settled" else None,
                       "state": templates.state(templates.find(held["code"])[1])}
    return out


def _hold_to_template(run_id):
    """Before a run under a template is taken further: while the template is not active, the run's results can still
    be fetched, and its script submits no further job (it reads this file before each one)."""
    from . import templates

    _, state_dir, record = _locate(run_id)
    held = (record or {}).get("template")
    if not held:
        return
    stopped = pathlib.Path(state_dir) / "template-stopped"
    try:
        now = templates.state(templates.find(held["code"])[1])
    except QwlError:
        now = "gone"
    if now == "active":
        stopped.unlink(missing_ok=True)
    else:
        stopped.parent.mkdir(parents=True, exist_ok=True)
        stopped.write_text(f"its approval template {held['code']} is {now}, so no further job is submitted under it")


def _stop_process(run_dir, pid) -> bool:
    """Stop a step of a run that is still working, so that it submits nothing more. Only the run's own script is
    signaled: a process ID that has since been given to another program is left alone."""
    import signal

    if not _alive(pid):
        return False
    try:
        cmdline = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return False
    if str(pathlib.Path(run_dir) / "build" / "workload.py") not in cmdline:
        return False
    os.kill(pid, signal.SIGTERM)
    _settle(pid, 10)
    return True


def _cancel_at_ibm(run_dir, timeout=120) -> dict:
    """Cancel the run's jobs at IBM, in a process of its own (qwl.cancel); -> what it did, or {"error": ...}."""
    try:
        proc = subprocess.run([sys.executable, "-m", "qwl.cancel", str(run_dir)], capture_output=True, text=True,
                              timeout=timeout, env=dict(os.environ, PYTHONWARNINGS="ignore"), check=False)
        answer = json.loads(proc.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return {"error": f"IBM Quantum did not answer within {timeout} seconds"}
    except (ValueError, IndexError):
        return {"error": "could not read the answer: " + (proc.stderr.strip()[-500:] or "no output")}
    return answer.get("cancel") or {"error": answer.get("error", "no answer")}


def cancel_template_runs(code) -> list:
    """For a template that is no longer active: stop the runs started under it that are not settled. Each one's
    script submits nothing more, a step still working is stopped, and its jobs still queued or running at IBM
    are cancelled, with the session or batch they run in. -> one entry per run. Every run is in the ledger."""
    from . import templates

    folder, record = templates.find(code)
    if templates.state(record) == "active":
        raise ToolError(f"template {code} is active: revoke it before cancelling its runs")
    lines = templates._lines(folder)
    done = {x["reservation"] for x in lines if x["event"] in ("settled", "released")}
    out = []
    for line in lines:
        if line["event"] != "started" or line["reservation"] in done or not line.get("run_id"):
            continue
        try:
            run_dir, _, run = _locate(line["run_id"])
        except ToolError:
            continue
        if run is None or (run.get("template") or {}).get("code") != code or \
                _state(line["run_id"])["status"] == "completed":
            continue
        _hold_to_template(line["run_id"])                   # its script submits no further job
        stopped = _stop_process(run_dir, run.get("pid"))
        result = _cancel_at_ibm(run_dir)
        entry = {"run_id": line["run_id"], "process_stopped": stopped, **result}
        templates._ledger(folder, event="cancelled", reservation=line["reservation"], **entry)
        out.append(entry)
    return out


def _template_allows_resume(run_id):
    """A stopped run under a template is continued only while the template is active and the run's reservation still
    stands: continuing can submit, and what is submitted has to be covered."""
    from . import templates

    held = (_locate(run_id)[2] or {}).get("template")
    if not held:
        return
    try:
        _, record = templates.find(held["code"])
    except QwlError as exc:
        raise ToolError(f"run {run_id} is not continued: {exc}") from None
    now = templates.state(record)
    if now != "active":
        raise ToolError(f"run {run_id} is not continued: its template {held['code']} is {now}")
    if templates.settled(held["code"], held["reservation"]) is not None:
        raise ToolError(f"run {run_id} is not continued: its usage is settled in template {held['code']}'s ledger. "
                        "Submit a new run under the template instead")


def _holds(record) -> bool:
    """Whether the run's script keeps one process for the whole run. A run in mode: session does: the session
    lives as long as the process, and --detach, which ends the process at each job not yet finished, would close
    it, so each step (each evaluation of a minimize) would open a session of its own and wait in IBM's queue
    again. Every other run stops at each wait (--detach), so no process waits on IBM's queue."""
    return record.get("mode") == "session"


def _continue(run_id):
    """Take a stopped run one step further: collect what has finished, submit what comes next, stop at the next wait."""
    run_dir = home() / "runs" / str(run_id)
    record = json.loads((run_dir / "run.json").read_text())
    record["command"][0] = sys.executable   # the interpreter of today: the one that started the run may be gone
    script = pathlib.Path(record["command"][1])
    knows = script.is_file() and '"--detach"' in script.read_text()     # a run started by an earlier version waits
    _launch(run_dir, record, ["--resume", "--detach"] if knows and not _holds(record) else ["--resume"])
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
    if out.get("kind") == "managed workflow":
        if out["status"] == "waiting":      # ask IBM where the job stands; fetch its result if it has ended.
            run_dir = _locate(run_id)[0]    # This reads and downloads: it uploads nothing and runs nothing.
            _managed_step(run_dir, ["--job", out["waiting_for"]["job_id"], "--no-wait"])
            out = _state(run_id)
        return out
    if _locate(run_id)[2] is None:          # a run 'qwl run' made here: it is continued by 'qwl run --resume'
        if resume:
            raise ToolError(out.get("next") or f"run {run_id} has finished; there is nothing to continue")
        return out
    stopped = out["status"] in ("failed", "interrupted")
    templated = bool((_locate(run_id)[2] or {}).get("template"))
    if out["status"] == "waiting" or (resume and stopped):
        if not (ALLOW_SUBMIT or (ALLOW_TEMPLATES and templated)):
            if resume and stopped:
                raise ToolError("resuming may submit the remaining jobs, and submitting is switched off on this server")
            out["note"] = ("not checked: continuing a run may submit its remaining jobs, and submitting is switched "
                           "off on this server")
            return _settle_template(run_id, out)
        if resume and stopped:
            _template_allows_resume(run_id)
        _hold_to_template(run_id)
        out = _continue(run_id)
        if out["status"] == "running":
            out["note"] = "continuing: finished tasks are kept and submitted jobs are fetched by ID"
    return _settle_template(run_id, out)


# What IBM's client contacts to run on a backend: the service, sign-in, and the two lookups it uses to find the
# account's instances. Managed workflows and the Functions catalog reach more: see hosts.by_feature.
IBM_HOSTS = hosts.JOB_SERVICE


def status(server=True, online=False) -> dict:
    """What is installed here and whether it is set up for IBM. Reports no secret values, and contacts nobody.
    ``ibm_hosts`` is what a network has to allow for runs on a backend; ``hosts`` lists the hosts feature by
    feature, with those of managed workflows, the Functions catalog and the storage their results come from.

    With ``online`` it does contact IBM, with questions that only read, and adds ``ibm_online``: the plan of the
    instance and which services the account can use (the job service, dry runs, managed workflows, the
    Functions catalog). Nothing is uploaded, run or created to find out; what reading cannot settle is "unknown"."""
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
        out.update(process={"pid": os.getpid(), "started": STARTED}, submit_enabled=ALLOW_SUBMIT,
                   templates_enabled=ALLOW_TEMPLATES, managed_standin=MANAGED_STANDIN)
    else:
        out["hardware_runs"] = ("'qwl run' on an IBM backend needs --approve CODE, the approval code 'qwl plan' "
                                "prints, or a yes typed by a person at a terminal")
    out.update({
        "can_simulate": bool(packages["qiskit"] and packages["qiskit-aer"]),
        "ibm_set_up": bool(packages["qiskit-ibm-runtime"]) and credentials()["usable"],
        "ibm_reachable": "not checked: this report contacts nobody. Listing backends is the first step that does.",
        "ibm_hosts": list(IBM_HOSTS),
        "hosts": hosts.by_feature(),
        "ibm_account": credentials(),
        "packages": packages,
        "home": str(home()),
        "runs_recorded": len(list(runs.glob("*/run.json"))) if runs.is_dir() else 0})
    if online:                                  # asked for: this part contacts IBM, and only reads
        try:
            out["ibm_online"] = {"checked": True, **_ask_ibm([], timeout=180, question="account")}
            out["ibm_reachable"] = "yes: IBM answered the read-only questions under 'ibm_online'"
        except ToolError as e:
            out["ibm_online"] = {"checked": False, "reason": str(e)}
            out["ibm_reachable"] = "no: " + str(e)[:300]
    return out
