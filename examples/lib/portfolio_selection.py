"""Classical pieces of 16-portfolio-selection: the model, the QAOA circuit, its training, and the choice.

The problem is fixed-lot asset selection: for each asset, buy one lot or none. A portfolio is a row of bits, one per
asset, and asset i is qubit i. The menu gives each asset four numbers, ``[profit, economy, rates, own_risk]``: its
expected profit, how strongly it responds to two shared factors, and its own risk. The covariance is then
``loadings @ loadings.T + diag(own_risk ** 2)``, which is positive semidefinite whatever the numbers, so every
portfolio has a variance of at least zero.

The method is QAMOO (Ruiz, Ghosh and Woerner, arXiv:2609.13790v2): for each of several return weights w, a weighted
score of expected profit and variance is minimised by QAOA; the samples of all weights are pooled into an archive;
the archive's non-dominated portfolios approximate the mean-variance Pareto front; and a Gaussian CVaR rule is
applied to the archive afterwards, classically. Under the paper's Theorem II.1 the best portfolio under the rule
lies on the complete front; on a sampled front the choice is a heuristic.

As in the paper, the angles are trained classically (here by exact simulation, which is possible for a few assets)
and the quantum computer only samples. The angles follow the paper's linear ramp: two slopes per weight, found by a
grid and a local refinement (its Appendix C). The circuit holds the menu's numbers as parameters, not as constants,
so the circuit built for a number of assets is the one that runs, whatever the menu.

The score is the course notebook's: ``w * (1 - profit / sum(mu)) + (1 - w) * variance / sum(|Sigma|)``. The paper
scales variance by the variance of the all-in portfolio instead; with negative covariances that is not the largest
variance, and the notebook's bound keeps every score between 0 and 1.
"""

import math
import statistics

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector

MAX_ASSETS = 12                     # the answer key lists every portfolio: 2 ** 12 of them at most
WEIGHTS = 9                         # return weights 0, 1/8, ..., 1
GAMMAS = np.geomspace(0.25, 40.0, 25)            # the paper's ranges for the two slopes (App. C), on a coarser grid
BETAS = np.linspace(0.0, 3 * math.pi, 25)
HALVINGS = 6


def _level(energy):
    """Energies are compared at 12 decimals, so exact ties (the slope dbeta has a period of 2 pi at depth 2, and the
    grid spans 3 pi) go to the first in grid order, here and in the demo page's copy of this training alike."""
    return round(energy, 12)


# ------------------------------------------------------------------------------------------------- the model
def model(assets, menu):
    """The menu as (mu, sigma), checked: ``assets`` rows of four finite numbers, profits at least 0 and not all 0,
    own risks at least 0."""
    if isinstance(assets, bool) or not isinstance(assets, int) or not 2 <= assets <= MAX_ASSETS:
        raise ValueError(f"assets is a whole number from 2 to {MAX_ASSETS}, not {assets!r}")
    if not isinstance(menu, (list, tuple)) or len(menu) != assets:
        raise ValueError(f"the menu has one row per asset: {assets} rows, not "
                         f"{len(menu) if isinstance(menu, (list, tuple)) else repr(menu)}")
    rows = []
    for k, row in enumerate(menu):
        if not isinstance(row, (list, tuple)) or len(row) != 4 or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in row):
            raise ValueError(f"menu row {k}: four numbers, [profit, economy, rates, own_risk], not {row!r}")
        if row[0] < 0:
            raise ValueError(f"menu row {k}: a profit is at least 0 (the score's scale needs it), not {row[0]}")
        if row[3] < 0:
            raise ValueError(f"menu row {k}: own risk is at least 0, not {row[3]}")
        rows.append([float(v) for v in row])
    rows = np.array(rows)
    mu = rows[:, 0]
    if mu.sum() <= 0:
        raise ValueError("at least one asset has a profit above 0")
    loadings, own = rows[:, 1:3], rows[:, 3]
    sigma = loadings @ loadings.T + np.diag(own ** 2)
    if np.abs(sigma).sum() <= 0:
        raise ValueError("at least one asset has some risk")
    return mu, sigma


def pairs(assets):
    """Every pair of assets, i < j, in the order the circuit's couplings take them."""
    return [(i, j) for i in range(assets) for j in range(i + 1, assets)]


