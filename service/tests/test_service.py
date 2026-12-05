"""Tests of the QWL service. Simulations use the ideal simulator (and one fake backend), through the real qwl
command line. Nothing reaches IBM: where a test follows a hardware run, the engine's IBM-facing methods are
stand-ins, and where real QWL checks an approval code there is no account and no network."""

import json
import pathlib
import shutil

import pytest
from fastapi.testclient import TestClient

from qwl_service.app import create_app
from qwl_service.config import Config
from qwl_service.engine import CliEngine, EngineError, set_arguments

HERE = pathlib.Path(__file__).resolve().parent
WORKLOADS = HERE.parent / "workloads"
NAME = "bell-demo-direct"
CHICAGO = {"name": "ibm_chicago", "qubits": 133, "pending_jobs": 3, "status": "active", "operational": True,
           "ready": True}


class StandIn(CliEngine):
    """The real engine for everything local; stand-ins for whatever would contact IBM."""

    def __init__(self, config, machines=(CHICAGO,), real_submit=False):
        super().__init__(config)
        self.machines, self.real_submit, self.calls = list(machines), real_submit, []
        self.states = {}

    async def backends(self):
        self.calls.append("backends")
        return self.machines

    async def plan(self, path, inputs, backend):
        self.calls.append("plan")
        return await super().plan(path, inputs, backend)

    async def submit(self, path, inputs, backend, approval_code):
        self.calls.append("submit")
        if self.real_submit:
            return await super().submit(path, inputs, backend, approval_code)
        run_id = "bell-demo-direct-20261205-120000-abcd"
        self.states[run_id] = {"run_id": run_id, "status": "waiting", "jobs": [{"task": "readout", "job_id": "d0job"}],
                               "waiting_for": {"task": "readout", "job_id": "d0job", "job_status": "QUEUED"},
                               "files": "/somewhere/on/the/server"}
        return self.states[run_id]

    async def collect(self, run_id, account=True):
        self.calls.append("collect")
        if run_id in self.states:
            return self.states[run_id]
        return await super().collect(run_id, account)


@pytest.fixture
def make(tmp_path):
    """make(hardware=False, engine=None) -> a TestClient (use it in a with-block) and its engine."""
    workloads = tmp_path / "workloads"
    shutil.copytree(WORKLOADS, workloads)

    def build(hardware=False, engine=None, **engine_options):
        config = Config(workloads=workloads, home=tmp_path / "home", hardware=hardware, collect_interval=3600,
                        settle=5)
        engine = engine or StandIn(config, **engine_options)
        return TestClient(create_app(config, engine)), engine

    build.home = tmp_path / "home"
    build.workloads = workloads
    return build


# ---------------------------------------------------------------- workloads
def test_lists_only_registered_workloads(make, tmp_path):
    outside = tmp_path / "elsewhere.qwl.yaml"
    outside.write_text((WORKLOADS / f"{NAME}.qwl.yaml").read_text())
    (make.workloads / "linked.qwl.yaml").symlink_to(outside)        # a link out of the directory is not served
    client, _ = make()
    with client:
        listed = client.get("/workloads").json()["workloads"]
        assert [w["name"] for w in listed] == [NAME]
        assert listed[0]["inputs"] == {"shots": 1000} and listed[0]["expectations"] == 2
        for name in ("linked", "analysis", "elsewhere", "nope"):
            assert client.post(f"/workloads/{name}/validate").status_code == 404


def test_validate(make):
    client, _ = make()
    with client:
        found = client.post(f"/workloads/{NAME}/validate").json()
        assert found["valid"] is True and found["uses_qpu"] is False and found["circuits"] == ["bell"]
        bad = client.post(f"/workloads/{NAME}/validate", json={"inputs": {"nope": 3}}).json()
        assert bad["valid"] is False and "nope" in bad["errors"][0]["message"]


def test_a_workload_or_code_in_the_request_is_refused(make):
    client, engine = make(hardware=True)
    document = (WORKLOADS / f"{NAME}.qwl.yaml").read_text()
    with client:
        for path, body in ((f"/workloads/{NAME}/validate", {"document": document}),
                           (f"/workloads/{NAME}/simulate", {"document": document}),
                           (f"/workloads/{NAME}/simulate", {"python": "import os"}),
                           (f"/workloads/{NAME}/runs", {"backend": "ibm_chicago", "approval_code": "0" * 12,
                                                        "document": document})):
            assert client.post(path, json=body).status_code == 422
    assert engine.calls == []


