"""Classical pieces of 18-quantum-features: the data, the feature circuit's angles, and the fair comparison.

After the course notebook "Where Quantum Computing Fits in Finance", section 1.5. Each observation has two features and
a label. A fixed two-qubit circuit turns its two (scaled) features into five expectation values, and those become its
new features; a classical logistic regression makes the prediction. The comparison is the notebook's: the same
classifier and the same small tuning budget (C of 0.1, 1 or 10, chosen on validation rows) for the original two
features, a classical quadratic map (x1, x2, x1², x1·x2, x2²) and the quantum expectations; a constant probability as
the do-nothing baseline; and test rows used once, after every choice is made. Every scaler is fitted on training rows
only. No label reaches the circuit, and no angle is trained.

The quantum computer only estimates the five expectation values of each observation: one estimator job, one circuit
bound at every observation. Here they are compared with their exact values too, which the notebook computes by
simulation: on hardware they are estimated from shots, with noise.

The datasets are in feature_data.json (tools/make_feature_data.py made them with scikit-learn): `moons` is the
notebook's own, with its split; `circles` and `xor` are two more curved boundaries. The logistic regression is fitted
here by Newton's method, to the same optimum scikit-learn's finds (the problem is convex; a test checks the two).
"""

import json
import math
import pathlib

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector

DATASETS = ("moons", "circles", "xor")
OBSERVABLES = ("iz", "zi", "ix", "xi", "zz")      # Qiskit's labels IZ, ZI, IX, XI, ZZ: the rightmost acts on qubit 0
C_VALUES = (0.1, 1.0, 10.0)
REPRESENTATIONS = ("original", "quadratic", "quantum")
SETS = ("train", "validation", "test")
_DATA = pathlib.Path(__file__).with_name("feature_data.json")


# ------------------------------------------------------------------------------------------------- the data
def dataset(name):
    """-> (features (n, 2), labels (n,), sets (n,): 0 training, 1 validation, 2 test)."""
    if name not in DATASETS:
        raise ValueError(f"dataset is one of {', '.join(DATASETS)}, not {name!r}")
    rows = np.array(json.loads(_DATA.read_text())[name], dtype=float)
    return rows[:, :2], rows[:, 2].astype(int), rows[:, 3].astype(int)


def scaler(train):
    """A standard scaler fitted on the given rows: (mean, scale), a scale of 1 where a column does not vary."""
    mean, scale = train.mean(axis=0), train.std(axis=0)
    return mean, np.where(scale > 0, scale, 1.0)


# ------------------------------------------------------------------------------------------------- the circuit
def feature_circuit():
    """The notebook's fixed feature circuit on two qubits: RY(a) on q0, RY(b) on q1, CX, RZ(a·b) on q1, RY(b/2) on q0.
    Its parameters are ``angle`` = [a, b, a·b], bound per observation."""
    angle = ParameterVector("angle", 3)
    qc = QuantumCircuit(2, name="features")
    qc.ry(angle[0], 0)
    qc.ry(angle[1], 1)
    qc.cx(0, 1)
    qc.rz(angle[2], 1)
    qc.ry(angle[1] / 2, 0)
    return qc


def angles_of(scaled):
    """Each observation's angles: a, b = (pi/2) tanh of its scaled features (bounded, fixed), and a·b."""
    ab = (math.pi / 2) * np.tanh(scaled)
    return np.column_stack([ab[:, 0], ab[:, 1], ab[:, 0] * ab[:, 1]])


def exact_features(angles):
    """The five expectation values each observation's circuit gives, exactly: (n, 5), in the order of OBSERVABLES."""
    out = []
    for a, b, ab in angles:
        s = np.zeros(4, dtype=complex)                    # index bit 0 is qubit 0
        s[0] = 1

        def ry(state, q, t):
            c, n, bit = math.cos(t / 2), math.sin(t / 2), 1 << q
            new = state.copy()
            for k in range(4):
                if not k & bit:
                    new[k], new[k | bit] = c * state[k] - n * state[k | bit], n * state[k] + c * state[k | bit]
            return new

        s = ry(ry(s, 0, a), 1, b)
        s[[1, 3]] = s[[3, 1]]                             # CX: control q0, target q1
        s = s * np.array([np.exp(-1j * ab / 2), np.exp(-1j * ab / 2), np.exp(1j * ab / 2), np.exp(1j * ab / 2)])
        s = ry(s, 0, b / 2)
        p = np.abs(s) ** 2
        z0 = p[0] - p[1] + p[2] - p[3]
        z1 = p[0] + p[1] - p[2] - p[3]
        x0 = 2 * (np.conj(s[0]) * s[1] + np.conj(s[2]) * s[3]).real
        x1 = 2 * (np.conj(s[0]) * s[2] + np.conj(s[1]) * s[3]).real
        zz = p[0] - p[1] - p[2] + p[3]
        out.append([z0, z1, x0, x1, zz])
    return np.array(out)


