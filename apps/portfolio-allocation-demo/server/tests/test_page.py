"""The page in a browser (Chromium, through Node's Playwright), served by the demo server: what it does when its
server answers. Skipped where Node or Playwright is not installed."""

import json
import pathlib
import shutil
import socket
import subprocess
import threading
import time

import pytest
import uvicorn

import httpx

from portfolio_allocation_demo import passphrase
from portfolio_allocation_demo.app import create_app
from portfolio_allocation_demo.config import Config

PASS = "a long presenter passphrase"
SCRIPT = r"""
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
                     chips: (await pg.textContent('#chips')).trim(),
                     execution: (await pg.textContent('#target')).replace(/\s+/g, ' ') });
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
        return f"http://127.0.0.1:{port}/"

    yield start
    for server in servers:
        server.should_exit = True


def browse(url, tries) -> dict:
    done = subprocess.run(["node", "-e", SCRIPT, url, json.dumps(tries)], capture_output=True, text=True, timeout=120,
                          cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["errors"] == []
    return found


def test_a_server_not_yet_set_up_signs_nobody_in(serve):
    """Found on the first deploy: the server answered, without the service's key or a passphrase, and the page
    fell back to the prototype's sign-in, which takes any passphrase."""
    found = browse(serve(), ["anything at all"])
    attempt = found["tries"][0]
    assert attempt["open"] and "No presenter is set up" in attempt["said"]
    assert "Sign out" not in attempt["who"] and not attempt["hardware"]
    assert found["proto"]           # not live: it replays the recorded runs, and its note says so


def test_the_presenter_signs_in_with_the_passphrase_alone(serve):
    found = browse(serve(presenter=passphrase.hash_passphrase(PASS)), ["not the passphrase", PASS])
    wrong, right = found["tries"]
    assert wrong["open"] and "not the presenter" in wrong["said"] and "Sign out" not in wrong["who"]
    assert not right["open"] and "Sign out" in right["who"]
    assert not right["hardware"] and "hardware not set up" in right["who"]    # no service and no template yet


def test_a_presenter_who_signs_in_during_a_hardware_run_follows_it(serve):
    """Found on the MaxCut demo's first hardware run: the page lost a run that was going. A presenter's page that
    signs in (or is reloaded) while the demo's hardware run is going follows it, with its case."""
    from test_demo_server import CASE, Service

    service = Service()
    with httpx.Client(transport=httpx.MockTransport(service), base_url="http://service.test") as c:
        c.post("/workloads/portfolio-allocation/runs", json={"template": "abcdef012345", "backend": "ibm_kingston",
                                                   "inputs": CASE})
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", template="abcdef012345",
                presenter=passphrase.hash_passphrase(PASS), transport=httpx.MockTransport(service))
    (signed,) = browse(url, [PASS])["tries"]
    assert "Sign out" in signed["who"] and "Following the hardware run" in signed["hint"]
    assert signed["meta"].startswith("256 holdings · 31 on the budget") and "one Sampler job" in signed["execution"]
    assert "STDY + GROW ≤ 2" in signed["chips"] and "fees 1% + $1" in signed["chips"]         # the run's case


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
    from test_demo_server import Service

    service = Service()
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", template="abcdef012345",
                presenter=passphrase.hash_passphrase(PASS), transport=httpx.MockTransport(service))
    done = subprocess.run(["node", "-e", CHOOSE, url, PASS, "ibm_torino"], capture_output=True, text=True,
                          timeout=120, cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["errors"] == [] and found["before"] is False                 # not before signing in
    assert found["options"] == [["least_busy", "Least busy (ibm_fez)"], ["ibm_fez", "ibm_fez · 3 waiting"],
                                ["ibm_torino", "ibm_torino · 5 waiting"], ["ibm_kingston", "ibm_kingston · 12 waiting"]]
    posted = [a[2] for a in service.asked if a[1] == "/workloads/portfolio-allocation/runs"]
    assert [p["backend"] for p in posted] == ["ibm_torino"]
    assert found["lane"].startswith("Fig. 7 — One job on ibm_torino")
    assert "ibm_torino · IBM Quantum" in found["target"] and "Next hardware runibm_torino" in found["target"]
    assert found["kept"] == "ibm_torino"                                       # the choice is kept


SIMULATE = r"""
const { chromium } = require('playwright');
(async () => {
  const [url] = process.argv.slice(1);
  const b = await chromium.launch(); const pg = await b.newPage(); const errors = [];
  pg.on('pageerror', (e) => errors.push(e.message));
  await pg.goto(url); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
  await pg.selectOption('#preset', 'stress');
  await pg.click('#simulate');
  await pg.waitForFunction(() => /^Exact references/.test(document.getElementById('step-out').textContent), null, { timeout: 30000 });
  await pg.click('.subtabs button[data-part="comparison"]');
  const board = (await pg.textContent('#board')).replace(/\s+/g, ' ');
  await pg.click('#tab-backend');
  const out = { step: (await pg.textContent('#step-out')).trim(), target: (await pg.textContent('#target')).replace(/\s+/g, ' '),
                proto: await pg.isVisible('#proto summary'), board, errors };
  console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_a_visitor_simulates_a_case_through_the_server(serve):
    """Anyone may simulate: the page posts the case's rules, follows the run, and shows the comparison."""
    from test_demo_server import FOUR, SCENARIOS, Service

    service = Service()
    url = serve(service_url="http://service.test", service_key="qwl_stand-in", transport=httpx.MockTransport(service))
    done = subprocess.run(["node", "-e", SIMULATE, url], capture_output=True, text=True, timeout=120,
                          cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["errors"] == [] and found["proto"] is False                   # live: no prototype note
    (posted,) = [a[2] for a in service.asked if a[1] == "/workloads/portfolio-allocation/simulations"]
    assert posted == {"inputs": {"menu": FOUR, "sector_cap": 2, "held_cap": 4, "rebalance": True, "fee_rate": 0.01,
                                 "fixed_fee": 1, "risk_model": "scenario", "confidence": 0.95, "limit_risk": True,
                                 "cvar_limit": 30, "scenarios": SCENARIOS, "shots": 1024}}   # the notebook's stress case
    assert found["step"] == "Exact references" and "Qiskit simulator" in found["target"]
    assert "QAOA sufficient" in found["board"] and "Uniform 3072" in found["board"]
