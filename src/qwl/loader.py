"""Read a workload: YAML or JSON -> profiles -> input overrides, then the internal model."""

from __future__ import annotations

import copy
import pathlib
import re

import yaml

from .refs import number_expr

VERBS = ("sample", "estimate", "execute", "learn_noise", "calibrate", "minimize", "compute", "launch",
         "invoke", "repeat")


class QwlError(Exception):
    """A problem with a workload document; ``problems`` holds every finding."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


class _Loader(yaml.SafeLoader):
    """SafeLoader that refuses duplicate keys instead of silently keeping the last one."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            try:
                duplicate = key in seen
            except TypeError:
                continue
            if duplicate:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


# YAML 1.1 (what PyYAML implements) reads 1e-6 as a string; YAML 1.2 and everyone's intuition read a number.
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:[0-9][0-9_]*)(?:\.[0-9_]*)?[eE][-+]?[0-9]+$"),
    list("-+0123456789"))


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise QwlError(f"{path}: {e.strerror}") from None
    try:
        doc = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        hint = ""
        if "${" in text:
            hint = ("\n  hint: a ${...} reference inside {...} or [...] must be quoted, "
                    'for example  args: {sites: "${inputs.sites}"}')
        raise QwlError(f"{path}: not valid YAML: {e}{hint}") from None
    if not isinstance(doc, dict):
        raise QwlError(f"{path}: a workload must be a YAML mapping")
    return doc


