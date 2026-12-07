"""examples/clients/maxcut_service_client.py against the service, served over HTTP on this machine as a host serves
it: real simulations, nothing reaches IBM."""

import importlib.util
import pathlib
import re
import shutil
import socket
import threading
import time

import pytest
import uvicorn

from qwl_service.app import create_app
from qwl_service.auth import hash_key
from qwl_service.config import Config
from test_service import CHICAGO, TRIANGLES, WORKLOADS, StandIn

ROOT = pathlib.Path(__file__).resolve().parents[2]
KEY = "qwl_stand-in-key-for-the-client"
spec = importlib.util.spec_from_file_location("maxcut_service_client",
                                              ROOT / "examples" / "clients" / "maxcut_service_client.py")
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


@pytest.fixture
def served(tmp_path, monkeypatch):
    """serve(**config) -> (url, engine): the service with the MaxCut example registered, on a free local port."""
    workloads = tmp_path / "workloads"
    shutil.copytree(WORKLOADS, workloads)
    shutil.copy(ROOT / "examples" / "15-maxcut-vqe.qwl.yaml", workloads / "maxcut-vqe.qwl.yaml")
    (workloads / "lib").mkdir()
    for name in ("__init__.py", "maxcut.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, workloads / "lib" / name)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):   # the client talks to this machine
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    servers = []

    def serve(**options):
        config = Config(workloads=workloads, home=tmp_path / "home", planner_keys={"web": hash_key(KEY)},
                        require_keys=True, **options)
        engine = StandIn(config)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(create_app(config, engine), host="127.0.0.1", port=port,
                                               log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.02)
        servers.append(server)
        return f"http://127.0.0.1:{port}", engine

    yield serve
    for server in servers:
        server.should_exit = True


def test_a_web_apps_server_gets_the_largest_cut_of_the_graph_it_sends(served):
    url, _ = served()
    answer = client.solve(TRIANGLES, url=url, key=KEY, every=0.2)
    assert answer["status"] == "completed" and answer["expectations_passed"] is True
    assert answer["outputs"]["cut"] == answer["outputs"]["largest_cut"] == 5
    assert answer["inputs"] == {"graph": TRIANGLES} and answer["submitted_by"] == "web"


def test_the_client_says_why_the_service_refused(served):
    url, _ = served()
    with pytest.raises(client.ServiceError) as refused:
        client.start(TRIANGLES, url=url, key="qwl_not-a-key")
    assert refused.value.status == 401 and "API key" in str(refused.value)
    answer = client.solve("two triangles", url=url, key=KEY, every=0.2)        # not a list of edges
    assert answer["status"] == "failed" and "is not a list" in answer["error"]
    with pytest.raises(client.ServiceError) as unreachable:
        client.check("sim-0", url="http://127.0.0.1:9", key=KEY)
    assert unreachable.value.status == 0


def test_the_client_waits_its_turn_when_the_queue_is_full(served):
    url, engine = served(queue_limit=1)
    engine.hold = threading.Event()
    first = client.start(TRIANGLES, url=url, key=KEY)
    with pytest.raises(client.ServiceError) as full:
        client.start(TRIANGLES, url=url, key=KEY, tries=1)
    assert full.value.status == 429 and full.value.retry_after == 30
    threading.Timer(0.5, engine.hold.set).start()
    second = client.start(TRIANGLES, url=url, key=KEY, tries=300, longest_wait=0.1)    # in once the first is done
    assert second != first and client.check(first, url=url, key=KEY)["status"] in ("running", "completed")


# ---------------------------------------------------------------- on hardware, under an approval template
PENTAGON = [[0, 1], [1, 2], [2, 3], [3, 4], [4, 0], [0, 2]]          # the graph run on ibm_kingston on 2026-12-07
APPROVER = "qwl_stand-in-approver-key"


@pytest.fixture
def hardware(served, monkeypatch):
    """(url, engine): the service with hardware on, IBM stood in, and every look at a run asking QWL again."""
    import qwl_service.app

    monkeypatch.setattr(qwl_service.app, "REFRESH_AFTER", 0)
    url, engine = served(hardware=True, approver_keys={"alice": hash_key(APPROVER)}, settle=5)
    engine.machines = [{**CHICAGO, "name": "ibm_kingston", "pending_jobs": 0}, {**CHICAGO, "name": "ibm_fez"}]
    return url, engine


def finish(engine, outputs=None):
    """IBM, as it were, finishes every run the stand-in started."""
    for state in engine.states.values():
        state.update(status="completed", outputs=outputs or {"cut": 5.0, "largest_cut": 5.0,
                                                             "partition": [[1, 2, 4], [0, 3]]})


def test_a_web_apps_server_runs_a_graph_on_hardware_under_the_template(hardware):
    url, engine = hardware
    threading.Timer(0.5, finish, [engine]).start()
    answer = client.solve_on_hardware(PENTAGON, "5ed21a81230d", url=url, key=KEY, every=0.1, within=30)
    assert answer["status"] == "completed" and answer["outputs"]["cut"] == 5.0
    assert answer["inputs"] == {"nodes": 5, "graph": PENTAGON}                # the graph's own number of nodes
    assert answer["template"]["code"] == "5ed21a81230d" and answer["submitted_by"] == "web"
    assert engine.requesters == ["web"] and "submit" not in engine.calls     # no plan, no approval code
    assert client.nodes_of([[0, 7, 2.5], [3, 1]]) == 8


def test_the_client_waits_for_a_hardware_run_already_going_or_says_so(hardware):
    url, engine = hardware
    first = client.start_on_hardware(PENTAGON, "5ed21a81230d", url=url, key=KEY)
    with pytest.raises(client.ServiceError) as busy:                            # one at a time, and once by default
        client.start_on_hardware(PENTAGON, "5ed21a81230d", url=url, key=KEY)
    assert busy.value.status == 409 and busy.value.retry_after == 60 and first in str(busy.value)
    threading.Timer(0.5, finish, [engine]).start()
    second = client.start_on_hardware(PENTAGON, "5ed21a81230d", url=url, key=KEY, tries=100, longest_wait=0.1)
    assert second != first and client.check(first, url=url, key=KEY)["status"] == "completed"


def test_the_client_reads_the_templates_budget_and_its_refusals(hardware, monkeypatch):
    """Against a MaxCut template approved under the service's home, as a person approves one at a terminal (the
    terminal check is stood in for, as in QWL's own tests), and QWL's own checks: nothing is submitted."""
    import datetime

    from qwl import templates

    url, engine = hardware
    workloads, home = engine.config.workloads, engine.config.home
    ends = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=30)).isoformat()
    text = (WORKLOADS / "maxcut-vqe.template.yaml").read_text()
    text = re.sub(r"backends: any.*", "backends: [ibm_kingston]", text)     # a list: check 3 refuses another machine
    (workloads / "web.template.yaml").write_text(text.replace('expires: "2027-01-06"', f'expires: "{ends}"'))
    monkeypatch.setenv("QWL_HOME", str(home))
    monkeypatch.setattr(templates, "at_terminal", lambda: True)
    code = templates.approve(workloads / "web.template.yaml", templates.plan(workloads / "web.template.yaml")["code"])[
        "code"]
    assert client.budget(code, url=url, key=KEY) == {"state": "active", "expires": ends, "seconds_left": 1800,
                                                       "runs_left": 6}
    engine.real = True                                                          # QWL's own checks from here
    with pytest.raises(client.ServiceError) as outside:
        client.start_on_hardware([[0, 1], [8, 0]], code, url=url, key=KEY)     # 9 nodes: the template allows 3 to 8
    assert outside.value.status == 403 and "check 4" in str(outside.value)
    with pytest.raises(client.ServiceError) as elsewhere:
        client.start_on_hardware(PENTAGON, code, backend="ibm_fez", url=url, key=KEY)
    assert elsewhere.value.status == 403 and "check 3" in str(elsewhere.value)
    with pytest.raises(client.ServiceError) as unknown:                         # a 409 that waiting does not change
        client.start_on_hardware(PENTAGON, code, backend="ibm_nowhere", url=url, key=KEY, tries=5)
    assert unknown.value.status == 409 and not unknown.value.retry_after
    templates.revoke(code)
    assert client.budget(code, url=url, key=KEY)["state"] == "revoked"
    with pytest.raises(client.ServiceError) as revoked:
        client.start_on_hardware(PENTAGON, code, url=url, key=KEY)
    assert revoked.value.status == 403 and "revoked" in str(revoked.value)
    assert engine.calls.count("submit") == 0 and client.check.__doc__
