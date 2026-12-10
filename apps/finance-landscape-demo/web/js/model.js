// The mathematics of the amplitude-estimation workload, for drawing it. It follows the workload's own module
// (examples/lib/amplitude_estimation.py) line for line, so the page shows the circuits and the estimate the workload
// makes, and can run a changed model here when it has no server. A test holds the two to the same numbers.
//
// A model is two or four scenarios, each with a probability and a payoff; the answer is the average payoff divided by
// a discount. The circuit A loads the scenarios and sets an ancilla to read 1 with probability payoff / bound, so it
// reads 1 with probability a = average payoff / bound. After k steps of amplification it reads 1 with probability
// sin^2((2k + 1) theta), where a = sin^2 theta (Suzuki et al., arXiv:1904.10246).

export const POWERS = [0, 1, 2, 4];
export const GRID = 4001;
export const Z95 = 1.959963984540054;

// ------------------------------------------------------------------------------------------ the option
// The course notebook's section 1.3: an asset worth TODAY now is worth `down` or `up` on the payoff date; money grows
// by `rate` over the period. The risk-neutral weight of `up` is the one that prices the asset itself correctly:
// (1 - p) * down + p * up = TODAY * (1 + rate). A call struck at `strike` pays max(S - strike, 0).
export const TODAY = 100;
export function riskNeutral(down, up, rate) { return (TODAY * (1 + rate) - down) / (up - down); }
export function payoff(price, strike) { return Math.max(price - strike, 0); }
// The bound only scales the payoffs into probabilities; it covers every payoff. The notebook's $40, or the next
// multiple of $10 above the largest payoff.
export function boundFor(payoffs) { return Math.max(40, 10 * Math.ceil(Math.max(...payoffs) / 10)); }
export function checkOption({ down, up, rate, strike }) {
  const grown = TODAY * (1 + rate);
  if (!(down < grown && grown < up)) {
    throw new Error(`No free money: the asset has to be able to do worse ($${down}) and better ($${up}) than money in the bank ($${round2(grown)}).`);
  }
  if (strike < 0) throw new Error('The strike is at least $0.');
}
export function option(o) {
  checkOption(o);
  const p = riskNeutral(o.down, o.up, o.rate);
  const payoffs = [payoff(o.down, o.strike), payoff(o.up, o.strike)];
  return { scenario_qubits: 1, probabilities: [round12(1 - p), round12(p)], payoffs, bound: boundFor(payoffs),
    discount: round12(1 + o.rate) };
}
const round12 = (v) => Math.round(v * 1e12) / 1e12;
const round2 = (v) => Math.round(v * 100) / 100;

// ------------------------------------------------------------------------------------------ the loans
// The course notebook's section 1.4: two loans of $100, each defaulting with probability pd% in a year and losing lgd%
// of its $100 when it does (so its loss in dollars is its lgd). Their dependence rho mixes two kinds of year: with
// probability 1 - rho an ordinary one, where each defaults on its own; with probability rho a shared-fate one, where
// both default (with probability pd%) or neither does. Each loan's own chance of default stays pd% whatever rho.
// Scenario k: bit 0 is loan 1 defaulting, bit 1 loan 2 (neither, loan 1 only, loan 2 only, both).
// The quantity estimated is the chance of losing more than `threshold` dollars ('tail'), or the expected loss.
export const LOAN_LIMITS = { pd: [1, 30], lgd1: [10, 100], lgd2: [10, 100], rho: [0, 1], threshold: [0, 190] };
export function checkLoans(m) {
  for (const [name, [lo, hi]] of Object.entries(LOAN_LIMITS)) {
    if (typeof m[name] !== 'number' || !Number.isFinite(m[name]) || m[name] < lo - 1e-9 || m[name] > hi + 1e-9) {
      throw new Error(`The chance of default is 1% to 30%, each loss given default 10% to 100%, the dependence 0 to 1, and the threshold $0 to $190.`);
    }
  }
  if (m.measure !== 'tail' && m.measure !== 'expected') throw new Error('Estimate the chance of a severe loss, or the expected loss.');
}
export function joint(m) {                     // [neither, loan 1 only, loan 2 only, both]: probabilities and losses
  const p = m.pd / 100, r = m.rho, q = 1 - p;
  return { probabilities: [(1 - r) * q * q + r * q, (1 - r) * p * q, (1 - r) * p * q, (1 - r) * p * p + r * p].map(round12),
    losses: [0, m.lgd1, m.lgd2, m.lgd1 + m.lgd2] };
}
export function loans(m) {
  checkLoans(m);
  const { probabilities, losses } = joint(m);
  return m.measure === 'tail'
    ? { scenario_qubits: 2, probabilities, payoffs: losses.map((l) => (l > m.threshold ? 1 : 0)), bound: 1, discount: 1 }
    : { scenario_qubits: 2, probabilities, payoffs: losses, bound: m.lgd1 + m.lgd2, discount: 1 };
}

