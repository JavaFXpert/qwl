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


# ---------------------------------------------------------------------------------------------------- Learn
LEARN = json.loads((WEB / "data" / "learn.json").read_text())
LEARNING = (WEB / "js" / "learning.js").as_uri()


@pytest.fixture
def qf(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import lib.quantum_features

    return lib.quantum_features


def test_learn_presets_are_the_recorders_and_the_workloads_datasets():
    record = recorder()
    data = json.loads(record.FEATURE_DATA.read_text())
    assert [(p["key"], p["name"], p["model"], p["inputs"]) for p in LEARN] == [
        (k, n, m, record.learn_inputs(m)) for k, n, m in record.LEARN_PRESETS]
    assert [p["model"]["dataset"] for p in LEARN] == ["moons", "circles", "xor"]          # the workload's, the notebook's first
    for preset in LEARN:
        assert preset["precision"] == 0.05 and preset["points"] == data[preset["model"]["dataset"]]
    assert list(record.PAGES) == ["decide", "price", "risk", "learn"]
    assert record.PAGES["learn"][2:] == ("18-quantum-features.qwl.yaml", "precision", 0.05, record.LEARN_KEEP)


@needs_qiskit
@pytest.mark.parametrize("preset", LEARN, ids=[p["key"] for p in LEARN])
def test_recorded_comparison_is_the_workloads_fit_of_the_exact_features(qf, preset):
    """On the ideal simulator the measured features are the exact ones, so the recording is the module's fit of them."""
    prepared = qf.prepare(preset["model"]["dataset"])
    exact = qf.exact_features(np.array(prepared["angles"]))
    want = qf.fit({name: exact[:, j] for j, name in enumerate(qf.OBSERVABLES)}, prepared)
    run = preset["ideal"]
    assert run["feature_error"] < 1e-9 and run["sizes"] == want["sizes"] == {"train": 144, "validation": 48, "test": 48}
    for got, expected in zip(run["results"], want["results"]):
        assert got["representation"] == expected["representation"] and got.get("C") == expected.get("C")
        for key in ("test_log_loss", "test_brier", "test_accuracy"):
            assert got[key] == pytest.approx(expected[key], abs=1e-9), (got["representation"], key)
    for key in ("quantum_log_loss", "constant_log_loss", "exact_quantum_log_loss"):
        assert run[key] == pytest.approx(want[key], abs=1e-9), key


@needs_qiskit
@needs_node
@pytest.mark.parametrize("name", ["moons", "circles", "xor"])
def test_learning_js_is_the_workloads_module(qf, name):
    """learning.js: the angles, the exact features, and the whole comparison, from exact features and from features
    with the noise a device adds, give the module's numbers."""
    prepared = qf.prepare(name)
    exact = qf.exact_features(np.array(prepared["angles"]))
    noisy = np.clip(exact + np.random.default_rng(5).normal(0, 0.08, exact.shape), -1, 1)
    points = json.loads((ROOT / "examples" / "lib" / "feature_data.json").read_text())[name]
    done = subprocess.run(
        ["node", "--input-type=module", "-e",
         f"import * as L from {json.dumps(LEARNING)};\nconst points = {json.dumps(points)}, noisy = {json.dumps(noisy.tolist())};\n"
         "const p = L.prepare(points);\n"
         "console.log(JSON.stringify({ angles: p.angles, exact: p.angles.map(L.exactFeatures), "
         "ideal: L.computeRun(points), noisy: L.fit(points, noisy) }));"],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    assert np.allclose(got["angles"], prepared["angles"], rtol=0, atol=1e-12)
    assert np.allclose(got["exact"], exact, rtol=0, atol=1e-12)
    for found, measured in ((got["ideal"], exact), (got["noisy"], noisy)):
        want = qf.fit({o: measured[:, j] for j, o in enumerate(qf.OBSERVABLES)}, prepared)
        assert found["sizes"] == want["sizes"]
        for key in ("quantum_log_loss", "constant_log_loss", "exact_quantum_log_loss", "feature_error"):
            assert found[key] == pytest.approx(want[key], abs=1e-8), key
        for a, b in zip(found["results"], want["results"]):
            assert a["representation"] == b["representation"] and a["dimensions"] == b["dimensions"]
            assert a.get("C") == b.get("C")
            for key in ("test_log_loss", "test_brier", "test_accuracy", "validation_log_loss", "intercept", "probability"):
                if key in b:
                    assert a[key] == pytest.approx(b[key], abs=1e-7), (a["representation"], key)
            if "weights" in b:
                assert np.allclose(a["weights"], b["weights"], rtol=0, atol=1e-7)
                assert np.allclose(a["scaler"]["mean"], b["scaler"]["mean"], rtol=0, atol=1e-12)


# ---------------------------------------------------------------------------------------------------- Decide
DECIDE = json.loads((WEB / "data" / "decide.json").read_text())
SETTLEMENT = (WEB / "js" / "settlement.js").as_uri()


@pytest.fixture
def ts(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import lib.trade_settlement

    return lib.trade_settlement


def test_decide_presets_are_the_recorders_and_open_on_the_notebooks_ledger():
    record = recorder()
    assert [(p["key"], p["name"], p["model"], p["inputs"]) for p in DECIDE] == [
        (k, n, m, record.decide_inputs(m)) for k, n, m in record.DECIDE_PRESETS]
    assert DECIDE[0]["model"] == {"accounts": [[40, 0], [10, 1], [0, 1]],            # the notebook's section 1.2
                                  "trades": [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]}
    assert all(p["shots"] == 32 for p in DECIDE) and list(record.PAGES)[0] == "decide"


@needs_qiskit
@pytest.mark.parametrize("preset", DECIDE, ids=[p["key"] for p in DECIDE])
def test_recorded_settlement_is_the_workloads_check_of_its_archive(ts, preset):
    """The exact best is the module's; every batch in the archive is checked as the module checks it; the choice is
    the archive's feasible batch of highest priority; each strength's training is the module's."""
    accounts, trades = preset["model"]["accounts"], preset["model"]["trades"]
    run, training = preset["ideal"], ts.train(accounts, trades)
    opening, moves, priorities = ts.model(accounts, trades)
    x = ts.batches(len(trades))
    ok, closing = ts.feasible(opening, moves, x), ts.closing(opening, moves, x)
    exact = max((k for k in range(len(x)) if ok[k]), key=lambda k: (x[k] @ priorities, -x[k].sum(), -k))
    assert run["exact_best"]["bits"] == ts._bits(x[exact]) and run["found_best"] and run["gap"] == 0
    for b in run["archive"]:
        k = int(b["bits"][::-1], 2)
        assert b["feasible"] == bool(ok[k]) and b["priority"] == x[k] @ priorities and b["closing"] == closing[k].tolist()
    feasible = [b for b in run["archive"] if b["feasible"]]
    assert run["choice"]["bits"] == max(feasible, key=lambda b: (b["priority"], -b["bits"].count("1"), -int(b["bits"][::-1], 2)))["bits"]
    assert run["feasible_by_chance"] == pytest.approx(ok.mean()) and run["batches"]["proposed"] == len(run["archive"])
    for got, slopes, ideal in zip(run["per_strength"], training["slopes"], training["ideal"]):
        assert got["slopes"] == pytest.approx(slopes) and got["ideal"] == pytest.approx(ideal)


@needs_qiskit
@needs_node
def test_settlement_js_is_the_workloads_module(ts):
    """settlement.js: the ledger check, the score, the training at each strength and the choice give the module's
    numbers, on the notebook's ledger and random ones of 3 to 8 trades."""
    rng = np.random.default_rng(8)
    cases = [(p["model"]["accounts"], p["model"]["trades"]) for p in DECIDE]
    for n in (3, 5, 7):
        a = int(rng.integers(2, 5))
        accounts = [[int(rng.integers(0, 10)) * 10, int(rng.integers(0, 3))] for _ in range(a)]
        cases.append((accounts, [[*map(int, rng.choice(a, 2, replace=False)), int(rng.integers(1, 11)) * 10, 1,
                                  int(rng.integers(1, 21))] for _ in range(n)]))
    script = (f"import * as S from {json.dumps(SETTLEMENT)};\nconst cases = {json.dumps(cases)};\n"
              "console.log(JSON.stringify(cases.map(([a, t]) => { const L = S.ledger(a, t), tr = S.train(L);\n"
              "  const drawn = tr.map((x, w) => Array.from({ length: 20 }, (_, i) => (i * 7 + w * 3) % L.N));\n"
              "  return { scores: S.STRENGTHS.map((w) => Array.from(S.scores(L, w))), feasible: Array.from(L.feasible),\n"
              "           train: tr.map((x) => ({ slopes: x.slopes, ideal: x.ideal, f: x.ideal_feasible, kappa: x.kappa })),\n"
              "           out: S.choose(L, tr, drawn) }; })));")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr

    class Drawn:
        def __init__(self, n, draws):
            self.n, self.draws, self.shape = n, draws, (len(draws),)

        def get_bitstrings(self, k):
            return [format(i, f"0{self.n}b") for i in self.draws[k]]

    for (accounts, trades), got in zip(cases, json.loads(done.stdout)):
        opening, moves, priorities = ts.model(accounts, trades)
        x = ts.batches(len(trades))
        assert got["feasible"] == ts.feasible(opening, moves, x).astype(int).tolist()
        for w, scores in zip(ts.STRENGTHS, got["scores"]):
            q, offset = ts.qubo(opening, moves, priorities, w)
            assert np.allclose(scores, ts.score(q, offset, x), rtol=0, atol=1e-12)
        training = ts.train(accounts, trades)
        assert np.allclose([t["slopes"] for t in got["train"]], training["slopes"], rtol=0, atol=1e-9)
        assert np.allclose([t["ideal"] for t in got["train"]], training["ideal"], rtol=0, atol=1e-10)
        assert np.allclose([t["f"] for t in got["train"]], training["ideal_feasible"], rtol=0, atol=1e-10)
        assert np.allclose([t["kappa"] for t in got["train"]], training["kappa"], rtol=0, atol=1e-12)
        N = 2 ** len(trades)
        want = ts.choose(Drawn(len(trades), [[(i * 7 + w * 3) % N for i in range(20)] for w in range(5)]), accounts, trades, training)
        out = got["out"]
        for key in ("choice", "exact_best", "found_best", "gap", "batches", "archive"):
            assert out[key] == want[key], key
        for key in ("feasible_share", "feasible_by_chance", "beats_guessing"):
            assert out[key] == pytest.approx(want[key], abs=1e-10), key


def test_the_server_works_out_the_ledgers_inputs_as_the_page_and_the_recorder_do(monkeypatch):
    import sys

    pytest.importorskip("fastapi")
    spec = importlib.util.spec_from_file_location("finance_pages", DEMO / "server" / "finance_landscape_demo" / "pages.py")
    pages = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "finance_pages", pages)
    spec.loader.exec_module(pages)
    record = recorder()
    for preset in DECIDE:
        assert pages.ledger_inputs(preset["model"]) == record.decide_inputs(preset["model"]) == preset["inputs"]


# ---------------------------------------------------------------------------------------------------- teaching
# The course notebook's checks, each on the page of its section: a question, its explanation behind a toggle
CHECKS = {"decide.html": ["Why can choices that look good one at a time break the ledger’s limits together?"],
          "price.html": ["At a strike of $110", "Why don’t many ordinary measurements"],
          "risk.html": ["the same expected loss differ in their exposure to a severe loss"],
          "learn.html": ["For a request that did not fill (y = 0)", "Does a better prediction score show a speedup"]}


@pytest.mark.parametrize("page", sorted(CHECKS))
def test_each_page_carries_the_notebooks_checks_with_their_answers_hidden(page):
    html = (WEB / page).read_text()
    checks = re.findall(r'<div class="check">(.*?)</div>', html, re.S)
    assert len(checks) == len(CHECKS[page])
    for question, check in zip(CHECKS[page], checks):
        shown, hidden = check.split("<details", 1)
        assert question in shown and "Show the explanation" in hidden and "</details>" in hidden
    if page == "learn.html":                                   # the answer is in the check, not in the text before it
        assert "0.64" not in html.split('<div class="check">')[0]


# "Where this fits" (the notebook's section 1.1): each page names its kind of task and gives the workflow's six steps
TASKS = {"decide": "optimization", "price": "estimation", "risk": "estimation", "learn": "learning"}


@pytest.mark.parametrize("page", sorted(TASKS))
def test_each_page_says_where_it_fits(page):
    script = (WEB / "js" / f"{page}.js").read_text()
    found = re.search(r"fits: \{ task: '(\w+)', steps: \[\n(.*?)\n  \] \}", script, re.S)
    assert found and found.group(1) == TASKS[page]
    steps = re.findall(r"^    '(.+)',$", found.group(2), re.M)
    assert len(steps) == 6 and any("(the quantum step)" in s for s in steps)
    shared = (WEB / "js" / "fits.js").read_text()
    assert f"['{page}', '{page.title()}']" in shared                    # the task table links the page
    assert "which step would the quantum computer perform, and how would we know whether it helped?" in shared


# "Audit this run" (the notebook's section 1.7): the seven evidence questions in each page's Judge part, answered
@pytest.mark.parametrize("page", sorted(TASKS))
def test_each_page_audits_its_run_with_the_evidence_questions(page):
    script = (WEB / "js" / f"{page}.js").read_text()
    found = re.search(r"  audit: \(.*?\n  },\n", script, re.S)
    assert found and found.group(0).count("\n      '") + found.group(0).count("\n      `") + found.group(0).count("\n      o ?") >= 5
    assert '<div class="audit" id="audit"></div>' in (WEB / f"{page}.html").read_text()
    shared = (WEB / "js" / "audit.js").read_text()
    for question in ("Problem and data", "Assumptions", "Execution", "Comparator", "Metric", "Total computation",
                     "Remaining uncertainty"):
        assert f"'{question}'" in shared
    assert f"  {TASKS[page]}: '" in shared                              # the unit's distinction for the page's task
    assert "What work disappears if only the quantum device’s execution is timed?" in shared       # Check 1.7


# The unit's closing material (the notebook's section 1.8), in the same dialog: its self-check, and a glossary of
# the course's terms that these pages use
def test_the_self_check_and_the_glossary_are_the_notebooks_and_the_pages_use_every_term():
    shared = (WEB / "js" / "fits.js").read_text()
    quiz = re.search(r"const SELF_CHECK = \[\n(.*?)\n\];", shared, re.S).group(1)
    labels = re.findall(r"^  \['([^']+)', '", quiz, re.M)
    assert labels == ["Question 1", "Question 2", "Question 3", "Question 4", "One use case in three sentences",
                      "Try one number", "Sequences · a Markov chain", "Sequences"]          # and section 1.6's two
    assert "about <b>$4.76</b>" in quiz and "<b>0.16</b>" in quiz
    terms = re.findall(r"^  \['([^']+)', '", re.search(r"const GLOSSARY = \[\n(.*?)\n\];", shared, re.S).group(1), re.M)
    assert len(terms) == 15
    pages = " ".join((WEB / f"{p}.html").read_text() + (WEB / "js" / f"{p}.js").read_text()
                     for p in ("decide", "price", "risk", "learn")).lower() + (WEB / "js" / "estimation.js").read_text().lower()
    for term in terms:                                         # each term's head word, as the pages use it
        assert term.split()[0].lower() in pages, term


@needs_node
def test_the_tuning_figure_is_the_fits_own_choice_of_c():
    """learning.js tuning(): each representation's validation log loss at each C; its lowest is the C the recorded run
    chose, at the validation log loss it recorded."""
    script = (f"import * as L from {json.dumps(LEARNING)};\nconst sets = {json.dumps({p['key']: p['points'] for p in LEARN})};\n"
              "console.log(JSON.stringify(Object.fromEntries(Object.entries(sets).map(([k, pts]) => [k, L.tuning(pts)]))));")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    tuned = json.loads(done.stdout)
    for preset in LEARN:
        for result in preset["ideal"]["results"]:
            if result["representation"] == "constant":
                continue
            tried = tuned[preset["key"]][result["representation"]]
            assert [t["C"] for t in tried] == [0.1, 1, 10]
            best = min(tried, key=lambda t: t["loss"])
            assert best["C"] == result["C"] and best["loss"] == pytest.approx(result["validation_log_loss"], abs=1e-8)
