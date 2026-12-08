"""Tests of the QWL service. Simulations use the ideal simulator (and one fake backend), through the real qwl
command line. Nothing reaches IBM: where a test follows a hardware run, the engine's IBM-facing methods are
stand-ins, and where real QWL plans or checks an approval code there is no account and no network."""

import asyncio
import io
import json
import pathlib
import shutil
import threading
import time
from contextlib import redirect_stdout

import pytest
from fastapi.testclient import TestClient

from qwl_service.__main__ import main
from qwl_service.app import create_app
from qwl_service.auth import Keys, hash_key, parse
from qwl_service.config import Config
from qwl_service.engine import CliEngine, EngineError, set_arguments

HERE = pathlib.Path(__file__).resolve().parent
WORKLOADS = HERE.parent / "workloads"
NAME = "bell-demo-direct"
CODE = "0" * 12                 # the approval code the stand-in plan gives
CHICAGO = {"name": "ibm_chicago", "qubits": 133, "pending_jobs": 3, "status": "active", "operational": True,
           "ready": True}
FEZ = {**CHICAGO, "name": "ibm_fez", "pending_jobs": 0}
PLANNER_KEY, APPROVER_KEY = "qwl_stand-in-planner-key", "qwl_stand-in-approver-key"
PLANNER = {"Authorization": f"Bearer {PLANNER_KEY}"}
APPROVER = {"Authorization": f"Bearer {APPROVER_KEY}"}
RUN = {"backend": "ibm_chicago", "approval_code": CODE}


class StandIn(CliEngine):
    """The real engine for everything local; stand-ins for whatever would contact IBM, unless ``real``: then
    QWL plans and checks codes itself (with no account and no network, it stops before reaching IBM)."""

    def __init__(self, config, machines=(CHICAGO,), real=False):
        super().__init__(config)
        self.machines, self.real, self.calls, self.states = list(machines), real, [], {}
        self.submit_delay, self.submit_error, self.queue, self.listing_error = 0, None, 0, None
        self.hold = None             # a threading.Event: while it is not set, simulations wait for it

    async def simulate(self, path, inputs, simulator, seed=None):
        while self.hold is not None and not self.hold.is_set():
            await asyncio.sleep(0.02)
        return await super().simulate(path, inputs, simulator, seed)

    async def backends(self):
        self.calls.append("backends")
        if self.listing_error:
            raise self.listing_error
        return self.machines

    async def backend(self, name):
        self.calls.append("backend")
        for machine in self.machines:
            if machine["name"] == name:
                return machine
        raise EngineError(f"{name} is not among the backends this IBM account can use now", status=409)

    async def plan(self, path, inputs, backend):
        self.calls.append("plan")
        if self.real:
            return await super().plan(path, inputs, backend)
        return {"valid": True, "uses_qpu": True, "approval_code": CODE, "plan": "readout: sample bell on ibm_chicago",
                "inputs": inputs, "files": "/somewhere/on/the/server", "circuit_details": {"bell": {"qubits": 2}},
                "queue": {"checked": True, "backend": backend, "qubits": 120, "operational": True,
                          "pending_jobs": self.queue, "status": "active", "ready": True}}

    @property
    def asked(self):
        """The calls made, without the list of backends a plan asks for alongside (in the background)."""
        return [c for c in self.calls if c != "backends"]

    async def submit(self, path, inputs, backend, approval_code):
        self.calls.append("submit")
        if self.real:
            return await super().submit(path, inputs, backend, approval_code)
        await asyncio.sleep(self.submit_delay)
        if self.submit_error:
            raise self.submit_error
        run_id = f"bell-demo-direct-20261206-120000-{len(self.states):04d}"
        self.states[run_id] = {"run_id": run_id, "status": "waiting", "jobs": [{"task": "readout", "job_id": "d0job"}],
                               "waiting_for": {"task": "readout", "job_id": "d0job", "job_status": "QUEUED"},
                               "files": "/somewhere/on/the/server"}
        return self.states[run_id]

    async def submit_templated(self, path, inputs, backend, template, requester):
        self.calls.append("submit_templated")
        self.requesters = [*getattr(self, "requesters", []), requester]
        if self.real:                # QWL's own checks; with no IBM account it starts nothing
            return await super().submit_templated(path, inputs, backend, template, requester)
        run_id = f"bell-demo-direct-20261207-120000-{len(self.states):04d}"
        self.states[run_id] = {"run_id": run_id, "status": "running", "jobs": [{"task": "readout", "job_id": "d1job"}],
                               "template": {"code": template, "reserved_seconds": 30, "settled_seconds": None,
                                            "state": "active"}}
        return self.states[run_id]

    async def collect(self, run_id, account=True):
        self.calls.append("collect")
        if run_id in self.states:
            return self.states[run_id]
        return await super().collect(run_id, account)


