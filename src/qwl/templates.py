"""Approval templates: a person approves a workload once, for a stated range of inputs, a stated set of
machines and a stated QPU budget (``design/approval-templates.md``).

This module reads and checks a template, sorts the workload's inputs into run inputs and structural inputs,
builds the circuits of every structural combination, and works out the template's code. Nothing here
submits anything: a template that is planned is not approved, and approving one is a separate act.
"""

from __future__ import annotations

import datetime
import hashlib
import itertools
import json
import os
import re

import jsonschema
import yaml

from . import build
from .loader import QwlError, Sets, load
from .refs import find_refs
from .validate import analyze

MAX_COMBINATIONS = 64        # structural combinations a person can still read in a plan
MAX_DAYS = 90                # the longest a template may live
# Where a reference to an input changes only values that travel beside the circuits. Anywhere else (the
# circuits, the target, the runtime) it may change what is built or how, so the input is structural.
RUN_SECTIONS = ("tasks", "outputs", "expect", "observables", "inputs")

_NUMBER = {"type": "number"}
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "QWL approval template",
    "type": "object",
    "additionalProperties": False,
    "required": ["qwl_template", "name", "workload", "backends", "budget", "expires"],
    "properties": {
        "qwl_template": {"const": "1"},
        "name": {"type": "string", "pattern": "^[a-z][a-z0-9_-]*$"},
        "description": {"type": "string"},
        "workload": {"type": "string", "description": "The workload file, relative to this file."},
        "profiles": {"type": "array", "items": {"type": "string"}},
        "inputs": {
            "type": "object", "propertyNames": {"pattern": "^[a-z][a-z0-9_]*$"},
            "description": "The inputs a run may set, each with its rule. Every other input is fixed. 'any' lets a "
                           "run give any value the workload itself accepts, for an input that only feeds the tasks.",
            "additionalProperties": {"oneOf": [
                {"const": "any"},
                {"type": "object", "additionalProperties": False, "required": ["type", "min", "max"],
                 "properties": {"type": {"const": "integer"}, "min": {"type": "integer"}, "max": {"type": "integer"}}},
                {"type": "object", "additionalProperties": False, "required": ["type", "min", "max"],
                 "properties": {"type": {"const": "number"}, "min": _NUMBER, "max": _NUMBER}},
                {"type": "object", "additionalProperties": False, "required": ["one_of"],
                 "properties": {"one_of": {"type": "array", "minItems": 1, "uniqueItems": True,
                                           "items": {"type": ["number", "string", "boolean"]}}}},
            ]},
        },
        "backends": {
            "description": "The machines a run may use: a list of names, or 'any' for any machine the account can "
                           "use. Either way a run names the one machine it uses.",
            "oneOf": [{"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
                      {"const": "any"}]},
        "budget": {
            "type": "object", "additionalProperties": False, "required": ["per_run_seconds", "per_day_seconds"],
            "description": "QPU seconds, as IBM reports usage. The day is the UTC day.",
            "properties": {"per_run_seconds": {"type": "number", "exclusiveMinimum": 0},
                           "per_day_seconds": {"type": "number", "exclusiveMinimum": 0},
                           "per_day_runs": {"type": "integer", "minimum": 1}},
        },
        "expires": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$",
                    "description": "The last UTC day a run may start under it; at most 90 days ahead."},
    },
}


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def read(path) -> dict:
    """The template file, as written (``expires`` as text); -> {...} with ``x-source``. Raises QwlError."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
    except OSError as exc:
        raise QwlError(f"{path}: {exc.strerror or exc}") from None
    except yaml.YAMLError as exc:
        raise QwlError(f"{path}: not valid YAML: {exc}") from None
    if not isinstance(doc, dict):
        raise QwlError(f"{path}: a template is a mapping, starting with qwl_template: \"1\"")
    if isinstance(doc.get("expires"), (datetime.date, datetime.datetime)):
        doc["expires"] = doc["expires"].isoformat()[:10]
    errors = sorted(jsonschema.Draft202012Validator(SCHEMA).iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        raise QwlError([f"{'.'.join(map(str, e.path)) or 'template'}: {e.message}" for e in errors])
    doc["x-source"] = os.path.abspath(path)
    return doc


# The machine a template that allows any machine is planned on. Planning builds no circuit for a machine and the
# code leaves the backend out, so any IBM name would do; this one is no machine, and a run naming it is refused.
NOMINAL = "ibm_any"
# What a machine's name looks like: the service's rule (qwl_service.engine.BACKEND).
MACHINE = re.compile(r"[a-z][a-z0-9_]{1,63}")


def any_machine(backends) -> bool:
    """Whether a template's ``backends`` allow any machine the account can use."""
    return backends == ANY


