"""Machine-readable accounts of a workload, for programs and AI agents (``--json`` and the MCP tools)."""

from __future__ import annotations

import hashlib
import json
import re

from .loader import QwlError
from .validate import QUANTUM, Analysis

_WHERE = re.compile(r"^([A-Za-z_][\w.\[\]'-]*): (.*)$", re.S)


def finding(text) -> dict:
    """``'tasks.s.bind: message'`` -> ``{"where": "tasks.s.bind", "message": "message"}``."""
    m = _WHERE.match(text)
    return {"where": m.group(1), "message": m.group(2)} if m else {"where": None, "message": text}


def approval_code(a: Analysis) -> str:
    """Identifies exactly one effective document: workload, profiles, inputs and target together."""
    effective = {k: v for k, v in a.surface.items() if k != "x-source"}
    return hashlib.sha256(json.dumps(effective, sort_keys=True, default=str).encode()).hexdigest()[:12]


def invalid(problems) -> dict:
    return {"valid": False, "errors": [finding(p) for p in problems], "notes": []}


def describe(a: Analysis) -> dict:
    """What a valid workload is and where each part of it would run."""
    if not a.ok:
        return invalid(a.errors)
    doc, target = a.doc, a.doc["target"]
    sim = target.get("sim") or {}
    where = {"ideal": "ideal simulator", "device": f"device simulator ({sim.get('fake') or 'aer'})",
             "cloud": f"IBM backend {target.get('backend')}", "qrmi": f"IBM backend {target.get('backend')} via QRMI"}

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
        "target": {"kind": a.access, "description": where[a.access], "backend": target.get("backend"),
                   "simulator": sim.get("fake") or sim.get("kind"), "mode": target.get("mode", "job"),
                   "dry_run": bool(target.get("dry_run"))},
        "runtime": a.runtime,
        "uses_qpu": bool(quantum) and not a.local,
        "inputs": {k: v["default"] for k, v in doc["inputs"].items()},
        "circuits": sorted(a.circuits),
        "tasks": [task(n) for n in a.order],
        "outputs": sorted(doc.get("outputs") or {}),
        "packages": {k: v for k, v in sorted(a.packages.items())},
        "approval_code": approval_code(a),
    }


def from_error(e: QwlError) -> dict:
    return invalid(e.problems)
