"""Read-only questions to IBM Quantum that help choose where to run a workload.

Run as ``python -m qwl.ibm backends``, ``python -m qwl.ibm account`` or ``python -m qwl.ibm map`` so that a
slow or failing network call happens in its own process: it prints one JSON object and exits.
Nothing here submits, uploads, runs, changes or cancels anything.
"""

from __future__ import annotations

import json
import sys


def describe(backend) -> dict:
    """What a machine is, from its configuration (no further question to IBM): its processor (family and revision,
    such as Heron r2), its native two-qubit gate, its speed (CLOPS), whether it runs dynamic circuits, and when it
    came online. A field the configuration does not give is left out."""
    out = {}
    try:
        config = backend.configuration()
    except Exception:
        return out
    kind = getattr(config, "processor_type", None) or {}
    if isinstance(kind, dict) and kind.get("family"):
        label = str(kind["family"])
        if kind.get("revision") not in (None, ""):
            label += f" r{kind['revision']}"
        if kind.get("segment"):
            label += f" ({kind['segment']})"
        out["processor"] = label
    gates = set(getattr(config, "basis_gates", None) or [])
    two = [g for g in ("cz", "ecr", "cx") if g in gates]
    if two:
        out["two_qubit_gate"] = two[0].upper()
    clops = getattr(config, "clops_h", None) or getattr(config, "clops", None)
    if isinstance(clops, (int, float)) and clops > 0:
        out["clops"] = int(clops)
    supported = set(getattr(config, "supported_instructions", None) or [])
    if supported:
        out["dynamic_circuits"] = "if_else" in supported
    online = getattr(config, "online_date", None)
    if online:
        out["online_since"] = str(online)[:10]
    return out


def calibration(backend) -> dict:
    """The medians of a machine's latest calibration: two-qubit gate error, readout error, T1 and T2, and when it
    was calibrated. One more question to IBM per machine, so it is asked only for details."""
    import statistics

    props = backend.properties()
    if props is None:
        return {"available": False}
    data = props.to_dict()
    two = [prm["value"] for g in data.get("gates", []) if len(g.get("qubits", [])) == 2
           for prm in g.get("parameters", []) if prm.get("name") == "gate_error" and prm.get("value") is not None
           and prm["value"] < 1]
    by_name = {}
    for qubit in data.get("qubits", []):
        for prm in qubit:
            if prm.get("value") is not None:
                by_name.setdefault(prm["name"], []).append((prm["value"], prm.get("unit")))

    def median(name):
        values = [v * 1e6 if u == "s" else v for v, u in by_name.get(name, [])]     # times in microseconds
        return round(statistics.median(values), 6) if values else None

    out = {"available": True,
           "median_two_qubit_error": round(statistics.median(two), 6) if two else None,
           "median_readout_error": median("readout_error"),
           "median_t1_us": median("T1"), "median_t2_us": median("T2"),
           "calibrated": str(data.get("last_update_date") or "")[:19] or None}
    return {k: v for k, v in out.items() if v is not None}


def rows(service, min_qubits=None, name=None, circuits=None, spec=None, details=False) -> list:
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
        row = {"name": backend.name, "qubits": getattr(backend, "num_qubits", None), **describe(backend)}
        try:
            status = backend.status()
            row.update(operational=bool(status.operational), pending_jobs=int(status.pending_jobs),
                       status=str(status.status_msg))
        except Exception as e:      # one backend whose status cannot be read must not hide the others
            row.update(operational=None, pending_jobs=None, status=f"unknown ({type(e).__name__})")
        # IBM's own test for a machine that will run a job now: operational, and its status is "active".
        # One that is operational but in maintenance takes the job and holds it.
        row["ready"] = row["operational"] is True and row["status"] == "active"
        if details:
            try:
                row["calibration"] = calibration(backend)
            except Exception as e:      # the rest of the row is still worth having
                row["calibration"] = {"available": False, "reason": f"{type(e).__name__}: {str(e)[:200]}"}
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
                             options.get("--circuits"), spec, details=options.get("--details") == "1")}


def draw_map(service, options) -> dict:
    """The reply to ``map``: one machine's gate map or error map, read from IBM and saved as a PNG file."""
    from .plots import save_map

    name = options.get("--name")
    if not name:
        raise ValueError("map needs --name, the machine to draw")
    path = save_map(service.backend(name), options.get("--kind", "gate_map"), options["--path"])
    return {"backend": name, "path": str(path)}


def _why(exc) -> tuple:
    """-> ("no" | "unknown", why), for a read-only question that IBM did not answer."""
    from .hosts import network_hint

    text = f"{type(exc).__name__}: {str(exc)[:300]}"
    unreached = network_hint(exc)
    if unreached and "two common causes" not in unreached:
        return "unknown", unreached
    low = text.lower()
    if any(sign in low for sign in ("401", "403", "forbidden", "not authorized", "unauthorized", "permission",
                                    "not allowed", "not entitled")):
        return "no", f"IBM refused the question for this account ({text})"
    return "unknown", f"the question could not be asked ({text})"


