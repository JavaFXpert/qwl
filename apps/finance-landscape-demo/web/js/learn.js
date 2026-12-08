import * as L from './learning.js';
import { run } from './page.js';
import { showCard } from './card.js';
import { openSandbox } from './sandbox.js';

// The Learn page: the course notebook's quantum features (its section 1.5), compared fairly with the original
// features, a classical quadratic map and a constant baseline. Its model is a dataset: { dataset }; its setting is
// the estimator's precision. The observations come with the recordings.
const RECORDED = await fetch('data/learn.json').then((r) => r.json());
const DATASETS = Object.fromEntries(RECORDED.map((p) => [p.model.dataset, p]));
const NAMES = { original: 'original features', quadratic: 'quadratic map', quantum: 'quantum features', constant: 'constant probability' };
const ROLE = { original: 'The raw inputs: can the classifier manage without help?', quadratic: 'A classical nonlinear map: x₁, x₂, x₁², x₁x₂, x₂²',
  quantum: 'The quantum map: five expectation values', constant: 'Always the training rows’ share of label 1: knowing nothing' };
const points = (m) => DATASETS[m.dataset].points;
const fmt3 = (v) => v.toFixed(3);
let rep = (() => { try { return localStorage.getItem('finance-landscape-demo.learn.rep') || 'quantum'; } catch { return 'quantum'; } })();
let shading = null;                                  // the last grid of predictions drawn, and what it was drawn for
let engine = null;                                   // the page engine's context, kept from its last call
let tuned = null;                                    // each representation's validation loss at each C, by dataset
let chosen = null;                                   // the observation tapped, and where Fig. 1 drew it
let drawn = null;

// what a classifier of one representation predicts at a point, from the run's model
function featuresAt(name, scaler, x1, x2) {
  const s = [(x1 - scaler.mean[0]) / scaler.scale[0], (x2 - scaler.mean[1]) / scaler.scale[1]];
  return name === 'original' ? s : name === 'quadratic' ? L.quadratic(s) : L.exactFeatures(L.anglesOf(s));
}