# ---------------------------------------------------------------- simulation
def test_simulate_bell_demo_meets_both_expectations(make):
    client, _ = make()
    with client:
        r = client.post(f"/workloads/{NAME}/simulate", json={"simulator": "ideal"})
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["status"] == "completed" and found["target"] == "ideal simulator"
    histogram, summary = found["outputs"]["histogram"], found["outputs"]["summary"]
    assert set(histogram) <= {"00", "11"} and sum(histogram.values()) == 1000
    assert summary["zz_correlation"] > 0.9 and summary["entangled"] is True
    assert found["expectations_passed"] is True
    assert {e["name"]: e["status"] for e in found["expectations"]} == {
        "only correlated outcomes": "passed", "strong ZZ correlation": "passed"}
    assert "files" not in found and found["run_id"].startswith(NAME)


def test_simulate_takes_inputs_and_a_seed(make):
    client, _ = make()
    with client:
        first, again = (client.post(f"/workloads/{NAME}/simulate", json={"inputs": {"shots": 200}, "seed": 7}).json()
                        for _ in range(2))
    assert first["inputs"] == {"shots": 200} and first["outputs"]["summary"]["shots"] == 200
    assert first["seed"] == 7 and first["outputs"] == again["outputs"] and first["run_id"] != again["run_id"]


def test_simulate_on_a_fake_backend(make):
    client, _ = make()
    with client:
        found = client.post(f"/workloads/{NAME}/simulate", json={"simulator": "FakeManilaV2"}).json()
    assert found["status"] == "completed" and "FakeManilaV2" in found["target"]
    assert len(found["expectations"]) == 2 and sum(found["outputs"]["histogram"].values()) == 1000


def test_simulate_refuses_what_it_cannot_run(make):
    client, _ = make()
    with client:
        assert client.post(f"/workloads/{NAME}/simulate", json={"simulator": "ibm_chicago"}).status_code == 422
        assert client.post(f"/workloads/{NAME}/simulate", json={"simulator": "--backend"}).status_code == 422
        r = client.post(f"/workloads/{NAME}/simulate", json={"inputs": {"nope": 1}})
        assert r.status_code == 422 and "nope" in r.json()["error"]
        assert client.post(f"/workloads/{NAME}/simulate", json={"inputs": {"-x": 1}}).status_code == 422


def test_set_arguments_are_the_same_for_the_same_inputs():
    assert set_arguments({"b": "text with spaces", "a": 3, "c": True, "d": [1, 2], "e": 0.5}) == [
        "--set", "a=3", "--set", "b=text with spaces", "--set", "c=true", "--set", "d=[1, 2]", "--set", "e=0.5"]
    for bad in ({"1x": 1}, {"a b": 1}, {"x": None}, {"x": float("nan")}):
        with pytest.raises(EngineError):
            set_arguments(bad)


def test_a_simulation_gets_no_ibm_credentials(make, monkeypatch):
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-token-0123456789")
    _, engine = make()
    assert "QISKIT_IBM_TOKEN" not in engine._env(account=False)
    assert engine._env(account=True)["QISKIT_IBM_TOKEN"] == "stand-in-token-0123456789"


# ---------------------------------------------------------------- hardware: approval
def test_hardware_is_off_by_default(make):
    client, engine = make()
    with client:
        assert client.get("/backends").status_code == 403
        assert client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).status_code == 403
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": "0" * 12})
        assert r.status_code == 403 and "QWL_SERVICE_HARDWARE" in r.json()["detail"]
    assert engine.calls == []


def test_a_hardware_run_without_an_approval_code_is_refused(make):
    client, engine = make(hardware=True)
    with client:
        for body in ({"backend": "ibm_chicago"}, {"backend": "ibm_chicago", "approval_code": ""},
                     {"backend": "ibm_chicago", "approval_code": None}):
            r = client.post(f"/workloads/{NAME}/runs", json=body)
            assert r.status_code == 403 and "approval_code" in r.json()["detail"]
        assert client.get("/runs").json() == {"runs": []}
    assert engine.calls == []                     # not even the backends were asked about
    assert not (make.home / "runs").exists()


def test_least_busy_is_not_a_backend_to_approve(make):
    client, engine = make(hardware=True)
    with client:
        for backend in ("least_busy", "ibm chicago", "--simulator"):
            r = client.post(f"/workloads/{NAME}/runs", json={"backend": backend, "approval_code": "0" * 12})
            assert r.status_code == 422
            assert client.post(f"/workloads/{NAME}/plan", json={"backend": backend}).status_code == 422
    assert engine.calls == []


def test_the_backend_is_checked_again_before_submitting(make):
    down = dict(CHICAGO, operational=False, status="maintenance")
    for machines, why in (([dict(CHICAGO, name="ibm_torino")], "not among"), ([down], "not operational")):
        client, engine = make(hardware=True, machines=machines)
        with client:
            r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": "0" * 12})
        assert r.status_code == 409 and why in r.json()["detail"]
        assert engine.calls == ["backends"]


def test_qwl_refuses_a_code_that_is_not_from_this_plan(make):
    client, engine = make(hardware=True, real_submit=True)
    with client:
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": "0123456789ab"})
    assert r.status_code == 403 and "approval" in r.json()["error"].lower()
    assert engine.calls == ["backends", "submit"]
    assert not list(make.home.glob("runs/*")) and not list(make.home.glob("service/runs/*"))


