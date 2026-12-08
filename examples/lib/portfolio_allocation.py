"""Classical pieces of 20-portfolio-allocation: the model and its rules, the QAOA circuit, its training, and the
matched comparison.

After the course notebook *Portfolio Allocation and Rebalancing* (unit 3 of three). Four fictional assets each
take 0, 1, 2 or 3 units of $100, and a holding invests exactly four units ($400). Each asset's count is written in
two bits, a one-unit bit and a two-unit bit (count = b0 + 2 b1), so the search uses eight qubits: asset a's bits are
qubits 2a and 2a + 1. Of the 256 bitstrings, 31 meet the budget. A holding's index k in Qiskit's order (bit q of k
is qubit q) has asset a's count at ``(k >> 2a) & 3``.

The menu gives each asset ``[profit, economy, rates, own_risk]`` as in the portfolio-selection example: the
covariance is ``loadings @ loadings.T + diag(own_risk ** 2)``. The notebook's four assets are that example's
STDY, GROW, UTIL and HEDG.

The rules of a case: the budget (always), a cap on STDY and GROW together (``sector_cap``; 6 is no cap), a cap on
the number of assets held (``held_cap``; 4 is no cap), rebalancing from one unit of each with $25 cash and fees
paid from it (``rebalance``, ``fee_rate`` on gross traded dollars, ``fixed_fee`` per changed asset; cash may not go
below zero), and a CVaR limit under a Gaussian or a stress-scenario model of the year.

The score is the notebook's: ``w * (1 - net profit / M) + (1 - w) * variance / V``, M = 3 sum(mu), V = 9 sum|Sigma|.
QAOA lowers it plus a budget penalty ``strength * (units - 4) ** 2``, at three weights (0, 0.5, 1) and two
strengths (weak, 0.01, and the smallest whole number above the score's range, which makes the global minimum meet
the budget). The other rules are never in the circuit: every proposed holding is checked classically.

As in the portfolio-selection example, the angles are trained classically and exactly (256 states), here by a grid
over (gamma, beta) and a local search where the notebook used COBYLA from seeded starts, and the quantum computer
only samples: one job, six circuits. Then the notebook's comparison: two local searches and random guessing at its
declared seeds 11, 29 and 47, every method graded against the exact references of all 256 holdings, which grade and
never guide. The random numbers of the classical methods come from ``rng`` below, not NumPy's, so the demo page's
copy of this module (``model.js``) repeats them exactly; the classical parts use plain floats in a fixed order for
the same reason.
"""

import math
import statistics

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector

ASSETS, MAX_UNITS, TARGET_UNITS, UNIT = 4, 3, 4, 100.0
QUBITS, HOLDINGS = 2 * ASSETS, 4 ** ASSETS
START, START_CASH = (1, 1, 1, 1), 25.0       # the rebalancing task: one unit of each, and $25 cash
WEIGHTS = (0.0, 0.5, 1.0)                    # the return weights QAOA is trained at
CASE_WEIGHT = 0.5                            # the weight of the case's own score, and of the exact minimum-score key
WEAK = 0.01                                  # the weak budget penalty
SEEDS = (11, 29, 47)                         # the notebook's, declared before any result is seen
LOCAL_STARTS, LOCAL_EVALUATIONS, POOL_EVALUATIONS, UNIFORM_DRAWS = 4, 80, 79, 3072
GRID = 41
GAMMAS = [math.pi * i / (GRID - 1) for i in range(GRID)]                    # the scaled operator's angle, 0 to pi
BETAS = [-math.pi / 2 + math.pi * j / (GRID - 1) for j in range(GRID)]      # the mixer's: a period of pi
HALVINGS = 6
RULES = ("budget", "sector", "held", "cash", "risk")
MENU = [[5.0, 3, 1, 3.0], [8.0, 8, 2, 5.0], [4.0, 1, 3, 2.0], [2.0, -4, 1, 3.0]]     # STDY, GROW, UTIL, HEDG
SCENARIOS = [[0.60, 6.0, 11.0, 5.0, 1.0],          # Expansion: [probability, one year's profit of a unit of each]
             [0.25, 3.0, 4.0, 3.0, 2.0],           # Modest growth
             [0.10, -7.0, -20.0, -4.0, 6.0],       # Joint selloff
             [0.05, -10.0, -25.0, -6.0, -3.0]]     # Broad shock