def machines(backends) -> str:
    """A template's machines, said: 'ibm_kingston, ibm_fez', or 'any machine the account can use'."""
    return "any machine the account can use" if any_machine(backends) else ", ".join(backends)


def _load(t, sets=None, backend=None):
    base = os.path.dirname(t["x-source"])
    profiles = [os.path.join(base, p) for p in t.get("profiles") or []]
    nominal = NOMINAL if any_machine(t["backends"]) else t["backends"][0]
    return load(os.path.join(base, t["workload"]), profiles=profiles, sets=sets, backend=backend or nominal)


def _sets(values) -> Sets:
    out = Sets()
    for k, v in values.items():
        out[k] = v
    return out


def uncovered(a) -> list:
    """What in the workload spends QPU time that a template can neither cap nor count."""
    return [f"tasks.{name}: an invoke task calls an IBM Function, which uses QPU time that a template can neither cap "
            "nor count; a workload with one cannot be run under a template"
            for name, task in a.tasks.items() if task["type"] == "invoke"]


def kinds(doc) -> dict:
    """{input: "structural" | "run"}: structural when a reference to it appears outside RUN_SECTIONS."""
    out = {name: "run" for name in (doc.get("inputs") or {})}
    for section, value in doc.items():
        if section in RUN_SECTIONS or section == "x-source":
            continue
        for ref in find_refs(value):
            if ref.root == "inputs" and ref.head in out:
                out[ref.head] = "structural"
    return out


def _default(spec):
    return spec["default"] if isinstance(spec, dict) and "default" in spec else spec


def _kind_of(value):
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "text"
    return type(value).__name__


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def fits(rule, value) -> bool:
    """Whether ``value`` satisfies an input's rule, in type and in range. Under 'any', every value does here: the
    workload's own checks judge it when the run's document is read."""
    if rule == ANY:
        return True
    if "one_of" in rule:
        return any(_same(value, v) for v in rule["one_of"])
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if rule["type"] == "integer" and not float(value).is_integer():
        return False
    return rule["min"] <= value <= rule["max"]


def values(rule) -> list:
    """Every value a finite rule allows; [] for a number range or 'any'."""
    if rule == ANY:
        return []
    if "one_of" in rule:
        return list(rule["one_of"])
    if rule["type"] == "integer":
        return list(range(rule["min"], rule["max"] + 1))
    return []


def _count(rule):
    if rule == ANY:
        return None
    if "one_of" in rule:
        return len(rule["one_of"])
    return rule["max"] - rule["min"] + 1 if rule["type"] == "integer" else None


ANY = "any"
ONE_JOB = ("sample", "estimate", "execute", "learn_noise", "calibrate")
_INPUT = re.compile(r"^\$\{inputs\.([a-z][a-z0-9_]*)\}$")


class _Unbounded(Exception):
    pass


