// The mathematics of the portfolio-selection workload, for drawing it. It follows the workload's own module line
// for line, so the page shows the same training the workload does, and can choose again under a new risk rule
// without a new run.
//
// A portfolio is a row of bits, one per asset: index k holds the bits of k, asset i on bit i. The menu gives each
// asset [profit, economy, rates, own risk]; the covariance is loadings * loadings^T + diag(own risk^2), positive
// semidefinite whatever the numbers. The score at return weight w is
//   w * (1 - profit / sum(mu)) + (1 - w) * variance / sum(|Sigma|)            (lower is better)
// QAOA at depth 2 on the paper's linear ramp: two slopes per weight, trained on the exact distribution by a grid
// and a local search (Ruiz, Ghosh and Woerner, arXiv:2609.13790v2, App. C).

export const MIN_ASSETS = 4;
export const MAX_ASSETS = 10;
export const WEIGHTS = 9;
export const LAYERS = 2;
const N_GRID = 25;
export const GAMMAS = Array.from({ length: N_GRID }, (_, k) =>
  (k === 0 ? 0.25 : k === N_GRID - 1 ? 40 : 10 ** (Math.log10(0.25) + (k * (Math.log10(40) - Math.log10(0.25))) / (N_GRID - 1))));
export const BETAS = Array.from({ length: N_GRID }, (_, k) => (k * 3 * Math.PI) / (N_GRID - 1));
const HALVINGS = 6;
// kappa of the Gaussian CVaR, phi(Phi^-1(alpha)) / (1 - alpha) (paper Eq. 7), at the three levels the page offers
export const KAPPA = { 0.9: 1.7549833193248678, 0.95: 2.062712807507429, 0.99: 2.665214220345806 };
// Phi^-1(alpha): how many standard deviations past the mean loss the worst tail begins (VaR = -mean + z * sd)
export const Z = { 0.9: 1.2815515655446008, 0.95: 1.6448536269514715, 0.99: 2.3263478740408408 };

export function weights() { return Array.from({ length: WEIGHTS }, (_, k) => k / (WEIGHTS - 1)); }

// ------------------------------------------------------------------------------------------ the model
export function model(menu) {
  const n = menu.length;
  const mu = menu.map((r) => r[0]);
  const sigma = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) =>
    menu[i][1] * menu[j][1] + menu[i][2] * menu[j][2] + (i === j ? menu[i][3] ** 2 : 0)));
  const N = 2 ** n;
  const profit = new Float64Array(N), variance = new Float64Array(N);
  for (let k = 0; k < N; k++) {
    let p = 0, v = 0;
    for (let i = 0; i < n; i++) {
      if (!((k >> i) & 1)) continue;
      p += mu[i];
      for (let j = 0; j < n; j++) if ((k >> j) & 1) v += sigma[i][j];
    }
    profit[k] = p; variance[k] = Math.max(v, 0);
  }
  const total = mu.reduce((a, b) => a + b, 0);
  const absSum = sigma.reduce((a, row) => a + row.reduce((b, c) => b + Math.abs(c), 0), 0);
  return { n, mu, sigma, profit, variance, total, absSum };
}

export function pairs(n) {
  const out = [];
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) out.push([i, j]);
  return out;
}

export function scores(m, w) {
  const s = new Float64Array(m.profit.length);
  for (let k = 0; k < s.length; k++) s[k] = w * (1 - m.profit[k] / m.total) + (1 - w) * m.variance[k] / m.absSum;
  return s;
}

// The score as an Ising operator: fields a_i, couplings J_ij (in the order of pairs()), offset; Z = +1 on bit 0.
export function ising(m, w) {
  const n = m.n;
  const q = m.sigma.map((row) => row.map((v) => ((1 - w) * v) / m.absSum));
  for (let i = 0; i < n; i++) q[i][i] -= (w * m.mu[i]) / m.total;
  const fields = q.map((row) => -0.5 * row.reduce((a, b) => a + b, 0));
  const couplings = pairs(n).map(([i, j]) => q[i][j] / 2);
  return { fields, couplings, kappa: Math.max(...fields.map(Math.abs), ...couplings.map(Math.abs), 1e-12) };
}

export function ramp(slopes, kappa, layers = LAYERS) {
  const [dg, db] = slopes;
  return {
    gammas: Array.from({ length: layers }, (_, l) => ((l + 1) / layers) * (dg / kappa)),
    betas: Array.from({ length: layers }, (_, l) => -(1 - l / layers) * db),
  };
}

