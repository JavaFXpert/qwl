"""Classical pieces of 19-trade-settlement: the ledger, the penalised score, the QAOA circuit, its training, and the
choice. After the course notebook's section 1.2 (unit 1) and Montañez-Barrera et al., arXiv:2211.13914.

Accounts hold cash and shares of one security; each trade moves cash from its buyer to its seller and shares the
other way, and has a priority. A batch is a row of bits, one per trade (trade i is qubit i), and settles all at once:
it is feasible when no account ends with less than nothing of either. The best batch is the feasible one of highest
total priority. With a few trades every batch can be checked, which is how the answer is graded, never how it is
found.

QAOA minimises a score: the batch's priority (as a share of all priorities, negated) plus a penalty on the balances a
batch could overdraw. The penalty is the paper's unbalanced penalisation, -z + 2 z^2 for each such balance, z the
closing balance divided by the span it can take: no slack qubits, at the price of a penalty that discourages an
overdraft and does not forbid it. Two departures from the paper, both forced by settlement:

* Settlement moves cash and shares between accounts and creates none, so the balances of all accounts always add up
  to the same totals. The paper's linear term, summed over every balance with one weight, would then be the same for
  every batch and do nothing. The penalty is therefore applied only to the balances some batch can overdraw, each
  measured in its own span.
* The paper tunes the penalty's strength per problem class. Here the circuit runs at five fixed strengths, one circuit
  each in one job, and every batch sampled at any strength goes into one archive, which the ledger check decides on.

As in the portfolio-selection workload, the angles are trained classically (exactly: there are at most 2**8 batches)
on the paper's linear ramp, and the quantum computer only samples. The ledger and the trades reach the circuit only
as its parameter values, so the circuit for a number of trades is the same for every ledger.
"""

import math

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector

MIN_TRADES, MAX_TRADES = 3, 8           # one qubit per trade; the answer key lists every batch
MIN_ACCOUNTS, MAX_ACCOUNTS = 2, 4
STRENGTHS = (0.25, 0.5, 1.0, 2.0, 4.0)  # the penalty's strength at each circuit
RESOURCES = ("cash", "shares")
GAMMAS = np.geomspace(0.25, 40.0, 25)   # the portfolio workload's training grid and local search (paper App. C)
BETAS = np.linspace(0.0, 3 * math.pi, 25)
HALVINGS = 6


def _level(energy):
    """Energies are compared at 12 decimals, so exact ties go to the first in grid order (as the portfolio
    workload's training does)."""
    return round(energy, 12)


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# ------------------------------------------------------------------------------------------------- the ledger
def model(accounts, trades):
    """The ledger and the trades, checked. ``accounts``: one row [cash, shares] per account, each at least 0.
    ``trades``: one row [buyer, seller, cash, shares, priority] per trade, buyer and seller account numbers (from 0)
    and different, cash and shares at least 0 and not both 0, priority above 0.
    -> (opening (accounts, 2), moves (trades, accounts, 2): what each trade adds to each balance, priorities)."""
    if not isinstance(accounts, (list, tuple)) or not MIN_ACCOUNTS <= len(accounts) <= MAX_ACCOUNTS:
        raise ValueError(f"accounts is a list of {MIN_ACCOUNTS} to {MAX_ACCOUNTS} rows [cash, shares], not {accounts!r}")
    opening = []
    for a, row in enumerate(accounts):
        if not isinstance(row, (list, tuple)) or len(row) != 2 or not all(_number(v) and v >= 0 for v in row):
            raise ValueError(f"account {a}: [cash, shares], two numbers of at least 0, not {row!r}")
        opening.append([float(v) for v in row])
    if not isinstance(trades, (list, tuple)) or not MIN_TRADES <= len(trades) <= MAX_TRADES:
        raise ValueError(f"trades is a list of {MIN_TRADES} to {MAX_TRADES} rows "
                         f"[buyer, seller, cash, shares, priority], not {trades!r}")
    n, accounts_n = len(trades), len(opening)
    moves, priorities = np.zeros((n, accounts_n, 2)), np.zeros(n)
    for t, row in enumerate(trades):
        if not isinstance(row, (list, tuple)) or len(row) != 5:
            raise ValueError(f"trade {t}: [buyer, seller, cash, shares, priority], not {row!r}")
        buyer, seller, cash, units, priority = row
        for name, who in (("buyer", buyer), ("seller", seller)):
            if isinstance(who, bool) or not isinstance(who, int) or not 0 <= who < accounts_n:
                raise ValueError(f"trade {t}: the {name} is an account number from 0 to {accounts_n - 1}, not {who!r}")
        if buyer == seller:
            raise ValueError(f"trade {t}: the buyer and the seller are different accounts")
        if not all(_number(v) and v >= 0 for v in (cash, units)) or cash + units <= 0:
            raise ValueError(f"trade {t}: cash and shares are at least 0, and not both 0")
        if not _number(priority) or priority <= 0:
            raise ValueError(f"trade {t}: a priority is above 0, not {priority!r}")
        moves[t, buyer] += [-cash, units]
        moves[t, seller] += [cash, -units]
        priorities[t] = priority
    return np.array(opening), moves, priorities


