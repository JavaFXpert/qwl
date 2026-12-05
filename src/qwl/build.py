"""Build a workload's circuits, so that what is checked and approved is what would run.

``qwl validate`` and ``qwl plan`` (and the agent tools behind them) build every circuit of a
workload, whatever its source, in a process of their own. Each built circuit is written in a
canonical form, and the hash of that form goes into the approval code (``report.approval_code``),
together with the document and the contents of the files it names. The built circuits are also
saved, so that a run approved from a plan can be given those very circuits instead of new ones.

**The canonical form** is the circuit as OpenQASM 3, exported by Qiskit with fixed settings, with
every angle written out in full (not rounded to a fraction of pi), followed by a line that gives
the circuit's global phase, which OpenQASM 3 as Qiskit exports it leaves out.
That text is the same in every process for the same circuit. QPY is not: Qiskit writes random
identifiers into it for parameters and for custom gates. A circuit that Qiskit cannot export
(rare) is written as a plain listing of its operations instead; ``form`` says which was used.

A circuit that comes from Python code is built twice, in two processes, because code can build a
different circuit each time it runs (a fit that starts from a random point, for example) while
giving the same one within a process. If the two differ, the workload says so.

This module has two halves. The functions up to ``main`` run inside the building process and
import Qiskit. ``ensure`` and ``check`` run in QWL itself and import nothing heavy.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

CONTROL_FLOW = ("for_loop", "while_loop", "if_else", "switch_case", "break_loop", "continue_loop")
TIMEOUT = float(os.environ.get("QWL_BUILD_TIMEOUT", "300"))     # seconds one building process may take


# ---------------------------------------------------------------------------
# Inside the building process
# ---------------------------------------------------------------------------
def _annotation_handlers(circuit):
    """Box annotations (samplomatic's, or anyone's) written as their own description, which names every field."""
    from qiskit.circuit.annotation import OpenQASM3Serializer

    class Described(OpenQASM3Serializer):
        def dump(self, annotation):
            return re.sub(r" at 0x[0-9a-f]+", "", repr(annotation)).replace("\n", " ")

        def load(self, namespace, payload):
            raise NotImplementedError

    spaces = set()

    def walk(qc):
        for inst in qc.data:
            for annotation in getattr(inst.operation, "annotations", None) or ():
                spaces.add(str(annotation.namespace).split(".")[0])
            for block in getattr(inst.operation, "blocks", None) or ():
                walk(block)

    walk(circuit)
    return {space: Described() for space in spaces}


def _listing(circuit) -> str:
    """A circuit as a plain listing of its operations: the fallback for one OpenQASM 3 cannot express."""
    import numpy as np

    def value(p):
        if isinstance(p, np.ndarray):
            return "array:" + hashlib.sha256(np.ascontiguousarray(p).tobytes()).hexdigest()
        if isinstance(p, float):
            return repr(p)
        return re.sub(r" at 0x[0-9a-f]+", "", str(p))

    def rows(qc):
        q = {bit: i for i, bit in enumerate(qc.qubits)}
        c = {bit: i for i, bit in enumerate(qc.clbits)}
        out = []
        for inst in qc.data:
            op = inst.operation
            blocks = list(getattr(op, "blocks", None) or ())
            row = {"op": op.name, "qubits": [q[b] for b in inst.qubits], "clbits": [c[b] for b in inst.clbits],
                   "params": [value(p) for p in op.params if not hasattr(p, "data")]}
            if blocks:
                row["blocks"] = [rows(b) for b in blocks]
            elif getattr(op, "definition", None) is not None and type(op).__module__.split(".")[:3] != \
                    ["qiskit", "circuit", "library"]:
                row["definition"] = rows(op.definition)
            for name in ("condition", "annotations", "duration", "unit", "label"):
                if getattr(op, name, None) not in (None, [], ()):
                    row[name] = value(getattr(op, name))
            out.append(row)
        return out

    return json.dumps({"qubits": circuit.num_qubits, "clbits": circuit.num_clbits,
                       "global_phase": value(circuit.global_phase), "ops": rows(circuit)}, sort_keys=True)


def canonical(circuit) -> tuple:
    """-> (text, form): the circuit in the form whose hash the approval code covers."""
    from qiskit import qasm3

    try:
        # disable_constants: an angle is written as the number it is. Otherwise the exporter writes one that is
        # within about 1e-9 of a fraction of pi as that fraction, and two circuits that differ would read the same.
        text = qasm3.dumps(circuit, disable_constants=True, experimental=qasm3.ExperimentalFeatures.SWITCH_CASE_V1,
                           annotation_handlers=_annotation_handlers(circuit))
    except Exception:
        return _listing(circuit), "listing"
    phase = circuit.global_phase
    phase = repr(float(phase)) if isinstance(phase, (int, float)) else str(phase)
    return text.rstrip("\n") + f"\n// global phase: {phase}\n", "openqasm3"


def operations(circuit) -> dict:
    """How often each operation occurs, counting inside loops, branches and boxes."""
    found = {}

    def walk(qc):
        for inst in qc.data:
            found[inst.operation.name] = found.get(inst.operation.name, 0) + 1
            for block in getattr(inst.operation, "blocks", None) or ():
                walk(block)

    walk(circuit)
    return found


def stats(circuit) -> dict:
    """Size of a circuit: qubits, two-qubit gates and depth."""
    two, used = 0, set()

    def walk(qc, outer):
        nonlocal two
        for inst in qc.data:
            mapped = [outer[qc.find_bit(b).index] for b in inst.qubits]
            blocks = getattr(inst.operation, "blocks", None) or ()
            if inst.operation.name not in ("barrier", "delay"):
                used.update(mapped)
            if not blocks and len(mapped) == 2 and inst.operation.name != "barrier":
                two += 1
            for block in blocks:
                walk(block, mapped)

    walk(circuit, list(range(circuit.num_qubits)))
    return {"qubits": circuit.num_qubits, "qubits_used": len(used), "clbits": circuit.num_clbits,
            "two_qubit_gates": two, "depth": circuit.depth(), "operations": operations(circuit)}


def describe_circuit(circuit) -> dict:
    text, form = canonical(circuit)
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "form": form, **stats(circuit)}


def target_problems(circuit, target, name="the backend") -> list:
    """What this machine would refuse in ``circuit``: constructs it does not support, or too many qubits."""
    problems = []
    if target.num_qubits is not None and circuit.num_qubits > target.num_qubits:
        problems.append(f"needs {circuit.num_qubits} qubits, and {name} has {target.num_qubits}")
    supported = set(target.operation_names)
    for op in sorted(operations(circuit)):
        if op in CONTROL_FLOW and op not in supported:
            what = {"for_loop": "a 'for' loop", "while_loop": "a 'while' loop", "if_else": "an 'if'",
                    "switch_case": "a 'switch'"}.get(op, op)
            problems.append(f"uses {what} ({op}), which {name} does not support")
    return problems


def compile_for(circuit, backend, options, name="the backend") -> dict:
    """Check ``circuit`` against the machine and compile it for it; -> {"errors": [...], "compiled": stats | None}."""
    from qiskit.transpiler import generate_preset_pass_manager

    errors = target_problems(circuit, backend.target, name)
    if errors:
        return {"errors": errors, "compiled": None}
    options = dict(options or {})
    if options.pop("skip", False):
        return {"errors": [], "compiled": stats(circuit)}
    try:
        isa = generate_preset_pass_manager(backend=backend, **options).run(circuit)
    except Exception as exc:
        return {"errors": [f"cannot be compiled for {name}: {type(exc).__name__}: {str(exc)[:300]}"], "compiled": None}
    return {"errors": [], "compiled": stats(isa)}


def _load(script):
    """The generated script as a module. Importing it runs nothing."""
    import importlib.util
    import warnings

    spec = importlib.util.spec_from_file_location("qwl_generated", script)
    mod = importlib.util.module_from_spec(spec)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        spec.loader.exec_module(mod)
    return mod


def inspect_module(mod, names, compiled=False) -> tuple:
    """Build the named circuits with a generated module; -> ({name: description or {"error"}}, {name: circuit})."""
    out, circuits = {}, {}
    for name in names:
        try:
            circuits[name] = mod._circuit(name)
            out[name] = describe_circuit(circuits[name])
        except BaseException as exc:      # a function of the workload may raise anything, SystemExit included
            out[name] = {"error": f"{type(exc).__name__}: {str(exc)[:500]}"}
            continue
        if compiled:
            try:
                out[name]["compiled"] = stats(mod._isa(name))
            except BaseException as exc:
                out[name]["compile_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    return out, circuits


def main(argv=None) -> int:
    """``python -m qwl.build SCRIPT SPEC.json [--save FILE] [--compiled]``: one JSON object on standard output.

    SPEC is ``{"circuits": [names], "preflight": {"requires", "calls", "commands"}}``. With ``preflight`` the
    classical side is checked as well, in this process, where the workload's own modules can be imported.
    """
    import pickle
    import warnings

    argv = list(sys.argv[1:] if argv is None else argv)
    script, spec = argv[0], json.loads(pathlib.Path(argv[1]).read_text())
    names = spec["circuits"]
    save = argv[argv.index("--save") + 1] if "--save" in argv else None
    warnings.simplefilter("ignore")
    real, sys.stdout = sys.stdout, sys.stderr       # whatever the workload's code prints is not the answer
    try:
        try:
            mod = _load(script)
        except BaseException as exc:
            answer = {"error": f"{type(exc).__name__}: {str(exc)[:500]}"}
        else:
            found, circuits = inspect_module(mod, names, compiled="--compiled" in argv)
            answer = {"circuits": found}
            if spec.get("preflight"):
                from .preflight import preflight_problems

                side = spec["preflight"]
                try:
                    answer["preflight"] = preflight_problems(side["requires"], side["calls"], side["commands"],
                                                             mod.BASE, os.environ.get("QWL_MPI_LAUNCHER"))
                except BaseException as exc:
                    answer["preflight"] = [f"the classical side could not be checked: {type(exc).__name__}: {exc}"]
            if save and len(circuits) == len(names):
                data = pickle.dumps(circuits)
                pathlib.Path(save).write_bytes(data)
                answer["file_sha256"] = hashlib.sha256(data).hexdigest()
    finally:
        sys.stdout = real
    print(json.dumps(answer))
    return 0


# ---------------------------------------------------------------------------
# In QWL: start the building processes and read what they found
# ---------------------------------------------------------------------------
_CACHE = {}          # for workloads without Python-built circuits: one build per document and files, per process


def _from_python(a) -> list:
    """Circuits that code of the workload's own builds, so that two builds can differ."""
    return [name for name, info in a.circuits.items() if info.own_code]