run({
  fits: { task: 'learning', steps: [
    'Will a request to trade fill? (Here, a synthetic stand-in with two features.)',
    'Observations with features and a label, split once into training, validation and test rows',
    'A probability for each new observation, scored on rows the model never saw',
    'A fixed circuit turns each observation into five expectation values (the quantum step); a classical classifier learns',
    'The same classifier and tuning for the original and quadratic features and a constant; the test rows used once',
    'A better score is not a speedup, nor a trading profit',
  ] },
  presetTitle: 'Pick a dataset: the notebook’s moons, circles or a checkerboard',
  settingTitle: 'How precisely each feature is estimated on hardware; on the simulator the features are exact',
  page: 'learn', firstPreset: 'moons', firstPart: 'observe', editable: false,
  parts: ['observe', 'features', 'fair', 'results', 'judge'],
  setting: { key: 'precision', choices: [0.05, 0.1], fallback: 0.05, label: (v) => `Precision: ±${v} a value`,
    option: (v) => `${v} (about ${Math.round(1 / v / v)} shots a basis)` },
  frames: 0,
  inputs: (m) => {
    if (!DATASETS[m.dataset]) throw new Error('The dataset is moons, circles or xor.');
    return { dataset: m.dataset };
  },
  compute: (inputs) => L.computeRun(DATASETS[inputs.dataset].points),
  complete: (o) => Array.isArray(o.results),
  valid: (m) => !!m && typeof m.dataset === 'string' && !!DATASETS[m.dataset],
  meta: (m) => `${DATASETS[m.dataset].name} · 240 observations`,
  editMeta: () => '', drawEditor: () => ({ html: '', label: '' }), change: (m) => m, syncKnobs: () => {},
  scrubText: () => '',
  doneHint: ({ S }) => {
    const r = Object.fromEntries(S.run.outputs.results.map((x) => [x.representation, x]));
    return `Test log loss: original ${fmt3(r.original.test_log_loss)}, quadratic ${fmt3(r.quadratic.test_log_loss)}, quantum ${fmt3(r.quantum.test_log_loss)}; a constant scores ${fmt3(r.constant.test_log_loss)}. Shaded: where the ${NAMES[rep]} predict label 1 (blue) or 0. Rings: the test rows, used once.`;
  },
  words: {
    idle: 'Press Simulate to fit the classifiers, or pick another dataset. Rings are the test rows; squares, validation.',
    editing: '',
    sampling: 'Estimating each observation’s features, then fitting…',
    hardware: 'One job on the quantum computer: the circuit at all 240 observations, five expectation values each…',
    plan: 'The features are scaled on a classical computer; one job estimates five expectation values at each observation; a classical fit compares the classifiers.',
    computed: 'This precision has no recorded run, so the page ran it here as the simulator does, with exact features: the precision applies on hardware.',
  },

  // Fig. 1: every observation, by its two features; after a run, where the chosen classifier predicts each label
  figure(ctx) {
    engine = ctx;
    const { S, done, box, tag } = ctx, { w, h } = box(), pts = points(S.model), pad = { l: 12, r: 12, t: 12, b: 12 };
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const x0 = Math.min(...xs) - 0.4, x1 = Math.max(...xs) + 0.4, y0 = Math.min(...ys) - 0.4, y1 = Math.max(...ys) + 0.4;
    const X = (v) => pad.l + ((v - x0) / (x1 - x0)) * (w - pad.l - pad.r), Y = (v) => h - pad.b - ((v - y0) / (y1 - y0)) * (h - pad.t - pad.b);
    let out = '';
    if (done()) {
      const model = S.run.outputs.results.find((r) => r.representation === rep), key = JSON.stringify([S.run.key, rep, w, h, S.run.source]);
      if (!shading || shading.key !== key) {
        const scaler = L.prepare(pts).scaler, cols = 64, rows = 40, cells = [];
        for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) {
          const cx = x0 + ((i + 0.5) / cols) * (x1 - x0), cy = y0 + ((j + 0.5) / rows) * (y1 - y0);
          cells.push([i, j, L.predict(model, featuresAt(rep, scaler, cx, cy))]);
        }
        shading = { key, cells, cols, rows };
      }
      const cw = (w - pad.l - pad.r) / shading.cols, ch = (h - pad.t - pad.b) / shading.rows;
      for (const [i, j, p] of shading.cells) {
        out += `<rect x="${(pad.l + i * cw).toFixed(1)}" y="${(h - pad.b - (j + 1) * ch).toFixed(1)}" width="${(cw + 0.6).toFixed(1)}" height="${(ch + 0.6).toFixed(1)}" fill="${p >= 0.5 ? 'var(--accent)' : 'var(--ink)'}" opacity="${(0.04 + 0.32 * Math.abs(p - 0.5) * 2).toFixed(3)}"/>`;
      }
    }
    drawn = { X, Y, w, h };
    if (chosen !== null && pts[chosen]) out += `<circle cx="${X(pts[chosen][0]).toFixed(1)}" cy="${Y(pts[chosen][1]).toFixed(1)}" r="11" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    for (const [a, b, label, set] of pts) {
      const x = X(a), y = Y(b), colour = label ? 'var(--accent)' : 'var(--ink)';
      out += set === 2 ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5" fill="var(--sheet)" stroke="${colour}" stroke-width="2"/>`
        : set === 1 ? `<rect x="${(x - 3.5).toFixed(1)}" y="${(y - 3.5).toFixed(1)}" width="7" height="7" fill="${colour}" stroke="var(--sheet)"/>`
          : `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="${colour}" stroke="var(--sheet)"/>`;
    }
    // the axes: the two features, low to high
    out += `<text x="${pad.l + 4}" y="${h - pad.b - 4}" font-size="10" fill="var(--muted)">x₁ low</text><text x="${w - pad.r - 4}" y="${h - pad.b - 4}" font-size="10" text-anchor="end" fill="var(--muted)">feature x₁ high →</text>`;
    out += `<text x="${pad.l + 4}" y="${pad.t + 30}" font-size="10" fill="var(--muted)">↑ feature x₂ high</text>`;
    if (!done()) out += tag(w / 2, pad.t + 14, S.run ? 'Running…' : 'Press Simulate to fit the classifiers', 'middle', 'var(--muted)', 500);
    else {
      const r = S.run.outputs.results.find((x) => x.representation === rep);
      out += tag(pad.l + 6, pad.t + 14, `${rep}: log loss ${fmt3(r.test_log_loss)} · ${Math.round(100 * r.test_accuracy)}% right`, 'start');
    }
    const label = done() ? `The ${DATASETS[S.model.dataset].name}, shaded where the ${NAMES[rep]} predict each label` : `The ${DATASETS[S.model.dataset].name}: 240 observations of two features and a label`;
    return { html: out, label };
  },

  audit: ({ S, done }) => {
    const o = done() ? S.run.outputs : null, by = o ? Object.fromEntries(o.results.map((r) => [r.representation, r])) : null;
    return [`240 synthetic observations of two features and a label (${DATASETS[S.model.dataset].name}), split once into 144, 48 and 48 rows.`,
      'A fixed two-qubit feature map; logistic regression with C from 0.1, 1 or 10; a random split, fine for independent data but not for markets in time order.',
      'The same classifier and tuning on the original features and on a classical quadratic map, and a constant probability.',
      o ? `Test log loss on 48 held-out rows: quantum ${fmt3(by.quantum.test_log_loss)}, quadratic ${fmt3(by.quadratic.test_log_loss)}, original ${fmt3(by.original.test_log_loss)}, constant ${fmt3(by.constant.test_log_loss)}.` : 'Test log loss on 48 held-out rows.',
      'Scaling, one estimator job (the circuit at 240 observations, five expectation values each, to the precision set), and three classical fits per representation.',
      'One split, and only 48 test rows; nothing about real market data, calibration, speed or profit.'];
  },
  checks: {
    observe: ({ S }) => {
      const pts = points(S.model), train = pts.filter((p) => p[3] === 0), r = train.reduce((t, p) => t + p[2], 0) / train.length;
      return [`A classifier that always predicts the training rows’ share of label 1, ${r.toFixed(3)}: what log loss does it score on rows split like these?`,
        `−(${r.toFixed(2)} ln ${r.toFixed(2)} + ${(1 - r).toFixed(2)} ln ${(1 - r).toFixed(2)}) = <b>${(-(r * Math.log(r) + (1 - r) * Math.log(1 - r))).toFixed(3)}</b> when the test rows share it: the bar any classifier must clear.`];
    },
    features: () => [`If a scaled feature is x̃₁ = 1, what angle a does the circuit use? And at x̃₁ = 3?`,
      `(π/2) tanh 1 = <b>${(Math.PI / 2 * Math.tanh(1)).toFixed(3)}</b>; (π/2) tanh 3 = <b>${(Math.PI / 2 * Math.tanh(3)).toFixed(3)}</b>. tanh squeezes large values toward π/2, so far-out observations look alike to the circuit.`],
    fair: ({ S }) => {
      if (!tuned || tuned.dataset !== S.model.dataset) tuned = { dataset: S.model.dataset, by: L.tuning(points(S.model)) };
      const q = tuned.by.quantum, best = q.reduce((a, b) => (b.loss < a.loss ? b : a));
      return [`Which C does the quantum representation keep on this dataset, and which rows decide it?`,
        `C = <b>${best.C}</b>, validation log loss ${best.loss.toFixed(3)} (${q.map((t) => `${t.C}: ${t.loss.toFixed(3)}`).join(', ')}). The 48 validation rows decide; the test rows never see the choice.`];
    },
    results: ({ S, done }) => {
      if (!done()) return ['Run it: by how much does the quantum feature map beat or trail the quadratic map?', 'Run it first; the answer is worked out from the run.'];
      const by = Object.fromEntries(S.run.outputs.results.map((r) => [r.representation, r])), d = by.quantum.test_log_loss - by.quadratic.test_log_loss;
      return [`By how much does the quantum feature map beat or trail the classical quadratic map on test log loss?`,
        `${by.quantum.test_log_loss.toFixed(3)} − ${by.quadratic.test_log_loss.toFixed(3)} = <b>${d >= 0 ? '+' : '−'}${Math.abs(d).toFixed(3)}</b>: the quantum features ${d > 0.02 ? 'trail' : d < -0.02 ? 'beat' : 'match'} the classical comparator here.`];
    },
    judge: ({ S, done }) => {
      const o = done() ? S.run.outputs : null, acc = o ? o.results.find((r) => r.representation === 'quantum').test_accuracy : null;
      return [`There are 48 test rows. How much accuracy does one row more or less on the right side change?`,
        `1 / 48 = <b>2.1</b> percentage points${acc != null ? `: the quantum classifier’s ${Math.round(100 * acc)}% could be ${Math.round(100 * acc - 2.1)}% or ${Math.round(100 * acc + 2.1)}% with one row` : ''}. Small differences between representations can reverse on another split.`];
    },
  },
  shows: {
    // 1. The vocabulary, and the data's split
    observe(ctx) {
      errorCalc(ctx);
      const { $, S } = ctx;
      const pts = points(S.model), sets = ['training', 'validation', 'test'];
      $('obs-rows').innerHTML = ['<span class="head">set</span><span class="head num">rows</span><span class="head num">label 1</span><span class="head">drawn as</span>']
        .concat(sets.map((name, k) => {
          const rows = pts.filter((p) => p[3] === k);
          return `<span>${name}</span><span class="num">${rows.length}</span><span class="num">${rows.filter((p) => p[2] === 1).length}</span><span>${['dots', 'squares', 'rings'][k]}</span>`;
        })).join('');
    },
    // 2. The circuit, and one observation's features
    features({ $, S }) {
      const pts = points(S.model), prepared = L.prepare(pts), i = pts.findIndex((p) => p[3] === 0);
      const [a, b, ab] = prepared.angles[i], f = L.exactFeatures(prepared.angles[i]);
      $('feat-rows').innerHTML = ['<span class="head">one training observation</span><span class="head num">value</span>']
        .concat([['features x₁, x₂', `${pts[i][0].toFixed(2)}, ${pts[i][1].toFixed(2)}`], ['scaled on training rows', prepared.scaled[i].map((v) => v.toFixed(2)).join(', ')],
          ['angles a, b = (π/2) tanh', `${a.toFixed(3)}, ${b.toFixed(3)}`]]
          .concat(L.OBSERVABLES.map((o, k) => [`⟨${o.toUpperCase()}⟩`, f[k].toFixed(4)]))
          .map(([k, v]) => `<span>${k}</span><span class="num">${v}</span>`)).join('');
      $('feat-note').textContent = 'These are exact. On hardware each is estimated from shots, to the precision the Backend tab sets, with the machine’s noise on top. The labels never enter the circuit.';
      const s = $('circuit');
      if (!s.clientWidth) return;
      const w = s.clientWidth, y0 = 24, y1 = 66, x0 = 40, span = (w - x0 - 40) / 5, at = (k) => x0 + span * (k + 0.5);
      let out = `<text x="0" y="${y0 + 3}" font-size="10" fill="var(--muted)">q0</text><text x="0" y="${y1 + 3}" font-size="10" fill="var(--muted)">q1</text>`;
      out += `<line x1="${x0 - 6}" x2="${w - 8}" y1="${y0}" y2="${y0}" stroke="var(--ink)"/><line x1="${x0 - 6}" x2="${w - 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/>`;
      const gate = (x, y, label, sub) => `<rect x="${x - 26}" y="${y - 12}" width="52" height="24" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x}" y="${y + 1}" font-size="10" text-anchor="middle" fill="var(--ink)">${label}</text><text x="${x}" y="${y + 10}" font-size="8" text-anchor="middle" fill="var(--muted)">${sub}</text>`;
      out += gate(at(0), y0, 'RY', 'a') + gate(at(1), y1, 'RY', 'b');
      out += `<line x1="${at(2)}" x2="${at(2)}" y1="${y0}" y2="${y1 + 8}" stroke="var(--ink)"/><circle cx="${at(2)}" cy="${y0}" r="3.5" fill="var(--ink)"/><circle cx="${at(2)}" cy="${y1}" r="8" fill="var(--sheet)" stroke="var(--ink)"/><line x1="${at(2) - 8}" x2="${at(2) + 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/><line x1="${at(2)}" x2="${at(2)}" y1="${y1 - 8}" y2="${y1 + 8}" stroke="var(--ink)"/>`;
      out += gate(at(3), y1, 'RZ', 'a·b') + gate(at(4), y0, 'RY', 'b/2');
      out += `<text x="${w - 8}" y="${y1 + 28}" font-size="9" text-anchor="end" fill="var(--muted)">then ⟨IZ⟩ ⟨ZI⟩ ⟨IX⟩ ⟨XI⟩ ⟨ZZ⟩</text>`;
      s.innerHTML = out;
    },
    // 3. The comparison and the split
    fair(ctx) {
      tuningFigure(ctx);
      const { $ } = ctx;
      $('fair-rows').innerHTML = ['<span class="head">representation</span><span class="head num">features</span><span class="head">its role</span>']
        .concat([['original', 2], ['quadratic', 5], ['quantum', 5], ['constant', 0]].map(([n, d]) => `<span>${n}</span><span class="num">${d || '—'}</span><span>${ROLE[n]}</span>`)).join('');
      $('split-rows').innerHTML = ['<span class="head">set</span><span class="head num">rows</span><span class="head">its one job</span>']
        .concat([['training', 144, 'fits every scaler and each classifier for each C; gives the constant its rate'], ['validation', 48, 'chooses C, for each representation'],
          ['test', 48, 'scores the chosen models, once']].map(([n, k, job]) => `<span>${n}</span><span class="num">${k}</span><span>${job}</span>`)).join('');
    },
    // 4. The run's scores
    results({ $, S, done }) {
      if (!done()) { $('result-rows').innerHTML = ''; $('weight-rows').innerHTML = ''; $('result-note').textContent = 'Run it to compare.'; return; }
      const names = { original: 'x̃₁, x̃₂', quadratic: 'x̃₁, x̃₂, x̃₁², x̃₁x̃₂, x̃₂²', quantum: '⟨IZ⟩, ⟨ZI⟩, ⟨IX⟩, ⟨XI⟩, ⟨ZZ⟩' };
      $('weight-rows').innerHTML = ['<span class="head">representation</span><span class="head num">w₀</span><span class="head">w, on</span>']
        .concat(S.run.outputs.results.filter((r) => r.weights).map((r) => `<span>${r.representation}</span><span class="num">${r.intercept.toFixed(2)}</span><span>${r.weights.map((v) => v.toFixed(2)).join(', ')} <span class="muted">on ${names[r.representation]}</span></span>`)).join('');
      const o = S.run.outputs;
      $('result-rows').innerHTML = ['<span class="head">representation</span><span class="head num">C</span><span class="head num">validation</span><span class="head num">test log loss</span><span class="head num">accuracy</span>']
        .concat(o.results.map((r) => `<span>${r.representation}</span><span class="num">${r.C ?? '—'}</span><span class="num">${r.validation_log_loss != null ? fmt3(r.validation_log_loss) : '—'}</span><span class="num"><b>${fmt3(r.test_log_loss)}</b></span><span class="num">${Math.round(100 * r.test_accuracy)}%</span>`)).join('');
      const by = Object.fromEntries(o.results.map((r) => [r.representation, r])), q = by.quantum.test_log_loss, c = by.quadratic.test_log_loss;
      const best = ['original', 'quadratic', 'quantum'].reduce((a, b) => (by[b].test_log_loss < by[a].test_log_loss ? b : a));
      $('result-note').innerHTML = `Lowest test log loss: the <b>${NAMES[best]}</b>. ` +
        (Math.abs(q - c) < 0.02 ? 'The quantum and quadratic features do about as well as each other: the classical comparator matches the quantum one.'
          : q < c ? `The quantum features beat the quadratic map here (${fmt3(q)} against ${fmt3(c)}), on 48 test rows.`
            : `The quantum features do worse than the quadratic map here (${fmt3(q)} against ${fmt3(c)}).`) +
        (o.feature_error > 1e-9 ? ` The measured features were ${o.feature_error.toFixed(3)} from the exact ones on average; exact, they would have scored ${fmt3(o.exact_quantum_log_loss)}.` : '');
    },
    // 5. What this run showed
    judge({ $, S, done }) {
      const o = done() ? S.run.outputs : null;
      $('judge-note').innerHTML = !o ? 'Run it, and this says what the run showed.'
        : S.run.kind === 'hardware' && S.run.source === 'live'
          ? `On hardware the features were estimated from shots with noise: ${o.feature_error.toFixed(3)} from the exact ones on average, a test log loss of ${fmt3(o.quantum_log_loss)} against ${fmt3(o.exact_quantum_log_loss)} exact. The circuit is easy to simulate, so this shows how hardware features behave, not a benefit that needs a quantum computer.`
          : 'On the simulator the features are exact. On hardware each is estimated from shots, with noise on top, and the Backend tab compares the two.';
    },
  },

  // The Backend tab: one estimator job over every observation, and the scores with measured and exact features
  backendRows: (ctx, hw) => [['Execution', hw ? 'Classical scaling, one Estimator job, a classical fit' : 'Classical scaling, then estimating, then a classical fit'],
    ['Circuits', '1 × 2 qubits · at 240 observations · 5 observables']],
  lanes: (ctx, { hw, machine, prepDone, jobDone, running }) => ({
    title: hw ? `Fig. 5 — One job on ${machine}: the circuit at every observation` : 'Fig. 5 — Execution: the circuit at every observation',
    html: `<div class="lane"><span>scale</span><div class="track"><i class="sample${prepDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>estimate</span><div class="track">${Array.from({ length: 24 }, () => `<i class="${jobDone ? 'done' : running ? 'now' : ''}"></i>`).join('')}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : '240 points'}</span></div>` +
      `<div class="lane"><span>compare</span><div class="track"><i class="sample${jobDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>`,
  }),
  noise({ $, S, done, say }) {
    precision($, S, done);
    const s = $('noise');
    if (!s.clientWidth) return;
    const o = done() ? S.run.outputs : null;
    if (!o) { say(s, 'Run it to compare'); $('noise-key').textContent = ''; $('noise-note').textContent = ''; return; }
    const by = Object.fromEntries(o.results.map((r) => [r.representation, r.test_log_loss]));
    const bars = [['original', by.original], ['quadratic', by.quadratic], ['quantum, measured', by.quantum], ['quantum, exact', o.exact_quantum_log_loss], ['constant', by.constant]];
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 104, r: 44, t: 6, b: 6 }, top = Math.max(0.8, ...bars.map(([, v]) => v));
    const rowH = (h - pad.t - pad.b) / bars.length, X = (v) => pad.l + (v / top) * (w - pad.l - pad.r);
    let out = '';
    bars.forEach(([name, v], i) => {
      const y = pad.t + i * rowH, bh = Math.min(16, rowH * 0.6);
      out += `<text x="${pad.l - 6}" y="${y + rowH / 2 + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${name}</text>`;
      out += `<rect x="${pad.l}" y="${y + (rowH - bh) / 2}" width="${Math.max(1, X(v) - pad.l)}" height="${bh}" fill="${name.startsWith('quantum') ? 'var(--accent)' : 'var(--ink)'}" opacity="${name === 'quantum, exact' ? 0.45 : 1}"/>`;
      out += `<text x="${X(v) + 4}" y="${y + rowH / 2 + 3}" font-size="10" fill="var(--ink)">${v.toFixed(3)}</text>`;
    });
    s.innerHTML = out;
    $('noise-key').textContent = 'test log loss · lower is better';
    $('noise-note').textContent = S.run.kind === 'hardware' && S.run.source === 'live'
      ? `The measured features were ${o.feature_error.toFixed(3)} from the exact ones on average: shots and the machine’s noise. The pale bar is what exact features would have scored.`
      : 'On the simulator the measured features are the exact ones, so the two quantum bars agree. On hardware, shots and noise move the measured one.';
  },
});

