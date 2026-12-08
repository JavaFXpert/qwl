"""The portfolio-selection demo page (apps/portfolio-selection-demo/web): its recorded runs are what the workload's
own mathematics says, its model.js trains and chooses exactly as the workload's module does, and it names neither the
workload language nor where the service runs."""

import importlib.util
import json
import math
import pathlib
import re
import shutil
import subprocess

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEMO = ROOT / "apps" / "portfolio-selection-demo"
WEB = DEMO / "web"
RECORDED = json.loads((WEB / "data" / "recorded.json").read_text())
needs_qiskit = pytest.mark.skipif(importlib.util.find_spec("qiskit") is None, reason="qiskit not installed")


@pytest.fixture
def ps(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import lib.portfolio_selection

    return lib.portfolio_selection


def test_presets_are_the_recorders():
    spec = importlib.util.spec_from_file_location("record", DEMO / "tools" / "record.py")
    record = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(record)
    assert [(p["key"], p["name"], p["names"], p["menu"]) for p in RECORDED] == [
        (k, n, [a for a, _ in assets], [r for _, r in assets]) for k, n, assets in record.PRESETS]
    assert RECORDED[0]["menu"] == [r for _, r in record.NOTEBOOK]          # the notebook's ten come first


@needs_qiskit
@pytest.mark.parametrize("preset", RECORDED, ids=[p["key"] for p in RECORDED])
def test_recorded_run_matches_the_workloads_mathematics(ps, preset):
    """Every archived portfolio has the profit and variance of its holdings; the choice is the most profitable one
    within the rule; the exact best is the best of all; training is the module's own."""
    menu, run = preset["menu"], preset["ideal"]
    n = len(menu)
    mu, sigma = ps.model(n, menu)
    for a in run["archive"]:
        x = np.array([int(b) for b in a["bits"]], dtype=float)
        assert a["profit"] == pytest.approx(x @ mu) and a["variance"] == pytest.approx(x @ sigma @ x)
        assert set(a["weights"]) <= set(range(9))
    limit, conf = preset["rule"]["cvar_limit"], preset["rule"]["confidence"]
    passing = [a for a in run["archive"] if a["cvar"] <= limit + 1e-10]
    assert run["choice"]["profit"] == max(a["profit"] for a in passing)
    x = ps.portfolios(n)
    profit, variance = x @ mu, np.einsum("bi,ij,bj->b", x, sigma, x)
    cvar = -profit + ps.tail(conf) * np.sqrt(variance)
    assert run["exact_best"]["profit"] == pytest.approx(profit[cvar <= limit + 1e-10].max())
    training = ps.train(n, menu)
    assert [p["slopes"] for p in run["per_weight"]] == training["slopes"]
    assert sum(len(a["weights"]) for a in run["archive"]) <= 9 * preset["shots"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_page_model_trains_and_chooses_as_the_workload_does():
    """model.js, which draws the page and runs a changed menu in the browser, gives the recorded runs' training
    (slopes and noise-free scores), and from their archives the same choice, exact best and front coverage."""
    script = (
        f"import * as M from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
        f"const presets = {json.dumps(RECORDED)};\n"
        "console.log(JSON.stringify(presets.map((p) => {\n"
        "  const m = M.model(p.menu), r = p.rule, idx = p.ideal.archive.map((a) => M.index(a.bits));\n"
        "  const trained = M.weights().map((w) => M.trainWeight(m, w));\n"
        "  const chosen = M.best(m, idx, r.confidence, r.cvar_limit), exact = M.best(m, Array.from(m.profit.keys()), r.confidence, r.cvar_limit);\n"
        "  const keep = M.nondominated(idx.map((k) => m.profit[k]), idx.map((k) => m.variance[k]));\n"
        "  const ef = M.exactFront(m), big = Math.max(...m.variance);\n"
        "  const hv = (ks) => M.hypervolume(ks.map((k) => [m.profit[k], m.variance[k]]), m.total, big);\n"
        "  return { slopes: trained.map((t) => t.slopes), ideal: trained.map((t) => t.ideal),\n"
        "    chosen: M.bits(chosen, m.n), exact: M.bits(exact, m.n), front: idx.filter((_, i) => keep[i]).map((k) => M.bits(k, m.n)),\n"
        "    coverage: hv(idx.filter((_, i) => keep[i])) / hv(ef) };\n"
        "})));\n")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    for preset, got in zip(RECORDED, json.loads(done.stdout)):
        run = preset["ideal"]
        assert np.allclose(got["slopes"], [p["slopes"] for p in run["per_weight"]], rtol=0, atol=1e-9)
        assert np.allclose(got["ideal"], [p["ideal"] for p in run["per_weight"]], rtol=0, atol=1e-12)
        assert got["chosen"] == run["choice"]["bits"] and got["exact"] == run["exact_best"]["bits"]
        assert got["front"] == run["front"] and math.isclose(got["coverage"], run["front_coverage"], abs_tol=1e-12)


@pytest.mark.parametrize("word", ["qwl", "render"])
def test_page_does_not_name(word):
    """The demo is about Qiskit, QAOA and IBM Quantum: it names neither the workload language nor the host."""
    for path in WEB.rglob("*"):
        if path.suffix in {".html", ".css", ".js", ".json"}:
            assert not re.search(word, path.read_text(), re.I), f"{path.relative_to(WEB)} says {word!r}"


def test_the_looks_are_the_maxcut_demos():
    """Copied unchanged from the MaxCut demo, so a change to one is made to both."""
    mine, theirs = WEB / "css" / "looks.css", ROOT / "apps" / "maxcut-demo" / "web" / "css" / "looks.css"
    assert mine.read_text() == theirs.read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_page_tail_constants_are_the_normal_distributions():
    """The loss-tail chart's VaR and CVaR multipliers (model.js) are Phi^-1(alpha) and phi(Phi^-1(alpha)) / (1 - alpha)
    for the three confidence levels the page offers, as the paper's Eq. 7 and the workload's module have them."""
    import statistics

    script = (f"import * as M from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
              "console.log(JSON.stringify({ z: M.Z, kappa: M.KAPPA }));\n")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    got, normal = json.loads(done.stdout), statistics.NormalDist()
    for alpha in (0.9, 0.95, 0.99):
        z = normal.inv_cdf(alpha)
        assert got["z"][str(alpha)] == pytest.approx(z, abs=1e-12)
        assert got["kappa"][str(alpha)] == pytest.approx(normal.pdf(z) / (1 - alpha), abs=1e-12)