def account(service, workflows=None, functions=None) -> dict:
    """What the account in use is, and which of IBM's services it can use, from questions that only read.

    Nothing is uploaded, run or created to find out. A fact that reading cannot settle is ``unknown``, with
    what was found, never a guess. ``workflows`` and ``functions`` make the clients for managed workflows and
    for the Functions catalog (IBM's own by default; a test gives stand-ins).
    """
    out = {"note": "Found by read-only questions: nothing was uploaded, run or created. 'unknown' means reading "
                   "could not settle it."}
    # --- the instance and its plan
    try:
        active = service.active_instance()
        listed = list(service.instances())
        mine = [i for i in listed if active and i.get("crn") == active]
        plans = sorted({str(i.get("plan")) for i in (mine or listed) if i.get("plan")})
        out["plan"] = plans[0] if len(plans) == 1 else ("unknown" if not plans else plans)
        out["instances"] = len(listed)
        if not mine and len(listed) > 1:
            out["plan_note"] = (f"no single instance is selected, and the account has {len(listed)}: these are the "
                                "plans of all of them. Set QISKIT_IBM_INSTANCE to choose one.")
    except Exception as exc:
        out["plan"], out["plan_note"] = "unknown", _why(exc)[1]
    services = out["services"] = {}
    # --- the job service: backends this instance can run on
    try:
        backends = list(service.backends())
        services["job_service"] = {"available": "yes" if backends else "no", "basis":
                                   f"{len(backends)} backend(s) can be used by this instance"}
    except Exception as exc:
        verdict, why = _why(exc)
        services["job_service"] = {"available": verdict, "basis": why}
    # --- dry runs: IBM runs them on the mock counterpart of a device, so an account that sees none has none
    try:
        import inspect

        if "include_mocks" not in inspect.signature(service.backends).parameters:
            raise TypeError("this client's backends() does not list mock devices")
        with_mocks = list(service.backends(include_mocks=True))
        mocks = [b.name for b in with_mocks if getattr(b, "is_mock", False) or str(b.name).startswith("mock_")]
        services["dry_runs"] = {"available": "yes" if mocks else "no", "basis": (
            f"{len(mocks)} mock device(s) are offered to this instance; a dry run is priced on one" if mocks else
            "no mock device is offered to this instance, and a dry run is priced on one")}
    except TypeError:
        services["dry_runs"] = {"available": "unknown", "basis": "this version of IBM's client cannot list mock devices"}
    except Exception as exc:
        verdict, why = _why(exc)
        services["dry_runs"] = {"available": verdict, "basis": why}
    # --- managed workflows and the Functions catalog: what their service lists for this account
    if workflows is None or functions is None:
        try:
            from qiskit_ibm_catalog import ManagedWorkflowClient, QiskitFunctionsCatalog
        except ImportError:
            ManagedWorkflowClient = QiskitFunctionsCatalog = None
        workflows = workflows or ManagedWorkflowClient
        functions = functions or QiskitFunctionsCatalog
    if workflows is None:
        services["managed_workflows"] = {"available": "unknown", "basis": "qiskit-ibm-catalog is not installed here"}
    else:
        try:
            found = list(workflows().list())
            services["managed_workflows"] = (
                {"available": "yes", "basis": f"{len(found)} managed workflow(s) are uploaded for this account"} if found
                else {"available": "unknown", "basis": "the service answers for this account and lists no managed "
                      "workflow. Whether the account may upload one cannot be read: it shows when one is uploaded"})
        except Exception as exc:
            verdict, why = _why(exc)
            services["managed_workflows"] = {"available": verdict, "basis": why}
    if functions is None:
        services["functions_catalog"] = {"available": "unknown", "basis": "qiskit-ibm-catalog is not installed here"}
    else:
        try:
            found = list(functions().list())
            services["functions_catalog"] = {"available": "yes" if found else "no", "basis": (
                f"{len(found)} catalog function(s) are offered to this account" if found else
                "the catalog offers this account no function")}
        except Exception as exc:
            verdict, why = _why(exc)
            services["functions_catalog"] = {"available": verdict, "basis": why}
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("backends", "account", "map"):
        print(json.dumps({"error": "usage: python -m qwl.ibm backends [--min-qubits N] [--name NAME] [--details 1] "
                                   "[--circuits FILE --spec FILE]  |  python -m qwl.ibm account  |  "
                                   "python -m qwl.ibm map --name NAME --kind gate_map|error_map --path FILE"}))
        return 2
    options = dict(zip(argv[1::2], argv[2::2]))
    try:
        from qiskit_ibm_runtime import IBMQuantumComputeService

        service = IBMQuantumComputeService()
        if argv[0] == "account":
            result = {"account": account(service)}
        elif argv[0] == "map":
            result = {"map": draw_map(service, options)}
        else:
            result = answer(service, options)
    except Exception as e:
        result = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(result, default=str))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
