"""Read-only questions to IBM Quantum that help choose where to run a workload.

Run as ``python -m qwl.ibm backends`` so that a slow or failing network call
happens in its own process: it prints one JSON object and exits. Nothing here
submits, changes or cancels anything.
"""

from __future__ import annotations

import json
import sys


def rows(service, min_qubits=None, name=None) -> list:
    """The backends this account can use, least busy first.

    ``service`` is an ``IBMQuantumComputeService`` (or anything with the same
    ``backends``/``backend`` methods, which is how this is tested).
    """
    if name and name != "least_busy":
        found = [service.backend(name)]
    else:
        found = service.backends(**({"min_num_qubits": int(min_qubits)} if min_qubits else {}))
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
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "backends":
        print(json.dumps({"error": "usage: python -m qwl.ibm backends [--min-qubits N] [--name NAME]"}))
        return 2
    options = dict(zip(argv[1::2], argv[2::2]))
    try:
        from qiskit_ibm_runtime import IBMQuantumComputeService

        service = IBMQuantumComputeService()
        result = {"backends": rows(service, options.get("--min-qubits"), options.get("--name"))}
    except Exception as e:
        result = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(result))
    return 0 if "backends" in result else 1


if __name__ == "__main__":
    sys.exit(main())