CASES = {                                          # the notebook's eight cases (section 3.7)
    "Base budget": {},
    "Sector cap": {"sector_cap": 2},
    "Gaussian risk": {"limit_risk": True, "cvar_limit": 10.0},
    "Rebalance free": {"rebalance": True, "limit_risk": True, "cvar_limit": 10.0},
    "Rebalance fees": {"rebalance": True, "fee_rate": 0.01, "fixed_fee": 1.0, "limit_risk": True, "cvar_limit": 10.0},
    "Fees + sector": {"rebalance": True, "fee_rate": 0.01, "fixed_fee": 1.0, "sector_cap": 2, "limit_risk": True,
                      "cvar_limit": 10.0},
    "Stress guardrail": {"rebalance": True, "fee_rate": 0.01, "fixed_fee": 1.0, "sector_cap": 2,
                         "risk_model": "scenario", "limit_risk": True, "cvar_limit": 30.0},
    "High fees": {"rebalance": True, "fee_rate": 0.10, "fixed_fee": 5.0, "sector_cap": 2, "limit_risk": True,
                  "cvar_limit": 10.0},
}


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _level(energy):
    """Energies are compared at 12 decimals, so exact ties go to the first in grid order, here and in model.js."""
    return round(energy, 12)


# ------------------------------------------------------------------------------------------------- the model
def model(menu):
    """The menu as (mu, sigma), checked: four rows of four finite numbers, profits at least 0 and not all 0 (the
    penalty's bound needs them), own risks at least 0. Plain lists, in a fixed order of operations."""
    if not isinstance(menu, (list, tuple)) or len(menu) != ASSETS:
        raise ValueError(f"the menu has one row per asset: {ASSETS} rows, not "
                         f"{len(menu) if isinstance(menu, (list, tuple)) else repr(menu)}")
    for a, row in enumerate(menu):
        if not isinstance(row, (list, tuple)) or len(row) != 4 or not all(_number(v) for v in row):
            raise ValueError(f"menu row {a}: four numbers, [profit, economy, rates, own_risk], not {row!r}")
        if row[0] < 0:
            raise ValueError(f"menu row {a}: a profit is at least 0, not {row[0]}")
        if row[3] < 0:
            raise ValueError(f"menu row {a}: own risk is at least 0, not {row[3]}")
    mu = [float(row[0]) for row in menu]
    if sum(mu) <= 0:
        raise ValueError("at least one asset has a profit above 0")
    sigma = [[float(menu[a][1]) * float(menu[b][1]) + float(menu[a][2]) * float(menu[b][2])
              + (float(menu[a][3]) ** 2 if a == b else 0.0) for b in range(ASSETS)] for a in range(ASSETS)]
    if sum(abs(v) for row in sigma for v in row) <= 0:
        raise ValueError("at least one asset has some risk")
    return mu, sigma


def scales(mu, sigma):
    """The notebook's fixed scales: M, the largest profit any counts could reach, and V, a bound on the variance."""
    return MAX_UNITS * sum(mu), MAX_UNITS ** 2 * sum(abs(v) for row in sigma for v in row)


def tail(confidence):
    """kappa_alpha of the Gaussian CVaR: phi(Phi^-1(alpha)) / (1 - alpha)."""
    normal = statistics.NormalDist()
    return normal.pdf(normal.inv_cdf(confidence)) / (1 - confidence)