@pytest.fixture
def make(tmp_path):
    """make(hardware=False, keys=..., **engine options) -> (TestClient, engine). With hardware on, the service has a
    planner key (app) and an approver key (alice), and the client sends the planner's key unless told otherwise."""
    workloads = tmp_path / "workloads"
    shutil.copytree(WORKLOADS, workloads)

    def build(hardware=False, keys=None, approval_hours=24.0, queue_limit=20, require_keys=False, **engine_options):
        if keys is None:
            keys = ({"app": hash_key(PLANNER_KEY)}, {"alice": hash_key(APPROVER_KEY)}) if hardware else ({}, {})
        config = Config(workloads=workloads, home=tmp_path / "home", hardware=hardware, collect_interval=3600,
                        settle=5, planner_keys=keys[0], approver_keys=keys[1], approval_hours=approval_hours,
                        queue_limit=queue_limit, require_keys=require_keys)
        engine = StandIn(config, **engine_options)
        return TestClient(create_app(config, engine), headers=PLANNER if keys[0] else {}), engine

    build.home = tmp_path / "home"
    build.workloads = workloads
    return build


def approved(client, inputs=None):
    """Plan the demo on ibm_chicago and have alice approve it; -> the approval code."""
    plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago", "inputs": inputs or {}})
    assert plan.status_code == 200, plan.text
    code = plan.json()["approval_code"]
    r = client.post(f"/plans/{code}/approve", headers=APPROVER)
    assert r.status_code == 200 and r.json()["state"] == "approved", r.text
    return code


def approval_file(make, code=CODE):
    return make.home / "service" / "approvals" / f"{code}.json"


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
                           (f"/workloads/{NAME}/runs", {**RUN, "document": document})):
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


# ---------------------------------------------------------------- keys
def test_hardware_needs_an_approver_key(make, tmp_path):
    for keys in (({}, {}), ({"app": hash_key(PLANNER_KEY)}, {})):
        with pytest.raises(RuntimeError, match="approver key"):
            make(hardware=True, keys=keys)


def test_keys_are_required_once_there_are_any(make):
    client, engine = make(hardware=True)
    with client:
        assert client.get("/health", headers={"Authorization": ""}).status_code == 200
        for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}, {"Authorization": PLANNER_KEY},
                        {"Authorization": f"Basic {PLANNER_KEY}"}):
            for method, path in (("get", "/workloads"), ("post", f"/workloads/{NAME}/simulate"), ("get", "/runs"),
                                 ("post", f"/workloads/{NAME}/plan"), ("post", f"/plans/{CODE}/approve"),
                                 ("get", "/backends")):
                r = getattr(client, method)(path, headers=headers)
                assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer", (path, headers)
        assert client.get("/workloads").status_code == 200
        assert client.get("/workloads", headers=APPROVER).status_code == 200
    assert engine.calls == []


def test_key_entries_and_the_new_key_command():
    out = io.StringIO()
    with redirect_stdout(out):
        assert main(["new-key", "bob"]) == 0
    lines = [line.strip() for line in out.getvalue().splitlines()]
    key, entry = lines[1], lines[3]
    assert key.startswith("qwl_") and entry == f"bob={hash_key(key)}" and key not in entry
    keys = Keys({}, parse(f"{entry}, carol={hash_key('x' * 20)}", "V"))
    assert keys.identify(key).name == "bob" and keys.identify(key).role == "approver"
    assert keys.identify("x" * 20).name == "carol" and keys.identify("nope") is None
    for bad in ("bob", "bob=1234", f"bob={hash_key(key)},bob={hash_key(key)}", f"b ob={hash_key(key)}x"):
        with pytest.raises(ValueError):
            parse(bad, "V")
    with pytest.raises(ValueError, match="both planner and approver"):
        Keys({"bob": hash_key("a")}, {"bob": hash_key("b")})
    assert main(["new-key"]) == 2


# ---------------------------------------------------------------- hardware: approval
def test_hardware_is_off_by_default(make):
    client, engine = make()
    with client:
        assert client.get("/backends").status_code == 403
        assert client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).status_code == 403
        r = client.post(f"/workloads/{NAME}/runs", json=RUN)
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
            r = client.post(f"/workloads/{NAME}/runs", json={"backend": backend, "approval_code": CODE})
            assert r.status_code == 422
            assert client.post(f"/workloads/{NAME}/plan", json={"backend": backend}).status_code == 422
    assert engine.calls == []


def test_a_plan_nobody_approved_is_refused(make):
    client, engine = make(hardware=True)
    with client:
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).json()
        assert plan["approval"]["state"] == "planned" and plan["approval"]["planned_by"] == "app"
        assert f"/plans/{CODE}/approve" in plan["next"] and "files" not in plan
        r = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert r.status_code == 403 and "has not been approved" in r.json()["detail"]
        r = client.post(f"/workloads/{NAME}/runs", json={**RUN, "approval_code": "abcdef012345"})
        assert r.status_code == 403                                  # a code no plan gave
    assert engine.asked == ["plan"]


def test_only_an_approver_approves(make):
    client, engine = make(hardware=True)
    with client:
        client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"})
        r = client.post(f"/plans/{CODE}/approve")                    # the planner's key
        assert r.status_code == 403 and "approver" in r.json()["detail"]
        shown = client.get(f"/plans/{CODE}", headers=APPROVER).json()
        assert shown["state"] == "planned" and shown["plan"]["plan"].startswith("readout")
        assert client.post("/plans/abcdef012345/approve", headers=APPROVER).status_code == 404
        assert client.post("/plans/..%2Fx/approve", headers=APPROVER).status_code == 404
        r = client.post(f"/plans/{CODE}/approve", headers=APPROVER)
        assert r.status_code == 200 and r.json()["approved_by"] == "alice" and r.json()["expires_at"]
        assert client.get("/plans").json()["plans"][0]["state"] == "approved"


