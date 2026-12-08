"""The Price page in a browser (Chromium, through Node's Playwright), served by the demo server: what it does when its
server answers. Skipped where Node or Playwright is not installed."""

import json
import pathlib
import shutil
import socket
import subprocess
import threading
import time

import httpx
import pytest
import uvicorn

from finance_landscape_demo import passphrase
from finance_landscape_demo.app import create_app
from finance_landscape_demo.config import Config

PASS = "a long presenter passphrase"
TEMPLATES = {"amplitude-estimation": "abcdef012345"}
SIGN_IN = r"""
const { chromium } = require('playwright');
(async () => {
  const [url, tries] = [process.argv[1], JSON.parse(process.argv[2])];
  const b = await chromium.launch(); const pg = await b.newPage(); const errors = [];
  pg.on('pageerror', (e) => errors.push(e.message));
  await pg.goto(url); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
  const out = { proto: await pg.isVisible('#proto summary'), tries: [] };
  for (const phrase of tries) {
    if (!(await pg.evaluate(() => document.getElementById('signin').open))) await pg.click('#signin-open');
    await pg.fill('#pass', phrase); await pg.click('#signin button[value=ok]'); await pg.waitForTimeout(700);
    out.tries.push({ who: (await pg.textContent('#who')).trim(), open: await pg.evaluate(() => document.getElementById('signin').open),
                     said: (await pg.textContent('#signin-err')).trim(), hardware: await pg.isVisible('#hardware'),
                     hint: (await pg.textContent('#hint')).trim(), meta: (await pg.textContent('#p-meta')).trim(),
                     preset: await pg.inputValue('#preset'), target: (await pg.textContent('#target')).replace(/\s+/g, ' ') });
  }
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def node_playwright() -> bool:
    if not shutil.which("node"):
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not node_playwright(), reason="needs Node.js and its Playwright")


@pytest.fixture
def serve(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    servers = []

    def start(**options) -> str:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        transport = options.pop("transport", None)
        server = uvicorn.Server(uvicorn.Config(create_app(Config(secure_cookies=False, **options), transport=transport),
                                               host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.02)
        servers.append(server)
        return f"http://127.0.0.1:{port}/price.html"

    yield start
    for server in servers:
        server.should_exit = True


def node(script, *args) -> dict:
    done = subprocess.run(["node", "-e", script, *args], capture_output=True, text=True, timeout=120,
                          cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["errors"] == []
    return found


def test_a_server_not_yet_set_up_signs_nobody_in(serve):
    """As on the MaxCut demo's first deploy: a server without the service's key or a passphrase answers, and the
    page must not fall back to the prototype's sign-in, which takes any passphrase."""
    found = node(SIGN_IN, serve(), json.dumps(["anything at all"]))
    attempt = found["tries"][0]
    assert attempt["open"] and "No presenter is set up" in attempt["said"]
    assert "Sign out" not in attempt["who"] and not attempt["hardware"]
    assert found["proto"]           # not live: it replays the recorded runs, and its note says so


def test_the_presenter_signs_in_with_the_passphrase_alone(serve):
    found = node(SIGN_IN, serve(presenter=passphrase.hash_passphrase(PASS)), json.dumps(["not the passphrase", PASS]))
    wrong, right = found["tries"]
    assert wrong["open"] and "not the presenter" in wrong["said"] and "Sign out" not in wrong["who"]
    assert not right["open"] and "Sign out" in right["who"]
    assert not right["hardware"] and "hardware not set up" in right["who"]    # no service and no template yet


def test_a_presenter_who_signs_in_during_a_hardware_run_follows_it(serve):
    """A presenter's page that signs in (or is reloaded) while the page's hardware run is going follows it, with its
    option: here a preset's (strike $110), found from the recordings, as after a restart of this server."""
    from test_demo_server import INPUTS, Service

    service = Service()
    with httpx.Client(transport=httpx.MockTransport(service), base_url="http://service.test") as c:
        c.post("/workloads/amplitude-estimation/runs", json={"template": "abcdef012345", "backend": "ibm_kingston",
                                                             "inputs": {**INPUTS, "payoffs": [0, 20]}})
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", templates=TEMPLATES,
                presenter=passphrase.hash_passphrase(PASS), transport=httpx.MockTransport(service))
    (signed,) = node(SIGN_IN, url, json.dumps([PASS]))["tries"]
    assert "Sign out" in signed["who"] and "Following the hardware run" in signed["hint"]
    assert signed["preset"] == "k110" and signed["meta"].startswith("strike $110")
    assert "ibm_kingston · IBM Quantum" in signed["target"] and "one Sampler job" in signed["target"]


