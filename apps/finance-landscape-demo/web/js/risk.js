import * as M from './model.js';
import { run } from './estimation.js';

// The Risk page: the course notebook's two loans (its section 1.4), the chance of a severe joint loss (or the
// expected loss) estimated four ways. Its model is the loans: { pd, lgd1, lgd2, rho, threshold, measure }, with pd and
// the LGDs in percent (a loan's loss in dollars is its LGD, on $100).
const valid = (m) => !!m && typeof m === 'object' && (() => { try { M.checkLoans(m); return true; } catch { return false; } })();
const OUTCOMES = ['neither', 'loan 1 only', 'loan 2 only', 'both'];
const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v).toFixed(2)}`;
const percent = (v, d = 2) => `${(100 * v).toFixed(d)}%`;
const severe = (m) => `a loss above $${m.threshold}`;

// The four joint outcomes as bars: at this dependence, and faintly at none. The likeliest outcome (usually neither)
// is cut short, so the rare ones can be seen; the ones losing more than the threshold are in the accent.
function jointChart(m, w, h, { tag }, top0 = 26) {
  const now = M.joint(m), none = M.joint({ ...m, rho: 0 }), pad = { l: 8, r: 8, t: top0, b: 40 };
  const others = [1, 2, 3].flatMap((k) => [now.probabilities[k], none.probabilities[k]]);
  const top = Math.max(0.12, 1.35 * Math.max(...others));
  const col = (w - pad.l - pad.r) / 4, Y = (v) => h - pad.b - (Math.min(v, top) / top) * (h - pad.t - pad.b);
  let out = `<line x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
  now.probabilities.forEach((p, k) => {
    const x = pad.l + col * (k + 0.5), bw = Math.min(46, col * 0.42), cut = p > top, hot = now.losses[k] > m.threshold;
    out += `<rect x="${x - bw - 2}" y="${Y(none.probabilities[k])}" width="${bw}" height="${h - pad.b - Y(none.probabilities[k])}" fill="none" stroke="var(--muted)" stroke-dasharray="3 2"/>`;
    out += `<rect x="${x + 2}" y="${Y(p)}" width="${bw}" height="${h - pad.b - Y(p)}" fill="${hot ? 'var(--accent)' : 'var(--ink)'}"/>`;
    if (cut) out += `<path d="M${x + 2} ${Y(top) + 8} l${bw / 2} -6 l${bw / 2} 6" fill="none" stroke="var(--sheet)" stroke-width="3"/>`;
    out += cut ? `<text x="${x + 2 + bw / 2}" y="${Y(top) + 24}" font-size="11" font-weight="600" text-anchor="middle" fill="var(--sheet)">${percent(p, 1)}</text>`
      : tag(x + 2 + bw / 2, Y(p) - 6, percent(p, 1), 'middle', hot ? 'var(--accent)' : 'var(--ink)', 600);
    out += `<text x="${x}" y="${h - pad.b + 14}" font-size="10" text-anchor="middle" fill="var(--ink)">${OUTCOMES[k]}</text>`;
    out += `<text x="${x}" y="${h - pad.b + 27}" font-size="10" text-anchor="middle" fill="${hot ? 'var(--accent)' : 'var(--muted)'}">loses $${now.losses[k]}</text>`;
  });
  return out;
}

let tryRho = null;                    // the dependence Fig. 2 is drawn at: the model's until the slider moves it
let engine = null, mixFor = null;
document.getElementById('try-rho').addEventListener('input', (ev) => { tryRho = +ev.target.value; if (engine) engine.refresh(); });
['c-pd', 'c-rho'].forEach((id) => document.getElementById(id).addEventListener('input', () => { if (engine) engine.refresh(); }));

// The calculator: the notebook's mixture, each joint outcome's probability worked out from PD and ρ
function mixture({ $, S }) {
  const key = JSON.stringify(S.model);
  if (mixFor !== key) { mixFor = key; $('c-pd').value = S.model.pd; $('c-rho').value = S.model.rho; }
  const pd = +$('c-pd').value, r = +$('c-rho').value;
  if (!(pd >= 1 && pd <= 30 && r >= 0 && r <= 1)) { $('c-mix').innerHTML = '<p class="note">PD is 1% to 30%, and ρ 0 to 1.</p>'; return; }
  const p = pd / 100, q = 1 - p, f = (v) => v.toFixed(4);
  const rows = [
    ['neither', `(1 − ${r}) × ${f(q)}² + ${r} × ${f(q)}`, (1 - r) * q * q + r * q],
    ['loan 1 only', `(1 − ${r}) × ${f(p)} × ${f(q)}`, (1 - r) * p * q],
    ['loan 2 only', `(1 − ${r}) × ${f(p)} × ${f(q)}`, (1 - r) * p * q],
    ['both', `(1 − ${r}) × ${f(p)}² + ${r} × ${f(p)}`, (1 - r) * p * p + r * p],
  ];
  $('c-mix').innerHTML = rows.map(([k, how, v]) => `<span class="label">${k}</span><span>${how} = <b>${(100 * v).toFixed(2)}%</b></span>`).join('')
    + `<span class="label">check</span><span>loan 1 defaults: ${(100 * (rows[1][2] + rows[3][2])).toFixed(2)}% (its PD, whatever ρ); the four add to ${(100 * rows.reduce((t, x) => t + x[2], 0)).toFixed(2)}%</span>`;
}

