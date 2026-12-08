"""examples/17-amplitude-estimation: an average payoff by amplitude estimation, after the course notebook's sections
1.3 and 1.4 and Suzuki et al. (arXiv:1904.10246). The numbers checked here are the notebook's, and the notebook's own
functions, copied below, are the reference. Nothing contacts IBM."""

import importlib.util
import json
import math
import pathlib

import numpy as np
import pytest

from qwl import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "17-amplitude-estimation.qwl.yaml"
OPTION = {"scenario_qubits": 1, "probabilities": [.5, .5], "payoffs": [0, 30], "bound": 40, "discount": 1.05}


def credit(rho):
    """The notebook's two loans (section 1.4): neither, loan 1 only, loan 2 only, both."""
    return [.81 + .09 * rho, .09 * (1 - rho), .09 * (1 - rho), .01 + .09 * rho]


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


needs_qiskit = pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture
def ae(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.amplitude_estimation

    return lib.amplitude_estimation


# ------------------------------------------------------------------ the notebook's functions, as it wrote them
def notebook_wilson(successes, shots, z=1.959963984540054):
    p = successes / shots
    denominator = 1 + z*z/shots
    center = (p + z*z/(2*shots))/denominator
    radius = z*np.sqrt(p*(1-p)/shots + z*z/(4*shots*shots))/denominator
    return max(0., center-radius), min(1., center+radius)


def notebook_classical_mc(payoff, p, rate, shots=1024, seed=73):
    draws = np.random.default_rng(seed).choice(2, size=shots, p=p)
    up_count = int(np.sum(draws == 1))
    interval = np.array(notebook_wilson(up_count, shots))
    prices = np.sort((payoff[0] + (payoff[1]-payoff[0])*interval)/(1+rate))
    return float(payoff[draws].mean()/(1+rate)), tuple(prices)


def notebook_estimate(trace, grid_points=4001):
    from scipy.special import xlogy

    theta = np.linspace(0., np.pi/2, grid_points)
    likelihood = np.zeros(grid_points)
    for k, hits, n in trace:
        probability = np.sin((2*k+1)*theta)**2
        likelihood += xlogy(hits, probability) + xlogy(n-hits, 1-probability)
    return float((np.sin(theta)**2)[np.argmax(likelihood)])


# ------------------------------------------------------------------ the model
@needs_qiskit
def test_the_notebooks_option_its_price_and_its_ancilla_probability(ae):
    found = ae.prepare(**OPTION)
    assert found["exact"] == pytest.approx(100 / 7) and found["a_exact"] == pytest.approx(0.375)      # section 1.3
    wanted = found["scenario_angles"]
    assert wanted["value"] == pytest.approx([0, 2 * math.pi / 3])    # "Ry(0)" down, "Ry(2pi/3)" up: probability 0.75
    assert wanted["load"] == pytest.approx([math.pi / 2])            # up with probability 0.5
    # multiplexed: RY(b0), CNOT, RY(b1), CNOT turns the ancilla by b0 + b1 when the scenario is down, b0 - b1 up
    assert found["value"] == pytest.approx([math.pi / 3, -math.pi / 3]) and found["load"] == wanted["load"]
    at_110 = ae.prepare(**{**OPTION, "payoffs": [0, 20]})
    assert at_110["a_exact"] == pytest.approx(0.25) and at_110["exact"] == pytest.approx(10 / 1.05)  # its check
    at_bound_20 = ae.prepare(**{**OPTION, "payoffs": [0, 20], "bound": 20})
    assert at_bound_20["a_exact"] == pytest.approx(0.5) and at_bound_20["exact"] == pytest.approx(at_110["exact"])
    assert ae.prepare(**{**OPTION, "payoffs": [0, 10]})["exact"] == pytest.approx(5 / 1.05)           # strike $120


@needs_qiskit
def test_the_notebooks_two_loans(ae):
    """Section 1.4: the expected loss is $10 at any rho; P(loss > $80) is 1% at rho = 0 and 8.2% at 0.8."""
    for rho, tail in ((0, 0.01), (0.8, 0.082)):
        p = credit(rho)
        assert ae.prepare(2, p, [0, 40, 60, 100], 100, 1)["exact"] == pytest.approx(10)
        assert ae.prepare(2, p, [0, 0, 0, 1], 1, 1)["exact"] == pytest.approx(tail)
        assert p[1] + p[3] == pytest.approx(0.1) and p[2] + p[3] == pytest.approx(0.1)               # each PD


@needs_qiskit
@pytest.mark.parametrize("change,said", [
    ({"scenario_qubits": 3}, "1 or 2"),
    ({"scenario_qubits": True}, "1 or 2"),
    ({"probabilities": [1.0]}, "probabilities: 2 numbers"),
    ({"probabilities": [0.6, 0.6]}, "add up to 1"),
    ({"probabilities": [1.5, -0.5]}, "at least 0"),
    ({"payoffs": [0, 50]}, "the bound has to cover every payoff"),
    ({"payoffs": [-1, 30]}, "a payoff is at least 0"),
    ({"payoffs": [0, float("nan")]}, "payoffs: 2 numbers"),
    ({"payoffs": "thirty"}, "payoffs: 2 numbers"),
    ({"bound": 0}, "bound is a number above 0"),
    ({"discount": -1}, "discount is a number above 0"),
])
def test_a_model_that_cannot_be_estimated_is_refused_with_its_reason(ae, change, said):
    with pytest.raises(ValueError, match=said):
        ae.prepare(**{**OPTION, **change})


# ------------------------------------------------------------------ the circuits
def _bound(ae, scenario_qubits, power, found):
    qc = ae.amplified(scenario_qubits, power)
    qc.remove_final_measurements()
    values = {}
    for name in ("load", "value"):
        vector = sorted((p for p in qc.parameters if p.vector.name == name), key=lambda p: p.index)
        values.update(zip(vector, found[name]))
    return qc.assign_parameters(values)


MODELS = [OPTION, {**OPTION, "payoffs": [0, 20]}, {**OPTION, "probabilities": [0.2, 0.8], "payoffs": [7, 33]},
          {"scenario_qubits": 2, "probabilities": credit(0.8), "payoffs": [0, 0, 0, 1], "bound": 1, "discount": 1},
          {"scenario_qubits": 2, "probabilities": credit(0), "payoffs": [0, 40, 60, 100], "bound": 100, "discount": 1},
          {"scenario_qubits": 2, "probabilities": [0.1, 0.2, 0.3, 0.4], "payoffs": [5, 0, 9, 2], "bound": 10,
           "discount": 1}]


@needs_qiskit
@pytest.mark.parametrize("model", MODELS)
def test_each_power_reads_1_with_the_probability_amplification_gives(ae, model):
    """a = sin^2 theta, and k steps make it sin^2((2k + 1) theta) (Suzuki et al., eq. 3)."""
    from qiskit.quantum_info import Statevector

    found = ae.prepare(**model)
    theta = math.asin(math.sqrt(found["a_exact"]))
    ancilla = model["scenario_qubits"]
    for power in ae.POWERS:
        got = Statevector(_bound(ae, model["scenario_qubits"], power, found)).probabilities([ancilla])[1]
        assert got == pytest.approx(math.sin((2 * power + 1) * theta) ** 2, abs=1e-10)


@needs_qiskit
def test_a_multiplexed_rotation_turns_by_the_angle_wanted_for_each_state_of_its_controls(ae):
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Operator
    from qiskit.circuit.library import RYGate

    wanted = [0.3, -1.1, 2.0, 0.7]
    qc = QuantumCircuit(3)
    ae._multiplex(qc, ae.multiplexed(wanted), [0, 1], 2)
    reference = QuantumCircuit(3)                          # the notebook's way: one controlled rotation per state
    for x, angle in enumerate(wanted):
        flips = [q for q in (0, 1) if not (x >> q) & 1]
        if flips:
            reference.x(flips)
        reference.append(RYGate(angle).control(2, annotated=False), [0, 1, 2])
        if flips:
            reference.x(flips)
    assert Operator(qc).equiv(Operator(reference))


@needs_qiskit
def test_a_loads_the_scenarios_themselves_not_their_average(ae):
    from qiskit.quantum_info import Statevector

    model = MODELS[-1]
    state = Statevector(_bound(ae, 2, 0, ae.prepare(**model)))
    assert state.probabilities([0, 1]) == pytest.approx(model["probabilities"], abs=1e-10)


@needs_qiskit
def test_the_circuits_are_the_same_for_every_model_and_measure_the_ancilla_alone(ae):
    for n, parameters in ((1, 1 + 2), (2, 3 + 4)):
        for power in ae.POWERS:
            qc = ae.amplified(n, power)
            assert qc.num_parameters == parameters and qc.num_qubits == n + 1 and qc.num_clbits == 1
            assert qc.data[-1].operation.name == "measure" and qc.find_bit(qc.data[-1].qubits[0]).index == n
    # the notebook's circuit is 5 deep alone and 61 after four steps; with multiplexed rotations, 4 and 52
    assert [ae.depth(1, k) for k in ae.POWERS] == [4, 16, 28, 52]
    assert [ae.depth(2, k) for k in ae.POWERS] == [11, 37, 63, 115]
    with pytest.raises(ValueError, match="power is a whole number"):
        ae.amplified(1, 1.5)


@pytest.mark.skipif(not have("qiskit", "qiskit_ibm_runtime"), reason="qiskit-ibm-runtime not installed")
@pytest.mark.parametrize("n", [1, 2])
def test_compiled_for_an_ibm_machine_every_step_still_costs_gates(ae, n):
    """With the angles as parameters the compiler cannot merge A and its amplification into one small unitary, as it
    can when the numbers are written in (then every power compiles to at most three two-qubit gates)."""
    from qiskit import transpile
    from qiskit_ibm_runtime.fake_provider import FakeKingston

    compiled = [transpile(ae.amplified(n, k), FakeKingston(), optimization_level=3, seed_transpiler=1)
                for k in ae.POWERS]
    twos = [c.count_ops().get("cz", 0) for c in compiled]
    assert twos == sorted(twos) and len(set(twos)) == len(twos) and twos[-1] > 3 * twos[0]
    assert twos[0] <= (2 if n == 1 else 10)              # A alone: two CNOTs for one control, four for two, and routing


# ------------------------------------------------------------------ the estimate
@needs_qiskit
def test_the_likelihood_is_the_notebooks_and_several_powers_settle_the_alias(ae):
    rng = np.random.default_rng(5)
    for _ in range(20):
        trace = [{"power": k, "hits": int(rng.integers(0, 257)), "shots": 256} for k in ae.POWERS]
        assert ae.most_likely(trace) == notebook_estimate([(r["power"], r["hits"], r["shots"]) for r in trace])
    a = 0.375
    exact = [{"power": k, "hits": round(256 * math.sin((2 * k + 1) * math.asin(math.sqrt(a))) ** 2), "shots": 256}
             for k in ae.POWERS]
    assert ae.most_likely(exact) == pytest.approx(a, abs=2e-3)
    amplitudes, loglike = ae.likelihood(exact[-1:])          # power 4 alone: the clock hand may have gone round
    peaks = [i for i in range(1, len(loglike) - 1) if loglike[i - 1] < loglike[i] >= loglike[i + 1]
             and loglike[i] > loglike.max() - 0.01]
    assert len(peaks) >= 4 and np.ptp(amplitudes[peaks]) > 0.5     # several values of a explain it equally well
    assert abs(ae.most_likely(exact, 8001) - ae.most_likely(exact)) < 1e-3    # the notebook's grid refinement


@needs_qiskit
def test_ordinary_sampling_and_monte_carlo_are_the_notebooks(ae):
    for hits, shots in ((0, 1024), (384, 1024), (1024, 1024), (7, 16)):
        assert ae.wilson(hits, shots) == pytest.approx(notebook_wilson(hits, shots))
    found = ae.monte_carlo(ae.prepare(**OPTION), 1024, 73)
    price, interval = notebook_classical_mc(np.array([0., 30.]), np.array([.5, .5]), 0.05)
    assert found["estimate"] == pytest.approx(price) and found["interval"] == pytest.approx(interval)
    assert found["interval_kind"] == "wilson"
    four = ae.monte_carlo(ae.prepare(2, credit(0.8), [0, 40, 60, 100], 100, 1), 1024, 73)
    assert four["interval_kind"] == "normal" and four["interval"][0] < four["estimate"] < four["interval"][1]


def bits(*rows):
    """A BitArray of the ancilla alone: one row of 0s and 1s per point, or a single row for a single point."""
    from qiskit.primitives import BitArray

    array = np.array(rows, dtype=bool)[..., None]
    return BitArray.from_bool_array(array if len(rows) > 1 else array[0])


@needs_qiskit
def test_the_estimate_from_a_samplers_results(ae):
    prepared = ae.prepare(**OPTION)
    theta = math.asin(math.sqrt(0.375))
    row = lambda k: [1] * round(256 * math.sin((2 * k + 1) * theta) ** 2) + [0] * (256 - round(256 * math.sin(
        (2 * k + 1) * theta) ** 2))
    samples = [bits(row(0), [1] * 100 + [0] * 156, [1] * 90 + [0] * 166, [1] * 95 + [0] * 161),
               bits(row(1)), bits(row(2)), bits(row(4))]
    found = ae.estimate(samples, prepared)
    assert found["estimate"] == pytest.approx(100 / 7, abs=0.1) and found["exact"] == pytest.approx(100 / 7)
    assert [t["hits"] for t in found["trace"]] == [96, 216, 6, 30]
    assert found["ordinary"]["hits"] == 96 + 100 + 90 + 95 and found["ordinary"]["shots"] == 1024
    # the notebook's count of the work: 4,608 uses of A or its inverse for 1,024 amplified shots
    assert found["work"]["a_calls"] + found["work"]["a_inverse_calls"] == 4608 and found["work"]["shots"] == 1024
    assert found["monte_carlo"]["draws"] == 1024 and "counts" not in json.dumps(found)
    with pytest.raises(ValueError, match="four points|4 points"):
        ae.estimate([bits(row(0))] + samples[1:], prepared)


# ------------------------------------------------------------------ the workload
@ideal
def test_the_workload_prices_the_notebooks_option_on_the_ideal_simulator(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "--json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["exact"] == pytest.approx(100 / 7) and abs(out["estimate"] - 100 / 7) < 0.5
    assert [t["power"] for t in out["trace"]] == [0, 1, 2, 4] and all(t["shots"] == 256 for t in out["trace"])
    assert out["ordinary"]["shots"] == out["monte_carlo"]["draws"] == 1024 and "counts" not in json.dumps(out)
    expected = json.loads(next(tmp_path.glob(".qwl/amplitude-estimation/runs/*/expect.json")).read_text())
    assert [e["status"] for e in expected] == ["passed"]


@ideal
def test_the_workload_estimates_the_notebooks_severe_loss_probability(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    sets = ["--set", "scenario_qubits=2", "--set", f"probabilities={json.dumps(credit(0.8))}",
            "--set", "payoffs=[0, 0, 0, 1]", "--set", "bound=1", "--set", "discount=1"]
    assert cli.main(["run", str(WORKLOAD), "--json", "-q", *sets]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["exact"] == pytest.approx(0.082) and abs(out["estimate"] - 0.082) < 0.02


@ideal
def test_a_model_the_workload_refuses_stops_the_run_before_the_quantum_task(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", "payoffs=[0, 50]"]) != 0
    assert "the bound has to cover every payoff" in capfd.readouterr().err
    events = next(tmp_path.glob(".qwl/amplitude-estimation/runs/*/events.jsonl")).read_text()
    assert '"task": "prepare"' in events and '"task": "measure"' not in events
