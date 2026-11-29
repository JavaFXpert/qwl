"""Regenerate src/qwl/data/options.json from the installed qiskit-ibm-runtime.

The snapshot lists every option name (and literal choices) of the primitives so
that `qwl validate` can catch misspelled options without Qiskit installed.
Run after upgrading qiskit-ibm-runtime:  python tools/snapshot_options.py
"""
import json, pathlib, typing, warnings
warnings.filterwarnings("ignore")
import qiskit_ibm_runtime
from qiskit_ibm_runtime import options_models as om

MODELS = {"sampler": "SamplerOptions", "estimator": "EstimatorOptions", "executor": "ExecutorOptions",
          "noise_learner": "NoiseLearnerV3Options", "calibrate": "CalibratorOptions"}

def choices(ann):
    out = []
    if typing.get_origin(ann) is typing.Literal:
        out += [a for a in typing.get_args(ann) if isinstance(a, (str, int, bool))]
    for a in typing.get_args(ann):
        if a is not ann:
            out += choices(a)
    return out

def submodel(ann):
    if hasattr(ann, "model_fields"):
        return ann
    for a in typing.get_args(ann):
        m = submodel(a)
        if m: return m
    return None

def tree(model):
    out = {}
    for name, f in model.model_fields.items():
        sub = submodel(f.annotation)
        if sub is not None:
            out[name] = {"fields": tree(sub)}
        else:
            c = choices(f.annotation)
            # only pure-literal fields get a closed choice list
            pure = typing.get_origin(f.annotation) is typing.Literal
            out[name] = {"choices": c} if (c and pure) else {}
    return out

snap = {"qiskit_ibm_runtime": qiskit_ibm_runtime.__version__,
        "models": {k: tree(getattr(om, v)) for k, v in MODELS.items()}}
path = pathlib.Path(__file__).resolve().parents[1] / "src/qwl/data/options.json"
path.write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
print("wrote", path, "for qiskit-ibm-runtime", snap["qiskit_ibm_runtime"])
