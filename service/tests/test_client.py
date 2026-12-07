"""examples/clients/maxcut_service_client.py against the service, served over HTTP on this machine as a host serves
it: real simulations, nothing reaches IBM."""

import importlib.util
import pathlib
import shutil
import socket
import threading
import time

import pytest
import uvicorn

from qwl_service.app import create_app
from qwl_service.auth import hash_key
from qwl_service.config import Config
from test_service import TRIANGLES, WORKLOADS, StandIn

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
