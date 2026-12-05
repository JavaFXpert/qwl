"""JSON Schema (draft 2020-12) for QWL 0.3 documents.

The schema fixes the *shape* of a document as the author writes it. Cross-
references, capability rules and option names are checked in ``qwl.validate``.
"""

from __future__ import annotations

import copy

IDENT = {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"}
REFERENCE = {"type": "string", "pattern": r"^\s*\$\{[^{}]+\}\s*$"}
ANY = {}


def _or_ref(schema):
    return {"anyOf": [schema, REFERENCE]}


INT = _or_ref({"type": "integer"})
NUM = _or_ref({"type": "number"})
# How many times something is done (shots, randomizations, rounds of a repeat): at least once.
COUNT = _or_ref({"type": "integer", "minimum": 1})
# The standard error an estimate aims for. Above 0, as the Estimator asks; an observable with large
# coefficients can reasonably aim for more than 1.
PRECISION = _or_ref({"type": "number", "exclusiveMinimum": 0})
STR_LIST = {"type": "array", "items": {"type": "string"}}
PYREF = {"type": "string", "pattern": r"^[A-Za-z_][\w.]*:[A-Za-z_][\w.]*$",
         "description": "Python callable as 'package.module:attribute'."}
DURATION = {"anyOf": [{"type": "integer", "minimum": 1},
                      {"type": "string", "pattern": r"^\d+\s*[smhd]$"}],
            "description": "Seconds, or a string such as '90s', '30m', '2h', '1d'."}
OPTIONS = {"type": "object", "description": "Primitive options, spelled exactly as in qiskit-ibm-runtime."}

RESOURCES = {
    "type": "object", "additionalProperties": False,
    "description": "Classical compute a task asks for.",
    "properties": {
        "cpus": {"type": "integer", "minimum": 1, "description": "CPU cores per process."},
        "memory": {"type": "string", "pattern": r"^\d+\s*[MG]$", "description": "e.g. '120G'."},
        "gpus": {"type": "integer", "minimum": 0},
        "nodes": {"type": "integer", "minimum": 1},
        "mpi_tasks": {"type": "integer", "minimum": 1, "description": "Number of MPI ranks."},
        "walltime": DURATION,
    },
}

BIND = {
    "description": "Circuit parameter values: a mapping of parameter (or vector) name to a number, a list "
                   "of numbers (a sweep), a range ({from, to, points} or {from, to, step}) or a reference. "
                   "Numbers may be written as expressions with pi. Or one reference to a table of values.",
    "anyOf": [REFERENCE, {"type": "object", "additionalProperties": ANY}],
}

TRANSPILE = {
    "type": "object", "additionalProperties": False,
    "description": "Keyword arguments for qiskit.transpiler.generate_preset_pass_manager.",
    "properties": {
        "skip": {"type": "boolean", "description": "Circuit is already ISA for the target; do not transpile."},
        "optimization_level": {"enum": [0, 1, 2, 3]},
        "seed_transpiler": {"type": "integer"},
        "initial_layout": {"type": "array", "items": {"type": "integer"}},
        "layout_method": {"type": "string"},
        "routing_method": {"type": "string"},
        "translation_method": {"type": "string"},
        "scheduling_method": {"type": "string"},
        "init_method": {"type": "string"},
        "optimization_method": {"type": "string"},
        "approximation_degree": {"type": "number", "minimum": 0, "maximum": 1},
        "unitary_synthesis_method": {"type": "string"},
        "qubits_initially_zero": {"type": "boolean"},
    },
}

BOXING = {
    "type": "object", "additionalProperties": False,
    "description": "Keyword arguments for samplomatic.transpiler.generate_boxing_pass_manager, "
                   "applied after transpilation.",
    "properties": {
        "enable_gates": {"type": "boolean"},
        "enable_measures": {"type": "boolean"},
        "measure_annotations": {"enum": ["twirl", "change_basis", "all"]},
        "twirling_strategy": {"enum": ["active", "active_accum", "active_circuit", "all"]},
        "twirling_group": {"enum": ["pauli", "balanced_pauli", "local_c1", "local_pauli"]},
        "decomposition": {"enum": ["rzsx", "rzrx"]},
        "inject_noise_targets": {"enum": ["none", "gates", "measures", "all"]},
        "inject_noise_strategy": {"enum": ["no_modification", "uniform_modification", "individual_modification"]},
        "inject_noise_site": {"enum": ["before", "after"]},
        "remove_barriers": {"enum": ["immediately", "finally", "after_stratification", "never", True, False]},
        "add_tags": {"enum": ["none", "unique_box", "unique_instance", "noise_ref"]},
        "boxing_strategy": {"enum": ["asap", "alap"]},
    },
}

REGISTERS = {"anyOf": [COUNT, {"type": "object", "minProperties": 1, "propertyNames": IDENT,
                             "additionalProperties": {"type": "integer", "minimum": 1}}]}

CIRCUIT = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "description": {"type": "string"},
        # --- source: exactly one of the following six ---
        "ops": {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object", "minProperties": 1}]}},
        "qasm3": {"type": "string", "description": "Inline OpenQASM 3 program."},
        "qasm_file": {"type": "string", "description": "Path to an OpenQASM file; the version is read from the header."},
        "qpy_file": {"type": "string", "description": "Path to a QPY file."},
        "library": {"type": "object", "additionalProperties": False, "required": ["name"],
                    "properties": {"name": {"type": "string", "description": "Function or class in qiskit.circuit.library."},
                                   "args": {"type": "object"}}},
        "python": PYREF,
        # --- modifiers ---
        "qubits": REGISTERS,
        "clbits": REGISTERS,
        "parameters": {"type": "array", "items": {"anyOf": [IDENT, {
            "type": "object", "additionalProperties": False, "required": ["vector", "length"],
            "properties": {"vector": IDENT, "length": {"type": "integer", "minimum": 1}}}]}},
        "args": {"type": "object", "description": "Keyword arguments for a 'python' source."},
        "index": {"type": "integer", "minimum": 0, "description": "Which circuit of a QPY file."},
        "measure_all": {"type": "boolean", "description": "Append measure_all() after construction."},
        "transpile": TRANSPILE,
        "boxing": BOXING,
    },
    "oneOf": [{"required": [k]} for k in ("ops", "qasm3", "qasm_file", "qpy_file", "library", "python")],
}

