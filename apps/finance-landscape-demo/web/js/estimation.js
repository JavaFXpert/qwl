import * as M from './model.js';
import { run as page } from './page.js';
import { showCard } from './card.js';

// What the estimation pages (Price, Risk) add to the page engine (page.js): the setting (shots per circuit point),
// Fig. 1 (the likelihood narrowing power by power, with each method's estimate under it), the amplification and
// estimate parts, and the Backend tab's rows, lanes and noise chart. A page passes its model, how it is edited, its
// units (unit(model) -> { fmt(v), tick(v, span), name, axis, explains }), its own parts and its words
// (words: { idle, editing, sampling, exact, draws, amplify?, work? }); see price.js.
const SHOTS = [64, 128, 256, 512, 1024];        // per circuit point; the job has seven
const POINTS = M.POWERS.length + 3;             // A alone at four points, and three amplified circuits
const LAST = M.POWERS.length;                   // frames 0 .. LAST - 1 add a power's counts; frame LAST adds the rest
const POINTS_A = 4;                              // ordinary sampling reads A alone at four of the seven circuit points
const ROWS = [['amplified', 'Amplitude estimation'], ['ordinary', 'Ordinary sampling'], ['monte_carlo', 'Monte Carlo']];

const seen = ({ S, done }) => (done() ? S.run.outputs.trace : []).slice(0, Math.min(S.frame, LAST - 1) + 1);

