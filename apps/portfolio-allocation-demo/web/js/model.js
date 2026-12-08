// The mathematics of the portfolio-allocation workload, for drawing it. It follows the workload's own module line
// for line, in the same order of operations, so the page trains, compares and grades exactly as the workload does,
// and can grade the same proposals again under new rules without a new run.
//
// Four assets each take 0 to 3 units of $100, and a holding invests exactly four units ($400). Asset a's count is
// written in two bits, qubits 2a (one unit) and 2a + 1 (two units): eight qubits, 256 holdings, 31 on the budget.
// A holding's index k (bit q of k is qubit q, Qiskit's order) has asset a's count at (k >> 2a) & 3.
// The score at return weight w is  w (1 - net profit / M) + (1 - w) variance / V,  M = 3 sum(mu), V = 9 sum|Sigma|.
// QAOA lowers it plus a budget penalty, strength * (units - 4)^2, at three weights and two strengths; the other rules
// are checked on every holding afterwards.

export const ASSETS = 4, MAX_UNITS = 3, TARGET_UNITS = 4, UNIT = 100;
export const QUBITS = 2 * ASSETS, HOLDINGS = 4 ** ASSETS;
export const START = [1, 1, 1, 1], START_CASH = 25;
export const WEIGHTS = [0, 0.5, 1];
export const CASE_WEIGHT = 0.5;
export const WEAK = 0.01;
export const SEEDS = [11, 29, 47];
export const LOCAL_STARTS = 4, LOCAL_EVALUATIONS = 80, POOL_EVALUATIONS = 79, UNIFORM_DRAWS = 3072;
export const GRID = 41;
export const GAMMAS = Array.from({ length: GRID }, (_, i) => Math.PI * i / (GRID - 1));
export const BETAS = Array.from({ length: GRID }, (_, j) => -Math.PI / 2 + Math.PI * j / (GRID - 1));
const HALVINGS = 6;
export const RULES = ['budget', 'sector', 'held', 'cash', 'risk'];
// kappa of the Gaussian CVaR, phi(Phi^-1(alpha)) / (1 - alpha), at the three levels the page offers (the module's)
export const KAPPA = { 0.9: 1.7549833193248678, 0.95: 2.062712807507429, 0.99: 2.665214220345806 };
// Phi^-1(alpha): how many standard deviations past the mean loss the worst tail begins
export const Z = { 0.9: 1.2815515655446008, 0.95: 1.6448536269514715, 0.99: 2.3263478740408408 };
export const NAMES = ['STDY', 'GROW', 'UTIL', 'HEDG'];
export const MENU = [[5, 3, 1, 3], [8, 8, 2, 5], [4, 1, 3, 2], [2, -4, 1, 3]];
export const SCENARIOS = [[0.60, 6, 11, 5, 1], [0.25, 3, 4, 3, 2], [0.10, -7, -20, -4, 6], [0.05, -10, -25, -6, -3]];
export const SCENARIO_NAMES = ['Expansion', 'Modest growth', 'Joint selloff', 'Broad shock'];
export const CASE = {                       // the rules of a case, when none are given
  sector_cap: 6, held_cap: 4, rebalance: false, fee_rate: 0, fixed_fee: 0, risk_model: 'gaussian',
  confidence: 0.95, limit_risk: false, cvar_limit: 10, scenarios: SCENARIOS,
};

// ------------------------------------------------------------------------------------------ the model
export function model(menu) {
  const mu = menu.map((row) => row[0]);
  const sigma = menu.map((ra, a) => menu.map((rb, b) => ra[1] * rb[1] + ra[2] * rb[2] + (a === b ? ra[3] ** 2 : 0)));
  return { mu, sigma };
}

export function scales(mu, sigma) {
  let total = 0, abs = 0;
  for (const v of mu) total += v;
  for (const row of sigma) for (const v of row) abs += Math.abs(v);
  return [MAX_UNITS * total, MAX_UNITS ** 2 * abs];
}

