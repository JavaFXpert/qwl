"""Machine-readable accounts of a workload, for programs and AI agents (``--json`` and the MCP tools)."""

from __future__ import annotations

import hashlib
import json
import os
import re

from . import build
from .loader import QwlError
from .validate import QUANTUM, Analysis

_WHERE = re.compile(r"^([A-Za-z_][\w.\[\]'-]*): (.*)$", re.S)


def finding(text) -> dict:
    """``'tasks.s.bind: message'`` -> ``{"where": "tasks.s.bind", "message": "message"}``."""
    m = _WHERE.match(text)
    return {"where": m.group(1), "message": m.group(2)} if m else {"where": None, "message": text}


def _module_file(base, module):
    """The source file of a Python module the workload names, found without importing it: beside the workload,
    or else an installed one (-> None; ``_installed`` then says which version)."""
    parts = module.split(".")
    for candidate in (os.path.join(base, *parts) + ".py", os.path.join(base, *parts, "__init__.py")):
        if os.path.isfile(candidate):
            return candidate
    return None


def _installed(module):
    from importlib import metadata

    top = module.split(".")[0]
    try:
        names = metadata.packages_distributions().get(top) or [top.replace("_", "-")]
        return "installed " + " ".join(f"{n} {metadata.version(n)}" for n in sorted(set(names)))
    except Exception:
        return "installed, version unknown"


def files_of(a: Analysis) -> dict:
    """What the workload names outside the document, each with the hash of its contents: OpenQASM and QPY
    files, observable files, the source of every Python module it calls, and the programs and scripts its
    ``launch`` tasks start. Python modules that are installed packages are recorded by version."""
    doc = a.doc
    base = os.path.dirname(os.path.abspath(doc.get("x-source", ".")))
    found = {}

    def file(label, path):
        full = path if os.path.isabs(path) else os.path.join(base, path)
        try:
            with open(full, "rb") as fh:
                found[label] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            found[label] = "missing"

    def module(ref):
        name = str(ref).split(":")[0]
        source = _module_file(base, name)
        if source is not None:
            file(f"python:{name}", source)
        else:
            found[f"python:{name}"] = _installed(name)

    def instructions(ops):
        for op in ops if isinstance(ops, list) else []:
            if isinstance(op, dict):
                if isinstance(op.get("instruction"), dict) and ":" in str(op["instruction"].get("python", "")):
                    module(op["instruction"]["python"])
                for body in ("then", "else", "do", "box"):
                    instructions(op.get(body))

    for spec in (doc.get("circuits") or {}).values():
        for key in ("qasm_file", "qpy_file"):
            if key in spec:
                file(spec[key], spec[key])
        if "python" in spec:
            module(spec["python"])
        instructions(spec.get("ops"))
    for spec in (doc.get("observables") or {}).values():
        if "file" in spec:
            file(spec["file"], spec["file"])
        if "python" in spec:
            module(spec["python"])
    for t in a.tasks.values():
        if t["type"] == "compute":
            module(t["call"])
        elif t["type"] == "launch":
            for word in t["run"]:
                if isinstance(word, str) and "${" not in word and os.path.isfile(os.path.join(base, word)):
                    file(word, word)
    rt = doc.get("runtime") or {}
    if rt.get("type") == "managed_workflow":            # what is uploaded beside the entrypoint, and its wheels
        import glob

        for rel in rt.get("include") or []:
            full = os.path.join(base, rel)
            if os.path.isdir(full):
                for folder, _, names in sorted(os.walk(full)):
                    for name in sorted(n for n in names if "__pycache__" not in folder and not n.endswith(".pyc")):
                        inside = os.path.relpath(os.path.join(folder, name), base)
                        file(f"include:{inside}", inside)
            else:
                file(f"include:{rel}", rel)
        for pattern in rt.get("wheels") or []:
            for path in sorted(glob.glob(os.path.join(base, pattern))) or [pattern]:
                file(f"wheel:{os.path.relpath(path, base)}", path)
    return dict(sorted(found.items()))


