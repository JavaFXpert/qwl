"""Static checks for a workload: shape, references, result shapes, capabilities, placement."""

from __future__ import annotations

import difflib
import json
import math
import os
import pathlib
import re
from dataclasses import dataclass, field

import jsonschema

from .circuits import CircuitInfo, analyze_circuit, delay_duration_problem
from .loader import VERBS, all_tasks, normalize
from .refs import REF_RE, TASK_OUTPUTS, RefError, emit, emit_number, find_refs, parse_ref, whole_ref
from .schema import COMPARISONS, SCHEMA

QUANTUM = {"sample", "estimate", "execute", "learn_noise", "calibrate", "minimize"}
STAGE = {"sample": "execute", "estimate": "execute", "execute": "execute", "learn_noise": "execute",
         "calibrate": "execute", "minimize": "execute", "invoke": "execute", "repeat": "execute",
         "compute": "post_process", "launch": "post_process"}
OPTION_MODEL = {"sample": "sampler", "estimate": "estimator", "execute": "executor",
                "learn_noise": "noise_learner", "calibrate": "calibrate", "minimize": "estimator"}
_MODEL_NAMES = {"sampler": "SamplerOptions", "estimator": "EstimatorOptions", "executor": "ExecutorOptions",
                "noise_learner": "NoiseLearnerV3Options", "calibrate": "CalibratorOptions"}
# What 'defaults' gives the tasks of each verb. The schema lets shots and precision be written for all five.
DEFAULTS_USED = {"sample": ("shots", "options"), "estimate": ("precision", "options"), "execute": ("shots", "options"),
                 "learn_noise": ("options",), "minimize": ("precision", "options")}
# Limits the schema puts on numbers that may also be given by a reference, and how to say them.
COUNTS = ("shots", "randomizations", "chunk_size", "max_iterations")
THRESHOLDS = ("below", "at_most", "above", "at_least")
_TAKES = {"count": "a whole number of at least 1", "precision": "a number above 0", "number": "a number"}
RESERVED = {"inputs", "tasks", "circuits", "observables", "target", "loop", "task", "env"}

# pip distributions inferred from what a workload uses: module root -> requirement
KNOWN_PACKAGES = {
    "qiskit_addon_sqd": "qiskit-addon-sqd", "qiskit_addon_obp": "qiskit-addon-obp",
    "qiskit_addon_cutting": "qiskit-addon-cutting", "qiskit_addon_mpf": "qiskit-addon-mpf",
    "qiskit_addon_aqc_tensor": "qiskit-addon-aqc-tensor", "qiskit_addon_slc": "qiskit-addon-slc",
    "qiskit_addon_pna": "qiskit-addon-pna", "qiskit_addon_utils": "qiskit-addon-utils",
    "qiskit_addon_opt_mapper": "qiskit-addon-opt-mapper", "qiskit_paulice": "qiskit-paulice",
    "qiskit_mitigation": "qiskit-mitigation", "qiskit_noise_learning": "qiskit-noise-learning",
    "qiskit_fermions": "qiskit-addon-fermions", "qiskit_bosons": "qiskit-bosons",
    "qiskit_fulqrum": "qiskit-fulqrum", "pauli_prop": "pauli-prop", "mthree": "mthree",
    "ffsim": "ffsim", "pyscf": "pyscf", "scipy": "scipy", "samplomatic": "samplomatic",
    "qiskit_device_benchmarking": "qiskit-device-benchmarking", "qiskit_aer": "qiskit-aer",
}

_OPTIONS = json.loads((pathlib.Path(__file__).parent / "data" / "options.json").read_text())
_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_DEVICE_HINT = "use a device simulator (--simulator FakeManilaV2) or a backend"


def seconds(v):
    if isinstance(v, int):
        return v
    m = re.match(r"^(\d+)\s*([smhd])$", str(v))
    return int(m.group(1)) * _SECONDS[m.group(2)]


@dataclass
class Analysis:
    doc: dict = field(default_factory=dict)           # the internal model (see loader.normalize)
    surface: dict = field(default_factory=dict)       # the document as written, after profiles
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    circuits: dict = field(default_factory=dict)      # name -> CircuitInfo
    tasks: dict = field(default_factory=dict)         # name -> task (all levels)
    parent: dict = field(default_factory=dict)        # name -> enclosing repeat name or None
    deps: dict = field(default_factory=dict)          # top-level task name -> set of top-level names
    order: list = field(default_factory=list)         # top-level execution order
    layers: list = field(default_factory=list)        # top-level tasks grouped by dependency depth
    uses: dict = field(default_factory=dict)          # task name -> set of task names it reads (all levels)
    access: str = "ideal"                             # ideal | device | cloud | qrmi
    runtime: str = "client"
    packages: dict = field(default_factory=dict)      # pip name -> specifier
    built: dict | None = None                         # the circuits as built (qwl.build.ensure), once they have been
    checked: bool = False                             # whether what building found is in errors and warnings

    @property
    def ok(self):
        return not self.errors

    @property
    def local(self):
        return self.access in ("ideal", "device")

    def top(self, name):
        """The top-level task that contains ``name``."""
        while self.parent.get(name):
            name = self.parent[name]
        return name

    def descendants(self, name):
        return [n for n in self.tasks if n != name and self._inside(n, name)]

    def _inside(self, name, ancestor):
        while self.parent.get(name):
            name = self.parent[name]
            if name == ancestor:
                return True
        return False


