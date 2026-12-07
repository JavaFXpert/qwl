"""Call the QWL service's maxcut-vqe workload from a program, such as a web app's server.

The service (service/README.md) runs registered workloads on request; on Render it is deployed from render.yaml.
A simulation is queued: start() sends the graph and returns a run ID at once, and check() says how the run
stands, with its outputs once it has finished. solve() does both, and waits.

On an IBM quantum computer, a run goes under an approval template that a person approved once at a terminal
on the service (service/README.md, "Under a template"): start_on_hardware() submits it and returns its run ID,
check() follows it as it follows a simulation, and solve_on_hardware() does both, waiting (a run takes minutes).
budget() says what the template allows for the rest of the UTC day.

The key is a secret of the server that calls the service, never of the browser: give it to this program in
QWL_KEY, with the service's address in QWL_URL. Python's standard library only.

    QWL_URL=https://qwl-service.onrender.com QWL_KEY=... python maxcut_service_client.py '[[0, 1], [1, 2], [2, 0]]'
    QWL_URL=... QWL_KEY=... python maxcut_service_client.py '[[0, 1], [1, 2], [2, 0]]' --template CODE
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

WORKLOAD = "maxcut-vqe"
FINISHED = ("completed", "failed", "interrupted")


class ServiceError(Exception):
    """The service refused or could not answer; ``status`` is its HTTP status (0 when it could not be reached).
    ``retry_after`` is the seconds the service asked to wait, for 429 (simulations queued) and 409 (a hardware run
    still going). A 403 for a hardware run is a refusal that waiting does not change: the template's budget or
    run count for the day is used up, the template expired, was revoked or suspended, or the inputs are outside it
    (the message names the check)."""

    def __init__(self, status, message):
        super().__init__(f"{status}: {message}" if status else message)
        self.status, self.retry_after = status, 0.0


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


def nodes_of(graph):
    """The number of nodes a graph's edges ([i, j] or [i, j, weight]) reach: the highest node plus one."""
    return 1 + max(max(edge[0], edge[1]) for edge in graph)


def start_on_hardware(graph, template, nodes=None, backend="ibm_kingston", url=None, key=None, tries=1,
                      longest_wait=60.0):
    """Submit a run for this graph to an IBM quantum computer under the approval template ``template`` (its code),
    and return its run ID. ``nodes`` (the number of qubits) is the graph's own unless given; the template says
    which numbers it allows. The service runs one hardware run at a time: while another is going it answers 409,
    and this waits as it asks (at most ``longest_wait`` seconds at a time) and tries again, ``tries`` times in all.
    The default, once, suits a web request, which should not wait minutes: tell the user to try later instead.
    A 403 is raised at once: see ServiceError."""
    body = {"backend": backend, "template": template,
            "inputs": {"nodes": nodes if nodes is not None else nodes_of(graph), "graph": graph}}
    for attempt in range(tries):
        try:        # QWL checks the template and starts the run before answering: allow it time
            return _call("POST", f"/workloads/{WORKLOAD}/runs", body, url, key, timeout=400)["run_id"]
        except ServiceError as e:     # only a busy service asks to wait (Retry-After); another 409, such as a
            if e.status != 409 or not e.retry_after or attempt == tries - 1:    # machine not operational, does not
                raise
            time.sleep(min(e.retry_after, longest_wait))


def solve_on_hardware(graph, template, nodes=None, backend="ibm_kingston", url=None, key=None, every=15.0,
                      within=1800.0, busy_tries=20):
    """Submit a run under the template and wait for it to finish, waiting first for a run already going (up to
    ``busy_tries`` times). -> the finished run: check its ``status``. A run interrupted by a deploy of the service is
    not asked for again here, since it has used QPU time: a person continues it on the service (the answer's
    ``note`` says how). For a script or a batch job, not a web request."""
    run_id = start_on_hardware(graph, template, nodes, backend, url, key, tries=busy_tries)
    end = time.monotonic() + within
    while (answer := check(run_id, url, key))["status"] not in FINISHED:
        if time.monotonic() > end:
            raise TimeoutError(f"run {run_id} is still {answer['status']} after {within:.0f} s")
        time.sleep(every)
    return answer


def budget(template, url=None, key=None):
    """What the template allows for the rest of the UTC day: its ``state`` (active, expired, revoked or suspended),
    ``seconds_left`` and ``runs_left`` (None where the template sets no limit), and ``expires``. A web app can ask
    before offering a hardware run to its user. A run under way counts at what it reserved until IBM's charge for
    it is in."""
    found = _call("GET", f"/templates/{template}", url=url, key=key)
    limits, today = found.get("budget") or {}, found.get("today") or {}
    runs = limits.get("per_day_runs")
    return {"state": found.get("state"), "expires": found.get("expires"),
            "seconds_left": max(0, limits["per_day_seconds"] - (today.get("seconds") or 0)),
            "runs_left": None if runs is None else max(0, runs - (today.get("runs") or 0))}


def check(run_id, url=None, key=None):
    """How the run stands: ``status`` is queued (with ``ahead``, the runs before it), running, completed (with
    ``outputs``: cut, partition, largest_cut, ...; and ``expectations``), failed (with ``error``: what the
    workload said, such as a graph that is not a list of edges) or interrupted (the service restarted: a
    simulation can be asked for again; a hardware run's ``note`` says how a person continues it). A hardware
    run also has ``jobs`` (IBM's job IDs), ``usage`` once IBM has charged for it, and ``template``."""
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
    parser = argparse.ArgumentParser(description="MaxCut of a graph through the QWL service")
    parser.add_argument("graph", nargs="?", default="[[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0]]",
                        help="the edges, as JSON")
    parser.add_argument("--template", metavar="CODE", help="run on IBM hardware under this approved template "
                                                           "(uses QPU time); without it, a simulation")
    parser.add_argument("--backend", default="ibm_kingston")
    args = parser.parse_args()
    edges = json.loads(args.graph)
    if args.template:
        left = budget(args.template)
        print(f"template {args.template}: {left['state']}, {left['seconds_left']:g} s and "
              f"{left['runs_left']} run(s) left today", file=sys.stderr)
        answer = solve_on_hardware(edges, args.template, backend=args.backend)
    else:
        answer = solve(edges)
    if answer["status"] != "completed":
        sys.exit(f"{answer['status']}: {answer.get('error') or answer.get('note')}")
    out = answer["outputs"]
    print(f"cut {out['cut']} of at most {out['largest_cut']}: {out['partition'][0]} | {out['partition'][1]}")
    if answer.get("usage"):
        print(f"QPU usage {answer['usage']['qpu_seconds']:g} s, as IBM charged it", file=sys.stderr)