// The exact distribution of the circuit, from the scores (the cost layer's phase; the offset is a global phase).
export function probabilities(s, kappa, slopes, layers = LAYERS) {
  const N = s.length, n = Math.round(Math.log2(N));
  const re = new Float64Array(N).fill(1 / Math.sqrt(N)), im = new Float64Array(N);
  const { gammas, betas } = ramp(slopes, kappa, layers);
  for (let l = 0; l < layers; l++) {
    for (let k = 0; k < N; k++) {                       // times exp(-i gamma s)
      const a = -gammas[l] * s[k], c = Math.cos(a), d = Math.sin(a), r = re[k], m = im[k];
      re[k] = r * c - m * d; im[k] = r * d + m * c;
    }
    const c = Math.cos(betas[l]), sn = Math.sin(betas[l]);   // exp(-i beta X) = [[c, -i s], [-i s, c]]
    for (let q = 0; q < n; q++) {
      const bit = 1 << q;
      for (let k = 0; k < N; k++) {
        if (k & bit) continue;
        const j = k | bit, r0 = re[k], i0 = im[k], r1 = re[j], i1 = im[j];
        re[k] = c * r0 + sn * i1; im[k] = c * i0 - sn * r1;
        re[j] = c * r1 + sn * i0; im[j] = c * i1 - sn * r0;
      }
    }
  }
  const p = new Float64Array(N);
  for (let k = 0; k < N; k++) p[k] = re[k] * re[k] + im[k] * im[k];
  return p;
}

// Energies are compared at 12 decimals, so exact ties go to the first in grid order, as in the workload's module.
const level = (e) => Math.round(e * 1e12) / 1e12;
const dot = (a, b) => { let t = 0; for (let k = 0; k < a.length; k++) t += a[k] * b[k]; return t; };
const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;

function refine(energy, start) {
  let factor = (GAMMAS[N_GRID - 1] / GAMMAS[0]) ** (1 / (N_GRID - 1));
  let step = BETAS[1] - BETAS[0];
  let here = start, best = energy(...start);
  for (let h = 0; h <= HALVINGS; h++) {
    for (;;) {
      let found = null;
      for (const a of [-1, 0, 1]) for (const b of [-1, 0, 1]) {
        if (!a && !b) continue;
        const m = [Math.min(GAMMAS[N_GRID - 1], Math.max(GAMMAS[0], here[0] * factor ** a)),
          Math.min(BETAS[N_GRID - 1], Math.max(BETAS[0], here[1] + b * step))];
        const e = energy(...m);
        if (!found || level(e) < level(found[0])) found = [e, m];
      }
      if (level(found[0]) < level(best)) { best = found[0]; here = found[1]; } else break;
    }
    factor = Math.sqrt(factor); step /= 2;
  }
  return { slopes: here, best };
}

// One weight's training: the landscape of the grid (average score at each pair of slopes), and the slopes kept.
export function trainWeight(m, w) {
  const s = scores(m, w), { kappa } = ising(m, w);
  const energy = (dg, db) => dot(probabilities(s, kappa, [dg, db]), s);
  const grid = GAMMAS.map((g) => BETAS.map((b) => energy(g, b)));
  let start = null, low = Infinity;
  GAMMAS.forEach((g, i) => BETAS.forEach((b, j) => { if (level(grid[i][j]) < low) { low = level(grid[i][j]); start = [g, b]; } }));
  const { slopes, best } = refine(energy, start);
  return { weight: w, kappa, grid, gridBest: start, slopes, ideal: best, uniform: mean(s), minimum: Math.min(...s) };
}

// ------------------------------------------------------------------------------------------ the choice
export function nondominated(profit, variance, tol = 1e-9) {
  return profit.map((p, k) => !profit.some((q, j) => q >= p - tol && variance[j] <= variance[k] + tol &&
    (q > p + tol || variance[j] < variance[k] - tol)));
}

export function cvar(m, k, conf) { return -m.profit[k] + KAPPA[conf] * Math.sqrt(m.variance[k]); }

// The most profitable portfolio among ``indices`` whose CVaR is within the limit (ties: smaller CVaR, then bits).
export function best(m, indices, conf, limit) {
  let found = null;
  for (const k of indices) {
    const c = cvar(m, k, conf);
    if (c > limit + 1e-10) continue;
    if (!found || m.profit[k] > m.profit[found] || (m.profit[k] === m.profit[found] &&
      (c < cvar(m, found, conf) || (c === cvar(m, found, conf) && bits(k, m.n) < bits(found, m.n))))) found = k;
  }
  return found;
}

export function bits(k, n) { let t = ''; for (let i = 0; i < n; i++) t += (k >> i) & 1; return t; }   // asset 0 first
export function index(b) { let k = 0; for (let i = 0; i < b.length; i++) if (b[i] === '1') k |= 1 << i; return k; }