# ---------------------------------------------------------------------------
def _schema_errors(doc):
    out = []
    validator = jsonschema.Draft202012Validator(SCHEMA)
    for e in sorted(validator.iter_errors(doc), key=lambda e: list(map(str, e.absolute_path))):
        path = ".".join(str(p) for p in e.absolute_path) or "(document)"
        path = re.sub(r"\.(\d+)(?=\.|$)", r"[\1]", path)
        msg = e.message
        where = list(e.absolute_path)
        if len(where) >= 2 and where[-2] == "tasks" and isinstance(e.instance, dict) \
                and e.validator != "oneOf" and sum(v in e.instance for v in VERBS) != 1:
            continue   # the verb error says it all; per-verb complaints would be noise
        if where and where[-1] == "compute" and e.validator in ("type", "required", "additionalProperties"):
            msg = ("name the function under its language: compute: {python: module:function}. "
                   "Code in another language is a program: use 'launch'")
        elif where and where[-1] == "until" and e.validator in ("oneOf", "anyOf"):
            msg = ("give a reference that is true when the loop should stop, or {value: <reference>, "
                   "below|at_most|above|at_least|equals: <number>}, or {change_in: <reference>, below: <number>}")
        elif e.validator == "anyOf" and where and where[0] == "expect" and where[-1] in THRESHOLDS:
            msg = (f"{e.instance!r} is not a number, or a reference to one such as "
                   "${tasks.<name>.result} or ${inputs.<name>}")
        elif e.validator == "pattern" and where and where[0] == "expect" and where[-1] == "value":
            msg = f"{e.instance!r} is not a reference; name the value to check, such as ${{tasks.<name>.counts}}"
        elif e.validator == "pattern" and len(where) == 4 and where[0] == "expect" and where[2] == "only_keys":
            msg = f"{e.instance!r} is not a bitstring; only_keys lists the allowed outcomes, such as [\"00\", \"11\"]"
        elif e.validator == "anyOf" and where and where[-1] in COUNTS + ("precision",) and not isinstance(e.instance, dict):
            kind = "precision" if where[-1] == "precision" else "count"
            msg = f"{e.instance!r} is not {_TAKES[kind]}, or a reference such as ${{inputs.{where[-1]}}}"
        elif e.validator == "anyOf" and len(where) == 3 and where[0] == "circuits" and where[-1] in ("qubits", "clbits"):
            msg = (f"{e.instance!r} is not a whole number of at least 1, named registers such as "
                   "{data: 3, ancilla: 1}, or a reference")
        elif e.validator == "oneOf":
            keys = [s["required"][0] for s in e.validator_value if "required" in s]
            present = [k for k in keys if isinstance(e.instance, dict) and k in e.instance]
            if set(keys) == set(VERBS):
                msg = (f"a task has exactly one verb ({', '.join(VERBS)})"
                       + (f"; found {present}" if present else "; found none"))
                if not present and isinstance(e.instance, dict):
                    for key in e.instance:
                        close = difflib.get_close_matches(str(key), VERBS, n=1)
                        if close:
                            msg += f" (did you mean '{close[0]}' instead of '{key}'?)"
                            break
            elif keys and where and where[0] == "expect":
                msg = (f"an expectation has one comparison ({', '.join(keys)})"
                       + (f"; found {present}" if present else "; found none"))
            elif keys:
                msg = f"needs exactly one of {keys}" + (f", found {present}" if present else ", found none")
        elif e.validator == "not" and list(e.absolute_path) == ["target"]:
            msg = "name a simulator or a backend, not both"
        elif e.validator == "additionalProperties" and isinstance(e.instance, dict):
            allowed = set(e.schema.get("properties", {}))
            bad = [k for k in e.instance if k not in allowed and not str(k).startswith("x-")]
            hints = []
            for k in bad:
                close = difflib.get_close_matches(str(k), allowed, n=1)
                hints.append(f"'{k}'" + (f" (did you mean '{close[0]}'?)" if close else ""))
            msg = f"unknown key {', '.join(hints)}; allowed: {sorted(allowed)}"
        elif e.validator == "enum" and list(e.absolute_path) == ["qwl"]:
            msg = f"this compiler reads QWL 0.3, not {e.instance!r}"
        elif e.validator == "pattern" and e.schema.get("pattern") == "^[a-z][a-z0-9_]*$":
            msg = (f"'{e.instance}' is not a valid name; use lowercase letters, digits and underscores, "
                   "starting with a letter")
        elif e.validator == "pattern" and list(e.absolute_path) == ["name"]:
            msg = f"'{e.instance}' is not a valid workload name; use lowercase letters, digits, '-' and '_'"
        elif len(msg) > 300:
            msg = msg[:300] + "..."
        out.append(f"{path}: {msg}")
    return out


def _model_check(model, options):
    """Type- and range-check options with the installed qiskit-ibm-runtime, when there is one."""
    try:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from qiskit_ibm_runtime import options_models
        cls = getattr(options_models, _MODEL_NAMES[model])
    except Exception:
        return None                      # not installed: the name snapshot is all we have
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls(**options)
    except Exception as exc:
        lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip() and "For further information" not in ln]
        return "rejected by the installed qiskit-ibm-runtime: " + "; ".join(lines[1:] or lines)[:400]
    return None


def _check_options(verb, options, where, errors):
    model = OPTION_MODEL[verb]
    tree = _OPTIONS["models"][model]

    def walk(node, opts, path):
        if whole_ref(opts) is not None:
            return
        if not isinstance(opts, dict):
            errors.append(f"{path}: expected a mapping of options")
            return
        for k, v in opts.items():
            if k not in node:
                close = difflib.get_close_matches(str(k), node, n=1)
                errors.append(f"{path}.{k}: not an option of the {model} primitive "
                              f"(qiskit-ibm-runtime {_OPTIONS['qiskit_ibm_runtime']})"
                              + (f"; did you mean '{close[0]}'?" if close else f"; options here: {sorted(node)}"))
                continue
            spec = node[k]
            if "fields" in spec:
                walk(spec["fields"], v, f"{path}.{k}")
            elif spec.get("choices") and whole_ref(v) is None and not isinstance(v, (list, dict)):
                if v not in spec["choices"]:
                    errors.append(f"{path}.{k}: {v!r} is not one of {spec['choices']}")

    before = len(errors)
    walk(tree, options, where)
    if len(errors) == before and options and not find_refs(options):
        problem = _model_check(model, options)
        if problem:
            errors.append(f"{where}: {problem}")


RANGE_KEYS = {"from", "to", "points", "step", "spacing"}


def _check_range(v, where, errors, inputs=None):
    extra = set(v) - RANGE_KEYS
    if extra or "from" not in v or "to" not in v or ("points" in v) == ("step" in v):
        errors.append(f"{where}: a range is written {{from, to, points}} or {{from, to, step}}"
                      + (f"; unknown key(s) {sorted(map(str, extra))}" if extra else ""))
        return
    if v.get("spacing", "even") not in ("even", "log"):
        errors.append(f"{where}.spacing: 'even' (the default) or 'log'")
    elif v.get("spacing") == "log" and "step" in v:
        errors.append(f"{where}: log spacing is given by 'points', not 'step'")
    now = {k: _check_number(v[k], f"{where}.{k}", errors, inputs) for k in ("from", "to", "step", "points") if k in v}
    points, step = now.get("points"), now.get("step")
    if points is not None and not (float(points).is_integer() and points >= 1):
        errors.append(f"{where}.points: {points!r} is not a whole number of at least 1")
    if step == 0:
        errors.append(f"{where}.step: a step of 0 never gets from 'from' to 'to'")
    elif step is not None and now["from"] is not None and now["to"] is not None and (now["to"] - now["from"]) / step < 0:
        errors.append(f"{where}: a step of {step!r} leads away from 'to'; give it the sign of the direction "
                      "from 'from' to 'to'")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _calc(text):
    """The number a constant expression (numbers, pi, + - * / **, parentheses) works out to, or None."""
    import ast
    ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
           ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: float(a) ** float(b)}

    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id == "pi":
            return math.pi
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -ev(node.operand) if isinstance(node.op, ast.USub) else ev(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.left), ev(node.right))
        raise ValueError(text)

    try:
        value = ev(ast.parse(text.strip(), mode="eval").body)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
        return None
    return value if _is_number(value) else None


def _number_now(value, inputs):
    """What a number written in the document works out to with the inputs a run has. None when only the run
    can tell (it comes from a task's result). Raises RefError when it cannot be a number."""
    def of_input(ref):
        if ref.root != "inputs" or len(ref.path) != 1 or ref.head not in inputs:
            return None
        v = inputs[ref.head]["default"]
        if not _is_number(v):
            raise RefError(f"input '{ref.head}' is {v!r}, not a number")
        return v

    if _is_number(value):
        return value
    ref = whole_ref(value)
    if ref is not None:
        return of_input(ref)
    known = True

    def sub(m):
        nonlocal known
        v = of_input(parse_ref(m.group(1)))
        known = known and v is not None
        return f"({v!r})"

    text = REF_RE.sub(sub, value)
    if not known:
        return None
    n = _calc(text)
    if n is None:
        raise RefError(f"'{value}' does not work out to a number")
    return n