// A card for the observation nearest a tap: its features, label and set, and what each classifier predicts for it
document.getElementById('plane').addEventListener('click', (ev) => {
  if (!engine || !drawn) return;
  const svg = document.getElementById('plane'), r = svg.getBoundingClientRect(), pts = points(engine.S.model);
  const px = ev.clientX - r.left, py = ev.clientY - r.top;
  let best = -1, dist = 18 * 18;                      // within 18 px
  pts.forEach(([a, b], i) => { const d = (drawn.X(a) - px) ** 2 + (drawn.Y(b) - py) ** 2; if (d < dist) { dist = d; best = i; } });
  if (best < 0) return;
  const [a, b, label, set] = pts[best], { S, done } = engine;
  const rows = [['features', `x₁ = ${a.toFixed(2).replace('-', '−')}, x₂ = ${b.toFixed(2).replace('-', '−')}`], ['label', `${label} (${label ? 'blue' : 'ink'})`],
    ['set', ['training: fits the classifiers', 'validation: chooses C', 'test: scored once'][set]]];
  if (done()) {
    const scaler = L.prepare(pts).scaler;
    for (const r2 of S.run.outputs.results.filter((x) => x.weights)) {
      const p = L.predict(r2, featuresAt(r2.representation, scaler, a, b));
      rows.push([r2.representation, `p = ${p.toFixed(2)}; squared error ${((p - label) ** 2).toFixed(2)}${(p >= 0.5) === (label === 1) ? '' : ', wrong side'}`]);
    }
  }
  chosen = showCard(`obs:${best}`, `Observation ${best + 1} of ${pts.length}`, rows,
    done() ? (set === 2 ? 'A test row: it counts in the test scores, and influenced no choice.' : 'Not a test row: it shaped the fit or the choice of C, so it does not count in the test scores.')
      : 'Run it to see what each classifier predicts here.', drawn.X(a) > drawn.w / 2 ? 'left' : 'right') ? best : null;
  engine.refresh();
});

