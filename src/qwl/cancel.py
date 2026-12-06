"""Cancel at IBM the jobs of a run that QWL started, in a process of its own.

Run as ``python -m qwl.cancel RUN_DIR``. It loads the run's own generated script (``build/workload.py``) to get
IBM's service exactly as the run did, with the run's account, cancels each job the run recorded that has not
finished, and closes the session or batch they ran in. It prints one JSON object and exits. It reads no
credentials itself: the script's service does, as it did for the run.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys


def _script(run_dir):
    path = pathlib.Path(run_dir) / "build" / "workload.py"
    spec = importlib.util.spec_from_file_location("qwl_run_being_cancelled", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = pathlib.Path(run_dir) / "state"
    return mod


def recorded_jobs(state_dir) -> list:
    """The IDs of the jobs a run recorded as submitted, in order, once each."""
    path, out = pathlib.Path(state_dir) / "events.jsonl", []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") == "job_submitted" and event.get("job_id") and event["job_id"] not in out:
            out.append(event["job_id"])
    return out


def cancel(run_dir, service=None, session_from_id=None) -> dict:
    """-> {"cancelled": [...], "finished": [...], "sessions": [...], "failed": {what: why}}."""
    if service is None:
        service = _script(run_dir)._service()
    if session_from_id is None:
        from qiskit_ibm_runtime import Session

        session_from_id = Session.from_id
    out, sessions = {"cancelled": [], "finished": [], "sessions": [], "failed": {}}, []
    for job_id in recorded_jobs(pathlib.Path(run_dir) / "state"):
        try:
            job = service.job(job_id)
            session = getattr(job, "session_id", None)
            if session and session not in sessions:
                sessions.append(session)
            if job.in_final_state():
                out["finished"].append(job_id)
            else:
                job.cancel()
                out["cancelled"].append(job_id)
        except Exception as e:      # one job that cannot be cancelled must not keep the others going
            out["failed"][job_id] = f"{type(e).__name__}: {e}"
    for session in sessions:        # a session or batch is charged while it is held: close it now
        try:
            session_from_id(session, service=service).cancel()
            out["sessions"].append(session)
        except Exception as e:
            out["failed"][f"session {session}"] = f"{type(e).__name__}: {e}"
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        print(json.dumps({"cancel": cancel(argv[0])}))
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))


if __name__ == "__main__":
    main()