// A case's rules, with its fee table: fees[a][c] is what moving asset a to count c costs.
export function rules(given = {}) {
  const c = { ...CASE, ...given };
  let total = 0;
  for (const row of c.scenarios) total += row[0];
  const fees = START.map((s) => [0, 1, 2, 3].map((n) => (c.rebalance
    ? c.fee_rate * UNIT * Math.abs(n - s) + (n !== s ? c.fixed_fee : 0) : 0)));
  return {
    ...c, kappa: KAPPA[c.confidence], fees,
    probabilities: c.scenarios.map((row) => row[0] / total), scenarioRows: c.scenarios.map((row) => row.slice(1)),
    wealth: c.rebalance ? UNIT * 4 + START_CASH : UNIT * TARGET_UNITS,
  };
}

export const counts = (index) => [0, 1, 2, 3].map((a) => (index >> (2 * a)) & 3);
export const indexOf = (k) => k.reduce((t, c, a) => t + (c << (2 * a)), 0);
export const holding = (k) => k.join('');                     // (2, 1, 0, 1) is '2101', STDY first
export const bitsOf = (index) => Array.from({ length: QUBITS }, (_, q) => (index >> q) & 1);   // logical order A0 A1 B0 …
export const qiskitLabel = (index) => bitsOf(index).reverse().join('');          // qubit 0 on the right
export const byCounts = (a, b) => { for (let i = 0; i < ASSETS; i++) if (a[i] !== b[i]) return a[i] - b[i]; return 0; };

export function scenarioCvar(losses, probabilities, confidence) {
  const order = losses.map((_, s) => s).sort((x, y) => losses[y] - losses[x] || x - y);
  let remaining = 1 - confidence;
  const tailMass = remaining;
  let weighted = 0;
  for (const s of order) {
    const take = Math.min(probabilities[s], remaining);
    weighted += take * losses[s];
    remaining -= take;
    if (remaining <= 0) break;
  }
  return weighted / tailMass;
}

// Everything the notebook's evaluate() works out for one holding (k is its four counts).
export function record(k, mu, sigma, r, weight = CASE_WEIGHT) {
  const [bigM, bigV] = scales(mu, sigma);
  let units = 0, mean = 0;
  for (let a = 0; a < ASSETS; a++) { units += k[a]; mean += mu[a] * k[a]; }
  let variance = 0;
  for (let a = 0; a < ASSETS; a++) for (let b = 0; b < ASSETS; b++) variance += k[a] * sigma[a][b] * k[b];
  variance = Math.max(variance, 0);
  let fees = 0;
  for (let a = 0; a < ASSETS; a++) fees += r.fees[a][k[a]];
  const cash = r.wealth - UNIT * units - fees;
  const net = mean - fees;
  const score = weight * (1 - net / bigM) + (1 - weight) * variance / bigV;
  const gaussian = -net + r.kappa * Math.sqrt(variance);
  const gross = r.scenarioRows.map((row) => { let g = 0; for (let a = 0; a < ASSETS; a++) g += row[a] * k[a]; return g; });
  let scenarioMean = -fees;
  gross.forEach((g, s) => { scenarioMean += r.probabilities[s] * g; });
  const scenario = scenarioCvar(gross.map((g) => fees - g), r.probabilities, r.confidence);
  const cvar = r.risk_model === 'scenario' ? scenario : gaussian;
  const broken = {};
  if (units !== TARGET_UNITS) broken.budget = Math.abs(units - TARGET_UNITS);
  if (k[0] + k[1] > r.sector_cap) broken.sector = k[0] + k[1] - r.sector_cap;
  const held = k.filter((c) => c).length;
  if (held > r.held_cap) broken.held = held - r.held_cap;
  if (cash < -1e-10) broken.cash = -cash;
  if (r.limit_risk && cvar > r.cvar_limit + 1e-10) broken.risk = cvar - r.cvar_limit;
  return { counts: k.slice(), units, mean, variance, fees, cash, net_profit: net, score, gaussian_cvar: gaussian,
    scenario_cvar: scenario, scenario_mean: scenarioMean, gross, cvar, broken, feasible: !Object.keys(broken).length };
}

export function every(menu, given) {
  const { mu, sigma } = model(menu), r = rules(given);
  return Array.from({ length: HOLDINGS }, (_, i) => record(counts(i), mu, sigma, r));
}

