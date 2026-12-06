"""Call the uploaded maxcut-vqe managed workflow from a program, such as a web app's server.

The workflow is uploaded once, from 15-maxcut-vqe.qwl.yaml with profiles/maxcut-managed.yaml, with the approval
code of its plan (``qwl deploy ... --approve CODE``, which also runs it once): uploaded without the code, it
refuses to start. After that, each call here starts a job at IBM with the graph it is given and returns at
once; the job's ID is all a later request needs to see how it stands and fetch its result. The IBM key stays on the server: IBM's client reads it from QISKIT_IBM_TOKEN.

Each job uses QPU time. IBM does not ask for QWL's approval code when a workflow is run, so whoever can reach
start() spends QPU time: put it behind your own sign-in and limits. What a job costs is fixed by the workflow
(its evaluations, precision and shots are not inputs); only the graph changes.

With a stand-in (``qwl managed-standin DIR``) on PYTHONPATH as DIR/lib, the same calls run on this machine.

    python maxcut_client.py '[[0, 1], [1, 2], [2, 0], [2, 3]]'
"""

import json
import sys
import time

from qiskit_ibm_catalog import ManagedWorkflowClient

TITLE = "maxcut-vqe"


def start(graph):
    """Start a job for this graph (edges [i, j] or [i, j, weight]) and return its ID at once."""
    return ManagedWorkflowClient().load(TITLE).run(graph=graph).job_id


def check(job_id):
    """Where the job stands, and its outputs once it has finished.

    ``status`` is QUEUED, INITIALIZING, RUNNING (with the workflow's stage, as in "RUNNING: EXECUTING_QPU"),
    DONE, ERROR or CANCELED. ``result`` holds the workflow's outputs (cut, partition, largest_cut, ...) when it
    is DONE, and ``run`` what the run says about itself: its seed and its expectations.
    """
    job = ManagedWorkflowClient().job(job_id)
    status = job.status()
    answer = {"job_id": job_id, "status": status}
    if status == "DONE":
        result = dict(job.result())
        answer["run"] = result.pop("_qwl", {})
        answer["result"] = result
    elif status == "ERROR":
        answer["error"] = job.error_message()
    return answer


if __name__ == "__main__":
    edges = json.loads(sys.argv[1]) if len(sys.argv) > 1 else [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0]]
    job_id = start(edges)
    print(f"started {job_id}", file=sys.stderr)
    while (answer := check(job_id))["status"] not in ("DONE", "ERROR", "CANCELED"):
        print(f"  {answer['status']}", file=sys.stderr)
        time.sleep(10)
    print(json.dumps(answer, indent=2, default=str))