def _without_nulls(v):
    if isinstance(v, dict):
        return {k: _without_nulls(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_without_nulls(x) for x in v]
    return copy.deepcopy(v)


def merge(base, over):
    """Profile semantics: mappings merge key by key, any other value replaces, ``null`` removes a key.

    One rule is specific to ``target``: naming a ``backend`` drops an inherited
    ``simulator`` and the reverse, because a target is one or the other.
    """
    if not (isinstance(base, dict) and isinstance(over, dict)):
        return _without_nulls(over)
    out = dict(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        elif k in out:
            out[k] = merge(out[k], v)
        else:
            out[k] = _without_nulls(v)
    if isinstance(over.get("target"), dict) and isinstance(base.get("target"), dict):
        for mine, other in (("backend", "simulator"), ("simulator", "backend")):
            if mine in over["target"] and other not in over["target"]:
                out["target"].pop(other, None)
    return out


def _coerce(text):
    try:
        return yaml.load(text, Loader=_Loader)
    except yaml.YAMLError:
        return text


class Sets(dict):
    """Input overrides from --set: parsed values, plus the text as typed (for inputs that are strings)."""

    def __init__(self):
        super().__init__()
        self.text = {}


def parse_sets(pairs):
    out = Sets()
    for pair in pairs or []:
        if "=" not in pair:
            raise QwlError(f"--set expects name=value, got '{pair}'")
        k, v = pair.split("=", 1)
        out[k.strip()] = _coerce(v)
        out.text[k.strip()] = v
    return out


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _override(name, old, new, text):
    """The value --set gives an input, checked against the kind of value the workload wrote.
    A number input also takes a number written as an expression, such as pi/3."""
    if isinstance(old, str) and number_expr(old) is None:
        return text if text is not None else str(new)
    if isinstance(old, bool) and not isinstance(new, bool):
        raise QwlError(f"--set {name}: expected true or false, got {new!r}")
    if (_is_number(old) or isinstance(old, str)) and not _is_number(new):
        value = number_expr(text if text is not None else new)
        if value is None:
            raise QwlError(f"--set {name}: expected a number, got {new!r} (an expression such as pi/3 also works)")
        return value
    return new


def load(path, profiles=(), sets=None, backend=None, simulator=None):
    """Read ``path``, apply profiles in order, then --backend/--simulator and --set. Returns the document
    as the author would have written it; ``qwl.validate.analyze`` checks it and builds the model."""
    path = pathlib.Path(path)
    doc = _read(path)
    for p in profiles or ():
        doc = merge(doc, _read(p))
    if backend and simulator:
        raise QwlError("give --backend or --simulator, not both")
    if backend:
        doc = merge(doc, {"target": {"backend": backend}} if "target" in doc else {"target": {"backend": backend}})
    if simulator:
        doc = merge(doc, {"target": {"simulator": simulator}})
    sets = sets or {}
    inputs = doc.get("inputs") if isinstance(doc.get("inputs"), dict) else {}
    unknown = [k for k in sets if k not in inputs]
    if unknown:
        raise QwlError([f"--set {k}: the workload declares no input '{k}'" for k in unknown])
    for k, v in sets.items():
        text = getattr(sets, "text", {}).get(k)
        if isinstance(inputs[k], dict) and "default" in inputs[k]:
            inputs[k] = {**inputs[k], "default": v}      # a declared type is checked by the validator
        else:
            inputs[k] = _override(k, inputs[k], v, text)
    doc["x-source"] = str(path)
    return doc


# ---------------------------------------------------------------------------
# The internal model: one regular shape for the validator and the generator.
# ---------------------------------------------------------------------------
def _input_value(value, declared=None):
    """An input's value as the model holds it: a number written as an expression (pi/3, 2**10)
    becomes that number, for an input declared integer or number or one with no declared type.
    A whole number from a division (4/2) is kept as an integer for an integer input."""
    if not isinstance(value, str) or declared not in (None, "number", "integer"):
        return value
    n = number_expr(value)
    if n is None:
        return value
    if declared == "integer" and isinstance(n, float) and n.is_integer():
        return int(n)
    return n


def _ptype(v):
    for name, t in (("boolean", bool), ("integer", int), ("number", float), ("text", str), ("list", list)):
        if isinstance(v, t):
            return name
    return "any"


def verb_of(task):
    return next((v for v in VERBS if isinstance(task, dict) and v in task), None)


def _listed(value):
    return (value, False) if isinstance(value, list) else ([value], True)


def _task(name, task, defaults):
    verb = verb_of(task)
    t = {"name": name, "type": verb}
    for key in ("description", "needs", "shots", "precision", "options", "dry_run", "resources"):
        if key in task:
            t[key] = copy.deepcopy(task[key])
    d = defaults.get(verb) or {}
    for key in ("shots", "precision"):
        if key in d and key not in t:
            t[key] = d[key]
    if "options" in d:
        t["options"] = merge(d["options"], t.get("options", {}))
    obj = task[verb]
    if verb == "sample":
        items, t["single"] = _listed(obj)
        t["pubs"] = [{"circuit": i} if isinstance(i, str) else dict(i) for i in items]
        if t["single"]:
            for key in ("bind", "sweep"):
                if key in task:
                    t["pubs"][0][key] = task[key]
    elif verb == "estimate":
        items, t["single"] = _listed(obj)
        t["pubs"] = []
        for i in items:
            pub = {"circuit": i} if isinstance(i, str) else dict(i)
            if t["single"]:
                for key in ("observables", "bind", "sweep"):
                    if key in task:
                        pub[key] = task[key]
            if isinstance(pub.get("observables"), str):
                pub["observables"] = [pub["observables"]]
            t["pubs"].append(pub)
    elif verb == "execute":
        items, t["single"] = _listed(obj)
        t["items"] = [{"circuit": i} if isinstance(i, str) else dict(i) for i in items]
        if t["single"]:
            for key in ("as", "bind", "sweep", "randomizations", "shape", "samplex_arguments", "chunk_size"):
                if key in task:
                    t["items"][0][key] = task[key]
        for key in ("meas_level", "noise_maps"):
            if key in task:
                t[key] = task[key]
    elif verb == "learn_noise":
        t["circuits"], _ = _listed(obj)
        if "implementation" in task:
            t["implementation"] = task["implementation"]
    elif verb == "minimize":
        t["observable"] = obj
        for key in ("circuit", "initial", "optimizer"):
            if key in task:
                t[key] = task[key]
    elif verb == "compute":
        t["call"], t["args"] = obj["python"], task.get("args") or {}
    elif verb == "launch":
        t["run"] = list(obj)
        for key in ("files", "stdin", "env", "mpi", "capture", "timeout"):
            if key in task:
                t[key] = task[key]
    elif verb == "invoke":
        t["function"], t["args"] = obj, task.get("args") or {}
        t["service"] = task.get("service", "catalog")
    elif verb == "repeat":
        t["tasks"] = [_task(n, x, defaults) for n, x in obj.items()]
        for key in ("max_iterations", "state", "update", "until"):
            if key in task:
                t[key] = task[key]
    return t


def normalize(doc):
    """Surface document (already schema-valid) -> internal model."""
    m = {k: copy.deepcopy(v) for k, v in doc.items() if k not in ("tasks", "inputs", "target", "qwl")}
    m["qwl"] = str(doc["qwl"])
    m["inputs"] = {}
    for k, v in (doc.get("inputs") or {}).items():
        if isinstance(v, dict) and "default" in v:
            d = _input_value(v["default"], v.get("type"))
            m["inputs"][k] = {"type": v.get("type", _ptype(d)), "default": d}
        else:
            d = _input_value(v)
            m["inputs"][k] = {"type": _ptype(d), "default": d}
    target = copy.deepcopy(doc.get("target") or {})
    sim = target.pop("simulator", None)
    if "backend" not in target:
        if sim in (None, "ideal"):
            target["sim"] = {"kind": "ideal"}
        elif sim == "aer":
            target["sim"] = {"kind": "aer", "aer": {}}
        elif isinstance(sim, str):
            target["sim"] = {"kind": "fake", "fake": sim}
        else:
            target["sim"] = {"kind": "aer", "aer": sim["aer"]}
    m["target"] = target
    m["tasks"] = [_task(n, t, doc.get("defaults") or {}) for n, t in doc["tasks"].items()]
    return m


def all_tasks(model):
    """Every task of the model, depth first, as (task, enclosing repeat or None)."""
    out = []

    def walk(tasks, parent):
        for t in tasks or []:
            out.append((t, parent))
            if t["type"] == "repeat":
                walk(t["tasks"], t)

    walk(model.get("tasks"), None)
    return out
