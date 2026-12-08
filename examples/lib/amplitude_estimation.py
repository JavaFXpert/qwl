"""Classical pieces of 17-amplitude-estimation: the model, the circuits, and the estimate from their counts.

The model is a handful of scenarios, each with a probability and a payoff. The quantity estimated is the average
payoff, ``sum(p * payoff)``, divided by ``discount``: an option's price today (the course notebook's section 1.3),
or, with payoffs of 1 for a severe loss and 0 otherwise, the probability of a severe loss (its section 1.4).

The circuit A loads the scenarios on ``scenario_qubits`` qubits (scenario k is the number whose bit i is qubit i,
Qiskit's order) and sets one more qubit, the ancilla, to read 1 with probability payoff / bound in each scenario. So
the ancilla reads 1 with probability ``a = sum(p * payoff) / bound``, and ``bound * a / discount`` is the answer.
A does what the notebook's circuit does (a rotation loads the first scenario qubit; for two, the second is rotated by
an angle that depends on the first; the ancilla by an angle that depends on the scenario), but each rotation that
depends on other qubits is a multiplexed rotation: plain rotations and CNOTs in Gray-code order (Moettoenen et al.,
quant-ph/0407010), two CNOTs for one control and four for two. The notebook writes them as one controlled rotation per
scenario, between X gates; that is the same unitary at about a third of the two-qubit gates, and on noisy machines the
deeper form loses the amplified signal (tools/calibrate_amplitude_estimation.py). Every angle is a circuit parameter,
so the circuits for a number of scenario qubits are the same for every model; the model reaches them only through the
values bound to them.

Amplification (Suzuki et al., arXiv:1904.10246, eq. 3): k steps of Q = A S0 A^-1 S_good make the ancilla read 1
with probability sin^2((2k + 1) theta), where a = sin^2 theta. The ancilla is measured after 0, 1, 2 and 4 steps (the
start of their exponentially incremental schedule, section 3.2, as the notebook uses it), and the joint likelihood of
all the counts (their eqs. 4 to 6) is maximised on a grid of theta, as the notebook does. The likelihood has no noise
term, as in the paper: on a real device the amplified counts drift toward 1/2, and the fit shows it.

For comparison, as in the notebook: the exact sum (it grades the estimates, never makes them); ordinary sampling,
A alone with as many shots as the amplified runs used in all; and classical Monte Carlo with as many draws.
"""

import math

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit
from qiskit.circuit import ParameterVector

MAX_SCENARIO_QUBITS = 2
POWERS = (0, 1, 2, 4)               # amplification steps of the four measured circuits
GRID = 4001                         # values of theta from 0 to pi/2 in the likelihood
Z95 = 1.959963984540054             # the normal quantile of a 95% interval


# ------------------------------------------------------------------------------------------------- the model
def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def model(scenario_qubits, probabilities, payoffs, bound, discount):
    """The model, checked: 2 ** scenario_qubits probabilities (at least 0, adding to 1) and as many payoffs (from 0
    to bound), a bound above 0 and a discount above 0. -> (probabilities, payoffs) as arrays."""
    if isinstance(scenario_qubits, bool) or scenario_qubits not in range(1, MAX_SCENARIO_QUBITS + 1):
        raise ValueError(f"scenario_qubits is 1 or 2, not {scenario_qubits!r}")
    n = 2 ** scenario_qubits
    for name, row in (("probabilities", probabilities), ("payoffs", payoffs)):
        if not isinstance(row, (list, tuple)) or len(row) != n or not all(_number(v) for v in row):
            raise ValueError(f"{name}: {n} numbers, one per scenario, not {row!r}")
    if not _number(bound) or bound <= 0:
        raise ValueError(f"bound is a number above 0, not {bound!r}")
    if not _number(discount) or discount <= 0:
        raise ValueError(f"discount is a number above 0, not {discount!r}")
    p, payoff = np.array(probabilities, dtype=float), np.array(payoffs, dtype=float)
    if (p < 0).any() or abs(p.sum() - 1) > 1e-9:
        raise ValueError(f"probabilities are at least 0 and add up to 1, not {list(probabilities)}")
    if (payoff < 0).any():
        raise ValueError(f"a payoff is at least 0, not {min(payoffs)}")
    if (payoff > bound).any():
        raise ValueError(f"the bound has to cover every payoff, not just their average: {max(payoffs)} is more "
                         f"than {bound}")
    return p, payoff