OBSERVABLE = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "description": {"type": "string"},
        "paulis": {"type": "object", "minProperties": 1, "propertyNames": {"pattern": "^[IXYZ]+$"},
                   "additionalProperties": NUM,
                   "description": "Dense Pauli labels to coefficients (SparsePauliOp.from_list)."},
        "sparse": {"type": "array", "minItems": 1,
                   "items": {"type": "array", "minItems": 3, "maxItems": 3,
                             "prefixItems": [{"type": "string", "pattern": "^[IXYZ]+$"},
                                             {"type": "array", "items": {"type": "integer", "minimum": 0}}, NUM]},
                   "description": "[label, qubit indices, coefficient] terms (SparsePauliOp.from_sparse_list)."},
        "num_qubits": INT,
        "file": {"type": "string",
                 "description": "JSON file: {\"num_qubits\": n, \"terms\": [[label, [qubits], coefficient], ...]}."},
        "python": PYREF,
        "args": {"type": "object"},
    },
    "oneOf": [{"required": [k]} for k in ("paulis", "sparse", "file", "python")],
}

# ---------------------------------------------------------------------------
# Tasks. A task is a mapping with exactly one verb key; the verb's value is
# the thing acted on, and the remaining keys qualify it.
# ---------------------------------------------------------------------------
_COMMON = {"description": {"type": "string"},
           "needs": {"type": "array", "items": IDENT, "description": "Extra ordering dependencies."}}
_ONE_OR_MANY = lambda item: {"anyOf": [IDENT, {"type": "array", "minItems": 1, "items": item}]}  # noqa: E731
SWEEP = {"enum": ["together", "grid"],
         "description": "How several swept parameters combine: point by point (default), or every combination."}
_SAMPLE_ITEM = {"anyOf": [IDENT, {"type": "object", "additionalProperties": False, "required": ["circuit"],
                                  "properties": {"circuit": IDENT, "bind": BIND, "sweep": SWEEP}}]}
_NAMES = {"anyOf": [IDENT, {"type": "array", "minItems": 1, "items": IDENT}]}
_ESTIMATE_ITEM = {"type": "object", "additionalProperties": False, "required": ["circuit", "observables"],
                  "properties": {"circuit": IDENT, "observables": _NAMES, "bind": BIND, "sweep": SWEEP}}