export function hypervolume(points, total, largest, reference = 1.05) {
  const scaled = points.map(([p, v]) => [1 - p / total, largest > 0 ? v / largest : 0]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let area = 0, ceiling = reference;
  for (const [a, b] of scaled) if (a < reference && b < ceiling) { area += (reference - a) * (ceiling - b); ceiling = b; }
  return area;
}

export function exactFront(m) {
  const all = Array.from(m.profit.keys());
  const keep = nondominated(Array.from(m.profit), Array.from(m.variance));
  return all.filter((k) => keep[k]);
}

// A seeded random source, so a computed run and the random baseline repeat exactly.
export function rng(seed) {
  let s = seed % 2147483647 || 1;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

export function draw(p, rand) {                   // one index from a distribution
  let u = rand(), k = 0;
  for (; k < p.length - 1; k++) { u -= p[k]; if (u <= 0) break; }
  return k;
}

// Random guessing as the bar: ``shots`` portfolios drawn uniformly, ``trials`` times; the best one passing the rule.
export function guessing(m, shots, conf, limit, trials = 1000, seed = 2609) {
  const rand = rng(seed), N = m.profit.length, found = [];
  for (let t = 0; t < trials; t++) {
    const drawn = Array.from({ length: shots }, () => Math.min(N - 1, Math.floor(rand() * N)));
    const k = best(m, drawn, conf, limit);
    found.push(k === null ? null : m.profit[k]);
  }
  return found;
}

// A run computed here, for a menu with no recorded run and no server: the same training, the exact distributions,
// and ``shots`` samples per weight drawn in the browser. Shaped like the workload's outputs.
export function computeRun(menu, shots = 16, conf = 0.95, limit = 10, seed = 17) {
  const m = model(menu), rand = rng(seed + menu.length * 31), proposed = new Map(), perWeight = [];
  const front = new Set(exactFront(m));
  let onFront = 0;
  const trained = weights().map((w) => trainWeight(m, w));
  trained.forEach((t, wi) => {
    const s = scores(m, t.weight), p = probabilities(s, t.kappa, t.slopes);
    const drawn = Array.from({ length: shots }, () => draw(p, rand));
    drawn.forEach((k) => { if (!proposed.has(k)) proposed.set(k, new Set()); proposed.get(k).add(wi); if (front.has(k)) onFront++; });
    let winner = 0;
    for (let k = 0; k < s.length; k++) {
      if (s[k] < s[winner] - 1e-12 || (Math.abs(s[k] - s[winner]) <= 1e-12 && (m.variance[k] < m.variance[winner] ||
        (m.variance[k] === m.variance[winner] && m.profit[k] > m.profit[winner])))) winner = k;
    }
    perWeight.push({ weight: t.weight, slopes: t.slopes, ideal: t.ideal, sampled: mean(drawn.map((k) => s[k])),
      best_sampled: Math.min(...drawn.map((k) => s[k])), uniform: t.uniform, minimum: t.minimum,
      weighted_sum: bits(winner, m.n) });
  });
  return { outputs: outputsOf(m, proposed, perWeight, conf, limit, onFront / (shots * WEIGHTS)), trained };
}

export function portfolio(m, k, conf) {
  return { bits: bits(k, m.n), profit: m.profit[k], variance: m.variance[k], sd: Math.sqrt(m.variance[k]), cvar: cvar(m, k, conf) };
}

function outputsOf(m, proposed, perWeight, conf, limit, onFront) {
  const archive = [...proposed.keys()].sort((a, b) => a - b);
  const keep = nondominated(archive.map((k) => m.profit[k]), archive.map((k) => m.variance[k]));
  const chosen = best(m, archive, conf, limit), exact = best(m, Array.from(m.profit.keys()), conf, limit);
  const exactF = exactFront(m), largest = Math.max(...m.variance);
  const hvExact = hypervolume(exactF.map((k) => [m.profit[k], m.variance[k]]), m.total, largest);
  const progress = perWeight.filter((p) => p.uniform - p.minimum > 1e-12).map((p) => (p.uniform - p.sampled) / (p.uniform - p.minimum));
  return {
    choice: chosen === null ? null : portfolio(m, chosen, conf),
    exact_best: exact === null ? null : portfolio(m, exact, conf),
    gap: chosen === null || exact === null ? null : m.profit[exact] - m.profit[chosen],
    front: archive.filter((_, i) => keep[i]).map((k) => bits(k, m.n)),
    archive: archive.map((k) => ({ ...portfolio(m, k, conf), weights: [...proposed.get(k)].sort((a, b) => a - b) })),
    per_weight: perWeight,
    beats_guessing: progress.length ? mean(progress) : null,
    on_front: onFront,
    front_coverage: hvExact > 0 ? hypervolume(archive.filter((_, i) => keep[i]).map((k) => [m.profit[k], m.variance[k]]), m.total, largest) / hvExact : null,
  };
}