def portfolios(assets):
    """Every portfolio as a row of bits; row k holds the bits of k, asset i on bit i (Qiskit's index order)."""
    return ((np.arange(2 ** assets)[:, None] >> np.arange(assets)) & 1).astype(float)


def score(mu, sigma, weight, x):
    """The notebook's score of the portfolios ``x`` (rows of bits) at a return weight: lower is better."""
    profit, variance = x @ mu, np.einsum("bi,ij,bj->b", x, sigma, x)
    return weight * (1 - profit / mu.sum()) + (1 - weight) * variance / np.abs(sigma).sum()


def ising(mu, sigma, weight):
    """The score as an Ising operator, sum a_i Z_i + sum J_ij Z_i Z_j + offset, with Z = +1 for bit 0.
    -> (fields a, couplings J in the order of pairs(), offset)."""
    n = len(mu)
    q = (1 - weight) * sigma / np.abs(sigma).sum()
    q[np.diag_indices(n)] -= weight * mu / mu.sum()
    fields = -0.5 * q.sum(axis=1)
    couplings = np.array([q[i, j] / 2 for i, j in pairs(n)])
    offset = weight + 0.5 * np.trace(q) + 0.5 * sum(q[i, j] for i, j in pairs(n))
    return fields, couplings, float(offset)


# ------------------------------------------------------------------------------------------------- the circuit
def qaoa(assets, layers=2):
    """QAOA on ``assets`` qubits: an even superposition, then per layer l a cost layer (RZ on every qubit, RZZ on
    every pair) and a mixer (RX on every qubit). The angles are parameters: ``cost{l}`` holds the RZ angles then
    the RZZ angles of layer l, ``mix`` the RX angle of each layer. The menu and the weight reach the circuit only
    through their values, so this circuit is the same for every menu of ``assets`` assets."""
    links = pairs(assets)
    mix = ParameterVector("mix", layers)
    qc = QuantumCircuit(assets, name="qaoa")
    qc.h(range(assets))
    for layer in range(layers):
        cost = ParameterVector(f"cost{layer}", assets + len(links))
        for i in range(assets):
            qc.rz(cost[i], i)
        for k, (i, j) in enumerate(links):
            qc.rzz(cost[assets + k], i, j)
        for i in range(assets):
            qc.rx(mix[layer], i)
    return qc


def ramp(slopes, kappa, layers):
    """The paper's linear ramp (App. C, Eq. 27): the angles of each layer from the two slopes (dgamma, dbeta).
    -> (gammas, betas): the cost layer is exp(-i gamma H), the mixer exp(-i beta X) on every qubit."""
    dgamma, dbeta = slopes
    gammas = [(layer + 1) / layers * dgamma / kappa for layer in range(layers)]
    betas = [-(1 - layer / layers) * dbeta for layer in range(layers)]
    return gammas, betas


def values(fields, couplings, kappa, slopes, layers):
    """The circuit's parameter values for one weight: {'cost0': [...], ..., 'mix': [...]}. RZ(t) is
    exp(-i t Z / 2) and RX(t) exp(-i t X / 2), hence the factors of 2."""
    gammas, betas = ramp(slopes, kappa, layers)
    found = {f"cost{layer}": [2 * g * a for a in fields] + [2 * g * c for c in couplings]
             for layer, g in enumerate(gammas)}
    found["mix"] = [2 * b for b in betas]
    return found


def _mix(state, beta, assets):
    """exp(-i beta X) on every qubit of a state vector."""
    c, s = math.cos(beta), -1j * math.sin(beta)
    for q in range(assets):
        view = state.reshape(-1, 2, 2 ** q)
        low, high = view[:, 0, :].copy(), view[:, 1, :].copy()
        view[:, 0, :] = c * low + s * high
        view[:, 1, :] = s * low + c * high
    return state


def probabilities(scores, kappa, slopes, layers):
    """The exact distribution the circuit gives, from the scores of every portfolio (in Qiskit's index order).
    The cost layer's phase is the score itself: the offset is a global phase."""
    assets = int(math.log2(len(scores)))
    state = np.full(len(scores), 1 / math.sqrt(len(scores)), dtype=complex)
    for gamma, beta in zip(*ramp(slopes, kappa, layers)):
        state *= np.exp(-1j * gamma * scores)
        state = _mix(state, beta, assets)
    return np.abs(state) ** 2