def _angle(probability):
    """The RY angle that makes a qubit read 1 with this probability."""
    return 2 * math.asin(math.sqrt(min(1.0, max(0.0, probability))))


def scenario_angles(scenario_qubits, probabilities, payoffs, bound):
    """The rotations as the notebook thinks of them: ``load``, the first scenario qubit's angle, then, for two scenario
    qubits, the second's when the first reads 0 and when it reads 1; and ``value``, the ancilla's angle in each
    scenario (payoff / bound is its chance of reading 1)."""
    p, payoff = model(scenario_qubits, probabilities, payoffs, bound, 1)
    load = [_angle(p[1::2].sum())]                        # scenarios whose bit 0 is 1
    if scenario_qubits == 2:
        given0, given1 = p[0] + p[2], p[1] + p[3]
        load += [_angle(p[2] / given0) if given0 > 0 else 0.0, _angle(p[3] / given1) if given1 > 0 else 0.0]
    return {"load": load, "value": [_angle(v / bound) for v in payoff]}


def _gray(i):
    return i ^ (i >> 1)


def multiplexed(angles):
    """The angles of a multiplexed rotation's plain rotations, from the angle wanted for each state of its controls
    (state x: bit i of x is control i). The rotation for state x is the sum over i of (-1)^popcount(x & gray(i))
    times plain angle i, so the plain angles are that matrix's transpose times the wanted ones, over 2 ** controls."""
    size = len(angles)
    return [sum((-1) ** bin(x & _gray(i)).count("1") * angles[x] for x in range(size)) / size for i in range(size)]


def angles(scenario_qubits, probabilities, payoffs, bound):
    """The values of A's parameters: ``load`` (the first scenario qubit's angle, then the multiplexed angles of the
    second's) and ``value`` (the multiplexed angles of the ancilla's)."""
    wanted = scenario_angles(scenario_qubits, probabilities, payoffs, bound)
    return {"load": wanted["load"][:1] + (multiplexed(wanted["load"][1:]) if scenario_qubits == 2 else []),
            "value": multiplexed(wanted["value"])}


# ------------------------------------------------------------------------------------------------- the circuits
def _multiplex(qc, parameters, controls, target):
    """A rotation of ``target`` whose angle depends on the ``controls``: for each plain angle in turn, RY on the
    target, then a CNOT from the control whose bit changes next in Gray-code order. Each CNOT is undone by a later
    one, and an RY between an odd number of them turns the other way, which multiplexed() accounts for."""
    size = 2 ** len(controls)
    for i in range(size):
        qc.ry(parameters[i], target)
        changed = _gray(i) ^ _gray((i + 1) % size)
        qc.cx(controls[changed.bit_length() - 1], target)


def preparation(scenario_qubits):
    """A, on scenario_qubits + 1 qubits, the last the ancilla. Parameters: ``load`` (1 or 3) and ``value`` (one
    per scenario), as angles() gives them."""
    model(scenario_qubits, [1] + [0] * (2 ** scenario_qubits - 1), [0] * 2 ** scenario_qubits, 1, 1)
    n = scenario_qubits
    load = ParameterVector("load", 2 ** n - 1)
    value = ParameterVector("value", 2 ** n)
    qc = QuantumCircuit(n + 1, name="A")
    qc.ry(load[0], 0)
    if n == 2:
        _multiplex(qc, [load[1], load[2]], [0], 1)
    _multiplex(qc, list(value), list(range(n)), n)
    return qc


