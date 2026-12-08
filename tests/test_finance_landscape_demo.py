"""The finance-landscape demo's pages (apps/finance-landscape-demo/web): their recorded runs are what the workload's
own mathematics says, model.js works out the circuits and the estimate exactly as the workload's module does, and the
pages name neither the workload language nor where the service runs."""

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
DEMO = ROOT / "apps" / "finance-landscape-demo"
WEB = DEMO / "web"
PRICE = json.loads((WEB / "data" / "price.json").read_text())
RISK = json.loads((WEB / "data" / "risk.json").read_text())
MODEL = (WEB / "js" / "model.js").as_uri()
needs_qiskit = pytest.mark.skipif(importlib.util.find_spec("qiskit") is None, reason="qiskit not installed")
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


@pytest.fixture
def ae(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import lib.amplitude_estimation

    return lib.amplitude_estimation


def recorder():
    spec = importlib.util.spec_from_file_location("record", DEMO / "tools" / "record.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def node(script):
    done = subprocess.run(["node", "--input-type=module", "-e", f"import * as M from {json.dumps(MODEL)};\n{script}"],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_presets_are_the_recorders_and_open_on_the_notebooks_option():
    record = recorder()
    assert [(p["key"], p["name"], p["model"], p["inputs"]) for p in PRICE] == [
        (k, n, o, record.price_inputs(o)) for k, n, o in record.PRICE_PRESETS]
    first = PRICE[0]
    assert first["model"] == {"down": 80, "up": 130, "rate": 0.05, "strike": 100}        # the notebook's section 1.3
    assert first["inputs"] == {"scenario_qubits": 1, "probabilities": [0.5, 0.5], "payoffs": [0, 30], "bound": 40,
                               "discount": 1.05}


@needs_qiskit
@pytest.mark.parametrize("preset", PRICE + RISK, ids=[p["key"] for p in PRICE + RISK])
def test_recorded_run_matches_the_workloads_mathematics(ae, preset):
    """The exact price is the module's; the estimate is the most likely amplitude of the recorded counts, scaled; the
    ordinary estimate is the fraction of 1s; the work is counted as the module counts it."""
    given, run = preset["inputs"], preset["ideal"]
    prepared = ae.prepare(**given)
    assert run["exact"] == pytest.approx(prepared["exact"]) and run["amplitude"]["exact"] == pytest.approx(prepared["a_exact"])
    trace = [{k: r[k] for k in ("power", "hits", "shots")} for r in run["trace"]]
    assert [r["power"] for r in trace] == list(ae.POWERS) and all(r["shots"] == preset["shots"] for r in trace)
    a = ae.most_likely(trace)
    assert run["amplitude"]["estimated"] == pytest.approx(a)
    assert run["estimate"] == pytest.approx(given["bound"] * a / given["discount"])
    assert run["error"] == pytest.approx(run["estimate"] - run["exact"]) and abs(run["error"]) < 0.5
    assert run["ordinary"]["shots"] == run["monte_carlo"]["draws"] == 4 * preset["shots"]
    assert run["ordinary"]["estimate"] == pytest.approx(given["bound"] * run["ordinary"]["hits"] / run["ordinary"]["shots"]
                                                        / given["discount"])
    assert [r["depth"] for r in run["trace"]] == [ae.depth(given["scenario_qubits"], k) for k in ae.POWERS]
    assert run["work"]["a_calls"] + run["work"]["a_inverse_calls"] == sum(r["shots"] * (2 * r["power"] + 1) for r in trace)


@needs_node
def test_page_works_out_the_options_inputs_as_the_recorder_does():
    """model.js: option() gives each preset's inputs, and the inputs of options a visitor can make in edit mode."""
    record = recorder()
    options = [p["model"] for p in PRICE] + [
        {"down": 60, "up": 150, "rate": 0.03, "strike": 95}, {"down": 90, "up": 200, "rate": 0.1, "strike": 120},
        {"down": 40, "up": 110, "rate": 0, "strike": 50}, {"down": 80, "up": 130, "rate": 0.05, "strike": 140}]
    got = node(f"console.log(JSON.stringify({json.dumps(options)}.map((o) => M.option(o))));")
    for option, found in zip(options, got):
        assert found == record.price_inputs(option)
    with pytest.raises(AssertionError, match="No free money"):       # the asset cannot beat money in the bank
        node("console.log(JSON.stringify(M.option({ down: 110, up: 130, rate: 0.05, strike: 100 })));")


MODELS = [(1, [0.5, 0.5], [0, 30], 40, 1.05), (1, [0.2, 0.8], [7, 33], 40, 1.0),
          (2, [0.882, 0.018, 0.018, 0.082], [0, 0, 0, 1], 1, 1), (2, [0.1, 0.2, 0.3, 0.4], [5, 0, 9, 2], 10, 1)]


@needs_qiskit
@needs_node
def test_page_model_is_the_workloads_module(ae):
    """The angles, the exact answer, the circuits' depth, the ancilla's probability after each power (against Qiskit's
    own statevector of the module's circuit), the likelihood's most likely amplitude and the Wilson interval."""
    from qiskit.quantum_info import Statevector

    rng = np.random.default_rng(11)
    traces = [[{"power": k, "hits": int(rng.integers(0, 257)), "shots": 256} for k in ae.POWERS] for _ in range(25)]
    got = node(
        f"const models = {json.dumps(MODELS)}, traces = {json.dumps(traces)};\n"
        "console.log(JSON.stringify({\n"
        "  prepared: models.map((m) => M.prepare(...m)),\n"
        "  depths: [1, 2].map((n) => M.POWERS.map((k) => M.depth(n, k))),\n"
        "  probs: models.map((m) => { const p = M.prepare(...m); return M.POWERS.map((k) => M.ancillaProbability(m[0], k, { load: p.load, value: p.value })); }),\n"
        "  likely: traces.map((t) => M.mostLikely(t)),\n"
        "  wilson: [[0, 1024], [384, 1024], [7, 16], [16, 16]].map(([h, n]) => M.wilson(h, n)),\n"
        "}));")
    for m, found in zip(MODELS, got["prepared"]):
        want = ae.prepare(*m)
        for key in ("load", "value", "a_exact", "exact"):
            assert np.allclose(found[key], want[key], rtol=0, atol=1e-12), key
        assert np.allclose(found["scenario_angles"]["value"], want["scenario_angles"]["value"], rtol=0, atol=1e-12)
    assert got["depths"] == [[ae.depth(n, k) for k in ae.POWERS] for n in (1, 2)]
    for m, probs in zip(MODELS, got["probs"]):
        want = ae.prepare(*m)
        for k, p in zip(ae.POWERS, probs):
            qc = ae.amplified(m[0], k)
            qc.remove_final_measurements()
            values = {}
            for name in ("load", "value"):
                vector = sorted((q for q in qc.parameters if q.vector.name == name), key=lambda q: q.index)
                values.update(zip(vector, want[name]))
            assert p == pytest.approx(Statevector(qc.assign_parameters(values)).probabilities([m[0]])[1], abs=1e-12)
    assert np.allclose(got["likely"], [ae.most_likely(t) for t in traces], rtol=0, atol=1e-12)
    for (h, n), w in zip([[0, 1024], [384, 1024], [7, 16], [16, 16]], got["wilson"]):
        assert np.allclose(w, ae.wilson(h, n), rtol=0, atol=1e-15)


@needs_node
def test_page_estimate_from_a_recorded_runs_counts_is_the_recorded_estimate():
    """From a recording's counts, model.js gives the workload's estimate, ordinary sampling and work; and a run it
    computes itself has the same shape and the exact answer."""
    got = node(
        f"const presets = {json.dumps(PRICE + RISK)};\n"
        "console.log(JSON.stringify(presets.map((p) => {\n"
        "  const i = p.inputs, o = p.ideal, prepared = M.prepare(i.scenario_qubits, i.probabilities, i.payoffs, i.bound, i.discount);\n"
        "  const again = M.estimate(prepared, o.trace.map((r) => ({ power: r.power, hits: r.hits, shots: r.shots })),\n"
        "    { hits: o.ordinary.hits, shots: o.ordinary.shots }, o.monte_carlo);\n"
        "  return { again, computed: M.computeRun(i, p.shots) };\n"
        "})));")
    for preset, found in zip(PRICE + RISK, got):
        run, again = preset["ideal"], found["again"]
        for key in ("estimate", "exact", "error"):
            assert again[key] == pytest.approx(run[key], abs=1e-12), key
        ordinary = {k: v for k, v in run["ordinary"].items() if k != "interval"}
        assert {k: v for k, v in again["ordinary"].items() if k != "interval"} == pytest.approx(ordinary)
        assert again["ordinary"]["interval"] == pytest.approx(run["ordinary"]["interval"], abs=1e-12)
        assert again["work"] == run["work"]
        assert again["trace"] == run["trace"]
        computed = found["computed"]
        assert computed["exact"] == pytest.approx(run["exact"]) and set(computed) == set(run) - {"seconds"}
        assert [r["shots"] for r in computed["trace"]] == [preset["shots"]] * 4 and abs(computed["error"]) < 1.0


@pytest.mark.parametrize("word", ["qwl", "render"])
def test_pages_do_not_name(word):
    """The demo is about Qiskit, amplitude estimation and IBM Quantum: it names neither the workload language nor the
    host."""
    for path in WEB.rglob("*"):
        if path.suffix in {".html", ".css", ".js", ".json"}:
            assert not re.search(word, path.read_text(), re.I), f"{path.relative_to(WEB)} says {word!r}"


def test_the_looks_are_the_maxcut_demos():
    """Copied unchanged from the MaxCut demo, so a change to one is made to both."""
    mine, theirs = WEB / "css" / "looks.css", ROOT / "apps" / "maxcut-demo" / "web" / "css" / "looks.css"
    assert mine.read_text() == theirs.read_text()


def test_the_notebooks_option_is_priced_at_100_over_7():
    """Section 1.3: (0.5 x $0 + 0.5 x $30) / 1.05 = 100/7, and the risk-neutral weights price the asset at $100."""
    i = PRICE[0]["inputs"]
    assert sum(p * x for p, x in zip(i["probabilities"], i["payoffs"])) / i["discount"] == pytest.approx(100 / 7)
    assert (i["probabilities"][0] * 80 + i["probabilities"][1] * 130) / i["discount"] == pytest.approx(100)
    assert math.isclose(PRICE[0]["ideal"]["exact"], 100 / 7)


def test_the_server_works_out_the_options_inputs_as_the_page_and_the_recorder_do(monkeypatch):
    """The page sends its option; the server (pages.py) turns it into the workload's inputs. The recorder's
    price_inputs(), which model.js is held to above, and the server's option_inputs() agree on every option the page
    can make."""
    import sys

    pytest.importorskip("fastapi")
    spec = importlib.util.spec_from_file_location("finance_pages", DEMO / "server" / "finance_landscape_demo" / "pages.py")
    pages = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "finance_pages", pages)          # its dataclass looks itself up there
    spec.loader.exec_module(pages)
    record = recorder()
    for down in range(40, 200, 15):
        for up in range(down + 5, 205, 20):
            for rate in (0, 0.03, 0.05, 0.1):
                if not down < 100 * (1 + rate) < up:
                    continue
                for strike in range(50, 205, 25):
                    option = {"down": down, "up": up, "rate": rate, "strike": strike}
                    assert pages.option_inputs(option) == record.price_inputs(option), option



# ------------------------------------------------------------------ the Risk page
def loan_grid():
    """Loans the Risk page can make: its steps of 1% default, 0.1 dependence, 10% LGD and $10 threshold."""
    for pd in (1, 5, 10, 17, 30):
        for rho in (0, 0.1, 0.3, 0.5, 0.8, 0.9, 1):
            for lgd1, lgd2 in ((10, 100), (40, 60), (70, 30), (100, 100)):
                for threshold in (0, 50, 80, 130, 190):
                    for measure in ("tail", "expected"):
                        yield {"pd": pd, "lgd1": lgd1, "lgd2": lgd2, "rho": rho, "threshold": threshold,
                               "measure": measure}


def test_risk_presets_are_the_recorders_and_the_notebooks_loans():
    record = recorder()
    assert [(p["key"], p["name"], p["model"], p["inputs"]) for p in RISK] == [
        (k, n, m, record.risk_inputs(m)) for k, n, m in record.RISK_PRESETS]
    by_key = {p["key"]: p for p in RISK}
    assert by_key["rho0"]["inputs"]["probabilities"] == [0.81, 0.09, 0.09, 0.01]           # the notebook's table
    assert by_key["rho8"]["inputs"]["probabilities"] == [0.882, 0.018, 0.018, 0.082]
    assert by_key["rho0"]["ideal"]["exact"] == pytest.approx(0.01) and by_key["rho8"]["ideal"]["exact"] == pytest.approx(0.082)
    assert by_key["el8"]["ideal"]["exact"] == pytest.approx(10)                            # the expected loss, unchanged


@needs_node
def test_page_works_out_the_loans_inputs_as_the_recorder_does():
    record = recorder()
    grid = list(loan_grid())
    got = node(f"console.log(JSON.stringify({json.dumps(grid)}.map((m) => M.loans(m))));")
    for loans, found in zip(grid, got):
        assert found == record.risk_inputs(loans), loans
    with pytest.raises(AssertionError, match="chance of default is 1% to 30%"):
        node("console.log(JSON.stringify(M.loans({ pd: 40, lgd1: 40, lgd2: 60, rho: 0, threshold: 80, measure: 'tail' })));")


def test_the_server_works_out_the_loans_inputs_as_the_page_and_the_recorder_do(monkeypatch):
    import sys

    pytest.importorskip("fastapi")
    spec = importlib.util.spec_from_file_location("finance_pages", DEMO / "server" / "finance_landscape_demo" / "pages.py")
    pages = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "finance_pages", pages)          # its dataclass looks itself up there
    spec.loader.exec_module(pages)
    record = recorder()
    for loans in loan_grid():
        assert pages.loans_inputs(loans) == record.risk_inputs(loans), loans
