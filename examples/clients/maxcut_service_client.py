"""Call the QWL service's maxcut-vqe workload from a program, such as a web app's server.

The service (service/README.md) runs registered workloads on request; on Render it is deployed from render.yaml.
A simulation is queued: start() sends the graph and returns a run ID at once, and check() says how the run
stands, with its outputs once it has finished. solve() does both, and waits.

The key is a secret of the server that calls the service, never of the browser: give it to this program in
QWL_KEY, with the service's address in QWL_URL. Python's standard library only.

    QWL_URL=https://qwl-service.onrender.com QWL_KEY=... python maxcut_service_client.py '[[0, 1], [1, 2], [2, 0]]'
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

WORKLOAD = "maxcut-vqe"
FINISHED = ("completed", "failed", "interrupted")


class ServiceError(Exception):
    """The service refused or could not answer; ``status`` is its HTTP status (0 when it could not be reached)."""

    def __init__(self, status, message):
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status


def _call(method, path, body=None, url=None, key=None, timeout=30):
    url = (url or os.environ["QWL_URL"]).rstrip("/")
    request = urllib.request.Request(url + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key or os.environ['QWL_KEY']}",
                                              "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e)
        except ValueError:
            said = {}
        message = said.get("detail") or said.get("error") or e.reason
        error = ServiceError(e.code, message if isinstance(message, str) else json.dumps(message))
        error.retry_after = float(e.headers.get("Retry-After") or 0)
        raise error from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise ServiceError(0, f"the service could not be reached: {e}") from None


def start(graph, url=None, key=None, tries=5, longest_wait=30.0):
    """Queue a simulation for this graph (edges [i, j] or [i, j, weight]) and return its run ID at once.
    When the service's queue is full (429) it waits as the service asks, at most ``longest_wait`` seconds at a
    time, and tries again, ``tries`` times in all."""
    for attempt in range(tries):
        try:
            return _call("POST", f"/workloads/{WORKLOAD}/simulations", {"inputs": {"graph": graph}}, url, key)["run_id"]
        except ServiceError as e:
            if e.status != 429 or attempt == tries - 1:
                raise
            time.sleep(min(e.retry_after or longest_wait, longest_wait))


def check(run_id, url=None, key=None):
    """How the run stands: ``status`` is queued (with ``ahead``, the runs before it), running, completed (with
    ``outputs``: cut, partition, largest_cut, ...; and ``expectations``), failed (with ``error``: what the
    workload said, such as a graph that is not a list of edges) or interrupted (the service restarted: ask again)."""
    return _call("GET", f"/runs/{run_id}", url=url, key=key)


def solve(graph, url=None, key=None, every=1.0, within=300.0, again=1):
    """Start a run for this graph and wait for it; a run interrupted by a restart of the service is asked for
    again, ``again`` times. -> the finished run (check its ``status``)."""
    end = time.monotonic() + within
    for attempt in range(again + 1):
        run_id = start(graph, url, key)
        while (answer := check(run_id, url, key))["status"] not in FINISHED:
            if time.monotonic() > end:
                raise TimeoutError(f"run {run_id} is still {answer['status']} after {within:.0f} s")
            time.sleep(every)
        if answer["status"] != "interrupted" or attempt == again:
            return answer


if __name__ == "__main__":
    edges = json.loads(sys.argv[1]) if len(sys.argv) > 1 else [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0]]
    answer = solve(edges)
    if answer["status"] != "completed":
        sys.exit(f"{answer['status']}: {answer.get('error')}")
    out = answer["outputs"]
    print(f"cut {out['cut']} of at most {out['largest_cut']}: {out['partition'][0]} | {out['partition'][1]}")
