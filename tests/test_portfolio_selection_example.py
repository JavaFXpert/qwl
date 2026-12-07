"""examples/16-portfolio-selection: QAMOO portfolio selection under a CVaR limit, after the course notebook and
Ruiz, Ghosh and Woerner (arXiv:2609.13790v2). The numbers checked here are the notebook's. Nothing contacts IBM."""

import importlib.util
import json
import pathlib

import numpy as np
import pytest
import yaml

from qwl import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "16-portfolio-selection.qwl.yaml"
MENU = yaml.safe_load(WORKLOAD.read_text())["inputs"]["menu"]["default"]


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


needs_qiskit = pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture
def ps(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.portfolio_selection

    return lib.portfolio_selection


class Every:
    """A stand-in for the sampler's BitArray in which every weight proposed every portfolio once."""

    def __init__(self, assets, weights=9):
        self.assets, self.shape = assets, (weights,)

    def get_bitstrings(self, w):
        return [format(k, f"0{self.assets}b") for k in range(2 ** self.assets)]


@needs_qiskit
def test_the_menu_gives_the_notebooks_model_and_its_scales(ps):
    mu, sigma = ps.model(10, MENU)
    grow, hedg = 1, 4
    assert (sigma[grow, grow], sigma[hedg, hedg], sigma[grow, hedg]) == (93, 26, -30)       # notebook 2.3
    assert mu.sum() == 59.5 and np.abs(sigma).sum() == 2622.75                             # notebook 2.7
    assert np.linalg.eigvalsh(sigma).min() >= -1e-9


@needs_qiskit
@pytest.mark.parametrize("assets,menu,said", [
    (3, MENU, "3 rows, not 10"),
    (10, MENU[:9] + [[1, 2, 3]], "row 9: four numbers"),
    (10, MENU[:9] + [[-1, 0, 0, 1]], "a profit is at least 0"),
    (10, MENU[:9] + [[1, 0, 0, -2]], "own risk is at least 0"),
    (10, MENU[:9] + [[1, 0, float("nan"), 1]], "row 9: four numbers"),
    (10, MENU[:9] + [[1, True, 0, 1]], "row 9: four numbers"),
    (2, [[0, 1, 1, 1], [0, 2, 2, 2]], "at least one asset has a profit above 0"),
    (13, [[1, 0, 0, 1]] * 13, "from 2 to 12"),
    (10, "ten assets", "one row per asset"),
])
def test_a_menu_the_model_cannot_take_is_refused_with_its_reason(ps, assets, menu, said):
    with pytest.raises(ValueError, match=said):
        ps.model(assets, menu)


@needs_qiskit
def test_the_ising_operator_is_the_score_on_every_portfolio(ps):
    mu, sigma = ps.model(10, MENU)
    x = ps.portfolios(10)
    z = 1 - 2 * x                                                       # Z is +1 on bit 0
    for weight in (0, 0.25, 0.5, 0.75, 1):
        fields, couplings, offset = ps.ising(mu, sigma, weight)
        energy = offset + z @ fields + sum(c * z[:, i] * z[:, j] for c, (i, j) in zip(couplings, ps.pairs(10)))
        assert np.allclose(energy, ps.score(mu, sigma, weight, x))


@needs_qiskit
def test_the_circuit_gives_the_distribution_training_uses_and_is_the_same_for_every_menu(ps):
    from qiskit.quantum_info import Statevector

    mu, sigma = ps.model(6, MENU[:6])
    fields, couplings, _ = ps.ising(mu, sigma, 0.375)
    kappa = max(np.abs(fields).max(), np.abs(couplings).max())
    circuit = ps.qaoa(6, layers=2)
    assert circuit.num_parameters == 2 * (6 + 15) + 2 and circuit.count_ops()["rzz"] == 30
    bound = {}
    for name, values in ps.values(fields, couplings, kappa, (1.7, 2.3), 2).items():
        vector = sorted((p for p in circuit.parameters if p.vector.name == name), key=lambda p: p.index)
        bound.update(zip(vector, values))
    expected = ps.probabilities(ps.score(mu, sigma, 0.375, ps.portfolios(6)), kappa, (1.7, 2.3), 2)
    assert np.allclose(Statevector(circuit.assign_parameters(bound)).probabilities(), expected, atol=1e-10)
    def shape(qc):                                 # the menu is not an argument of qaoa(): it reaches only values
        return [(i.operation.name, [qc.find_bit(q).index for q in i.qubits], [str(p) for p in i.operation.params])
                for i in qc.data]

    assert shape(ps.qaoa(6, layers=2)) == shape(circuit)


@needs_qiskit
def test_the_tail_multiplier_is_the_papers(ps):
    assert [round(ps.tail(a), 4) for a in (0.90, 0.95, 0.99)] == [1.7550, 2.0627, 2.6652]     # paper, after Eq. 22
    for bad in (0, 1, 1.5, True, "0.95"):
        with pytest.raises(ValueError, match="between 0 and 1"):
            ps.tail(bad)


@needs_qiskit
def test_with_every_portfolio_proposed_the_choice_is_the_notebooks_exact_best(ps):
    """Theorem II.1: with the whole front, the best portfolio under the rule is found. The notebook's exact bests
    under a $10 CVaR limit are $47, $37 and $29 at 90%, 95% and 99% (its section 2.14), and its weighted-sum
    winners at five weights are those of its section 2.7."""
    training = ps.train(10, MENU)
    for confidence, best in ((0.90, 47), (0.95, 37), (0.99, 29)):
        found = ps.choose(Every(10), 10, MENU, training, confidence, 10)
        assert found["choice"] == found["exact_best"] and found["choice"]["profit"] == best and found["gap"] == 0
        assert found["front_coverage"] == pytest.approx(1) and len(found["front"]) == len(found["exact_front"]) == 54
    winners = {p["weight"]: p["weighted_sum"] for p in found["per_weight"]}
    assert [winners[w] for w in (0, 0.25, 0.5, 0.75, 1)] == [
        "0000000000", "1001101101", "1001101111", "1111111111", "1111111111"]
    at_95 = ps.choose(Every(10), 10, MENU, training, 0.95, 10)["choice"]
    assert at_95["bits"] == "1101101101" and at_95["cvar"] == pytest.approx(8.321, abs=1e-3)   # asset 0 first
    at_zero = ps.choose(Every(10), 10, MENU, training, 0.95, 0)          # a profitable portfolio's CVaR can be < 0
    assert at_zero["choice"]["cvar"] <= 0 and at_zero["choice"]["profit"] > 0 and at_zero["gap"] == 0
    nothing = ps.choose(Every(10), 10, MENU, training, 0.95, -100)        # cash's CVaR is 0: nothing passes
    assert nothing["choice"] is None and nothing["exact_best"] is None and nothing["gap"] is None


@needs_qiskit
def test_training_lowers_the_average_score_at_every_weight(ps):
    training = ps.train(10, MENU)
    assert len(training["weights"]) == 9 and len(training["cost0"]) == len(training["mix"]) == 9
    assert all(len(row) == 10 + 45 for row in training["cost0"] + training["cost1"])
    assert all(m <= i < u for m, i, u in zip(training["minimum"], training["ideal"], training["uniform"]))
    assert ps.train(10, MENU) == training                                   # deterministic


@needs_qiskit
def test_the_hypervolume_of_a_front(ps):
    # one portfolio at (1 - 0.5, 0.25) on scales (1, 1): (1.05 - 0.5) * (1.05 - 0.25)
    assert ps.hypervolume([0.5], [0.25], 1, 1) == pytest.approx(0.55 * 0.8)
    # two portfolios: the second adds the strip it dominates beyond the first
    assert ps.hypervolume([0.5, 1.0], [0.25, 1.0], 1, 1) == pytest.approx(0.55 * 0.8 + 0.5 * 0.05)


@ideal
def test_the_workload_chooses_the_exact_best_on_the_ideal_simulator_and_returns_no_histogram(tmp_path, capsys,
                                                                                            monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "--json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["choice"] == out["exact_best"] and out["choice"]["profit"] == 37 and out["gap"] == 0
    assert out["beats_guessing"] > 0.5 and out["front_coverage"] > 0.9
    assert len(out["per_weight"]) == 9 and all(set(p["weights"]) <= set(range(9)) for p in out["archive"])
    assert "counts" not in json.dumps(out)
    expected = json.loads(next(tmp_path.glob(".qwl/portfolio-selection/runs/*/expect.json")).read_text())
    assert [e["status"] for e in expected] == ["passed", "passed"]


@ideal
def test_a_menu_the_model_refuses_stops_the_run_before_the_quantum_task(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    bad = MENU[:9] + [[-3, 0, 0, 1]]
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", f"menu={json.dumps(bad)}"]) != 0
    assert "a profit is at least 0" in capfd.readouterr().err
    events = next(tmp_path.glob(".qwl/portfolio-selection/runs/*/events.jsonl")).read_text()
    assert '"task": "train"' in events and '"task": "propose"' not in events


@needs_qiskit
def test_training_breaks_exact_ties_by_grid_order(ps):
    """At depth 2 the slope dbeta has a period of 2 pi, and the grid spans 3 pi, so some cells tie exactly. The first
    in grid order is kept, in the module as in the demo page's copy, whatever the last digit of the arithmetic."""
    training = ps.train(10, MENU)
    assert training["slopes"][0][1] < 2 * np.pi and training["slopes"][-1][1] < 2 * np.pi
    assert ps._level(0.1 + 0.2) == ps._level(0.3)
