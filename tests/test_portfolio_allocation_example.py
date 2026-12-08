"""examples/20-portfolio-allocation: holdings of 0 to 3 units under a budget, business rules, fees and a risk limit;
QAOA's proposals compared with two local searches and random guessing against the exact best, after the course
notebook "Portfolio Allocation and Rebalancing" (unit 3). The numbers checked here are the notebook's. Nothing
contacts IBM."""

import importlib.util
import json
import pathlib

import numpy as np
import pytest
import yaml

from qwl import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "20-portfolio-allocation.qwl.yaml"
DEFAULTS = yaml.safe_load(WORKLOAD.read_text())["inputs"]
MENU = DEFAULTS["menu"]["default"]
SIGMA = [[19, 26, 6, -11], [26, 93, 14, -30], [6, 14, 14, -1], [-11, -30, -1, 26]]      # the notebook's, in $^2


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


needs_qiskit = pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture
def pa(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.portfolio_allocation

    return lib.portfolio_allocation


class Drawn:
    """A stand-in for the sampler's BitArray: the holdings drawn by each circuit, by index."""

    def __init__(self, draws):
        self.draws, self.shape = draws, (len(draws),)

    def get_bitstrings(self, c):
        return [format(int(i), "08b") for i in self.draws[c]]


def table(pa, **case):
    mu, sigma = pa.model(MENU)
    r = pa.rules(**case)
    return [pa.record(pa.counts(i), mu, sigma, r) for i in range(pa.HOLDINGS)]


@needs_qiskit
def test_the_menu_gives_the_notebooks_model_scales_and_defaults(pa):
    mu, sigma = pa.model(MENU)
    assert mu == [5, 8, 4, 2] and sigma == SIGMA                                           # notebook 3.1
    assert pa.scales(mu, sigma) == (57, 2952)                                              # notebook 3.3
    assert pa.MENU == MENU and pa.SCENARIOS == DEFAULTS["scenarios"]["default"]
    selection = yaml.safe_load((EX / "16-portfolio-selection.qwl.yaml").read_text())["inputs"]["menu"]["default"]
    assert MENU == [selection[i] for i in (0, 1, 3, 4)]       # unit 2's STDY, GROW, UTIL and HEDG


@needs_qiskit
def test_the_encoding_is_two_bits_an_asset_and_31_holdings_meet_the_budget(pa):
    """Notebook 3.2: (2,1,1,0) is the logical bits 01 10 10 00, and Qiskit prints it 00010110; 31 of 256 invest
    exactly four units, in the four patterns 3+1, 2+2, 2+1+1 and 1+1+1+1."""
    assert pa.counts(int("00010110", 2)) == (2, 1, 1, 0) and pa.index_of((2, 1, 1, 0)) == 0b00010110
    assert all(pa.index_of(pa.counts(i)) == i for i in range(256))
    on_budget = [pa.counts(i) for i in range(256) if sum(pa.counts(i)) == 4]
    patterns = {}
    for k in on_budget:
        key = tuple(sorted((c for c in k if c), reverse=True))
        patterns[key] = patterns.get(key, 0) + 1
    assert len(on_budget) == 31 and patterns == {(3, 1): 12, (2, 2): 6, (2, 1, 1): 12, (1, 1, 1, 1): 1}
    assert pa.holding((2, 1, 0, 1)) == "2101"


@needs_qiskit
@pytest.mark.parametrize("menu, case, said", [
    (MENU[:3], {}, "4 rows, not 3"),
    (MENU[:3] + [[1, 2, 3]], {}, "menu row 3: four numbers"),
    (MENU[:3] + [[-1, 0, 0, 1]], {}, "a profit is at least 0"),
    (MENU[:3] + [[1, 0, 0, -2]], {}, "own risk is at least 0"),
    ([[0, 1, 1, 1]] * 4, {}, "at least one asset has a profit above 0"),
    (MENU, {"sector_cap": 7}, "sector_cap is a whole number from 0 to 6"),
    (MENU, {"held_cap": 2.5}, "held_cap is a whole number from 0 to 4"),
    (MENU, {"fee_rate": 0.01}, "fees are charged only when rebalancing"),
    (MENU, {"rebalance": True, "fixed_fee": -1}, "fixed_fee is a number of at least 0"),
    (MENU, {"risk_model": "historical"}, "risk_model is gaussian or scenario"),
    (MENU, {"confidence": 1}, "confidence is a number between 0 and 1"),
    (MENU, {"limit_risk": "yes"}, "limit_risk is true or false"),
    (MENU, {"scenarios": [[0.5, 1, 2, 3, 4]]}, "probabilities add up to 1"),
    (MENU, {"scenarios": [[1.0, 1, 2, 3]]}, "scenario 0: five numbers"),
])
def test_a_case_the_module_cannot_take_is_refused_with_its_reason(pa, menu, case, said):
    with pytest.raises(ValueError, match=said):
        pa.train(menu, **case)


@needs_qiskit
def test_the_eight_cases_have_the_notebooks_exact_references(pa):
    """Notebook 3.7's table of cases (feasible holdings out of 256) and its exact answer keys: Base budget's minimum
    score is (2,1,0,1), 0.3576, and its maximum profit (1,3,0,0), $29 with a CVaR of about $36.62; every case with
    fees picks no trade; the stress case's best is (1,0,2,1)."""
    want = {"Base budget": (31, ["2101"], ["1300"]), "Sector cap": (20, ["1111"], ["0220"]),
            "Gaussian risk": (11, ["2101"], ["2101"]), "Rebalance free": (11, ["2101"], ["2101"]),
            "Rebalance fees": (4, ["1111"], ["1111"]), "Fees + sector": (4, ["1111"], ["1111"]),
            "Stress guardrail": (6, ["1021"], ["1021"]), "High fees": (1, ["1111"], ["1111"])}
    for name, case in pa.CASES.items():
        rows = table(pa, **case)
        by_score, by_profit = pa.select(rows), pa.select(rows, "net_profit", maximize=True)
        got = (sum(r["feasible"] for r in rows), [pa.holding(r["counts"]) for r in by_score],
               [pa.holding(r["counts"]) for r in by_profit])
        assert got == want[name], name
    base = table(pa)
    assert pa.select(base)[0]["score"] == pytest.approx(0.3576, abs=5e-5)
    top = pa.select(base, "net_profit", maximize=True)[0]
    assert (top["net_profit"], round(top["cvar"], 2)) == (29, 36.62)
    assert pa.select(base)[0]["cvar"] == pytest.approx(8.80, abs=5e-3)
    equal = table(pa)[pa.index_of((1, 1, 1, 1))]
    assert equal["score"] == pytest.approx(0.3604, abs=5e-5) and equal["variance"] == 160      # notebook 3.3


@needs_qiskit
def test_the_rebalancing_ledger_and_its_identities(pa):
    """Notebook 3.5: moving to (2,1,1,0) at 1% and $1 costs $4, leaves $21 cash and nets $18, against no trade's $19;
    at a 50-cent fixed fee both reach $444 of expected wealth, with variances 339 and 160. On every holding of every
    case, holdings + cash + fees is the starting wealth."""
    mu, sigma = pa.model(MENU)
    r = pa.rules(**pa.CASES["Rebalance fees"])
    move = pa.record((2, 1, 1, 0), mu, sigma, r)
    assert (move["fees"], move["cash"], move["mean"], move["net_profit"]) == (4, 21, 22, 18)
    assert 400 + move["mean"] + move["cash"] == 443                                     # not 439: the fee once
    assert [r["fees"][0][c] for c in range(4)] == [2, 0, 2, 3]
    half = pa.rules(rebalance=True, fee_rate=0.01, fixed_fee=0.5)
    a, b = pa.record((1, 1, 1, 1), mu, sigma, half), pa.record((2, 1, 1, 0), mu, sigma, half)
    assert 400 + a["mean"] + a["cash"] == 400 + b["mean"] + b["cash"] == 444
    assert (b["fees"], b["cash"], a["variance"], b["variance"]) == (3, 22, 160, 339)
    for case in pa.CASES.values():
        r = pa.rules(**case)
        for i in range(256):
            row = pa.record(pa.counts(i), mu, sigma, r)
            assert abs(pa.UNIT * sum(row["counts"]) + row["cash"] + row["fees"] - r["wealth"]) < 1e-10


@needs_qiskit
def test_two_risk_models_of_the_same_holding(pa):
    """Notebook 3.6: for no trade, the stress scenarios imply $12.10 of profit and a worst 5% loss of $44 (the
    Broad shock alone), against $7.09 for the Gaussian model; the baseline score does not change with the model.
    A fractional tail boundary: losses 0, 10 and 20 at 80, 15 and 5% have a 90% CVaR of $15; two distributions of
    the same mean and variance have 90% CVaRs of $1 and $2."""
    mu, sigma = pa.model(MENU)
    stress = pa.record((1, 1, 1, 1), mu, sigma, pa.rules(**pa.CASES["Stress guardrail"]))
    gauss = pa.record((1, 1, 1, 1), mu, sigma, pa.rules(**{**pa.CASES["Stress guardrail"], "risk_model": "gaussian"}))
    assert stress["scenario_mean"] == pytest.approx(12.10) and stress["cvar"] == pytest.approx(44)
    assert gauss["cvar"] == pytest.approx(7.09, abs=5e-3) and stress["score"] == gauss["score"]
    assert "risk" in stress["broken"] and gauss["feasible"]                               # at a $30 limit
    assert pa.scenario_cvar([0, 10, 20], [0.8, 0.15, 0.05], 0.9) == pytest.approx(15)
    assert pa.scenario_cvar([-1, 1], [0.5, 0.5], 0.9) == pytest.approx(1)
    assert pa.scenario_cvar([-2, 0, 2], [0.125, 0.75, 0.125], 0.9) == pytest.approx(2)
    assert [round(pa.tail(a), 4) for a in (0.90, 0.95, 0.99)] == [1.7550, 2.0627, 2.6652]


@needs_qiskit
def test_a_tighter_sector_cap_removes_choices_and_adds_none(pa):
    """Notebook 3.9, the capstone: a sector cap of 1 in place of 2 leaves 11 holdings of 20; the best profit falls
    from $24, (0,2,2,0), to $20, (0,1,3,0), and the minimum score rises from 0.3604336043 to 0.3703911710."""
    two, one = table(pa, sector_cap=2), table(pa, sector_cap=1)
    assert (sum(r["feasible"] for r in two), sum(r["feasible"] for r in one)) == (20, 11)
    assert [pa.holding(r["counts"]) for r in pa.select(one, "net_profit", maximize=True)] == ["0130"]
    assert pa.select(two)[0]["score"] == pytest.approx(0.3604336043, abs=1e-10)
    assert pa.select(one)[0]["score"] == pytest.approx(0.3703911710, abs=1e-10)


@needs_qiskit
def test_the_penalty_and_the_ising_form_reproduce_the_score_on_every_holding(pa):
    """Notebook 3.3 and 3.5: the sufficient penalty is 2 without fees or at 1% and $1 (width 1.2105), and 3 at 10%
    and $5 (width 2.7544); at it every global minimum meets the budget. Without fees, at 0.01 none does ((2,1,1,1) at
    w = 0.5; the notebook's table covers this case only: with fees, no trade can be the weak penalty's minimum too).
    The fields and couplings give back the score exactly."""
    mu, sigma = pa.model(MENU)
    for case, strength, width in (({}, 2, 1), (pa.CASES["Rebalance fees"], 2, 1.2105), (pa.CASES["High fees"], 3, 2.7544)):
        r = pa.rules(**case)
        assert pa.penalties(mu, sigma, r)[1:] == (strength, pytest.approx(width, abs=5e-5))
        for weight in pa.WEIGHTS:
            for lam in (pa.WEAK, strength):
                s = pa.scores(mu, sigma, r, weight, lam)
                fields, couplings, offset = pa.ising(s)
                z = 1 - 2 * ((np.arange(256)[:, None] >> np.arange(8)) & 1)
                back = offset + z @ np.array(fields) + sum(c * z[:, i] * z[:, j]
                                                           for c, (i, j) in zip(couplings, pa.pairs()))
                assert np.allclose(back, s, atol=1e-12)
                lowest = [pa.counts(i) for i in range(256) if s[i] <= min(s) + 1e-12]
                if lam == strength:
                    assert all(sum(k) == 4 for k in lowest)
                elif not case:
                    assert not any(sum(k) == 4 for k in lowest)
    s = pa.scores(mu, sigma, pa.rules(), 0.5, pa.WEAK)
    assert pa.counts(int(np.argmin(s))) == (2, 1, 1, 1)


@needs_qiskit
def test_the_circuit_gives_the_distribution_training_uses_and_is_the_same_for_every_case(pa):
    from qiskit.quantum_info import Statevector

    mu, sigma = pa.model(MENU)
    s = pa.scores(mu, sigma, pa.rules(**pa.CASES["High fees"]), 0.5, 3.0)
    fields, couplings, _ = pa.ising(s)
    kappa = pa.divisor(fields, couplings)
    circuit = pa.qaoa()
    assert circuit.num_qubits == 8 and circuit.count_ops()["rzz"] == 28 and circuit.num_parameters == 8 + 28 + 1
    bound = {}
    for name, values in pa.values(fields, couplings, kappa, 0.7, -0.4).items():
        vector = sorted((p for p in circuit.parameters if p.vector.name == name), key=lambda p: p.index)
        bound.update(zip(vector, values))
    expected = pa.probabilities(s, kappa, 0.7, -0.4)
    assert np.allclose(Statevector(circuit.assign_parameters(bound)).probabilities(), expected, atol=1e-10)


@needs_qiskit
def test_training_is_deterministic_beats_random_and_keeps_the_first_of_tied_cells(pa):
    """The mixer has a period of pi in beta and the grid's two ends are that far apart: the first in grid order is
    kept. With the sufficient penalty the circuit puts about 30% of its weight on the budget, against 31 in 256."""
    training = pa.train(MENU)
    assert pa.train(MENU) == training
    assert [(c["penalty"], c["weight"]) for c in training["circuits"]] == [
        ("weak", 0), ("weak", 0.5), ("weak", 1), ("sufficient", 0), ("sufficient", 0.5), ("sufficient", 1)]
    assert len(training["cost0"]) == len(training["mix"]) == 6 and all(len(row) == 36 for row in training["cost0"])
    for c in training["circuits"]:
        assert c["minimum"] <= c["ideal"] < c["uniform"] and -np.pi / 2 <= c["beta"] < np.pi / 2
        if c["penalty"] == "sufficient":
            assert c["budget_ideal"] > 0.28
    assert pa._level(0.1 + 0.2) == pa._level(0.3)


@needs_qiskit
def test_the_random_source_and_the_local_search_keep_their_rules(pa):
    rand = pa.rng(1)
    assert [rand() * 2147483647 for _ in range(3)] == pytest.approx([16807, 282475249, 1622650073])   # Park-Miller
    mu, sigma = pa.model(MENU)
    r = pa.rules()
    for seed in pa.SEEDS:
        archive, events = pa.local_search(mu, sigma, r, seed)
        assert len(events) <= 80 and set(events) == set(archive)
        assert all(sum(k) == 4 for k in events)                    # a transfer keeps the budget
        assert pa.local_search(mu, sigma, r, seed) == (archive, events)
    assert all(sum(k) == 4 and max(k) <= 3 for k in pa.transfers((3, 1, 0, 0)))
    assert pa.transfers((3, 1, 0, 0)) == sorted(pa.transfers((3, 1, 0, 0)))


@needs_qiskit
def test_with_every_holding_proposed_each_qaoa_pool_finds_both_exact_references(pa):
    training = pa.train(MENU, **pa.CASES["High fees"])
    every = Drawn([list(range(256))] * 6)
    out = pa.compare(every, MENU, training, **pa.CASES["High fees"])
    assert out["exact"]["feasible"] == 1 and [h["holding"] for h in out["exact"]["profit_best"]] == ["1111"]
    qaoa = [m for m in out["methods"] if m["method"].startswith("QAOA")]
    assert all(m["score_gap"] == 0 and m["profit_gap"] == 0 and m["distinct"] == 256 for m in qaoa)
    assert out["budget_share"] == out["budget_by_chance"] == 31 / 256 and out["strengths"]["sufficient"] == 3
    assert len(out["methods"]) == 2 + 3 * 3 and len(out["archive"]) == 256
    assert {m["method"] for m in out["methods"]} == {"QAOA weak", "QAOA sufficient", "Local 80", "Local grid 237",
                                                     "Uniform 3072"}
    with pytest.raises(ValueError, match="the training was for other fees"):
        pa.compare(every, MENU, training)


@needs_qiskit
def test_a_method_that_finds_nothing_feasible_has_no_gap_not_a_zero_one(pa):
    training = pa.train(MENU)
    out = pa.compare(Drawn([[0] * 8] * 6), MENU, training)               # every shot the empty holding
    qaoa = out["methods"][0]
    assert not qaoa["found"] and qaoa["score_gap"] is None and qaoa["profit_gap"] is None
    assert out["per_circuit"][0]["broken"]["budget"] == 8 and out["budget_share"] == 0


@ideal
def test_the_workload_on_the_ideal_simulator_meets_its_expectations_and_returns_no_histogram(tmp_path, capsys,
                                                                                          monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "--json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["exact"]["feasible"] == 31 and [h["holding"] for h in out["exact"]["score_best"]] == ["2101"]
    assert len(out["per_circuit"]) == 6 and all(p["shots"] == 1024 for p in out["per_circuit"])
    assert all(set(a["circuits"]) <= set(range(6)) for a in out["archive"])
    assert "counts" not in json.dumps(out)
    for m in out["methods"]:
        assert m["found"] and m["score_gap"] == 0
    expected = json.loads(next(tmp_path.glob(".qwl/portfolio-allocation/runs/*/expect.json")).read_text())
    assert [e["status"] for e in expected] == ["passed", "passed"]


@ideal
def test_a_case_the_module_refuses_stops_the_run_before_the_quantum_task(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", "sector_cap=9"]) != 0
    assert "sector_cap is a whole number from 0 to 6" in capfd.readouterr().err
    events = next(tmp_path.glob(".qwl/portfolio-allocation/runs/*/events.jsonl")).read_text()
    assert '"task": "train"' in events and '"task": "propose"' not in events
