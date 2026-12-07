"""The demo server against the real QWL service, served over HTTP on this machine: a real simulation of a menu,
followed through the demo to its answer. Hardware is off in that service; nothing reaches IBM."""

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

from portfolio_selection_demo.app import create_app  # noqa: E402
from portfolio_selection_demo.config import Config  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[4]
KEY = "qwl_stand-in-key-of-the-demo"


@pytest.fixture
def service(tmp_path, monkeypatch):
    """The service with the portfolio-selection workload registered, on a free local port -> its URL."""
    workloads = tmp_path / "workloads"
    workloads.mkdir()
    shutil.copy(ROOT / "examples" / "16-portfolio-selection.qwl.yaml", workloads / "portfolio-selection.qwl.yaml")
    (workloads / "lib").mkdir()
    for name in ("__init__.py", "portfolio_selection.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, workloads / "lib" / name)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):     # the demo talks to this machine
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    config = ServiceConfig(workloads=workloads, home=tmp_path / "home",
                           planner_keys={"portfolio-selection-demo": hash_key(KEY)}, require_keys=True)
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


def test_a_menu_is_simulated_by_the_service_and_followed_to_its_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    assert demo.get("/api/session").json()["live"] is True
    four = [[8, 8, 2, 5], [4, 1, 3, 2], [2, -4, 1, 3], [10, 10, 3, 6]]          # the page's "Four, with a hedge"
    r = demo.post("/api/simulations", json={"assets": 4, "menu": four, "confidence": 0.99, "cvar_limit": 7})
    assert r.status_code == 202, r.text
    run = r.json()["run"]
    deadline = time.monotonic() + 240
    while True:
        view = demo.get(f"/api/runs/{run}").json()
        if view["status"] not in ("queued", "running") or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert view["status"] == "completed", view
    out = view["outputs"]
    assert out["choice"] == out["exact_best"] and out["choice"]["cvar"] <= 7 and len(out["per_weight"]) == 9
    assert all(len(a["bits"]) == 4 for a in out["archive"]) and view["expectations_passed"] is True
    assert view["backend"] == "ideal" and view["finished_at"]
    assert demo.post("/api/hardware-runs", json={"assets": 4, "menu": four}).status_code == 403