def rules(sector_cap=6, held_cap=4, rebalance=False, fee_rate=0.0, fixed_fee=0.0, risk_model="gaussian",
          confidence=0.95, limit_risk=False, cvar_limit=10.0, scenarios=None):
    """A case's rules, checked, with its fee table: fees[a][c] is what moving asset a to count c costs."""
    for name, value, top in (("sector_cap", sector_cap, 6), ("held_cap", held_cap, ASSETS)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= top:
            raise ValueError(f"{name} is a whole number from 0 to {top}, not {value!r}")
    if not isinstance(rebalance, bool):
        raise ValueError(f"rebalance is true or false, not {rebalance!r}")
    for name, value in (("fee_rate", fee_rate), ("fixed_fee", fixed_fee)):
        if not _number(value) or value < 0:
            raise ValueError(f"{name} is a number of at least 0, not {value!r}")
    if not rebalance and (fee_rate or fixed_fee):
        raise ValueError("fees are charged only when rebalancing: rebalance is true, or the fees are 0")
    if risk_model not in ("gaussian", "scenario"):
        raise ValueError(f"risk_model is gaussian or scenario, not {risk_model!r}")
    if not _number(confidence) or not 0 < confidence < 1:
        raise ValueError(f"confidence is a number between 0 and 1, not {confidence!r}")
    if not isinstance(limit_risk, bool):
        raise ValueError(f"limit_risk is true or false, not {limit_risk!r}")
    if not _number(cvar_limit):
        raise ValueError(f"cvar_limit is a number, not {cvar_limit!r}")
    scenarios = SCENARIOS if scenarios is None else scenarios
    if not isinstance(scenarios, (list, tuple)) or not 1 <= len(scenarios) <= 8:
        raise ValueError("scenarios is a list of 1 to 8 rows")
    for s, row in enumerate(scenarios):
        if not isinstance(row, (list, tuple)) or len(row) != 1 + ASSETS or not all(_number(v) for v in row):
            raise ValueError(f"scenario {s}: five numbers, [probability, a unit's profit in each asset], not {row!r}")
        if row[0] < 0:
            raise ValueError(f"scenario {s}: a probability is at least 0, not {row[0]}")
    total = sum(float(row[0]) for row in scenarios)
    if abs(total - 1) > 1e-9:
        raise ValueError(f"the scenarios' probabilities add up to 1, not {total}")
    fees = [[(fee_rate * UNIT * abs(c - START[a]) + (fixed_fee if c != START[a] else 0.0)) if rebalance else 0.0
             for c in range(MAX_UNITS + 1)] for a in range(ASSETS)]
    return {"sector_cap": sector_cap, "held_cap": held_cap, "rebalance": rebalance, "fee_rate": float(fee_rate),
            "fixed_fee": float(fixed_fee), "risk_model": risk_model, "confidence": float(confidence),
            "limit_risk": limit_risk, "cvar_limit": float(cvar_limit), "kappa": tail(confidence),
            "probabilities": [float(row[0]) / total for row in scenarios],
            "scenarios": [[float(v) for v in row[1:]] for row in scenarios], "fees": fees,
            "wealth": UNIT * sum(START) + START_CASH if rebalance else UNIT * TARGET_UNITS}


def counts(index):
    """A holding's four counts from its index in Qiskit's order."""
    return tuple((index >> (2 * a)) & 3 for a in range(ASSETS))


def index_of(k):
    return sum(c << (2 * a) for a, c in enumerate(k))


def holding(k):
    """A holding written as its counts, STDY first: (2, 1, 0, 1) is '2101'."""
    return "".join(str(c) for c in k)


def scenario_cvar(losses, probabilities, confidence):
    """The average loss over the worst 1 - confidence of probability, taking only part of the boundary scenario."""
    order = sorted(range(len(losses)), key=lambda s: -losses[s])          # stable: ties keep their order
    remaining = tail_mass = 1 - confidence
    weighted = 0.0
    for s in order:
        take = min(probabilities[s], remaining)
        weighted += take * losses[s]
        remaining -= take
        if remaining <= 0:
            break
    return weighted / tail_mass


def record(k, mu, sigma, r, weight=CASE_WEIGHT):
    """Everything the notebook's evaluate() works out for one holding: profit, variance, fees, cash, net profit,
    score, both CVaRs, and which rules it breaks (by how much, in the rule's own units)."""
    big_m, big_v = scales(mu, sigma)
    units = 0
    mean = 0.0
    for a in range(ASSETS):
        units += k[a]
        mean += mu[a] * k[a]
    variance = 0.0
    for a in range(ASSETS):
        for b in range(ASSETS):
            variance += k[a] * sigma[a][b] * k[b]
    variance = max(variance, 0.0)
    fees = 0.0
    for a in range(ASSETS):
        fees += r["fees"][a][k[a]]
    cash = r["wealth"] - UNIT * units - fees
    net = mean - fees
    score = weight * (1 - net / big_m) + (1 - weight) * variance / big_v
    gaussian = -net + r["kappa"] * math.sqrt(variance)
    gross = []
    for row in r["scenarios"]:
        g = 0.0
        for a in range(ASSETS):
            g += row[a] * k[a]
        gross.append(g)
    scenario_mean = -fees
    for p, g in zip(r["probabilities"], gross):
        scenario_mean += p * g
    scenario = scenario_cvar([fees - g for g in gross], r["probabilities"], r["confidence"])
    cvar = scenario if r["risk_model"] == "scenario" else gaussian
    broken = {}
    if units != TARGET_UNITS:
        broken["budget"] = float(abs(units - TARGET_UNITS))
    if k[0] + k[1] > r["sector_cap"]:
        broken["sector"] = float(k[0] + k[1] - r["sector_cap"])
    held = sum(1 for c in k if c)
    if held > r["held_cap"]:
        broken["held"] = float(held - r["held_cap"])
    if cash < -1e-10:
        broken["cash"] = -cash
    if r["limit_risk"] and cvar > r["cvar_limit"] + 1e-10:
        broken["risk"] = cvar - r["cvar_limit"]
    return {"counts": tuple(k), "mean": mean, "variance": variance, "fees": fees, "cash": cash, "net_profit": net,
            "score": score, "gaussian_cvar": gaussian, "scenario_cvar": scenario, "scenario_mean": scenario_mean,
            "cvar": cvar, "broken": broken, "feasible": not broken}


def select(rows, metric="score", maximize=False):
    """The feasible rows best by ``metric``, every tie kept (within 1e-10), in order of their counts; none if no row
    is feasible: never an infeasible fallback."""
    valid = [row for row in rows if row["feasible"]]
    if not valid:
        return []
    values = [row[metric] for row in valid]
    best = max(values) if maximize else min(values)
    return sorted((row for row in valid if abs(row[metric] - best) <= 1e-10), key=lambda row: row["counts"])


# ------------------------------------------------------------------------------------------------- the circuit
def pairs():
    """Every pair of qubits, i < j, in the order the cost layer's couplings take them: all 28 are coupled."""
    return [(i, j) for i in range(QUBITS) for j in range(i + 1, QUBITS)]


def qaoa(layers=1):
    """QAOA on eight qubits: an even superposition, then per layer a cost layer (RZ on every qubit, RZZ on every
    pair) and a mixer (RX on every qubit). The angles are parameters: ``cost{l}`` holds layer l's RZ angles then its
    RZZ angles, ``mix`` each layer's RX angle. The menu, the fees, the weight and the strength reach the circuit only
    through these values, so this one circuit runs every case."""
    links = pairs()
    mix = ParameterVector("mix", layers)
    qc = QuantumCircuit(QUBITS, name="qaoa")
    qc.h(range(QUBITS))
    for layer in range(layers):
        cost = ParameterVector(f"cost{layer}", QUBITS + len(links))
        for i in range(QUBITS):
            qc.rz(cost[i], i)
        for n, (i, j) in enumerate(links):
            qc.rzz(cost[QUBITS + n], i, j)
        for i in range(QUBITS):
            qc.rx(mix[layer], i)
    return qc


def penalties(mu, sigma, r):
    """The two budget penalties: weak, and the smallest whole number above the width of the score's range,
    max((3 sum(mu) + Fmax) / M, 9 sum|Sigma| / V), which makes every global minimum meet the budget. -> (weak,
    sufficient, width)."""
    big_m, big_v = scales(mu, sigma)
    fmax = sum(max(row) for row in r["fees"])
    width = max((MAX_UNITS * sum(mu) + fmax) / big_m, MAX_UNITS ** 2 * sum(abs(v) for row in sigma for v in row) / big_v)
    return WEAK, float(math.floor(width) + 1), width


def scores(mu, sigma, r, weight, strength):
    """The penalised score QAOA lowers, of every holding in index order: the case's score at ``weight`` plus
    ``strength * (units - 4) ** 2``. Only fees, the budget and the weight enter it; the other rules never do."""
    out = []
    for index in range(HOLDINGS):
        k = counts(index)
        units = sum(k)
        out.append(record(k, mu, sigma, r, weight)["score"] + strength * (units - TARGET_UNITS) ** 2)
    return out


def ising(s):
    """The fields, couplings (in the order of pairs()) and offset of a score of every holding, Z = +1 on bit 0. The
    score is quadratic in the bits, so these reproduce it exactly (a test checks)."""
    fields, couplings, offset = [], [], 0.0
    for index in range(HOLDINGS):
        offset += s[index]
    offset /= HOLDINGS
    for i in range(QUBITS):
        t = 0.0
        for index in range(HOLDINGS):
            t += s[index] * (1 - 2 * ((index >> i) & 1))
        fields.append(t / HOLDINGS)
    for i, j in pairs():
        t = 0.0
        for index in range(HOLDINGS):
            t += s[index] * (1 - 2 * ((index >> i) & 1)) * (1 - 2 * ((index >> j) & 1))
        couplings.append(t / HOLDINGS)
    return fields, couplings, offset


def divisor(fields, couplings):
    """kappa: the largest coefficient, which the notebook divides the operator by to keep the angles in range."""
    return max(max(abs(v) for v in fields), max(abs(v) for v in couplings), 1e-12)


def values(fields, couplings, kappa, gamma, beta):
    """The circuit's parameter values: the cost layer is exp(-i gamma H / kappa), the mixer exp(-i beta X) on every
    qubit. RZ(t) is exp(-i t Z / 2) and RX(t) exp(-i t X / 2), hence the factors of 2."""
    return {"cost0": [2 * gamma * a / kappa for a in fields] + [2 * gamma * c / kappa for c in couplings],
            "mix": [2 * beta]}


def probabilities(s, kappa, gamma, beta):
    """The exact distribution the circuit gives, from the score of every holding (the offset is a global phase)."""
    s = np.asarray(s, dtype=float)
    state = np.full(HOLDINGS, 1 / math.sqrt(HOLDINGS), dtype=complex) * np.exp(-1j * gamma / kappa * s)
    c, sn = math.cos(beta), -1j * math.sin(beta)
    for q in range(QUBITS):
        view = state.reshape(-1, 2, 2 ** q)
        low, high = view[:, 0, :].copy(), view[:, 1, :].copy()
        view[:, 0, :] = c * low + sn * high
        view[:, 1, :] = sn * low + c * high
    return np.abs(state) ** 2


def _refine(energy, start):
    """A local search from the best grid cell: move to the best of the eight neighbours (each angle one step either
    way, diagonals too) until none is better, then halve the steps, six times. Stays inside the grid's window."""
    step_g, step_b = GAMMAS[1] - GAMMAS[0], BETAS[1] - BETAS[0]
    here, best = start, energy(*start)
    count = 1
    for _ in range(HALVINGS + 1):
        while True:
            moves = [(min(GAMMAS[-1], max(GAMMAS[0], here[0] + a * step_g)),
                      min(BETAS[-1], max(BETAS[0], here[1] + b * step_b)))
                     for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
            found = None
            for m in moves:
                e = energy(*m)
                count += 1
                if found is None or _level(e) < _level(found[0]):
                    found = (e, m)
            if _level(found[0]) < _level(best):
                best, here = found
            else:
                break
        step_g, step_b = step_g / 2, step_b / 2
    return here, best, count


def train(menu, layers=1, **case):
    """Train (gamma, beta) of each circuit on its exact distribution: three weights at the weak penalty, then the
    same three at the sufficient one. -> per circuit: the weight, the penalty and its strength, the angles, kappa, the
    number of exact simulations the training took, the trained circuit's average score (``ideal``), a random
    holding's (``uniform``) and the lowest (``minimum``), and the chance the circuit meets the budget; and the values
    to bind, one row per circuit (``cost0``, ``mix``).

    ``case`` is the case's rules (the arguments of rules()). Only the fees reach the score; every rule is checked
    here all the same, so a case the module refuses stops the run before the quantum task."""
    if layers != 1:
        raise ValueError("the notebook's circuit has one layer")
    mu, sigma = model(menu)
    rules(**case)
    r = rules(rebalance=case.get("rebalance", False), fee_rate=case.get("fee_rate", 0.0),
              fixed_fee=case.get("fixed_fee", 0.0))
    weak, sufficient, width = penalties(mu, sigma, r)
    on_budget = np.array([sum(counts(index)) == TARGET_UNITS for index in range(HOLDINGS)])
    out = {"strengths": {"weak": weak, "sufficient": sufficient, "width": width}, "fees": r["fees"], "circuits": [],
           "cost0": [], "mix": []}
    for penalty, strength in (("weak", weak), ("sufficient", sufficient)):
        for weight in WEIGHTS:
            s = scores(mu, sigma, r, weight, strength)
            fields, couplings, _ = ising(s)
            kappa = divisor(fields, couplings)
            s_arr = np.asarray(s)

            def energy(gamma, beta):
                return float(probabilities(s_arr, kappa, gamma, beta) @ s_arr)

            grid = [(energy(g, b), (g, b)) for g in GAMMAS for b in BETAS]
            start = min(grid, key=lambda t: _level(t[0]))[1]
            (gamma, beta), best, refined = _refine(energy, start)
            p = probabilities(s_arr, kappa, gamma, beta)
            out["circuits"].append({
                "weight": weight, "penalty": penalty, "strength": strength, "gamma": float(gamma), "beta": float(beta),
                "kappa": kappa, "simulations": len(grid) + refined, "ideal": best, "uniform": float(s_arr.mean()),
                "minimum": float(s_arr.min()), "budget_ideal": float(p[on_budget].sum())})
            for key, value in values(fields, couplings, kappa, gamma, beta).items():
                out[key].append(value)
    return out


# ------------------------------------------------------------------------------------------------- the rivals
def rng(seed):
    """A small seeded random source (Park and Miller's), the same here and in model.js: floats in (0, 1)."""
    state = [seed % 2147483647 or 1]

    def rand():
        state[0] = state[0] * 16807 % 2147483647
        return state[0] / 2147483647

    return rand


def _pick(rand, n):
    return min(n - 1, int(rand() * n))


def budget_start(rand):
    """The notebook's starting rule: four times, add a unit to an asset chosen among those below three units."""
    k = [0] * ASSETS
    for _ in range(TARGET_UNITS):
        available = [a for a in range(ASSETS) if k[a] < MAX_UNITS]
        k[available[_pick(rand, len(available))]] += 1
    return tuple(k)


def transfers(k):
    """The holdings one move of a unit from one asset to another away; each keeps the budget. In order of counts."""
    found = []
    for i in range(ASSETS):
        for j in range(ASSETS):
            if i != j and k[i] > 0 and k[j] < MAX_UNITS:
                nxt = list(k)
                nxt[i] -= 1
                nxt[j] += 1
                found.append(tuple(nxt))
    return sorted(found)


def _shuffle(items, rand):
    for i in range(len(items) - 1, 0, -1):
        j = _pick(rand, i + 1)
        items[i], items[j] = items[j], items[i]
    return items


def _rank(row):
    """Feasible beats infeasible; then fewer rules broken, then by less; then a lower score."""
    return (not row["feasible"], len(row["broken"]), sum(row["broken"].values()), row["score"])


def local_search(mu, sigma, r, seed, weight=CASE_WEIGHT, starts=LOCAL_STARTS, budget=LOCAL_EVALUATIONS):
    """The notebook's local search (section 3.7): from a random holding on the budget, move to the best transfer
    while it is strictly better, else start again; four starts or ``budget`` evaluations. It never sees the answer
    key. -> (archive of the holdings it evaluated, the evaluations in order)."""
    rand = rng(seed)
    archive, events = {}, []

    def visit(k):
        row = record(k, mu, sigma, r, weight)
        archive[k] = row
        events.append(k)
        return row

    for _ in range(starts):
        if len(events) >= budget:
            break
        current = visit(budget_start(rand))
        while len(events) < budget:
            candidates = []
            for k in _shuffle(transfers(current["counts"]), rand):
                if len(events) >= budget:
                    break
                candidates.append(visit(k))
            if not candidates:
                break
            best = min(candidates, key=lambda row: (_rank(row), row["counts"]))
            if _rank(best) >= _rank(current):
                break
            current = best
    return archive, events


def uniform(seed, draws=UNIFORM_DRAWS):
    """Random guessing: ``draws`` bitstrings, each of the 256 equally likely. -> their indices."""
    rand = rng(seed)
    return [_pick(rand, HOLDINGS) for _ in range(draws)]


# ------------------------------------------------------------------------------------------------- the comparison
def _summary(method, seed, rows, exact, proposals, feasible_proposals, work):
    """One method's result graded against the exact references: its best feasible holdings by score and by net
    profit (every tie), and how far each is from the exact best. A gap is None when it found nothing feasible."""
    by_score, by_profit = select(rows), select(rows, "net_profit", maximize=True)
    exact_score, exact_profit = exact["score_rows"], exact["profit_rows"]
    return {
        "method": method, "seed": seed, "found": bool(by_score),
        "score_best": [holding(row["counts"]) for row in by_score],
        "profit_best": [holding(row["counts"]) for row in by_profit],
        "score_gap": by_score[0]["score"] - exact_score[0]["score"] if by_score and exact_score else None,
        "profit_gap": exact_profit[0]["net_profit"] - by_profit[0]["net_profit"] if by_profit and exact_profit else None,
        "proposals": proposals, "feasible_proposals": feasible_proposals,
        "distinct": len(rows), "feasible_distinct": sum(1 for row in rows if row["feasible"]),
        "archive": [holding(row["counts"]) for row in sorted(rows, key=lambda row: row["counts"])],
        "work": work,
    }


def compare(samples, menu, training, sector_cap=6, held_cap=4, rebalance=False, fee_rate=0.0, fixed_fee=0.0,
            risk_model="gaussian", confidence=0.95, limit_risk=False, cvar_limit=10.0, scenarios=None):
    """The notebook's matched comparison (section 3.7) for one case: QAOA's proposals at each penalty (three
    weights pooled), the two local searches and random guessing at each declared seed, all graded against the
    exact references of every holding, which are built from the same rules and never guide a search.

    ``samples`` is the sampler's BitArray, one point per circuit (weak 0, 0.5, 1, then sufficient 0, 0.5, 1).
    Qiskit writes qubit 0 last, so a bitstring read as a binary number is the holding's index. Results are
    summaries: which holdings each method proposed, never how often."""
    mu, sigma = model(menu)
    r = rules(sector_cap, held_cap, rebalance, fee_rate, fixed_fee, risk_model, confidence, limit_risk, cvar_limit,
              scenarios)
    trained = rules(rebalance=rebalance, fee_rate=fee_rate, fixed_fee=fixed_fee)
    if training.get("fees") != r["fees"]:
        raise ValueError("the training was for other fees")
    circuits = training["circuits"]
    if tuple(samples.shape) != (len(circuits),):
        raise ValueError(f"expected samples for {len(circuits)} circuits, got the shape {tuple(samples.shape)}")

    every = [record(counts(index), mu, sigma, r) for index in range(HOLDINGS)]
    exact = {"score_rows": select(every), "profit_rows": select(every, "net_profit", maximize=True)}
    strengths = training["strengths"]

    per_circuit, proposed, pools = [], {}, {"weak": [], "sufficient": []}
    for c, info in enumerate(circuits):
        s = scores(mu, sigma, trained, info["weight"], info["strength"])
        drawn = [int(b, 2) for b in samples.get_bitstrings(c)]      # qubit 0 is the last character: bit 0 of k
        pools[info["penalty"]].extend(drawn)
        broken = {rule: 0 for rule in RULES}
        for index in drawn:
            proposed.setdefault(index, set()).add(c)
            for rule in every[index]["broken"]:
                broken[rule] += 1
        sampled = [s[index] for index in drawn]
        per_circuit.append({
            "weight": info["weight"], "penalty": info["penalty"], "strength": info["strength"],
            "gamma": info["gamma"], "beta": info["beta"], "kappa": info["kappa"], "simulations": info["simulations"],
            "ideal": info["ideal"], "sampled": sum(sampled) / len(sampled), "best_sampled": min(sampled),
            "uniform": info["uniform"], "minimum": info["minimum"], "budget_ideal": info["budget_ideal"],
            "budget_share": sum(1 for index in drawn if sum(counts(index)) == TARGET_UNITS) / len(drawn),
            "feasible_share": sum(1 for index in drawn if every[index]["feasible"]) / len(drawn),
            "broken": broken, "shots": len(drawn)})

    methods = []
    for penalty in ("weak", "sufficient"):
        drawn = pools[penalty]
        rows = [every[index] for index in sorted(set(drawn))]
        simulations = sum(c["simulations"] for c in circuits if c["penalty"] == penalty)
        methods.append(_summary(f"QAOA {penalty}", None, rows, exact, len(drawn),
                                sum(1 for index in drawn if every[index]["feasible"]),
                                {"simulations": simulations, "shots": len(drawn), "evaluations": len(rows)}))
    for seed in SEEDS:
        archive, events = local_search(mu, sigma, r, seed)
        rows = [archive[k] for k in sorted(archive)]
        methods.append(_summary("Local 80", seed, rows, exact, len(events),
                                sum(1 for k in events if archive[k]["feasible"]), {"evaluations": len(events)}))
        visited, steps, feasible_steps = set(), 0, 0
        for n, weight in enumerate(WEIGHTS):
            found, path = local_search(mu, sigma, r, seed + 100 * n, weight, budget=POOL_EVALUATIONS)
            visited |= set(found)
            steps += len(path)
            feasible_steps += sum(1 for k in path if found[k]["feasible"])
        rows = [record(k, mu, sigma, r) for k in sorted(visited)]          # each again at the case's own weight
        methods.append(_summary("Local grid 237", seed, rows, exact, steps, feasible_steps,
                                {"evaluations": steps + len(rows)}))
        drawn = uniform(seed + 200000)
        rows = [every[index] for index in sorted(set(drawn))]
        methods.append(_summary("Uniform 3072", seed, rows, exact, len(drawn),
                                sum(1 for index in drawn if every[index]["feasible"]),
                                {"draws": len(drawn), "evaluations": len(rows)}))

    def brief(row):
        return {"holding": holding(row["counts"]), "net_profit": row["net_profit"], "variance": row["variance"],
                "cvar": row["cvar"], "score": row["score"], "cash": row["cash"], "fees": row["fees"]}

    progress = [(p["uniform"] - p["sampled"]) / (p["uniform"] - p["minimum"])
                for p in per_circuit if p["uniform"] - p["minimum"] > 1e-12]
    strong = [p for p in per_circuit if p["penalty"] == "sufficient"]
    budget_share = sum(p["budget_share"] * p["shots"] for p in strong) / sum(p["shots"] for p in strong)
    on_budget = sum(1 for index in range(HOLDINGS) if sum(counts(index)) == TARGET_UNITS)
    return {
        "exact": {"feasible": sum(1 for row in every if row["feasible"]),
                  "score_best": [brief(row) for row in exact["score_rows"]],
                  "profit_best": [brief(row) for row in exact["profit_rows"]]},
        "strengths": strengths,
        "methods": methods,
        "per_circuit": per_circuit,
        "archive": [{"holding": holding(counts(index)), "circuits": sorted(proposed[index]),
                     "feasible": every[index]["feasible"], "broken": sorted(every[index]["broken"])}
                    for index in sorted(proposed, key=lambda i: counts(i))],
        "beats_guessing": sum(progress) / len(progress) if progress else None,
        "budget_share": budget_share,
        "budget_by_chance": on_budget / HOLDINGS,
        "budget_margin": budget_share - on_budget / HOLDINGS,
    }