def test_an_approval_allows_one_run(make):
    client, engine = make(hardware=True)
    with client:
        approved(client)
        first = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert first.status_code == 202, first.text
        assert first.json()["approved_by"] == "alice" and first.json()["submitted_by"] == "app"
        again = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert again.status_code == 409 and first.json()["run_id"] in again.json()["detail"]
        assert engine.calls.count("submit") == 1
        assert client.post(f"/plans/{CODE}/approve", headers=APPROVER).status_code == 409

        # Planned again, it needs approving again: then it runs once more.
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).json()
        assert plan["approval"]["state"] == "planned"
        assert client.post(f"/workloads/{NAME}/runs", json=RUN).status_code == 403
        assert client.post(f"/plans/{CODE}/approve", headers=APPROVER).status_code == 200
        busy = client.post(f"/workloads/{NAME}/runs", json=RUN)            # one hardware run at a time
        assert busy.status_code == 409 and busy.headers["retry-after"] == "60"
        assert f"run {first.json()['run_id']} is still going (waiting)" in busy.json()["detail"]
        assert client.get(f"/plans/{CODE}").json()["state"] == "approved"   # the approval is still good
        engine.states[first.json()["run_id"]]["status"] = "completed"
        second = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert second.status_code == 202 and second.json()["run_id"] != first.json()["run_id"]
        history = client.get(f"/plans/{CODE}").json()["history"]
        assert [h["used_by_run"] for h in history] == [first.json()["run_id"]]


def test_an_approval_is_for_the_plan_it_approved(make):
    client, engine = make(hardware=True)
    with client:
        approved(client)
        for other in ({"inputs": {"shots": 10}}, {"backend": "ibm_torino"}):
            r = client.post(f"/workloads/{NAME}/runs", json={**RUN, **other})
            assert r.status_code == 409 and "was approved for" in r.json()["detail"]
    assert "submit" not in engine.calls


def test_an_approval_expires(make):
    client, _ = make(hardware=True)
    with client:
        approved(client)
        record = json.loads(approval_file(make).read_text())
        record["approved"] -= 25 * 3600
        approval_file(make).write_text(json.dumps(record))
        r = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert r.status_code == 403 and "expired" in r.json()["detail"]
        assert client.get(f"/plans/{CODE}").json()["expired"] is True
        assert client.post(f"/plans/{CODE}/approve", headers=APPROVER).status_code == 200    # a person, again
        assert client.post(f"/workloads/{NAME}/runs", json=RUN).status_code == 202


def test_two_submissions_at_once_use_one_approval_once(make):
    client, engine = make(hardware=True)
    engine.submit_delay = 0.5
    with client:
        approved(client)
        answers = []
        threads = [threading.Thread(target=lambda: answers.append(client.post(f"/workloads/{NAME}/runs", json=RUN)))
                   for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert sorted(r.status_code for r in answers) == [202, 409]
    assert engine.calls.count("submit") == 1


def test_a_submission_of_unknown_outcome_spends_the_approval(make):
    client, engine = make(hardware=True)
    engine.submit_error = EngineError("qwl submit did not answer within 35 s", status=504)
    with client:
        approved(client)
        assert client.post(f"/workloads/{NAME}/runs", json=RUN).status_code == 504
        assert client.get(f"/plans/{CODE}").json()["state"] == "submitting"
        engine.submit_error = None
        r = client.post(f"/workloads/{NAME}/runs", json=RUN)
        assert r.status_code == 409 and "unknown outcome" in r.json()["detail"]
    assert engine.calls.count("submit") == 1


def test_the_backend_is_checked_again_before_submitting(make):
    down = dict(CHICAGO, operational=False, status="maintenance")
    for machines, why in (([dict(CHICAGO, name="ibm_torino")], "not among"), ([down], "not operational")):
        client, engine = make(hardware=True, machines=machines)
        with client:
            approved(client)
            r = client.post(f"/workloads/{NAME}/runs", json=RUN)
            assert r.status_code == 409 and why in (r.json().get("detail") or r.json().get("error"))
            assert client.get(f"/plans/{CODE}").json()["state"] == "approved"     # nothing was spent
        assert engine.asked == ["plan", "backend"]           # one question, about the planned machine only
        approval_file(make).unlink()


def test_qwl_refuses_a_code_that_is_not_from_its_plan(make):
    """Even with an approval on the service's record, QWL itself refuses a code its saved plans do not give."""
    client, engine = make(hardware=True, real=True)
    with client:
        forged = "0123456789ab"
        client.app.state.service.approvals.save({
            "approval_code": forged, "workload": NAME, "backend": "ibm_chicago", "inputs": {}, "state": "approved",
            "planned_by": "app", "approved_by": "alice", "approved_at": "now", "approved": time.time()})
        r = client.post(f"/workloads/{NAME}/runs", json={**RUN, "approval_code": forged})
        assert r.status_code == 403 and "approval" in r.json()["error"].lower()
        assert client.get(f"/plans/{forged}").json()["state"] == "approved"   # QWL refused before submitting
    assert engine.calls == ["backend", "submit"]
    assert not list(make.home.glob("runs/*")) and not list(make.home.glob("service/runs/*"))


def test_plan_gives_the_code_that_qwl_then_accepts(make):
    """Offline, with no IBM account: the plan's code passes QWL's approval check, and QWL stops at the account."""
    client, engine = make(hardware=True, real=True)
    with client:
        assert client.post(f"/workloads/{NAME}/simulate").json()["expectations_passed"] is True
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"})
        assert plan.status_code == 200, plan.text
        found = plan.json()
        code = found["approval_code"]
        assert found["uses_qpu"] is True and "passed" in found["expectations"]["statement"]
        other = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago", "inputs": {"shots": 10}})
        assert other.json()["approval_code"] != code          # the code covers the inputs
        assert client.post(f"/plans/{code}/approve", headers=APPROVER).status_code == 200
        r = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "approval_code": code})
        assert r.status_code == 422 and "IBM Quantum account" in r.json()["error"]
        assert client.get(f"/plans/{code}").json()["state"] == "approved"
    assert not list(make.home.glob("runs/*")) and not list(make.home.glob("service/runs/*"))