// ------------------------------------------------------------------------------------------ the model
const number = (v) => typeof v === 'number' && Number.isFinite(v);
export function model(n, probabilities, payoffs, bound, discount) {
  if (n !== 1 && n !== 2) throw new Error(`scenario_qubits is 1 or 2, not ${n}`);
  const size = 2 ** n;
  for (const [name, row] of [['probabilities', probabilities], ['payoffs', payoffs]]) {
    if (!Array.isArray(row) || row.length !== size || !row.every(number)) throw new Error(`${name}: ${size} numbers, one per scenario`);
  }
  if (!number(bound) || bound <= 0) throw new Error('bound is a number above 0');
  if (!number(discount) || discount <= 0) throw new Error('discount is a number above 0');
  const total = probabilities.reduce((a, b) => a + b, 0);
  if (probabilities.some((v) => v < 0) || Math.abs(total - 1) > 1e-9) throw new Error('probabilities are at least 0 and add up to 1');
  if (payoffs.some((v) => v < 0)) throw new Error('a payoff is at least 0');
  if (payoffs.some((v) => v > bound)) throw new Error('the bound has to cover every payoff, not just their average');
  return { n, p: probabilities.slice(), payoff: payoffs.slice(), bound, discount };
}

function angle(probability) { return 2 * Math.asin(Math.sqrt(Math.min(1, Math.max(0, probability)))); }

export function scenarioAngles(n, probabilities, payoffs, bound) {
  const { p, payoff: pay } = model(n, probabilities, payoffs, bound, 1);
  let first = 0;
  for (let k = 1; k < p.length; k += 2) first += p[k];             // scenarios whose bit 0 is 1
  const load = [angle(first)];
  if (n === 2) {
    const given0 = p[0] + p[2], given1 = p[1] + p[3];
    load.push(given0 > 0 ? angle(p[2] / given0) : 0, given1 > 0 ? angle(p[3] / given1) : 0);
  }
  return { load, value: pay.map((v) => angle(v / bound)) };
}

const gray = (i) => i ^ (i >> 1);
const popcount = (x) => { let c = 0; for (; x; x >>= 1) c += x & 1; return c; };
// The plain angles of a multiplexed rotation, from the angle wanted for each state of its controls.
export function multiplexed(wanted) {
  const size = wanted.length;
  return Array.from({ length: size }, (_, i) => {
    let s = 0;
    for (let x = 0; x < size; x++) s += (popcount(x & gray(i)) % 2 ? -1 : 1) * wanted[x];
    return s / size;
  });
}
export function angles(n, probabilities, payoffs, bound) {
  const wanted = scenarioAngles(n, probabilities, payoffs, bound);
  return { load: wanted.load.slice(0, 1).concat(n === 2 ? multiplexed(wanted.load.slice(1)) : []), value: multiplexed(wanted.value) };
}