run({
  fits: { task: 'estimation', steps: [
    'How likely are the two loans to lose more than the threshold together?',
    'Each loan’s chance of default and loss given default, and how much their defaults depend on each other',
    'A probability (or the expected loss)',
    'Amplitude estimation of the tail probability (the quantum step)',
    'Against the exact sum, classical Monte Carlo and ordinary sampling',
    'Dependence moves the tail while the expected loss stays put; the answer is only as good as the dependence model',
  ] },
  presetTitle: 'Pick the loans: their dependence, or what to estimate',
  settingTitle: 'Shots for each of the four circuits: more shots, a narrower estimate',
  page: 'risk', firstPreset: 'rho8', firstPart: 'loans',
  parts: ['loans', 'dependence', 'circuit', 'amplify', 'estimate', 'judge'],
  inputs: (m) => M.loans(m),
  valid,
  unit: (m) => (m.measure === 'tail'
    ? { fmt: (v) => percent(v), tick: (v, span) => `${(100 * v).toFixed(span < 0.02 ? 2 : span < 0.2 ? 1 : 0)}%`,
      name: `chance of ${severe(m)}`, axis: `the chance of ${severe(m)} in a year`, explains: 'how well each chance explains the counts' }
    : { fmt: money, tick: (v, span) => `$${span < 4 ? v.toFixed(1) : v}`,
      name: 'expected loss', axis: 'the expected loss in a year', explains: 'how well each expected loss explains the counts' }),
  meta: (m, shots) => `${m.measure === 'tail' ? `P(loss > $${m.threshold})` : 'expected loss'} · dependence ${m.rho} · ${shots} shots`,
  editMeta: (m) => `default ${m.pd}% each · dependence ${m.rho}`,
  words: {
    idle: 'Press Simulate to estimate it four ways, or “Edit loans” to change them.',
    editing: 'Default: each loan’s chance of defaulting in a year. LGD: the share of a loan’s $100 lost if it defaults. ρ: how often the loans share a fate (0, never; 1, always). Severe: the loss above which a year counts as severe; the switch picks its chance or the expected loss. Solid bars: the four outcomes at this dependence; dashed: with none. More dependence moves probability to “neither” and “both”, while each loan’s own chance of default stays the same. In the accent: the outcomes counted as severe.',
    sampling: 'Sampling the four circuits…',
    exact: 'each outcome’s probability times what it counts, summed: possible only with few outcomes',
    draws: 'random years',
    amplify: (a, at) => (a < 0.15 ? `The event is rare: one shot in ${Math.round(1 / Math.max(a, 1e-9))} reads 1 from A alone, but after four steps ${Math.round(100 * at(4))} in a hundred do.` : ''),
    work: (o) => {
      if (o.ordinary.amplitude > 0.15) return '';
      const [lo, hi] = o.ordinary.interval;
      return `For a rare event that matters: A alone read 1 in only ${o.ordinary.hits} of ${o.ordinary.shots.toLocaleString()} shots, so ordinary sampling’s 95% interval runs from ${percent(lo)} to ${percent(hi)}.`;
    },
  },

  drawEditor(ctx) {
    const m = ctx.S.model, { w, h } = ctx.box(), { losses, probabilities } = M.joint(m);
    const tail = probabilities.reduce((t, p, k) => t + (losses[k] > m.threshold ? p : 0), 0);
    const el = probabilities.reduce((t, p, k) => t + p * losses[k], 0);
    let out = jointChart(m, w, h, ctx, 92);           // below the edit bar
    out += ctx.tag(12, 60, `expected loss ${money(el)}`, 'start', 'var(--ink)', 600);
    out += ctx.tag(12, 76, `chance of ${severe(m)} ${percent(tail)}`, 'start', 'var(--accent)', 600);
    return { html: out, label: `The four joint outcomes at a dependence of ${m.rho}: expected loss ${money(el)}, chance of ${severe(m)} ${percent(tail)}` };
  },
  change(m, name, how) {
    if (name === 'measure') return { ...m, measure: how.value };
    const next = { ...m, [name]: +(m[name] + how.by).toFixed(4) };
    M.checkLoans(next);
    return next;
  },
  syncKnobs(m, { $ }) {
    $('k-pd').textContent = `${m.pd}%`; $('k-rho').textContent = String(m.rho);
    $('k-lgd1').textContent = `${m.lgd1}%`; $('k-lgd2').textContent = `${m.lgd2}%`; $('k-threshold').textContent = `$${m.threshold}`;
    $('k-tail').setAttribute('aria-pressed', String(m.measure === 'tail'));
    $('k-expected').setAttribute('aria-pressed', String(m.measure === 'expected'));
  },

  audit: ({ S, done }) => {
    const o = done() && S.frame >= 0 ? S.run.outputs : null, shots = (S.run && S.run.value) || S.value, m = S.model;
    return ['Two invented loans of $100 each, and four joint outcomes.',
      `A chance of default of ${m.pd}% each, fixed losses given default, and a teaching mixture for dependence (ρ = ${m.rho}); a likelihood that assumes no noise.`,
      'The exact sum of the four outcomes; classical Monte Carlo and ordinary sampling with the same shots.',
      o ? `The error against the exact answer: ${m.measure === 'tail' ? `${(100 * o.error).toFixed(2)} percentage points` : `$${o.error.toFixed(2)}`}, from one run.` : 'The error against the exact answer.',
      o ? `${o.work.shots.toLocaleString()} shots, ${(o.work.a_calls + o.work.a_inverse_calls).toLocaleString()} uses of A or its inverse, compiling four circuits on three qubits, and the classical likelihood; on hardware, the queue too.`
        : `${4 * shots} shots over four circuits on three qubits, every use of A or its inverse, compiling, and the classical likelihood; on hardware, the queue too.`,
      'One run; noise the likelihood ignores; a dependence model that is not calibrated; nothing about portfolios of many loans.'];
  },
  checks: {
    loans: ({ S }) => {
      const m = S.model;
      return [`What does loan 1 alone lose on average in a year?`,
        `${m.pd}% × $${m.lgd1} = <b>${money(m.pd / 100 * m.lgd1)}</b>; loan 2, ${money(m.pd / 100 * m.lgd2)}. The expected loss is their sum, whatever the dependence.`];
    },
    dependence: ({ S }) => {
      const m = S.model;
      return [`At ρ = 1, shared fate, what is the chance both loans default in the same year?`,
        `(1 − 1) × p² + 1 × p = <b>${m.pd}%</b>: each year is shared, so they default together exactly as often as each defaults. At ρ = 0 it is ${percent((m.pd / 100) ** 2)}.`];
    },
    circuit: ({ S }) => {
      const m = S.model, j = M.joint(m), hot = OUTCOMES.filter((_, k) => j.losses[k] > m.threshold);
      return [m.measure === 'tail' ? `For which of the four outcomes is the ancilla set to read 1?` : `In which outcome does the ancilla read 1 most often?`,
        m.measure === 'tail' ? (hot.length ? `Only where the loss exceeds $${m.threshold}: <b>${hot.join(', ')}</b>. Its chance of reading 1 is then the chance of a severe loss.` : `None: no outcome loses more than $${m.threshold}, so the chance is 0.`)
          : `“Both”: each outcome reads 1 with its loss over $${m.lgd1 + m.lgd2}, so both defaulting reads 1 every time; the average is the expected loss over $${m.lgd1 + m.lgd2}.`];
    },
    amplify: ({ cur }) => {
      const P = cur().prepared, th = Math.asin(Math.sqrt(P.a_exact));
      return [`A alone reads 1 with chance ${percent(P.a_exact)}. After 4 steps, what share of shots read 1?`,
        `sin²(9θ) with θ = ${th.toFixed(4)}: <b>${percent(Math.sin(9 * th) ** 2, 1)}</b>. ${P.a_exact < 0.15 ? 'A rare event becomes a common one, which few shots can read.' : 'Amplification turns, and can turn past the top.'}`];
    },
    estimate: ({ S, cur }) => {
      const P = cur().prepared, shots = 4 * ((S.run && S.run.value) || S.value);
      return [`Ordinary sampling reads A alone ${shots.toLocaleString()} times. How many 1s should it expect?`,
        `${percent(P.a_exact)} × ${shots.toLocaleString()} ≈ <b>${Math.round(P.a_exact * shots)}</b>. ${P.a_exact * shots < 20 ? 'So few that one more or fewer moves the estimate a lot: why rare events need many samples.' : 'Enough for a steady estimate.'}`];
    },
    judge: ({ S, cur }) => {
      const P = cur().prepared, shots = 4 * ((S.run && S.run.value) || S.value), half = 1.96 * Math.sqrt(P.a_exact * (1 - P.a_exact) / shots);
      return [`How wide is ordinary sampling’s 95% interval on the ancilla’s chance here, and how many shots would halve it?`,
        `±${percent(half)} at ${shots.toLocaleString()} shots; halving it takes <b>${(4 * shots).toLocaleString()}</b>, four times as many.`];
    },
  },
  shows: {
    // 1. The loans, one at a time, and the expected loss
    loans({ $, S }) {
      const m = S.model;
      $('loan-rows').innerHTML = ['<span class="head">loan</span><span class="head num">PD</span><span class="head num">exposure</span><span class="head num">LGD</span><span class="head num">loss if it defaults</span>']
        .concat([[1, m.lgd1], [2, m.lgd2]].map(([n, lgd]) => `<span>loan ${n}</span><span class="num">${m.pd}%</span><span class="num">$100</span><span class="num">${lgd}%</span><span class="num">$${lgd}</span>`)).join('');
      const el = (m.pd / 100) * (m.lgd1 + m.lgd2);
      $('el-note').innerHTML = `The <b>expected loss</b> is easy: ${m.pd / 100} × $${m.lgd1} + ${m.pd / 100} × $${m.lgd2} = <b>${money(el)}</b> a year. Expected losses simply add up, whether defaults are independent or linked.`;
    },

    // 2. The four joint outcomes, independent and at this dependence
    dependence(ctx) {
      engine = ctx;
      if (tryRho === null) tryRho = ctx.S.model.rho;
      ctx.$('try-rho').value = String(tryRho);
      ctx.$('try-rho-out').textContent = `${tryRho.toFixed(1)}${Math.abs(tryRho - ctx.S.model.rho) < 1e-9 ? ' (the model’s)' : ''}`;
      mixture(ctx);
      const { $, S } = ctx, m = { ...S.model, rho: tryRho }, now = M.joint(m), none = M.joint({ ...m, rho: 0 });
      const tail = (j) => j.probabilities.reduce((t, p, k) => t + (j.losses[k] > m.threshold ? p : 0), 0);
      const el = (j) => j.probabilities.reduce((t, p, k) => t + p * j.losses[k], 0);
      $('joint-rows').innerHTML = [`<span class="head">outcome</span><span class="head num">loss</span><span class="head num"><span class="greek">ρ</span> = 0</span><span class="head num"><span class="greek">ρ</span> = ${m.rho}</span>`]
        .concat(OUTCOMES.map((name, k) => `<span>${name}</span><span class="num">$${now.losses[k]}</span><span class="num">${percent(none.probabilities[k], 1)}</span><span class="num">${percent(now.probabilities[k], 1)}</span>`)).join('');
      $('dep-note').innerHTML = `Expected loss: ${money(el(none))} independent, <b>${money(el(now))}</b> at ρ = ${m.rho}. The chance of ${severe(m)}: ${percent(tail(none))} independent, <b>${percent(tail(now))}</b> at ρ = ${m.rho}` +
        (tail(none) > 0 && tail(now) > tail(none) * 1.5 ? `, ${(tail(now) / tail(none)).toFixed(1)} times as likely. Knowing each loan’s PD does not settle the <b>tail</b>, the rare severe losses risk managers care about most.` : '.');
      $('joint-key').innerHTML = `┄ <span class="greek">ρ</span> = 0 · ■ <span class="greek">ρ</span> = ${m.rho} · <span style="color:var(--accent)">■</span> severe`;
      const s = $('joint');
      if (s.clientWidth) s.innerHTML = jointChart(m, s.clientWidth, s.clientHeight, ctx);
    },

    // 3. The outcomes as the ancilla's probabilities, and the circuit A on three qubits
    circuit({ $, S, cur, fmt }) {
      const m = S.model, P = cur().prepared;
      $('amp-rows').innerHTML = ['<span class="head">outcome</span><span class="head num">probability</span><span class="head num">loss</span><span class="head num">reads 1</span>']
        .concat(OUTCOMES.map((name, k) => `<span>${name}</span><span class="num">${percent(P.probabilities[k], 1)}</span><span class="num">$${M.joint(m).losses[k]}</span><span class="num">${fmt(P.payoffs[k] / P.bound, 3)}</span>`))
        .concat([`<span><b>a</b></span><span></span><span></span><span class="num"><b>${fmt(P.a_exact, 4)}</b></span>`]).join('');
      $('circuit-note').innerHTML = `Each rotation that depends on other qubits is a multiplexed rotation: plain rotations between CNOTs, two CNOTs for loan 2 (one control) and four for the ancilla (two). The notebook’s way, one controlled rotation per outcome, is the same circuit with several times the two-qubit gates, and on noisy machines the deeper form loses the amplified signal. ${m.measure === 'tail' ? `a = ${fmt(P.a_exact, 4)} is the chance of ${severe(m)} itself.` : `$${P.bound} × ${fmt(P.a_exact, 4)} = ${money(P.exact)}, the expected loss.`}`;
      const s = $('circuit');
      if (!s.clientWidth) return;
      const w = s.clientWidth, ys = [18, 52, 92], x0 = 62, cols = 13, span = (w - x0 - 36) / cols, at = (k) => x0 + span * (k + 0.5);
      let out = ['loan 1', 'loan 2', 'ancilla'].map((t, i) => `<text x="0" y="${ys[i] + 3}" font-size="10" fill="var(--muted)">${t}</text><line x1="${x0 - 6}" x2="${w - 8}" y1="${ys[i]}" y2="${ys[i]}" stroke="var(--ink)"/>`).join('');
      const gate = (x, y, sub) => `<rect x="${x - span / 2 + 2}" y="${y - 11}" width="${span - 4}" height="22" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x}" y="${y + 1}" font-size="9" text-anchor="middle" fill="var(--ink)">RY</text><text x="${x}" y="${y + 9}" font-size="7" text-anchor="middle" fill="var(--muted)">${sub}</text>`;
      const cx = (x, c, t) => `<line x1="${x}" x2="${x}" y1="${ys[c]}" y2="${ys[t] + 7}" stroke="var(--ink)"/><circle cx="${x}" cy="${ys[c]}" r="3.5" fill="var(--ink)"/><circle cx="${x}" cy="${ys[t]}" r="7" fill="var(--sheet)" stroke="var(--ink)"/><line x1="${x - 7}" x2="${x + 7}" y1="${ys[t]}" y2="${ys[t]}" stroke="var(--ink)"/><line x1="${x}" x2="${x}" y1="${ys[t] - 7}" y2="${ys[t] + 7}" stroke="var(--ink)"/>`;
      out += gate(at(0), ys[0], fmt(P.load[0], 2));
      out += gate(at(1), ys[1], fmt(P.load[1], 2)) + cx(at(2), 0, 1) + gate(at(3), ys[1], fmt(P.load[2], 2)) + cx(at(4), 0, 1);
      // the ancilla's four plain rotations, each followed by a CNOT from the loan whose bit changes next (Gray code)
      [0, 1, 0, 1].forEach((c, i) => { out += gate(at(5 + 2 * i), ys[2], fmt(P.value[i], 2)) + cx(at(6 + 2 * i), c, 2); });
      out += `<rect x="${w - 30}" y="${ys[2] - 10}" width="20" height="20" fill="var(--sheet)" stroke="var(--ink)"/><path d="M${w - 27} ${ys[2] + 5} Q${w - 20} ${ys[2] - 6} ${w - 13} ${ys[2] + 5}" fill="none" stroke="var(--ink)"/>`;
      s.innerHTML = out;
    },

    // 6. What this run showed
    judge({ $, S, cur, done, LAST, unit }) {
      const P = cur().prepared, U = unit(), o = done() && S.frame >= LAST ? S.run.outputs : null;
      $('judge-note').innerHTML = !o ? 'Run it, and this says what the run showed.'
        : `This run: amplitude estimation ${U.fmt(o.estimate)}, ordinary sampling ${U.fmt(o.ordinary.estimate)}, Monte Carlo ${U.fmt(o.monte_carlo.estimate)}, against ${U.fmt(P.exact)} exactly. ` +
          (S.run.kind === 'hardware' && S.run.source === 'live'
            ? 'On hardware the three-qubit circuits are deep after four steps, and noise pulls their counts toward 1/2; this likelihood has no noise term, so the fit can be misled. Dri and colleagues found the same: their deeper circuits did not recover the expected loss reliably.'
            : 'On a simulator the only error is the shots’. On hardware, noise adds its own, most in the deepest circuits: here three qubits, deeper than the Price page’s two.');
    },
  },
});