def test_a_plan_on_a_machine_with_a_queue_says_so(make):
    fez = dict(CHICAGO, name="ibm_fez", qubits=156, pending_jobs=0)
    tiny = dict(CHICAGO, name="ibm_tiny", qubits=1, pending_jobs=0)                     # too small for bell
    busy = dict(CHICAGO, name="ibm_boston", pending_jobs=11)                             # busier
    held = dict(CHICAGO, name="ibm_held", pending_jobs=0, status="maintenance", ready=False)
    client, engine = make(hardware=True, machines=[fez, tiny, CHICAGO, busy, held])
    engine.queue = 3
    with client:
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).json()
        advice = plan["queue_advice"]
        assert advice["pending_jobs"] == 3 and [m["name"] for m in advice["quieter"]] == ["ibm_fez"]
        assert "ibm_fez (0 waiting)" in advice["note"] and "waits at the machine" in advice["note"]
        assert "queue_advice" in plan["next"]
        assert client.get(f"/plans/{CODE}").json()["plan"]["queue_advice"] == advice     # what the approver sees

        engine.listing_error = EngineError("IBM did not answer", status=502)
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"})
        assert plan.status_code == 200 and "could not be listed" in plan.json()["queue_advice"]["note"]

        engine.queue, engine.listing_error = 0, None
        plan = client.post(f"/workloads/{NAME}/plan", json={"backend": "ibm_chicago"}).json()
        assert "queue_advice" not in plan and "queue_advice" not in plan["next"]


def test_the_backend_question_asks_about_one_machine(make, monkeypatch):
    engine = CliEngine(make(hardware=True)[1].config)          # the real engine, with its subprocess replaced
    asked = []

    def answering(rc, out, err=""):
        async def run(command, *args, timeout, account):
            asked.append((command[-2:], args, account))
            return rc, out, err
        return run

    row = {"name": "ibm_chicago", "qubits": 120, "operational": True, "pending_jobs": 0, "status": "active"}
    monkeypatch.setattr(engine, "_run", answering(0, "noise\n" + json.dumps({"backends": [row]})))
    assert asyncio.run(engine.backend("ibm_chicago")) == row
    assert asked == [(("-m", "qwl.ibm"), ("backends", "--name", "ibm_chicago"), True)]
    for out, status in ((json.dumps({"error": "QiskitBackendNotFoundError: 'No backend matches the criteria.'"}), 409),
                        (json.dumps({"error": "ConnectionError: refused"}), 502), ("not json", 502),
                        (json.dumps({"backends": [dict(row, name="ibm_fez")]}), 502)):
        monkeypatch.setattr(engine, "_run", answering(1, out))
        with pytest.raises(EngineError) as e:
            asyncio.run(engine.backend("ibm_chicago"))
        assert e.value.status == status
    with pytest.raises(EngineError):
        asyncio.run(engine.backend("least_busy"))


# ---------------------------------------------------------------- hardware: following a run
def test_the_collector_follows_a_run_to_its_result(make):
    client, engine = make(hardware=True)
    with client:
        approved(client)
        r = client.post(f"/workloads/{NAME}/runs", json=RUN)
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
        assert found["approved_by"] == "alice"
        assert client.portal.call(client.app.state.service.collect_pending) == 0     # finished: left alone
        assert engine.calls.count("collect") == 1
        assert client.get("/runs").json()["runs"][0]["status"] == "completed"
        assert client.get("/runs/no-such-run").status_code == 404


def test_a_hardware_runs_optimizer_steps_are_shown_as_it_is_followed(make):
    client, engine = make(hardware=True)
    with client:
        approved(client)
        run_id = client.post(f"/workloads/{NAME}/runs", json=RUN).json()["run_id"]
        step = {"index": 1, "x": [0.1, 0.2], "value": -0.5, "std_error": 0.01, "job_id": "d0job"}
        engine.states[run_id] = {**engine.states[run_id], "status": "running", "minimize": {"search": {
            "evaluations": 1, "best_value": -0.5, "job_ids": ["d0job"], "steps": [step]}}}
        assert client.portal.call(client.app.state.service.collect_pending) == 1
        assert client.get(f"/runs/{run_id}").json()["minimize"]["search"]["steps"] == [step]
        assert "steps" not in client.get("/runs").json()["runs"][0]["minimize"]["search"]