_EXECUTE_FIELDS = {
    "as": {"enum": ["auto", "circuit", "samplex"]},
    "bind": BIND,
    "sweep": SWEEP,
    "randomizations": COUNT,
    "shape": {"type": "array", "items": {"type": "integer", "minimum": 1}},
    "samplex_arguments": {"type": "object"},
    "chunk_size": COUNT,
}
_EXECUTE_ITEM = {"anyOf": [IDENT, {"type": "object", "additionalProperties": False, "required": ["circuit"],
                                   "properties": {"circuit": IDENT, **_EXECUTE_FIELDS}}]}
_UNTIL = {"anyOf": [
    REFERENCE,
    {"type": "object", "additionalProperties": False, "minProperties": 2, "maxProperties": 2,
     "description": "One comparison: {value: <ref>, below|at_most|above|at_least|equals: <number>} "
                    "or {change_in: <ref>, below: <number>}.",
     "properties": {"value": REFERENCE, "change_in": REFERENCE, "below": NUM, "at_most": NUM,
                    "above": NUM, "at_least": NUM, "equals": {}},
     "oneOf": [{"required": ["value"]}, {"required": ["change_in"]}]},
]}

# What a correct result looks like: one value, named by reference, and one comparison. The comparison words
# are those of a repeat's 'until'; here either side may be a reference. 'only_keys' is the check a sampled
# histogram most often needs: (nearly) all shots fall on the listed bitstrings.
COMPARISONS = ("below", "at_most", "above", "at_least", "equals", "only_keys")
EXPECTATION = {
    "type": "object", "additionalProperties": False, "required": ["value"],
    "description": "One expectation: {value: <ref>, below|at_most|above|at_least|equals: <number or ref>} or "
                   "{value: <ref to counts>, only_keys: [bitstrings], tolerance: <fraction of shots>}.",
    "properties": {
        "name": {"type": "string", "minLength": 1, "description": "A short name for this expectation in reports."},
        "note": {"type": "string", "description": "Why this is expected; shown with the result."},
        "value": REFERENCE,
        "below": NUM, "at_most": NUM, "above": NUM, "at_least": NUM, "equals": {},
        "only_keys": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": "^[01 ]+$"},
                      "description": "The bitstrings a histogram of counts may hold."},
        "tolerance": {"type": "number", "minimum": 0, "maximum": 1,
                      "description": "With only_keys: the fraction of shots allowed on other bitstrings (default 0)."},
    },
    "oneOf": [{"required": [word]} for word in COMPARISONS],
}