def test_plan_gives_the_code_that_qwl_then_accepts(make):
    """Offline, with no IBM account: the plan's code passes QWL's approval check, and QWL stops at the account."""
    client, engine = make(hardware=True, real_submit=True)
    with client:
        assert client.post(f"/workloads/{NAME}/simulate").json()["expectations_passed"] is True
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"})
        assert plan.status_code == 200, plan.text
        found = plan.json()
        code = found["approval_code"]
        assert found["uses_qpu"] is True and "passed" in found["expectations"]["statement"]
        assert f"/workloads/{NAME}/runs" in found["next"] and "files" not in found
        other = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago", "inputs": {"shots": 10}})
        assert other.json()["approval_code"] != code          # the code covers the inputs

        # The plan's code with other inputs is refused by QWL ...
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": code,
                                                          "inputs": {"shots": 10}})
        assert r.status_code == 403 and "approv" in r.json()["error"]
        # ... and with the planned inputs it is accepted, and QWL stops because no IBM account is set up here.
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": code})
        assert r.status_code == 422 and "IBM Quantum account" in r.json()["error"]
    assert not list(make.home.glob("runs/*")) and not list(make.home.glob("service/runs/*"))


# ---------------------------------------------------------------- hardware: following a run
def test_the_collector_follows_a_run_to_its_result(make):
    client, engine = make(hardware=True)
    with client:
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": "0" * 12})
        assert r.status_code == 202, r.text
        run_id = r.json()["run_id"]
        assert r.json()["status"] == "waiting" and r.json()["jobs"][0]["job_id"] == "d0job"
        assert "files" not in r.json()

        engine.states[run_id] = {"run_id": run_id, "status": "completed", "jobs": [{"task": "readout", "job_id": "d0job"}],
                                 "outputs": {"histogram": {"00": 497, "11": 491, "01": 12}},
                                 "expectations": [{"name": "only correlated outcomes", "status": "passed"}],
                                 "expectations_passed": True}
        assert client.portal.call(client.app.state.service.collect_pending) == 1
        found = client.get(f"/runs/{run_id}").json()
        assert found["status"] == "completed" and found["expectations_passed"] is True
        assert found["outputs"]["histogram"]["00"] == 497 and found["workload"] == NAME
        assert client.portal.call(client.app.state.service.collect_pending) == 0     # finished: left alone
        assert engine.calls.count("collect") == 1
        assert client.get("/runs").json()["runs"][0]["status"] == "completed"
        assert client.get("/runs/no-such-run").status_code == 404


def test_runs_survive_a_restart(make):
    client, _ = make(hardware=True)
    with client:
        run_id = client.post(f"/workloads/{NAME}/runs",
                             json={"backend": "ibm_chicago", "approval_code": "0" * 12}).json()["run_id"]
    again, engine = make(hardware=True)
    engine.states[run_id] = {"run_id": run_id, "status": "completed", "outputs": {"histogram": {"00": 1}}}
    with again:
        assert again.portal.call(again.app.state.service.collect_pending) == 1
        assert again.get(f"/runs/{run_id}").json()["status"] == "completed"


def test_one_service_per_qwl_home(make):
    first, _ = make()
    second, _ = make()
    with first:
        with pytest.raises(RuntimeError, match="already using"):
            with second:
                pass


# ---------------------------------------------------------------- credentials
def test_health_reports_the_account_without_revealing_it(make, monkeypatch):
    token, instance = "stand-in-token-0123456789", "crn:v1:stand-in:instance:0123"
    monkeypatch.setenv("QISKIT_IBM_TOKEN", token)
    monkeypatch.setenv("QISKIT_IBM_INSTANCE", instance)
    client, engine = make(hardware=True)
    with client:
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["can_simulate"] is True
        assert r.json()["ibm_account"]["QISKIT_IBM_TOKEN"] == "set and well formed"
        assert r.json()["pins_match"] is True, r.json().get("pin_differences")
        assert token not in r.text and instance not in r.text

        # Text that comes back from qwl is scrubbed of them before it is kept or returned.
        run_id = client.post(f"/workloads/{NAME}/runs",
                             json={"backend": "ibm_chicago", "approval_code": "0" * 12}).json()["run_id"]

        async def leaky(run_id, account=True):
            raise EngineError(f"sign-in failed for {token} on {instance}", status=502)

        engine.collect = leaky
        client.portal.call(client.app.state.service.collect_pending)
        r = client.get(f"/runs/{run_id}")
        assert "[redacted]" in r.json()["last_error"] and token not in r.text and instance not in r.text
    kept = "".join(p.read_text() for p in make.home.glob("service/runs/*.json"))
    assert token not in kept and instance not in kept and json.loads(kept)["last_error"]
