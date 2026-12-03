"""Regenerate src/qwl/data/options.json from the installed qiskit-ibm-runtime.

The snapshot lists every option of the primitives: its name, and for each
option the kind of value it takes (type, literal choices, limits, default).
`qwl validate` uses the names and choices to catch misspelled options without
Qiskit installed; the workload bench (tools/bench) builds its option editors
from the whole of it.
Run after upgrading qiskit-ibm-runtime:  python tools/snapshot_options.py

An option is described as
    {"fields": {...}}                        a group of options
    {"type": "boolean"}
    {"type": "integer" | "number", "min": a, "above": b, "max": c, "below": d}
    {"type": "text", "pattern": "..."}
    {"type": "choice", "choices": [...]}
    {"type": "list", "items": {...}, "min_items": n, "or_one": true}
    {"type": "mapping"}                      free-form keys
    {"type": "object"}                       a Python object; in a workload, a reference
plus "or": [...] for literal alternatives such as "auto", "nullable": true where
None is accepted, and "default" where the model has a plain one.
"""
import json
import pathlib
import types
import typing
import warnings
from collections.abc import Sequence

MODELS = {"sampler": "SamplerOptions", "estimator": "EstimatorOptions", "executor": "ExecutorOptions",
          "noise_learner": "NoiseLearnerV3Options", "calibrate": "CalibratorOptions"}

# What the models' own validator functions add to the annotations. A function
# that is not listed stops the snapshot, so a new rule is not missed silently.
VALIDATORS = {"at_least_two_noise_factors": {"min_items": 2},
              "warn_max_execution_time": {}}        # warns only

PATH = pathlib.Path(__file__).resolve().parents[1] / "src/qwl/data/options.json"


def _submodel(ann):
    if hasattr(ann, "model_fields"):
        return ann
    for a in typing.get_args(ann):
        m = _submodel(a)
        if m:
            return m
    return None


def _limits(metadata, out):
    for m in metadata:
        for attr, key in (("ge", "min"), ("gt", "above"), ("le", "max"), ("lt", "below"), ("pattern", "pattern"),
                          ("min_length", "min_items")):
            v = getattr(m, attr, None)
            if v is not None:
                out[key] = v
        func = getattr(m, "func", None)
        if func is not None:
            if func.__name__ in VALIDATORS:
                out.update(VALIDATORS[func.__name__])
            else:
                out.setdefault("unknown_validators", []).append(func.__name__)
        if hasattr(m, "metadata"):                 # a FieldInfo inside Annotated[...]
            _limits(m.metadata, out)


def describe(ann, metadata=()):
    """The catalog entry for one annotation."""
    out = _describe(ann, metadata)
    unknown = out.pop("unknown_validators", None)
    if unknown and out["type"] != "object":        # an object is not written in a workload, so its rules do not matter
        raise SystemExit(f"unknown validator {unknown[0]}: describe it in VALIDATORS")
    return out


def _describe(ann, metadata=()):
    out = {}
    while typing.get_origin(ann) is typing.Annotated:
        ann, *meta = typing.get_args(ann)
        _limits(meta, out)
    _limits(metadata, out)
    origin = typing.get_origin(ann)
    if origin in (typing.Union, types.UnionType):
        args = list(typing.get_args(ann))
        if type(None) in args:
            out["nullable"] = True
            args.remove(type(None))
        literals = [a for a in args if typing.get_origin(a) is typing.Literal]
        others = [a for a in args if typing.get_origin(a) is not typing.Literal]
        if not others:
            out.update(type="choice", choices=[c for a in literals for c in typing.get_args(a)])
            return out
        if len(others) != 1:
            raise SystemExit(f"cannot describe {ann}")
        inner = _describe(others[0])
        if literals:
            values = [c for a in literals for c in typing.get_args(a)]
            if inner.get("type") == "list" and inner["items"].get("choices") == values:
                inner["or_one"] = True             # one value, or a list of them
            else:
                inner["or"] = values
        inner.update(out)
        return inner
    if origin is typing.Literal:
        out.update(type="choice", choices=list(typing.get_args(ann)))
    elif ann is bool:
        out["type"] = "boolean"
    elif ann is int:
        out["type"] = "integer"
    elif ann is float:
        out["type"] = "number"
    elif ann is str:
        out["type"] = "text"
    elif ann is dict or origin is dict:
        out["type"] = "mapping"
    elif origin in (list, Sequence):
        out.update(type="list", items=_describe(typing.get_args(ann)[0]))
        if out["items"]["type"] == "object":
            out = {"type": "object", **{k: v for k, v in out.items() if k == "nullable"}}
        else:
            out.setdefault("unknown_validators", []).extend(out["items"].pop("unknown_validators", []))
            if not out["unknown_validators"]:
                del out["unknown_validators"]
    else:
        out = {"type": "object", **{k: v for k, v in out.items() if k == "nullable"}}
    return out


def _plain(value):
    if isinstance(value, tuple):
        value = list(value)
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return None


def tree(model):
    out = {}
    for name, f in model.model_fields.items():
        sub = _submodel(f.annotation)
        if sub is not None:
            out[name] = {"fields": tree(sub)}
            continue
        entry = describe(f.annotation, f.metadata)
        default = _plain(f.default)
        if default is not None and default != {} and default != [] and entry["type"] != "object":
            entry["default"] = default
        out[name] = entry
    return out


def build():
    """The snapshot for the installed qiskit-ibm-runtime."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import qiskit_ibm_runtime
        from qiskit_ibm_runtime import options_models as om
    return {"qiskit_ibm_runtime": qiskit_ibm_runtime.__version__,
            "models": {k: tree(getattr(om, v)) for k, v in MODELS.items()}}


if __name__ == "__main__":
    snap = build()
    PATH.write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
    print("wrote", PATH, "for qiskit-ibm-runtime", snap["qiskit_ibm_runtime"])