// ------------------------------------------------------------------------------------------ the circuits
// A gate list: { g: 'ry', q, p: ['load', 0], sign }, { g: 'cx', c, q }, { g: 'x' | 'z', q }, { g: 'cz' | 'ccz', qs }.
function multiplex(out, name, from, controls, target) {
  const size = 2 ** controls.length;
  for (let i = 0; i < size; i++) {
    out.push({ g: 'ry', q: target, p: [name, from + i], sign: 1 });
    const changed = gray(i) ^ gray((i + 1) % size);
    out.push({ g: 'cx', c: controls[31 - Math.clz32(changed)], q: target });
  }
}
export function preparation(n) {
  const out = [{ g: 'ry', q: 0, p: ['load', 0], sign: 1 }];
  if (n === 2) multiplex(out, 'load', 1, [0], 1);
  multiplex(out, 'value', 0, Array.from({ length: n }, (_, i) => i), n);
  return out;
}
const inverse = (ops) => ops.slice().reverse().map((o) => (o.g === 'ry' ? { ...o, sign: -o.sign } : o));
export function amplified(n, power) {
  const prep = preparation(n), q = n + 1, all = Array.from({ length: q }, (_, i) => i);
  let out = prep.slice();
  for (let k = 0; k < power; k++) {
    out.push({ g: 'z', q: n });
    out = out.concat(inverse(prep));
    for (const i of all) out.push({ g: 'x', q: i });
    out.push({ g: q === 2 ? 'cz' : 'ccz', qs: all });
    for (const i of all) out.push({ g: 'x', q: i });
    out = out.concat(prep);
  }
  return out;
}
const qubitsOf = (o) => (o.qs ? o.qs : o.c !== undefined ? [o.c, o.q] : [o.q]);
export function depth(n, power) {                  // as Qiskit counts it, without the measurement
  const at = new Array(n + 1).fill(0);
  for (const o of amplified(n, power)) {
    const qs = qubitsOf(o), d = 1 + Math.max(...qs.map((i) => at[i]));
    for (const i of qs) at[i] = d;
  }
  return Math.max(...at);
}
// The circuit's state, exactly: every gate here is real, so the amplitudes are too. Index bit i is qubit i.
export function state(n, power, values) {
  const q = n + 1, size = 2 ** q, s = new Float64Array(size);
  s[0] = 1;
  for (const o of amplified(n, power)) {
    if (o.g === 'ry') {
      const t = o.sign * values[o.p[0]][o.p[1]], c = Math.cos(t / 2), sn = Math.sin(t / 2), bit = 1 << o.q;
      for (let k = 0; k < size; k++) if (!(k & bit)) { const a0 = s[k], a1 = s[k | bit]; s[k] = c * a0 - sn * a1; s[k | bit] = sn * a0 + c * a1; }
    } else if (o.g === 'cx') {
      const cb = 1 << o.c, tb = 1 << o.q;
      for (let k = 0; k < size; k++) if ((k & cb) && !(k & tb)) { const t = s[k]; s[k] = s[k | tb]; s[k | tb] = t; }
    } else if (o.g === 'x') {
      const bit = 1 << o.q;
      for (let k = 0; k < size; k++) if (!(k & bit)) { const t = s[k]; s[k] = s[k | bit]; s[k | bit] = t; }
    } else if (o.g === 'z') {
      const bit = 1 << o.q;
      for (let k = 0; k < size; k++) if (k & bit) s[k] = -s[k];
    } else {                                       // cz, ccz: -1 where every qubit reads 1
      const mask = o.qs.reduce((m, i) => m | (1 << i), 0);
      for (let k = 0; k < size; k++) if ((k & mask) === mask) s[k] = -s[k];
    }
  }
  return s;
}
export function ancillaProbability(n, power, values) {
  const s = state(n, power, values), bit = 1 << n;
  let p = 0;
  for (let k = 0; k < s.length; k++) if (k & bit) p += s[k] * s[k];
  return p;
}

// ------------------------------------------------------------------------------------------ the estimate
export function prepare(n, probabilities, payoffs, bound, discount) {
  const { p, payoff: pay } = model(n, probabilities, payoffs, bound, discount);
  const found = angles(n, probabilities, payoffs, bound);
  const a = p.reduce((t, v, k) => t + v * pay[k], 0) / bound;
  return { ...found, scenario_angles: scenarioAngles(n, probabilities, payoffs, bound), scenario_qubits: n,
    probabilities: p, payoffs: pay, bound, discount, a_exact: a, exact: (bound * a) / discount };
}