def test_runs_and_approvals_survive_a_restart(make):
    client, _ = make(hardware=True)
    with client:
        approved(client)
        run_id = client.post(f"/workloads/{NAME}/runs", json=RUN).json()["run_id"]
    again, engine = make(hardware=True)
    engine.states[run_id] = {"run_id": run_id, "status": "completed", "outputs": {"histogram": {"00": 1}}}
    with again:
        assert again.post(f"/workloads/{NAME}/runs", json=RUN).status_code == 409      # still used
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
        r = client.get("/health", headers={"Authorization": ""})
        assert r.status_code == 200 and r.json()["can_simulate"] is True and r.json()["keys_required"] is True
        assert r.json()["ibm_account"]["QISKIT_IBM_TOKEN"] == "set and well formed"
        assert r.json()["pins_match"] is True, r.json().get("pin_differences")
        assert token not in r.text and instance not in r.text
        for key in (PLANNER_KEY, APPROVER_KEY):
            assert key not in r.text

        # Text that comes back from qwl is scrubbed of them before it is kept or returned.
        approved(client)
        run_id = client.post(f"/workloads/{NAME}/runs", json=RUN).json()["run_id"]

        async def leaky(run_id, account=True):
            raise EngineError(f"sign-in failed for {token} on {instance}", status=502)

        engine.collect = leaky
        client.portal.call(client.app.state.service.collect_pending)
        r = client.get(f"/runs/{run_id}")
        assert "[redacted]" in r.json()["last_error"] and token not in r.text and instance not in r.text
    kept = "".join(p.read_text() for p in make.home.glob("service/**/*.json"))
    assert token not in kept and instance not in kept and PLANNER_KEY not in kept and APPROVER_KEY not in kept


# ---------------------------------------------------------------- queued simulations
ROOT = HERE.parents[1]
TRIANGLES = [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3], [0, 3]]     # two triangles joined: the largest cut is 5


def finished(client, run_id, seconds=180):
    """GET /runs/{run_id} until the simulation has finished; -> its last answer."""
    end = time.time() + seconds
    while time.time() < end:
        found = client.get(f"/runs/{run_id}").json()
        if found["status"] not in ("queued", "running"):
            return found
        time.sleep(0.1)
    raise AssertionError(f"{run_id} still {found['status']} after {seconds} s")


def with_maxcut(make):
    """Register the MaxCut example as the image does: the workload, and the module it calls beside it."""
    shutil.copy(ROOT / "examples" / "15-maxcut-vqe.qwl.yaml", make.workloads / "maxcut-vqe.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "maxcut.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)


def test_a_queued_simulation_is_followed_by_its_run_id(make):
    client, engine = make()
    with client:
        r = client.post(f"/workloads/{NAME}/simulations", json={"inputs": {"shots": 300}, "seed": 5})
        assert r.status_code == 202, r.text
        queued = r.json()
        assert queued["status"] == "queued" and queued["kind"] == "simulation" and queued["ahead"] == 0
        assert queued["run_id"].startswith("sim-") and queued["run_id"] in queued["next"]
        found = finished(client, queued["run_id"])
        assert found["status"] == "completed" and found["expectations_passed"] is True and found["seed"] == 5
        assert sum(found["outputs"]["histogram"].values()) == 300 and found["workload"] == NAME
        assert found["started_at"] and found["finished_at"] and "seed_note" not in found and "files" not in found
        assert client.get("/runs").json()["runs"][0]["kind"] == "simulation"
        assert client.app.state.service.runs.pending() == []           # IBM's collector leaves it alone
    assert set(engine.asked) == {"collect"}       # only the simulation's own record read back: nothing of IBM


def test_maxcut_is_simulated_with_the_graph_a_request_gives(make):
    with_maxcut(make)
    client, _ = make()
    with client:
        assert [w["name"] for w in client.get("/workloads").json()["workloads"]] == [NAME, "maxcut-vqe"]
        r = client.post("/workloads/maxcut-vqe/simulations", json={"inputs": {"graph": TRIANGLES}, "seed": 3})
        found = finished(client, r.json()["run_id"])
        listed = client.get("/runs").json()["runs"][0]   # the list stays short: the steps are in GET /runs/{id}
    assert found["status"] == "completed", found
    assert found["inputs"] == {"graph": TRIANGLES} and found["outputs"]["largest_cut"] == 5
    assert found["outputs"]["cut"] == 5 and found["expectations_passed"] is True
    assert found["seed"] == 7 and "target.seed: 7" in found["seed_note"]     # the workload's own seed wins
    steps = found["minimize"]["search"]["steps"]          # each optimizer step, for a page to replay
    assert len(steps) == found["minimize"]["search"]["evaluations"] == 30 and all(len(s["x"]) == 6 for s in steps)
    assert min(s["value"] for s in steps) == pytest.approx(found["minimize"]["search"]["best_value"])
    assert listed["minimize"]["search"]["evaluations"] == 30 and "steps" not in listed["minimize"]["search"]


def with_portfolios(make):
    """Register the portfolio-selection example as the image does."""
    shutil.copy(ROOT / "examples" / "16-portfolio-selection.qwl.yaml", make.workloads / "portfolio-selection.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "portfolio_selection.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)