document.addEventListener('card-closed', () => { if (chosen !== null) { chosen = null; if (engine) engine.refresh(); } });

// Fig. 7: the setting, drawn: the precision each feature is estimated to on hardware, against this run's feature error
function precision($, S, done) {
  const s = $('prec');
  if (!s || !s.clientWidth) return;
  const value = (S.run && S.run.value) || S.value, o = done() ? S.run.outputs : null;
  const bars = [['precision set', value, 'var(--accent)', 0.45], ['this run’s error', o ? o.feature_error : null, 'var(--accent)', 1]];
  const w = s.clientWidth, h = s.clientHeight, pad = { l: 110, r: 50, t: 8, b: 18 }, top = 0.12, rowH = (h - pad.t - pad.b) / 2;
  const X = (v) => pad.l + (Math.min(v, top) / top) * (w - pad.l - pad.r);
  let out = `<line x1="${pad.l}" x2="${pad.l}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
  [0, 0.05, 0.1].forEach((v) => { out += `<text x="${X(v)}" y="${h - 4}" font-size="9" text-anchor="middle" fill="var(--muted)">${v}</text>`; });
  bars.forEach(([name, v, colour, op], i) => {
    const y = pad.t + i * rowH, bh = Math.min(14, rowH * 0.6);
    out += `<text x="${pad.l - 6}" y="${y + rowH / 2 + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${name}</text>`;
    if (v == null) { out += `<text x="${pad.l + 6}" y="${y + rowH / 2 + 3}" font-size="10" fill="var(--muted)">run it</text>`; return; }
    out += `<rect x="${pad.l}" y="${y + (rowH - bh) / 2}" width="${Math.max(1, X(v) - pad.l)}" height="${bh}" fill="${colour}" opacity="${op}"/>`;
    out += `<text x="${X(v) + 4}" y="${y + rowH / 2 + 3}" font-size="10" fill="var(--ink)">${v < 1e-9 ? '0 (exact)' : `± ${v.toFixed(3)}`}</text>`;
  });
  s.innerHTML = out;
  $('prec-note').textContent = `Each feature is an expectation value between −1 and 1. On hardware the estimator measures it to about ±${value}: about ${Math.round(1 / value / value)} shots a basis, more for a finer precision. ${o && S.run.kind === 'hardware' && S.run.source === 'live' ? 'This run’s features sat this far from the exact ones on average, noise included.' : 'On the simulator the features are exact, whatever the precision; on hardware, shots and noise both add error.'}`;
}