// The feasible rows best by metric, every tie kept (within 1e-10), in order of their counts; none if none is feasible.
export function select(rows, metric = 'score', maximize = false) {
  const valid = rows.filter((row) => row.feasible);
  if (!valid.length) return [];
  let best = valid[0][metric];
  for (const row of valid) best = maximize ? Math.max(best, row[metric]) : Math.min(best, row[metric]);
  return valid.filter((row) => Math.abs(row[metric] - best) <= 1e-10).sort((a, b) => byCounts(a.counts, b.counts));
}

// ------------------------------------------------------------------------------------------ the circuit
export function pairs() {
  const out = [];
  for (let i = 0; i < QUBITS; i++) for (let j = i + 1; j < QUBITS; j++) out.push([i, j]);
  return out;
}

export function penalties(mu, sigma, r) {
  const [bigM, bigV] = scales(mu, sigma);
  let fmax = 0, total = 0, abs = 0;
  for (const row of r.fees) fmax += Math.max(...row);
  for (const v of mu) total += v;
  for (const row of sigma) for (const v of row) abs += Math.abs(v);
  const width = Math.max((MAX_UNITS * total + fmax) / bigM, MAX_UNITS ** 2 * abs / bigV);
  return { weak: WEAK, sufficient: Math.floor(width) + 1, width };
}

export function scores(mu, sigma, r, weight, strength) {
  const out = new Float64Array(HOLDINGS);
  for (let i = 0; i < HOLDINGS; i++) {
    const k = counts(i);
    const units = k[0] + k[1] + k[2] + k[3];
    out[i] = record(k, mu, sigma, r, weight).score + strength * (units - TARGET_UNITS) ** 2;
  }
  return out;
}

// The fields, couplings (in the order of pairs()) and offset of a score of every holding, Z = +1 on bit 0.
export function ising(s) {
  let offset = 0;
  for (let i = 0; i < HOLDINGS; i++) offset += s[i];
  offset /= HOLDINGS;
  const fields = [];
  for (let q = 0; q < QUBITS; q++) {
    let t = 0;
    for (let i = 0; i < HOLDINGS; i++) t += s[i] * (1 - 2 * ((i >> q) & 1));
    fields.push(t / HOLDINGS);
  }
  const couplings = pairs().map(([p, q]) => {
    let t = 0;
    for (let i = 0; i < HOLDINGS; i++) t += s[i] * (1 - 2 * ((i >> p) & 1)) * (1 - 2 * ((i >> q) & 1));
    return t / HOLDINGS;
  });
  return { fields, couplings, offset };
}

export function divisor(fields, couplings) {
  return Math.max(Math.max(...fields.map(Math.abs)), Math.max(...couplings.map(Math.abs)), 1e-12);
}

// The exact distribution of the circuit: exp(-i gamma s / kappa) on the even superposition, then exp(-i beta X).
export function probabilities(s, kappa, gamma, beta) {
  const re = new Float64Array(HOLDINGS), im = new Float64Array(HOLDINGS), amp = 1 / Math.sqrt(HOLDINGS);
  for (let k = 0; k < HOLDINGS; k++) { const a = -gamma / kappa * s[k]; re[k] = amp * Math.cos(a); im[k] = amp * Math.sin(a); }
  const c = Math.cos(beta), sn = Math.sin(beta);
  for (let q = 0; q < QUBITS; q++) {
    const bit = 1 << q;
    for (let k = 0; k < HOLDINGS; k++) {
      if (k & bit) continue;
      const j = k | bit, r0 = re[k], i0 = im[k], r1 = re[j], i1 = im[j];
      re[k] = c * r0 + sn * i1; im[k] = c * i0 - sn * r1;
      re[j] = c * r1 + sn * i0; im[j] = c * i1 - sn * r0;
    }
  }
  const p = new Float64Array(HOLDINGS);
  for (let k = 0; k < HOLDINGS; k++) p[k] = re[k] * re[k] + im[k] * im[k];
  return p;
}

// Energies are compared at 12 decimals, so exact ties go to the first in grid order, as in the workload's module.
const level = (e) => Math.round(e * 1e12) / 1e12;
const dot = (a, b) => { let t = 0; for (let k = 0; k < a.length; k++) t += a[k] * b[k]; return t; };

