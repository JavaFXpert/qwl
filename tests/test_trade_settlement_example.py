"""examples/19-trade-settlement: which trades settle together, by QAOA with an unbalanced penalty, after the course
notebook's section 1.2 (unit 1) and Montañez-Barrera et al. (arXiv:2211.13914). The numbers checked here are the
notebook's. Nothing contacts IBM."""

import importlib.util
import itertools
import json
import pathlib

import numpy as np
import pytest
import yaml

from qwl import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "19-trade-settlement.qwl.yaml"
DEFAULTS = yaml.safe_load(WORKLOAD.read_text())["inputs"]
ACCOUNTS, TRADES = DEFAULTS["accounts"]["default"], DEFAULTS["trades"]["default"]


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


needs_qiskit = pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture
def ts(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.trade_settlement

    return lib.trade_settlement


def notebook_settle(mask):
    """The notebook's settle_batch (section 1.2), copied: the closing ledger, the priority and whether it settles."""
    opening = np.array([[40., 0.], [10., 1.], [0., 1.]])
    trades = ((0, 1, 40., 1., 8.), (1, 2, 30., 1., 7.), (2, 0, 20., 1., 6.), (0, 2, 70., 1., 20.))
    closing, priority = opening.copy(), 0.
    for chosen, (buyer, seller, cash, units, value) in zip(mask, trades):
        if chosen:
            closing[buyer] += [-cash, units]
            closing[seller] += [cash, -units]
            priority += value
    return closing, priority, bool((closing >= -1e-10).all())


class Drawn:
    """A stand-in for the sampler's BitArray: the batches drawn at each strength, by row in batches()."""

    def __init__(self, n, draws):
        self.n, self.draws, self.shape = n, draws, (len(draws),)

    def get_bitstrings(self, k):
        return [format(int(i), f"0{self.n}b") for i in self.draws[k]]


@needs_qiskit
def test_the_ledger_is_the_notebooks_and_four_batches_settle(ts):
    opening, moves, priorities = ts.model(ACCOUNTS, TRADES)
    x = ts.batches(4)
    closing = ts.closing(opening, moves, x)
    ok = ts.feasible(opening, moves, x)
    for k, row in enumerate(x):
        mask = [int(row[i]) for i in range(4)]
        want = notebook_settle(mask)
        assert np.allclose(closing[k], want[0]) and x[k] @ priorities == want[1] and ok[k] == want[2]
    assert sorted(ts._bits(r) for r in x[ok]) == ["0000", "1000", "1100", "1110"]       # the notebook's four
    assert np.allclose(closing.sum(axis=1), opening.sum(axis=0))       # settlement moves cash and shares, makes none
    mask, span = ts.binding(opening, moves)
    # every cash balance can be overdrawn, and the shares of A (T3 without T1) and C (T2 and T4); B's cannot: B starts
    # with one share and only T1 takes one
    assert mask.tolist() == [[True, True], [True, False], [True, True]]
    assert span[0].tolist() == [130, 3] and span[2].tolist() == [120, 3]        # A's cash from -$70 to $60


@needs_qiskit
@pytest.mark.parametrize("accounts, trades, said", [
    ([[40, 0]], TRADES, "accounts is a list of 2 to 4"),
    (ACCOUNTS, TRADES[:2], "trades is a list of 3 to 8"),
    ([[40, 0], [10, -1], [0, 1]], TRADES, "account 1: [cash, shares], two numbers of at least 0"),
    (ACCOUNTS, [[0, 0, 40, 1, 8]] + TRADES[1:], "trade 0: the buyer and the seller are different accounts"),
    (ACCOUNTS, [[0, 3, 40, 1, 8]] + TRADES[1:], "trade 0: the seller is an account number from 0 to 2"),
    (ACCOUNTS, [[0, 1, 0, 0, 8]] + TRADES[1:], "trade 0: cash and shares are at least 0, and not both 0"),
    (ACCOUNTS, [[0, 1, 40, 1, 0]] + TRADES[1:], "trade 0: a priority is above 0"),
    (ACCOUNTS, [[0, True, 40, 1, 8]] + TRADES[1:], "trade 0: the seller is an account number"),
])
def test_a_ledger_the_model_cannot_take_is_refused_with_its_reason(ts, accounts, trades, said):
    with pytest.raises(ValueError, match=said.replace("[", r"\[").replace("]", r"\]")):
        ts.model(accounts, trades)


@needs_qiskit
def test_the_score_is_the_penalised_priority_and_its_ising_form_on_every_batch(ts):
    """x^T q x + offset is -priority/total + strength * sum(-z + 2 z^2) over the balances some batch can overdraw;
    the Ising operator gives the same on every batch. On random ledgers as on the notebook's."""
    rng = np.random.default_rng(4)
    ledgers = [(ACCOUNTS, TRADES)]
    for n in (3, 5, 8):
        a = int(rng.integers(2, 5))
        accounts = [[int(rng.integers(0, 100)), int(rng.integers(0, 3))] for _ in range(a)]
        trades = [[*map(int, rng.choice(a, 2, replace=False)), int(rng.integers(1, 100)), 1, int(rng.integers(1, 20))]
                  for _ in range(n)]
        ledgers.append((accounts, trades))
    for accounts, trades in ledgers:
        opening, moves, priorities = ts.model(accounts, trades)
        x = ts.batches(len(trades))
        closing = ts.closing(opening, moves, x)
        mask, span = ts.binding(opening, moves)
        assert ((closing.min(axis=0) < -1e-9) == mask).all()          # binding: some batch overdraws it
        assert np.allclose(closing.max(axis=0) - closing.min(axis=0), span)
        for strength in ts.STRENGTHS:
            z = closing[:, mask] / span[mask]
            want = -(x @ priorities) / priorities.sum() + strength * (-z + 2 * z * z).sum(axis=1)
            q, offset = ts.qubo(opening, moves, priorities, strength)
            assert np.allclose(ts.score(q, offset, x), want, atol=1e-12)
            fields, couplings, c = ts.ising(q, offset)
            spins = 1 - 2 * x
            ising = spins @ fields + c + sum(j * spins[:, a] * spins[:, b] for j, (a, b) in zip(couplings, ts.pairs(len(trades))))
            assert np.allclose(ising, want, atol=1e-12)


@needs_qiskit
def test_the_penalty_discourages_an_overdraft_and_does_not_forbid_it(ts):
    """At the weakest strength the lowest score is 1111, which leaves A short of cash; from strength 1 it is the
    notebook's best batch, 1110. The paper's penalty summed over every balance would rank every batch alike:
    settlement conserves the totals, so its linear term is the same for every batch."""
    opening, moves, priorities = ts.model(ACCOUNTS, TRADES)
    x = ts.batches(4)
    lowest = []
    for strength in ts.STRENGTHS:
        q, offset = ts.qubo(opening, moves, priorities, strength)
        lowest.append(ts._bits(x[np.argmin(ts.score(q, offset, x))]))
    assert lowest == ["1111", "0011", "1110", "1110", "1110"]
    every = ts.closing(opening, moves, x).sum(axis=1)                 # the linear term over every balance
    assert np.allclose(every, every[0])


@needs_qiskit
def test_the_circuit_gives_the_distribution_training_uses_and_is_the_same_for_every_ledger(ts):
    from qiskit.quantum_info import Statevector

    opening, moves, priorities = ts.model(ACCOUNTS, TRADES)
    q, offset = ts.qubo(opening, moves, priorities, 1.0)
    fields, couplings, _ = ts.ising(q, offset)
    kappa = max(np.abs(fields).max(), np.abs(couplings).max())
    circuit = ts.qaoa(4, layers=2)
    assert circuit.num_parameters == 2 * (4 + 6) + 2 and circuit.count_ops()["rzz"] == 12
    bound = {}
    for name, values in ts.values(fields, couplings, kappa, (1.7, 2.3), 2).items():
        vector = sorted((p for p in circuit.parameters if p.vector.name == name), key=lambda p: p.index)
        bound.update(zip(vector, values))
    expected = ts.probabilities(ts.score(q, offset, ts.batches(4)), kappa, (1.7, 2.3), 2)
    assert np.allclose(Statevector(circuit.assign_parameters(bound)).probabilities(), expected, atol=1e-10)


@needs_qiskit
def test_training_makes_settling_batches_likelier_than_chance(ts):
    training = ts.train(ACCOUNTS, TRADES)
    assert training["strengths"] == list(ts.STRENGTHS) and len(training["cost0"]) == len(ts.STRENGTHS)
    for ideal_score, uniform, minimum in zip(training["ideal"], training["uniform"], training["minimum"]):
        assert minimum <= ideal_score < uniform
    assert all(p > 0.25 for p in training["ideal_feasible"][1:])      # 4 batches in 16 settle by chance
    assert training["ideal_feasible"][0] < 0.25                        # the weakest penalty favours 1111


@needs_qiskit
def test_with_every_batch_proposed_the_choice_is_the_exact_best_and_the_ledger_decides(ts):
    training = ts.train(ACCOUNTS, TRADES)
    every = Drawn(4, [list(range(16))] * len(ts.STRENGTHS))
    out = ts.choose(every, ACCOUNTS, TRADES, training)
    assert out["choice"] == out["exact_best"] and out["choice"]["bits"] == "1110" and out["choice"]["priority"] == 21
    assert out["choice"]["closing"] == [[20, 0], [20, 1], [10, 1]] and out["found_best"] and out["gap"] == 0
    assert out["feasible_share"] == out["feasible_by_chance"] == 0.25 and out["batches"] == {"all": 16, "feasible": 4,
                                                                                            "proposed": 16}
    t4 = next(b for b in out["archive"] if b["bits"] == "0001")        # T4 alone leaves A at -$30
    assert not t4["feasible"] and t4["closing"][0] == [-30, 1] and t4["short"] == [[0, "cash"]]
    assert next(b for b in out["archive"] if b["bits"] == "1111")["priority"] == 41
    only = ts.choose(Drawn(4, [[15, 8]] * 5), ACCOUNTS, TRADES, training)   # 1111 and 0001: neither settles
    assert only["choice"] is None and only["found_best"] is False and only["gap"] is None
    with pytest.raises(ValueError, match="expected samples for 5 strengths"):
        ts.choose(Drawn(4, [[0]] * 4), ACCOUNTS, TRADES, training)


@ideal
def test_the_workload_chooses_the_notebooks_batch_on_the_ideal_simulator(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "--json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["choice"]["bits"] == "1110" and out["found_best"] and out["gap"] == 0
    assert out["feasible_share"] > out["feasible_by_chance"] == 0.25 and out["beats_guessing"] > 0.5
    assert len(out["per_strength"]) == 5 and "counts" not in json.dumps(out)
    expected = json.loads(next(tmp_path.glob(".qwl/trade-settlement/runs/*/expect.json")).read_text())
    assert [e["status"] for e in expected] == ["passed"]


@ideal
def test_a_ledger_the_model_refuses_stops_the_run_before_the_quantum_task(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    bad = [[0, 0, 40, 1, 8]] + TRADES[1:]
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", f"trades={json.dumps(bad)}"]) != 0
    assert "the buyer and the seller are different accounts" in capfd.readouterr().err
    events = next(tmp_path.glob(".qwl/trade-settlement/runs/*/events.jsonl")).read_text()
    assert '"task": "train"' in events and '"task": "propose"' not in events


def test_every_batch_of_the_notebook_is_checked_as_the_notebook_checks_it():
    """The notebook's table of feasible batches (section 1.2), from its own function."""
    found = ["".join(map(str, m)) for m in itertools.product([0, 1], repeat=4) if notebook_settle(m)[2]]
    assert found == ["0000", "1000", "1100", "1110"]