def test_portfolios_are_chosen_from_the_menu_a_request_gives(make):
    with_portfolios(make)
    client, _ = make()
    menu = [[5, 3, 1, 3], [8, 8, 2, 5], [7, 7, 4, 4], [4, 1, 3, 2], [2, -4, 1, 3]]   # the notebook's first five
    with client:
        r = client.post("/workloads/portfolio-selection/simulations",
                        json={"inputs": {"assets": 5, "menu": menu, "confidence": 0.9, "cvar_limit": 5}})
        found = finished(client, r.json()["run_id"])
        bad = client.post("/workloads/portfolio-selection/simulations",
                          json={"inputs": {"assets": 5, "menu": menu[:4] + [[-2, 0, 0, 1]]}})
        refused = finished(client, bad.json()["run_id"])
    assert found["status"] == "completed", found
    out = found["outputs"]
    assert out["choice"] == out["exact_best"] and out["choice"]["cvar"] <= 5 and found["expectations_passed"] is True
    assert len(out["per_weight"]) == 9 and found["seed"] == 17          # the workload's own seed
    assert refused["status"] == "failed" and "a profit is at least 0" in refused["error"]


def with_estimation(make):
    """Register the amplitude-estimation example as the image does."""
    shutil.copy(ROOT / "examples" / "17-amplitude-estimation.qwl.yaml", make.workloads / "amplitude-estimation.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "amplitude_estimation.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)


def test_an_average_is_estimated_for_the_model_a_request_gives(make):
    with_estimation(make)
    client, _ = make()
    loans = [0.882, 0.018, 0.018, 0.082]              # the course notebook's two loans at rho = 0.8
    with client:
        r = client.post("/workloads/amplitude-estimation/simulations",
                        json={"inputs": {"scenario_qubits": 2, "probabilities": loans, "payoffs": [0, 0, 0, 1],
                                         "bound": 1, "discount": 1}})
        found = finished(client, r.json()["run_id"])
        bad = client.post("/workloads/amplitude-estimation/simulations", json={"inputs": {"payoffs": [0, 50]}})
        refused = finished(client, bad.json()["run_id"])
    assert found["status"] == "completed", found
    out = found["outputs"]
    assert out["exact"] == pytest.approx(0.082) and abs(out["estimate"] - 0.082) < 0.02
    assert [t["power"] for t in out["trace"]] == [0, 1, 2, 4] and out["ordinary"]["shots"] == 1024
    assert found["expectations_passed"] is True and found["seed"] == 73          # the workload's own seed
    assert refused["status"] == "failed" and "the bound has to cover every payoff" in refused["error"]