def amplified(scenario_qubits, power):
    """A followed by ``power`` steps of amplification, and a measurement of the ancilla alone (one bit). A step is
    the notebook's: Z on the ancilla (the good-state reflection), A inverse, the reflection about |0...0> (X on every
    qubit, a Z controlled by all the others, X again), then A. Its global phase differs from the conventional Q,
    which no measurement sees."""
    if isinstance(power, bool) or not isinstance(power, int) or not 0 <= power <= 32:
        raise ValueError(f"power is a whole number from 0 to 32, not {power!r}")
    prep = preparation(scenario_qubits)
    n = scenario_qubits + 1
    qc = QuantumCircuit(n, name=f"A Q^{power}")
    qc.compose(prep, inplace=True)
    for _ in range(power):
        qc.z(n - 1)
        qc.compose(prep.inverse(), inplace=True)
        qc.x(range(n))
        if n == 2:
            qc.cz(0, 1)
        else:
            qc.ccz(0, 1, 2)
        qc.x(range(n))
        qc.compose(prep, inplace=True)
    qc.add_register(ClassicalRegister(1, "ancilla"))
    qc.measure(n - 1, 0)
    return qc


def depth(scenario_qubits, power):
    """The circuit's depth as written, before compiling and without the measurement, as the notebook counts it."""
    qc = amplified(scenario_qubits, power)
    qc.remove_final_measurements()
    return qc.depth()


# ------------------------------------------------------------------------------------------------- the estimate
def prepare(scenario_qubits, probabilities, payoffs, bound, discount):
    """Check the model and work out the circuits' parameter values, and the exact answer that grades the run.
    ``load_repeated`` and ``value_repeated`` bind A alone at four points: the first is the amplification's power 0,
    and all four together are ordinary sampling, with as many shots as the four amplified circuits."""
    p, payoff = model(scenario_qubits, probabilities, payoffs, bound, discount)
    found = angles(scenario_qubits, probabilities, payoffs, bound)
    a = float(p @ payoff / bound)
    return {**found, "scenario_angles": scenario_angles(scenario_qubits, probabilities, payoffs, bound),
            "load_repeated": [found["load"]] * len(POWERS), "value_repeated": [found["value"]] * len(POWERS),
            "scenario_qubits": scenario_qubits, "probabilities": [float(v) for v in p],
            "payoffs": [float(v) for v in payoff], "bound": float(bound), "discount": float(discount),
            "a_exact": a, "exact": bound * a / discount}


def _xlogy(x, y):
    """x * log(y), with 0 * log(0) = 0."""
    return np.where(x == 0, 0.0, x * np.log(np.where(y > 0, y, 1.0)) + np.where((x != 0) & (y <= 0), -np.inf, 0.0))


def likelihood(trace, grid=GRID):
    """The joint log likelihood of every power's counts over theta in [0, pi/2]: -> (a = sin^2 theta, log L)."""
    if isinstance(grid, bool) or not isinstance(grid, int) or grid < 101:
        raise ValueError(f"grid is a whole number of at least 101, not {grid!r}")
    if not trace:
        raise ValueError("the likelihood needs the counts of at least one power")
    theta = np.linspace(0.0, math.pi / 2, grid)
    loglike = np.zeros(grid)
    for row in trace:
        k, hits, shots = row["power"], row["hits"], row["shots"]
        if not 0 <= hits <= shots or shots < 1:
            raise ValueError(f"hits from 0 to shots, and at least one shot: {row}")
        prob = np.sin((2 * k + 1) * theta) ** 2
        loglike += _xlogy(hits, prob) + _xlogy(shots - hits, 1 - prob)
    return np.sin(theta) ** 2, loglike


def most_likely(trace, grid=GRID):
    """The amplitude a that best explains every power's counts (the first of equals, in grid order)."""
    amplitudes, loglike = likelihood(trace, grid)
    return float(amplitudes[int(np.argmax(loglike))])


def wilson(successes, shots, z=Z95):
    """The Wilson interval of a probability estimated from successes in shots."""
    if shots < 1 or not 0 <= successes <= shots:
        raise ValueError(f"successes from 0 to shots, and at least one shot, not {successes} of {shots}")
    p = successes / shots
    denominator = 1 + z * z / shots
    centre = (p + z * z / (2 * shots)) / denominator
    radius = z * math.sqrt(p * (1 - p) / shots + z * z / (4 * shots * shots)) / denominator
    return max(0.0, centre - radius), min(1.0, centre + radius)