def batches(n):
    """Every batch as a row of bits; row k holds the bits of k, trade i on bit i (Qiskit's index order)."""
    return ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1).astype(float)


def closing(opening, moves, x):
    """The closing balances of the batches ``x`` (rows of bits): (batches, accounts, 2)."""
    return opening[None] + np.einsum("bt,tar->bar", x, moves)


def feasible(opening, moves, x):
    return (closing(opening, moves, x) >= -1e-9).all(axis=(1, 2))


def binding(opening, moves):
    """The balances some batch can overdraw, and the span each can take: -> (mask (accounts, 2), span (accounts, 2)).
    A balance is lowest when every trade that takes from it is in, and highest when every trade that adds to it is."""
    low = opening + np.minimum(moves, 0).sum(axis=0)
    high = opening + np.maximum(moves, 0).sum(axis=0)
    return low < -1e-9, np.maximum(high - low, 1e-12)


# ------------------------------------------------------------------------------------------------- the score
def qubo(opening, moves, priorities, strength):
    """The score as x^T q x + offset (q symmetric; x_i^2 = x_i holds the linear terms on the diagonal), lower better:
    -priority / total + strength * sum over binding balances of (-z + 2 z^2), z = balance / span."""
    n = len(priorities)
    q = np.diag(-priorities / priorities.sum())
    offset = 0.0
    mask, span = binding(opening, moves)
    for a, r in zip(*np.nonzero(mask)):
        d, o = moves[:, a, r] / span[a, r], opening[a, r] / span[a, r]
        # z = o + d.x ;  -z + 2 z^2 = -o - d.x + 2 (o^2 + 2 o d.x + x^T d d^T x)
        q += strength * (2 * np.outer(d, d) + np.diag(-d + 4 * o * d))
        offset += strength * (-o + 2 * o * o)
    return q, float(offset)


def score(q, offset, x):
    return np.einsum("bi,ij,bj->b", x, q, x) + offset


def ising(q, offset):
    """x^T q x + offset as an Ising operator, sum a_i Z_i + sum J_ij Z_i Z_j + c, with Z = +1 for bit 0.
    -> (fields a, couplings J in the order of pairs(), c)."""
    n = len(q)
    fields = -0.5 * q.sum(axis=1)
    couplings = np.array([q[i, j] / 2 for i, j in pairs(n)])
    c = offset + 0.5 * np.trace(q) + 0.5 * sum(q[i, j] for i, j in pairs(n))
    return fields, couplings, float(c)


def pairs(n):
    """Every pair of trades, i < j, in the order the circuit's couplings take them."""
    return [(i, j) for i in range(n) for j in range(i + 1, n)]