function refine(energy, start) {
  let stepG = GAMMAS[1] - GAMMAS[0], stepB = BETAS[1] - BETAS[0];
  let here = start, best = energy(...start), count = 1;
  for (let h = 0; h <= HALVINGS; h++) {
    for (;;) {
      let found = null;
      for (const a of [-1, 0, 1]) for (const b of [-1, 0, 1]) {
        if (!a && !b) continue;
        const m = [Math.min(GAMMAS[GRID - 1], Math.max(GAMMAS[0], here[0] + a * stepG)),
          Math.min(BETAS[GRID - 1], Math.max(BETAS[0], here[1] + b * stepB))];
        const e = energy(...m);
        count++;
        if (!found || level(e) < level(found[0])) found = [e, m];
      }
      if (level(found[0]) < level(best)) { best = found[0]; here = found[1]; } else break;
    }
    stepG /= 2; stepB /= 2;
  }
  return { at: here, best, count };
}

const onBudget = Array.from({ length: HOLDINGS }, (_, i) => counts(i).reduce((a, b) => a + b, 0) === TARGET_UNITS);

// One circuit's training: the landscape of the grid, the angles kept, and its averages.
export function trainCircuit(mu, sigma, r, weight, strength) {
  const s = scores(mu, sigma, r, weight, strength), { fields, couplings } = ising(s), kappa = divisor(fields, couplings);
  const energy = (g, b) => dot(probabilities(s, kappa, g, b), s);
  const grid = GAMMAS.map((g) => BETAS.map((b) => energy(g, b)));
  let start = null, low = Infinity;
  GAMMAS.forEach((g, i) => BETAS.forEach((b, j) => { if (level(grid[i][j]) < low) { low = level(grid[i][j]); start = [g, b]; } }));
  const { at, best, count } = refine(energy, start);
  const p = probabilities(s, kappa, at[0], at[1]);
  let mean = 0, minimum = Infinity, budget = 0;
  for (let k = 0; k < HOLDINGS; k++) { mean += s[k]; minimum = Math.min(minimum, s[k]); if (onBudget[k]) budget += p[k]; }
  return { weight, strength, gamma: at[0], beta: at[1], kappa, grid, gridBest: start, simulations: GRID * GRID + count,
    ideal: best, uniform: mean / HOLDINGS, minimum, budget_ideal: budget, s, p, fields, couplings };
}

// The six circuits: three weights at the weak penalty, then at the sufficient one. Only the fees reach the score.
export function train(menu, given = {}) {
  const { mu, sigma } = model(menu);
  const r = rules({ rebalance: !!given.rebalance, fee_rate: given.fee_rate || 0, fixed_fee: given.fixed_fee || 0 });
  const strengths = penalties(mu, sigma, r), circuits = [];
  for (const [penalty, strength] of [['weak', strengths.weak], ['sufficient', strengths.sufficient]]) {
    for (const w of WEIGHTS) circuits.push({ penalty, ...trainCircuit(mu, sigma, r, w, strength) });
  }
  return { strengths, fees: r.fees, circuits };
}

// ------------------------------------------------------------------------------------------ the rivals
// A small seeded random source (Park and Miller's), the same here and in the workload's module.
export function rng(seed) {
  let s = seed % 2147483647 || 1;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}
const pick = (rand, n) => Math.min(n - 1, Math.floor(rand() * n));

export function budgetStart(rand) {
  const k = [0, 0, 0, 0];
  for (let u = 0; u < TARGET_UNITS; u++) {
    const available = [0, 1, 2, 3].filter((a) => k[a] < MAX_UNITS);
    k[available[pick(rand, available.length)]] += 1;
  }
  return k;
}

export function transfers(k) {
  const found = [];
  for (let i = 0; i < ASSETS; i++) for (let j = 0; j < ASSETS; j++) {
    if (i !== j && k[i] > 0 && k[j] < MAX_UNITS) { const nxt = k.slice(); nxt[i] -= 1; nxt[j] += 1; found.push(nxt); }
  }
  return found.sort(byCounts);
}

function shuffle(items, rand) {
  for (let i = items.length - 1; i > 0; i--) { const j = pick(rand, i + 1); [items[i], items[j]] = [items[j], items[i]]; }
  return items;
}