def monte_carlo(prepared, draws, seed):
    """Classical Monte Carlo: ``draws`` scenarios drawn at random by their probabilities, and their payoffs averaged.
    The interval is the notebook's Wilson interval when the payoffs take two values at most (each draw is then one of
    two), and a normal interval otherwise."""
    p, payoff = np.array(prepared["probabilities"]), np.array(prepared["payoffs"])
    drawn = np.random.default_rng(seed).choice(len(p), size=draws, p=p)
    values = payoff[drawn]
    mean = float(values.mean())
    levels = sorted(set(payoff[p > 0].tolist()))
    if len(levels) <= 2:
        low, high = levels[0], levels[-1]
        ends = wilson(int(np.sum(values == high)), draws) if high > low else (1.0, 1.0)
        interval, kind = sorted(low + (high - low) * e for e in ends), "wilson"
    else:
        radius = Z95 * float(values.std(ddof=1)) / math.sqrt(draws)
        interval, kind = [mean - radius, mean + radius], "normal"
    d = prepared["discount"]
    return {"estimate": mean / d, "interval": [interval[0] / d, interval[1] / d], "interval_kind": kind,
            "draws": draws}


def _hits(bitarray, point=None):
    """How many shots read 1 on the ancilla, and how many shots there were, at one point of a sweep or at the only
    point."""
    counts = bitarray.get_counts() if point is None else bitarray.get_counts(point)
    return int(counts.get("1", 0)), int(sum(counts.values()))


def estimate(samples, prepared, seed=73, grid=GRID):
    """The estimates from the sampler's results, graded against the exact answer.

    ``samples`` holds one BitArray per measured circuit, in the order of POWERS; the first (A alone) has four points.
    -> the amplified estimate and its error, the trace (each power's hits, shots, and the uses of A and A inverse they
    took), ordinary sampling and Monte Carlo with as many shots, and the work of each. Summaries only: no histogram."""
    if len(samples) != len(POWERS):
        raise ValueError(f"expected the results of {len(POWERS)} circuits, got {len(samples)}")
    if tuple(samples[0].shape) != (len(POWERS),):
        raise ValueError(f"expected A alone at {len(POWERS)} points, got the shape {tuple(samples[0].shape)}")
    bound, discount, n = prepared["bound"], prepared["discount"], prepared["scenario_qubits"]
    trace = []
    for k, power in enumerate(POWERS):
        hits, shots = _hits(samples[0], 0) if k == 0 else _hits(samples[k])
        trace.append({"power": power, "hits": hits, "shots": shots, "a_calls": shots * (power + 1),
                      "a_inverse_calls": shots * power, "depth": depth(n, power)})
    a = most_likely(trace, grid)
    ordinary_hits = ordinary_shots = 0
    for point in range(len(POWERS)):
        hits, shots = _hits(samples[0], point)
        ordinary_hits, ordinary_shots = ordinary_hits + hits, ordinary_shots + shots
    ordinary_a = ordinary_hits / ordinary_shots
    low, high = wilson(ordinary_hits, ordinary_shots)
    amplified_shots = sum(row["shots"] for row in trace)
    return {
        "estimate": bound * a / discount,
        "exact": prepared["exact"],
        "error": bound * a / discount - prepared["exact"],
        "amplitude": {"estimated": a, "exact": prepared["a_exact"]},
        "amplitude_error": abs(a - prepared["a_exact"]),
        "trace": trace,
        "ordinary": {"estimate": bound * ordinary_a / discount, "amplitude": ordinary_a,
                     "interval": [bound * low / discount, bound * high / discount], "hits": ordinary_hits,
                     "shots": ordinary_shots, "a_calls": ordinary_shots},
        "monte_carlo": monte_carlo(prepared, amplified_shots, seed),
        "work": {"shots": amplified_shots, "a_calls": sum(r["a_calls"] for r in trace),
                 "a_inverse_calls": sum(r["a_inverse_calls"] for r in trace),
                 "ordinary_a_calls": ordinary_shots},
    }
