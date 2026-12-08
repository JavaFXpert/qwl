"""The finance-landscape demo's server, against a stand-in for the QWL service (httpx.MockTransport): what it passes
on, what it keeps back, and who may run on hardware. test_with_service.py runs it against the real service."""

import json
import re
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from finance_landscape_demo import passphrase
from finance_landscape_demo.app import create_app, run_view
from finance_landscape_demo.config import Config
from finance_landscape_demo.pages import PAGES, option_inputs

KEY = "qwl_stand-in-key-of-the-demo"
PASS = "a long presenter passphrase"
ENTRY = passphrase.hash_passphrase(PASS)
TEMPLATE = "abcdef012345"
TEMPLATES = {"amplitude-estimation": TEMPLATE}
OPTION = {"down": 80, "up": 130, "rate": 0.05, "strike": 100}                # the course notebook's
BODY = {"model": OPTION, "shots": 256}
INPUTS = {"scenario_qubits": 1, "probabilities": [0.5, 0.5], "payoffs": [0, 30], "bound": 40, "discount": 1.05,
          "shots": 256}
OUTPUTS = {"estimate": 14.37, "exact": 14.2857, "error": 0.08, "amplitude": {"estimated": 0.3772, "exact": 0.375},
           "trace": [{"power": 0, "hits": 96, "shots": 256, "a_calls": 256, "a_inverse_calls": 0, "depth": 4}],
           "ordinary": {"estimate": 13.9, "amplitude": 0.365, "interval": [12.8, 15.1], "hits": 374, "shots": 1024,
                        "a_calls": 1024},
           "monte_carlo": {"estimate": 14.76, "interval": [13.9, 15.6], "interval_kind": "wilson", "draws": 1024},
           "work": {"shots": 1024, "a_calls": 2816, "a_inverse_calls": 1792, "ordinary_a_calls": 1024}}
MACHINES = [   # as the service's GET /backends gives them: ready ones first, least busy first
    {"name": "ibm_tiny", "qubits": 1, "operational": True, "pending_jobs": 0, "status": "active", "ready": True},
    {"name": "ibm_fez", "qubits": 156, "operational": True, "pending_jobs": 3, "status": "active", "ready": True},
    {"name": "ibm_pair", "qubits": 2, "operational": True, "pending_jobs": 4, "status": "active", "ready": True},
    {"name": "ibm_torino", "qubits": 133, "operational": True, "pending_jobs": 5, "status": "active", "ready": True},
    {"name": "ibm_kingston", "qubits": 156, "operational": True, "pending_jobs": 12, "status": "active", "ready": True},
    {"name": "ibm_marrakesh", "qubits": 156, "operational": True, "pending_jobs": 0, "status": "maintenance",
     "ready": False},
]


class Service:
    """Answers as the service does, and records what it was asked."""

    def __init__(self):
        self.asked, self.runs, self.answer, self.handler = [], {}, None, None
        self.allowed, self.machines = "any", [dict(m) for m in MACHINES]   # the template's backends; IBM's machines

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.handler is not None:            # a test's own answers, which may call self.answer_as_usual
            handler, self.handler = self.handler, None
            try:
                return handler(request)
            finally:
                self.handler = handler
        return self.answer_as_usual(request)

    def answer_as_usual(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.asked.append((request.method, request.url.path, body, request.headers.get("authorization")))
        if self.answer:
            return self.answer
        path = request.url.path
        if path.endswith("/simulations"):
            run_id = f"sim-{len(self.runs):04d}"
            self.runs[run_id] = {"run_id": run_id, "kind": "simulation", "status": "completed", "simulator": "ideal",
                                 "workload": "amplitude-estimation", "inputs": body["inputs"],
                                 "submitted_by": "finance-landscape-demo", "files": "/var/qwl/somewhere", "seed": 73,
                                 "seed_note": "the workload fixes its seed", "outputs": {**OUTPUTS, "internal": "x"}}
            return httpx.Response(202, json={"run_id": run_id, "status": "queued", "ahead": 0})
        if path.endswith("/runs") and request.method == "POST":
            run_id = f"amplitude-estimation-20261208-000000-{len(self.runs):04d}"
            self.runs[run_id] = {"run_id": run_id, "status": "running", "backend": body["backend"],
                                 "workload": path.split("/")[2], "inputs": body["inputs"],
                                 "submitted_at": "2026-12-08T19:16:00Z", "approval_code": None,
                                 "template": {"code": TEMPLATE, "reserved_seconds": 300},
                                 "jobs": [{"task": "measure", "job_id": "d1job"}], "submitted_by": "finance-landscape-demo"}
            return httpx.Response(202, json=self.runs[run_id])
        if path == "/whoami":
            return httpx.Response(200, json={"name": "finance-landscape-demo", "role": "planner"})
        if path == "/runs":
            return httpx.Response(200, json={"runs": [{**{k: v for k, v in r.items() if k != "outputs"},
                                                       "submitted_by": "finance-landscape-demo"}
                                                      for r in reversed(list(self.runs.values()))]})
        if path.startswith("/runs/"):
            found = self.runs.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={"detail": "no run"})
        if path == "/backends":
            return httpx.Response(200, json={"backends": self.machines})
        if path.startswith("/templates/"):
            return httpx.Response(200, json={"code": TEMPLATE, "state": "active", "expires": "2027-01-07",
                                             "backends": self.allowed,
                                             "budget": {"per_run_seconds": 300, "per_day_seconds": 1800,
                                                        "per_day_runs": 6},
                                             "today": {"day": "2026-12-08", "runs": 1, "seconds": 12}})
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def make():
    """make(**config) -> (TestClient, Service): the demo, connected to a stand-in service unless told otherwise."""
    def build(**options):
        service = Service()
        settings = {"service_url": "http://service.test", "service_key": KEY, "presenter": ENTRY,
                    "templates": dict(TEMPLATES), "secure_cookies": False, **options}
        return TestClient(create_app(Config(**settings), transport=httpx.MockTransport(service))), service
    return build


