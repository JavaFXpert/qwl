import * as M from './model.js';
import { run } from './estimation.js';
import { openSandbox } from './sandbox.js';

// The Price page: the course notebook's option (its section 1.3), priced four ways, with amplitude estimation's
// counts replayed power by power. Its model is the option: { down, up, rate, strike }.
const LIMITS = { down: [40, 195], up: [45, 200], strike: [50, 200], rate: [0, 0.1] };
const valid = (o) => !!o && ['down', 'up', 'rate', 'strike'].every((k) => typeof o[k] === 'number') &&
  (() => { try { M.checkOption(o); return true; } catch { return false; } })();

// The sandbox: one amplification step on the notebook's option, piece by piece. Two qubits: the scenario (qubit 0:
// down 0, up 1) and the ancilla (qubit 1). Index k = scenario + 2 × ancilla; every amplitude stays real. A loads the
// weights (0.5 each) and sets the ancilla by payoff / bound ($0 and $30 over $40). One step is Q = A S₀ A⁻¹ S_χ:
// S_χ flips the sign of the states whose ancilla reads 1; S₀ flips every sign but |00⟩'s.
const SB_P = [0.5, 0.5], SB_PAY = [0, 30], SB_BOUND = 40;
function sbA(v, inverse) {
  const ry = (t) => [[Math.cos(t / 2), -Math.sin(t / 2)], [Math.sin(t / 2), Math.cos(t / 2)]];
  const load = ry(2 * Math.asin(Math.sqrt(SB_P[1]))), anc = SB_PAY.map((x) => ry(2 * Math.asin(Math.sqrt(x / SB_BOUND))));
  const apply = (m, x0, x1) => [m[0][0] * x0 + m[0][1] * x1, m[1][0] * x0 + m[1][1] * x1];
  const T = (m) => [[m[0][0], m[1][0]], [m[0][1], m[1][1]]];
  let out = v.slice();
  const loadStep = (w, m) => { const lo = apply(m, w[0], w[1]), hi = apply(m, w[2], w[3]); return [lo[0], lo[1], hi[0], hi[1]]; };
  const ancStep = (w, ms) => { const s0 = apply(ms[0], w[0], w[2]), s1 = apply(ms[1], w[1], w[3]); return [s0[0], s1[0], s0[1], s1[1]]; };
  if (!inverse) { out = loadStep(out, load); out = ancStep(out, anc); } else { out = ancStep(out, anc.map(T)); out = loadStep(out, T(load)); }
  return out;
}
const flipGood = (v) => v.map((x, k) => (k >= 2 ? -x : x));
const flipZero = (v) => v.map((x, k) => (k === 0 ? x : -x));
const step = (v) => sbA(flipZero(sbA(flipGood(v), true)));
function sbState(before, stage) {
  let v = sbA([1, 0, 0, 0]);
  for (let i = 0; i < before; i++) v = step(v);
  if (stage !== 'a') v = flipGood(v);
  if (stage === 'inv' || stage === 'zero' || stage === 'again') v = sbA(v, true);
  if (stage === 'zero' || stage === 'again') v = flipZero(v);
  if (stage === 'again') v = sbA(v);
  return { amps: v.map((re) => ({ re, im: 0 })) };
}
const SB_THETA = Math.asin(Math.sqrt((SB_P[0] * SB_PAY[0] + SB_P[1] * SB_PAY[1]) / SB_BOUND));
const SANDBOX = {
  id: 'sandbox', title: 'One step of amplification, by hand',
  intro: 'The notebook’s option: two scenarios of weight 0.5, paying $0 and $30, over a bound of $40. A leaves the ancilla reading 1 with a = 0.375 = sin²θ. One step flips the sign of the 1s, undoes A, flips every sign but |00⟩’s, and does A again. Step through it, after as many whole steps as you choose.',
  stages: [{ key: 'a', label: 'A' }, { key: 'flip', label: '+ flip 1s' }, { key: 'inv', label: '+ A⁻¹' }, { key: 'zero', label: '+ flip all but 00' }, { key: 'again', label: '+ A' }], stage: 'again',
  sliders: [{ key: 'before', label: 'k', min: 0, max: 3, step: 1, value: 0, fmt: (v) => `${v} step${v === 1 ? '' : 's'} first`, title: 'Whole steps taken before this one' }],
  state: (v, stage) => sbState(v.before, stage),
  columns: () => [0, 1, 2, 3].map((k) => ({ index: k, top: `${k & 1 ? 'up' : 'down'} · ${k >> 1}`, sub: `Qiskit ${k >> 1}${k & 1}`, sub2: `ancilla ${k >> 1}`, accent: k >= 2 })),
  says: (v, stage, st) => {
    const one = st.amps[2].re ** 2 + st.amps[3].re ** 2, k = v.before + (stage === 'again' ? 1 : 0);
    return `The ancilla reads 1 with probability <b>${one.toFixed(3)}</b>${stage === 'a' || stage === 'again' ? `: sin²((2·${k} + 1)θ) = ${(Math.sin((2 * k + 1) * SB_THETA) ** 2).toFixed(3)}, as amplification predicts` : ''}.<br>`
      + ({ a: 'A alone: each scenario with its weight, the ancilla set by its payoff.', flip: 'The 1s change sign: nothing measurable changes yet, as with a phase.',
        inv: 'Undoing A leaves most of the amplitude near |00⟩, but not all: the flipped part has moved it.', zero: 'Every sign but |00⟩’s flips: a reflection about the start.',
        again: 'A again: the probability of reading 1 has turned by 2θ. Amplitudes can be negative: a dial pointing left.' })[stage];
  },
  note: 'This page writes the scenario first, then the ancilla. Qiskit writes qubit 0 (the scenario) on the right, so its bitstring is ancilla then scenario: Qiskit’s 10 is “down, ancilla 1”.',
};
document.getElementById('sandbox-open').addEventListener('click', () => openSandbox(SANDBOX));
if (location.hash === '#sandbox') setTimeout(() => openSandbox(SANDBOX), 0);

