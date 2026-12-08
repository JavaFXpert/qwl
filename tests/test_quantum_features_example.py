"""examples/18-quantum-features: quantum expectation values as features, in the course notebook's fair comparison (its
section 1.5). The numbers checked here are the notebook's, and scikit-learn, where it is installed, is the reference
for the data and the classifier. Nothing contacts IBM."""

import importlib.util
import json
import pathlib

import numpy as np
import pytest

from qwl import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "18-quantum-features.qwl.yaml"


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


needs_qiskit = pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
needs_sklearn = pytest.mark.skipif(not have("qiskit", "sklearn"), reason="qiskit and scikit-learn not installed")
ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture
def qf(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.quantum_features

    return lib.quantum_features


def exact_values(qf, name="moons"):
    prepared = qf.prepare(name)
    exact = qf.exact_features(np.array(prepared["angles"]))
    return prepared, {n: exact[:, k] for k, n in enumerate(qf.OBSERVABLES)}


# ------------------------------------------------------------------ the data
@needs_qiskit
@pytest.mark.parametrize("name", ["moons", "circles", "xor"])
def test_each_dataset_is_split_once_by_label(qf, name):
    X, y, sets = qf.dataset(name)
    assert X.shape == (240, 2) and set(y) == {0, 1} and [int((sets == k).sum()) for k in range(3)] == [144, 48, 48]
    for k in range(3):                                     # stratified: half of each set is each label
        assert y[sets == k].mean() == pytest.approx(0.5, abs=0.03)
    with pytest.raises(ValueError, match="dataset is one of moons, circles, xor"):
        qf.dataset("spirals")


@needs_sklearn
def test_the_moons_are_the_notebooks_with_its_split(qf):
    """The notebook's learning_data(): make_moons(240, noise 0.22, seed 73), 20% test, then 25% of the rest validation."""
    from sklearn.datasets import make_moons
    from sklearn.model_selection import train_test_split

    X0, y0 = make_moons(n_samples=240, noise=.22, random_state=73)
    trainval, test = train_test_split(np.arange(240), test_size=.2, stratify=y0, random_state=73)
    train, valid = train_test_split(trainval, test_size=.25, stratify=y0[trainval], random_state=74)
    X, y, sets = qf.dataset("moons")
    assert np.array_equal(X, X0) and np.array_equal(y, y0)
    assert set(np.flatnonzero(sets == 0)) == set(train) and set(np.flatnonzero(sets == 1)) == set(valid)
    assert set(np.flatnonzero(sets == 2)) == set(test)


# ------------------------------------------------------------------ the circuit
@needs_qiskit
def test_the_exact_features_are_the_circuits_expectation_values(qf):
    from qiskit.quantum_info import Pauli, Statevector

    qc = qf.feature_circuit()
    assert qc.num_qubits == 2 and [p.name for p in qc.parameters] == ["angle[0]", "angle[1]", "angle[2]"]
    rng = np.random.default_rng(3)
    angles = rng.uniform(-np.pi / 2, np.pi / 2, size=(12, 2))
    angles = np.column_stack([angles, angles[:, 0] * angles[:, 1]])
    exact = qf.exact_features(angles)
    for row, got in zip(angles, exact):
        state = Statevector(qc.assign_parameters(row))
        want = [state.expectation_value(Pauli(label.upper())).real for label in qf.OBSERVABLES]
        assert got == pytest.approx(want, abs=1e-12)


@needs_qiskit
def test_the_input_scaler_sees_training_rows_alone(qf):
    X, y, sets = qf.dataset("moons")
    prepared = qf.prepare("moons")
    assert prepared["input_scaler"]["mean"] == pytest.approx(X[sets == 0].mean(axis=0).tolist())
    assert prepared["input_scaler"]["scale"] == pytest.approx(X[sets == 0].std(axis=0).tolist())
    assert len(prepared["angles"]) == 240 and all(abs(a) < np.pi / 2 and abs(b) < np.pi / 2 and c == pytest.approx(a * b)
                                                  for a, b, c in prepared["angles"])
    assert prepared["sizes"] == {"train": 144, "validation": 48, "test": 48}


# ------------------------------------------------------------------ the comparison
@needs_sklearn
@pytest.mark.parametrize("C", [0.1, 1.0, 10.0])
def test_the_classifier_reaches_scikit_learns_optimum(qf, C):
    from sklearn.linear_model import LogisticRegression

    rng = np.random.default_rng(int(C * 10))
    X = rng.normal(size=(150, 5))
    y = (X @ rng.normal(size=5) + rng.normal(scale=1.5, size=150) > 0).astype(int)
    w, b = qf.fit_logistic(X, y, C)
    ref = LogisticRegression(C=C, max_iter=10000, tol=1e-12).fit(X, y)
    assert w == pytest.approx(ref.coef_[0], abs=1e-6) and b == pytest.approx(ref.intercept_[0], abs=1e-6)


@needs_qiskit
def test_the_notebooks_comparison(qf):
    """Section 1.5's results: test log loss 0.361 original, 0.362 quadratic, 0.429 quantum, 0.693 constant; validation
    0.340, 0.341 and 0.497; C = 1 chosen each time."""
    prepared, values = exact_values(qf)
    out = qf.fit(values, prepared)
    rows = {r["representation"]: r for r in out["results"]}
    assert [round(rows[n]["test_log_loss"], 3) for n in ("original", "quadratic", "quantum", "constant")] == \
        [0.361, 0.362, 0.429, 0.693]
    assert [round(rows[n]["validation_log_loss"], 3) for n in ("original", "quadratic", "quantum")] == [0.340, 0.341, 0.497]
    assert [rows[n]["C"] for n in ("original", "quadratic", "quantum")] == [1.0, 1.0, 1.0]
    assert [rows[n]["dimensions"] for n in ("original", "quadratic", "quantum", "constant")] == [2, 5, 5, 0]
    assert out["feature_error"] == pytest.approx(0, abs=1e-12)
    assert out["exact_quantum_log_loss"] == pytest.approx(out["quantum_log_loss"])
    def longest(value):                                   # summaries: no list of the 48 test predictions
        if isinstance(value, dict):
            return max((longest(v) for v in value.values()), default=0)
        return max([len(value)] + [longest(v) for v in value]) if isinstance(value, list) else 0

    assert longest(out["results"]) <= 5


@needs_qiskit
def test_the_test_rows_never_choose_anything(qf, monkeypatch):
    """Flip every test label: the scores change, but no choice does (each C and validation loss, every model)."""
    prepared, values = exact_values(qf)
    before = qf.fit(values, prepared)
    real = qf.dataset

    def flipped(name):
        X, y, sets = real(name)
        return X, np.where(sets == 2, 1 - y, y), sets

    monkeypatch.setattr(qf, "dataset", flipped)
    after = qf.fit(values, prepared)
    for a, b in zip(before["results"][:3], after["results"][:3]):
        for key in ("C", "validation_log_loss", "weights", "intercept", "scaler"):
            assert a[key] == b[key]
        assert a["test_log_loss"] != b["test_log_loss"]


@needs_qiskit
def test_noisy_features_are_scored_against_the_exact_ones(qf):
    prepared, values = exact_values(qf)
    rng = np.random.default_rng(9)
    noisy = {n: v + rng.normal(scale=0.05, size=v.shape) for n, v in values.items()}
    out = qf.fit(noisy, prepared)
    assert 0.03 < out["feature_error"] < 0.05 and abs(out["exact_quantum_log_loss"] - 0.429) < 1e-3
    with pytest.raises(ValueError, match="expected 240 values"):
        qf.fit({n: v[:10] for n, v in values.items()}, prepared)


# ------------------------------------------------------------------ the workload
@ideal
def test_the_workload_reproduces_the_notebook_on_the_ideal_simulator(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "--json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert round(out["quantum_log_loss"], 3) == 0.429 and round(out["constant_log_loss"], 3) == 0.693
    assert out["feature_error"] == pytest.approx(0, abs=1e-9) and out["sizes"]["test"] == 48
    expected = json.loads(next(tmp_path.glob(".qwl/quantum-features/runs/*/expect.json")).read_text())
    assert [e["status"] for e in expected] == ["passed", "passed"]


@ideal
def test_a_dataset_the_workload_does_not_have_stops_the_run_before_the_quantum_task(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", "dataset=spirals"]) != 0
    assert "dataset is one of moons, circles, xor" in capfd.readouterr().err
    events = next(tmp_path.glob(".qwl/quantum-features/runs/*/events.jsonl")).read_text()
    assert '"task": "prepare"' in events and '"task": "measure"' not in events