# ------------------------------------------------------------------------------------------------- the circuit
def qaoa(trades, layers=2):
    """QAOA on ``trades`` qubits, as the portfolio workload's: an even superposition, then per layer a cost layer (RZ
    on every qubit, RZZ on every pair) and a mixer (RX on every qubit), every angle a parameter. ``cost{l}`` holds the
    RZ angles then the RZZ angles of layer l, ``mix`` the RX angle of each layer."""
    links = pairs(trades)
    mix = ParameterVector("mix", layers)
    qc = QuantumCircuit(trades, name="qaoa")
    qc.h(range(trades))
    for layer in range(layers):
        cost = ParameterVector(f"cost{layer}", trades + len(links))
        for i in range(trades):
            qc.rz(cost[i], i)
        for k, (i, j) in enumerate(links):
            qc.rzz(cost[trades + k], i, j)
        for i in range(trades):
            qc.rx(mix[layer], i)
    return qc


def ramp(slopes, kappa, layers):
    """The paper's linear ramp: the angles of each layer from the two slopes (dgamma, dbeta)."""
    dgamma, dbeta = slopes
    gammas = [(layer + 1) / layers * dgamma / kappa for layer in range(layers)]
    betas = [-(1 - layer / layers) * dbeta for layer in range(layers)]
    return gammas, betas


def values(fields, couplings, kappa, slopes, layers):
    """The circuit's parameter values for one strength: {'cost0': [...], ..., 'mix': [...]}. RZ(t) is
    exp(-i t Z / 2) and RX(t) exp(-i t X / 2), hence the factors of 2."""
    gammas, betas = ramp(slopes, kappa, layers)
    found = {f"cost{layer}": [2 * g * a for a in fields] + [2 * g * c for c in couplings]
             for layer, g in enumerate(gammas)}
    found["mix"] = [2 * b for b in betas]
    return found


def _mix(state, beta, n):
    """exp(-i beta X) on every qubit of a state vector."""
    c, s = math.cos(beta), -1j * math.sin(beta)
    for qubit in range(n):
        view = state.reshape(-1, 2, 2 ** qubit)
        low, high = view[:, 0, :].copy(), view[:, 1, :].copy()
        view[:, 0, :] = c * low + s * high
        view[:, 1, :] = s * low + c * high
    return state


def probabilities(scores, kappa, slopes, layers):
    """The exact distribution the circuit gives, from the scores of every batch (in Qiskit's index order)."""
    n = int(math.log2(len(scores)))
    state = np.full(len(scores), 1 / math.sqrt(len(scores)), dtype=complex)
    for gamma, beta in zip(*ramp(slopes, kappa, layers)):
        state *= np.exp(-1j * gamma * scores)
        state = _mix(state, beta, n)
    return np.abs(state) ** 2


# ------------------------------------------------------------------------------------------------- training
def _refine(energy, start):
    """The portfolio workload's local search (paper App. C): the best of the eight neighbours until none is better,
    then halve both steps, six times; inside the grid's window."""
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


def train(accounts, trades, layers=2):
    """Train the two slopes at each strength on the exact distribution.

    -> per strength: the strength, the slopes, the Ising divisor kappa, and three average scores (the trained
    circuit's ``ideal``, a random batch's ``uniform``, the lowest ``minimum``) and the chance the trained circuit gives
    a feasible batch (``ideal_feasible``); and the circuit's values, one row per strength, to bind for the sampler."""
    opening, moves, priorities = model(accounts, trades)
    x = batches(len(priorities))
    ok = feasible(opening, moves, x)
    out = {"strengths": [], "slopes": [], "kappa": [], "ideal": [], "uniform": [], "minimum": [], "ideal_feasible": []}
    rows = {f"cost{layer}": [] for layer in range(layers)} | {"mix": []}
    for strength in STRENGTHS:
        q, offset = qubo(opening, moves, priorities, strength)
        s = score(q, offset, x)
        fields, couplings, _ = ising(q, offset)
        kappa = float(max(np.abs(fields).max(), np.abs(couplings).max() if len(couplings) else 0, 1e-12))

        def energy(dgamma, dbeta):
            return float(probabilities(s, kappa, (dgamma, dbeta), layers) @ s)

        grid = [(energy(g, b), (float(g), float(b))) for g in GAMMAS for b in BETAS]
        slopes, best = _refine(energy, min(grid, key=lambda t: _level(t[0]))[1])
        out["strengths"].append(strength)
        out["slopes"].append([float(slopes[0]), float(slopes[1])])
        out["kappa"].append(kappa)
        out["ideal"].append(best)
        out["uniform"].append(float(s.mean()))
        out["minimum"].append(float(s.min()))
        out["ideal_feasible"].append(float(probabilities(s, kappa, slopes, layers)[ok].sum()))
        for key, value in values(fields, couplings, kappa, slopes, layers).items():
            rows[key].append(value)
    return {**out, **rows}