def _check_number(value, where, errors, inputs=None):
    """Report a value that is not a number, an expression or a reference; with ``inputs``, also one that
    does not work out to a number. Returns the number, when it is one value and already known."""
    try:
        emit_number(value)
        if inputs is None:
            return None
        if isinstance(value, list):
            for n, x in enumerate(value):
                _check_number(x, f"{where}[{n}]", errors, inputs)
            return None
        return _number_now(value, inputs)
    except RefError as e:
        errors.append(f"{where}: {e}")
        return None


_SUITS = {"count": lambda v: _is_number(v) and float(v).is_integer() and v >= 1,
          "precision": lambda v: _is_number(v) and v > 0,
          "number": _is_number}


def _check_sizes_from_inputs(name, spec, info, inputs, E):
    """A circuit whose number of qubits or of classical bits an input sets: its gates have to fit the size the
    input holds. What is wrong at any size is reported with the gates; this adds what the input's value decides:
    a qubit or a classical bit past the end, a register the circuit then has not, a register measured into
    one of another size."""
    held = {}
    for key in ("qubits", "clbits"):
        ref = whole_ref(spec.get(key))
        if ref is not None and ref.root == "inputs" and len(ref.path) == 1 and ref.head in inputs \
                and _SUITS["count"](inputs[ref.head]["default"]):         # a size that is none is reported as such
            held[key] = (ref.head, int(inputs[ref.head]["default"]))
    if not held:
        return

    def problems(keys):
        return analyze_circuit(name, {**spec, **{k: held[k][1] for k in keys}}).problems

    known = set(info.problems)
    alone = {k: set(problems([k])) for k in held} if len(held) > 1 else {}
    for problem in problems(list(held)):
        if problem in known:
            continue
        decides = [k for k in held if problem in alone.get(k, ())][:1] or list(held)
        given = " and ".join(dict.fromkeys(f"input '{held[k][0]}' at {held[k][1]}" for k in decides))
        where, _, said = problem.partition(": ")
        E(f"{where}: with {given}, {said}")


def _check_ops_inputs(where, ops, inputs, E):
    """The inputs the gates of a circuit use: each has to exist; one inside an angle has to be a number,
    one that counts the rounds of a 'for' a whole number, and one that is the duration of a delay a
    duration Qiskit takes."""
    def suits(ref, kind, at):
        if ref.root != "inputs" or len(ref.path) != 1 or ref.head not in inputs:
            return
        value = inputs[ref.head]["default"]
        whole = _is_number(value) and float(value).is_integer()
        if not (whole if kind == "for" else _is_number(value)):
            E(f"{at}: input '{ref.head}' is {value!r}, and "
              + ("'for' takes a whole number of rounds" if kind == "for" else "an angle takes a number"))

    def walk(ops, at):
        for n, op in enumerate(ops if isinstance(ops, list) else []):
            if not isinstance(op, dict):
                continue
            here = f"{at}[{n}]"
            for key in op:
                if key in ("if", "then", "else", "for", "while", "do", "box", "annotations"):
                    continue
                for ref in find_refs(str(key)):
                    suits(ref, "angle", here)
            if "for" in op and whole_ref(op["for"]) is not None:
                suits(whole_ref(op["for"]), "for", here)
            delay = op.get("delay")
            if isinstance(delay, dict) and isinstance(delay.get("duration"), str) and whole_ref(delay["duration"]) is not None:
                ref = whole_ref(delay["duration"])
                if ref.root == "inputs" and len(ref.path) == 1 and ref.head in inputs:
                    problem = delay_duration_problem(inputs[ref.head]["default"], delay.get("unit", "dt"))
                    if problem:
                        E(f"{here}: input '{ref.head}' is {inputs[ref.head]['default']!r}, and {problem}")
            for body in ("then", "else", "do", "box"):
                if body in op:
                    walk(op[body], f"{here}.{body}")

    try:
        refs = find_refs(ops)
    except RefError:
        return                      # a reference that cannot be read is reported where the gates are checked
    for head in sorted({r.head for r in refs if r.root == "inputs" and r.head not in inputs}, key=str):
        E(f"{where}: ${{inputs.{head}}} - no input '{head}'")
    walk(ops, where)


def _check_input_numbers(surface, inputs, E):
    """A count, a precision or a threshold given by ${inputs.name}: the input's value has to be one.
    The schema checks a number written in place; this checks the one a run is given."""
    def look(holder, key, kind, where):
        ref = whole_ref(holder.get(key))
        if ref is None or ref.root != "inputs" or len(ref.path) != 1 or ref.head not in inputs:
            return
        value = inputs[ref.head]["default"]
        if not _SUITS[kind](value):
            E(f"{where}.{key}: input '{ref.head}' is {value!r}, and {key} takes {_TAKES[kind]}")

    def walk(tasks):
        for name, t in tasks.items():
            where = f"tasks.{name}"
            for key in COUNTS:
                look(t, key, "count", where)
            look(t, "precision", "precision", where)
            verb = next((v for v in VERBS if v in t), None)
            if isinstance(t.get(verb), list):
                for n, item in enumerate(t[verb]):
                    if isinstance(item, dict):
                        for key in COUNTS:
                            look(item, key, "count", f"{where}.{verb}[{n}]")
            if isinstance(t.get("until"), dict):
                for key in THRESHOLDS:
                    look(t["until"], key, "number", f"{where}.until")
            if verb == "repeat":
                walk(t["repeat"])

    walk(surface["tasks"])
    for name, c in (surface.get("circuits") or {}).items():
        for key in ("qubits", "clbits"):
            look(c, key, "count", f"circuits.{name}")
        _check_ops_inputs(f"circuits.{name}.ops", c.get("ops"), inputs, E)
    for verb, d in (surface.get("defaults") or {}).items():
        look(d, "shots", "count", f"defaults.{verb}")
        look(d, "precision", "precision", f"defaults.{verb}")


def _points(key, value, info):
    """How many sweep points a bound value has: 0 for a single value, None when only known at run time."""
    if isinstance(value, dict):
        if isinstance(value.get("points"), int):
            return value["points"]
        if all(isinstance(value.get(k), (int, float)) for k in ("from", "to", "step")) and value["step"]:
            return int(math.floor((value["to"] - value["from"]) / value["step"] + 1e-9)) + 1
        return None
    if isinstance(value, list):
        if info is None or not info.params_known:
            return None
        if key in info.vectors:
            return len(value) if any(isinstance(x, list) for x in value) else 0
        return len(value)
    if isinstance(value, str) and whole_ref(value) is not None:
        return None
    return 0