let tryStrike = null;                 // the strike Fig. 2 is drawn at: the model's until the slider moves it
const pick = (i) => [i.scenario_qubits, i.probabilities, i.payoffs, i.bound, i.discount];
let calcFor = null;                   // the model the calculator was last filled from

// The calculator: the notebook's price, worked by hand for any down, up, rate and strike
function calculator($, model, money, whole, fmt) {
  const key = JSON.stringify(model);
  if (calcFor !== key) {
    calcFor = key;
    $('c-down').value = model.down; $('c-up').value = model.up; $('c-rate').value = Math.round(model.rate * 100); $('c-strike').value = model.strike;
  }
  const o = { down: +$('c-down').value, up: +$('c-up').value, rate: +$('c-rate').value / 100, strike: +$('c-strike').value };
  let i;
  try { i = M.option(o); } catch (e) { $('c-out').innerHTML = `<p class="note">${e.message}</p>`; return; }
  const [q, p] = i.probabilities, pay = i.payoffs, mean = q * pay[0] + p * pay[1];
  $('c-out').innerHTML = [
    ['weight up', `(100 × ${fmt(1 + o.rate, 2)} − ${whole(o.down)}) / (${whole(o.up)} − ${whole(o.down)}) = <b>${fmt(p, 3)}</b>; down ${fmt(q, 3)}`],
    ['payoffs', `max(${whole(o.down)} − ${whole(o.strike)}, 0) = ${whole(pay[0])}; max(${whole(o.up)} − ${whole(o.strike)}, 0) = ${whole(pay[1])}`],
    ['average payoff', `${fmt(q, 3)} × ${whole(pay[0])} + ${fmt(p, 3)} × ${whole(pay[1])} = <b>${money(mean)}</b> on the date`],
    ['ancilla reads 1', `${money(mean)} / bound ${whole(i.bound)} = <b>${fmt(mean / i.bound, 4)}</b>`],
    ['price today', `${money(mean)} / ${fmt(1 + o.rate, 2)} = <b>${money(mean / (1 + o.rate))}</b>`],
  ].map(([k, v]) => `<span class="label">${k}</span><span>${v}</span>`).join('');
}
['c-down', 'c-up', 'c-rate', 'c-strike'].forEach((id) => document.getElementById(id).addEventListener('input', () => { if (engine) engine.refresh(); }));
let engine = null;
document.getElementById('try-strike').addEventListener('input', (ev) => { tryStrike = +ev.target.value; if (engine) engine.refresh(); });