def with_features(make):
    """Register the quantum-features example as the image does, with its data."""
    shutil.copy(ROOT / "examples" / "18-quantum-features.qwl.yaml", make.workloads / "quantum-features.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "quantum_features.py", "feature_data.json"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)


def test_quantum_features_are_compared_for_the_dataset_a_request_names(make):
    with_features(make)
    client, _ = make()
    with client:
        r = client.post("/workloads/quantum-features/simulations", json={"inputs": {"dataset": "moons"}})
        found = finished(client, r.json()["run_id"])
        bad = client.post("/workloads/quantum-features/simulations", json={"inputs": {"dataset": "spirals"}})
        refused = finished(client, bad.json()["run_id"])
    assert found["status"] == "completed", found
    out = found["outputs"]
    assert round(out["quantum_log_loss"], 3) == 0.429 and round(out["constant_log_loss"], 3) == 0.693    # the notebook's
    assert found["expectations_passed"] is True and found["seed"] == 73
    assert refused["status"] == "failed" and "dataset is one of moons, circles, xor" in refused["error"]


def test_a_ledger_is_settled_by_the_trades_a_request_names(make):
    shutil.copy(ROOT / "examples" / "19-trade-settlement.qwl.yaml", make.workloads / "trade-settlement.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "trade_settlement.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)
    client, _ = make()
    with client:
        r = client.post("/workloads/trade-settlement/simulations", json={"inputs": {"shots": 64}})
        found = finished(client, r.json()["run_id"])
        bad = client.post("/workloads/trade-settlement/simulations",
                          json={"inputs": {"trades": [[0, 0, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]}})
        refused = finished(client, bad.json()["run_id"])
    assert found["status"] == "completed", found
    out = found["outputs"]
    assert out["choice"]["bits"] == "1110" and out["choice"]["priority"] == 21 and out["found_best"]   # the notebook's
    assert found["expectations_passed"] is True and found["seed"] == 19
    assert refused["status"] == "failed" and "the buyer and the seller are different accounts" in refused["error"]


def test_a_case_is_compared_under_the_rules_a_request_names(make):
    shutil.copy(ROOT / "examples" / "20-portfolio-allocation.qwl.yaml", make.workloads / "portfolio-allocation.qwl.yaml")
    (make.workloads / "lib").mkdir()
    for name in ("__init__.py", "portfolio_allocation.py"):
        shutil.copy(ROOT / "examples" / "lib" / name, make.workloads / "lib" / name)
    client, _ = make()
    high_fees = {"rebalance": True, "fee_rate": 0.1, "fixed_fee": 5, "sector_cap": 2, "limit_risk": True,
                 "cvar_limit": 10, "shots": 256}
    with client:
        r = client.post("/workloads/portfolio-allocation/simulations", json={"inputs": high_fees})
        found = finished(client, r.json()["run_id"])
        bad = client.post("/workloads/portfolio-allocation/simulations", json={"inputs": {"fee_rate": 0.01}})
        refused = finished(client, bad.json()["run_id"])
    assert found["status"] == "completed", found
    out = found["outputs"]
    assert out["exact"]["feasible"] == 1 and [h["holding"] for h in out["exact"]["profit_best"]] == ["1111"]
    assert out["strengths"]["sufficient"] == 3 and found["seed"] == 23                   # the notebook's High fees
    assert refused["status"] == "failed" and "fees are charged only when rebalancing" in refused["error"]


def test_a_simulation_the_workload_refuses_ends_as_failed_with_its_reasons(make):
    client, _ = make()
    with client:
        for body in ({"simulator": "ibm_chicago"}, {"inputs": {"no good": 1}}, {"document": "qwl: x"}):
            assert client.post(f"/workloads/{NAME}/simulations", json=body).status_code == 422
        assert client.post("/workloads/nope/simulations").status_code == 404
        assert client.get("/runs").json()["runs"] == []                 # none of them was queued
        r = client.post(f"/workloads/{NAME}/simulations", json={"inputs": {"shots": "many"}})
        found = finished(client, r.json()["run_id"])
    assert found["status"] == "failed" and "expected a number" in found["error"]


def test_the_queue_takes_only_so_many_simulations_at_once(make):
    client, engine = make(queue_limit=2)
    engine.hold = threading.Event()
    with client:
        first, second = (client.post(f"/workloads/{NAME}/simulations").json() for _ in range(2))
        third = client.post(f"/workloads/{NAME}/simulations")
        assert third.status_code == 429 and third.headers["retry-after"] == "30"
        assert "QWL_SERVICE_QUEUE_LIMIT" in third.json()["detail"]
        assert client.get(f"/runs/{second['run_id']}").json()["ahead"] == 1
        assert client.get("/health").json()["simulations_waiting"] == 2
        engine.hold.set()
        assert {finished(client, x["run_id"])["status"] for x in (first, second)} == {"completed"}
        assert client.post(f"/workloads/{NAME}/simulations").status_code == 202


def test_a_restart_takes_up_the_queue_and_does_not_run_an_interrupted_simulation_again(make):
    from qwl_service.store import Runs

    runs = Runs(make.home)
    for run_id, status, at in (("sim-was-running", "running", 1.0), ("sim-was-waiting", "queued", 2.0)):
        runs.save({"run_id": run_id, "kind": "simulation", "workload": NAME, "inputs": {"shots": 100},
                   "simulator": "ideal", "seed": None, "submitted_at": "2026-12-06T12:00:00+00:00", "queued": at,
                   "state": {"status": status}})
    client, engine = make()
    with client:
        interrupted = client.get("/runs/sim-was-running").json()
        assert interrupted["status"] == "interrupted" and "ask for it again" in interrupted["error"]
        assert finished(client, "sim-was-waiting")["status"] == "completed"
    assert json.loads((make.home / "service" / "runs" / "sim-was-waiting.json").read_text())["state"]["status"] \
        == "completed"


def test_a_service_on_a_public_address_starts_only_with_keys(make):
    with pytest.raises(RuntimeError, match="QWL_SERVICE_REQUIRE_KEYS=1 needs at least one key"):
        make(require_keys=True)
    client, _ = make(require_keys=True, keys=({"app": hash_key(PLANNER_KEY)}, {}))
    with client:
        assert client.post(f"/workloads/{NAME}/simulations", headers={"Authorization": ""}).status_code == 401
    config = Config.from_env({"QWL_SERVICE_REQUIRE_KEYS": "1", "QWL_SERVICE_QUEUE_LIMIT": "5"})
    assert config.require_keys is True and config.queue_limit == 5
    assert Config.from_env({}).require_keys is False and Config.from_env({}).queue_limit == 20


def test_the_service_listens_where_its_host_says():
    from qwl_service.__main__ import address

    assert address({}) == ("127.0.0.1", 8000)
    assert address({"PORT": "10000", "QWL_SERVICE_HOST": "0.0.0.0"}) == ("0.0.0.0", 10000)    # as Render sets it
    assert address({"PORT": "10000", "QWL_SERVICE_PORT": "9000"}) == ("127.0.0.1", 9000)


# ---------------------------------------------------------------- what a host checks, and what a client reads
def test_the_liveness_check_asks_qwl_nothing_and_says_whether_the_queue_runs(make):
    client, engine = make(keys=({"app": hash_key(PLANNER_KEY)}, {}))
    asked = []

    async def status():
        asked.append("status")
        return {}

    engine.status = status
    with client:
        r = client.get("/live", headers={"Authorization": ""})         # no key needed, as for /health
        assert r.status_code == 200 and r.json() == {"ok": True, "simulations_waiting": 0}
        client.app.state.service.simulator_task.cancel()                # the queue's worker is gone
        time.sleep(0.1)
        r = client.get("/live", headers={"Authorization": ""})
        assert r.status_code == 503 and r.json()["ok"] is False and "queue" in r.json()["error"]
    assert asked == []                                                 # no qwl process started for it


def test_a_finished_simulation_says_each_thing_once(make):
    client, _ = make()
    with client:
        found = finished(client, client.post(f"/workloads/{NAME}/simulations").json()["run_id"])
    assert found["status"] == "completed" and found["started_at"] and found["finished_at"]
    for twice in ("name", "backend", "started", "finished", "jobs"):     # QWL's record of the run, said again
        assert twice not in found, twice
    assert found["workload"] == NAME and found["target"] == "ideal simulator" and found["simulator"] == "ideal"


# ---------------------------------------------------------------- runs under an approval template
BELL_TEMPLATE = """
qwl_template: "1"
name: bell-service
workload: bell-demo-direct.qwl.yaml
inputs:
  shots: {type: integer, min: 100, max: 4000}
backends: [ibm_chicago]
budget: {per_run_seconds: 30, per_day_seconds: 300, per_day_runs: 5}
expires: "%s"
"""


@pytest.fixture
def template(make, monkeypatch):
    """A template for the demo, approved under the service's QWL home as a person approves one at a terminal (the
    terminal check is stood in for here, as in QWL's own tests); -> its code."""
    import datetime

    from qwl import templates

    path = make.workloads / "bell-demo-direct.template.yaml"
    ends = datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=30)
    path.write_text(BELL_TEMPLATE % ends.isoformat())
    monkeypatch.setenv("QWL_HOME", str(make.home))
    monkeypatch.setattr(templates, "at_terminal", lambda: True)
    return templates.approve(path, templates.plan(path)["code"])["code"]


def test_a_template_lets_an_application_run_without_a_person_per_call(make, monkeypatch):
    import qwl_service.app

    monkeypatch.setattr(qwl_service.app, "REFRESH_AFTER", 0)                       # every look asks QWL again
    client, engine = make(hardware=True)
    run = {"backend": "ibm_chicago", "template": "1" * 12, "inputs": {"shots": 500}}
    with client:
        r = client.post(f"/workloads/{NAME}/runs", json=run)                       # the planner's key is enough
        assert r.status_code == 202, r.text
        assert r.json()["template"]["code"] == "1" * 12 and r.json()["submitted_by"] == "app"
        assert r.json()["approval_code"] is None and engine.requesters == ["app"]  # recorded in QWL's ledger
        assert "submit" not in engine.calls and "plan" not in engine.calls

        busy = client.post(f"/workloads/{NAME}/runs", json=run)                    # one hardware run at a time
        assert busy.status_code == 409 and "is still going (running)" in busy.json()["detail"]
        engine.states[r.json()["run_id"]]["status"] = "interrupted"                # a deploy stopped its script
        shown = client.get(f"/runs/{r.json()['run_id']}").json()
        assert shown["status"] == "interrupted" and "qwl collect" in shown["note"] and "--resume" in shown["note"]
        assert client.post(f"/workloads/{NAME}/runs", json=run).status_code == 202  # an interrupted run holds none

        both = client.post(f"/workloads/{NAME}/runs", json={**run, "approval_code": CODE})
        assert both.status_code == 422 and "not both" in both.json()["detail"]
        assert client.post(f"/workloads/{NAME}/runs", json={**run, "template": "x"}).status_code == 403
        neither = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago"})
        assert neither.status_code == 403 and "template" in neither.json()["detail"]
    off, _ = make()
    with off:
        assert off.post(f"/workloads/{NAME}/runs", json=run).status_code == 403   # hardware off


def test_qwl_holds_a_template_run_to_what_the_person_approved(make, template):
    client, engine = make(hardware=True, real=True, machines=(CHICAGO, FEZ))
    with client:
        def submit(backend="ibm_chicago", **inputs):
            return client.post(f"/workloads/{NAME}/runs",
                               json={"backend": backend, "template": template, "inputs": inputs})

        wrong_machine = submit("ibm_fez", shots=500)
        assert wrong_machine.status_code == 403 and "check 3" in wrong_machine.json()["error"]
        too_many = submit(shots=99999)
        assert too_many.status_code == 403 and "check 4" in too_many.json()["error"]
        unknown = client.post(f"/workloads/{NAME}/runs", json={"backend": "ibm_chicago", "template": "2" * 12})
        assert unknown.status_code == 403 and "no template" in unknown.json()["error"]
        assert client.get("/runs").json()["runs"] == []                            # nothing was submitted

        listed = client.get("/templates").json()["templates"]
        assert [(t["code"], t["state"], t["workload"]) for t in listed] == [(template, "active", NAME)]
        assert listed[0]["budget"]["per_run_seconds"] == 30 and listed[0]["today"]["seconds"] == 0
        assert listed[0]["inputs"]["shots"]["rule"] == {"type": "integer", "min": 100, "max": 4000}
        assert client.get("/templates/abc").status_code == 404

        assert client.post(f"/templates/{template}/revoke").status_code == 403      # a planner cannot
        revoked = client.post(f"/templates/{template}/revoke", headers=APPROVER)
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["state"] == "revoked" and revoked.json()["revoked_by"] == "alice"
        assert client.get("/templates").json()["templates"][0]["state"] == "revoked"
        after = submit(shots=500)
        assert after.status_code == 403 and "revoked" in after.json()["error"]
        assert "submit" not in engine.calls
