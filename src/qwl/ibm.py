"""Read-only questions to IBM Quantum that help choose where to run a workload.

Run as ``python -m qwl.ibm backends`` so that a slow or failing network call
happens in its own process: it prints one JSON object and exits. Nothing here
submits, changes or cancels anything.
"""

from __future__ import annotations

import json
import sys


def rows(service, min_qubits=None, name=None, circuits=None, spec=None) -> list:
    """The backends this account can use, least busy first.

    ``service`` is an ``IBMQuantumComputeService`` (or anything with the same
    ``backends``/``backend`` methods, which is how this is tested).

    With ``circuits`` (a file of built circuits, as ``qwl.build`` saves them) and one backend asked for by
    name, that backend's row also says what the machine would make of each circuit: ``circuits`` maps a
    circuit's name to ``{"errors": [...], "compiled": {...}}`` (see ``check_circuits``). The question about
    the queue and the check of the circuits use the same connection.
    """
    spec = spec or {}
    if name and name != "least_busy":
        found = [service.backend(name, **(spec.get("backend_options") or {}))]
    else:
        found = service.backends(**({"min_num_qubits": int(min_qubits)} if min_qubits else {}))
    by_name = {backend.name: backend for backend in found}
    out = []
    for backend in found:
        row = {"name": backend.name, "qubits": getattr(backend, "num_qubits", None)}
        try:
            status = backend.status()
            row.update(operational=bool(status.operational), pending_jobs=int(status.pending_jobs),
                       status=str(status.status_msg))
        except Exception as e:      # one backend whose status cannot be read must not hide the others
            row.update(operational=None, pending_jobs=None, status=f"unknown ({type(e).__name__})")
        # IBM's own test for a machine that will run a job now: operational, and its status is "active".
        # One that is operational but in maintenance takes the job and holds it.
        row["ready"] = row["operational"] is True and row["status"] == "active"
        out.append(row)
    # Machines that will run a job now come first, then those that only accept one, then the rest;
    # within each, by how many jobs are waiting.
    out.sort(key=lambda r: (not r["ready"], r["operational"] is not True,
                            r["pending_jobs"] if r["pending_jobs"] is not None else float("inf"), r["name"]))
    if name == "least_busy":
        out = [r for r in out if r["operational"]][:1]
    if circuits and name and len(out) == 1:
        try:
            out[0]["circuits"] = check_circuits(by_name[out[0]["name"]], circuits, spec.get("transpile") or {})
        except Exception as e:          # the queue is still worth having when the check cannot be made
            out[0]["circuits_not_checked"] = f"{type(e).__name__}: {e}"
    return out


def check_circuits(backend, path, transpile=None) -> dict:
    """What ``backend`` would make of each saved circuit: constructs its Target does not offer (a ``for`` loop on
    a machine without ``for_loop``), too many qubits, and its size once compiled for the machine."""
    import pickle

    from .build import compile_for

    with open(path, "rb") as fh:
        circuits = pickle.load(fh)
    return {name: compile_for(circuit, backend, (transpile or {}).get(name), backend.name)
            for name, circuit in circuits.items()}


def answer(service, options) -> dict:
    """The reply to ``backends`` with these command-line options, from this service."""
    spec = {}
    if options.get("--spec"):
        with open(options["--spec"], encoding="utf-8") as fh:
            spec = json.load(fh)
    return {"backends": rows(service, options.get("--min-qubits"), options.get("--name"),
                             options.get("--circuits"), spec)}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "backends":
        print(json.dumps({"error": "usage: python -m qwl.ibm backends [--min-qubits N] [--name NAME] "
                                   "[--circuits FILE --spec FILE]"}))
        return 2
    options = dict(zip(argv[1::2], argv[2::2]))
    try:
        from qiskit_ibm_runtime import IBMQuantumComputeService

        service = IBMQuantumComputeService()
        result = answer(service, options)
    except Exception as e:
        result = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(result))
    return 0 if "backends" in result else 1


if __name__ == "__main__":
    sys.exit(main())