def signed_in(client):
    r = client.post("/api/presenter", json={"passphrase": PASS})
    assert r.status_code == 204, r.text
    return client


def no_secret_in(r):
    assert KEY not in r.text and TEMPLATE not in r.text and ENTRY not in r.text


# ---------------------------------------------------------------- the pages, and pages with no service
def test_the_pages_are_served_with_strict_headers(make):
    client, _ = make()
    r = client.get("/price.html")
    assert r.status_code == 200 and "Pricing an option" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "decide.html" in client.get("/").text                                  # the notebook's first example
    assert client.get("/data/price.json").json()[0]["key"] == "k100"
    assert client.get("/data/decide.json").json()[0]["key"] == "nb"


def test_without_the_service_the_pages_replay_recorded_runs(make):
    client, service = make(service_url=None, service_key=None)
    assert client.get("/api/session").json() == {"live": False, "presenter": False, "hardware": []}
    assert client.post("/api/price/simulations", json=BODY).status_code == 503
    assert client.get("/price.html").status_code == 200 and service.asked == []


def test_a_page_the_server_does_not_have(make):
    client, service = make()
    signed_in(client)
    for method, path in (("POST", "/api/nope/simulations"), ("POST", "/api/nope/hardware-runs"),
                         ("GET", "/api/nope/machines"), ("GET", "/api/nope/budget"),
                         ("GET", "/api/nope/hardware-runs/current")):
        assert client.request(method, path, json=BODY).status_code == 404, path
    assert service.asked == []


# ---------------------------------------------------------------- simulations: anyone
def test_a_simulation_is_passed_on_as_the_workloads_inputs_with_the_demos_key(make):
    client, service = make()
    r = client.post("/api/price/simulations", json=BODY)
    assert r.status_code == 202, r.text
    no_secret_in(r)
    method, path, body, auth = service.asked[0]
    assert (method, path, body, auth) == ("POST", "/workloads/amplitude-estimation/simulations", {"inputs": INPUTS},
                                          f"Bearer {KEY}")
    run = r.json()["run"]
    assert run.startswith("sim-0000.price.s.") and r.json()["status"] == "queued" and "run_id" not in r.json()
    shown = client.get(f"/api/runs/{run}")
    no_secret_in(shown)
    view = shown.json()
    assert view["status"] == "completed" and view["kind"] == "simulation" and view["backend"] == "ideal"
    assert view["outputs"] == OUTPUTS                                          # all of them, and nothing else
    assert not {"files", "submitted_by", "inputs", "seed_note", "approval_code", "template"} & set(view)
    assert shown.headers["cache-control"] == "no-store"


def test_the_inputs_are_the_pages_own():
    """The server works out the workload's inputs as the page's model.js and the recorder do (a test of the
    repository holds those two together); here, against the notebook's numbers and its strike-$110 check."""
    assert option_inputs(OPTION) == {k: v for k, v in INPUTS.items() if k != "shots"}
    at_110 = option_inputs({**OPTION, "strike": 110})
    assert at_110["payoffs"] == [0, 20] and at_110["bound"] == 40
    wide = option_inputs({"down": 60, "up": 200, "rate": 0.1, "strike": 50})
    assert wide["payoffs"] == [10, 150] and wide["bound"] == 150 and wide["probabilities"] == [0.642857142857, 0.357142857143]