// The likelihood drawn over the values in view, densely: log L(a) = sum of hits log p + misses log(1 - p), with
// p = sin^2((2k + 1) theta) and a = sin^2 theta, scaled so its highest point in view is 1.
function curve(P, rows, X, Y, lo, hi, points = 600) {
  const ll = [];
  for (let i = 0; i <= points; i++) {
    const value = lo + ((hi - lo) * i) / points, a = Math.min(1, Math.max(0, (value * P.discount) / P.bound)), theta = Math.asin(Math.sqrt(a));
    let v = 0;
    for (const r of rows) {
      const p = Math.sin((2 * r.power + 1) * theta) ** 2;
      v += (r.hits ? r.hits * Math.log(p) : 0) + (r.shots - r.hits ? (r.shots - r.hits) * Math.log(1 - p) : 0);
    }
    ll.push([value, v]);
  }
  const top = Math.max(...ll.map(([, v]) => v).filter(Number.isFinite));
  return ll.map(([value, v]) => `${X(value).toFixed(1)},${Y(Number.isFinite(v) ? Math.exp(v - top) : 0).toFixed(1)}`).join(' ');
}
// The values in view: all of them before a run; after one, where A alone's counts leave the value plausible (the
// widest curve), with every estimate and the exact value, so each later power visibly narrows the curve.
function view({ S, cur, done }) {
  const P = cur().prepared, top = P.bound / P.discount;
  if (!done()) return [0, top];
  if (S.run.view0) return S.run.view0;
  const o = S.run.outputs, { amplitudes, loglike } = M.likelihood(o.trace.slice(0, 1), 4001);
  let best = -Infinity; for (const v of loglike) best = Math.max(best, v);
  const keep = [P.exact, o.estimate, ...o.ordinary.interval, ...o.monte_carlo.interval];
  amplitudes.forEach((a, g) => { if (loglike[g] - best > Math.log(1e-3)) keep.push((P.bound * a) / P.discount); });
  const lo = Math.min(...keep), hi = Math.max(...keep);
  const room = Math.max(0.15 * (hi - lo), 0.02 * top);
  S.run.view0 = [Math.max(0, lo - room), Math.min(top, hi + room)];
  return S.run.view0;
}
function spanTicks(lo, hi, n) {
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((x) => x >= raw);
  const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function figure(ctx) {
  lastCtx = ctx;
  const { S, cur, done, tag, unit, box } = ctx;
  const P = cur().prepared, U = unit(), { w, h } = box(), [lo, hi] = view(ctx);
  const pad = { l: 16, r: 16, t: 26, b: 30 }, rowH = 26, stripH = ROWS.length * rowH + 8;
  const base = h - pad.b - stripH;                    // the likelihood sits above the strip of estimates
  const X = (v) => pad.l + ((v - lo) / (hi - lo)) * (w - pad.l - pad.r), Y = (v) => base - v * (base - pad.t - 14);
  let out = '';
  for (const v of spanTicks(lo, hi, w < 420 ? 4 : 8)) {
    out += `<line x1="${X(v)}" x2="${X(v)}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--grid)"/><text x="${X(v)}" y="${h - pad.b + 14}" font-size="10" text-anchor="middle" fill="var(--muted)">${U.tick(v, hi - lo)}</text>`;
  }
  out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${base}" y2="${base}" stroke="var(--ink)"/><line x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
  out += `<text x="${(pad.l + w - pad.r) / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="var(--muted)">${U.axis}</text>`;
  out += `<text x="${pad.l + 2}" y="${pad.t - 10}" font-size="10" fill="var(--muted)">${U.explains}</text>`;
  // the setting, drawn while the Estimate part is open (as the portfolio page draws its line of equal score with its
  // Score part): how far ordinary sampling's 95% interval reaches from the exact answer at these shots
  const shots = POINTS_A * ((S.run && S.run.value) || S.value), a = P.a_exact, showBand = ctx.part() === 'estimate';
  const half = 1.96 * Math.sqrt(Math.max(a * (1 - a), 0) / shots) * (P.bound / P.discount);
  const bx0 = X(Math.max(lo, P.exact - half)), bx1 = X(Math.min(hi, P.exact + half));
  if (showBand) out += `<g data-band="ordinary"><rect x="${bx0}" y="${pad.t}" width="${Math.max(1, bx1 - bx0)}" height="${base - pad.t}" fill="var(--accent)" fill-opacity="0.07"/>`;
  if (showBand) out += `<line x1="${bx0}" x2="${bx0}" y1="${pad.t}" y2="${base}" stroke="var(--accent)" stroke-opacity="0.5" stroke-dasharray="2 3"/><line x1="${bx1}" x2="${bx1}" y1="${pad.t}" y2="${base}" stroke="var(--accent)" stroke-opacity="0.5" stroke-dasharray="2 3"/>`;
  if (showBand) out += `<text x="${bx1 + 4 < w - 150 ? bx1 + 4 : bx0 - 4}" y="${base - 6}" font-size="9" text-anchor="${bx1 + 4 < w - 150 ? 'start' : 'end'}" fill="var(--accent)">± ${U.fmt(half)}: ordinary sampling at ${shots.toLocaleString()} shots</text></g>`;
  const rows = seen(ctx), estimates = {};
  if (rows.length) {
    if (rows.length > 1) out += `<polyline points="${curve(P, rows.slice(0, -1), X, Y, lo, hi)}" fill="none" stroke="var(--muted)" stroke-width="1" stroke-dasharray="3 3"/>`;
    const pts = curve(P, rows, X, Y, lo, hi);
    out += `<polygon points="${X(lo)},${base} ${pts} ${X(hi)},${base}" fill="var(--accent)" opacity="0.12"/>`;
    out += `<polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    estimates.amplified = (P.bound * M.mostLikely(rows)) / P.discount;
  } else {
    out += `<text x="${(pad.l + w - pad.r) / 2}" y="${(pad.t + base) / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">${S.run && !done() ? 'Running…' : 'Press Simulate: each amplified circuit’s counts narrow the curve'}</text>`;
  }
  const o = done() && S.frame >= LAST ? S.run.outputs : null;
  // the strip: each method's estimate, with its interval where it has one
  ROWS.forEach(([key, label], i) => {
    const top = base + 6 + i * rowH, y = top + 17;
    const at = key === 'amplified' ? estimates.amplified : o ? o[key].estimate : null;
    out += `<g data-method="${key}" style="cursor:pointer"><rect x="${pad.l}" y="${top}" width="${w - pad.l - pad.r}" height="${rowH}" fill="transparent"/>`;
    out += `<text x="${pad.l + 2}" y="${top + 8}" font-size="10" fill="var(--muted)">${label}${at == null ? '' : ' · tap for its card'}</text></g>`;
    if (at == null) return;
    if (key !== 'amplified') {
      const [a, b] = o[key].interval;
      out += `<line x1="${X(a)}" x2="${X(b)}" y1="${y}" y2="${y}" stroke="var(--ink)" stroke-width="2"/><line x1="${X(a)}" x2="${X(a)}" y1="${y - 4}" y2="${y + 4}" stroke="var(--ink)"/><line x1="${X(b)}" x2="${X(b)}" y1="${y - 4}" y2="${y + 4}" stroke="var(--ink)"/>`;
    }
    if (key === tapped) out += `<circle cx="${X(at)}" cy="${y}" r="10" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    out += `<circle cx="${X(at)}" cy="${y}" r="4.5" fill="${key === 'amplified' ? 'var(--accent)' : 'var(--ink)'}" stroke="var(--sheet)"/>`;
    const right = key === 'amplified' ? X(at) + 8 : X(o[key].interval[1]) + 6;
    out += `<text x="${right}" y="${y + 4}" font-size="10" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">${U.fmt(at)}</text>`;
  });
  // the exact value: the answer key, used only to grade
  out += `<g data-method="exact" style="cursor:pointer"><line x1="${X(P.exact)}" x2="${X(P.exact)}" y1="${pad.t - 2}" y2="${h - pad.b}" stroke="transparent" stroke-width="14"/><line x1="${X(P.exact)}" x2="${X(P.exact)}" y1="${pad.t - 2}" y2="${h - pad.b}" stroke="${tapped === 'exact' ? 'var(--accent)' : 'var(--ink)'}" stroke-width="${tapped === 'exact' ? 2.5 : 1.5}" stroke-dasharray="6 4"/></g>`;
  out += tag(X(P.exact) + (X(P.exact) > w * 0.7 ? -6 : 6), pad.t + 8, `exact ${U.fmt(P.exact)}`, X(P.exact) > w * 0.7 ? 'end' : 'start');
  return { html: out, label: describe(ctx) };
}
function describe(ctx) {
  const { S, cur, done, unit } = ctx, P = cur().prepared, U = unit();
  if (!done() || S.frame < 0) return `The exact ${U.name} is ${U.fmt(P.exact)}; run it to estimate it`;
  const rows = seen(ctx), est = (P.bound * M.mostLikely(rows)) / P.discount;
  return `After the counts of ${rows.length} of 4 circuits, the most likely ${U.name} is ${U.fmt(est)}, against ${U.fmt(P.exact)} exactly`;
}