# ------------------------------------------------------------------------------------------------- training
def _refine(energy, start):
    """The paper's local search (App. C): move to the best of the eight neighbours (dgamma times or divided by a
    factor, dbeta plus or minus a step, diagonals too) until none is better, then halve both steps, six times.
    Starts from the best grid cell with one grid step; stays inside the grid's window."""
    factor = (GAMMAS[-1] / GAMMAS[0]) ** (1 / (len(GAMMAS) - 1))
    step = BETAS[1] - BETAS[0]
    here, best = start, energy(*start)
    for _ in range(HALVINGS + 1):
        while True:
            moves = [(min(GAMMAS[-1], max(GAMMAS[0], here[0] * factor ** a)),
                      min(BETAS[-1], max(BETAS[0], here[1] + b * step)))
                     for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
            found = min(((energy(*m), m) for m in moves), key=lambda t: _level(t[0]))
            if _level(found[0]) < _level(best):
                best, here = found
            else:
                break
        factor, step = math.sqrt(factor), step / 2
    return here, best


def train(assets, menu, layers=2):
    """Train the two slopes of each weight on the exact distribution, as the paper trains them classically.

    -> per weight: the weight, the slopes, the Ising divisor kappa, and three average scores: the trained circuit's
    (``ideal``, before any noise), a random portfolio's (``uniform``) and the best possible (``minimum``); and the
    circuit's values for all weights, one row per weight: ``cost0`` ... and ``mix``, to bind for the sampler."""
    mu, sigma = model(assets, menu)
    x = portfolios(assets)
    out = {"weights": [], "slopes": [], "kappa": [], "ideal": [], "uniform": [], "minimum": []}
    rows = {f"cost{layer}": [] for layer in range(layers)} | {"mix": []}
    for weight in np.linspace(0, 1, WEIGHTS):
        weight = float(weight)
        s = score(mu, sigma, weight, x)
        fields, couplings, _ = ising(mu, sigma, weight)
        kappa = float(max(np.abs(fields).max(), np.abs(couplings).max() if len(couplings) else 0, 1e-12))

        def energy(dgamma, dbeta):
            return float(probabilities(s, kappa, (dgamma, dbeta), layers) @ s)

        grid = [(energy(g, b), (float(g), float(b))) for g in GAMMAS for b in BETAS]
        slopes, best = _refine(energy, min(grid, key=lambda t: _level(t[0]))[1])
        out["weights"].append(weight)
        out["slopes"].append([float(slopes[0]), float(slopes[1])])
        out["kappa"].append(kappa)
        out["ideal"].append(best)
        out["uniform"].append(float(s.mean()))
        out["minimum"].append(float(s.min()))
        for key, value in values(fields, couplings, kappa, slopes, layers).items():
            rows[key].append(value)
    return {**out, **rows}


# ------------------------------------------------------------------------------------------------- the choice
def tail(confidence):
    """kappa_alpha of the Gaussian CVaR (paper Eq. 7): phi(Phi^-1(alpha)) / (1 - alpha)."""
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 < confidence < 1:
        raise ValueError(f"confidence is a number between 0 and 1, not {confidence!r}")
    normal = statistics.NormalDist()
    return normal.pdf(normal.inv_cdf(confidence)) / (1 - confidence)


def nondominated(profit, variance, tol=1e-9):
    """Which portfolios no other beats on both measures (more profit, less variance); ties are all kept."""
    p, v = np.asarray(profit, dtype=float), np.asarray(variance, dtype=float)
    keep = np.ones(len(p), dtype=bool)
    for k in range(len(p)):
        at_least = (p >= p[k] - tol) & (v <= v[k] + tol)
        better = (p > p[k] + tol) | (v < v[k] - tol)
        keep[k] = not np.any(at_least & better)
    return keep


def hypervolume(profit, variance, total_profit, largest_variance, reference=1.05):
    """The area the points dominate, both measures scaled to [0, 1] in minimisation form (1 - profit / total,
    variance / largest) and bounded by (reference, reference), as in the paper's Sec. V."""
    points = sorted(zip(1 - np.asarray(profit) / total_profit,
                        np.asarray(variance) / largest_variance if largest_variance > 0 else np.zeros(len(profit))))
    area, ceiling = 0.0, reference
    for a, b in points:
        if a < reference and b < ceiling:
            area += (reference - a) * (ceiling - b)
            ceiling = b
    return area


def _bits(row):
    """A portfolio's bits in asset order: asset 0 first."""
    return "".join(str(int(v)) for v in row)


def choose(samples, assets, menu, training, confidence=0.95, cvar_limit=10.0):
    """Pool the sampled portfolios of every weight into an archive, find its front, and choose the portfolio of
    highest expected profit whose Gaussian CVaR is within the limit; grade the search against the answer key.

    ``samples`` is the BitArray of the sampler, one point per weight. Qiskit writes qubit 0 last, so its bitstring,
    read as a binary number, is the portfolio's row in portfolios(); the bits reported here are in asset order,
    asset 0 first. Results are summaries; no histogram is returned."""
    mu, sigma = model(assets, menu)
    if isinstance(cvar_limit, bool) or not isinstance(cvar_limit, (int, float)) or not math.isfinite(cvar_limit):
        raise ValueError(f"cvar_limit is a number, not {cvar_limit!r}")
    k = tail(confidence)
    x = portfolios(assets)
    profit, variance = x @ mu, np.einsum("bi,ij,bj->b", x, sigma, x)
    cvar = -profit + k * np.sqrt(np.maximum(variance, 0))

    weights = training["weights"]
    if tuple(samples.shape) != (len(weights),):
        raise ValueError(f"expected samples for {len(weights)} weights, got the shape {tuple(samples.shape)}")
    proposed, per_weight, shots_on_front, shots = {}, [], 0, 0
    exact_front = nondominated(profit, variance)
    for w, weight in enumerate(weights):
        s = score(mu, sigma, weight, x)
        drawn = [int(b, 2) for b in samples.get_bitstrings(w)]      # qubit 0 is the last character: bit 0 of k
        for index in drawn:
            proposed.setdefault(index, set()).add(w)
        shots += len(drawn)
        shots_on_front += int(exact_front[drawn].sum())
        winners = np.flatnonzero(np.isclose(s, s.min(), rtol=0, atol=1e-12))
        winner = min(winners, key=lambda i: (variance[i], -profit[i]))
        per_weight.append({"weight": weight, "slopes": training["slopes"][w], "ideal": training["ideal"][w],
                           "sampled": float(s[drawn].mean()), "best_sampled": float(s[drawn].min()),
                           "uniform": training["uniform"][w], "minimum": training["minimum"][w],
                           "weighted_sum": _bits(x[winner])})

    archive = sorted(proposed)
    a_front = nondominated(profit[archive], variance[archive])

    def portfolio(i):
        return {"bits": _bits(x[i]), "profit": float(profit[i]), "variance": float(variance[i]),
                "sd": float(math.sqrt(max(variance[i], 0))), "cvar": float(cvar[i])}

    def best(indices):
        ok = [i for i in indices if cvar[i] <= cvar_limit + 1e-10]
        return min(ok, key=lambda i: (-profit[i], cvar[i], _bits(x[i]))) if ok else None

    chosen, exact = best(archive), best(range(len(x)))
    progress = [(p["uniform"] - p["sampled"]) / (p["uniform"] - p["minimum"])
                for p in per_weight if p["uniform"] - p["minimum"] > 1e-12]
    total, largest = float(mu.sum()), float(variance.max())
    exact_hv = hypervolume(profit[exact_front], variance[exact_front], total, largest)
    return {
        "choice": portfolio(chosen) if chosen is not None else None,
        "exact_best": portfolio(exact) if exact is not None else None,
        "gap": float(profit[exact] - profit[chosen]) if chosen is not None and exact is not None else None,
        "archive": [{**portfolio(i), "weights": sorted(proposed[i])} for i in archive],
        "front": [_bits(x[i]) for i, keep in zip(archive, a_front) if keep],
        "exact_front": [_bits(x[i]) for i in np.flatnonzero(exact_front)],
        "per_weight": per_weight,
        "kappa": k,
        "beats_guessing": float(np.mean(progress)) if progress else None,
        "on_front": shots_on_front / shots if shots else None,
        "on_front_by_chance": float(exact_front.mean()),
        "front_coverage": hypervolume(profit[archive][a_front], variance[archive][a_front], total, largest) / exact_hv
        if exact_hv > 0 else None,
    }