run({
  fits: { task: 'estimation', steps: [
    'What is a call option on this asset worth today?',
    'Two scenarios with their pricing weights, money growing at a set rate, the contract’s payoff in each',
    'A price today, in dollars',
    'Amplitude estimation of the average payoff (the quantum step), scaled back to dollars and discounted',
    'Against the exact sum, classical Monte Carlo and ordinary sampling, with the work each needs counted',
    'A price under this model, not a forecast of the asset',
  ] },
  presetTitle: 'Pick an option: the notebook’s call, or another strike',
  settingTitle: 'Shots for each of the four circuits: more shots, a narrower estimate',
  page: 'price', firstPreset: 'k100', firstPart: 'contract',
  parts: ['contract', 'price', 'circuit', 'amplify', 'estimate', 'judge'],
  inputs: (o) => M.option(o),
  valid,
  unit: () => ({
    fmt: (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v).toFixed(2)}`,
    tick: (v, span) => `$${span < 4 ? v.toFixed(1) : v}`,
    name: 'price', axis: 'the option’s price today', explains: 'how well each price explains the counts',
  }),
  meta: (o, shots) => `strike $${o.strike} · ${shots} shots`,
  editMeta: (o) => `rate ${Math.round(o.rate * 100)}% · weights from no free money`,
  words: {
    idle: 'Press Simulate to price the option four ways, or “Edit model” to change it.',
    editing: 'Strike: the price the option lets you buy at. Up and Down: the asset’s price on the date in each scenario (it is $100 today). Rate: how much money grows by the date. The weights follow from the prices and the rate: they are the ones that price the asset itself at $100 today. The option pays what the price ends above the strike.',
    sampling: 'Sampling the four circuits…',
    exact: 'each payoff times its weight, discounted: possible only with few scenarios',
    draws: 'random scenarios',
  },

  // Edit mode draws the model: the asset today, its two prices on the date with their weights, money in the bank,
  // the strike, and what the option pays in each scenario.
  drawEditor({ S, money, whole, fmt, tag, box }) {
    const o = S.model, { w, h } = box(), pad = { l: 46, r: 12, t: 22, b: 26 };
    const lo = 40, hi = 200, Y = (v) => h - pad.b - ((v - lo) / (hi - lo)) * (h - pad.t - pad.b);
    const x0 = pad.l + (w - pad.l - pad.r) * 0.12, x1 = pad.l + (w - pad.l - pad.r) * 0.62, xp = pad.l + (w - pad.l - pad.r) * 0.82;
    const p = M.riskNeutral(o.down, o.up, o.rate), bank = M.TODAY * (1 + o.rate);
    let out = '';
    for (let v = lo; v <= hi; v += 20) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 6}" y="${Y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">$${v}</text>`;
    out += `<text x="${x0}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">today</text><text x="${x1}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">on the date</text><text x="${xp}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">the option pays</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(o.strike)}" y2="${Y(o.strike)}" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="6 4"/>`;
    out += tag(w - pad.r - 4, Y(o.strike) - 5, `strike ${whole(o.strike)}`, 'end', 'var(--accent)');
    out += `<line x1="${x0}" y1="${Y(M.TODAY)}" x2="${x1}" y2="${Y(bank)}" stroke="var(--muted)" stroke-dasharray="2 3"/>`;
    out += tag(x0 + 0.7 * (x1 - x0), Y(M.TODAY + 0.7 * (bank - M.TODAY)) - 5, `in the bank ${money(bank)}`, 'middle', 'var(--muted)', 400);
    for (const [price, weight, name] of [[o.up, p, 'up'], [o.down, 1 - p, 'down']]) {
      out += `<line x1="${x0}" y1="${Y(M.TODAY)}" x2="${x1}" y2="${Y(price)}" stroke="var(--ink)" stroke-width="2"/>`;
      out += tag((x0 + x1) / 2, (Y(M.TODAY) + Y(price)) / 2 + (name === 'up' ? -8 : 16), `weight ${fmt(weight, 3)}`, 'middle', 'var(--ink)', 400);
      out += `<circle cx="${x1}" cy="${Y(price)}" r="6" fill="var(--sheet)" stroke="var(--ink)" stroke-width="2"/>`;
      out += tag(x1 - 10, Y(price) + 4, `${name} ${whole(price)}`, 'end');
      const pay = M.payoff(price, o.strike);
      if (pay > 0) out += `<line x1="${xp}" x2="${xp}" y1="${Y(o.strike)}" y2="${Y(price)}" stroke="var(--accent)" stroke-width="6"/>`;
      out += tag(xp + 8, pay > 0 ? Y(price) + 4 : Y(o.strike) + (name === 'up' ? -6 : 16), `${name}: ${whole(pay)}`, 'start', pay > 0 ? 'var(--accent)' : 'var(--muted)');
    }
    out += `<circle cx="${x0}" cy="${Y(M.TODAY)}" r="6" fill="var(--ink)"/>`;
    out += tag(x0, Y(M.TODAY) - 10, `${whole(M.TODAY)}`, 'middle');
    return { html: out, label: `The asset is worth $100 today and ${whole(o.down)} or ${whole(o.up)} on the date; the strike is ${whole(o.strike)}` };
  },
  change(o, name, { by }) {
    const next = { ...o, [name]: +(o[name] + by).toFixed(4) }, [lo, hi] = LIMITS[name];
    if (next[name] < lo - 1e-9 || next[name] > hi + 1e-9) throw new Error(`${name === 'rate' ? 'The rate' : 'Prices'} stay within ${name === 'rate' ? '0% and 10%' : `$${lo} and $${hi}`}.`);
    M.checkOption(next);
    return next;
  },
  syncKnobs(o, { $, whole, pct }) {
    $('k-strike').textContent = whole(o.strike); $('k-up').textContent = whole(o.up);
    $('k-down').textContent = whole(o.down); $('k-rate').textContent = pct(o.rate);
  },

  audit: ({ S, done, money }) => {
    const o = done() && S.frame >= 0 ? S.run.outputs : null, shots = (S.run && S.run.value) || S.value;
    return ['One call option on one asset, in two price scenarios. Invented numbers.',
      'Two scenarios with their pricing weights; money growing at a set rate; a bound at least every payoff; a likelihood that assumes no noise.',
      'The exact sum of the two scenarios; classical Monte Carlo and ordinary sampling with the same shots.',
      o ? `The error against the exact price: ${money(o.error)}, from one run.` : 'The error against the exact price.',
      o ? `${o.work.shots.toLocaleString()} shots, ${(o.work.a_calls + o.work.a_inverse_calls).toLocaleString()} uses of A or its inverse, compiling four circuits, and the classical likelihood over a grid; on hardware, the queue too.`
        : `${4 * shots} shots over four circuits, every use of A or its inverse, compiling, and the classical likelihood; on hardware, the queue too.`,
      'One run, with the shots’ spread; noise the likelihood ignores; nothing about models of many scenarios, where an advantage would have to show.'];
  },
  checks: {
    contract: ({ S, money }) => {
      const o = S.model, at = Math.round((o.down + o.up) / 2);
      return [`If the asset ends at $${at}, halfway between the scenarios, what does the option pay?`,
        `max(${at} − ${o.strike}, 0) = <b>${money(Math.max(at - o.strike, 0))}</b>. ${at > o.strike ? 'It pays what the price ends above the strike.' : 'Nothing: the price ends at or below the strike, and the holder need not buy.'}`];
    },
    price: ({ S, fmt }) => {
      const o = S.model, p = (100 - o.down) / (o.up - o.down);
      return [`If money did not grow at all (a rate of 0%), what weight would the up scenario get?`,
        p > 0 && p < 1 ? `(100 − ${o.down}) / (${o.up} − ${o.down}) = <b>${fmt(p, 3)}</b>, against ${fmt((100 * (1 + o.rate) - o.down) / (o.up - o.down), 3)} now: the weights must price the asset at $100 with no growth.`
          : 'No weight works: with no growth, the asset would always beat money in the bank (free money).'];
    },
    circuit: ({ cur, fmt, money }) => {
      const P = cur().prepared;
      return [`If the bound were doubled to ${P.bound * 2}, what would the ancilla read 1 with, and would the price change?`,
        `${fmt(P.a_exact, 4)} / 2 = <b>${fmt(P.a_exact / 2, 4)}</b>, and the price is still ${money(P.exact)}: the bound only scales the probability, and is scaled back after. A smaller probability is harder to estimate to the same dollars.`];
    },
    amplify: ({ cur, fmt }) => {
      const P = cur().prepared, th = Math.asin(Math.sqrt(P.a_exact));
      return [`The workload stops at 4 steps. After 3 steps, what chance would the ancilla have of reading 1?`,
        `sin²(7θ) with θ = ${fmt(th, 4)}: <b>${fmt(Math.sin(7 * th) ** 2, 3)}</b>, against ${fmt(Math.sin(5 * th) ** 2, 3)} after 2 and ${fmt(Math.sin(9 * th) ** 2, 3)} after 4: more steps need not mean more 1s.`];
    },
    estimate: ({ S }) => {
      const shots = (S.run && S.run.value) || S.value, uses = shots * M.POWERS.reduce((t, k) => t + 2 * k + 1, 0);
      return [`At ${shots} shots a circuit, how many times do the amplified circuits use A or its inverse?`,
        `${shots} × (1 + 3 + 5 + 9) = <b>${uses.toLocaleString()}</b>: k steps use A 2k + 1 times. Ordinary sampling uses A ${(4 * shots).toLocaleString()} times; count the uses, not just the shots.`];
    },
    judge: ({ S, cur, money }) => {
      const P = cur().prepared, shots = 4 * ((S.run && S.run.value) || S.value);
      const half = 1.96 * Math.sqrt(P.a_exact * (1 - P.a_exact) / shots) * P.bound / P.discount;
      return [`Ordinary sampling’s 95% interval at ${shots.toLocaleString()} shots reaches ±${money(half)}. How many shots would halve it?`,
        `<b>${(4 * shots).toLocaleString()}</b>, four times as many: its error shrinks like 1/√N. Amplitude estimation’s promise is to shrink faster than that, at a cost in deeper circuits.`];
    },
  },
  shows: {
    // 1. The payoff, a hockey stick, with the two scenarios on it
    contract(ctx) {
      const { $, S, cur, money, whole, fmt, tag, ticks } = ctx;
      engine = ctx;
      if (tryStrike === null) tryStrike = S.model.strike;
      const slider = $('try-strike');
      slider.value = String(Math.min(120, Math.max(90, tryStrike)));
      const o = { ...S.model, strike: tryStrike }, P = tryStrike === S.model.strike ? cur().prepared : M.prepare(...pick(M.option(o)));
      const p = P.probabilities;
      $('try-strike-out').textContent = `$${tryStrike}: worth ${money(P.exact)} today${tryStrike === S.model.strike ? ' (the model’s strike)' : ''}`;
      const avgPrice = p[0] * o.down + p[1] * o.up, wrong = M.payoff(avgPrice, o.strike), right = p[0] * P.payoffs[0] + p[1] * P.payoffs[1];
      $('scen-rows').innerHTML = ['<span class="head">scenario</span><span class="head num">price on the date</span><span class="head num">payoff</span><span class="head num">weight</span>']
        .concat([['down', o.down, P.payoffs[0], p[0]], ['up', o.up, P.payoffs[1], p[1]]].map(([n, s, pay, wt]) =>
          `<span>${n}</span><span class="num">${whole(s)}</span><span class="num">${whole(pay)}</span><span class="num">${fmt(wt, 3)}</span>`)).join('');
      $('first-note').innerHTML = `Apply the payoff first, then average: ${fmt(p[0], 3)} × ${whole(P.payoffs[0])} + ${fmt(p[1], 3)} × ${whole(P.payoffs[1])} = <b>${money(right)}</b> on the date. Averaging the prices first (${money(avgPrice)}) and then the payoff would give ${money(wrong)}${Math.abs(wrong - right) > 1e-9 ? ', which is wrong' : ', the same here only by chance'}.`;
      const s = $('payoff');
      if (!s.clientWidth) return;
      const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 10, b: 24 };
      const lo = Math.min(o.down, o.strike) - 20, hi = Math.max(o.up, o.strike) + 20, top = Math.max(10, M.payoff(hi, o.strike)) * 1.1;
      const X = (v) => pad.l + ((v - lo) / (hi - lo)) * (w - pad.l - pad.r), Y = (v) => h - pad.b - (v / top) * (h - pad.t - pad.b);
      let out = '';
      for (const v of ticks(top, 3)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">$${v}</text>`;
      out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--ink)"/>`;
      out += `<polyline points="${X(lo)},${Y(0)} ${X(o.strike)},${Y(0)} ${X(hi)},${Y(M.payoff(hi, o.strike))}" fill="none" stroke="var(--ink)" stroke-width="2"/>`;
      out += `<text x="${X(o.strike)}" y="${h - 6}" font-size="9" text-anchor="middle" fill="var(--accent)">K ${whole(o.strike)}</text>`;
      for (const [price, name] of [[o.down, 'down'], [o.up, 'up']]) {
        const pay = M.payoff(price, o.strike);
        out += `<circle cx="${X(price)}" cy="${Y(pay)}" r="5" fill="var(--accent)" stroke="var(--sheet)"/>`;
        out += tag(X(price), Y(pay) - 8, `${name} ${whole(price)} → ${whole(pay)}`, 'middle', 'var(--ink)', 500);
      }
      s.innerHTML = out;
      $('payoff-key').textContent = 'S, the price on the date →';
    },

    // 2. The exact price, step by step
    price(ctx) {
      const { $, S, cur, money, whole, fmt } = ctx;
      engine = ctx;
      calculator($, S.model, money, whole, fmt);
      const o = S.model, P = cur().prepared, p = P.probabilities, bank = M.TODAY * (1 + o.rate);
      const avg = p[0] * P.payoffs[0] + p[1] * P.payoffs[1];
      const cell = (label, value, small) => `<div><span class="label">${label}</span><b>${value}</b><small>${small}</small></div>`;
      $('price-steps').innerHTML = [
        cell('Weights', `${fmt(p[0], 3)} down, ${fmt(p[1], 3)} up`, `${fmt(p[0], 3)} × ${whole(o.down)} + ${fmt(p[1], 3)} × ${whole(o.up)} = ${money(bank)} = $100 × ${fmt(1 + o.rate, 2)}: the asset priced right`),
        cell('Average payoff', money(avg), `on the date: ${fmt(p[0], 3)} × ${whole(P.payoffs[0])} + ${fmt(p[1], 3)} × ${whole(P.payoffs[1])}`),
        cell('Discount', `÷ ${fmt(1 + o.rate, 2)}`, `a dollar on the date is worth ${money(1 / (1 + o.rate))} today`),
        cell('Price today', money(P.exact), 'the exact sum: what every estimate is graded against'),
      ].join('');
    },

    // 3. The payoffs as the ancilla's probabilities, and the circuit A
    circuit({ $, cur, money, whole, fmt }) {
      const P = cur().prepared, p = P.probabilities, A = P.scenario_angles;
      $('amp-rows').innerHTML = ['<span class="head">scenario</span><span class="head num">weight</span><span class="head num">payoff</span><span class="head num">reads 1</span>']
        .concat(['down', 'up'].map((n, k) => `<span>${n}</span><span class="num">${fmt(p[k], 3)}</span><span class="num">${whole(P.payoffs[k])}</span><span class="num">${whole(P.payoffs[k])}/${whole(P.bound)} = ${fmt(P.payoffs[k] / P.bound, 3)}</span>`))
        .concat([`<span><b>a</b></span><span></span><span></span><span class="num"><b>${fmt(P.a_exact, 4)}</b></span>`]).join('');
      $('circuit-note').innerHTML = `The notebook writes one controlled rotation per scenario: RY(${fmt(A.value[0], 3)}) on the ancilla when down, RY(${fmt(A.value[1], 3)}) when up. Here it is two plain rotations of ${fmt(P.value[0], 3)} and ${fmt(P.value[1], 3)} between two CNOTs (a multiplexed rotation): the same circuit, with two two-qubit gates instead of four. ${whole(P.bound)} × ${fmt(P.a_exact, 4)} = ${money(P.bound * P.a_exact)} on the date, ${money(P.exact)} today. The model is only angles, so one approved circuit runs whatever the model.`;
      const s = $('circuit');
      if (!s.clientWidth) return;
      const w = s.clientWidth, y0 = 24, y1 = 66, x0 = 64, span = (w - x0 - 40) / 5, at = (k) => x0 + span * (k + 0.5);
      let out = `<text x="0" y="${y0 + 3}" font-size="10" fill="var(--muted)">scenario</text><text x="0" y="${y1 + 3}" font-size="10" fill="var(--muted)">ancilla</text>`;
      out += `<line x1="${x0 - 6}" x2="${w - 8}" y1="${y0}" y2="${y0}" stroke="var(--ink)"/><line x1="${x0 - 6}" x2="${w - 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/>`;
      const gate = (x, y, label, sub) => `<rect x="${x - 26}" y="${y - 12}" width="52" height="24" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x}" y="${y + 1}" font-size="10" text-anchor="middle" fill="var(--ink)">${label}</text><text x="${x}" y="${y + 10}" font-size="8" text-anchor="middle" fill="var(--muted)">${sub}</text>`;
      const cx = (x) => `<line x1="${x}" x2="${x}" y1="${y0}" y2="${y1 + 8}" stroke="var(--ink)"/><circle cx="${x}" cy="${y0}" r="3.5" fill="var(--ink)"/><circle cx="${x}" cy="${y1}" r="8" fill="var(--sheet)" stroke="var(--ink)"/><line x1="${x - 8}" x2="${x + 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/><line x1="${x}" x2="${x}" y1="${y1 - 8}" y2="${y1 + 8}" stroke="var(--ink)"/>`;
      out += gate(at(0), y0, 'RY', fmt(P.load[0], 3));
      out += gate(at(1), y1, 'RY', fmt(P.value[0], 3)) + cx(at(2)) + gate(at(3), y1, 'RY', fmt(P.value[1], 3)) + cx(at(4));
      out += `<rect x="${w - 34}" y="${y1 - 11}" width="22" height="22" fill="var(--sheet)" stroke="var(--ink)"/><path d="M${w - 30} ${y1 + 5} Q${w - 23} ${y1 - 7} ${w - 16} ${y1 + 5}" fill="none" stroke="var(--ink)"/>`;
      out += `<text x="${at(0)}" y="${y0 - 16}" font-size="9" text-anchor="middle" fill="var(--muted)">up with ${fmt(P.probabilities[1], 3)}</text>`;
      out += `<text x="${(at(1) + at(4)) / 2}" y="${y1 + 26}" font-size="9" text-anchor="middle" fill="var(--muted)">reads 1 with payoff / bound</text>`;
      s.innerHTML = out;
    },

    // 6. What this run showed
    judge({ $, S, cur, done, LAST, money }) {
      const P = cur().prepared, o = done() && S.frame >= LAST ? S.run.outputs : null;
      $('judge-note').innerHTML = !o ? 'Run it, and this says what the run showed.'
        : `This run: amplitude estimation ${money(o.estimate)}, ordinary sampling ${money(o.ordinary.estimate)}, Monte Carlo ${money(o.monte_carlo.estimate)}, against ${money(P.exact)} exactly. ` +
          (S.run.kind === 'hardware' && S.run.source === 'live'
            ? 'On hardware, noise pulls the amplified counts toward 1/2, and this likelihood has no noise term (as in the paper), so the deeper circuits can mislead the fit: the Backend tab’s Fig. 6 shows how far each count moved.'
            : 'On a simulator the only error is the shots’. On hardware, noise adds its own, most in the deepest circuits.');
    },
  },
});
