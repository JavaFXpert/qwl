"""The portfolio-allocation demo page (apps/portfolio-allocation-demo/web): its recorded runs are what the workload's
own mathematics says, its model.js trains, compares and grades exactly as the workload's module does, and it names
neither the workload language nor where the service runs."""

import importlib.util
import json
import pathlib
import re
import shutil
import subprocess

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEMO = ROOT / "apps" / "portfolio-allocation-demo"
WEB = DEMO / "web"
RECORDED = json.loads((WEB / "data" / "recorded.json").read_text())
needs_qiskit = pytest.mark.skipif(importlib.util.find_spec("qiskit") is None, reason="qiskit not installed")
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


@pytest.fixture
def pa(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    import lib.portfolio_allocation

    return lib.portfolio_allocation


class Proposed:
    """A stand-in for the sampler's BitArray built from a run's archive: each circuit proposes each holding it
    proposed in the run, once. The comparison depends only on which holdings were proposed, never how often, but
    for the shares of shots."""

    def __init__(self, archive):
        self.rows = [[] for _ in range(6)]
        for a in archive:
            index = sum(int(c) << (2 * i) for i, c in enumerate(a["holding"]))
            for c in a["circuits"]:
                self.rows[c].append(index)
        self.shape = (6,)

    def get_bitstrings(self, c):
        return [format(i, "08b") for i in self.rows[c]]


def without_counts(methods):
    """A method's result, less what depends on how often a holding was drawn (QAOA's shares of shots)."""
    out = []
    for m in methods:
        m = dict(m)
        if m["method"].startswith("QAOA"):
            m.pop("proposals"), m.pop("feasible_proposals"), m["work"].pop("shots", None)
        out.append(m)
    return out


def test_presets_are_the_recorders_and_the_notebooks_eight_cases(pa):
    spec = importlib.util.spec_from_file_location("record", DEMO / "tools" / "record.py")
    record = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(record)
    assert [(p["key"], p["name"], p["case"]) for p in RECORDED] == [
        (record.KEYS[name], name, case) for name, case in pa.CASES.items()]
    assert all(p["menu"] == pa.MENU and p["names"] == ["STDY", "GROW", "UTIL", "HEDG"] for p in RECORDED)


@needs_qiskit
@pytest.mark.parametrize("preset", RECORDED, ids=[p["key"] for p in RECORDED])
def test_recorded_run_matches_the_workloads_mathematics(pa, preset):
    """The training is the module's; the exact references and every method, graded from the run's own proposals, are
    what the module gives; and the archive holds only what the six circuits proposed."""
    run, case = preset["ideal"], preset["case"]
    training = pa.train(pa.MENU, **case)
    assert [(c["gamma"], c["beta"]) for c in training["circuits"]] == [(p["gamma"], p["beta"]) for p in run["per_circuit"]]
    again = pa.compare(Proposed(run["archive"]), pa.MENU, training, **case)
    assert again["exact"] == run["exact"] and again["archive"] == run["archive"]
    assert without_counts(again["methods"]) == without_counts(run["methods"])
    assert all(p["shots"] == preset["shots"] for p in run["per_circuit"])
    assert "counts" not in json.dumps(run)


@needs_node
@needs_qiskit
def test_page_model_trains_compares_and_grades_as_the_workload_does(pa):
    """model.js, which draws the page, runs a changed case in the browser and grades a run again under new rules,
    gives the recorded runs' training (angles and noise-free scores), and from their archives the same exact
    references and the same result for every method, the local searches' and random guessing's included, digit for
    digit: their random numbers and their arithmetic are the module's."""
    script = (
        f"import * as M from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
        f"const presets = {json.dumps(RECORDED)};\n"
        "console.log(JSON.stringify(presets.map((p) => {\n"
        "  const t = M.train(p.menu, p.case);\n"
        "  const proposed = new Map(p.ideal.archive.map((a) => [M.indexOf(a.holding.split('').map(Number)), new Set(a.circuits)]));\n"
        "  const g = M.grade(p.menu, p.case, t, proposed);\n"
        "  return { angles: t.circuits.map((c) => [c.gamma, c.beta]), ideal: t.circuits.map((c) => c.ideal),\n"
        "    budget: t.circuits.map((c) => c.budget_ideal), exact: g.exact, methods: g.methods, archive: g.archive };\n"
        "})));\n")
    done = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    for preset, got in zip(RECORDED, json.loads(done.stdout)):
        run = preset["ideal"]
        assert np.allclose(got["angles"], [(p["gamma"], p["beta"]) for p in run["per_circuit"]], rtol=0, atol=1e-9)
        assert np.allclose(got["ideal"], [p["ideal"] for p in run["per_circuit"]], rtol=0, atol=1e-9)
        assert np.allclose(got["budget"], [p["budget_ideal"] for p in run["per_circuit"]], rtol=0, atol=1e-9)
        assert got["exact"] == run["exact"] and got["archive"] == run["archive"]
        assert without_counts(got["methods"]) == without_counts(run["methods"])


@needs_node
@needs_qiskit
def test_page_model_grades_a_changed_rule_as_the_module_does(pa):
    """The notebook's capstone, on the page: a sector cap of 1 in place of none, graded from Base budget's recorded
    proposals with no new run, is what the module gives for the same proposals under the same rules."""
    base = next(p for p in RECORDED if p["key"] == "base")
    script = (
        f"import * as M from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
        f"const p = {json.dumps(base)};\n"
        "const o = p.ideal, proposed = new Map(o.archive.map((a) => [M.indexOf(a.holding.split('').map(Number)), new Set(a.circuits)]));\n"
        "const g = M.grade(p.menu, { sector_cap: 1 }, { strengths: o.strengths, circuits: o.per_circuit }, proposed);\n"
        "console.log(JSON.stringify(g));\n")
    done = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    training = pa.train(pa.MENU)
    want = pa.compare(Proposed(base["ideal"]["archive"]), pa.MENU, training, sector_cap=1)
    assert got["exact"] == want["exact"] and got["exact"]["feasible"] == 11
    assert [b["holding"] for b in got["exact"]["profit_best"]] == ["0130"]                    # notebook 3.9
    assert without_counts(got["methods"]) == without_counts(want["methods"])


@needs_node
def test_page_random_source_and_constants_are_the_modules(pa):
    import statistics

    script = (f"import * as M from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
              "const r = M.rng(47);\n"
              "console.log(JSON.stringify({ seq: Array.from({ length: 5 }, () => r()), z: M.Z, kappa: M.KAPPA,\n"
              "  uniform: M.uniform(200011).slice(0, 20), seeds: M.SEEDS, weights: M.WEIGHTS, cases: M.CASE,\n"
              "  menu: M.MENU, scenarios: M.SCENARIOS }));\n")
    done = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    got, rand, normal = json.loads(done.stdout), pa.rng(47), statistics.NormalDist()
    assert got["seq"] == [rand() for _ in range(5)] and got["uniform"] == pa.uniform(200011)[:20]
    assert (got["seeds"], got["weights"], got["menu"], got["scenarios"]) == (list(pa.SEEDS), list(pa.WEIGHTS), pa.MENU,
                                                                            pa.SCENARIOS)
    for alpha in (0.9, 0.95, 0.99):
        assert got["kappa"][str(alpha)] == pa.tail(alpha)
        assert got["z"][str(alpha)] == pytest.approx(normal.inv_cdf(alpha), abs=1e-12)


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