def _worker(script, names_file, extra, env):
    return subprocess.Popen([sys.executable, "-m", "qwl.build", str(script), str(names_file), *extra], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)


def _answer(proc) -> dict:
    try:
        out, err = proc.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return {"error": f"building the circuits took more than {TIMEOUT:.0f} seconds"}
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": (err.strip().splitlines() or ["the building process gave no answer"])[-1][:500]}


def _environment():
    env = {k: v for k, v in os.environ.items() if k not in ("QWL_STATE_DIR", "QWL_CIRCUITS", "QWL_CIRCUITS_SHA256")}
    env.update(PYTHONWARNINGS="ignore", QWL_QUIET="1", PYTHONDONTWRITEBYTECODE="1")   # checking leaves no files behind
    return env


def ensure(a, compiled=False) -> dict:
    """Build the circuits of an analysed workload, once; the result is kept on ``a`` as ``a.built``.

    -> {"built": bool, "reason": why not, "circuits": {name: {sha256, form, qubits, two_qubit_gates, depth, ...}},
        "file": the saved circuits, "file_sha256", "findings": [(kind, where, message)]}
    """
    import importlib.util

    built = getattr(a, "built", None)
    if built is not None and (built.get("compiled") or not compiled or not built["built"]):
        return built
    if importlib.util.find_spec("qiskit") is None:
        a.built = {"built": False, "reason": "qiskit is not installed here", "circuits": {}, "findings": [
            ("skipped", "circuits", "not built or checked here: qiskit is not installed. The approval code covers "
                                    "the document and its files only")]}
        return a.built
    from .codegen import classical_side, generate_circuits
    from .report import files_of

    names = list(a.circuits)
    script_text = generate_circuits(a)
    repeat = _from_python(a)
    side = classical_side(a)
    side["calls"] = [c for c in side["calls"] if not c["where"].startswith("circuits.")]    # those are built below
    cacheable = not repeat and not (side["requires"] or side["calls"] or side["commands"])  # nothing of the machine's
    key = hashlib.sha256(json.dumps([script_text, files_of(a), compiled], sort_keys=True).encode()).hexdigest()
    if cacheable and key in _CACHE and os.path.exists(_CACHE[key].get("file") or ""):
        a.built = _CACHE[key]
        return a.built
    folder = pathlib.Path(tempfile.mkdtemp(prefix="qwl-build-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    (folder / "workload.py").write_text(script_text, encoding="utf-8")
    (folder / "names.json").write_text(json.dumps({"circuits": names, "preflight": side}))
    (folder / "again.json").write_text(json.dumps({"circuits": repeat}))
    env = _environment()
    first = _worker(folder / "workload.py", folder / "names.json",
                    ["--save", str(folder / "circuits.pkl")] + (["--compiled"] if compiled else []), env)
    second = _worker(folder / "workload.py", folder / "again.json", [], env) if repeat else None
    one, two = _answer(first), (_answer(second) if second else {"circuits": {}})
    findings = []
    if "error" in one:
        a.built = {"built": False, "reason": one["error"], "circuits": {}, "findings": [
            ("build", "circuits", f"could not be built: {one['error']}")]}
        return a.built
    circuits = one["circuits"]
    for name, found in circuits.items():
        if "error" in found:
            findings.append(("build", f"circuits.{name}", f"could not be built: {found['error']}"))
        elif name in repeat and found["sha256"] != (two.get("circuits") or {}).get(name, {}).get("sha256", found["sha256"]):
            found["changes"] = True
            findings.append(("changes", f"circuits.{name}",
                             f"circuit '{name}' changes from one build to the next: the code that builds it gave two "
                             "different circuits in two processes. Freeze its parameters, for example by saving them "
                             "to a file the function reads, so that what is planned is what runs"))
        if "compile_error" in found:
            findings.append(("build", f"circuits.{name}", f"cannot be compiled for the target: {found['compile_error']}"))
    for problem in one.get("preflight") or []:
        where, _, message = problem.partition(": ")
        # A program that is not there yet (a solver still to be built) does not make the document wrong: the run
        # checks for it at its start, before any task. A package or a function that is missing does.
        program = message.startswith("program '") or message.startswith("MPI launcher '")
        findings.append(("program" if program else "environment", where, message))
    complete = all("error" not in found for found in circuits.values())
    a.built = {"built": complete, "reason": None if complete else "a circuit could not be built", "circuits": circuits,
               "file": str(folder / "circuits.pkl") if complete else None, "file_sha256": one.get("file_sha256"),
               "findings": findings, "compiled": compiled}
    if cacheable and complete:
        _CACHE[key] = a.built
    return a.built


def check(a, compiled=False):
    """Build the circuits and add what that found to the workload's errors and notes. Once per analysis."""
    built = ensure(a, compiled)
    if a.checked:
        return a
    hardware = not a.local
    strict = a.runtime == "client" or (hardware and a.runtime == "slurm")     # where a run from here would build them
    for kind, where, message in built["findings"]:
        if kind == "skipped":
            a.warnings.append(f"{where}: {message}")
        elif kind == "changes":
            (a.errors if hardware else a.warnings).append(f"{where}: {message}")
        elif kind == "program":
            a.warnings.append(f"{where}: {message} here; a run checks for it at its start, before any task")
        elif kind == "environment":         # the classical side: it has to work where it runs
            if a.runtime == "client":
                a.errors.append(f"{where}: {message}")
            else:
                a.warnings.append(f"{where}: {message} (on this machine; the jobs check again where they run, "
                                  "before any task)")
        else:
            (a.errors if strict else a.warnings).append(f"{where}: {message}")
    a.checked = True
    return a


def verify(path, expected: dict) -> list:
    """Load saved circuits and check they are the ones a plan described; -> what differs (empty when they match)."""
    script = ("import hashlib, json, pickle, sys, warnings\nwarnings.simplefilter('ignore')\n"
              "from qwl.build import canonical\n"
              "found = {n: hashlib.sha256(canonical(c)[0].encode()).hexdigest() "
              "for n, c in pickle.loads(open(sys.argv[1], 'rb').read()).items()}\nprint(json.dumps(found))\n")
    try:
        proc = subprocess.Popen([sys.executable, "-c", script, str(path)], env=_environment(), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    except OSError:
        return ["the saved circuits could not be read"]
    found = _answer(proc)
    if "error" in found and len(found) == 1:
        return ["the saved circuits could not be read"]
    return [name for name in sorted(set(found) | set(expected)) if found.get(name) != expected.get(name)]


if __name__ == "__main__":
    sys.exit(main())