def _bound(value, doc, worst=None):
    """A loop's bound as a number: written as one, or an input's value (its largest allowed with ``worst``)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    m = _INPUT.match(value) if isinstance(value, str) else None
    if m is None:
        return None
    n = (worst or {}).get(m.group(1), _effective(doc, m.group(1)))
    return int(n) if isinstance(n, (int, float)) and not isinstance(n, bool) and float(n).is_integer() else None


def jobs_at_most(a, worst=None) -> int:
    """The most jobs the workload can submit in one run: one for each quantum task, a minimize's max_iterations
    evaluations (the script stops one that asks for more), and a repeat's body max_iterations times. Raises
    _Unbounded, saying why, for a loop without a bound."""
    def count(name):
        t = a.tasks[name]
        if t["type"] in ONE_JOB:
            return 1
        if t["type"] == "minimize":
            opt = t.get("optimizer") or {}
            n = _bound((opt.get("options") or {}).get("maxiter", opt.get("max_iterations")), a.doc, worst)
            if n is None:
                raise _Unbounded(f"tasks.{name}: a minimize under a template needs optimizer.max_iterations, a "
                                 "number: it bounds the evaluations, each a job")
            return n
        if t["type"] == "repeat":
            n = _bound(t["max_iterations"], a.doc, worst)
            if n is None:
                raise _Unbounded(f"tasks.{name}: a repeat under a template needs max_iterations as a number or an "
                                 "input: it bounds the jobs of the loop")
            return n * sum(count(child["name"]) for child in t["tasks"])
        return 0
    return sum(count(name) for name in a.tasks if a.parent.get(name) is None)


def _not_any(a) -> dict:
    """{input: why}, for the run inputs a template cannot let take any value: those that bound a loop (QWL counts a
    run's jobs from the bound before it starts), name an observable's file, or reach the command or environment of
    a program a launch task starts (what a run reads or starts must be what the template code covers)."""
    out = {}

    def mark(value, why):
        for ref in find_refs(value):
            if ref.root == "inputs":
                out.setdefault(ref.head, why)

    for name, t in a.tasks.items():
        if t["type"] == "minimize":
            opt = t.get("optimizer") or {}
            mark([opt.get("max_iterations"), (opt.get("options") or {}).get("maxiter")],
                 f"it bounds the evaluations of tasks.{name}, from which the run's jobs are counted")
        elif t["type"] == "repeat":
            mark(t.get("max_iterations"), f"it bounds the loop of tasks.{name}, from which the run's jobs are counted")
        elif t["type"] == "launch":
            mark([t.get("run"), t.get("env")], f"it is part of the command or environment of the program tasks.{name} "
                                               "starts")
    for name, spec in (a.doc.get("observables") or {}).items():
        if isinstance(spec, dict):
            mark(spec.get("file"), f"it names the file of observables.{name}")
    return out


def plan(path) -> dict:
    """What approving the template would cover, and its code; -> {"valid", "errors", ...}. Builds every circuit
    each structural combination gives. Contacts nobody."""
    t = read(path)
    errors, notes = [], []
    base = _load(t)
    a = analyze(base)
    if not a.ok:
        raise QwlError([f"workload: {e}" for e in a.errors])
    rules = t.get("inputs") or {}
    declared = base.get("inputs") or {}
    sorted_kinds = kinds(base)
    if a.runtime != "client":
        errors.append(f"workload: a template is for runs started from here ('qwl submit'); this workload's runtime "
                      f"is {a.runtime}")
    if a.access != "cloud":
        errors.append("workload: a template is for runs on an IBM backend")
    errors += uncovered(a)
    worst = {}                                   # the largest value each templated input may take
    for name, rule in (t.get("inputs") or {}).items():
        if rule == ANY:
            continue
        numbers = [v for v in rule.get("one_of", [rule.get("max")]) if isinstance(v, (int, float))
                   and not isinstance(v, bool)]
        if numbers:
            worst[name] = max(numbers)
    jobs = None
    try:
        jobs = jobs_at_most(a, worst)
    except _Unbounded as exc:
        errors.append(str(exc))
    if jobs and t["budget"]["per_run_seconds"] // jobs < 1:
        errors.append(f"budget: a run can submit up to {jobs} jobs, and per_run_seconds "
                      f"{t['budget']['per_run_seconds']} leaves each less than a second, so it cannot be held to")
    for name in [] if any_machine(t["backends"]) else t["backends"]:
        if name == "least_busy":
            errors.append("backends: least_busy is not accepted: a run under a template names its machine (write "
                          "'backends: any' to allow every machine the account can use)")
    budget = t["budget"]
    if budget["per_run_seconds"] > budget["per_day_seconds"]:
        errors.append("budget: per_run_seconds is more than per_day_seconds, so a run could never fit a day")
    expires = datetime.date.fromisoformat(t["expires"])
    if expires < _today():
        errors.append(f"expires: {t['expires']} has passed")
    elif (expires - _today()).days > MAX_DAYS:
        errors.append(f"expires: {t['expires']} is more than {MAX_DAYS} days ahead; the latest allowed is "
                      f"{(_today() + datetime.timedelta(days=MAX_DAYS)).isoformat()}")
    inputs, barred = [], _not_any(a)
    for name, rule in rules.items():
        if name not in declared:
            errors.append(f"inputs.{name}: the workload has no input named '{name}'")
            continue
        default, kind = _default(declared[name]), sorted_kinds[name]
        if rule == ANY:
            if kind == "structural":
                errors.append(f"inputs.{name}: 'any' is for an input that only feeds the tasks; this one changes the "
                              "circuits (it is used outside the tasks), so it needs a finite list of values: one_of, "
                              "or an integer range, each value's circuits built and approved")
            elif name in barred:
                errors.append(f"inputs.{name}: 'any' is not allowed here: {barred[name]}. Give it one_of or a range")
        elif "type" in rule:
            if rule["min"] > rule["max"]:
                errors.append(f"inputs.{name}: min is more than max")
            if rule["type"] == "integer" and _kind_of(default) != "integer":
                errors.append(f"inputs.{name}: an integer rule, and the workload's value is {default!r}")
            if rule["type"] == "number" and _kind_of(default) not in ("integer", "number") \
                    and not (isinstance(default, str) and default.strip()):
                errors.append(f"inputs.{name}: a number rule, and the workload's value is {default!r}")
        if kind == "structural" and _count(rule) is None and rule != ANY:
            errors.append(f"inputs.{name}: it changes the circuits (it is used outside the tasks), so it needs a "
                          "finite list of values: one_of, or an integer range")
        inputs.append({"name": name, "kind": kind, "rule": rule, "default": default})
    if errors:
        return {"valid": False, "errors": errors, "notes": notes}
    for item in inputs:
        number = _number(item["default"])
        if not fits(item["rule"], number if number is not None else item["default"]):
            errors.append(f"inputs.{item['name']}: the workload's own value {item['default']!r} is outside the "
                          "rule; a run that does not set it would use it")
    structural = [i for i in inputs if i["kind"] == "structural"]
    total = 1
    for item in structural:
        total *= _count(item["rule"])
    if total > MAX_COMBINATIONS:
        errors.append(f"inputs: the structural inputs ({', '.join(i['name'] for i in structural)}) give {total} "
                      f"combinations, each with circuits of its own; at most {MAX_COMBINATIONS} are approved at once")
    if errors:
        return {"valid": False, "errors": errors, "notes": notes}

    combinations, saved, largest = {}, {}, None
    for combo in itertools.product(*[values(i["rule"]) for i in structural]):
        chosen = dict(zip([i["name"] for i in structural], combo))
        doc = _load(t, _sets(chosen)) if chosen else base
        each = analyze(doc)
        if not each.ok:
            errors += [f"with {_say(chosen)}: {e}" for e in each.errors]
            continue
        built = build.ensure(each)
        if not built["built"]:
            errors.append(f"with {_say(chosen)}: the circuits could not be built: {built['reason']}")
            continue
        for kind, where, message in built["findings"]:
            if kind in ("build", "changes"):
                errors.append(f"with {_say(chosen)}: {where}: {message}")
        combinations[key(chosen)] = {n: c.get("sha256") for n, c in built["circuits"].items()}
        saved[key(chosen)] = {"file": built.get("file"), "sha256": built.get("file_sha256"), "with": chosen}
        for name, c in built["circuits"].items():
            size = (c.get("qubits") or 0, c.get("two_qubit_gates") or 0, c.get("depth") or 0)
            if largest is None or size > largest[0]:
                largest = (size, {"circuit": name, "with": chosen, "qubits": size[0], "two_qubit_gates": size[1],
                                  "depth": size[2]})
    from .agent import _expected

    told = {"uses_qpu": True, "approval_code": "-"}       # judged as a hardware plan of the workload is
    _expected(a, told)
    if "refused" in told:
        errors.append(f"expect: {told['expectations']['statement']} A template is a standing approval, so it is not "
                      "given for a workload that fails what it says to expect: fix it and simulate it again")
    elif told.get("expectations"):
        notes.append(told["expectations"]["statement"])
    if errors:
        return {"valid": False, "errors": errors, "notes": notes}
    notes.append("The circuits are not checked against the machines here. IBM checks each job's circuits when it is "
                 "submitted, and refuses one the machine cannot run before any QPU time is used.")
    out = {"valid": True, "errors": [], "notes": notes, "name": t["name"], "workload": base["name"],
           "template": _covered_template(t), "inputs": inputs,
           "fixed": sorted(n for n in declared if n not in rules), "combinations": len(combinations),
           "largest": largest[1] if largest else None, "backends": t["backends"], "budget": budget,
           "expires": t["expires"], "jobs": jobs, "per_job": budget["per_run_seconds"] // jobs if jobs else None,
           "mode": a.doc["target"].get("mode", "job")}
    out["code"] = code(t, a, combinations)
    out["circuits"] = combinations
    out["saved"] = saved
    return out


def _number(value):
    from .refs import number_expr

    if isinstance(value, str):
        return number_expr(value)
    return None


def key(chosen) -> str:
    """The name of a structural combination: its values, in input order."""
    return json.dumps(sorted(chosen.items()), default=str)


def _say(chosen):
    return ", ".join(f"{k}={v!r}" for k, v in chosen.items()) or "the workload's own inputs"


def _covered_template(t) -> dict:
    return {k: v for k, v in t.items() if k not in ("x-source", "description")}


def code(t, a, combinations) -> str:
    """The template's code: the workload as written without the values of the templated inputs and without
    the backend, the template itself, the circuit hashes of every structural combination, and the files the
    workload names."""
    from .report import files_of

    document = {k: v for k, v in a.surface.items() if k != "x-source"}
    document["inputs"] = {name: ({k: v for k, v in spec.items() if k != "default"} if isinstance(spec, dict) else {})
                          if name in (t.get("inputs") or {}) else spec
                          for name, spec in (document.get("inputs") or {}).items()}
    target = dict(document.get("target") or {})
    target.pop("backend", None)
    document["target"] = target
    covered = {"template": _covered_template(t), "document": document, "circuits": combinations, "files": files_of(a)}
    return hashlib.sha256(json.dumps(covered, sort_keys=True, default=str).encode()).hexdigest()[:12]


_template_code = code

# ------------------------------------------------------------------------------------------------ the store
def store() -> "os.PathLike":
    """Where approved templates live: QWL's home, templates/<code>/."""
    from .agent import home

    return home() / "templates"


def at_terminal() -> bool:
    """Whether a person can be at this process's keyboard and screen: both are terminals."""
    import sys

    return sys.stdin.isatty() and sys.stdout.isatty()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _ledger(folder, **line):
    with open(folder / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": _now(), **line}, default=str) + "\n")


def approve(path, typed) -> dict:
    """Register the template at ``path``. ``typed`` is what the person typed after reading its plan; it has to be
    the code of the template as it is now. -> the record. Raises QwlError."""
    import getpass
    import shutil

    if not at_terminal():
        raise QwlError("approving a template takes a person at a terminal: run 'qwl template approve' in a terminal, "
                       "read the plan it shows, and type the code. Scripts and agents cannot approve one.")
    found = plan(path)
    if not found["valid"]:
        raise QwlError(["the template is not valid, so it cannot be approved"] + found["errors"])
    if str(typed).strip() != found["code"]:
        raise QwlError(f"not approved: what was typed is not this template's code ({found['code']}). Nothing was "
                       "registered.")
    t = read(path)
    root = store()
    folder = root / found["code"]
    if folder.exists():
        if state(_record(folder)) == "active":
            raise QwlError(f"template {found['code']} is already approved and active")
        folder.rename(root / f"{found['code']}.{_now().replace(':', '')}")      # kept, out of the way
    (folder / "circuits").mkdir(parents=True)
    combinations = {}
    for n, (k, item) in enumerate(sorted(found["saved"].items())):
        name = f"circuits/{n}.pkl"
        shutil.copyfile(item["file"], folder / name)
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != item["sha256"]:
            shutil.rmtree(folder)
            raise QwlError("not approved: a saved circuit file changed while it was copied. Nothing was registered.")
        combinations[k] = {"with": item["with"], "circuits": found["circuits"][k], "file": name, "sha256": item["sha256"]}
    base = os.path.dirname(t["x-source"])
    shutil.copyfile(t["x-source"], folder / "template.yaml")
    record = {"code": found["code"], "name": t["name"], "state": "active", "approved_at": _now(),
              "approved_by": getpass.getuser(), "template_file": t["x-source"],
              "workload": os.path.join(base, t["workload"]),
              "profiles": [os.path.join(base, p) for p in t.get("profiles") or []],
              "inputs": {i["name"]: {"kind": i["kind"], "rule": i["rule"]} for i in found["inputs"]},
              "fixed": found["fixed"], "backends": t["backends"], "budget": t["budget"], "expires": t["expires"],
              "combinations": combinations}
    (folder / "template.json").write_text(json.dumps(record, indent=2, default=str))
    _ledger(folder, event="approved", by=record["approved_by"])
    return record


def _record(folder) -> dict:
    return json.loads((folder / "template.json").read_text())


BREAKER = 3         # runs in a row that fail their expectations before a template suspends itself


def _streak(lines) -> int:
    """How many runs in a row, most recent last, failed their expectations since the template was last resumed."""
    n = 0
    for x in lines:
        if x["event"] == "resumed":
            n = 0
        elif x["event"] == "judged":
            n = 0 if x["passed"] else n + 1
    return n


def state(record) -> str:
    """active, revoked, expired or suspended. A template expires once its last day (UTC) has passed; it is
    suspended once BREAKER runs in a row have failed their expectations, until a person resumes it."""
    if record.get("state") == "revoked":
        return "revoked"
    if _today() > datetime.date.fromisoformat(record["expires"]):
        return "expired"
    return "suspended" if _streak(_lines(store() / record["code"])) >= BREAKER else "active"


def judge(code, run_id, passed, failed=()) -> int:
    """Record, once, whether a run under the template met its expectations; -> the failures in a row. The
    BREAKER-th suspends the template."""
    folder, _ = find(code)
    with _Lock(folder):
        lines = _lines(folder)
        if not any(x["event"] == "judged" and x.get("run_id") == run_id for x in lines):
            line = {"event": "judged", "run_id": run_id, "passed": bool(passed)}
            if failed:
                line["failed"] = list(failed)
            _ledger(folder, **line)
            lines.append(line)
            if _streak(lines) == BREAKER:
                _ledger(folder, event="suspended", why=f"the last {BREAKER} runs failed their expectations")
        return _streak(lines)


def resume(code, typed) -> dict:
    """Lift the suspension of a template whose runs failed their expectations. Like approving, it takes a person at
    a terminal who types the template's code."""
    import getpass

    if not at_terminal():
        raise QwlError("resuming a template takes a person at a terminal: run 'qwl template resume' in a terminal, "
                       "read why it was suspended, and type its code. Scripts and agents cannot resume one.")
    folder, record = find(code)
    now = state(record)
    if now != "suspended":
        raise QwlError(f"template {code} is {now}, not suspended")
    if str(typed).strip() != str(code):
        raise QwlError("not resumed: what was typed is not the template's code")
    _ledger(folder, event="resumed", by=getpass.getuser())
    return record


def find(code) -> tuple:
    """-> (folder, record) of an approved template. Raises QwlError."""
    folder = store() / str(code)
    if not (folder / "template.json").is_file():
        raise QwlError(f"no template with the code '{code}' is approved here")
    return folder, _record(folder)


def listed() -> list:
    """Every approved template, newest first, each with its state."""
    root, out = store(), []
    for place in sorted(root.glob("*/template.json")) if root.exists() else []:
        if "." in place.parent.name:            # an earlier registration, kept out of the way
            continue
        record = json.loads(place.read_text())
        out.append({k: record[k] for k in ("code", "name", "approved_at", "approved_by", "expires", "backends",
                                           "budget")} | {"state": state(record)})
    return sorted(out, key=lambda r: r["approved_at"], reverse=True)


def show(code) -> dict:
    folder, record = find(code)
    ledger = folder / "ledger.jsonl"
    lines = [json.loads(x) for x in ledger.read_text().splitlines() if x.strip()] if ledger.exists() else []
    return {**{k: v for k, v in record.items() if k != "combinations"}, "state": state(record),
            "combinations": len(record["combinations"]), "today": spent(folder), "ledger": lines}


def revoke(code) -> dict:
    """Stop a template now. Nothing more is submitted under it; it is not undone (approve the file again for a
    new registration)."""
    folder, record = find(code)
    if record.get("state") == "revoked":
        raise QwlError(f"template {code} is already revoked")
    record.update(state="revoked", revoked_at=_now())
    (folder / "template.json").write_text(json.dumps(record, indent=2, default=str))
    _ledger(folder, event="revoked")
    return record


# ------------------------------------------------------------------------------------ a run under a template
class Refused(QwlError):
    """A run the template does not cover; ``check`` is the number of the check that failed (1 to 7)."""

    def __init__(self, check, why):
        super().__init__(f"not submitted (check {check}): {why}")
        self.check, self.why = check, why


def _combination(record, values):
    """The approved combination the structural ``values`` select; -> (key, combination) or (None, None)."""
    for k, combination in record["combinations"].items():
        if all(_same(values.get(name), v) for name, v in combination["with"].items()):
            return k, combination
    return None, None


def _effective(doc, name):
    value = _default((doc.get("inputs") or {}).get(name))
    number = _number(value)
    return number if number is not None else value


def authorize(code, a, given) -> dict:
    """Checks 1 to 6 for a run of the analysed workload ``a`` (with its inputs and backend) under the template
    ``code``; ``given`` are the inputs the run sets. -> {"folder", "record", "circuits", "combination", "cap"}.
    Raises Refused naming the check. Nothing is sent anywhere."""
    folder, record = find(code)
    now = state(record)
    if now == "suspended":                                                       # 1
        raise Refused(1, f"template {code} is suspended: its last {BREAKER} runs failed their expectations. A person "
                         f"lifts that with 'qwl template resume {code}' at a terminal")
    if now != "active":
        raise Refused(1, f"template {code} is {now}")
    t = read(folder / "template.yaml")
    t["x-source"] = record["template_file"]
    try:
        base = analyze(_load(t))
    except QwlError as exc:
        raise Refused(2, f"the workload cannot be read as the template covers it: {exc}") from None
    stored = {k: c["circuits"] for k, c in record["combinations"].items()}
    if not base.ok or _template_code(t, base, stored) != code:               # 2
        raise Refused(2, "the workload, its profiles or a file it names is not the one the template covers. "
                         "Plan the template again, and have it approved again")
    backend = a.doc["target"].get("backend")
    if any_machine(record["backends"]):                                         # 3
        named = isinstance(backend, str) and MACHINE.fullmatch(backend) and backend not in ("least_busy", NOMINAL)
        if a.access != "cloud" or not named:
            raise Refused(3, f"the run names {backend or 'no backend'}; the template allows any machine the account "
                             "can use, and a run names the one it uses (least_busy is not a machine: choose one, "
                             "such as the least busy now, and name it)")
    elif a.access != "cloud" or backend not in record["backends"]:
        raise Refused(3, f"the run names {backend or 'no backend'}; the template allows "
                         f"{machines(record['backends'])}")
    rules = record["inputs"]
    for name, value in given.items():                                           # 4
        if name not in rules:
            raise Refused(4, f"input '{name}' is fixed by the template; a run cannot set it")
        if not fits(rules[name]["rule"], _number(value) if isinstance(value, str) and _number(value) is not None
                    else value):
            raise Refused(4, f"input '{name}' = {value!r} is outside its rule {rules[name]['rule']}")
    for name, item in rules.items():
        value = _effective(a.doc, name)
        if not fits(item["rule"], value):
            raise Refused(4, f"input '{name}' would be {value!r}, outside its rule {item['rule']}")
    try:                                                                         # 2, for this run's document
        own = analyze(_load(t, sets=_sets(given), backend=backend))
    except QwlError as exc:
        raise Refused(4, f"the workload refuses this run's inputs: {exc}") from None
    if not own.ok:
        raise Refused(4, "the workload refuses this run's inputs: " + "; ".join(own.errors))
    if _what_runs(own) != _what_runs(a):
        raise Refused(2, "the document of this run is not the template's workload with this run's inputs: the "
                         "template covers its own workload file, its profiles and the files it names, and nothing "
                         "else. Give that file (or no document) and set only the templated inputs")
    structural = {n: _effective(a.doc, n) for n, item in rules.items() if item["kind"] == "structural"}
    key_, combination = _combination(record, structural)
    if combination is None:
        raise Refused(5, f"no approved circuits for {_say(structural)}")
    path = folder / combination["file"]                                          # 5
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != combination["sha256"]:
        raise Refused(5, "the saved circuits of this combination are not the ones that were approved")
    differ = build.verify(path, combination["circuits"])
    if differ:
        raise Refused(5, f"the saved circuits differ from the approved ones ({', '.join(differ)})")
    called = [n for n, t_ in a.tasks.items() if t_["type"] == "invoke"]
    if called:                                                                  # 6, for templates approved before
        raise Refused(6, f"task {called[0]} calls an IBM Function, whose QPU time a template can neither cap nor "
                         "count")
    cap = int(record["budget"]["per_run_seconds"])
    try:
        jobs = jobs_at_most(a)
    except _Unbounded as exc:
        raise Refused(6, str(exc)) from None
    if jobs and cap // jobs < 1:
        raise Refused(6, f"this run can submit up to {jobs} jobs, and {cap} QPU seconds a run leaves each less than "
                         "a second")
    return {"folder": folder, "record": record, "combination": key_, "cap": cap, "jobs": jobs,
            "per_job": cap // jobs if jobs else cap,
            "circuits": {"code": code, "file": str(path), "sha256": combination["sha256"],
                         "digests": dict(combination["circuits"]), "from": f"template {code}"}}


def _what_runs(a):
    """What decides a run, beside the circuits: the effective document and the contents of the files it names."""
    from .report import files_of

    return {k: v for k, v in a.surface.items() if k != "x-source"}, files_of(a)


def hold_to(a, cap, per_job=None, jobs=None):
    """Hold the run to ``cap`` QPU seconds, whatever the workload says: every job gets IBM's max_execution_time of at
    most ``per_job`` (its share of the cap, with at most ``jobs`` jobs, which the script then counts), and a session
    or batch, charged for the time it is held, gets max_time of at most the cap."""
    from .validate import seconds

    per_job = per_job or cap
    target = a.doc["target"]
    target["max_execution_time"] = min(int(target.get("max_execution_time") or per_job), per_job)
    if target.get("mode", "job") in ("session", "batch"):
        target["max_time"] = min(seconds(target.get("max_time") or cap), cap)
    for t in a.tasks.values():
        opts = t.get("options")
        if isinstance(opts, dict):
            for holder in (opts, opts.get("environment") if isinstance(opts.get("environment"), dict) else None):
                if holder is not None and "max_execution_time" in holder:
                    holder["max_execution_time"] = min(int(holder["max_execution_time"]), per_job)
    if jobs:
        a.job_limit = jobs


class _Lock:
    def __init__(self, folder):
        self.path = folder / "ledger.lock"

    def __enter__(self):
        import fcntl

        self.fh = open(self.path, "a")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        import fcntl

        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def _lines(folder):
    path = folder / "ledger.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def spent(folder, day=None) -> dict:
    """QPU seconds and runs of a UTC day: a run counts at its reservation until IBM's usage settles it."""
    day = day or _today().isoformat()
    lines = _lines(folder)
    released = {x["reservation"] for x in lines if x["event"] == "released"}
    settled = {x["reservation"]: x["seconds"] for x in lines if x["event"] == "settled"}
    runs = [x for x in lines if x["event"] == "reserved" and x["day"] == day and x["reservation"] not in released]
    return {"day": day, "runs": len(runs), "seconds": sum(settled.get(x["reservation"], x["seconds"]) for x in runs)}


def reserve(folder, record, seconds) -> str:
    """Check 7: take ``seconds`` of the day's budget, under a lock so that runs at once cannot overshoot together;
    -> the reservation's ID. Raises Refused."""
    import uuid

    budget = record["budget"]
    with _Lock(folder):
        day = spent(folder)
        if day["seconds"] + seconds > budget["per_day_seconds"]:
            raise Refused(7, f"the day's budget is used: {day['seconds']} of {budget['per_day_seconds']} QPU seconds "
                             f"are reserved or used today (UTC), and a run reserves {seconds}")
        if budget.get("per_day_runs") and day["runs"] >= budget["per_day_runs"]:
            raise Refused(7, f"the day's {budget['per_day_runs']} runs have been made")
        rid = uuid.uuid4().hex[:12]
        _ledger(folder, event="reserved", reservation=rid, day=day["day"], seconds=seconds)
    return rid


def settle(code, reservation, seconds, run_id) -> dict:
    """Count a run at the QPU seconds IBM reports for it instead of its reservation. Once: a reservation already
    settled or released is left as it is. -> the ledger line that holds. Raises QwlError."""
    folder, _ = find(code)
    with _Lock(folder):
        lines = _lines(folder)
        if not any(x["event"] == "reserved" and x["reservation"] == reservation for x in lines):
            raise QwlError(f"template {code} has no reservation '{reservation}'")
        for x in lines:
            if x.get("reservation") == reservation and x["event"] in ("settled", "released"):
                return x
        line = {"event": "settled", "reservation": reservation, "run_id": run_id, "seconds": seconds}
        _ledger(folder, **line)
    return line


def settled(code, reservation):
    """The ledger line that settled or released ``reservation``; None while it still counts at its reservation."""
    folder = store() / str(code)
    return next((x for x in _lines(folder) if x.get("reservation") == reservation
                 and x["event"] in ("settled", "released")), None)


def workload_of(code, given, backend):
    """The template's own workload, with its profiles, loaded with a run's inputs and backend. Raises QwlError."""
    folder, record = find(code)
    if not backend and any_machine(record["backends"]):
        raise QwlError(f"template {code} allows any machine the account can use: name the one this run uses")
    t = read(folder / "template.yaml")
    t["x-source"] = record["template_file"]
    a = analyze(_load(t, sets=_sets(given), backend=backend))
    if not a.ok:
        raise QwlError(a.errors)
    return a


def submit(code, a, given, start, requester=None) -> dict:
    """Submit a run under a template: checks 1 to 7, then ``start`` (``agent.start``) with the approved circuits.
    Every decision goes into the template's ledger. ``requester`` is who the caller says asked for the run: it is
    recorded, not verified."""
    said = {"requester": requester} if requester is not None else {}
    try:
        ok = authorize(code, a, given)
    except Refused as exc:
        if exc.check > 1 or (store() / str(code) / "template.json").is_file():
            _ledger(store() / str(code), event="refused", check=exc.check, why=exc.why, inputs=given,
                    backend=a.doc["target"].get("backend"), **said)
        raise
    folder, record = ok["folder"], ok["record"]
    try:
        rid = reserve(folder, record, ok["cap"])
    except Refused as exc:
        _ledger(folder, event="refused", check=7, why=exc.why, inputs=given, backend=a.doc["target"].get("backend"),
                **said)
        raise
    hold_to(a, ok["cap"], ok["per_job"], ok["jobs"])
    try:
        run = start(a, ok["circuits"], code, template={"code": code, "reservation": rid, "inputs": given,
                                                      "combination": ok["combination"], "reserved_seconds": ok["cap"],
                                                      **said})
    except BaseException as exc:
        _ledger(folder, event="released", reservation=rid, why=f"{type(exc).__name__}: {exc}")
        raise
    _ledger(folder, event="started", reservation=rid, run_id=run.get("run_id"), backend=a.doc["target"].get("backend"),
            inputs=given, **said)
    return run