VERBS = {
    "sample": {"sample": _ONE_OR_MANY(_SAMPLE_ITEM), "bind": BIND, "sweep": SWEEP, "shots": COUNT,
               "options": OPTIONS, "dry_run": {"type": "boolean"}},
    "estimate": {"estimate": _ONE_OR_MANY(_ESTIMATE_ITEM), "observables": _NAMES, "bind": BIND, "sweep": SWEEP,
                 "precision": PRECISION, "options": OPTIONS, "dry_run": {"type": "boolean"}},
    "execute": {"execute": _ONE_OR_MANY(_EXECUTE_ITEM), **_EXECUTE_FIELDS, "shots": COUNT,
                "meas_level": {"enum": ["classified", "kerneled", "avg_kerneled", "both"]},
                "noise_maps": ANY, "options": OPTIONS, "dry_run": {"type": "boolean"}},
    "learn_noise": {"learn_noise": _NAMES, "implementation": {"enum": ["client", "server"]},
                    "options": OPTIONS, "dry_run": {"type": "boolean"}},
    "calibrate": {"calibrate": {"const": "target"}, "options": OPTIONS},
    "minimize": {"minimize": IDENT, "circuit": IDENT,
                 "initial": {"anyOf": [{"type": "array", "items": {"type": ["number", "string"]}}, REFERENCE, {
                     "type": "object", "additionalProperties": False, "required": ["random"],
                     "properties": {"random": {"type": "object", "additionalProperties": False,
                                               "properties": {"seed": {"type": "integer"},
                                                              "low": {"type": ["number", "string"]},
                                                              "high": {"type": ["number", "string"]}}}}}]},
                 "optimizer": {"type": "object", "additionalProperties": False,
                               "properties": {"method": {"type": "string"}, "tolerance": {"type": "number"},
                                              "max_iterations": {"type": "integer", "minimum": 1},
                                              "options": {"type": "object",
                                                          "description": "Passed to the optimiser unchanged."}}},
                 "precision": PRECISION, "options": OPTIONS},
    "compute": {"compute": {"type": "object", "additionalProperties": False, "required": ["python"],
                            "description": "The function to call, under the name of its language.",
                            "properties": {"python": PYREF}},
                "args": {"type": "object"}, "resources": RESOURCES},
    "launch": {"launch": {"type": "array", "minItems": 1, "items": {"type": "string"}},
               "files": {"type": "object", "propertyNames": {"pattern": r"^[\w.-]+\.(npy|json|pkl|txt)$"},
                         "description": "Values written into ${task.dir} before launch; the extension picks the format."},
               "stdin": {"description": "A value sent to the program as JSON on standard input."},
               "env": {"type": "object", "additionalProperties": {"type": "string"}},
               "mpi": {"type": "boolean", "description": "Start through the MPI launcher (srun under Slurm)."},
               "capture": {"enum": ["none", "text", "json"]},
               "timeout": DURATION, "resources": RESOURCES},
    "invoke": {"invoke": {"type": "string", "pattern": r"^[\w.-]+(/[\w.-]+)?$",
                          "description": "provider/title in the IBM Quantum Functions catalog, or the title of a "
                                         "managed workflow you uploaded."},
               "service": {"enum": ["catalog", "managed_workflow"]}, "args": {"type": "object"}},
    "repeat": {"repeat": {"$ref": "#/$defs/tasks"}, "max_iterations": COUNT,
               "state": {"type": "object", "propertyNames": IDENT},
               "update": {"type": "object", "propertyNames": IDENT}, "until": _UNTIL},
}
REQUIRED = {"estimate": [], "minimize": ["circuit", "initial"], "repeat": ["max_iterations"], "execute": ["shots"]}

TASK = {
    "type": "object",
    "oneOf": [{"required": [verb]} for verb in VERBS],
    "allOf": [{"if": {"required": [verb]},
               "then": {"additionalProperties": False, "properties": {**_COMMON, **props},
                        "required": [verb, *REQUIRED.get(verb, [])]}}
              for verb, props in VERBS.items()],
}

SIMULATOR = {"anyOf": [
    {"enum": ["ideal", "aer"]},
    {"type": "string", "pattern": "^Fake[A-Za-z0-9]+$"},
    {"type": "object", "additionalProperties": False, "required": ["aer"],
     "properties": {"aer": {"type": "object", "description": "AerSimulator keyword arguments."}}},
], "description": "ideal: exact simulation with Qiskit alone (the default). aer or Fake<Name>: a device "
                  "simulator driven by the IBM primitives, so options, the Executor and noise learning work."}

TARGET = {
    "type": "object", "additionalProperties": False,
    "description": "Where the quantum side runs, and how its jobs are grouped and limited.",
    "properties": {
        "simulator": SIMULATOR,
        "backend": {"type": "string", "description": "IBM backend name, or 'least_busy'."},
        "min_qubits": {"type": "integer", "minimum": 1},
        "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295,
                 "description": "Seeds transpilation, and sampling on a simulator."},
        "mode": {"enum": ["job", "batch", "session"]},
        "max_time": DURATION,
        "max_execution_time": {"type": "integer", "minimum": 1, "description": "Per-job cap in seconds."},
        "dry_run": {"type": "boolean", "description": "Price every quantum task instead of running it."},
        "use_fractional_gates": {"type": "boolean"},
        "calibration_id": {"type": "string"},
        "transpile": TRANSPILE,
        "account": {
            "type": "object", "additionalProperties": False,
            "description": "How to authenticate. Secrets are never written in a workload.",
            "properties": {
                "name": {"type": "string", "description": "Saved account name."},
                "channel": {"enum": ["ibm_quantum_platform", "ibm_cloud"]},
                "instance": {"type": "string"}, "region": {"type": "string"},
                "plans_preference": STR_LIST, "tags": STR_LIST,
                "token_env": {"type": "string", "description": "Environment variable holding the API key."},
            },
        },
    },
    "not": {"required": ["simulator", "backend"]},
}

