// The mathematics of the trade-settlement workload, for drawing it. It follows the workload's own module
// (examples/lib/trade_settlement.py) line for line, so the page shows the training and the check the workload makes,
// and can make them here when it has no server. A test holds the two to the same numbers.
//
// Accounts hold [cash, shares]; a trade is [buyer, seller, cash, shares, priority] and moves cash from buyer to
// seller and shares the other way. A batch is a row of bits, one per trade: index k holds the bits of k, trade i on
// bit i. It settles all at once, and is feasible when no account ends below zero in either. The score QAOA lowers:
//   -priority / total + strength * sum over the balances some batch can overdraw of (-z + 2 z^2), z = balance / span
// (Montañez-Barrera et al., arXiv:2211.13914, applied only where an overdraft is possible). QAOA at depth 2 on the
// linear ramp, trained on the exact distribution at five strengths by the portfolio workload's grid and local search.

export const MIN_TRADES = 3;
export const MAX_TRADES = 8;
export const MIN_ACCOUNTS = 2;
export const MAX_ACCOUNTS = 4;
export const STRENGTHS = [0.25, 0.5, 1, 2, 4];
export const LAYERS = 2;
export const RESOURCES = ['cash', 'shares'];
const N_GRID = 25;
// np.geomspace(0.25, 40, 25): its ends exact, the rest 10 ** (a linear step in log10)
export const GAMMAS = Array.from({ length: N_GRID }, (_, k) =>
  (k === 0 ? 0.25 : k === N_GRID - 1 ? 40 : 10 ** (Math.log10(0.25) + (k * (Math.log10(40) - Math.log10(0.25))) / (N_GRID - 1))));
export const BETAS = Array.from({ length: N_GRID }, (_, k) => (k * 3 * Math.PI) / (N_GRID - 1));
const HALVINGS = 6;

// ------------------------------------------------------------------------------------------ the ledger
// The ledger and the trades: the opening balances, each trade's moves, the priorities, every batch's closing balances
// and whether it settles, and the balances some batch can overdraw with the span each can take.
export function ledger(accounts, trades) {
  const n = trades.length, A = accounts.length, N = 2 ** n;
  const moves = trades.map(([b, s, cash, units]) => {
    const m = accounts.map(() => [0, 0]);
    m[b][0] -= cash; m[b][1] += units; m[s][0] += cash; m[s][1] -= units;
    return m;
  });
  const priorities = trades.map((t) => t[4]);
  const total = priorities.reduce((a, b) => a + b, 0);
  const closing = [], feasible = new Uint8Array(N), priority = new Float64Array(N);
  for (let k = 0; k < N; k++) {
    const c = accounts.map((a) => [a[0], a[1]]);
    let p = 0;
    for (let t = 0; t < n; t++) {
      if (!((k >> t) & 1)) continue;
      p += priorities[t];
      for (let a = 0; a < A; a++) { c[a][0] += moves[t][a][0]; c[a][1] += moves[t][a][1]; }
    }
    closing.push(c); priority[k] = p;
    feasible[k] = c.every((row) => row[0] >= -1e-9 && row[1] >= -1e-9) ? 1 : 0;
  }
  const binding = [], span = [];
  for (let a = 0; a < A; a++) {
    binding.push([]); span.push([]);
    for (let r = 0; r < 2; r++) {
      let low = accounts[a][r], high = accounts[a][r];
      for (let t = 0; t < n; t++) { low += Math.min(moves[t][a][r], 0); high += Math.max(moves[t][a][r], 0); }
      binding[a].push(low < -1e-9); span[a].push(Math.max(high - low, 1e-12));
    }
  }
  return { n, A, N, accounts, trades, moves, priorities, total, closing, feasible, priority, binding, span };
}

// The shortfalls of a batch: [account, resource] for each balance below zero
export function short(L, k) {
  const out = [];
  L.closing[k].forEach((row, a) => row.forEach((v, r) => { if (v < -1e-9) out.push([a, RESOURCES[r]]); }));
  return out;
}

export function pairs(n) {
  const out = [];
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) out.push([i, j]);
  return out;
}

// ------------------------------------------------------------------------------------------ the score
// x^T q x + offset (q symmetric, the linear terms on its diagonal), as the module's qubo()
export function qubo(L, strength) {
  const { n } = L;
  const q = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (i === j ? -L.priorities[i] / L.total : 0)));
  let offset = 0;
  for (let a = 0; a < L.A; a++) for (let r = 0; r < 2; r++) {
    if (!L.binding[a][r]) continue;
    const w = L.span[a][r], d = L.moves.map((m) => m[a][r] / w), o = L.accounts[a][r] / w;
    for (let i = 0; i < n; i++) {
      for (let j = 0; j < n; j++) q[i][j] += strength * 2 * d[i] * d[j];
      q[i][i] += strength * (-d[i] + 4 * o * d[i]);
    }
    offset += strength * (-o + 2 * o * o);
  }
  return { q, offset };
}

export function scores(L, strength) {
  const { q, offset } = qubo(L, strength), s = new Float64Array(L.N);
  for (let k = 0; k < L.N; k++) {
    let e = offset;
    for (let i = 0; i < L.n; i++) {
      if (!((k >> i) & 1)) continue;
      for (let j = 0; j < L.n; j++) if ((k >> j) & 1) e += q[i][j];
    }
    s[k] = e;
  }
  return s;
}