// Amplify: sin^2((2k + 1) theta), the noise-free curve, the integer steps, and the run's frequencies
function wave(ctx, words) {
  const { $, cur, done, fmt } = ctx;
  const P = cur().prepared, theta = Math.asin(Math.sqrt(P.a_exact)), at = (k) => Math.sin((2 * k + 1) * theta) ** 2;
  const vals = [0, 1, 2, 3, 4].map(at);
  $('wave-note').innerHTML = `At a = ${fmt(P.a_exact, P.a_exact < 0.1 ? 4 : 3)}, after 1, 2 and 4 steps the ancilla reads 1 with probability ${M.POWERS.slice(1).map((k) => fmt(at(k), 2)).join(', ')}: more steps need not mean more 1s. Each step uses A twice more (A⁻¹ then A), so the circuits grow deeper; the four powers together rule out the angles that would explain one count as well.` + (words.amplify ? ` ${words.amplify(P.a_exact, at)}` : '');
  $('amp-key').innerHTML = `● noise-free · <span style="color:var(--accent)">×</span> ${done() ? 'this run' : 'run it'}`;
  const s = $('wave');
  if (!s.clientWidth) return;
  const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 8, b: 24 }, kmax = 4.4;
  const X = (k) => pad.l + (k / kmax) * (w - pad.l - pad.r), Y = (v) => h - pad.b - v * (h - pad.t - pad.b);
  let out = '';
  for (const v of [0, 0.5, 1]) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${v}</text>`;
  for (let k = 0; k <= 4; k++) out += `<text x="${X(k)}" y="${h - 8}" font-size="9" text-anchor="middle" fill="var(--muted)">${k}</text>`;
  out += `<text x="${w - pad.r}" y="${h - 8}" font-size="9" text-anchor="end" fill="var(--muted)">steps k</text>`;
  out += `<text x="${pad.l + 4}" y="${pad.t + 8}" font-size="9" fill="var(--muted)">chance the ancilla reads 1</text>`;
  const pts = Array.from({ length: 177 }, (_, i) => { const k = (i / 176) * kmax; return `${X(k).toFixed(1)},${Y(at(k)).toFixed(1)}`; }).join(' ');
  out += `<polyline points="${pts}" fill="none" stroke="var(--muted)" stroke-dasharray="3 3"/>`;
  vals.forEach((v, k) => { out += `<circle cx="${X(k)}" cy="${Y(v)}" r="4" fill="var(--ink)"/>`; });
  if (done()) for (const r of seen(ctx)) {
    const x = X(r.power), y = Y(r.hits / r.shots);
    out += `<path d="M${x - 5} ${y - 5}L${x + 5} ${y + 5}M${x + 5} ${y - 5}L${x - 5} ${y + 5}" stroke="var(--accent)" stroke-width="2.5"/>`;
  }
  s.innerHTML = out;
}

// A card for a method tapped in Fig. 1: its estimate, its error against the exact answer, its interval and its work
let lastCtx = null, tapped = null;            // the method whose card is open: ringed in Fig. 1
function methodCard(key) {
  const ctx = lastCtx;
  if (!ctx) return;
  const { S, cur, done, LAST, unit } = ctx, P = cur().prepared, U = unit(), rows = seen(ctx);
  const o = done() && S.frame >= LAST ? S.run.outputs : null, err = (v) => `${v - P.exact >= 0 ? '+' : '−'}${U.fmt(Math.abs(v - P.exact))}`;
  const amplified = rows.length ? (P.bound * M.mostLikely(rows)) / P.discount : null;
  const values = { amplified, ordinary: o && o.ordinary.estimate, monte_carlo: o && o.monte_carlo.estimate };
  const ranked = Object.entries(values).filter(([, v]) => v != null).sort((a, b) => Math.abs(a[1] - P.exact) - Math.abs(b[1] - P.exact)).map(([k]) => k);
  const place = (k) => (ranked.length < 2 ? '' : `It is ${['the closest', 'the second closest', 'the farthest'][ranked.indexOf(k)]} of the ${ranked.length} estimates so far.`);
  const interval = ([a, b]) => `${U.fmt(a)} to ${U.fmt(b)}, 95%`;
  const cards = {
    exact: () => ['The exact answer', [['value', U.fmt(P.exact)], ['how', `each scenario’s ${U.name === 'expected loss' ? 'loss' : 'value'} times its probability, summed`]],
      'The answer key: it grades the methods and never makes an estimate. With few scenarios it is the cheapest of all.'],
    amplified: () => ['Amplitude estimation', [['estimate', amplified == null ? 'run it' : U.fmt(amplified)], ['error', amplified == null ? '—' : err(amplified)],
      ['from', `the counts of ${rows.length} of 4 circuits: A after ${rows.map((r) => r.power).join(', ')} steps`],
      ['work', o ? `${o.work.shots.toLocaleString()} shots; A or its inverse ${(o.work.a_calls + o.work.a_inverse_calls).toLocaleString()} times` : 'shots × (2k + 1) uses of A, per circuit']],
      amplified == null ? '' : `The most likely value of the likelihood over the counts so far. ${place('amplified')}`],
    ordinary: () => ['Ordinary sampling', o ? [['estimate', U.fmt(o.ordinary.estimate)], ['error', err(o.ordinary.estimate)], ['interval', interval(o.ordinary.interval)],
      ['work', `${o.ordinary.shots.toLocaleString()} shots of A alone, A ${o.ordinary.a_calls.toLocaleString()} times`]] : [['estimate', 'once the run is shown whole']],
      o ? `The share of 1s from A alone, scaled: no amplification. ${place('ordinary')}` : ''],
    monte_carlo: () => ['Monte Carlo', o ? [['estimate', U.fmt(o.monte_carlo.estimate)], ['error', err(o.monte_carlo.estimate)], ['interval', interval(o.monte_carlo.interval)],
      ['work', `${o.monte_carlo.draws.toLocaleString()} random draws on a classical computer`]] : [['estimate', 'once the run is shown whole']],
      o ? `Classical: random scenarios drawn from the model and averaged; no circuit. ${place('monte_carlo')}` : ''],
  };
  tapped = showCard(key, ...cards[key]()) ? key : null;
  ctx.refresh();
}
document.addEventListener('card-closed', () => { if (tapped !== null) { tapped = null; if (lastCtx) lastCtx.refresh(); } });
document.getElementById('plane').addEventListener('click', (ev) => {
  const g = ev.target.closest('[data-method]');
  if (g) methodCard(g.dataset.method);
});

// The model amplitude estimation works on, in symbols, with this model's numbers
function modelBox({ $, cur, fmt }, U) {
  const P = cur().prepared, a = P.a_exact, theta = Math.asin(Math.sqrt(a));
  const after = M.POWERS.map((k) => `k = ${k}: ${fmt(Math.sin((2 * k + 1) * theta) ** 2, 3)}`).join(' · ');
  $('model-box').innerHTML = `<p class="label">The model amplitude estimation works on</p>
    <p class="math">a = Σᵢ pᵢ · payoffᵢ / bound = ${fmt(a, 4)} = sin²θ, so θ = ${fmt(theta, 4)}</p>
    <p class="math">after k steps, P(ancilla reads 1) = sin²((2k + 1)θ): ${after}</p>
    <p class="math">L(θ) = Πₖ sin²((2k + 1)θ)<sup>hₖ</sup> · cos²((2k + 1)θ)<sup>nₖ − hₖ</sup></p>
    <p class="note">pᵢ: each scenario’s weight; hₖ of nₖ shots read 1 after k steps. The estimate is the θ that makes L largest; then ${U.name} = bound · sin²θ${P.discount !== 1 ? ' / discount' : ''} = ${U.fmt(P.exact)} exactly. The circuit never sees a, only each scenario’s angle.</p>`;
}

// Estimate: the four methods, and the work each took
function methods(ctx, words) {
  const { $, S, cur, done, unit } = ctx;
  const P = cur().prepared, U = unit(), o = done() ? S.run.outputs : null, n = M.POWERS.length * S.value;
  const cell = (label, value, small) => `<div><span class="label">${label}</span><b>${value}</b><small>${small}</small></div>`;
  const iv = (x) => `${U.fmt(x.interval[0])} to ${U.fmt(x.interval[1])}`;
  $('methods').innerHTML = [
    cell('Exact sum', U.fmt(P.exact), words.exact),
    cell('Monte Carlo', o ? U.fmt(o.monte_carlo.estimate) : '—', o ? `${o.monte_carlo.draws.toLocaleString()} ${words.draws}; 95%: ${iv(o.monte_carlo)}` : `${n.toLocaleString()} ${words.draws}, averaged`),
    cell('Ordinary sampling', o ? U.fmt(o.ordinary.estimate) : '—', o ? `A alone, ${o.ordinary.shots.toLocaleString()} shots: the fraction of 1s; 95%: ${iv(o.ordinary)}` : 'A alone, measured over and over: Monte Carlo on a quantum computer'),
    cell('Amplitude estimation', o ? U.fmt(o.estimate) : '—', o ? `${o.work.shots.toLocaleString()} shots after 0, 1, 2 and 4 steps, one likelihood over all their counts` : 'A after 0, 1, 2 and 4 steps, and one likelihood over all the counts'),
  ].join('');
  if (!o) { $('work-note').textContent = 'Run it to count the work.'; return; }
  const deepest = Math.max(...o.trace.map((r) => r.depth)), shallow = o.trace[0].depth;
  $('work-note').innerHTML = `<b>Count the work, not just the shots.</b> Both quantum methods used ${o.work.shots.toLocaleString()} shots. Ordinary sampling used A ${o.ordinary.a_calls.toLocaleString()} times; the amplified circuits used A or its inverse ${(o.work.a_calls + o.work.a_inverse_calls).toLocaleString()} times, in circuits up to ${Math.round(deepest / shallow)} times deeper (depth ${deepest} against ${shallow}). With one run of each, whichever lands closest says nothing about which method is better.` + (words.work ? ` ${words.work(o, P, U)}` : '');
}

// The Backend tab: the circuits, and the one job of seven circuit points
function backendRows({ cur }, hw) {
  const n = cur().inputs.scenario_qubits, depths = M.POWERS.map((k) => M.depth(n, k));
  return [['Execution', hw ? 'Classical preparation, then one Sampler job' : 'Classical preparation, then sampling'],
    ['Circuits', `4 × ${n + 1} qubits · depth ${depths[0]} to ${depths[depths.length - 1]}`]];
}
function lanes(ctx, { hw, machine, value, prepDone, jobDone, running }) {
  const boxes = Array.from({ length: POINTS }, () => `<i class="${jobDone ? 'done' : running ? 'now' : ''}"></i>`).join('');
  return {
    title: hw ? `Fig. 5 — One job on ${machine}: seven circuit points` : 'Fig. 5 — Execution: seven circuit points',
    html: `<div class="lane"><span>prepare</span><div class="track"><i class="sample${prepDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>sample</span><div class="track">${boxes}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : `${(POINTS * value).toLocaleString()} shots`}</span></div>` +
      `<div class="lane"><span>estimate</span><div class="track"><i class="sample${jobDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>`,
  };
}