def test_a_page_follows_only_the_runs_this_server_started(make):
    client, service = make()
    run = client.post("/api/price/simulations", json=BODY).json()["run"]
    run_id, page, kind, mac = run.split(".")
    service.runs["someone-elses"] = {"run_id": "someone-elses", "status": "completed"}
    for forged in (f"someone-elses.{page}.s.{mac}", f"{run_id}.{page}.h.{mac}", f"{run_id}.risk.s.{mac}",
                   f"{run_id}.{page}.s.{'0' * 32}", run_id, f"{run_id}.s.{mac}", "../health"):
        assert client.get(f"/api/runs/{forged}").status_code == 404, forged
    assert [a[1] for a in service.asked] == ["/workloads/amplitude-estimation/simulations"]   # none was asked for
    other, _ = make()                    # another server, another secret: its tokens are not ours
    assert other.get(f"/api/runs/{run}").status_code == 404


@pytest.mark.parametrize("body, said", [
    ({**BODY, "model": {**OPTION, "down": 30}}, "the down price is $40 to $195"),
    ({**BODY, "model": {**OPTION, "up": 250}}, "the up price $45 to $200"),
    ({**BODY, "model": {**OPTION, "strike": 40}}, "the strike $50 to $200"),
    ({**BODY, "model": {**OPTION, "rate": 0.2}}, "the rate 0 to 10%"),
    ({**BODY, "model": {**OPTION, "rate": -0.01}}, "the rate 0 to 10%"),
    ({**BODY, "model": {**OPTION, "down": 110}}, "no free money"),
    ({**BODY, "model": {**OPTION, "up": 100}}, "no free money"),
    ({**BODY, "model": {**OPTION, "strike": "100"}}, None),
    ({**BODY, "model": {**OPTION, "strike": True}}, None),
    ({**BODY, "model": {**OPTION, "strike": float("nan")}}, None),
    ({**BODY, "model": {k: v for k, v in OPTION.items() if k != "rate"}}, None),
    ({**BODY, "model": {**OPTION, "bound": 1}}, None),
    ({**BODY, "shots": 100}, "one of 64, 128, 256, 512, 1024"),
    ({**BODY, "shots": 256.0}, None),
    ({**BODY, "backend": "ibm_fez"}, None),                     # only a hardware run names a machine
    ({**BODY, "probabilities": [1, 0]}, None),                  # the workload's own inputs are not taken
    ({**INPUTS}, None),
])
def test_a_request_outside_the_pages_bounds_never_reaches_the_service(make, body, said):
    client, service = make()
    r = client.post("/api/price/simulations", content=json.dumps(body, allow_nan=True),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    if said:
        assert said in r.json()["detail"]
    assert service.asked == []


def test_a_request_without_shots_gets_the_pages_default(make):
    client, service = make()
    assert client.post("/api/price/simulations", json={"model": OPTION}).status_code == 202
    assert service.asked[0][2] == {"inputs": INPUTS}


def test_simulations_are_limited_per_address_and_a_forged_address_does_not_help(make):
    client, service = make(simulations_per_window=2, behind_proxy=True)
    for forged in ("1.1.1.1", "2.2.2.2"):     # the host's proxy adds the real address last
        r = client.post("/api/price/simulations", json=BODY, headers={"X-Forwarded-For": f"{forged}, 9.9.9.9"})
        assert r.status_code == 202
    r = client.post("/api/price/simulations", json=BODY, headers={"X-Forwarded-For": "3.3.3.3, 9.9.9.9"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert client.post("/api/price/simulations", json=BODY,
                       headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 202       # someone else
    assert len(service.asked) == 3


def test_the_services_answers_become_the_pages_own_words(make):
    client, service = make()
    service.answer = httpx.Response(429, json={"detail": "the queue holds 20 simulations"},
                                    headers={"Retry-After": "12"})
    r = client.post("/api/price/simulations", json=BODY)
    assert r.status_code == 429 and r.headers["retry-after"] == "12" and "busy" in r.json()["detail"]
    service.answer = httpx.Response(500, text="Internal Server Error")
    assert client.post("/api/price/simulations", json=BODY).status_code == 502
    service.answer = None
    run = client.post("/api/price/simulations", json=BODY).json()["run"]
    service.runs[run.split(".")[0]].update(status="failed", error="qwl: input 'payoffs' ... /var/qwl/x")
    view = client.get(f"/api/runs/{run}").json()
    assert view["status"] == "failed" and "qwl" not in json.dumps(view).lower() and "/var/" not in json.dumps(view)


def test_a_service_that_does_not_answer(make):
    def down(request):
        raise httpx.ConnectError("refused")
    client = TestClient(create_app(Config(service_url="http://service.test", service_key=KEY, secure_cookies=False),
                                   transport=httpx.MockTransport(down)))
    r = client.post("/api/price/simulations", json=BODY)
    assert r.status_code == 502 and "did not answer" in r.json()["detail"]


# ---------------------------------------------------------------- the presenter, and hardware
def test_hardware_is_for_the_presenter_alone(make):
    client, service = make()
    assert client.get("/api/session").json()["presenter"] is False
    assert client.post("/api/price/hardware-runs", json=BODY).status_code == 403
    assert client.get("/api/price/budget").status_code == 403
    assert client.get("/api/price/hardware-runs/current").status_code == 403
    assert service.asked == []
    signed_in(client)
    assert client.get("/api/session").json() == {"live": True, "presenter": True, "hardware": ["price", "risk"]}
    r = client.post("/api/price/hardware-runs", json=BODY)
    assert r.status_code == 202, r.text
    no_secret_in(r)
    assert r.json()["backend"] == "ibm_fez" and "run_id" not in r.json()     # the least busy, by default
    assert service.asked[-1][1:] == ("/workloads/amplitude-estimation/runs",
                                      {"template": TEMPLATE, "backend": "ibm_fez", "inputs": INPUTS}, f"Bearer {KEY}")
    view = client.get(f"/api/runs/{r.json()['run']}").json()
    assert view["kind"] == "hardware" and view["jobs"] == ["d1job"] and "outputs" not in view   # still running
    assert client.get("/api/price/budget").json() == {"state": "active", "expires": "2027-01-07", "runs": 1,
                                                      "seconds": 12, "per_day_runs": 6, "per_day_seconds": 1800,
                                                      "per_run_seconds": 300}
    assert client.delete("/api/presenter").status_code == 204
    assert client.post("/api/price/hardware-runs", json=BODY).status_code == 403


def asked_for(service, path):
    return [a for a in service.asked if a[1] == path]


def test_the_presenter_chooses_a_machine_or_the_least_busy(make):
    client, service = make()
    assert client.get("/api/price/machines").status_code == 403 and service.asked == []     # the presenter's alone
    signed_in(client)
    found = client.get("/api/price/machines").json()
    # Ready machines with room for the page's two qubits, least busy first: not one in maintenance, not one too small.
    assert [m["name"] for m in found["machines"]] == ["ibm_fez", "ibm_pair", "ibm_torino", "ibm_kingston"]
    assert found["least_busy"] == "ibm_fez" and found["machines"][0] == {"name": "ibm_fez", "pending_jobs": 3,
                                                                         "qubits": 156}
    client.get("/api/price/machines")
    assert len(asked_for(service, "/backends")) == 1                          # kept a minute: IBM is asked once
    r = client.post("/api/price/hardware-runs", json={**BODY, "backend": "ibm_kingston"})
    assert r.status_code == 202 and r.json()["backend"] == "ibm_kingston"
    assert service.asked[-1][2]["backend"] == "ibm_kingston"
    assert client.get(f"/api/runs/{r.json()['run']}").json()["backend"] == "ibm_kingston"
    service.runs.clear()
    service.machines[1]["pending_jobs"] = 40                                  # fez is busy now
    r = client.post("/api/price/hardware-runs", json={**BODY, "backend": "least_busy"})
    assert r.json()["backend"] == "ibm_pair" and service.asked[-1][2]["backend"] == "ibm_pair"   # asked again
    assert not any(a[2] and a[2].get("backend") == "least_busy" for a in service.asked)   # never sent on


@pytest.mark.parametrize("choice, status, said", [
    ("ibm_marrakesh", 409, "is not taking jobs now"),                         # in maintenance
    ("ibm_tiny", 409, "is not taking jobs now"),                              # too few qubits
    ("ibm_elsewhere", 409, "is not one this page may use"),
    ("IBM Fez; rm", 422, "Choose a machine from the list"),
    (7, 422, "Choose a machine from the list"),
])
def test_a_machine_that_cannot_take_the_run_is_refused_here(make, choice, status, said):
    client, service = make()
    signed_in(client)
    r = client.post("/api/price/hardware-runs", json={**BODY, "backend": choice})
    assert r.status_code == status and said in r.json()["detail"]
    assert asked_for(service, "/workloads/amplitude-estimation/runs") == []


def test_a_template_with_a_list_offers_only_its_machines(make):
    client, service = make()
    service.allowed = ["ibm_kingston", "ibm_marrakesh"]
    signed_in(client)
    assert client.get("/api/price/machines").json() == {"least_busy": "ibm_kingston", "machines": [
        {"name": "ibm_kingston", "pending_jobs": 12, "qubits": 156}]}
    r = client.post("/api/price/hardware-runs", json={**BODY, "backend": "ibm_fez"})
    assert r.status_code == 409 and asked_for(service, "/workloads/amplitude-estimation/runs") == []
    assert client.post("/api/price/hardware-runs", json=BODY).json()["backend"] == "ibm_kingston"


def test_when_no_machine_is_taking_jobs_nothing_is_sent(make):
    client, service = make()
    service.machines = [dict(MACHINES[-1])]                                   # the only one is in maintenance
    signed_in(client)
    assert client.get("/api/price/machines").json() == {"machines": [], "least_busy": None}
    r = client.post("/api/price/hardware-runs", json=BODY)
    assert r.status_code == 503 and "No IBM Quantum machine is taking jobs now" in r.json()["detail"]
    assert asked_for(service, "/workloads/amplitude-estimation/runs") == []


def test_without_a_template_or_a_presenter_there_is_no_hardware(make):
    client, service = make(templates={})
    signed_in(client)
    assert client.get("/api/session").json()["hardware"] == []
    assert client.post("/api/price/hardware-runs", json=BODY).status_code == 503
    assert client.get("/api/price/machines").status_code == 503 and service.asked == []
    client, _ = make(presenter=None)
    assert client.post("/api/presenter", json={"passphrase": PASS}).status_code == 503
    assert client.get("/api/session").json()["hardware"] == []


def test_the_presenters_cookie_is_signed_http_only_strict_and_secure(make):
    client, _ = make(secure_cookies=True)
    r = client.post("/api/presenter", json={"passphrase": PASS})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" in cookie and "path=/api" in cookie
    assert PASS not in r.headers["set-cookie"]
    client, _ = make()
    for forged in ("9999999999.0", f"{int(time.time()) - 10}.0", "presenter", ""):
        client.cookies.set("finance_presenter", forged, path="/api")
        assert client.get("/api/session").json()["presenter"] is False


def test_a_new_passphrase_signs_the_presenter_out(make):
    client, _ = make(secret=b"the same secret on both")
    cookie = signed_in(client).cookies.get("finance_presenter")
    same, _ = make(secret=b"the same secret on both")              # a restart with the same settings: still in
    same.cookies.set("finance_presenter", cookie, path="/api")
    assert same.get("/api/session").json()["presenter"] is True
    again, _ = make(secret=b"the same secret on both", presenter=passphrase.hash_passphrase("another long phrase"))
    again.cookies.set("finance_presenter", cookie, path="/api")
    assert again.get("/api/session").json()["presenter"] is False


def test_wrong_passphrases_are_limited_and_the_right_one_then_waits(make):
    client, _ = make()
    for _ in range(5):
        r = client.post("/api/presenter", json={"passphrase": "not it at all"})
        assert r.status_code == 401
    r = client.post("/api/presenter", json={"passphrase": PASS})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert client.get("/api/session").json()["presenter"] is False


def test_hardware_refusals_in_the_pages_words(make):
    client, service = make()
    signed_in(client)
    client.get("/api/price/machines")               # the machines are known: what follows is the run's answer
    service.answer = httpx.Response(409, json={"detail": "another hardware run is going"}, headers={"Retry-After": "60"})
    r = client.post("/api/price/hardware-runs", json=BODY)
    assert r.status_code == 409 and r.headers["retry-after"] == "60" and "Another hardware run" in r.json()["detail"]
    service.answer = httpx.Response(403, json={"detail": "not submitted: the day's 6 runs have been made"})
    r = client.post("/api/price/hardware-runs", json=BODY)
    assert r.status_code == 403 and "the day's 6 runs" in r.json()["detail"]
    for said in ("template suspended: qwl template resume abc",
                 "hardware is switched off. Whoever runs the service turns it on with QWL_SERVICE_HARDWARE=1."):
        service.answer = httpx.Response(403, json={"detail": said})
        r = client.post("/api/price/hardware-runs", json=BODY)
        assert r.status_code == 403 and "qwl" not in r.text.lower() and "log says why" in r.json()["detail"]


def test_run_view_keeps_back_everything_but_the_run():
    found = {"run_id": "r", "status": "interrupted", "backend": "ibm_kingston", "approval_code": "0" * 12,
             "note": "qwl collect r --resume --home /var/qwl", "usage": {"qpu_seconds": 4, "basis": "jobs"},
             "jobs": [{"task": "measure", "job_id": "d1"}], "submitted_by": "finance-landscape-demo",
             "approved_by": "alice", "outputs": {**OUTPUTS, "internal": 1}}
    view = run_view(found, hardware=True, page=PAGES["price"])
    assert view["qpu_seconds"] == 4 and view["jobs"] == ["d1"] and "presenter" in view["error"]
    assert view["outputs"] == OUTPUTS
    assert "qwl" not in json.dumps(view).lower() and "alice" not in json.dumps(view)


# ---------------------------------------------------------------- the passphrase and the settings
def test_the_passphrase_is_kept_as_a_salted_hash():
    assert re.fullmatch(r"scrypt\$16384\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}", ENTRY) and PASS not in ENTRY
    assert passphrase.hash_passphrase(PASS) != ENTRY                       # a new salt each time
    assert passphrase.check(PASS, ENTRY) and not passphrase.check(PASS + " ", ENTRY)
    for bad in (None, "", "scrypt$1$2", "bcrypt$16384$8$1$00$00", "scrypt$x$8$1$00$00"):
        assert passphrase.check(PASS, bad) is False


def test_the_passphrase_command_needs_a_terminal():
    done = subprocess.run([sys.executable, "-m", "finance_landscape_demo", "passphrase"], input="anything\n", text=True,
                          capture_output=True, timeout=60)
    assert done.returncode == 2 and "terminal" in done.stderr and done.stdout == ""


def test_settings_come_from_the_environment_and_are_never_described():
    config = Config.from_env({"FINANCE_LANDSCAPE_DEMO_SERVICE_URL": "https://service.test/",
                              "FINANCE_LANDSCAPE_DEMO_SERVICE_KEY": KEY, "FINANCE_LANDSCAPE_DEMO_PRESENTER": ENTRY,
                              "FINANCE_LANDSCAPE_DEMO_SECRET": "s3cret",
                              "FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE": TEMPLATE,
                              "FINANCE_LANDSCAPE_DEMO_BEHIND_PROXY": "1", "FINANCE_LANDSCAPE_DEMO_SIMULATIONS": "40"})
    assert config.service_url == "https://service.test" and config.live and config.secret == b"s3cret"
    assert config.template("amplitude-estimation") == TEMPLATE and config.template("anything else") is None
    assert config.behind_proxy and config.secure_cookies and config.simulations_per_window == 40
    for shown in (config.describe(), repr(config)):
        assert KEY not in shown and ENTRY not in shown and "s3cret" not in shown
    assert not Config.from_env({}).live and Config.from_env({}).secret != Config.from_env({}).secret
    assert Config.from_env({}).templates == {}


# ---------------------------------------------------------------- a hardware run slow to start, and a reloaded page
def test_a_hardware_run_the_service_takes_long_to_start_is_found_not_lost(make):
    """Found on the MaxCut demo's first hardware run from the deployed page: the service took more than 30 s to answer
    (it builds the circuits, checks the machine and submits), and the page lost a run that was going at IBM. This
    server keeps that demo's fix, and gives a reloaded page the option the run was started from."""
    client, service = make()
    signed_in(client)
    real = service.answer_as_usual
    edited = {"model": {"down": 70, "up": 150, "rate": 0.02, "strike": 105}, "shots": 512}

    def slow(request):
        if request.method == "POST" and request.url.path.endswith("/runs"):
            real(request)                                     # the service starts the run...
            raise httpx.ReadTimeout("no answer yet", request=request)    # ...but answers after the demo gave up
        return real(request)

    service.handler = slow
    r = client.post("/api/price/hardware-runs", json=edited)
    assert r.status_code == 202, r.text
    assert r.json()["run"].startswith("amplitude-estimation-") and r.json()["status"] == "running"
    assert client.get(f"/api/runs/{r.json()['run']}").json()["jobs"] == ["d1job"]
    found = client.get("/api/price/hardware-runs/current")     # a page that lost it, or was reloaded, finds it again
    assert found.status_code == 200 and found.json()["run"] == r.json()["run"]
    assert found.json()["model"] == edited["model"] and found.json()["shots"] == 512


def test_after_a_restart_a_running_presets_option_is_found_from_the_recordings(make):
    """The server keeps the options of its runs in memory. After a restart, a run of one of the page's presets still
    gives its option, from data/price.json; a run of an edited option gives none, and the page does not follow it."""
    client, service = make()
    signed_in(client)
    with httpx.Client(transport=httpx.MockTransport(service), base_url="http://service.test") as c:
        c.post("/workloads/amplitude-estimation/runs", json={"template": TEMPLATE, "backend": "ibm_fez",
                                                             "inputs": {**INPUTS, "payoffs": [0, 20]}})
    found = client.get("/api/price/hardware-runs/current").json()
    assert found["model"] == {**OPTION, "strike": 110} and found["shots"] == 256
    service.runs.clear()
    with httpx.Client(transport=httpx.MockTransport(service), base_url="http://service.test") as c:
        c.post("/workloads/amplitude-estimation/runs", json={"template": TEMPLATE, "backend": "ibm_fez",
                                                             "inputs": {**INPUTS, "payoffs": [0, 25]}})
    assert client.get("/api/price/hardware-runs/current").json()["model"] is None


def test_a_run_of_another_page_with_the_same_workload_is_not_this_pages(make):
    """Pages may share a workload (Price and, later, Risk): the current run is the page's by its inputs too."""
    client, service = make()
    signed_in(client)
    with httpx.Client(transport=httpx.MockTransport(service), base_url="http://service.test") as c:
        c.post("/workloads/amplitude-estimation/runs", json={"template": TEMPLATE, "backend": "ibm_fez", "inputs": {
            "scenario_qubits": 2, "probabilities": [0.882, 0.018, 0.018, 0.082], "payoffs": [0, 0, 0, 1], "bound": 1,
            "discount": 1, "shots": 256}})
    assert client.get("/api/price/hardware-runs/current").status_code == 404


# ---------------------------------------------------------------- the Risk page
LOANS = {"pd": 10, "lgd1": 40, "lgd2": 60, "rho": 0.8, "threshold": 80, "measure": "tail"}   # the course notebook's
RISK = {"model": LOANS, "shots": 256}
RISK_INPUTS = {"scenario_qubits": 2, "probabilities": [0.882, 0.018, 0.018, 0.082], "payoffs": [0, 0, 0, 1],
               "bound": 1, "discount": 1, "shots": 256}


def test_the_risk_page_sends_the_loans_and_the_server_works_out_the_inputs(make):
    client, service = make()
    r = client.post("/api/risk/simulations", json=RISK)
    assert r.status_code == 202, r.text
    assert service.asked[0][1:3] == ("/workloads/amplitude-estimation/simulations", {"inputs": RISK_INPUTS})
    assert r.json()["run"].split(".")[1] == "risk"
    view = client.get(f"/api/runs/{r.json()['run']}").json()
    assert view["outputs"] == OUTPUTS
    client.post("/api/risk/simulations", json={**RISK, "model": {**LOANS, "measure": "expected"}})
    assert service.asked[-1][2]["inputs"] == {**RISK_INPUTS, "payoffs": [0, 40, 60, 100], "bound": 100}
    client.post("/api/risk/simulations", json={**RISK, "model": {**LOANS, "rho": 0}})
    assert service.asked[-1][2]["inputs"]["probabilities"] == [0.81, 0.09, 0.09, 0.01]      # the notebook's table


@pytest.mark.parametrize("change, said", [
    ({"pd": 0}, "the chance of default is 1% to 30%"),
    ({"pd": 31}, "the chance of default is 1% to 30%"),
    ({"lgd1": 5}, "each loss given default 10% to 100%"),
    ({"lgd2": 110}, "each loss given default 10% to 100%"),
    ({"rho": 1.1}, "the dependence 0 to 1"),
    ({"threshold": 200}, "the threshold $0 to $190"),
    ({"measure": "worst"}, None),
    ({"rho": "0.8"}, None),
    ({"extra": 1}, None),
])
def test_loans_outside_the_pages_bounds_never_reach_the_service(make, change, said):
    client, service = make()
    r = client.post("/api/risk/simulations", json={**RISK, "model": {**LOANS, **change}})
    assert r.status_code == 422, r.text
    if said:
        assert said in r.json()["detail"]
    assert service.asked == []
    assert client.post("/api/risk/simulations", json=BODY).status_code == 422      # the Price page's model is not one
    assert client.post("/api/price/simulations", json=RISK).status_code == 422      # nor the other way round


def test_a_risk_run_needs_a_machine_with_three_qubits(make):
    client, service = make()
    signed_in(client)
    assert client.get("/api/session").json()["hardware"] == ["price", "risk"]      # one template covers both;
    # the Decide and Learn pages' are others (FINANCE_LANDSCAPE_DEMO_SETTLEMENT_TEMPLATE, ..._FEATURES_TEMPLATE), not set
    assert [m["name"] for m in client.get("/api/risk/machines").json()["machines"]] == ["ibm_fez", "ibm_torino",
                                                                                      "ibm_kingston"]
    r = client.post("/api/risk/hardware-runs", json={**RISK, "backend": "ibm_pair"})
    assert r.status_code == 409 and asked_for(service, "/workloads/amplitude-estimation/runs") == []
    r = client.post("/api/risk/hardware-runs", json=RISK)
    assert r.status_code == 202 and service.asked[-1][2] == {"template": TEMPLATE, "backend": "ibm_fez",
                                                             "inputs": RISK_INPUTS}
    assert client.get("/api/risk/budget").json()["per_run_seconds"] == 300


def test_each_page_follows_only_its_own_hardware_run(make):
    """Price and Risk share a workload and a template; the service runs one hardware run at a time. A reloaded page
    follows the run only if it is its own, and gets back the model it was started from."""
    client, service = make()
    signed_in(client)
    r = client.post("/api/risk/hardware-runs", json=RISK)
    assert r.status_code == 202
    assert client.get("/api/price/hardware-runs/current").status_code == 404
    found = client.get("/api/risk/hardware-runs/current").json()
    assert found["run"] == r.json()["run"] and found["model"] == LOANS and found["shots"] == 256


# ---------------------------------------------------------------- the Learn page
def test_the_learn_page_sends_a_dataset_and_a_precision(make):
    client, service = make(templates={**TEMPLATES, "quantum-features": "fedcba543210"})
    r = client.post("/api/learn/simulations", json={"model": {"dataset": "moons"}, "precision": 0.05})
    assert r.status_code == 202, r.text
    assert service.asked[0][1:3] == ("/workloads/quantum-features/simulations",
                                     {"inputs": {"dataset": "moons", "precision": 0.05}})
    for bad in ({"model": {"dataset": "spirals"}}, {"model": {"dataset": "moons"}, "precision": 0.2},
                {"model": {"dataset": "moons"}, "shots": 256}, {"model": {"dataset": "moons", "points": []}}):
        assert client.post("/api/learn/simulations", json=bad).status_code == 422, bad
    assert len(service.asked) == 1
    signed_in(client)
    assert client.get("/api/session").json()["hardware"] == ["price", "risk", "learn"]
    r = client.post("/api/learn/hardware-runs", json={"model": {"dataset": "xor"}, "precision": 0.1})
    assert r.status_code == 202 and service.asked[-1][2] == {"template": "fedcba543210", "backend": "ibm_fez",
                                                             "inputs": {"dataset": "xor", "precision": 0.1}}
    found = client.get("/api/learn/hardware-runs/current").json()                   # a reloaded page gets back its setting
    assert found["model"] == {"dataset": "xor"} and found["precision"] == 0.1 and "shots" not in found
    assert client.get("/api/price/hardware-runs/current").status_code == 404       # another workload's run


def test_without_its_own_template_the_learn_page_has_no_hardware(make):
    client, service = make()                                       # only the estimation template is set
    signed_in(client)
    assert "learn" not in client.get("/api/session").json()["hardware"]
    assert client.post("/api/learn/hardware-runs", json={"model": {"dataset": "moons"}}).status_code == 503
    assert service.asked == []


# ---------------------------------------------------------------- the Decide page
LEDGER = {"accounts": [[40, 0], [10, 1], [0, 1]],                       # the notebook's
          "trades": [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]}


def test_the_decide_page_sends_a_ledger_and_the_server_works_out_the_inputs(make):
    client, service = make(templates={**TEMPLATES, "trade-settlement": "abcdef987654"})
    r = client.post("/api/decide/simulations", json={"model": LEDGER, "shots": 64})
    assert r.status_code == 202, r.text
    assert service.asked[0][1:3] == ("/workloads/trade-settlement/simulations",
                                     {"inputs": {"trade_count": 4, **LEDGER, "shots": 64}})
    assert r.json()["run"].split(".")[1] == "decide"
    client.post("/api/decide/simulations", json={"model": LEDGER})
    assert service.asked[-1][2]["inputs"]["shots"] == 32                           # the page's default
    signed_in(client)
    assert client.get("/api/session").json()["hardware"] == ["decide", "price", "risk"]
    r = client.post("/api/decide/hardware-runs", json={"model": LEDGER, "shots": 16})
    assert r.status_code == 202 and service.asked[-1][2] == {"template": "abcdef987654", "backend": "ibm_fez",
                                                             "inputs": {"trade_count": 4, **LEDGER, "shots": 16}}
    found = client.get("/api/decide/hardware-runs/current").json()                 # a reloaded page gets its ledger
    assert found["model"] == LEDGER and found["shots"] == 16


def ledger(**change):
    accounts, trades = [list(a) for a in LEDGER["accounts"]], [list(t) for t in LEDGER["trades"]]
    for (kind, i, j), v in change.get("cells", {}).items():
        (accounts if kind == "a" else trades)[i][j] = v
    return {"accounts": change.get("accounts", accounts), "trades": change.get("trades", trades)}


@pytest.mark.parametrize("model, shots", [
    (ledger(accounts=[[40, 0]]), 32),                                              # one account
    (ledger(accounts=[[0, 0]] * 5), 32),                                           # five
    (ledger(trades=LEDGER["trades"][:2]), 32),                                     # two trades
    (ledger(trades=LEDGER["trades"] * 3), 32),                                     # twelve
    (ledger(cells={("a", 0, 0): 210}), 32),                                        # $210 in an account
    (ledger(cells={("a", 1, 1): -1}), 32),
    (ledger(cells={("t", 0, 1): 0}), 32),                                          # A pays A
    (ledger(cells={("t", 0, 1): 3}), 32),                                          # no account D
    (ledger(cells={("t", 0, 2): 0, ("t", 0, 3): 0}), 32),                          # moves nothing
    (ledger(cells={("t", 0, 4): 0}), 32),                                          # priority 0
    (ledger(cells={("t", 0, 4): 21}), 32),
    (ledger(cells={("t", 0, 3): 4}), 32),
    (LEDGER, 48),                                                                  # shots
    ({**LEDGER, "extra": 1}, 32),
    ({"accounts": [[40.5, 0], [10, 1], [0, 1]], "trades": LEDGER["trades"]}, 32),   # whole dollars only
])
def test_a_ledger_outside_the_pages_bounds_never_reaches_the_service(make, model, shots):
    client, service = make()
    r = client.post("/api/decide/simulations", json={"model": model, "shots": shots})
    assert r.status_code == 422, (model, r.text)
    assert service.asked == []


def test_without_its_own_template_the_decide_page_has_no_hardware(make):
    client, service = make()
    signed_in(client)
    assert "decide" not in client.get("/api/session").json()["hardware"]
    assert client.post("/api/decide/hardware-runs", json={"model": LEDGER}).status_code == 503
    assert service.asked == []