// Feasible beats infeasible; then fewer rules broken, then by less; then a lower score.
function rank(row) {
  let total = 0;
  for (const v of Object.values(row.broken)) total += v;
  return [row.feasible ? 0 : 1, Object.keys(row.broken).length, total, row.score];
}
function compareRanks(a, b) { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; return 0; }

// The notebook's local search: from a random holding on the budget, move to the best transfer while it is strictly
// better, else start again. -> { archive: Map(holding -> row), events: [counts] }
export function localSearch(mu, sigma, r, seed, weight = CASE_WEIGHT, starts = LOCAL_STARTS, budget = LOCAL_EVALUATIONS) {
  const rand = rng(seed), archive = new Map(), events = [];
  const visit = (k) => { const row = record(k, mu, sigma, r, weight); archive.set(holding(k), row); events.push(k); return row; };
  for (let s = 0; s < starts; s++) {
    if (events.length >= budget) break;
    let current = visit(budgetStart(rand));
    while (events.length < budget) {
      const candidates = [];
      for (const k of shuffle(transfers(current.counts), rand)) {
        if (events.length >= budget) break;
        candidates.push(visit(k));
      }
      if (!candidates.length) break;
      let best = candidates[0];
      for (const row of candidates) {
        const c = compareRanks(rank(row), rank(best));
        if (c < 0 || (c === 0 && byCounts(row.counts, best.counts) < 0)) best = row;
      }
      if (compareRanks(rank(best), rank(current)) >= 0) break;
      current = best;
    }
  }
  return { archive, events };
}

export function uniform(seed, draws = UNIFORM_DRAWS) {
  const rand = rng(seed);
  return Array.from({ length: draws }, () => pick(rand, HOLDINGS));
}

// ------------------------------------------------------------------------------------------ the comparison
function summary(method, seed, rows, exact, proposals, feasibleProposals, work) {
  const byScore = select(rows), byProfit = select(rows, 'net_profit', true);
  return {
    method, seed, found: !!byScore.length,
    score_best: byScore.map((row) => holding(row.counts)), profit_best: byProfit.map((row) => holding(row.counts)),
    score_gap: byScore.length && exact.score.length ? byScore[0].score - exact.score[0].score : null,
    profit_gap: byProfit.length && exact.profit.length ? exact.profit[0].net_profit - byProfit[0].net_profit : null,
    proposals, feasible_proposals: feasibleProposals,
    distinct: rows.length, feasible_distinct: rows.filter((row) => row.feasible).length,
    archive: rows.slice().sort((a, b) => byCounts(a.counts, b.counts)).map((row) => holding(row.counts)), work,
  };
}
const brief = (row) => ({ holding: holding(row.counts), net_profit: row.net_profit, variance: row.variance, cvar: row.cvar,
  score: row.score, cash: row.cash, fees: row.fees });

// The classical rivals and the exact references of a case. Shaped like the workload's outputs.
export function rivals(menu, given) {
  const { mu, sigma } = model(menu), r = rules(given), all = every(menu, given);
  const exact = { score: select(all), profit: select(all, 'net_profit', true) };
  const methods = [];
  for (const seed of SEEDS) {
    const { archive, events } = localSearch(mu, sigma, r, seed);
    const rows = [...archive.values()].sort((a, b) => byCounts(a.counts, b.counts));
    methods.push(summary('Local 80', seed, rows, exact, events.length,
      events.filter((k) => archive.get(holding(k)).feasible).length, { evaluations: events.length }));
    const visited = new Map();
    let steps = 0, feasibleSteps = 0;
    WEIGHTS.forEach((w, n) => {
      const found = localSearch(mu, sigma, r, seed + 100 * n, w, LOCAL_STARTS, POOL_EVALUATIONS);
      for (const [h, row] of found.archive) visited.set(h, row.counts);
      steps += found.events.length;
      feasibleSteps += found.events.filter((k) => found.archive.get(holding(k)).feasible).length;
    });
    const pool = [...visited.values()].sort(byCounts).map((k) => record(k, mu, sigma, r));
    methods.push(summary('Local grid 237', seed, pool, exact, steps, feasibleSteps, { evaluations: steps + pool.length }));
    const drawn = uniform(seed + 200000), seen = [...new Set(drawn)].sort((a, b) => byCounts(counts(a), counts(b)));
    methods.push(summary('Uniform 3072', seed, seen.map((i) => all[i]), exact, drawn.length,
      drawn.filter((i) => all[i].feasible).length, { draws: drawn.length, evaluations: seen.length }));
  }
  return { all, exact, methods };
}

