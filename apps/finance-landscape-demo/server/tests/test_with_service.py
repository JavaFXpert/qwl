"""The demo server against the real QWL service, served over HTTP on this machine: a real simulation of the Price
page's option, followed through the demo to its answer. Hardware is off in that service; nothing reaches IBM."""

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

from finance_landscape_demo.app import create_app  # noqa: E402
from finance_landscape_demo.config import Config  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[4]
KEY = "qwl_stand-in-key-of-the-demo"


@pytest.fixture
def service(tmp_path, monkeypatch):
    """The service with the amplitude-estimation, quantum-features and trade-settlement workloads registered, on a free local port -> its URL."""
    workloads = tmp_path / "workloads"
    workloads.mkdir()
    shutil.copy(ROOT / "examples" / "17-amplitude-estimation.qwl.yaml", workloads / "amplitude-estimation.qwl.yaml")
    shutil.copy(ROOT / "examples" / "18-quantum-features.qwl.yaml", workloads / "quantum-features.qwl.yaml")
    shutil.copy(ROOT / "examples" / "19-trade-settlement.qwl.yaml", workloads / "trade-settlement.qwl.yaml")
    (workloads / "lib").mkdir()
    for name in ("__init__.py", "amplitude_estimation.py", "quantum_features.py", "feature_data.json",
                 "trade_settlement.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, workloads / "lib" / name)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):     # the demo talks to this machine
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    config = ServiceConfig(workloads=workloads, home=tmp_path / "home",
                           planner_keys={"finance-landscape-demo": hash_key(KEY)}, require_keys=True)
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


def test_an_option_is_priced_by_the_service_and_followed_to_its_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    assert demo.get("/api/session").json()["live"] is True
    option = {"down": 70, "up": 150, "rate": 0.02, "strike": 105}       # an option a visitor made in edit mode
    r = demo.post("/api/price/simulations", json={"model": option, "shots": 512})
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
    p = (102 - 70) / (150 - 70)                                          # the risk-neutral weight of up
    assert out["exact"] == pytest.approx(p * 45 / 1.02) and abs(out["error"]) < 1.0
    assert [t["power"] for t in out["trace"]] == [0, 1, 2, 4] and all(t["shots"] == 512 for t in out["trace"])
    assert out["ordinary"]["shots"] == 2048 and view["expectations_passed"] is True
    assert view["backend"] == "ideal" and view["finished_at"]
    assert demo.post("/api/price/hardware-runs", json={"model": option}).status_code == 403


def test_loans_are_estimated_by_the_service_and_followed_to_their_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    loans = {"pd": 10, "lgd1": 40, "lgd2": 60, "rho": 0.8, "threshold": 80, "measure": "tail"}    # the notebook's
    r = demo.post("/api/risk/simulations", json={"model": loans})
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 240
    while True:
        view = demo.get(f"/api/runs/{r.json()['run']}").json()
        if view["status"] not in ("queued", "running") or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert view["status"] == "completed", view
    out = view["outputs"]
    assert out["exact"] == pytest.approx(0.082) and abs(out["error"]) < 0.02 and view["expectations_passed"] is True


def test_a_dataset_is_compared_by_the_service_and_followed_to_its_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    r = demo.post("/api/learn/simulations", json={"model": {"dataset": "moons"}, "precision": 0.1})
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 240
    while True:
        view = demo.get(f"/api/runs/{r.json()['run']}").json()
        if view["status"] not in ("queued", "running") or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert view["status"] == "completed", view
    out = view["outputs"]
    assert set(out) == {"results", "quantum_log_loss", "constant_log_loss", "exact_quantum_log_loss", "feature_error",
                        "sizes"}
    assert out["quantum_log_loss"] == pytest.approx(0.429, abs=0.002) and out["feature_error"] < 1e-9   # the notebook's
    assert [x["representation"] for x in out["results"]] == ["original", "quadratic", "quantum", "constant"]
    assert view["expectations_passed"] is True and view["backend"] == "ideal"


def test_a_ledger_is_settled_by_the_service_and_followed_to_its_answer(service):
    demo = TestClient(create_app(Config(service_url=service, service_key=KEY, secure_cookies=False)))
    ledger = {"accounts": [[70, 0], [10, 1], [0, 1]],                              # A starts with $70: T4 can settle
              "trades": [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]}
    r = demo.post("/api/decide/simulations", json={"model": ledger, "shots": 64})
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 240
    while True:
        view = demo.get(f"/api/runs/{r.json()['run']}").json()
        if view["status"] not in ("queued", "running") or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert view["status"] == "completed", view
    out = view["outputs"]
    assert out["exact_best"]["bits"] == "0011" and out["exact_best"]["priority"] == 26    # T3 and T4
    assert out["choice"] == out["exact_best"] and out["batches"] == {"all": 16, "feasible": 6, "proposed": out["batches"]["proposed"]}
    assert len(out["per_strength"]) == 5 and view["expectations_passed"] is True and view["backend"] == "ideal"