function xlogy(x, y) { return x === 0 ? 0 : y > 0 ? x * Math.log(y) : -Infinity; }
export function likelihood(trace, grid = GRID) {
  const amplitudes = new Float64Array(grid), loglike = new Float64Array(grid);
  for (let g = 0; g < grid; g++) {
    const theta = (g * (Math.PI / 2)) / (grid - 1);
    amplitudes[g] = Math.sin(theta) ** 2;
    for (const r of trace) {
      const prob = Math.sin((2 * r.power + 1) * theta) ** 2;
      loglike[g] += xlogy(r.hits, prob) + xlogy(r.shots - r.hits, 1 - prob);
    }
  }
  return { amplitudes, loglike };
}
export function mostLikely(trace, grid = GRID) {
  const { amplitudes, loglike } = likelihood(trace, grid);
  let best = 0;
  for (let g = 1; g < grid; g++) if (loglike[g] > loglike[best]) best = g;
  return amplitudes[best];
}
export function wilson(successes, shots, z = Z95) {
  const p = successes / shots, denominator = 1 + (z * z) / shots;
  const center = (p + (z * z) / (2 * shots)) / denominator;
  const radius = (z * Math.sqrt((p * (1 - p)) / shots + (z * z) / (4 * shots * shots))) / denominator;
  return [Math.max(0, center - radius), Math.min(1, center + radius)];
}
// Monte Carlo from draws already made (scenario indices): Wilson when the payoffs take two values at most, else normal
export function monteCarloFrom(prepared, drawn) {
  const p = prepared.probabilities, pay = prepared.payoffs, discount = prepared.discount;
  const values = drawn.map((k) => pay[k]), draws = values.length;
  const mean = values.reduce((a, b) => a + b, 0) / draws;
  const levels = [...new Set(pay.filter((_, k) => p[k] > 0))].sort((a, b) => a - b);
  let interval, kind;
  if (levels.length <= 2) {
    const low = levels[0], high = levels[levels.length - 1];
    const ends = high > low ? wilson(values.filter((v) => v === high).length, draws) : [1, 1];
    interval = ends.map((e) => low + (high - low) * e).sort((a, b) => a - b); kind = 'wilson';
  } else {
    const sd = Math.sqrt(values.reduce((t, v) => t + (v - mean) ** 2, 0) / (draws - 1));
    interval = [mean - (Z95 * sd) / Math.sqrt(draws), mean + (Z95 * sd) / Math.sqrt(draws)]; kind = 'normal';
  }
  return { estimate: mean / discount, interval: interval.map((v) => v / discount), interval_kind: kind, draws };
}
// The estimate from each power's hits and ordinary sampling's: the workload's estimate(), from counts
export function estimate(prepared, trace, ordinary, monteCarlo, grid = GRID) {
  const { bound, discount, scenario_qubits: n } = prepared;
  const rows = trace.map((r) => ({ ...r, a_calls: r.shots * (r.power + 1), a_inverse_calls: r.shots * r.power, depth: depth(n, r.power) }));
  const a = mostLikely(rows, grid), oa = ordinary.hits / ordinary.shots, [lo, hi] = wilson(ordinary.hits, ordinary.shots);
  return {
    estimate: (bound * a) / discount, exact: prepared.exact, error: (bound * a) / discount - prepared.exact,
    amplitude: { estimated: a, exact: prepared.a_exact }, trace: rows,
    ordinary: { estimate: (bound * oa) / discount, amplitude: oa, interval: [(bound * lo) / discount, (bound * hi) / discount],
      hits: ordinary.hits, shots: ordinary.shots, a_calls: ordinary.shots },
    monte_carlo: monteCarlo,
    work: { shots: rows.reduce((t, r) => t + r.shots, 0), a_calls: rows.reduce((t, r) => t + r.a_calls, 0),
      a_inverse_calls: rows.reduce((t, r) => t + r.a_inverse_calls, 0), ordinary_a_calls: ordinary.shots },
  };
}

// ------------------------------------------------------------------------------------------ a run, here
// For a model with no recorded run and no server: the same circuits, simulated exactly, with the shots drawn here.
export function rng(seed) {                         // mulberry32: small, seeded, good enough to draw shots
  let t = seed >>> 0;
  return () => { t = (t + 0x6D2B79F5) >>> 0; let r = Math.imul(t ^ (t >>> 15), 1 | t); r ^= r + Math.imul(r ^ (r >>> 7), 61 | r); return ((r ^ (r >>> 14)) >>> 0) / 4294967296; };
}
export function computeRun(inputs, shots, seed = 73) {
  const { scenario_qubits: n, probabilities, payoffs, bound, discount } = inputs;
  const prepared = prepare(n, probabilities, payoffs, bound, discount), values = { load: prepared.load, value: prepared.value };
  const draw = rng(seed), hits = (prob) => { let h = 0; for (let s = 0; s < shots; s++) if (draw() < prob) h++; return h; };
  const ideal = POWERS.map((k) => ancillaProbability(n, k, values));
  const points = POWERS.map(() => hits(ideal[0]));          // A alone at four points; the first is power 0
  const trace = POWERS.map((k, i) => ({ power: k, hits: i === 0 ? points[0] : hits(ideal[i]), shots }));
  const ordinary = { hits: points.reduce((a, b) => a + b, 0), shots: shots * POWERS.length };
  const drawn = Array.from({ length: shots * POWERS.length }, () => {
    let u = draw(), k = 0;
    while (k < probabilities.length - 1 && u >= probabilities[k]) { u -= probabilities[k]; k++; }
    return k;
  });
  return estimate(prepared, trace, ordinary, monteCarloFrom(prepared, drawn));
}