def approval_code(a: Analysis, circuits=None) -> str:
    """Identifies exactly what would run: the effective document (workload, profiles, inputs and target),
    every circuit as it is built (the hash of its canonical form, see ``qwl.build``), and the contents of
    every file the workload names (``files_of``). For a managed workflow it also covers what is uploaded: the
    generated entrypoint, the included files and wheels, and the list of packages IBM is asked to install.

    ``circuits`` ({name: hash}) stands for circuits that were built and saved earlier, with a plan; without
    it the circuits are built now. Where they cannot be built (Qiskit is not installed), the code covers the
    document and the files.
    """
    effective = {k: v for k, v in a.surface.items() if k != "x-source"}
    if circuits is None:
        built = build.ensure(a)
        circuits = {n: c.get("sha256") for n, c in built["circuits"].items()} if built["built"] else None
    covered = {"document": effective, "circuits": circuits, "files": files_of(a)}
    if a.runtime == "managed_workflow":     # a workflow is uploaded: its entrypoint and what IBM installs for it count
        from . import targets

        covered["managed"] = targets.managed_cover(a)
    return hashlib.sha256(json.dumps(covered, sort_keys=True, default=str).encode()).hexdigest()[:12]


def invalid(problems) -> dict:
    return {"valid": False, "errors": [finding(p) for p in problems], "notes": []}


def where(a: Analysis) -> str:
    """The target in a few words."""
    target = a.doc["target"]
    sim = target.get("sim") or {}
    return {"ideal": "ideal simulator", "device": f"device simulator ({sim.get('fake') or 'aer'})",
            "cloud": f"IBM backend {target.get('backend')}",
            "qrmi": f"IBM backend {target.get('backend')} via QRMI"}[a.access]


def describe(a: Analysis) -> dict:
    """What a valid workload is and where each part of it would run."""
    if not a.ok:
        return invalid(a.errors)
    build.check(a)                          # the circuits are built: what that finds is part of the answer
    if not a.ok:
        return invalid(a.errors)
    doc, target = a.doc, a.doc["target"]
    sim = target.get("sim") or {}

    def task(name):
        t = a.tasks[name]
        kind = "simulator" if a.local else "qpu"
        row = {"name": name, "verb": t["type"],
               "runs_on": kind if t["type"] in QUANTUM else {"invoke": "ibm_cloud", "repeat": None}.get(t["type"], "cpu"),
               "needs": sorted(a.deps.get(name, a.uses.get(name, ())))}
        if t["type"] == "repeat":
            row["tasks"] = [task(inner["name"]) for inner in t["tasks"]]
        return row

    quantum = [n for n, t in a.tasks.items() if t["type"] in QUANTUM]
    return {
        "valid": True, "errors": [], "notes": list(a.warnings),
        "name": doc["name"],
        "target": {"kind": a.access, "description": where(a), "backend": target.get("backend"),
                   "simulator": sim.get("fake") or sim.get("kind"), "mode": target.get("mode", "job"),
                   "dry_run": bool(target.get("dry_run"))},
        "runtime": a.runtime,
        "uses_qpu": bool(quantum) and not a.local,
        "inputs": {k: v["default"] for k, v in doc["inputs"].items()},
        "circuits": sorted(a.circuits),
        "circuit_details": _details(a),
        "tasks": [task(n) for n in a.order],
        "outputs": sorted(doc.get("outputs") or {}),
        "packages": {k: v for k, v in sorted(a.packages.items())},
        "approval_code": approval_code(a),
    }


def _details(a: Analysis) -> dict:
    """Each circuit as it was built: its size, and the hash the approval code covers."""
    built = build.ensure(a)
    out = {}
    for name, found in built["circuits"].items():
        if "error" in found:
            continue
        out[name] = {k: found[k] for k in ("qubits", "two_qubit_gates", "depth", "sha256", "form") if k in found}
        if "compiled" in found:
            out[name]["compiled"] = {k: found["compiled"][k] for k in ("qubits_used", "two_qubit_gates", "depth")}
    return out


def expectation_line(result) -> str:
    """One expectation's result in a line: its name, what was expected, and what was found."""
    found = ""
    if "outside_fraction" in result:
        found = (f" ({100 * result['outside_fraction']:.1f}% of shots on other bitstrings; "
                 f"{100 * result.get('tolerance', 0):g}% allowed)")
    elif "value" in result and not isinstance(result["value"], (dict, list)):
        found = f" (value {result['value']:.6g})" if isinstance(result["value"], float) else f" (value {result['value']!r})"
    if result.get("reason"):
        found += f" ({result['reason']})"
    return f"{result['name']}: {result['expect']}{found}"


def expectation_summary(results) -> list:
    """What a run's expectations came to, for a person: a count, then each one that did not pass."""
    if not results:
        return []
    count = {status: sum(r["status"] == status for r in results) for status in ("passed", "failed", "not evaluated")}
    said = ", ".join(f"{n} {status}" for status, n in count.items() if n)
    lines = [f"expect     {said}"]
    lines += [f"  {r['status']:<14} {expectation_line(r)}" for r in results if r["status"] != "passed"]
    return lines


def from_error(e: QwlError) -> dict:
    return invalid(e.problems)