// Fig. 3: choosing C, each representation's validation log loss at each C (on the dataset shown, exact features)
function tuningFigure({ $, S }) {
  const s = $('tune');
  if (!s.clientWidth) return;
  if (!tuned || tuned.dataset !== S.model.dataset) tuned = { dataset: S.model.dataset, by: L.tuning(points(S.model)) };
  const w = s.clientWidth, h = s.clientHeight, pad = { l: 40, r: 12, t: 12, b: 32 };
  const all = Object.values(tuned.by).flat().map((t) => t.loss), top = Math.max(...all) * 1.08, low = Math.min(...all) * 0.9;
  const groups = Object.keys(tuned.by), gw = (w - pad.l - pad.r) / groups.length;
  const Y = (v) => pad.t + (1 - (v - low) / (top - low)) * (h - pad.t - pad.b);
  let out = '';
  [low, (low + top) / 2, top].forEach((v) => { out += `<text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${v.toFixed(2)}</text>`; });
  groups.forEach((name, g) => {
    const tried = tuned.by[name], best = tried.reduce((a, b) => (b.loss < a.loss ? b : a)), x0 = pad.l + g * gw;
    const xs = tried.map((_, i) => x0 + gw * (0.25 + 0.25 * i));
    out += `<polyline points="${tried.map((t, i) => `${xs[i]},${Y(t.loss)}`).join(' ')}" fill="none" stroke="var(--muted)"/>`;
    tried.forEach((t, i) => {
      const chosen = t === best;
      out += `<circle cx="${xs[i]}" cy="${Y(t.loss)}" r="${chosen ? 6 : 4}" fill="${chosen ? 'var(--accent)' : 'var(--sheet)'}" stroke="${name === rep ? 'var(--accent)' : 'var(--ink)'}" stroke-width="1.5"/>`;
      out += `<text x="${xs[i]}" y="${h - 18}" font-size="9" text-anchor="middle" fill="var(--muted)">C ${t.C}</text>`;
    });
    out += `<text x="${x0 + gw / 2}" y="${h - 3}" font-size="10" text-anchor="middle" fill="${name === rep ? 'var(--accent)' : 'var(--ink)'}">${name}</text>`;
  });
  s.innerHTML = out;
  $('tune-note').textContent = `Filled: the C each representation keeps, the one with the lowest validation log loss. C = 0.1 holds the weights close to zero; C = 10 lets them follow the training rows. The test rows play no part, and on the simulator these losses are the run’s own.`;
}
// The calculator: one prediction's squared error and log loss
function errorCalc({ $ }) {
  const p = Math.min(0.99, Math.max(0.01, +$('c-p').value || 0.5)), y = +$('c-y').value;
  const sq = (p - y) ** 2, ll = -(y ? Math.log(p) : Math.log(1 - p));
  $('c-err').innerHTML = `<span class="label">squared error</span><span>(${p} − ${y})² = <b>${sq.toFixed(4)}</b></span>`
    + `<span class="label">log loss</span><span>−ln(${y ? p : `1 − ${p}`}) = <b>${ll.toFixed(4)}</b></span>`
    + `<span class="label">for scale</span><span>always saying 0.5 scores 0.25 and 0.693; a confident wrong answer costs most</span>`;
}
['c-p', 'c-y'].forEach((id) => document.getElementById(id).addEventListener('input', () => { if (engine) engine.refresh(); }));