# ------------------------------------------------------------------------------------------------- the choice
def _bits(row):
    """A batch's bits in trade order: trade 0 first."""
    return "".join(str(int(v)) for v in row)


def choose(samples, accounts, trades, training):
    """Pool the batches sampled at every strength into an archive, check each against the ledger, and choose the
    feasible one of highest priority; grade the search against the answer key and against guessing.

    ``samples`` is the sampler's BitArray, one point per strength. Qiskit writes qubit 0 last, so a bitstring read as
    a binary number is the batch's row in batches(); bits are reported in trade order, trade 0 first. Results are
    summaries; no histogram is returned."""
    opening, moves, priorities = model(accounts, trades)
    n = len(priorities)
    x = batches(n)
    total = x @ priorities
    ok = feasible(opening, moves, x)
    strengths = training["strengths"]
    if tuple(samples.shape) != (len(strengths),):
        raise ValueError(f"expected samples for {len(strengths)} strengths, got the shape {tuple(samples.shape)}")
    proposed, per_strength, shots, shots_feasible = {}, [], 0, 0
    for k, strength in enumerate(strengths):
        q, offset = qubo(opening, moves, priorities, strength)
        s = score(q, offset, x)
        drawn = np.array([int(b, 2) for b in samples.get_bitstrings(k)])     # qubit 0 is the last character
        for index in drawn:
            proposed.setdefault(int(index), set()).add(k)
        shots += len(drawn)
        shots_feasible += int(ok[drawn].sum())
        lowest = int(np.argmin(s))
        per_strength.append({"strength": strength, "slopes": training["slopes"][k], "ideal": training["ideal"][k],
                             "sampled": float(s[drawn].mean()), "uniform": training["uniform"][k],
                             "minimum": training["minimum"][k], "lowest": _bits(x[lowest]),
                             "lowest_feasible": bool(ok[lowest]), "ideal_feasible": training["ideal_feasible"][k],
                             "feasible": float(ok[drawn].mean())})

    def batch(i):
        c = closing(opening, moves, x[i:i + 1])[0]
        return {"bits": _bits(x[i]), "priority": float(total[i]), "feasible": bool(ok[i]),
                "closing": c.tolist(), "short": [[a, RESOURCES[r]] for a, r in zip(*np.nonzero(c < -1e-9))]}

    def best(indices):
        good = [i for i in indices if ok[i]]
        return max(good, key=lambda i: (total[i], -x[i].sum(), -i)) if good else None

    archive = sorted(proposed)
    chosen, exact = best(archive), best(range(len(x)))
    progress = [(p["uniform"] - p["sampled"]) / (p["uniform"] - p["minimum"])
                for p in per_strength if p["uniform"] - p["minimum"] > 1e-12]
    return {
        "choice": batch(chosen) if chosen is not None else None,
        "exact_best": batch(exact),
        "found_best": chosen is not None and total[chosen] >= total[exact] - 1e-9,
        "gap": float(total[exact] - total[chosen]) if chosen is not None else None,
        "archive": [{**batch(i), "strengths": sorted(proposed[i])} for i in archive],
        "per_strength": per_strength,
        "feasible_share": shots_feasible / shots if shots else None,
        "feasible_by_chance": float(ok.mean()),
        "beats_guessing": float(np.mean(progress)) if progress else None,
        "batches": {"all": int(len(x)), "feasible": int(ok.sum()), "proposed": len(archive)},
    }
