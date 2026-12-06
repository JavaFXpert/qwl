"""qiskit_serverless, as a job of the QWL managed-workflow stand-in sees it. This is not IBM's package.

Copied into the stand-in's directory as ``job-lib/qiskit_serverless/__init__.py``, which the runner puts first
on the job's ``PYTHONPATH``. It reads the job's arguments, keeps its result and its stage in the job's folder,
and gives a runtime service only for the backends the stand-in was set up with (``qwl managed-standin --qpu``).
"""

import json
import os
import pathlib
import sys


class Job:
    QUEUED = "QUEUED"
    INITIALIZING = "INITIALIZING"
    RUNNING = "RUNNING"
    MAPPING = "MAPPING"
    OPTIMIZING_HARDWARE = "OPTIMIZING_HARDWARE"
    WAITING_QPU = "WAITING_QPU"
    EXECUTING_QPU = "EXECUTING_QPU"
    POST_PROCESSING = "POST_PROCESSING"
    DONE = "DONE"
    ERROR = "ERROR"
    CANCELED = "CANCELED"


def _job():
    folder = os.environ.get("QWL_STANDIN_JOB")
    if not folder:
        raise RuntimeError("this qiskit_serverless is the QWL managed-workflow stand-in's: it works only in a job "
                           "the stand-in started")
    return pathlib.Path(folder)


def get_arguments():
    try:
        return json.loads((_job() / "arguments.json").read_text())
    except (OSError, ValueError):
        return {}


def _encoder():
    try:
        from qiskit_ibm_runtime.utils import RuntimeEncoder

        return RuntimeEncoder
    except Exception:
        return None


def save_result(result):
    """Keep the job's result, as IBM's service does: JSON, with Qiskit's encoder where it is installed."""
    try:
        text = json.dumps(result, cls=_encoder())
    except (TypeError, ValueError) as exc:
        print(f"save_result: the result cannot be saved as JSON ({type(exc).__name__}: {exc})", file=sys.stderr)
        return False
    path = _job() / "result.json"
    tmp = path.with_name(".result.json.tmp")
    tmp.write_text(text)
    tmp.replace(path)
    return True


def update_status(status):
    """The stage a job reports while it runs: shown as 'RUNNING: <stage>'."""
    (_job() / "stage.txt").write_text(str(status))
    return True


def get_runtime_service(*args, **kw):
    """A runtime service, only for the backends the stand-in allows. Without any, quantum tasks are simulated."""
    allowed = [n for n in os.environ.get("QWL_STANDIN_QPU", "").split(",") if n]
    if not allowed:
        raise RuntimeError("the QWL managed-workflow stand-in was set up without a QPU, so a job here cannot use "
                           "one. Compile the workflow for a simulator, or set the stand-in up again with "
                           "'qwl managed-standin DIR --qpu NAME' (QPU time is then used, after the plan is approved).")
    from qiskit_ibm_runtime import QiskitRuntimeService

    def only_allowed(filters):
        return lambda b: b.name in allowed and (filters is None or filters(b))

    class StandinService(QiskitRuntimeService):
        """IBM's service, with every way of choosing a backend held to the ones the stand-in allows."""

        def backend(self, name=None, *a, **k):
            if name not in allowed:
                raise RuntimeError(f"the QWL managed-workflow stand-in allows only {', '.join(allowed)}, "
                                   f"not {name!r}")
            return super().backend(name, *a, **k)

        def backends(self, *a, filters=None, **k):
            return super().backends(*a, filters=only_allowed(filters), **k)

        def least_busy(self, *a, filters=None, **k):
            return super().least_busy(*a, filters=only_allowed(filters), **k)

    return StandinService(*args, **kw)