def _check_bind(entry, info: CircuitInfo, where, errors, inputs=None):
    bind, mode = entry.get("bind"), entry.get("sweep")
    if bind is None or whole_ref(bind) is not None:
        if bind is None and info.params_known and info.param_names():
            errors.append(f"{where}: circuit '{info.name}' has parameters {sorted(info.param_names())}; add 'bind'")
        if mode:
            errors.append(f"{where}.sweep: applies to parameter values written under 'bind'")
        return
    for k, v in bind.items():
        at, ref = f"{where}.bind.{k}", whole_ref(v)
        if inputs and ref is not None and ref.root == "inputs" and len(ref.path) == 1 \
                and isinstance(inputs.get(ref.head, {}).get("default"), list):
            v, at = inputs[ref.head]["default"], f"{at}: input '{ref.head}'"      # a list input: a sweep
        given = v                                   # what the vector check looks at: None when only a run can tell
        if whole_ref(v) is not None:
            given = inputs[ref.head]["default"] if inputs and ref.root == "inputs" and len(ref.path) == 1 \
                and ref.head in inputs else None
        if info.params_known and k in info.vectors and given is not None:
            n = info.vectors[k]
            rows = given if isinstance(given, list) and any(isinstance(x, list) for x in given) else [given]
            if not all(isinstance(r, list) and len(r) == n and not any(isinstance(x, list) for x in r) for r in rows):
                errors.append(f"{at}: '{k}' is a vector of {n} parameters; give a list of {n} numbers, or a list of "
                              "such lists for a sweep")
                continue
        if info.params_known and k in info.scalars and isinstance(given, list) and any(isinstance(x, list) for x in given):
            errors.append(f"{at}: '{k}' is one parameter; give a number, or a list of numbers for a sweep")
            continue
        if isinstance(v, dict):
            _check_range(v, at, errors, inputs)
        elif v == []:
            errors.append(f"{at}: the list is empty; give the parameter at least one value")
        else:
            _check_number(v, at, errors, inputs)
    if info.params_known:
        declared = info.param_names()
        for k in bind:
            if k not in declared:
                close = difflib.get_close_matches(str(k), declared, n=1)
                errors.append(f"{where}.bind.{k}: circuit '{info.name}' has no parameter '{k}'"
                              + (f"; did you mean '{close[0]}'?" if close else ""))
        missing = declared - set(bind)
        if missing:
            errors.append(f"{where}.bind: missing values for {sorted(missing)}")
    elif not bind:
        errors.append(f"{where}.bind: empty")
    swept = {k: n for k, n in ((k, _points(k, v, info)) for k, v in bind.items()) if n}
    if mode != "grid" and len(set(swept.values())) > 1:
        sizes = ", ".join(f"{k}: {n}" for k, n in swept.items())
        errors.append(f"{where}.bind: swept parameters advance together and need the same number of points "
                      f"({sizes}); add 'sweep: grid' to run every combination")


def _sweep(bind, info):
    """True if ``bind`` sweeps, False if it binds single values, None if that is only known at run time."""
    if bind is None:
        return False
    if whole_ref(bind) is not None:
        return None
    verdict = False
    for key, value in bind.items():
        n = _points(key, value, info)
        if isinstance(value, dict):
            verdict = True
        elif n is None:
            return None
        elif n:
            verdict = True
    return verdict


def _sweep_shape(entry, info, inputs):
    """The shape of a sample or estimate entry's results with the inputs a run has: () at a single point, (n,) for
    parameters that advance together, one length per swept parameter with 'sweep: grid'. None when only the run
    can tell."""
    bind = entry.get("bind")
    if bind is None:
        return ()
    if whole_ref(bind) is not None or info is None or not info.params_known:
        return None

    def now(value):
        ref = whole_ref(value)
        if ref is not None and ref.root == "inputs" and len(ref.path) == 1 and ref.head in inputs:
            return inputs[ref.head]["default"]
        return value

    sizes = []
    for key, value in bind.items():
        value = {k: now(v) for k, v in value.items()} if isinstance(value, dict) else now(value)
        if isinstance(value, list) and key in info.scalars and any(isinstance(x, list) for x in value):
            return None                                     # a sweep of more than one level, written as nested lists
        n = _points(key, value, info)
        if n is None:
            return None
        if n:
            sizes.append(n)
    if entry.get("sweep") == "grid":
        return tuple(sizes)
    return (sizes[0],) if sizes and len(set(sizes)) == 1 else (() if not sizes else None)


def _check_shape(r, task, a, where, E):
    """Catch references that index a sample/estimate/execute output the wrong way round, or past its end."""
    verb, name = task["type"], task["name"]
    out, rest = r.path[1][1], list(r.path[2:])
    if verb not in ("sample", "estimate", "execute") or out not in ("counts", "samples", "registers", "values", "std_errors"):
        return
    entries = task["items"] if verb == "execute" else task["pubs"]
    if not task["single"]:
        if rest and rest[0][0] != "idx":
            E(f"{where}: {r.text} - task '{name}' {verb}s a list, so '{out}' has one entry per circuit; "
              f"index it first, e.g. ${{tasks.{name}.{out}[0]}}")
            return
        if rest and not -len(entries) <= rest[0][1] < len(entries):
            E(f"{where}: {r.text} - task '{name}' has {len(entries)} circuit(s)")
            return
        entry = entries[rest[0][1]] if rest else None
        rest = rest[1:]
    else:
        entry = entries[0]
    if entry is None or not rest:
        return
    info = a.circuits.get(entry.get("circuit"))
    if verb == "estimate":
        names = entry.get("observables", [])
        kind, key = rest[0]
        if kind == "idx":
            E(f"{where}: {r.text} - '{out}' is keyed by observable name, e.g. "
              f"${{tasks.{name}.{out}.{names[0] if names else '<observable>'}}}")
            return
        if key not in names:
            close = difflib.get_close_matches(str(key), names, n=1)
            E(f"{where}: {r.text} - task '{name}' has no observable '{key}'"
              + (f"; did you mean '{close[0]}'?" if close else f"; it has {names}"))
            return
    elif verb == "sample" and out in ("counts", "samples") and rest[0][0] == "idx" \
            and _sweep(entry.get("bind"), info) is False:
        what = "the histogram itself" if out == "counts" else "the BitArray itself"
        E(f"{where}: {r.text} - this circuit is run at a single point, so '{out}' is {what}, not a list; "
          f"drop the [{rest[0][1]}]")
        return
    if verb == "execute":
        return
    indexes = rest if out in ("counts", "samples") else rest[1:]       # values, std_errors, registers: a name first
    shape = _sweep_shape(entry, info, a.doc.get("inputs") or {})
    for level, (size, (kind, i)) in enumerate(zip(shape or (), indexes)):
        if kind != "idx":
            return
        if not -size <= i < size:
            grid = f" along swept level {level + 1}" if len(shape) > 1 else ""
            E(f"{where}: {r.text} - task '{name}' has {size} sweep point(s){grid} with the inputs this run has, "
              f"so the index runs from {-size} to {size - 1}")
            return


def _toposort(names, deps, E, what="tasks"):
    order, done, visiting = [], set(), []

    def visit(n):
        if n in done:
            return
        if n in visiting:
            E(f"{what}: dependency cycle " + " -> ".join(visiting[visiting.index(n):] + [n]))
            return
        visiting.append(n)
        for d in [x for x in names if x in deps.get(n, ())]:
            visit(d)
        visiting.pop()
        done.add(n)
        order.append(n)

    for n in names:
        visit(n)
    return order