// The score as an Ising operator: fields, couplings (in the order of pairs()), and kappa, the largest of them
export function ising(L, strength) {
  const { q } = qubo(L, strength);
  const fields = q.map((row) => -0.5 * row.reduce((a, b) => a + b, 0));
  const couplings = pairs(L.n).map(([i, j]) => q[i][j] / 2);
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

// ------------------------------------------------------------------------------------------ training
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

// One strength's training: the slopes kept, the scores' averages, and the trained circuit's distribution
export function trainStrength(L, strength) {
  const s = scores(L, strength), { kappa } = ising(L, strength);
  const energy = (dg, db) => dot(probabilities(s, kappa, [dg, db]), s);
  let start = null, low = Infinity;
  for (const g of GAMMAS) for (const b of BETAS) { const e = level(energy(g, b)); if (e < low) { low = e; start = [g, b]; } }
  const { slopes, best } = refine(energy, start);
  const p = probabilities(s, kappa, slopes);
  let feasible = 0;
  for (let k = 0; k < L.N; k++) if (L.feasible[k]) feasible += p[k];
  return { strength, kappa, slopes, ideal: best, uniform: mean(s), minimum: Math.min(...s), ideal_feasible: feasible, s, p };
}

export function train(L) { return STRENGTHS.map((w) => trainStrength(L, w)); }

// ------------------------------------------------------------------------------------------ the choice
export function bits(k, n) { let t = ''; for (let i = 0; i < n; i++) t += (k >> i) & 1; return t; }   // trade 0 first
export function index(b) { let k = 0; for (let i = 0; i < b.length; i++) if (b[i] === '1') k |= 1 << i; return k; }

// The best of some batches: the feasible one of highest priority, then the fewest trades, then the lowest index
export function best(L, indices) {
  let found = null;
  for (const k of indices) {
    if (!L.feasible[k]) continue;
    if (found === null) { found = k; continue; }
    const pk = L.priority[k], pf = L.priority[found], ck = bits(k, L.n).split('1').length, cf = bits(found, L.n).split('1').length;
    if (pk > pf || (pk === pf && (ck < cf || (ck === cf && k < found)))) found = k;
  }
  return found;
}

export function batch(L, k) {
  return { bits: bits(k, L.n), priority: L.priority[k], feasible: !!L.feasible[k], closing: L.closing[k], short: short(L, k) };
}

// The module's choose(), from the batches drawn at each strength (indices into the batches): the workload's outputs
export function choose(L, training, drawn) {
  const proposed = new Map(), per = [];
  let shots = 0, settled = 0;
  training.forEach((t, w) => {
    const d = drawn[w];
    for (const k of d) { if (!proposed.has(k)) proposed.set(k, new Set()); proposed.get(k).add(w); }
    shots += d.length;
    let ok = 0, sum = 0;
    for (const k of d) { ok += L.feasible[k]; sum += t.s[k]; }
    settled += ok;
    let lowest = 0;
    for (let k = 1; k < L.N; k++) if (t.s[k] < t.s[lowest]) lowest = k;
    per.push({ strength: t.strength, slopes: t.slopes, ideal: t.ideal, sampled: sum / d.length, uniform: t.uniform,
      minimum: t.minimum, lowest: bits(lowest, L.n), lowest_feasible: !!L.feasible[lowest], ideal_feasible: t.ideal_feasible,
      feasible: ok / d.length });
  });
  const archive = [...proposed.keys()].sort((a, b) => a - b);
  const chosen = best(L, archive), exact = best(L, Array.from({ length: L.N }, (_, k) => k));
  const progress = per.filter((p) => p.uniform - p.minimum > 1e-12).map((p) => (p.uniform - p.sampled) / (p.uniform - p.minimum));
  let feasibleCount = 0;
  for (let k = 0; k < L.N; k++) feasibleCount += L.feasible[k];
  return {
    choice: chosen === null ? null : batch(L, chosen),
    exact_best: batch(L, exact),
    found_best: chosen !== null && L.priority[chosen] >= L.priority[exact] - 1e-9,
    gap: chosen === null ? null : L.priority[exact] - L.priority[chosen],
    archive: archive.map((k) => ({ ...batch(L, k), strengths: [...proposed.get(k)].sort((a, b) => a - b) })),
    per_strength: per,
    feasible_share: shots ? settled / shots : null,
    feasible_by_chance: feasibleCount / L.N,
    beats_guessing: progress.length ? mean(progress) : null,
    batches: { all: L.N, feasible: feasibleCount, proposed: archive.length },
  };
}

// A seeded random number generator (mulberry32), and one index drawn from a distribution
export function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
export function draw(p, rand) {
  const u = rand();
  let c = 0;
  for (let k = 0; k < p.length; k++) { c += p[k]; if (u < c) return k; }
  return p.length - 1;
}

// A run made here, as the ideal simulator makes it: shots drawn from each strength's exact distribution
export function computeRun(accounts, trades, shots = 32, seed = 19) {
  const L = ledger(accounts, trades), training = train(L), rand = rng(seed);
  const drawn = training.map((t) => Array.from({ length: shots }, () => draw(t.p, rand)));
  return { L, training, drawn, outputs: choose(L, training, drawn) };
}