# ------------------------------------------------------------------------------------------------- the comparison
def prepare(dataset_name):
    """The angles of every observation, for the estimator: the input scaler is fitted on training rows alone."""
    X, y, sets = dataset(dataset_name)
    mean, scale = scaler(X[sets == 0])
    angles = angles_of((X - mean) / scale)
    return {"dataset": dataset_name, "angles": angles.tolist(), "observations": len(y),
            "sizes": {name: int((sets == k).sum()) for k, name in enumerate(SETS)},
            "input_scaler": {"mean": mean.tolist(), "scale": scale.tolist()}}


def quadratic(scaled):
    """x1, x2, x1², x1·x2, x2²: scikit-learn's PolynomialFeatures(2, include_bias=False), in its order."""
    a, b = scaled[:, 0], scaled[:, 1]
    return np.column_stack([a, b, a * a, a * b, b * b])


def _sigmoid(z):
    return np.where(z >= 0, 1 / (1 + np.exp(-np.abs(z))), np.exp(-np.abs(z)) / (1 + np.exp(-np.abs(z))))


def fit_logistic(X, y, C, iterations=100):
    """L2-regularised logistic regression, as scikit-learn's LogisticRegression(C=C): minimise
    ½|w|² + C · sum of log losses, the intercept unpenalised. Newton's method with a backtracking step.
    -> (weights, intercept)."""
    n, d = X.shape
    A = np.column_stack([X, np.ones(n)])
    theta = np.zeros(d + 1)
    penalty = np.ones(d + 1)
    penalty[-1] = 0

    def objective(t):
        z = A @ t
        return 0.5 * np.sum(penalty * t * t) + C * np.sum(np.logaddexp(0, z) - y * z)

    for _ in range(iterations):
        p = _sigmoid(A @ theta)
        gradient = penalty * theta + C * A.T @ (p - y)
        if np.max(np.abs(gradient)) < 1e-10:
            break
        hessian = np.diag(penalty) + C * (A.T * (p * (1 - p))) @ A
        step = np.linalg.solve(hessian + 1e-12 * np.eye(d + 1), gradient)
        size, now = 1.0, objective(theta)
        while objective(theta - size * step) > now and size > 1e-8:
            size /= 2
        theta = theta - size * step
    return theta[:-1], float(theta[-1])


def log_loss(y, p, eps=np.finfo(float).eps):
    p = np.clip(p, eps, 1 - eps)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _model(features, y, sets):
    """The notebook's fit_feature_models() for one representation: a feature scaler and a classifier for each C on
    training rows, the C with the lowest validation log loss kept (the smaller C on a tie)."""
    mean, scale = scaler(features[sets == 0])
    Z = (features - mean) / scale
    found = []
    for C in C_VALUES:
        w, b = fit_logistic(Z[sets == 0], y[sets == 0], C)
        found.append((log_loss(y[sets == 1], _sigmoid(Z[sets == 1] @ w + b)), C, w, b))
    loss, C, w, b = min(found, key=lambda t: (t[0], t[1]))
    return {"C": C, "validation_log_loss": loss, "scaler": {"mean": mean.tolist(), "scale": scale.tolist()},
            "weights": w.tolist(), "intercept": b, "probabilities": _sigmoid(Z @ w + b)}


def _scores(y, p):
    return {"test_log_loss": log_loss(y, p), "test_brier": float(np.mean((p - y) ** 2)),
            "test_accuracy": float(np.mean((p >= 0.5) == (y == 1)))}


def fit(values, prepared):
    """The fair comparison, from the estimator's values of every observation (keyed by observable name).

    -> for each representation its dimensions, the C chosen and its validation log loss, the test log loss, Brier score
    and accuracy, and the model (its feature scaler, weights and intercept, to draw its boundary); the constant
    baseline's test scores; how far the measured features are from the exact ones; and the test log loss the exact
    features would have given. Summaries only: no observation's prediction is returned."""
    X, y, sets = dataset(prepared["dataset"])
    measured = np.column_stack([np.asarray(values[name], dtype=float) for name in OBSERVABLES])
    if measured.shape != (len(y), len(OBSERVABLES)):
        raise ValueError(f"expected {len(y)} values of each of {', '.join(OBSERVABLES)}, got the shape {measured.shape}")
    mean, scale = np.array(prepared["input_scaler"]["mean"]), np.array(prepared["input_scaler"]["scale"])
    scaled = (X - mean) / scale
    exact = exact_features(np.array(prepared["angles"]))
    features = {"original": scaled, "quadratic": quadratic(scaled), "quantum": measured}
    test = sets == 2
    results = []
    for name in REPRESENTATIONS:
        model = _model(features[name], y, sets)
        p = model.pop("probabilities")
        results.append({"representation": name, "dimensions": features[name].shape[1], **model, **_scores(y[test], p[test])})
    rate = float(y[sets == 0].mean())
    constant = {"representation": "constant", "dimensions": 0, "probability": rate,
                **_scores(y[test], np.full(int(test.sum()), rate))}
    noiseless = _model(exact, y, sets)
    return {
        "results": results + [constant],
        "quantum_log_loss": next(r["test_log_loss"] for r in results if r["representation"] == "quantum"),
        "constant_log_loss": constant["test_log_loss"],
        "exact_quantum_log_loss": _scores(y[test], noiseless["probabilities"][test])["test_log_loss"],
        "feature_error": float(np.mean(np.abs(measured - exact))),
        "sizes": prepared["sizes"],
    }