# ---------------------------------------------------------------------------
def analyze(surface) -> Analysis:
    a = Analysis(surface=surface)
    a.errors = _schema_errors({k: v for k, v in surface.items() if k != "x-source"})
    if a.errors:
        return a
    doc = a.doc = normalize(surface)
    E, W = a.errors.append, a.warnings.append

    rt = doc.get("runtime") or {"type": "client"}
    a.runtime = rt["type"]
    target = doc["target"]
    sim = target.get("sim")
    qrmi = a.runtime == "slurm" and rt.get("qpu_access", "qrmi") == "qrmi" and (rt.get("qpu") or target.get("backend"))
    explicit_sim = "simulator" in (surface.get("target") or {})
    if qrmi and not explicit_sim:
        a.access = "qrmi"
    elif sim:
        a.access = "ideal" if sim["kind"] == "ideal" else "device"
    else:
        a.access = "cloud"
    fake = bool(sim) and sim["kind"] == "fake"
    inputs, circuits, observables = doc["inputs"], doc.get("circuits") or {}, doc.get("observables") or {}
    mode = target.get("mode", "job")

    # --- inputs ---------------------------------------------------------------
    pytypes = {"integer": int, "number": (int, float), "text": str, "boolean": bool, "list": list}
    for k, p in inputs.items():
        t, d = pytypes.get(p["type"]), p["default"]
        if t and d is not None and (not isinstance(d, t) or (p["type"] in ("integer", "number") and isinstance(d, bool))):
            E(f"inputs.{k}: {d!r} is not {'an' if p['type'][0] in 'ai' else 'a'} {p['type']}")
    _check_input_numbers(surface, inputs, E)

    # --- circuits and observables ----------------------------------------------
    for name, spec in circuits.items():
        info = analyze_circuit(name, spec)
        a.circuits[name] = info
        a.errors.extend(info.problems)
        _check_sizes_from_inputs(name, spec, info, inputs, E)
    for name, spec in observables.items():
        if "paulis" in spec and len({len(k) for k in spec["paulis"]}) > 1:
            E(f"observables.{name}.paulis: labels have different lengths")
        if "sparse" in spec:
            if "num_qubits" not in spec:
                E(f"observables.{name}: 'sparse' terms need 'num_qubits'")
            for n, term in enumerate(spec["sparse"]):
                if len(term[0]) != len(term[1]):
                    E(f"observables.{name}.sparse[{n}]: label '{term[0]}' and qubits {term[1]} differ in length")

    # --- tasks: names -----------------------------------------------------------
    for t, parent in all_tasks(doc):
        name = t["name"]
        if name in a.tasks:
            E(f"tasks.{name}: task names must be unique across the workload, including inside repeats")
            continue
        if name in RESERVED:
            E(f"tasks.{name}: '{name}' is a reference root and cannot name a task")
        a.tasks[name] = t
        a.parent[name] = parent["name"] if parent else None
    types = {t["type"] for t in a.tasks.values()}
    has_quantum = bool(types & QUANTUM)

    # --- target -----------------------------------------------------------------
    any_dry = bool(target.get("dry_run")) or any(t.get("dry_run") for t in a.tasks.values())
    if any_dry and mode == "session":
        E("target.mode: IBM dry runs run in job and batch modes only, not in a session")
    if any_dry and a.access == "ideal":
        E("target: a dry run prices a job on an IBM backend; there is nothing to price on the ideal simulator")
    if any_dry and a.access == "qrmi":
        E("target: dry runs are not available through QRMI")
    if str(target.get("backend", "")).startswith("mock_") and a.access == "cloud" and not target.get("dry_run"):
        W("target.backend: a mock device returns random data, so every quantum task will run as a dry run")
    if target.get("calibration_id") and target.get("backend") == "least_busy":
        E("target.calibration_id: needs a named backend, not least_busy")
    if target.get("min_qubits") and target.get("backend") not in (None, "least_busy"):
        W("target.min_qubits: only used with backend: least_busy")
    if sim and (target.get("calibration_id") or target.get("use_fractional_gates")):
        W("target: calibration_id and use_fractional_gates apply to IBM backends, not to a simulator")
    if target.get("max_time") and mode == "job":
        W("target.max_time: only applies to batch and session modes")
    if a.access == "ideal" and any("options" in t or (t["type"] in ("estimate", "minimize") and "precision" in t)
                                   for t in a.tasks.values()):
        W("target: the ideal simulator is noiseless and returns exact expectation values, so 'options' and "
          "'precision' are not applied; they take effect on a device simulator or a backend")

    for verb, d in (surface.get("defaults") or {}).items():
        for key in d:
            if key not in DEFAULTS_USED[verb]:
                W(f"defaults.{verb}.{key}: not used; {'an' if verb[0] in 'aeiou' else 'a'} '{verb}' task takes "
                  f"{' and '.join(DEFAULTS_USED[verb])} from 'defaults'")

    # --- tasks: verbs -----------------------------------------------------------
    def need_circuit(cname, where):
        if cname not in circuits:
            close = difflib.get_close_matches(cname, circuits, n=1)
            E(f"{where}: no circuit named '{cname}'" + (f"; did you mean '{close[0]}'?" if close else ""))
            return None
        return a.circuits[cname]

    def need_observable(oname, where):
        if oname not in observables:
            close = difflib.get_close_matches(oname, observables, n=1)
            E(f"{where}: no observable named '{oname}'" + (f"; did you mean '{close[0]}'?" if close else ""))
            return None
        return observables[oname]

    def obs_width(spec):
        if "paulis" in spec:
            return len(next(iter(spec["paulis"])))
        if "file" in spec:
            try:
                base = pathlib.Path(doc.get("x-source", ".")).parent
                return int(json.loads((base / spec["file"]).read_text())["num_qubits"])
            except (OSError, ValueError, KeyError, TypeError):
                return None
        return spec["num_qubits"] if isinstance(spec.get("num_qubits"), int) else None

    for name, t in a.tasks.items():
        verb, where = t["type"], f"tasks.{name}"
        opts = t.get("options") or {}
        if "options" in t and verb in OPTION_MODEL:
            _check_options(verb, t["options"], f"{where}.options", a.errors)
        dd = opts.get("dynamical_decoupling") if isinstance(opts, dict) else None
        if isinstance(dd, dict) and dd.get("enable") is True and a.access == "device" and not fake:
            E(f"{where}.options.dynamical_decoupling: needs gate durations, which the plain Aer simulator does "
              "not have; use a fake backend (--simulator FakeManilaV2) or a backend")
        tw = opts.get("twirling") if isinstance(opts, dict) else None
        if isinstance(tw, dict) and tw.get("enable_gates") is True and target.get("use_fractional_gates"):
            W(f"{where}.options.twirling: with fractional gates, gate twirling of rzz/rx layers is only "
              "supported by samplomatic for the local_pauli group; expect a build error otherwise")
        entries = t.get("pubs") or t.get("items") or []
        at = (lambda n: where) if t.get("single") else (lambda n: f"{where}.{verb}[{n}]")  # noqa: E731
        if t.get("single") is False:
            for key in ("bind", "observables", "randomizations", "shape", "samplex_arguments", "as", "chunk_size"):
                if key in (surface_task(surface, a, name) or {}):
                    E(f"{where}.{key}: when '{verb}' is a list, '{key}' belongs inside each entry")

        if verb in ("sample", "estimate", "minimize"):
            for n, c in enumerate([pub["circuit"] for pub in entries] or [t.get("circuit")]):
                if c in a.circuits and a.circuits[c].has_boxes:
                    E(f"{at(n)}: circuit '{c}' is written with 'box' ops, which only 'execute' and 'learn_noise' "
                      "run; use the circuit-level 'boxing' option to keep one circuit usable by every verb")

        if verb == "sample":
            for n, pub in enumerate(entries):
                info = need_circuit(pub["circuit"], at(n))
                if info:
                    if info.has_measure is False:
                        E(f"{at(n)}: circuit '{info.name}' has no measurements; sampling it returns nothing")
                    _check_bind(pub, info, at(n), a.errors, inputs)
        elif verb == "estimate":
            for n, pub in enumerate(entries):
                info = need_circuit(pub["circuit"], at(n))
                if "observables" not in pub:
                    E(f"{at(n)}: 'estimate' needs 'observables'")
                names = pub.get("observables", [])
                for oname in names:
                    o = need_observable(oname, f"{at(n)}.observables")
                    if o and info and info.n_qubits is not None and obs_width(o) not in (None, info.n_qubits):
                        E(f"{at(n)}: observable '{oname}' acts on {obs_width(o)} qubits but circuit "
                          f"'{info.name}' has {info.n_qubits}")
                if len(set(names)) != len(names):
                    E(f"{at(n)}.observables: an observable is listed twice; results are keyed by observable name")
                if info:
                    _check_bind(pub, info, at(n), a.errors, inputs)
                    if info.uses_loops:
                        E(f"{at(n)}: circuit '{info.name}' uses for/while loops, which only 'sample' and 'execute' run")
                    elif info.dynamic and a.access == "ideal":
                        E(f"{at(n)}: the ideal simulator estimates from the statevector, so circuit "
                          f"'{info.name}' cannot branch on measurements there; {_DEVICE_HINT}")
        elif verb == "execute":
            if a.access == "ideal":
                E(f"{where}: 'execute' drives the IBM Executor, which the ideal simulator does not model; {_DEVICE_HINT}")
            for n, item in enumerate(entries):
                info = need_circuit(item["circuit"], at(n))
                if not info:
                    continue
                kind = item.get("as", "auto")
                samplex = kind == "samplex" or (kind == "auto" and info.boxed)
                if kind == "samplex" and not info.boxed and info.source == "ops":
                    E(f"{at(n)}: 'as: samplex' needs a boxed circuit; add 'boxing' to circuit '{info.name}' or "
                      "write box ops")
                if not samplex:
                    for k in ("randomizations", "shape", "samplex_arguments"):
                        if k in item:
                            E(f"{at(n)}.{k}: only applies to boxed circuits; '{info.name}' is not boxed")
                if "randomizations" in item and "shape" in item:
                    E(f"{at(n)}: give 'randomizations' or 'shape', not both")
                _check_bind(item, info, at(n), a.errors, inputs)
            env = opts.get("environment") if isinstance(opts, dict) else None
            for v in (opts.get("max_execution_time") if isinstance(opts, dict) else None,
                      env.get("max_execution_time") if isinstance(env, dict) else None):
                if isinstance(v, int) and not 1 <= v <= 10800:
                    E(f"{where}.options: max_execution_time must be within 1..10800 seconds for the Executor")
        elif verb == "learn_noise":
            for n, cname in enumerate(t["circuits"]):
                info = need_circuit(cname, where)
                if info and not info.boxed and info.source == "ops":
                    E(f"{where}: noise learning works on twirled boxes; add 'boxing' (with inject_noise_targets) "
                      f"to circuit '{cname}'")
                if info and info.has_boxing and circuits[cname]["boxing"].get("inject_noise_targets", "none") == "none":
                    E(f"{where}: circuit '{cname}' boxing has inject_noise_targets: none, so no box carries a "
                      "noise reference to learn")
            if a.local and not fake:
                E(f"{where}: noise learning needs a device with fixed qubits; locally, use a fake backend "
                  "(--simulator FakeManilaV2)")
            if t.get("implementation", "client") == "server" and a.local:
                E(f"{where}: the server-side noise learner does not run on a simulator; use implementation: client")
            if a.access == "qrmi":
                E(f"{where}: noise learning is not supported through QRMI by this compiler; use "
                  "runtime.qpu_access: cloud")
        elif verb == "calibrate":
            if mode != "session":
                E(f"{where}: calibration can only be requested inside a session; set target.mode: session")
            if a.access != "cloud":
                E(f"{where}: calibration needs an IBM backend reached through IBM Quantum Compute Service")
        elif verb == "minimize":
            info = need_circuit(t["circuit"], f"{where}.circuit")
            o = need_observable(t["observable"], where)
            if info and info.params_known and not info.param_names():
                E(f"{where}: circuit '{info.name}' has no parameters to optimise")
            if info and info.uses_loops:
                E(f"{where}: circuit '{info.name}' uses for/while loops, which only 'sample' and 'execute' run")
            elif info and info.dynamic and a.access == "ideal":
                E(f"{where}: the ideal simulator estimates from the statevector, so circuit "
                  f"'{info.name}' cannot branch on measurements there; {_DEVICE_HINT}")
            if info and isinstance(t["initial"], list) and info.params_known:
                n = len(info.scalars) + sum(info.vectors.values())
                if len(t["initial"]) != n:
                    E(f"{where}.initial: {len(t['initial'])} values for {n} circuit parameters")
            if isinstance(t["initial"], list):
                for n, x in enumerate(t["initial"]):
                    _check_number(x, f"{where}.initial[{n}]", a.errors, inputs)
            elif isinstance(t["initial"], dict):
                for k in ("low", "high"):
                    if k in t["initial"]["random"]:
                        _check_number(t["initial"]["random"][k], f"{where}.initial.random.{k}", a.errors, inputs)
            if o and info and info.n_qubits is not None and obs_width(o) not in (None, info.n_qubits):
                E(f"{where}: observable '{t['observable']}' acts on {obs_width(o)} qubits but the circuit has "
                  f"{info.n_qubits}")
            if mode == "job" and a.access in ("cloud", "qrmi"):
                W(f"{where}: an optimisation queues once per evaluation in job mode; consider target.mode: session")
        elif verb == "compute":
            root = t["call"].split(":")[0].split(".")[0]
            if root in KNOWN_PACKAGES:
                a.packages[KNOWN_PACKAGES[root]] = ""
        elif verb == "launch":
            if t.get("mpi") and a.runtime == "managed_workflow" and (t.get("resources") or {}).get("nodes", 1) > 1:
                E(f"{where}: managed workflows run each job on a single node")
        elif verb == "invoke":
            if a.runtime == "managed_workflow":
                E(f"{where}: an invoke task cannot run inside a managed workflow: IBM's managed jobs reach only "
                  "IBM's private network, and the Functions catalog client connects to its public hosts, so the "
                  "call would hang there. Call the function from a workload run from here, before or after the "
                  "workflow")
            if t["service"] == "catalog" and "/" not in t["function"]:
                E(f"{where}.invoke: a catalog function is named provider/title; for a managed workflow you "
                  "uploaded add service: managed_workflow")
            if a.local:
                W(f"{where}: this task calls IBM Quantum Platform even though the target is a local simulator")
        elif verb == "repeat":
            for k in (t.get("update") or {}):
                if k not in (t.get("state") or {}):
                    E(f"{where}.update.{k}: not declared under 'state'")
            until = t.get("until")
            if isinstance(until, dict):
                ops = set(until) - {"value", "change_in"}
                if "change_in" in until and ops != {"below"}:
                    E(f"{where}.until: 'change_in' is compared with 'below'")
                if "value" in until and len(ops) != 1:
                    E(f"{where}.until: 'value' needs one of below, at_most, above, at_least, equals")
        if t.get("dry_run") and a.access == "ideal":
            pass  # reported once under target
        if "resources" in t and a.runtime == "client":
            W(f"{where}.resources: ignored by the client runtime; they apply under slurm and managed_workflow")

    # --- references ---------------------------------------------------------------
    def check_refs(value, where, loop=None, task_dir=False):
        try:
            refs = find_refs(value)
            emit(value)
        except RefError as e:
            E(f"{where}: {e}")
            return set()
        used = set()
        for r in refs:
            if r.root == "inputs":
                if r.head not in inputs:
                    close = difflib.get_close_matches(str(r.head), inputs, n=1)
                    E(f"{where}: {r.text} - no input '{r.head}'" + (f"; did you mean '{close[0]}'?" if close else ""))
            elif r.root == "circuits":
                if r.head not in circuits:
                    E(f"{where}: {r.text} - no circuit '{r.head}'")
                elif len(r.path) > 1 and r.path[1][1] == "boxed" and not a.circuits[r.head].boxed:
                    E(f"{where}: {r.text} - circuit '{r.head}' is not boxed")
            elif r.root == "observables":
                if r.head not in observables:
                    E(f"{where}: {r.text} - no observable '{r.head}'")
            elif r.root == "tasks":
                if r.head not in a.tasks:
                    close = difflib.get_close_matches(str(r.head), a.tasks, n=1)
                    E(f"{where}: {r.text} - no task '{r.head}'" + (f"; did you mean '{close[0]}'?" if close else ""))
                    continue
                outs = TASK_OUTPUTS[a.tasks[r.head]["type"]]
                out = r.path[1][1] if len(r.path) > 1 else None
                if out not in outs:
                    E(f"{where}: {r.text} - a '{a.tasks[r.head]['type']}' task publishes {sorted(outs)}"
                      + (f", not '{out}'" if out else ""))
                else:
                    _check_shape(r, a.tasks[r.head], a, where, E)
                used.add(r.head)
            elif r.root == "task":
                if not task_dir:
                    E(f"{where}: {r.text} - only a 'launch' task has a task directory")
            elif r.root == "loop":
                if loop is None:
                    E(f"{where}: {r.text} - only valid inside a 'repeat' task")
                elif r.head == "state" and (len(r.path) < 2 or r.path[1][1] not in (loop.get("state") or {})):
                    E(f"{where}: {r.text} - not declared under the repeat's 'state'")
        return used

    for name, t in a.tasks.items():
        outer = a.tasks.get(a.parent[name]) if a.parent[name] else None
        where = f"tasks.{name}"
        if t["type"] == "repeat":
            used = check_refs({k: t[k] for k in ("state",) if k in t}, where, outer)
            used |= check_refs({k: t[k] for k in ("update", "until", "max_iterations") if k in t}, where, t)
        else:
            body = {k: v for k, v in t.items() if k not in ("name", "type", "needs", "single")}
            used = check_refs(body, where, outer, task_dir=t["type"] == "launch")
        for n in t.get("needs") or []:
            if n not in a.tasks:
                E(f"{where}.needs: no task '{n}'")
            else:
                used.add(n)
        used.discard(name)
        a.uses[name] = used
    for cname, spec in circuits.items():
        if any(r.root == "tasks" for r in find_refs(spec)):
            E(f"circuits.{cname}: circuits cannot reference task results; pass values through 'bind'")
        check_refs({k: v for k, v in spec.items() if k != "ops"}, f"circuits.{cname}")
    cdeps = {c: {r.head for r in find_refs({k: v for k, v in spec.items() if k != "ops"})
                 if r.root == "circuits" and r.head in circuits} for c, spec in circuits.items()}
    _toposort(list(circuits), cdeps, E, "circuits")
    for key, value in (doc.get("outputs") or {}).items():       # name the entry, so a fix can go straight to it
        check_refs(value, f"outputs.{key}")
    for key, value in observables.items():
        check_refs(value, f"observables.{key}")

    # --- expectations ---------------------------------------------------------------
    named = set()
    for n, entry in enumerate(doc.get("expect") or []):
        where = f"expect[{n}]"
        word = next(k for k in COMPARISONS if k in entry)
        if entry.get("name") in named:
            E(f"{where}.name: '{entry['name']}' names an earlier expectation too; results are reported by name")
        named.add(entry.get("name", where))
        before = len(a.errors)
        check_refs({k: entry[k] for k in ("value", word)}, where)
        if "tolerance" in entry and word != "only_keys":
            E(f"{where}.tolerance: goes with 'only_keys' (the fraction of shots allowed elsewhere); "
              f"'{word}' compares exactly")
        if word in THRESHOLDS:
            _check_number(entry[word], f"{where}.{word}", a.errors, inputs)
        ref = whole_ref(entry["value"])
        if len(a.errors) > before or ref is None or ref.root != "tasks" or ref.head not in a.tasks or len(ref.path) < 2:
            continue
        verb, out = a.tasks[ref.head]["type"], ref.path[1][1]
        histogram = verb in ("sample", "execute") and out in ("counts", "samples", "registers")
        if word == "only_keys" and not histogram and verb not in ("compute", "launch", "invoke"):
            E(f"{where}: only_keys checks a histogram of counts, and {ref.text} is not one; "
              "name the counts of a sample task, such as ${tasks.<name>.counts}")
        elif word in THRESHOLDS and histogram:
            E(f"{where}: {ref.text} is a histogram, not a number, so '{word}' cannot compare it; use "
              "only_keys, or compare a number that a compute task works out from it")

    # --- ordering -------------------------------------------------------------------
    top = [t["name"] for t in doc["tasks"]]
    for name in top:
        members = [name] + a.descendants(name)
        d = set()
        for m in members:
            d |= {a.top(u) for u in a.uses.get(m, ())}
        d.discard(name)
        a.deps[name] = d
    a.order = _toposort(top, a.deps, E)
    depth = {}
    for n in a.order:
        depth[n] = 1 + max((depth.get(d, 0) for d in a.deps[n]), default=0)
    a.layers = [[n for n in a.order if depth[n] == level] for level in sorted(set(depth.values()))]
    for name, t in a.tasks.items():
        if t["type"] != "repeat":
            continue
        inner = [x["name"] for x in t["tasks"]]

        def child(n, loop=name):  # the direct child of this repeat that contains task n, if any
            while n is not None and a.parent.get(n) != loop:
                n = a.parent.get(n)
            return n

        # Inside a repeat, as at the top level, tasks run in the order their references imply.
        inner_deps = {c: set() for c in inner}
        for n in a.descendants(name):
            for u in a.uses.get(n, ()):
                cn, cu = child(n), child(u)
                if cu is not None and cn is not None and cu != cn:
                    inner_deps[cn].add(cu)
        before = len(a.errors)
        order = _toposort(inner, inner_deps, E, what=f"tasks.{name}.repeat")
        if len(a.errors) > before:
            a.errors[-1] += "; a value from the previous iteration is carried in the repeat's 'state'"
        else:
            t["tasks"].sort(key=lambda x: order.index(x["name"]))
        if "until" in t:
            for r in find_refs(t["until"]):
                if r.root == "tasks" and r.head in a.tasks and child(r.head) is None:
                    E(f"tasks.{name}.until: must reference a task inside the repeat")

    # --- placement ------------------------------------------------------------------
    if a.runtime == "slurm":
        if rt.get("coupling", "tight") == "loose":
            for name, t in a.tasks.items():
                if t["type"] == "repeat":
                    E(f"tasks.{name}: a repeat needs the QPU and CPUs in one allocation; use runtime.coupling: tight")
            if mode == "session" and a.access != "qrmi":
                W("target.mode: with loose coupling every task is its own job, so the session is not shared")
        if a.access == "qrmi" and mode != "job":
            W("target.mode: under QRMI the session behaviour is set by the site's QRMI resource configuration; "
              "the workload's mode is not applied")
        if a.access == "qrmi" and target.get("calibration_id"):
            W("target.calibration_id: not applied through QRMI")
    if a.runtime == "managed_workflow":
        for name, t in a.tasks.items():
            wt = (t.get("resources") or {}).get("walltime")
            if wt and seconds(wt) > 86400:
                E(f"tasks.{name}.resources.walltime: managed workflow jobs run for at most 24 hours")
        if a.local:
            W("target: the workflow will simulate inside the managed environment instead of using a QPU")
        _uploads(a, E)

    # --- packages -------------------------------------------------------------------
    pk = a.packages
    pk.setdefault("qiskit", ">=2.3")
    pk.setdefault("numpy", "")
    if has_quantum and a.local:
        pk.setdefault("qiskit-aer", "")
    if (has_quantum and a.access in ("device", "cloud")) or "invoke" in types:
        pk.setdefault("qiskit-ibm-runtime", ">=0.51")   # IBM's managed environment has 0.51.0: same names and options
    if a.access != "ideal" and ("execute" in types or "learn_noise" in types
                                or any(c.needs_samplomatic for c in a.circuits.values())):
        pk.setdefault("samplomatic", ">=0.18")
    if a.access == "ideal" and any(c.has_boxes for c in a.circuits.values()):
        pk.setdefault("samplomatic", ">=0.18")
    if any(t["type"] == "learn_noise" and t.get("implementation", "client") == "client" for t in a.tasks.values()):
        pk.setdefault("qiskit-noise-learning", "")
    if "invoke" in types or a.runtime == "managed_workflow":
        pk.setdefault("qiskit-ibm-catalog", ">=0.22")
    if a.access == "qrmi":
        pk.setdefault("qrmi[ibm]", ">=0.27")      # the release that added ExecutorSampler, ExecutorEstimator, Executor
    if "minimize" in types:
        pk.setdefault("scipy", "")
    if any(c.source in ("qasm3", "qasm_file") for c in a.circuits.values()):
        pk.setdefault("qiskit-qasm3-import", "")
    for spec in list(circuits.values()) + list(observables.values()):
        if "python" in spec:
            root = spec["python"].split(":")[0].split(".")[0]
            if root in KNOWN_PACKAGES:
                pk.setdefault(KNOWN_PACKAGES[root], "")
    for k, v in ((doc.get("requires") or {}).get("python") or {}).items():
        pk[k] = v
    return a