// Noise, power by power: the ancilla's noise-free probability, the band the shots alone allow (two standard
// errors), and the run's own frequency. A device answering at random reads 1 half the time.
function noise({ $, S, cur, done, say }) {
  const s = $('noise');
  if (!s.clientWidth) return;
  const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 8, b: 24 };
  const o = done() ? S.run.outputs : null;
  if (!o) { say(s, 'Run it to compare'); $('noise-key').textContent = ''; $('noise-note').textContent = ''; return; }
  const P = cur().prepared, theta = Math.asin(Math.sqrt(P.a_exact));
  const rows = o.trace.map((r) => {
    const ideal = Math.sin((2 * r.power + 1) * theta) ** 2, e = 2 * Math.sqrt((ideal * (1 - ideal)) / r.shots);
    return { ...r, ideal, lo: Math.max(0, ideal - e), hi: Math.min(1, ideal + e), seen: r.hits / r.shots };
  });
  const X = (i) => pad.l + ((i + 0.5) / rows.length) * (w - pad.l - pad.r), Y = (v) => h - pad.b - v * (h - pad.t - pad.b);
  let out = '';
  for (const v of [0, 0.5, 1]) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${v}</text>`;
  out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0.5)}" y2="${Y(0.5)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
  rows.forEach((r, i) => {
    out += `<rect x="${X(i) - 10}" y="${Y(r.hi)}" width="20" height="${Math.max(1, Y(r.lo) - Y(r.hi))}" fill="var(--ink)" opacity="0.1"/>`;
    out += `<line x1="${X(i) - 12}" x2="${X(i) + 12}" y1="${Y(r.ideal)}" y2="${Y(r.ideal)}" stroke="var(--ink)" stroke-width="2"/>`;
    out += `<circle cx="${X(i)}" cy="${Y(r.seen)}" r="4.5" fill="var(--accent)"/>`;
    out += `<text x="${X(i)}" y="${h - 8}" font-size="9" text-anchor="middle" fill="var(--muted)">${r.power} step${r.power === 1 ? '' : 's'}</text>`;
  });
  s.innerHTML = out;
  $('noise-key').innerHTML = `— no noise · ░ ${rows[0].shots} shots’ spread · <span style="color:var(--accent)">●</span> measured · ┄ at random`;
  const off = rows.filter((r) => r.seen < r.lo - 1e-9 || r.seen > r.hi + 1e-9).length;
  $('noise-note').textContent = S.run.kind === 'hardware' && S.run.source === 'live'
    ? `${off} of ${rows.length} measured frequencies sit outside what the shots alone explain: that is the hardware’s noise, which pulls them toward 1/2, most in the deepest circuits.`
    : 'On a simulator each frequency stays within about the band its shots allow. On hardware, noise pulls them toward 1/2, the more the deeper the circuit.';
}

export function run(spec) {
  const words = {
    hardware: 'One job on the quantum computer: A alone, and after 1, 2 and 4 steps of amplification…',
    plan: 'The angles are worked out on a classical computer; one job samples A alone four times and after 1, 2 and 4 steps; a classical fit makes the estimate.',
    ...spec.words,
  };
  page({
    setting: { key: 'shots', choices: SHOTS, fallback: 256, label: (v) => `Shots: ${POINTS} × ${v} = ${(POINTS * v).toLocaleString()}`, option: (v) => `${v} a circuit` },
    frames: LAST,
    prepare: (i) => M.prepare(i.scenario_qubits, i.probabilities, i.payoffs, i.bound, i.discount),
    compute: (inputs, shots) => M.computeRun(inputs, shots),
    complete: (o) => Array.isArray(o.trace),
    figure,
    scrubText: ({ S }) => (S.frame >= LAST ? 'All four methods' : `${M.POWERS[Math.max(0, S.frame)]} steps · ${S.frame + 1}/${LAST}`),
    doneHint: (ctx) => `${describe(ctx)}. The dashed line is the exact ${ctx.unit().name}: it grades the estimates, never makes them.`,
    backendRows, lanes, noise,
    ...spec,
    words,
    shows: { amplify: (ctx) => wave(ctx, words), estimate: (ctx) => methods(ctx, words), ...spec.shows,
      circuit: (ctx) => { if (spec.shows.circuit) spec.shows.circuit(ctx); modelBox(ctx, spec.unit(ctx.S.model)); } },
  });
}