// The sandbox: the feature circuit on one observation, gate by gate, as learning.js's exactFeatures runs it.
// Index k = qubit 0 + 2 × qubit 1.
function gates(x1, x2, stage) {
  const a = (Math.PI / 2) * Math.tanh(x1), b = (Math.PI / 2) * Math.tanh(x2), order = ['start', 'ry0', 'ry1', 'cx', 'rz', 'ry0b'];
  let re = [1, 0, 0, 0], im = [0, 0, 0, 0];
  const ry = (q, t) => {
    const c = Math.cos(t / 2), s = Math.sin(t / 2), bit = 1 << q, r2 = re.slice(), i2 = im.slice();
    for (let k = 0; k < 4; k++) if (!(k & bit)) {
      r2[k] = c * re[k] - s * re[k | bit]; i2[k] = c * im[k] - s * im[k | bit];
      r2[k | bit] = s * re[k] + c * re[k | bit]; i2[k | bit] = s * im[k] + c * im[k | bit];
    }
    re = r2; im = i2;
  };
  const upto = order.indexOf(stage);
  if (upto >= 1) ry(0, a);
  if (upto >= 2) ry(1, b);
  if (upto >= 3) { [re[1], re[3]] = [re[3], re[1]]; [im[1], im[3]] = [im[3], im[1]]; }
  if (upto >= 4) for (let k = 0; k < 4; k++) {
    const t = (k & 2 ? 1 : -1) * a * b / 2, c = Math.cos(t), s = Math.sin(t), r = re[k], i = im[k];
    re[k] = r * c - i * s; im[k] = r * s + i * c;
  }
  if (upto >= 5) ry(0, b / 2);
  return { a, b, re, im, amps: re.map((r, k) => ({ re: r, im: im[k] })) };
}
function expectations({ re, im }) {
  const p = re.map((r, k) => r * r + im[k] * im[k]), cross = (j, k) => 2 * (re[j] * re[k] + im[j] * im[k]);
  return [p[0] - p[1] + p[2] - p[3], p[0] + p[1] - p[2] - p[3], cross(0, 1) + cross(2, 3), cross(0, 2) + cross(1, 3), p[0] - p[1] - p[2] + p[3]];
}
const SANDBOX = {
  id: 'sandbox', title: 'The feature circuit, gate by gate',
  intro: 'One observation’s two scaled features, x̃₁ and x̃₂, set the angles a = (π/2) tanh x̃₁ and b = (π/2) tanh x̃₂. Step through the gates and watch the four amplitudes; at the end, five expectation values of the state are the observation’s quantum features.',
  stages: [{ key: 'start', label: '|00⟩' }, { key: 'ry0', label: '+ RY(a)₀' }, { key: 'ry1', label: '+ RY(b)₁' }, { key: 'cx', label: '+ CX' }, { key: 'rz', label: '+ RZ(ab)₁' }, { key: 'ry0b', label: '+ RY(b/2)₀' }], stage: 'ry0b',
  sliders: [{ key: 'x1', label: 'x̃₁', min: -3, max: 3, step: 0.05, value: 0.8, title: 'The first feature, scaled on training rows' },
    { key: 'x2', label: 'x̃₂', min: -3, max: 3, step: 0.05, value: -0.5, title: 'The second feature, scaled on training rows' }],
  state: (v, stage) => gates(v.x1, v.x2, stage),
  columns: () => [0, 1, 2, 3].map((k) => ({ index: k, top: `${k & 1}${k >> 1}`, sub: `Qiskit ${k >> 1}${k & 1}`, accent: false })),
  says: (v, stage, st) => {
    const f = expectations(st), names = ['⟨IZ⟩', '⟨ZI⟩', '⟨IX⟩', '⟨XI⟩', '⟨ZZ⟩'];
    return `a = ${st.a.toFixed(3)}, b = ${st.b.toFixed(3)}. ${stage === 'ry0b' ? 'The features' : 'The five values so far'}: ${f.map((x, i) => `${names[i]} <b>${x.toFixed(3)}</b>`).join(' · ')}.<br>`
      + ({ start: 'Both qubits start at 0.', ry0: 'RY(a) tips qubit 0 by the first feature.', ry1: 'RY(b) tips qubit 1 by the second.',
        cx: 'The CNOT entangles them: qubit 1 flips where qubit 0 is 1.', rz: 'RZ(a·b) turns phases by the product of the features: no probability moves.',
        ry0b: 'A last RY mixes the phases into what can be measured. No label ever enters the circuit.' })[stage];
  },
  note: 'This page writes qubit 0 first. Qiskit writes qubit 0 on the right, so its bitstring is the page’s read backwards, and its Pauli labels too: ⟨IZ⟩ measures qubit 0.',
};
document.getElementById('sandbox-open').addEventListener('click', () => openSandbox(SANDBOX));

// The representation the figure shades
function syncRep() { document.querySelectorAll('#rep [data-rep]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.rep === rep))); }
document.querySelectorAll('#rep [data-rep]').forEach((b) => b.addEventListener('click', () => {
  rep = b.dataset.rep; shading = null;
  try { localStorage.setItem('finance-landscape-demo.learn.rep', rep); } catch { /* private mode */ }
  syncRep(); if (engine) engine.refresh();
}));
syncRep();