// QAOA's two pools, graded under a case's rules. ``proposed`` maps each holding's index to the circuits (0-5) that
// proposed it; ``draws`` (the circuits' shots, by index) when they are known, for the shares of shots.
export function grade(menu, given, training, proposed, draws = null) {
  const { all, exact, methods } = rivals(menu, given);
  const qaoa = ['weak', 'sufficient'].map((penalty, p) => {
    const mine = [...proposed.keys()].filter((i) => [...proposed.get(i)].some((c) => Math.floor(c / 3) === p))
      .sort((a, b) => byCounts(counts(a), counts(b)));
    const shots = draws ? draws.slice(3 * p, 3 * p + 3).flat() : null;
    const sims = training.circuits.filter((c) => c.penalty === penalty).reduce((t, c) => t + c.simulations, 0);
    return summary(`QAOA ${penalty}`, null, mine.map((i) => all[i]), exact, shots ? shots.length : null,
      shots ? shots.filter((i) => all[i].feasible).length : null,
      { simulations: sims, shots: shots ? shots.length : null, evaluations: mine.length });
  });
  return {
    exact: { feasible: all.filter((row) => row.feasible).length, score_best: exact.score.map(brief),
      profit_best: exact.profit.map(brief) },
    strengths: training.strengths, methods: [...qaoa, ...methods],
    archive: [...proposed.keys()].sort((a, b) => byCounts(counts(a), counts(b))).map((i) => ({
      holding: holding(counts(i)), circuits: [...proposed.get(i)].sort((a, b) => a - b), feasible: all[i].feasible,
      broken: Object.keys(all[i].broken).sort() })),
  };
}

export function draw(p, rand) {                    // one index from a distribution
  let u = rand(), k = 0;
  for (; k < p.length - 1; k++) { u -= p[k]; if (u <= 0) break; }
  return k;
}

// A run computed here, for a case with no recorded run and no server: the same training, the exact distributions,
// and ``shots`` samples per circuit drawn in the browser. Shaped like the workload's outputs.
export function computeRun(menu, given, shots = 1024, seed = 23, training = null) {
  const t = training || train(menu, given), rand = rng(seed), all = every(menu, given);
  const draws = t.circuits.map((c) => Array.from({ length: shots }, () => draw(c.p, rand)));
  const proposed = new Map();
  draws.forEach((d, c) => d.forEach((i) => { if (!proposed.has(i)) proposed.set(i, new Set()); proposed.get(i).add(c); }));
  const out = grade(menu, given, t, proposed, draws);
  const perCircuit = t.circuits.map((c, n) => {
    const sampled = draws[n].map((i) => c.s[i]);
    const broken = Object.fromEntries(RULES.map((rule) => [rule, 0]));
    for (const i of draws[n]) for (const rule of Object.keys(all[i].broken)) broken[rule] += 1;
    return { weight: c.weight, penalty: c.penalty, strength: c.strength, gamma: c.gamma, beta: c.beta, kappa: c.kappa,
      simulations: c.simulations, ideal: c.ideal, sampled: sampled.reduce((a, b) => a + b, 0) / shots,
      best_sampled: Math.min(...sampled), uniform: c.uniform, minimum: c.minimum, budget_ideal: c.budget_ideal,
      budget_share: draws[n].filter((i) => onBudget[i]).length / shots,
      feasible_share: draws[n].filter((i) => all[i].feasible).length / shots, broken, shots };
  });
  const progress = perCircuit.filter((p) => p.uniform - p.minimum > 1e-12).map((p) => (p.uniform - p.sampled) / (p.uniform - p.minimum));
  const strong = perCircuit.filter((p) => p.penalty === 'sufficient');
  const budgetShare = strong.reduce((a, p) => a + p.budget_share * p.shots, 0) / strong.reduce((a, p) => a + p.shots, 0);
  return { ...out, per_circuit: perCircuit, beats_guessing: progress.reduce((a, b) => a + b, 0) / progress.length,
    budget_share: budgetShare, budget_by_chance: 31 / 256 };
}
