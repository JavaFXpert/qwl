"""The demo server against the real QWL service, served over HTTP on this machine: a real simulation of a case,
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

from portfolio_allocation_demo.app import create_app  # noqa: E402
from portfolio_allocation_demo.config import Config  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[4]
KEY = "qwl_stand-in-key-of-the-demo"


@pytest.fixture
def service(tmp_path, monkeypatch):
    """The service with the portfolio-allocation workload registered, on a free local port -> its URL."""
    workloads = tmp_path / "workloads"
    workloads.mkdir()
    shutil.copy(ROOT / "examples" / "20-portfolio-allocation.qwl.yaml", workloads / "portfolio-allocation.qwl.yaml")
    (workloads / "lib").mkdir()
    for name in ("__init__.py", "portfolio_allocation.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, workloads / "lib" / name)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):     # the demo talks to this machine
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    config = ServiceConfig(workloads=workloads, home=tmp_path / "home",
                           planner_keys={"portfolio-allocation-demo": hash_key(KEY)}, require_keys=True)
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


def test_a_case_is_simulated_by_the_service_and_followed_to_its_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    assert demo.get("/api/session").json()["live"] is True
    four = [[5, 3, 1, 3], [8, 8, 2, 5], [4, 1, 3, 2], [2, -4, 1, 3]]            # the notebook's four assets
    high_fees = {"menu": four, "rebalance": True, "fee_rate": 0.1, "fixed_fee": 5, "sector_cap": 2,
                 "limit_risk": True, "cvar_limit": 10, "shots": 256}             # the notebook's "High fees"
    r = demo.post("/api/simulations", json=high_fees)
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
    assert out["exact"]["feasible"] == 1 and [b["holding"] for b in out["exact"]["profit_best"]] == ["1111"]
    assert len(out["per_circuit"]) == 6 and out["strengths"]["sufficient"] == 3
    assert {m["method"] for m in out["methods"]} == {"QAOA weak", "QAOA sufficient", "Local 80", "Local grid 237",
                                                     "Uniform 3072"}
    assert view["expectations_passed"] is True and view["backend"] == "ideal" and view["finished_at"]
    assert demo.post("/api/hardware-runs", json=high_fees).status_code == 403
