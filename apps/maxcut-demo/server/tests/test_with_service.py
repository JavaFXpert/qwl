"""The demo server against the real QWL service, served over HTTP on this machine: a real simulation of a graph,
followed through the demo to its steps and its answer. Hardware is off in that service; nothing reaches IBM."""

import pathlib
import shutil
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

service_app = pytest.importorskip("qwl_service.app")
pytest.importorskip("qiskit_aer")
import uvicorn  # noqa: E402

from qwl_service.auth import hash_key  # noqa: E402
from qwl_service.config import Config as ServiceConfig  # noqa: E402

from maxcut_demo.app import create_app  # noqa: E402
from maxcut_demo.config import Config  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[4]
KEY = "qwl_stand-in-key-of-the-demo"


@pytest.fixture
def service(tmp_path, monkeypatch):
    """The service with the MaxCut workload registered, on a free local port -> its URL."""
    workloads = tmp_path / "workloads"
    workloads.mkdir()
    shutil.copy(ROOT / "examples" / "15-maxcut-vqe.qwl.yaml", workloads / "maxcut-vqe.qwl.yaml")
    (workloads / "lib").mkdir()
    for name in ("__init__.py", "maxcut.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, workloads / "lib" / name)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):     # the demo talks to this machine
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    config = ServiceConfig(workloads=workloads, home=tmp_path / "home", planner_keys={"maxcut-demo": hash_key(KEY)},
                           require_keys=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(service_app.create_app(config), host="127.0.0.1", port=port,
                                           log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


def test_a_graph_is_simulated_by_the_service_and_followed_to_its_steps_and_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    assert demo.get("/api/session").json()["live"] is True
    r = demo.post("/api/simulations", json={"nodes": 3, "graph": [[0, 1], [1, 2], [2, 0, 2]]})
    assert r.status_code == 202, r.text
    run = r.json()["run"]
    deadline = time.monotonic() + 240
    while True:
        view = demo.get(f"/api/runs/{run}").json()
        if view["status"] not in ("queued", "running") or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert view["status"] == "completed", view
    assert view["outputs"]["cut"] == view["outputs"]["largest_cut"] == 3        # the weight-2 edge and one other
    assert len(view["steps"]) == view["evaluations"] == 30 and all(len(s["x"]) == 3 for s in view["steps"])
    assert view["backend"] == "ideal" and view["finished_at"]
    assert demo.post("/api/hardware-runs", json={"nodes": 3, "graph": [[0, 1]]}).status_code == 403