CHOOSE = r"""
const { chromium } = require('playwright');
(async () => {
  const [url, phrase, choice] = process.argv.slice(1);
  const b = await chromium.launch(); const pg = await b.newPage(); const errors = [];
  pg.on('pageerror', (e) => errors.push(e.message));
  await pg.goto(url); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
  const out = { before: await pg.isVisible('#machine') };
  await pg.click('#signin-open'); await pg.fill('#pass', phrase); await pg.click('#signin button[value=ok]');
  await pg.waitForFunction(() => document.getElementById('machine').options.length > 1);
  out.options = await pg.$$eval('#machine option', (os) => os.map((o) => [o.value, o.textContent]));
  await pg.selectOption('#machine', choice);
  await pg.waitForFunction(() => !document.getElementById('hardware').disabled);
  await pg.click('#hardware');
  await pg.waitForFunction(() => /One job on ibm_/.test(document.getElementById('lane-h').textContent));
  await pg.click('#tab-backend');
  out.lane = (await pg.textContent('#lane-h')).trim();
  out.target = (await pg.textContent('#target')).replace(/\s+/g, ' ');
  await pg.reload(); await pg.waitForFunction(() => document.getElementById('machine').options.length > 1);
  out.kept = await pg.inputValue('#machine');
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_the_presenter_chooses_the_machine_a_hardware_run_uses(serve):
    from test_demo_server import INPUTS, Service

    service = Service()
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", templates=TEMPLATES,
                presenter=passphrase.hash_passphrase(PASS), transport=httpx.MockTransport(service))
    found = node(CHOOSE, url, PASS, "ibm_torino")
    assert found["before"] is False                                           # not before signing in
    assert found["options"] == [["least_busy", "Least busy (ibm_fez)"], ["ibm_fez", "ibm_fez · 3 waiting"],
                                ["ibm_pair", "ibm_pair · 4 waiting"], ["ibm_torino", "ibm_torino · 5 waiting"],
                                ["ibm_kingston", "ibm_kingston · 12 waiting"]]
    posted = [a[2] for a in service.asked if a[1] == "/workloads/amplitude-estimation/runs"]
    assert posted == [{"template": "abcdef012345", "backend": "ibm_torino", "inputs": INPUTS}]
    assert found["lane"].startswith("Fig. 5 — One job on ibm_torino")
    assert "ibm_torino · IBM Quantum" in found["target"] and "Next hardware runibm_torino" in found["target"]
    assert found["kept"] == "ibm_torino"                                       # the choice is kept


SIMULATE = r"""
const { chromium } = require('playwright');
(async () => {
  const [url] = process.argv.slice(1);
  const b = await chromium.launch(); const pg = await b.newPage(); const errors = [];
  pg.on('pageerror', (e) => errors.push(e.message));
  await pg.goto(url); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
  await pg.click('#open-edit');
  await pg.click('[data-knob="strike"][data-by="5"]');
  await pg.click('#done-edit');
  await pg.click('#tab-backend');
  await pg.selectOption('#shots', '512');
  await pg.click('#simulate');
  await pg.waitForFunction(() => /All four methods/.test(document.getElementById('step-out').textContent), null, { timeout: 30000 });
  const out = { step: (await pg.textContent('#step-out')).trim(), target: (await pg.textContent('#target')).replace(/\s+/g, ' '),
                lane: (await pg.textContent('#lane-note')).trim(), proto: await pg.isVisible('#proto summary'), errors };
  console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_a_visitor_simulates_an_edited_option_through_the_server(serve):
    """Anyone may simulate: the page posts its option and shots, the server sends the workload's inputs, and the page
    follows the run to its answer."""
    from test_demo_server import Service

    service = Service()
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", transport=httpx.MockTransport(service))
    found = node(SIMULATE, url)
    assert found["proto"] is False                                            # live: no prototype note
    (posted,) = [a[2] for a in service.asked if a[1] == "/workloads/amplitude-estimation/simulations"]
    assert posted == {"inputs": {"scenario_qubits": 1, "probabilities": [0.5, 0.5], "payoffs": [0, 25], "bound": 40,
                                 "discount": 1.05, "shots": 512}}           # strike $105, 512 shots a circuit
    assert found["step"] == "All four methods" and "Qiskit simulator" in found["target"]
    assert "Run just now on a Qiskit simulator" in found["lane"]


RISK = r"""
const { chromium } = require('playwright');
(async () => {
  const [url] = process.argv.slice(1);
  const b = await chromium.launch(); const pg = await b.newPage(); const errors = [];
  pg.on('pageerror', (e) => errors.push(e.message));
  await pg.goto(url); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
  const opened = await pg.inputValue('#preset');
  await pg.selectOption('#preset', 'rho0');
  await pg.click('#open-edit');
  await pg.click('[data-knob="rho"][data-by="0.1"]');
  await pg.click('[data-knob="measure"][data-value="expected"]');
  await pg.click('#done-edit');
  await pg.click('#simulate');
  await pg.waitForFunction(() => /All four methods/.test(document.getElementById('step-out').textContent), null, { timeout: 30000 });
  await pg.click('#tab-backend');
  const out = { opened, preset: await pg.inputValue('#preset'), meta: (await pg.textContent('#p-meta')).trim(),
                target: (await pg.textContent('#target')).replace(/\s+/g, ' '), pages: await pg.$$eval('.pages a', (as) => as.map((a) => a.textContent)), errors };
  console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_a_visitor_simulates_edited_loans_on_the_risk_page(serve):
    """The Risk page posts its loans and shots; the server sends the four joint outcomes and the losses."""
    from test_demo_server import Service

    service = Service()
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", transport=httpx.MockTransport(service))
    found = node(RISK, url.replace("price.html", "risk.html"))
    assert found["opened"] == "rho8" and found["preset"] == "custom" and found["pages"] == ["Price", "Risk"]
    (posted,) = [a[2] for a in service.asked if a[1] == "/workloads/amplitude-estimation/simulations"]
    assert posted == {"inputs": {"scenario_qubits": 2, "probabilities": [0.819, 0.081, 0.081, 0.019],
                                 "payoffs": [0, 40, 60, 100], "bound": 100, "discount": 1, "shots": 256}}
    assert found["meta"].startswith("expected loss · dependence 0.1") and "4 × 3 qubits" in found["target"]