def module_file(base, module):
    """The source file of a Python module the workload names, found without importing it: beside the workload
    (-> its path), or else not there (-> None: an installed one, if any)."""
    parts = module.split(".")
    for candidate in (os.path.join(base, *parts) + ".py", os.path.join(base, *parts, "__init__.py")):
        if os.path.isfile(candidate):
            return candidate
    return None


def python_refs(doc, tasks):
    """-> [(where, module)]: every Python module the workload calls, and where it names it."""
    found = []

    def instructions(where, ops):
        for op in ops if isinstance(ops, list) else []:
            if isinstance(op, dict):
                if isinstance(op.get("instruction"), dict) and ":" in str(op["instruction"].get("python", "")):
                    found.append((where, str(op["instruction"]["python"]).split(":")[0]))
                for body in ("then", "else", "do", "box"):
                    instructions(where, op.get(body))

    for kind in ("circuits", "observables"):
        for name, spec in (doc.get(kind) or {}).items():
            if isinstance(spec, dict) and "python" in spec:
                found.append((f"{kind}.{name}", str(spec["python"]).split(":")[0]))
            if isinstance(spec, dict):
                instructions(f"{kind}.{name}", spec.get("ops"))
    for name, t in tasks.items():
        if t["type"] == "compute" and t.get("call"):
            found.append((f"tasks.{name}", str(t["call"]).split(":")[0]))
    return found