RUNTIME = {
    "type": "object", "required": ["type"],
    "description": "Where the classical side runs.",
    "properties": {"type": {"enum": ["client", "slurm", "managed_workflow"]}},
    "allOf": [
        {"if": {"properties": {"type": {"const": "client"}}},
         "then": {"additionalProperties": False, "properties": {"type": {}, "state_dir": {"type": "string"}}}},
        {"if": {"properties": {"type": {"const": "slurm"}}},
         "then": {"additionalProperties": False, "properties": {
             "type": {},
             "coupling": {"enum": ["tight", "loose"],
                          "description": "tight: one allocation holds CPUs and the QPU. loose: one job per task."},
             "qpu_access": {"enum": ["qrmi", "cloud"]},
             "qpu": STR_LIST,
             "partition": {"type": "string"}, "account": {"type": "string"}, "qos": {"type": "string"},
             "resources": RESOURCES, "modules": STR_LIST, "venv": {"type": "string"}, "setup": STR_LIST,
             "sbatch": STR_LIST, "state_dir": {"type": "string"}, "mpi_launcher": {"type": "string"}}}},
        {"if": {"properties": {"type": {"const": "managed_workflow"}}},
         "then": {"additionalProperties": False, "properties": {
             "type": {},
             "title": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]*$"},
             "description": {"type": "string"},
             "compute_profile": {"anyOf": [{"type": "string"}, {
                 "type": "object", "additionalProperties": False,
                 "properties": {"cpu": {"type": "integer"}, "memory": {"type": "integer"}, "gpu": {"type": "string"}}}]},
             "wheels": STR_LIST, "include": STR_LIST,
             "env_vars": {"type": "object", "additionalProperties": {"type": "string"}}, "tags": STR_LIST}}},
    ],
}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:qwl:schema:0.3",
    "title": "QWL workload",
    "type": "object",
    "required": ["qwl", "name", "tasks"],
    "additionalProperties": False,
    "patternProperties": {"^x-": {}},
    "properties": {
        "qwl": {"enum": ["0.3", 0.3], "description": "Language version."},
        "name": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]*$"},
        "description": {"type": "string"},
        "labels": {"type": "object", "additionalProperties": {"type": "string"}},
        "requires": {"type": "object", "additionalProperties": False,
                     "description": "What the workload's own code needs, per language.",
                     "properties": {"python": {"type": "object", "additionalProperties": {"type": "string"},
                                               "description": "pip packages: name to version specifier ('' for any)."}}},
        "inputs": {
            "type": "object", "propertyNames": IDENT,
            "description": "Named values a run can be given from outside.",
            "additionalProperties": {"anyOf": [
                {"type": ["number", "string", "boolean", "array", "null"]},
                {"type": "object", "additionalProperties": False, "required": ["default"],
                 "properties": {"type": {"enum": ["integer", "number", "text", "boolean", "list", "any"]},
                                "default": {}, "description": {"type": "string"}}}]},
        },
        "target": TARGET,
        "runtime": RUNTIME,
        "defaults": {"type": "object", "additionalProperties": False,
                     "description": "Default shots, precision and options per verb.",
                     "properties": {verb: {"type": "object", "additionalProperties": False,
                                           "properties": {"options": OPTIONS, "shots": COUNT, "precision": PRECISION}}
                                    for verb in ("sample", "estimate", "execute", "learn_noise", "minimize")}},
        "circuits": {"type": "object", "propertyNames": IDENT, "additionalProperties": CIRCUIT},
        "observables": {"type": "object", "propertyNames": IDENT, "additionalProperties": OBSERVABLE},
        "tasks": {"$ref": "#/$defs/tasks"},
        "outputs": {"type": "object", "propertyNames": IDENT},
        "expect": {"type": "array", "minItems": 1, "items": EXPECTATION,
                   "description": "What a correct result looks like. Checked after every run and reported."},
    },
    "$defs": {
        "tasks": {"type": "object", "minProperties": 1, "propertyNames": IDENT,
                  "additionalProperties": {"$ref": "#/$defs/task"}},
        "task": TASK,
    },
}


def export() -> dict:
    """A standalone copy of the schema, for editors and other tools."""
    return copy.deepcopy(SCHEMA)