def _uploads(a, E):
    """A managed workflow runs with the files uploaded beside its entrypoint, and IBM keeps the files of earlier
    uploads under the same title. So each file it names has to be there to upload, and each module of its own
    that it calls has to be uploaded: one that was left out would be imported at IBM from whatever is there."""
    doc = a.doc
    if not doc.get("x-source"):
        return
    base = os.path.dirname(os.path.abspath(doc["x-source"]))
    include = [str(r) for r in (doc.get("runtime") or {}).get("include") or []]
    for rel in include:
        if not os.path.exists(os.path.join(base, rel)):
            E(f"runtime.include: '{rel}' was not found beside the workload, so it cannot be uploaded")
    uploaded = [os.path.normpath(r) for r in include]
    for kind in ("circuits", "observables"):
        for name, spec in (doc.get(kind) or {}).items():
            for key in ("qasm_file", "qpy_file", "file"):
                if isinstance(spec, dict) and isinstance(spec.get(key), str) and not os.path.isabs(spec[key]):
                    uploaded.append(os.path.normpath(spec[key]))
                    if not os.path.exists(os.path.join(base, spec[key])):
                        E(f"{kind}.{name}.{key}: '{spec[key]}' was not found beside the workload, so it cannot be "
                          "uploaded")
    told = set()
    for where, module in python_refs(doc, a.tasks):
        source = module_file(base, module)
        if source is None or (where, module) in told:
            continue
        rel = os.path.relpath(source, base)
        if not any(rel == u or rel.startswith(u.rstrip(os.sep) + os.sep) for u in uploaded):
            told.add((where, module))
            E(f"{where}: module '{module}' ({rel}) is beside the workload and is not uploaded with it; add it to "
              "runtime.include, or IBM would run whatever it holds under that name")


def surface_task(surface, a, name):
    """The task as written, wherever it is nested."""
    def find(tasks):
        for n, t in (tasks or {}).items():
            if n == name:
                return t
            if isinstance(t, dict) and isinstance(t.get("repeat"), dict):
                hit = find(t["repeat"])
                if hit is not None:
                    return hit
        return None

    return find(surface.get("tasks"))
