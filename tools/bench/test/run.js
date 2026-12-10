#!/usr/bin/env node
// Bench test: loads every example and the fixtures into tools/bench/index.html with a
// stand-in for the artifact runtime (window.claude), then checks that
//   1. each workload's YAML tab reads back as the same document, with no lines marked changed;
//   2. the editors produce YAML that `qwl validate` accepts, and reject bad values;
//   3. "Send changes to Claude" saves the edit and sends a comment only when a session is there;
//   4. the page has no script errors and no sideways scroll on a phone;
//   5. whatever the page's own checks accept, `qwl validate` accepts too (and the other way round),
//      over every workload with every kind of target;
//   6. the catalog embedded in the page matches the repository's schema and options snapshot.
// test/mutants.js breaks the page on purpose, one editor at a time, and makes sure this test notices.
// Usage: node tools/bench/test/run.js [--keep DIR]   (--keep writes the edited YAML and screenshots there)
// Needs: qwl on the PATH, and Node with the playwright package and its Chromium.
const { chromium } = require('playwright');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { findPython, loadYAML, validate, validateMany } = require('../qwlpy');

const here = __dirname;
const repo = path.resolve(here, '../../..');
const page = 'file://' + path.resolve(process.env.BENCH_PAGE || path.join(here, '../index.html'));   // BENCH_PAGE: mutants.js tests a broken copy
const keepAt = process.argv.indexOf('--keep');
const out = keepAt > 0 ? path.resolve(process.argv[keepAt + 1]) : fs.mkdtempSync(path.join(os.tmpdir(), 'qwl-bench-'));
fs.mkdirSync(out, { recursive: true });

// BENCH_PARTS=target,options runs only those parts (reading every workload back is always done):
// first, target, options, defaults, observables, inputs, outputs, verbs, circuits, runs, gates, agree, catalog, phone. mutants.js uses it to rerun just the part a break belongs to.
const parts = process.env.BENCH_PARTS ? process.env.BENCH_PARTS.split(',') : null;
const want = name => !parts || parts.includes(name);
const failures = [];
const check = (ok, what, detail) => { if (!ok) failures.push(what + (detail === undefined ? '' : ': ' + JSON.stringify(detail))); };

// ---------- the workloads, as the bench database would hold them ----------
const py = findPython();
const files = [
  ...fs.readdirSync(path.join(repo, 'examples')).filter(f => /\.qwl\.ya?ml$/.test(f)).sort().map(f => path.join(repo, 'examples', f)),
  ...fs.readdirSync(path.join(here, 'fixtures')).filter(f => /\.qwl\.ya?ml$/.test(f)).sort().map(f => path.join(here, 'fixtures', f)),
];
const docs = loadYAML(py, files);
const seed = {};
for (const f of files) {
  const doc = docs[f];
  seed[doc.name] = { name: doc.name, file: path.relative(repo, f), version: 1, doc, doc_json: JSON.stringify(doc), yaml: fs.readFileSync(f, 'utf8'),
    validation: { valid: true, errors: [], warnings: [] }, updated_at: '2026-01-01T00:00:00Z' };
}

// A stand-in for the artifact runtime: an in-memory db, comments and user.
// Like the real database, it gives a document back with its keys in alphabetical order.
const fakeRuntime = (seedData) => {
  const sorted = o => (Array.isArray(o) ? o.map(sorted) : o && typeof o === 'object' ? Object.fromEntries(Object.keys(o).sort().map(k => [k, sorted(o[k])])) : o);
  const data = { workloads: {}, edits: {} };
  for (const [k, v] of Object.entries(seedData)) data.workloads[k] = v;
  const listeners = { workloads: [], edits: [] };
  const snap = col => ({ metadata: { fromCache: false, hasPendingWrites: false }, docs: Object.entries(data[col]).map(([id, v]) => ({ id, exists: true, data: () => sorted(v), metadata: {} })) });
  const fire = col => setTimeout(() => listeners[col].forEach(f => f(snap(col))), 0);
  window.__db = data;
  const db = {
    collection: col => ({ onSnapshot: (next) => { listeners[col].push(next); fire(col); return () => {}; } }),
    doc: p => { const [col, id] = p.split('/'); return { set: async v => { data[col][id] = JSON.parse(JSON.stringify(v)); fire(col); } }; },
  };
  window.__sent = [];
  const comments = {
    canSendToClaude: async () => window.__canSend || 'no_session',
    anchorFor: async () => ({ path: 'x', x: 0, y: 0 }),
    sendToClaude: async t => { window.__sent.push(t); return { threadId: 't', commentId: 'c' }; },
  };
  window.claude = { use: async n => (n === 'db' ? db : n === 'comments' ? comments : n === 'user' ? { can: async () => true } : null) };
};

const yamlOf = p => p.$eval('pre', el => [...el.querySelectorAll('.ln')].map(l => (l.textContent === ' ' ? '' : l.textContent)).join('\n') + '\n');
const show = async (p, name) => {
  await p.evaluate(n => { location.hash = n; }, name);
  await p.waitForFunction(n => document.querySelector('#wname').textContent === n, name);
};
const sel = (act, param, task) => `[data-act="${act}"][data-task="${task}"][data-param="${param}"]`;
const errText = p => p.$eval('#errs', x => (x.hidden ? '' : x.textContent));
function validFile(name, text) {
  const f = path.join(out, name);
  fs.writeFileSync(f, text);
  const v = validate(f);
  check(v.valid, `${name} should validate`, v.errors);
}

// A control made from a path in the document, e.g. F('target', 'seed').
const F = (...keys) => '#f-' + keys.join('-').replace(/[^A-Za-z0-9_-]/g, '_');
// The words Python keeps for itself (keyword.kwlist, without True, False and None, which no QWL name can be).
const PY_WORDS = 'and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'.split(' ');
const type = async (p, selector, value) => { await p.fill(selector, value); await p.press(selector, 'Enter'); };
const sendOff = p => p.$eval('#send', b => b.disabled);
// The message shown under one control.
const errAt = (p, selector) => p.$eval(selector, el => { const box = el.closest('.orow, .field, .opt'); return box ? [...box.querySelectorAll('.fielderr:not(.live)')].map(e => e.textContent).join(' ') : ''; });
const yamlNow = async (p, back) => { await p.click('#tab-yaml'); const y = await yamlOf(p); const marked = await p.$$eval('pre .ln.chg', els => els.length); await p.click('#tab-' + back); return { y, marked }; };
// A value the page must refuse: Send is off and the control says what to type; then a value it must take.
async function refuses(p, selector, bad, says, what) {
  await type(p, selector, bad);
  const m = await errAt(p, selector);
  check(await sendOff(p), `${what}: ${JSON.stringify(bad)} should disable Send`);
  check(says.test(m), `${what}: ${JSON.stringify(bad)} should be refused with what to type instead`, m);
}

// Options: open a group of a task's options, and add one of its settings.
const O = (task, ...keys) => F('tasks', task, 'options', ...keys);
const openGroup = (p, task, group) => p.$eval(`details[data-open="tasks/${task}/options/${group}"]`, el => { if (!el.open) el.querySelector('summary').click(); });
const addSetting = (p, title, keys) => p.selectOption(`select[aria-label="Add a setting to ${title}"]`, JSON.stringify(keys));
const removeSetting = (p, path) => p.click(`button[data-act="unset"][data-path='${JSON.stringify(path)}']`);

// A value the page will not take at all (it never enters the draft): the message appears beside the control.
async function declines(p, selector, bad, says, what) {
  await type(p, selector, bad);
  const m = (await p.$(selector)) === null ? 'the control is gone: the value was taken'
    : await p.$eval(selector, el => { const box = el.closest('.orow, .field'); const e = box && box.querySelector('.fielderr.live'); return e ? e.textContent : ''; });
  check(says.test(m), `${what}: ${JSON.stringify(bad)} should be turned down with what to type instead`, m);
}
const fresh = async (p, name, tab) => { await show(p, name); if (!(await p.$eval('#reset', b => b.disabled))) await p.click('#reset'); await p.click('#tab-' + tab); };

async function newPage(browser, viewport, errs, label) {
  const p = await browser.newPage({ viewport });
  p.setDefaultTimeout(10000);
  p.on('pageerror', e => errs.push(label + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/fonts\.g|ERR_FAILED/.test(m.text())) errs.push(label + m.text()); });
  await p.route(/fonts\.(googleapis|gstatic)\.com/, r => r.abort());
  await p.addInitScript(fakeRuntime, seed);
  return p;
}

(async () => {
  const browser = await chromium.launch();
  const errs = [];
  const p = await newPage(browser, { width: 1280, height: 900 }, errs, '');
  await p.goto(page + '#' + Object.keys(seed)[0]);
  await p.waitForSelector('#picker a');

  // 1. every workload reads back unchanged
  await p.click('#tab-yaml');
  const shown = {};
  for (const name of Object.keys(seed)) {
    await show(p, name);
    shown[name] = await yamlOf(p);
    const marked = await p.$$eval('pre .ln.chg', els => els.length);
    check(marked === 0, `${name}: no lines should be marked changed before any edit`, marked);
  }
  const roundTrip = JSON.parse(execFileSync(py, ['-I', '-c',
    'import sys,json,yaml\nd=json.load(sys.stdin)\nprint(json.dumps([n for n,v in d.items() if yaml.safe_load(v["yaml"])!=v["doc"]]))'],
  { input: JSON.stringify(Object.fromEntries(Object.entries(shown).map(([n, y]) => [n, { yaml: y, doc: seed[n].doc }]))) }).toString());
  check(roundTrip.length === 0, 'these workloads changed on the way through the YAML tab', roundTrip);
  // the order of the keys is the file's, though the database gives the document back with its keys sorted
  const reordered = JSON.parse(execFileSync(py, ['-I', '-c',
    'import sys,json,yaml\ndef order(o):\n  return [[k, order(v)] for k, v in o.items()] if isinstance(o, dict) else [order(x) for x in o] if isinstance(o, list) else None\n'
    + 'd=json.load(sys.stdin)\nprint(json.dumps([n for n,v in d.items() if order(yaml.safe_load(v["yaml"]))!=order(yaml.safe_load(v["file"]))]))'],
  { input: JSON.stringify(Object.fromEntries(Object.entries(shown).map(([n, y]) => [n, { yaml: y, file: seed[n].yaml }]))) }).toString());
  check(reordered.length === 0, 'these workloads came back with their keys in another order', reordered);
  const stored = await p.evaluate(() => { const { storedDoc } = window.qwlBench, keys = v => { const d = storedDoc(v); return d && Object.keys(d).join(); };
    return [keys({ doc: { a: 2, b: 1 }, doc_json: '{"b":1,"a":2}' }), keys({ doc: { a: 2, b: 1 } }), keys({ doc: { a: 2, b: 1 }, doc_json: 'not JSON' }), keys({ doc: { a: 2, b: 1 }, doc_json: '[1]' }), keys({ yaml: 'a: 1' })]; });
  check(JSON.stringify(stored) === JSON.stringify(['b,a', 'a,b', 'a,b', 'a,b', null]), 'a workload should be read from doc_json when it has one, and from doc when it has none or it cannot be read', stored);

  if (want('first')) {
  // 1b. the YAML tab tells QWL's own words from the names a workload gives
  await p.click('#tab-yaml');
  const domMarks = () => p.$$eval('pre .yk, pre .yn', els => els.map(e => [e.className === 'yk' ? 'k' : 'n', e.textContent]));
  for (const name of Object.keys(seed)) {
    await show(p, name);
    const got = await p.evaluate(doc => {
      const { markedYAML, toYAML, keyKinds } = window.qwlBench, text = markedYAML(doc);
      const marks = text === null ? null : [...text.matchAll(/([\uE000\uE001])([^\uE002]*)\uE002/g)].map(m => [m[1] === '\uE000' ? 'k' : 'n', m[2]]);
      const at = path => path.reduce((v, k) => v[k], doc);
      const want = keyKinds(doc).filter(e => e.kind).map(e => { const k = String(e.path[e.path.length - 1]); return [e.kind, e.bare ? at(e.path) : e.len === undefined ? k : k.slice(0, e.len)]; });
      return { same: text !== null && text.replace(/[\uE000-\uE002]/g, '') === toYAML(doc), marks, want };
    }, seed[name].doc);
    check(got.same, `${name}: the marked YAML should be the workload's YAML with marks added and nothing else changed`);
    check(JSON.stringify(got.marks) === JSON.stringify(got.want), `${name}: the marks in the YAML should be the keys the page takes for words and names, in order`, [got.marks && got.marks.length, got.want.length]);
    check(JSON.stringify(await domMarks()) === JSON.stringify(got.marks), `${name}: the YAML tab should show each mark as a word or a name`, (await domMarks()).length);
    check((await p.$$eval('.yaml-key .yk, .yaml-key .yn', els => els.map(e => e.textContent).join())) === 'Bold,Underlined', `${name}: the YAML tab should say what bold and underlined mean`);
  }
  const marked = async name => { await show(p, name); const m = await domMarks(); return { k: m.filter(x => x[0] === 'k').map(x => x[1]), n: m.filter(x => x[0] === 'n').map(x => x[1]), all: m.map(x => x[1]) }; };
  const has = (list, ...words) => words.filter(w => !list.includes(w));
  const sw = await marked('sweep');
  check(JSON.stringify(sw.n) === JSON.stringify(['points', 'rotate', 'scan', 'theta', 'histograms', 'halfway']), 'sweep: the input, the circuit, the task, the parameter it sweeps and the outputs should be marked as names', sw.n);
  check(!has(sw.k, 'qwl', 'name', 'inputs', 'target', 'seed', 'circuits', 'qubits', 'parameters', 'ops', 'tasks', 'sample', 'bind', 'shots', 'outputs').length, 'sweep: the sections and the fields of a circuit and a task should be marked as words of QWL', has(sw.k, 'qwl', 'name', 'inputs', 'target', 'seed', 'circuits', 'qubits', 'parameters', 'ops', 'tasks', 'sample', 'bind', 'shots', 'outputs'));
  check(sw.k.includes('ry') && !sw.all.some(t => /theta\)/.test(t)), 'sweep: of ry(theta) only the name of the gate should be marked', sw.k);
  check(sw.k.includes('measure_all'), 'sweep: measure_all among the operations should be marked as a word of QWL', sw.k);
  check(!has(sw.k, 'from', 'to', 'points').length, 'sweep: the keys of a range should be marked as words of QWL', sw.k);
  const ac = await marked('active-correction');
  check(JSON.stringify(ac.n) === JSON.stringify(['rounds', 'bitflip', 'data', 'anc', 'syn', 'final', 'memory', 'final']), 'active-correction: the input, the circuit, its registers, the task and the output should be marked as names', ac.n);
  check(!has(ac.k, 'for', 'do', 'cx', 'measure', 'if', 'then', 'x', 'reset').length, 'active-correction: gates, for, do, if and then should be marked as words of QWL', has(ac.k, 'for', 'do', 'cx', 'measure', 'if', 'then', 'x', 'reset'));
  check(!ac.all.some(t => /\[/.test(t)), 'active-correction: the qubits of a measurement are neither words nor names', ac.all.filter(t => /\[/.test(t)));
  const dg = await marked('diagonalization');
  check(dg.n.filter(t => t === 'sites').length === 1 && !dg.all.includes('samples') && !dg.all.includes('prior'), 'diagonalization: the arguments of a function are neither words nor names', dg.n);
  check(!dg.all.includes('qiskit-addon-sqd') && dg.k.includes('python'), 'diagonalization: python should be a word of QWL and the package it needs neither', dg.all.filter(t => /qiskit|python/.test(t)));
  check(dg.n.filter(t => t === 'bitstrings').length === 2 && !has(dg.k, 'repeat', 'state', 'update', 'until', 'change_in', 'below', 'max_iterations').length, 'diagonalization: what a loop carries should be marked as names, and the fields of a repeat as words', [dg.n, has(dg.k, 'repeat', 'state', 'update', 'until', 'change_in', 'below')]);
  check(dg.n.includes('sample') && dg.k.includes('sample'), 'diagonalization: a task named sample is a name, and its verb sample a word', dg.all.filter(t => t === 'sample'));
  const es = await marked('estimate');
  check(!es.all.some(t => /^[IXYZ]+$/.test(t)) && es.k.includes('paulis'), 'estimate: paulis is a word of QWL and the Pauli labels are neither', es.all.filter(t => /^[IXYZ]+$/.test(t)));
  check(es.k.includes('options') && !es.all.includes('resilience_level'), 'estimate: options is a word of QWL and what is inside belongs to Qiskit', es.all.filter(t => /resil|options/.test(t)));
  // places no example reaches, read from documents made here
  const kinds = doc => p.evaluate(doc => Object.fromEntries(window.qwlBench.keyKinds(doc).map(e => [e.path.join('/'), e.kind + (e.len === undefined ? '' : e.len) + (e.bare ? '!' : '')])), doc);
  const kd = await kinds({ qwl: '0.3', 'x-note': 1, labels: { team: 'a' }, inputs: { angle: { type: 'number', default: 0.5 }, n: 3 }, target: { simulator: { aer: { method: 'statevector' } }, bogus: 1 },
    runtime: { type: 'managed_workflow', env_vars: { THREADS: '8' } },
    circuits: { c: { parameters: ['theta', { vector: 't', length: 2 }], ops: [{ 'rx(${inputs.angle})': 0 }, { box: [{ h: 0 }], annotations: [{ twirl: {} }] }, { instruction: { python: 'm:C', args: { a: 1 }, qubits: [0] } },
      { while: 'c == 0', do: [{ x: 0 }] }, { if: 'c == 1', then: [{ x: 0 }], else: [{ z: 0 }] }, { delay: { duration: 16, unit: 'dt', qubits: [0] } }, 'barrier', 'measure_all', 'nothing', { nonsense: 0 }, { measure: { 0: 0, data: 'out' } }] } },
    observables: { zz: { sparse: [['ZZ', [0, 1], 1]], num_qubits: 2 } }, tasks: { s: { launch: 'prog', files: { 'bits.npy': 1 }, env: { HOME: 'x' }, made_up: 1 }, e: { estimate: [{ circuit: 'c', observables: ['zz'], bind: { theta: 1 } }] } } });
  const expect = { 'x-note': '', 'labels': 'k', 'labels/team': '', 'inputs/angle': 'n', 'inputs/angle/type': 'k', 'inputs/angle/default': 'k', 'inputs/n': 'n', 'target/simulator': 'k', 'target/simulator/aer': 'k', 'target/simulator/aer/method': '', 'target/bogus': '',
    'runtime/env_vars': 'k', 'runtime/env_vars/THREADS': '', 'circuits/c': 'n', 'circuits/c/parameters/1/vector': 'k', 'circuits/c/parameters/1/length': 'k', 'circuits/c/ops/0/rx(${inputs.angle})': 'k2',
    'circuits/c/ops/1/box': 'k3', 'circuits/c/ops/1/box/0/h': 'k1', 'circuits/c/ops/1/annotations': 'k11', 'circuits/c/ops/1/annotations/0/twirl': '', 'circuits/c/ops/2/instruction': 'k11', 'circuits/c/ops/2/instruction/python': 'k',
    'circuits/c/ops/2/instruction/args': 'k', 'circuits/c/ops/2/instruction/args/a': '', 'circuits/c/ops/2/instruction/qubits': 'k', 'circuits/c/ops/3/while': 'k5', 'circuits/c/ops/3/do': 'k2', 'circuits/c/ops/3/do/0/x': 'k1',
    'circuits/c/ops/4/if': 'k2', 'circuits/c/ops/4/then': 'k4', 'circuits/c/ops/4/then/0/x': 'k1', 'circuits/c/ops/4/else': 'k4', 'circuits/c/ops/4/else/0/z': 'k1', 'circuits/c/ops/5/delay': 'k5', 'circuits/c/ops/5/delay/duration': 'k',
    'circuits/c/ops/5/delay/unit': 'k', 'circuits/c/ops/5/delay/qubits': 'k', 'circuits/c/ops/6': 'k!', 'circuits/c/ops/7': 'k!', 'circuits/c/ops/8': undefined, 'circuits/c/ops/9/nonsense': '', 'circuits/c/ops/10/measure': 'k7',
    'circuits/c/ops/10/measure/0': '', 'circuits/c/ops/10/measure/data': '', 'observables/zz': 'n', 'observables/zz/sparse': 'k', 'observables/zz/num_qubits': 'k', 'tasks/s': 'n', 'tasks/s/launch': 'k', 'tasks/s/files': 'k',
    'tasks/s/files/bits.npy': '', 'tasks/s/env/HOME': '', 'tasks/s/made_up': '', 'tasks/e/estimate/0/circuit': 'k', 'tasks/e/estimate/0/observables': 'k', 'tasks/e/estimate/0/bind': 'k', 'tasks/e/estimate/0/bind/theta': 'n' };
  const wrongKinds = Object.entries(expect).filter(([k, v]) => kd[k] !== v).map(([k, v]) => `${k}: ${kd[k]} for ${v}`);
  check(wrongKinds.length === 0, 'made-up documents: each key should be taken for a word, a name or neither as QWL has it', wrongKinds);
  const odd = await p.evaluate(() => { const { markedYAML, toYAML } = window.qwlBench;
    const quoted = markedYAML({ circuits: { c: { ops: [{ 'rx(${inputs.angle})': 0 }] } } }), d = { qwl: '0.3', name: 'a', description: 'has \uE000 in it', tasks: { t: { sample: 'c' } } };
    return { quoted: quoted && quoted.split('\n').find(l => /rx/.test(l)), guarded: markedYAML(d), plain: toYAML(d).includes('\uE000') }; });
  check(odd.quoted === '      - "\uE000rx\uE002(${inputs.angle})": 0', 'a gate whose key is written in quotes should have the mark inside the quotes, around its name', odd.quoted);
  check(odd.guarded === null && odd.plain, 'a workload whose text already holds a mark should be shown without marks, and written as it is', odd);
  // not by color alone, and readable on the page and on a changed line, light and dark
  await show(p, 'sweep');
  for (const theme of ['light', 'dark']) {
    const look = await p.evaluate(theme => {
      document.documentElement.setAttribute('data-theme', theme);
      const css = (el, prop) => getComputedStyle(el)[prop], rgb = c => { const x = document.createElement('canvas').getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 1, 1); return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3); };
      const lum = c => { const [r, g, b] = rgb(c).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
      const probe = document.createElement('span'); probe.className = 'ln chg'; document.querySelector('pre').appendChild(probe);
      const k = document.querySelector('pre .yk'), n = document.querySelector('pre .yn'), grounds = [css(document.body, 'backgroundColor'), css(probe, 'backgroundColor')];
      const out = { k: grounds.map(g => ratio(css(k, 'color'), g)), n: grounds.map(g => ratio(css(n, 'color'), g)), weight: Number(css(k, 'fontWeight')), line: css(n, 'textDecorationLine'), differ: css(k, 'color') !== css(n, 'color') };
      probe.remove(); document.documentElement.removeAttribute('data-theme'); return out;
    }, theme);
    check(Math.min(...look.k, ...look.n) >= 4.5, `${theme}: words and names in the YAML should stand out from the page and from a changed line (4.5 to 1)`, look);
    check(look.weight >= 700 && look.line === 'underline' && look.differ, `${theme}: a word should be bold and a name underlined, so that color is not the only difference`, look);
  }

  // 2. ghz-fidelity: precision, mitigation, observables, undo, send
  await show(p, 'ghz-fidelity');
  await p.click('#tab-tasks');
  await p.click('button[data-act="prec-preset"][data-v="0.01"]');
  await p.check('input[data-act="mitigation"][value="2"]');
  await p.uncheck('input[data-act="obs-toggle"][value="yyyy"]');
  await p.click('#tab-observables');
  await p.fill('#newobs', 'zz');
  await p.click('#addobs button[type=submit]');
  check((await p.textContent('#obserr')).trim() !== '', 'an observable of the wrong length should be refused');
  await p.fill('#newobs', 'zzzz');
  await p.click('#addobs button[type=submit]');
  check(/already exists/.test(await p.textContent('#obserr')), 'an observable that already exists should be refused');
  await p.fill('#newobs', 'xzxz');
  await p.click('#addobs button[type=submit]');
  await p.click('#tab-yaml');
  const fidelity = await yamlOf(p);
  check(/precision: 0\.01/.test(fidelity) && /resilience_level: 2/.test(fidelity) && /XZXZ/.test(fidelity) && !/observables: \[[^\]]*\byyyy\b/.test(fidelity), 'ghz-fidelity edits should show in the YAML', fidelity);
  validFile('edited-ghz-fidelity.qwl.yaml', fidelity);
  await p.click('#undo');
  const undone = await yamlOf(p);
  check(!/XZXZ/.test(undone) && /resilience_level: 2/.test(undone), 'Undo should remove only the observable just added');
  await p.click('#send');
  await p.waitForFunction(() => /Saved for Claude|Sent to Claude/.test(document.querySelector('#status').textContent));
  const edit = await p.evaluate(() => window.__db.edits['ghz-fidelity']);
  check(edit && edit.status === 'pending' && edit.base_version === 1 && /precision: 0\.01/.test(edit.yaml), 'Send should save a pending edit on version 1', edit);
  check((await p.evaluate(() => window.__sent.length)) === 0, 'with no Claude session, Send should not send a comment');
  await p.evaluate(() => { window.__canSend = 'available'; });
  await p.click('#tab-tasks');
  await p.click('button[data-act="prec-preset"][data-v="0.02"]');
  await p.click('#send');
  await p.waitForFunction(() => /Sent to Claude/.test(document.querySelector('#status').textContent));
  const sent = await p.evaluate(() => window.__sent);
  check(sent.length === 1 && /ghz-fidelity/.test(JSON.stringify(sent[0])), 'with a session, Send should send one comment naming the workload', sent);
  // back at what was sent, after a change and its undoing: the page knows it, though the database gave the edit back with its keys sorted
  await p.click('button[data-act="prec-preset"][data-v="0.01"]');
  await p.click('button[data-act="prec-preset"][data-v="0.02"]');
  check(/Sent\. Waiting for Claude/.test(await p.textContent('#status')) && await sendOff(p), 'a draft that is what was sent should say so, and Send should be off', await p.textContent('#status'));
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'sent.png'), fullPage: true });

  // 3. bell: an invalid shot count blocks Send; a preset fixes it
  await show(p, 'bell');
  await p.click('#tab-tasks');
  await p.fill('#shots-readout', '0');
  await p.press('#shots-readout', 'Enter');
  check(await p.$eval('#send', b => b.disabled), '0 shots should disable Send');
  check((await errText(p)).trim() !== '', '0 shots should show an error');
  await p.click('button[data-act="shots-preset"][data-v="4000"]');
  check(!(await p.$eval('#send', b => b.disabled)), 'a valid shot count should enable Send again');
  await p.click('#tab-yaml');
  validFile('edited-bell.qwl.yaml', await yamlOf(p));

  // 4. ghz-phase: sweeps, inputs, grid, bad expressions, references
  await show(p, 'ghz-phase');
  await p.click('#tab-tasks');
  await p.fill(sel('bind-points', 'phi', 'scan'), '7');
  await p.press(sel('bind-points', 'phi', 'scan'), 'Enter');
  check((await p.$$eval('.bind .preview span', els => els.map(e => e.textContent))).some(t => /^7 points:/.test(t)), 'a 7-point sweep should preview its points');
  await p.click('#tab-inputs');
  await p.fill('#in-readout_phase', 'pi/3');
  await p.press('#in-readout_phase', 'Enter');
  check((await p.inputValue('#in-readout_phase')) === 'pi/3', 'an input typed as pi/3 should still read pi/3', await p.inputValue('#in-readout_phase'));
  await p.fill('#in-shots', '2**10');
  await p.press('#in-shots', 'Enter');
  check((await p.inputValue('#in-shots')) === '2**10' && (await errText(p)).trim() === '' && !(await p.$eval('#send', b => b.disabled)),
    'shots set by an input written as 2**10 should be accepted as typed', await errText(p));
  await p.click('#tab-tasks');
  check(/2\*\*10 = 1024/.test(await p.textContent('.task:has(#shots-readout), .task:has([data-field="shots"])')), 'the task should show what the shots input works out to');
  await p.click('#undo');
  await p.click(sel('bind-rangekind', 'phi', 'scan'));
  check((await p.inputValue(sel('bind-step', 'phi', 'scan'))) === 'pi/6', 'switching 7 points from 0 to pi to a step should give pi/6', await p.inputValue(sel('bind-step', 'phi', 'scan')));
  await p.click(sel('bind-rangekind', 'phi', 'scan'));
  check((await p.inputValue(sel('bind-points', 'phi', 'scan'))) === '7', 'switching back to points should give 7 again');
  await p.click(sel('bind-mode', 'theta', 'scan') + '[data-mode="range"]');
  check(/theta|θ/.test(await errText(p)) || (await errText(p)).trim() !== '', 'two sweeps of different lengths should be flagged');
  check(await p.$eval('#send', b => b.disabled), 'mismatched sweeps should disable Send');
  await p.check('[data-act="sweep-grid"][data-task="scan"]');
  check((await errText(p)).trim() === '', 'sweep: grid should clear the mismatch', await errText(p));
  await p.click(sel('bind-mode', 'theta', 'scan') + '[data-mode="single"]');
  await p.fill(sel('bind-single', 'theta', 'scan'), 'pi/4');
  await p.press(sel('bind-single', 'theta', 'scan'), 'Enter');
  await p.fill(sel('bind-from', 'phi', 'scan'), 'pie');
  await p.press(sel('bind-from', 'phi', 'scan'), 'Enter');
  check((await errText(p)).trim() !== '', 'a bad expression should show an error');
  await p.click('#undo');
  await p.click('[data-act="ref-fix"][data-task="readout"][data-field="shots"]');
  check((await p.inputValue('#shots-readout')) === String(seed['ghz-phase'].doc.inputs.shots), 'fixing the shots reference should keep its value');
  await p.click('#undo');
  await p.click('#tab-yaml');
  const phase = await yamlOf(p);
  check(/points: 7/.test(phase) && /readout_phase: pi\/3\b/.test(phase) && !/sweep: grid/.test(phase) && /\$\{inputs\.shots\}/.test(phase), 'ghz-phase edits should show in the YAML, with grid dropped once only one parameter sweeps', phase);
  validFile('edited-ghz-phase.qwl.yaml', phase);
  }

  if (want('target')) {
  // 5. Target: where it runs, how it runs, compilation
  await show(p, 'sweep');
  await p.click('#tab-target');
  check(await p.isChecked('input[data-act="where"][value="ideal"]'), 'sweep names no simulator, so the ideal simulator should be chosen');
  await p.click('input[data-act="where"][value="sim"]');
  let t = await yamlNow(p, 'target');
  check(/^target: \{simulator: FakeManilaV2, seed: 11\}$/m.test(t.y), 'choosing a device simulator should write simulator: FakeManilaV2 above the seed', t.y);
  await refuses(p, F('target', 'simulator'), 'manila', /Fake/, 'fake backend');
  await type(p, F('target', 'simulator'), 'FakeSherbrooke');
  check(!(await sendOff(p)), 'FakeSherbrooke should be accepted', await errText(p));
  await p.selectOption('#simkind', 'aer');
  t = await yamlNow(p, 'target');
  check(/^target: \{simulator: aer, seed: 11\}$/m.test(t.y), 'Aer with no arguments should write simulator: aer', t.y);
  await p.selectOption('#simkind', 'aerargs');
  await refuses(p, F('target', 'simulator', 'aer'), 'method=mps', /JSON|\{/, 'Aer arguments');
  await type(p, F('target', 'simulator', 'aer'), '{"method": "matrix_product_state"}');
  t = await yamlNow(p, 'target');
  check(/^  simulator: \{aer: \{method: matrix_product_state\}\}$/m.test(t.y) && !(await sendOff(p)), 'Aer arguments should be written under simulator.aer', t.y);
  validFile('target-aer.qwl.yaml', t.y);
  await p.click('input[data-act="where"][value="backend"]');
  t = await yamlNow(p, 'target');
  check(/^target: \{backend: least_busy, seed: 11\}$/m.test(t.y), 'choosing an IBM backend should write backend: least_busy and drop the simulator', t.y);
  await refuses(p, F('target', 'min_qubits'), 'many', /whole number/, 'min_qubits');
  await refuses(p, F('target', 'min_qubits'), '0', /1/, 'min_qubits');
  await type(p, F('target', 'min_qubits'), '5');
  t = await yamlNow(p, 'target');
  check(/^target: \{backend: least_busy, min_qubits: 5, seed: 11\}$/m.test(t.y) && !(await sendOff(p)), 'min_qubits should follow backend: least_busy', t.y);
  validFile('target-least-busy.qwl.yaml', t.y);
  await p.selectOption('#backendkind', 'named');
  check(await sendOff(p), 'a named backend with no name yet should disable Send');
  await refuses(p, F('target', 'backend'), 'ibm kingston', /name/, 'backend');
  await type(p, F('target', 'backend'), 'ibm_kingston');
  t = await yamlNow(p, 'target');
  check(/^target: \{backend: ibm_kingston, seed: 11\}$/m.test(t.y) && !(await sendOff(p)), 'a named backend should replace least_busy and its min_qubits', t.y);
  validFile('target-backend.qwl.yaml', t.y);
  await p.click('input[data-act="where"][value="ideal"]');
  t = await yamlNow(p, 'target');
  check(t.marked === 0, 'going back to the ideal simulator should leave the workload as it was', t.y);

  await refuses(p, F('target', 'seed'), '-1', /0/, 'seed');
  await refuses(p, F('target', 'seed'), '1.5', /whole number/, 'seed');
  await type(p, F('target', 'seed'), '');
  t = await yamlNow(p, 'target');
  check(!/^target:/m.test(t.y) && !(await sendOff(p)), 'emptying the only target setting should remove the target section', t.y);
  validFile('target-none.qwl.yaml', t.y);
  await type(p, F('target', 'seed'), '42');
  await p.click('button[data-act="pick"][data-v="2"]');
  await p.check('input[data-act="flag"][data-path=\'["target","dry_run"]\']');
  check(await sendOff(p) && /job and batch/.test(await errText(p)), 'a dry run in session mode should be refused', await errText(p));
  await p.click('button[data-act="pick"][data-v="1"]');
  check(await sendOff(p) && /ideal simulator/.test(await errText(p)), 'a dry run on the ideal simulator should be refused', await errText(p));
  await p.click('input[data-act="where"][value="sim"]');
  check(!(await sendOff(p)), 'a dry run in batch mode on a device simulator should be accepted', await errText(p));
  await refuses(p, F('target', 'max_time'), 'soon', /30m/, 'max_time');
  await type(p, F('target', 'max_time'), '30m');
  await refuses(p, F('target', 'max_execution_time'), '0', /1/, 'max_execution_time');
  await type(p, F('target', 'max_execution_time'), '300');
  await p.check('input[data-act="flag"][data-path=\'["target","use_fractional_gates"]\']');
  await p.selectOption('select[data-act="add"][data-path=\'["target","transpile"]\']', '["optimization_level"]');
  check(await sendOff(p), 'a setting just added with nothing chosen should disable Send until it is filled in');
  await p.selectOption(F('target', 'transpile', 'optimization_level'), { label: '3' });
  await p.selectOption('select[data-act="add"][data-path=\'["target","transpile"]\']', '["approximation_degree"]');
  await refuses(p, F('target', 'transpile', 'approximation_degree'), '2', /1/, 'approximation_degree');
  await type(p, F('target', 'transpile', 'approximation_degree'), '0.99');
  await p.selectOption('select[data-act="add"][data-path=\'["target","transpile"]\']', '["initial_layout"]');
  await refuses(p, F('target', 'transpile', 'initial_layout'), 'a, b', /whole number/, 'initial_layout');
  await type(p, F('target', 'transpile', 'initial_layout'), '0, 1, 2');
  await p.selectOption('select[data-act="add"][data-path=\'["target","transpile"]\']', '["skip"]');
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'target.png'), fullPage: true });
  t = await yamlNow(p, 'target');
  check(/^inputs: .*\ntarget:\n  simulator: FakeManilaV2\n  seed: 42\n  mode: batch\n  max_time: 30m\n  max_execution_time: 300\n  dry_run: true\n  use_fractional_gates: true\n  transpile:\n    skip: true\n    optimization_level: 3\n    initial_layout: \[0, 1, 2\]\n    approximation_degree: 0\.99\n/m.test(t.y) && !(await sendOff(p)),
    'the target settings should be written in the schema\'s order', t.y);
  validFile('target-full.qwl.yaml', t.y);
  await p.click(`button[data-act="unset"][data-path='["target","transpile","skip"]']`);
  await p.click(`button[data-act="unset"][data-path='["target","transpile","optimization_level"]']`);
  await p.click(`button[data-act="unset"][data-path='["target","transpile","initial_layout"]']`);
  await p.click(`button[data-act="unset"][data-path='["target","transpile","approximation_degree"]']`);
  await p.uncheck('input[data-act="flag"][data-path=\'["target","use_fractional_gates"]\']');
  t = await yamlNow(p, 'target');
  check(!/transpile|fractional/.test(t.y), 'removing every compilation setting should remove transpile, and unticking a flag should remove it', t.y);
  validFile('target-trimmed.qwl.yaml', t.y);
  // a change of target that a task cannot run on is refused, with the way out
  await show(p, 'directed-execution');
  await p.click('#tab-target');
  await p.click('input[data-act="where"][value="ideal"]');
  check(await sendOff(p) && /execute.*device simulator or a backend/.test(await errText(p)), 'execute on the ideal simulator should be refused', await errText(p));
  await p.click('#undo');
  check((await errText(p)).trim() === '', 'Undo should bring the device simulator back', await errText(p));
  await show(p, 'noise-learning');
  await p.click('#tab-target');
  await p.selectOption('#simkind', 'aer');
  check(await sendOff(p) && /fake backend/.test(await errText(p)), 'noise learning on plain Aer should be refused', await errText(p));
  await p.click('#undo');
  }

  if (want('options')) {
  // 6. Options, for every kind of task, built from the catalog
  await show(p, 'ghz-phase');
  if (!(await p.$eval('#reset', b => b.disabled))) await p.click('#reset');
  await p.click('#tab-tasks');
  check(await p.$eval('details[data-open="tasks/readout/options/twirling"]', el => el.open) && /1 set/.test(await p.textContent('details[data-open="tasks/readout/options/twirling"] summary')),
    'a group with a setting in it should be open and say how many are set');
  check(!(await p.$eval('details[data-open="tasks/readout/options/environment"]', el => el.open)), 'a group with nothing set should be closed');
  await openGroup(p, 'scan', 'resilience');
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'zne_mitigation']);
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'zne', 'noise_factors']);
  check((await p.inputValue(O('scan', 'resilience', 'zne', 'noise_factors'))) === 'auto', 'an option should start at the default the catalog gives it', await p.inputValue(O('scan', 'resilience', 'zne', 'noise_factors')));
  await refuses(p, O('scan', 'resilience', 'zne', 'noise_factors'), '3', /at least 2/, 'zne.noise_factors');
  await refuses(p, O('scan', 'resilience', 'zne', 'noise_factors'), '0.5, 1', /at least 1/, 'zne.noise_factors');
  await type(p, O('scan', 'resilience', 'zne', 'noise_factors'), '1, 3, 5');
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'zne', 'extrapolator']);
  await p.click(`button[data-act="item"][data-path='${JSON.stringify(['tasks', 'scan', 'options', 'resilience', 'zne', 'extrapolator'])}']:has-text("polynomial_degree_2")`);
  await p.click(`button[data-act="item"][data-path='${JSON.stringify(['tasks', 'scan', 'options', 'resilience', 'zne', 'extrapolator'])}']:has-text("exponential"):not(:has-text("double"))`);
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'pec', 'max_overhead']);
  await refuses(p, O('scan', 'resilience', 'pec', 'max_overhead'), '0', /above 0/, 'pec.max_overhead');
  await type(p, O('scan', 'resilience', 'pec', 'max_overhead'), '50');
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'pec_mitigation']);
  await p.selectOption(O('scan', 'resilience', 'pec_mitigation'), { label: 'on' });
  await addSetting(p, 'scan, Error mitigation', ['resilience', 'layer_noise_model']);
  check(await sendOff(p), 'an option added with no value yet should disable Send');
  await refuses(p, O('scan', 'resilience', 'layer_noise_model'), 'model.json', /reference/, 'layer_noise_model');
  await refuses(p, O('scan', 'resilience', 'layer_noise_model'), '${tasks.nope.result}', /no task named nope/, 'layer_noise_model');
  await refuses(p, O('scan', 'resilience', 'layer_noise_model'), '${tasks.readout.values}', /sample task gives/, 'layer_noise_model');
  await type(p, O('scan', 'resilience', 'layer_noise_model'), '${tasks.readout.result}');
  let o = await yamlNow(p, 'tasks');
  check(/^    options:\n      resilience:\n        layer_noise_model: \$\{tasks\.readout\.result\}\n        pec: \{max_overhead: 50\}\n        pec_mitigation: true\n        zne:\n          extrapolator: \[linear, polynomial_degree_2\]\n          noise_factors: \[1, 3, 5\]\n        zne_mitigation: true\n      resilience_level: 1$/m.test(o.y) && !(await sendOff(p)),
    'the mitigation options should be written under options.resilience, in the catalog\'s order', o.y);
  validFile('options-estimate.qwl.yaml', o.y);
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'options.png'), fullPage: true });
  for (const keys of [['layer_noise_model'], ['pec', 'max_overhead'], ['pec_mitigation'], ['zne', 'extrapolator'], ['zne', 'noise_factors'], ['zne_mitigation']])
    await removeSetting(p, ['tasks', 'scan', 'options', 'resilience', ...keys]);
  o = await yamlNow(p, 'tasks');
  check(o.marked === 0, 'removing every option that was added should leave the workload as it was', o.y);
  await p.click(`button[data-act="unset"][data-path='${JSON.stringify(['tasks', 'scan', 'options', 'resilience_level'])}']`);
  o = await yamlNow(p, 'tasks');
  check(!/resilience_level/.test(o.y) && !/precision: 0\.02\n    options/.test(o.y), 'leaving the level unset should remove resilience_level and the empty options with it', o.y);
  await p.click('#undo');
  // a sample task: twirling, dynamical decoupling, environment, general
  await addSetting(p, 'readout, Twirling', ['twirling', 'num_randomizations']);
  await refuses(p, O('readout', 'twirling', 'num_randomizations'), '0', /at least 1, or auto/, 'twirling.num_randomizations');
  await type(p, O('readout', 'twirling', 'num_randomizations'), '32');
  await addSetting(p, 'readout, Twirling', ['twirling', 'strategy']);
  await p.selectOption(O('readout', 'twirling', 'strategy'), { label: 'all' });
  await openGroup(p, 'readout', 'dynamical_decoupling');
  await addSetting(p, 'readout, Dynamical decoupling', ['dynamical_decoupling', 'enable']);
  await p.selectOption(O('readout', 'dynamical_decoupling', 'enable'), { label: 'on' });
  await addSetting(p, 'readout, Dynamical decoupling', ['dynamical_decoupling', 'sequence_type']);
  await p.selectOption(O('readout', 'dynamical_decoupling', 'sequence_type'), { label: 'XY4' });
  await openGroup(p, 'readout', 'environment');
  await addSetting(p, 'readout, Environment', ['environment', 'job_tags']);
  await type(p, O('readout', 'environment', 'job_tags'), 'bench, demo');
  await addSetting(p, 'readout, Environment', ['environment', 'log_level']);
  await p.selectOption(O('readout', 'environment', 'log_level'), { label: 'INFO' });
  await openGroup(p, 'readout', 'execution');
  await addSetting(p, 'readout, Execution', ['execution', 'rep_delay']);
  await refuses(p, O('readout', 'execution', 'rep_delay'), 'fast', /a number/, 'execution.rep_delay');
  await type(p, O('readout', 'execution', 'rep_delay'), '0.0005');
  await openGroup(p, 'readout', 'general');
  await addSetting(p, 'readout, General', ['experimental']);
  await refuses(p, O('readout', 'experimental'), 'x', /JSON/, 'experimental');
  await type(p, O('readout', 'experimental'), '{"a": 1}');
  await addSetting(p, 'readout, General', ['max_execution_time']);
  await refuses(p, O('readout', 'max_execution_time'), 'long', /whole number/, 'max_execution_time');
  await type(p, O('readout', 'max_execution_time'), '600');
  o = await yamlNow(p, 'tasks');
  check(/^    options:\n      dynamical_decoupling: \{enable: true, sequence_type: XY4\}\n      environment: \{job_tags: \[bench, demo\], log_level: INFO\}\n      execution: \{rep_delay: 0\.0005\}\n      experimental: \{a: 1\}\n      max_execution_time: 600\n      twirling: \{enable_measure: true, num_randomizations: 32, strategy: all\}$/m.test(o.y) && !(await sendOff(p)),
    'a sample task\'s options should be written in the catalog\'s groups', o.y);
  validFile('options-sample.qwl.yaml', o.y);
  // dynamical decoupling needs a device with gate durations
  await p.click('#tab-target');
  await p.click('input[data-act="where"][value="sim"]');
  await p.selectOption('#simkind', 'aer');
  check(await sendOff(p) && /gate durations/.test(await errText(p)), 'dynamical decoupling on plain Aer should be refused', await errText(p));
  await p.selectOption('#simkind', 'fake');
  check(!(await sendOff(p)), 'dynamical decoupling on a fake backend should be accepted', await errText(p));
  // execute, learn_noise and minimize have their own options
  await show(p, 'directed-execution');
  await p.click('#tab-tasks');
  check((await p.inputValue(O('run', 'environment', 'job_tags'))) === 'qwl, twirled-ghz', 'the options a workload sets should be shown', await p.inputValue(O('run', 'environment', 'job_tags')));
  check((await p.$$('details[data-open="tasks/run/options/twirling"], details[data-open="tasks/run/options/resilience"]')).length === 0, 'the Executor has no twirling or mitigation options, so none should be offered');
  await openGroup(p, 'run', 'general');
  await addSetting(p, 'run, General', ['max_execution_time']);
  await refuses(p, O('run', 'max_execution_time'), '20000', /1 to 10800/, 'the Executor\'s max_execution_time');
  await type(p, O('run', 'max_execution_time'), '900');
  o = await yamlNow(p, 'tasks');
  check(/^      max_execution_time: 900$/m.test(o.y) && !(await sendOff(p)), 'the Executor\'s time limit should be written', o.y);
  validFile('options-execute.qwl.yaml', o.y);
  await show(p, 'noise-learning');
  await p.click('#tab-tasks');
  await refuses(p, O('learn', 'layer_pair_depths'), '-1, 2', /at least 0/, 'layer_pair_depths');
  await type(p, O('learn', 'layer_pair_depths'), '0, 1, 2');
  await openGroup(p, 'learn', 'bit_flip_checks');
  await addSetting(p, 'learn, Bit-flip checks', ['bit_flip_checks', 'pre_circuit', 'enable']);
  await p.selectOption(O('learn', 'bit_flip_checks', 'pre_circuit', 'enable'), { label: 'on' });
  o = await yamlNow(p, 'tasks');
  check(/^      bit_flip_checks: \{pre_circuit: \{enable: true\}\}\n      num_randomizations: 32\n      shots_per_randomization: 128\n      layer_pair_depths: \[0, 1, 2\]$/m.test(o.y) && !(await sendOff(p)), 'the noise learner\'s options should be written', o.y);
  validFile('options-learn-noise.qwl.yaml', o.y);
  await show(p, 'vqe');
  await p.click('#tab-tasks');
  check((await p.$('details[data-open="tasks/search/options/resilience"]')) !== null, 'a minimize task should be offered the Estimator\'s options');
  await openGroup(p, 'search', 'resilience');
  await addSetting(p, 'search, Error mitigation', ['resilience_level']);
  check((await p.$eval(O('search', 'resilience_level'), el => el.selectedOptions[0].textContent)) === '1', 'resilience_level should start at the Estimator\'s default, 1');
  await p.selectOption(O('search', 'resilience_level'), { label: '2' });
  o = await yamlNow(p, 'tasks');
  check(/^    options: \{resilience_level: 2\}$/m.test(o.y) && !(await sendOff(p)), 'a minimize task should take the Estimator\'s options', o.y);
  validFile('options-minimize.qwl.yaml', o.y);
  }

  if (want('defaults')) {
  // Defaults: shots, precision and options for every task of one verb
  await show(p, 'ghz-phase');
  if (!(await p.$eval('#reset', b => b.disabled))) await p.click('#reset');
  await p.click('#tab-tasks');
  check(!(await p.$eval('details[data-open="defaults"]', el => el.open)) && /none set/.test(await p.textContent('details[data-open="defaults"] summary')), 'with no defaults, the defaults card should be closed and say so');
  await p.click('details[data-open="defaults"] > summary');
  check((await p.$(F('defaults', 'estimate', 'shots'))) === null && (await p.$(F('defaults', 'sample', 'precision'))) === null, 'only what a verb takes from defaults should be offered: no shots for estimate, no precision for sample');
  await type(p, F('defaults', 'estimate', 'precision'), '0.5');       // estimate first: the YAML must still put sample first
  await refuses(p, F('defaults', 'sample', 'shots'), '0', /at least 1/, 'default shots');
  await refuses(p, F('defaults', 'sample', 'shots'), 'many', /whole number/, 'default shots');
  await type(p, F('defaults', 'sample', 'shots'), '${inputs.shots}');
  check(!(await sendOff(p)), 'default shots set by an input should be accepted', await errText(p));
  await type(p, F('defaults', 'sample', 'shots'), '500');
  check(/Every sample task sets its own shots/.test(await p.textContent('[data-defaults="sample"]')), 'the card should say when no task takes the default');
  await refuses(p, F('defaults', 'estimate', 'precision'), '0', /a number above 0/, 'default precision');
  await type(p, F('defaults', 'estimate', 'precision'), '0.05');
  await p.click('button[data-act="prec-clear"][data-task="scan"]');
  await refuses(p, F('defaults', 'estimate', 'precision'), '${inputs.nope}', /no input named nope/, 'default precision');
  await type(p, F('defaults', 'estimate', 'precision'), '0.05');
  check(/Used by scan/.test(await p.textContent('[data-defaults="estimate"]')) && /defaults gives 0\.05/.test(await p.textContent('.task:has(#prec-scan)')), 'a task with no precision of its own should say what defaults gives it');
  await p.$eval('details[data-open="defaults/estimate/options/twirling"]', el => { if (!el.open) el.querySelector('summary').click(); });
  await addSetting(p, 'defaults for estimate, Twirling', ['twirling', 'enable_gates']);
  await p.$eval('details[data-open="defaults/estimate/options/resilience"]', el => { if (!el.open) el.querySelector('summary').click(); });
  await addSetting(p, 'defaults for estimate, Error mitigation', ['resilience', 'zne', 'noise_factors']);
  await refuses(p, F('defaults', 'estimate', 'options', 'resilience', 'zne', 'noise_factors'), '1', /at least 2/, 'a default option');
  await type(p, F('defaults', 'estimate', 'options', 'resilience', 'zne', 'noise_factors'), '1, 2, 3');
  if (keepAt > 0) await (await p.$('details[data-open="defaults"]')).screenshot({ path: path.join(out, 'defaults.png') });
  let dv = await yamlNow(p, 'tasks');
  check(/^defaults:\n  sample: \{shots: 500\}\n  estimate:\n    precision: 0\.05\n    options:\n      resilience: \{zne: \{noise_factors: \[1, 2, 3\]\}\}\n      twirling: \{enable_gates: true\}\ntasks:$/m.test(dv.y) && !(await sendOff(p)),
    'defaults should be written before the tasks, each verb with shots, precision, then options', dv.y);
  validFile('defaults.qwl.yaml', dv.y);
  await type(p, F('defaults', 'sample', 'shots'), '');
  await type(p, F('defaults', 'estimate', 'precision'), '');
  await removeSetting(p, ['defaults', 'estimate', 'options', 'twirling', 'enable_gates']);
  await removeSetting(p, ['defaults', 'estimate', 'options', 'resilience', 'zne', 'noise_factors']);
  dv = await yamlNow(p, 'tasks');
  check(!/defaults/.test(dv.y), 'emptying every default should remove the defaults section', dv.y);
  }

  if (want('observables')) {
  // Observables: names, terms and coefficients, the sparse form, and what uses them
  await fresh(p, 'ghz-phase', 'observables');
  check(/measured by scan/.test(await p.textContent('[data-observable="xxx"] .uses')) && /in output xxx/.test(await p.textContent('[data-observable="xxx"] .uses')), 'an observable should say which tasks and outputs use it', await p.textContent('[data-observable="xxx"] .uses'));
  await declines(p, '#obs-xxx-name', 'XX bad', /small letter/, 'an observable name');
  await declines(p, '#obs-xxx-name', 'yyy', /already exists/, 'an observable name');
  await type(p, '#obs-xxx-name', 'x_all');
  let ob = await yamlNow(p, 'observables');
  check(/^  x_all: \{paulis: \{XXX: 1\}\}$/m.test(ob.y) && /^    observables: \[x_all, yyy, zz_pairs\]$/m.test(ob.y) && /^  xxx: \$\{tasks\.scan\.values\.x_all\}$/m.test(ob.y) && !/\bxxx: \{paulis/.test(ob.y) && !(await sendOff(p)),
    'renaming an observable should rename it in the tasks that measure it and the outputs that show it', ob.y);
  validFile('observables-renamed.qwl.yaml', ob.y);
  // terms and coefficients
  const addTerm = async (name, label) => { await p.fill(`#obs-${name}-new`, label); await p.click(`button[data-act="obs-term-add"][data-obs="${name}"]`); };
  const live = sel => p.$eval(sel, el => el.closest('.orow, .field').querySelector('.fielderr.live').textContent);
  await addTerm('x_all', 'XX');
  check(/exactly 3 letters/.test(await live('#obs-x_all-new')), 'a new term of the wrong length should be turned down', await live('#obs-x_all-new'));
  await addTerm('x_all', 'XQZ');
  check(/I, X, Y and Z/.test(await live('#obs-x_all-new')), 'a new term with other letters should be turned down', await live('#obs-x_all-new'));
  await addTerm('x_all', 'xxx');
  check(/already a term/.test(await live('#obs-x_all-new')), 'a term the observable already has should be turned down', await live('#obs-x_all-new'));
  await addTerm('x_all', 'zzi');
  await refuses(p, '#obs-x_all-coef-1', 'half', /a number such as 0\.5/, 'a coefficient');
  await type(p, '#obs-x_all-coef-1', '-0.5');
  await declines(p, '#obs-x_all-label-1', 'XXX', /already a term/, 'a label');
  await p.click('#tab-yaml'); await p.click('#tab-observables');
  await type(p, '#obs-x_all-label-1', 'ZZZZ');
  check(await sendOff(p) && /different lengths/.test(await errText(p)), 'labels of different lengths should be refused', await errText(p));
  await type(p, '#obs-x_all-label-1', 'izz');
  ob = await yamlNow(p, 'observables');
  check(/^  x_all: \{paulis: \{XXX: 1, IZZ: -0\.5\}\}$/m.test(ob.y) && !(await sendOff(p)), 'terms should be written with their coefficients, in the order shown', ob.y);
  await type(p, '#obs-x_all-label-0', 'XX');
  await type(p, '#obs-x_all-label-1', 'ZZ');
  check(await sendOff(p) && /x_all acts on 2 qubits; circuit ghz_phase has 3/.test(await errText(p)), 'an observable narrower than the circuit it is measured on should be refused', await errText(p));
  await p.click('#undo'); await p.click('#undo');
  // the sparse form
  await refuses(p, '#obs-zz_pairs-qubits-0', '0', /needs 2 qubits/, 'sparse qubits');
  await refuses(p, '#obs-zz_pairs-qubits-0', '0, 5', /numbered 0 to 2/, 'sparse qubits');
  await refuses(p, '#obs-zz_pairs-qubits-0', '1, 1', /once/, 'sparse qubits');
  await refuses(p, '#obs-zz_pairs-qubits-0', 'a, b', /whole numbers/, 'sparse qubits');
  await type(p, '#obs-zz_pairs-qubits-0', '0, 2');
  await refuses(p, F('observables', 'zz_pairs', 'num_qubits'), 'three', /whole number/, 'num_qubits');
  await type(p, F('observables', 'zz_pairs', 'num_qubits'), '3');
  await addTerm('zz_pairs', 'ZIZ');
  check(/only the X, Y and Z/.test(await live('#obs-zz_pairs-new')), 'a sparse term with I in it should be turned down', await live('#obs-zz_pairs-new'));
  await addTerm('zz_pairs', 'xx');
  ob = await yamlNow(p, 'observables');
  check(/^    sparse: \[\[ZZ, \[0, 2\], 0\.5\], \[ZZ, \[1, 2\], 0\.5\], \[XX, \[0, 1\], 1\]\]$/m.test(ob.y) && !(await sendOff(p)), 'sparse terms should be written as [letters, [qubits], coefficient]', ob.y);
  validFile('observables-sparse.qwl.yaml', ob.y);
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'observables.png'), fullPage: true });
  await p.click('button[data-act="obs-form"][data-obs="zz_pairs"]');
  ob = await yamlNow(p, 'observables');
  check(/^  zz_pairs: \{paulis: \{ZIZ: 0\.5, ZZI: 0\.5, IXX: 1\}\}$/m.test(ob.y) && !(await sendOff(p)), 'sparse terms should convert to full labels, highest qubit on the left', ob.y);
  validFile('observables-dense.qwl.yaml', ob.y);
  await p.click('button[data-act="obs-form"][data-obs="zz_pairs"]');
  ob = await yamlNow(p, 'observables');
  check(/^  zz_pairs:\n    num_qubits: 3\n    sparse: \[\[ZZ, \[0, 2\], 0\.5\], \[ZZ, \[1, 2\], 0\.5\], \[XX, \[0, 1\], 1\]\]$/m.test(ob.y), 'full labels should convert back to the same sparse terms', ob.y);
  await p.click('button[data-act="obs-term-remove"][data-obs="zz_pairs"][data-i="2"]');
  await type(p, F('observables', 'zz_pairs', 'description'), 'pair correlations');
  check(await p.$eval('button[data-act="obs-term-remove"][data-obs="yyy"]', b => b.disabled), 'the only term of an observable should not be removable');
  // removing one takes it out of the tasks and outputs that use it
  check(/takes it out of scan and removes the output yyy/.test(await p.textContent('[data-observable="yyy"]')), 'an observable should say what removing it takes with it', await p.textContent('[data-observable="yyy"]'));
  await p.click('button[data-act="obs-remove"][value="yyy"]');
  ob = await yamlNow(p, 'observables');
  check(!/yyy/i.test(ob.y) && /^    observables: \[x_all, zz_pairs\]$/m.test(ob.y) && /^    sparse: \[\[ZZ, \[0, 2\], 0\.5\], \[ZZ, \[1, 2\], 0\.5\]\]\n    description: pair correlations$/m.test(ob.y) && !(await sendOff(p)),
    'removing an observable should remove it from the tasks that measure it and remove the outputs that show it', ob.y);
  validFile('observables-removed.qwl.yaml', ob.y);
  // an observable a task minimizes
  await fresh(p, 'vqe', 'observables');
  check(await p.$eval('button[data-act="obs-remove"][value="hamiltonian"]', b => b.disabled) && /search minimizes it/.test(await p.textContent('[data-observable="hamiltonian"]')), 'an observable that a task minimizes should not be removable');
  await type(p, '#obs-hamiltonian-name', 'h');
  ob = await yamlNow(p, 'observables');
  check(/^    minimize: h$/m.test(ob.y) && /^    observables: h$/m.test(ob.y) && /^  energy: \$\{tasks\.confirm\.values\.h\}/m.test(ob.y) && !(await sendOff(p)), 'renaming should reach a minimize task, a task that names one observable, and the outputs', ob.y);
  validFile('observables-vqe.qwl.yaml', ob.y);
  }

  if (want('inputs')) {
  // Inputs: values saved as typed, the long form, names, what uses each input, add and remove
  await fresh(p, 'ghz-phase', 'inputs');
  const card = k => `[data-input-card="${k}"]`;
  check(/readout shots/.test(await p.textContent(card('shots') + ' .uselist')) && /readout φ/.test(await p.textContent(card('readout_phase') + ' .uselist')), 'an input should list the places that use it', await p.textContent(card('shots')));
  await refuses(p, '#in-shots', 'abc', /shots must be a whole number/, 'an input that sets shots');
  await refuses(p, '#in-shots', '2.5', /shots must be a whole number/, 'an input that sets shots');
  await refuses(p, '#in-shots', '0', /shots must be a whole number/, 'an input that sets shots');
  await refuses(p, '#in-readout_phase', 'abc', /readout_phase is not a number/, 'an input that sets a parameter');
  await type(p, '#in-shots', '4000');
  await type(p, '#in-readout_phase', 'pi/3');
  let iv = await yamlNow(p, 'inputs');
  check(/^inputs: \{shots: 4000, readout_phase: pi\/3\}$/m.test(iv.y) && !(await sendOff(p)), 'a number should be saved as a number and an expression as typed', iv.y);
  check(/=\s*1\.0472/.test(await p.textContent(card('readout_phase'))), 'an input written as an expression should show what it works out to', await p.textContent(card('readout_phase')));
  validFile('inputs-values.qwl.yaml', iv.y);
  // the long form: type, default, description
  await p.selectOption('#inp-shots-type', 'integer');
  await type(p, '#in-shots', '4/2');
  await type(p, '#inp-shots-description', 'Shots for the readout');
  iv = await yamlNow(p, 'inputs');
  check(/^  shots:\n    type: integer\n    default: 4\/2\n    description: Shots for the readout\n  readout_phase: pi\/3$/m.test(iv.y) && !(await sendOff(p)),
    'a type and a description should be written in the long form, as type, default, description', iv.y);
  validFile('inputs-long.qwl.yaml', iv.y);
  await type(p, '#inp-readout_phase-description', 'Phase');
  await p.selectOption('#inp-readout_phase-type', 'number');
  iv = await yamlNow(p, 'inputs');
  check(/^  readout_phase: \{type: number, default: pi\/3, description: Phase\}$/m.test(iv.y) && !(await sendOff(p)), 'the long form should be written as type, default, description whichever was set first', iv.y);
  await p.selectOption('#inp-readout_phase-type', '');
  await type(p, '#inp-readout_phase-description', '');
  await refuses(p, '#in-shots', '10/4', /declared integer: type a whole number/, 'an input declared integer');
  await type(p, '#in-shots', '2**10');
  await p.selectOption('#inp-shots-type', 'text');
  check(await sendOff(p) && /shots must be a whole number/.test(await errAt(p, '#in-shots')), 'an input declared text is never worked out, so it cannot set shots', await errAt(p, '#in-shots'));
  await p.selectOption('#inp-shots-type', 'integer');
  check(!(await sendOff(p)) && (await p.inputValue('#in-shots')) === '2**10', 'changing the type should keep the value as typed', await p.inputValue('#in-shots'));
  await type(p, '#inp-shots-description', '');
  await p.selectOption('#inp-shots-type', '');
  iv = await yamlNow(p, 'inputs');
  check(/^inputs: \{shots: 2\*\*10, readout_phase: pi\/3\}$/m.test(iv.y), 'an input with no type and no description should go back to the short form', iv.y);
  // each type: its control, what it takes and what it refuses
  const add = async name => { await p.fill('#newinput', name); await p.click('#addinput button[type=submit]'); };
  await add('Bad name');
  check(/small letter/.test(await p.textContent('#inputerr')), 'a new input needs a valid name', await p.textContent('#inputerr'));
  await add('shots');
  check(/already exists/.test(await p.textContent('#inputerr')), 'a new input cannot take a name that is in use', await p.textContent('#inputerr'));
  await add('flag');
  check(await p.$eval('#in-flag', el => el.value === '0' && document.activeElement === el), 'a new input should start at 0, ready to type over');
  check(await p.$eval(card('flag') + ' button[data-act="inp-remove"]', b => !b.disabled) && /Nothing yet/.test(await p.textContent(card('flag'))), 'an input that nothing uses should say so and be removable');
  await p.selectOption('#inp-flag-type', 'boolean');
  check(await p.$eval('#in-flag', el => el.tagName === 'SELECT' && el.value === 'false'), 'a boolean input should be chosen, not typed: 0 becomes off');
  await p.selectOption('#in-flag', 'true');
  await add('angles');
  await p.selectOption('#inp-angles-type', 'list');
  await refuses(p, '#in-angles', '[0.1, 0.2', /declared list: type a list/, 'an input declared list');
  await type(p, '#in-angles', '0.1, 0.2');
  await add('label');
  await p.selectOption('#inp-label-type', 'text');
  check((await p.inputValue('#in-label')) === '0' && !(await sendOff(p)), 'declaring a number as text should keep its characters, as text', await errText(p));
  await type(p, '#in-label', '2000');
  await add('extra');
  await p.selectOption('#inp-extra-type', 'any');
  await type(p, '#in-extra', '{"a": [1, 2]}');
  await add('note');
  await type(p, '#in-note', 'run A');
  await add('on_off');
  await type(p, '#in-on_off', 'true');
  await add('points');
  await type(p, '#in-points', '[1, 2, 3]');
  await add('empty');
  await type(p, '#in-empty', '');
  iv = await yamlNow(p, 'inputs');
  check(/^  flag: \{type: boolean, default: true\}$/m.test(iv.y) && /^  angles: \{type: list, default: \[0\.1, 0\.2\]\}$/m.test(iv.y) && /^  label: \{type: text, default: "2000"\}$/m.test(iv.y)
    && /^  extra: \{type: any, default: \{a: \[1, 2\]\}\}$/m.test(iv.y) && /^  note: run A$/m.test(iv.y) && /^  on_off: true$/m.test(iv.y) && /^  points: \[1, 2, 3\]$/m.test(iv.y) && /^  empty: null$/m.test(iv.y) && !(await sendOff(p)),
    'each kind of input should be written as QWL reads it', iv.y);
  check(/read as text/.test(await p.$eval('#inp-note-type', el => el.selectedOptions[0].textContent)) && /read as on or off/.test(await p.$eval('#inp-on_off-type', el => el.selectedOptions[0].textContent))
    && /read as a list/.test(await p.$eval('#inp-points-type', el => el.selectedOptions[0].textContent)), 'an input with no declared type should say how its value is read');
  validFile('inputs-types.qwl.yaml', iv.y);
  await p.selectOption('#inp-extra-type', '');
  iv = await yamlNow(p, 'inputs');
  check(/^  extra: \{default: \{a: \[1, 2\]\}\}$/m.test(iv.y) && !(await sendOff(p)), 'a mapping stays in the long form when its type is taken away', iv.y);
  validFile('inputs-mapping.qwl.yaml', iv.y);
  // names
  await declines(p, '#inp-shots-name', 'Shots!', /small letter/, 'an input name');
  await declines(p, '#inp-shots-name', 'flag', /already exists/, 'an input name');
  await type(p, '#inp-shots-name', 'shots_per_point');
  iv = await yamlNow(p, 'inputs');
  check(/^  shots_per_point: 2\*\*10\n  readout_phase: pi\/3$/m.test(iv.y) && /^    shots: \$\{inputs\.shots_per_point\}$/m.test(iv.y) && !/inputs\.shots\}/.test(iv.y) && !(await sendOff(p)),
    'renaming an input should keep its place and rename it where it is used', iv.y);
  validFile('inputs-renamed.qwl.yaml', iv.y);
  const inKey = await p.evaluate(() => { const d = { inputs: { angle: 0.5 }, circuits: { c: { qubits: 1, ops: [{ 'rx(${inputs.angle})': 0 }, { for: '${inputs.angle}' }] } } };
    window.qwlBench.renameInput(d, 'angle', 'tilt'); return { yaml: JSON.stringify(d), uses: window.qwlBench.inputUses(d).tilt.map(u => u.label) }; });
  check(/"rx\(\$\{inputs\.tilt\}\)":0/.test(inKey.yaml) && /"for":"\$\{inputs\.tilt\}"/.test(inKey.yaml) && inKey.uses.join() === 'circuit c', 'renaming should reach a gate written with the input, and the input should say the circuit uses it', inKey);
  // remove, and the Tasks tab's side of it
  check(await p.$eval(card('shots_per_point') + ' button[data-act="inp-remove"]', b => b.disabled) && /cannot be removed while something uses it/.test(await p.textContent(card('shots_per_point'))),
    'an input that is used cannot be removed, and should say why');
  for (const k of ['flag', 'angles', 'label', 'extra', 'note', 'on_off', 'points', 'empty']) await p.click(card(k) + ' button[data-act="inp-remove"]');
  await p.click('#tab-tasks');
  check(/2\*\*10 = 1024/.test(await p.textContent('.task:has([data-act="ref-fix"][data-field="shots"])')), 'a task should show what its input works out to');
  await p.click('[data-act="ref-fix"][data-task="readout"][data-field="shots"]');
  const offered = await p.$$eval('select[data-act="ref-use"][data-task="readout"][data-field="shots"] option', os => os.map(o => o.value));
  check(offered.join() === ',shots_per_point', 'shots should offer only the inputs that hold a whole number of at least 1', offered);
  await p.click('#tab-inputs');
  await p.click(card('shots_per_point') + ' button[data-act="inp-remove"]');
  iv = await yamlNow(p, 'tasks');
  check(/^inputs: \{readout_phase: pi\/3\}$/m.test(iv.y) && /^    shots: 1024$/m.test(iv.y) && !(await sendOff(p)), 'an input freed from its task should be removable', iv.y);
  validFile('inputs-removed.qwl.yaml', iv.y);
  await p.click('#undo');
  await p.selectOption('select[data-act="ref-use"][data-task="readout"][data-field="shots"]', 'shots_per_point');
  await p.click('[data-act="goto-input"][data-input="shots_per_point"]');
  check(await p.evaluate(() => { const el = document.querySelector('#in-shots_per_point'); return !!el && document.activeElement === el; }) && (await p.getAttribute('#tab-inputs', 'aria-selected')) === 'true', '"Change the input" should open the Inputs tab at that input');
  iv = await yamlNow(p, 'tasks');
  check(/^    shots: \$\{inputs\.shots_per_point\}$/m.test(iv.y), 'choosing an input for shots should write the reference', iv.y);
  await p.click('#tab-tasks');
  // an expression in a task may use an input
  await type(p, sel('bind-single', 'theta', 'scan'), '2*${inputs.readout_phase}');
  check(!(await sendOff(p)) && /2π\/3/.test(await p.textContent('.task:has(' + sel('bind-single', 'theta', 'scan') + ')')), 'a parameter may be an expression that uses an input', await errText(p));
  validFile('inputs-expression.qwl.yaml', (await yamlNow(p, 'tasks')).y);
  await type(p, sel('bind-single', 'theta', 'scan'), '2*${inputs.nope}');
  check(await sendOff(p), 'an expression that uses an input that does not exist should disable Send');
  // a workload with no inputs, and one whose input is a mapping
  await fresh(p, 'bell', 'inputs');
  check(/No inputs/.test(await p.textContent('#view')), 'a workload with no inputs should say so');
  await add('shots');
  await type(p, '#in-shots', '500');
  iv = await yamlNow(p, 'inputs');
  check(/^inputs: \{shots: 500\}\n(target|circuits):/m.test(iv.y) && !(await sendOff(p)), 'the first input should add the inputs section before the target and circuits', iv.y);
  validFile('inputs-first.qwl.yaml', iv.y);
  await fresh(p, 'catalog-function', 'inputs');
  check(/solve args\.problem/.test(await p.textContent(card('problem') + ' .uselist')) && /^\{"\(\)": -3, /.test(await p.inputValue('#in-problem')), 'an input of type any should show its mapping as JSON and where it is used', await p.inputValue('#in-problem'));
  await type(p, '#in-problem', '{"()": 1.5, "(0,)": 2}');
  iv = await yamlNow(p, 'inputs');
  check(/\{\(\): 1\.5, "\(0,\)": 2\}/.test(iv.y) && !(await sendOff(p)), 'a mapping typed as JSON should be saved as a mapping', iv.y);
  validFile('inputs-any.qwl.yaml', iv.y);
  if (keepAt > 0){ await fresh(p, 'ghz-phase', 'inputs'); await p.selectOption('#inp-shots-type', 'integer'); await type(p, '#in-readout_phase', 'abc'); await p.screenshot({ path: path.join(out, 'inputs.png'), fullPage: true }); }
  }

  if (want('outputs')) {
  // Outputs: pick from what the tasks produce, type a reference, rename, add and remove
  await fresh(p, 'ghz-phase', 'outputs');
  const ocard = k => `[data-output-card="${k}"]`;
  check(/the value of xxx, one for each parameter point/.test(await p.textContent(ocard('xxx') + ' .uses')) && /^the histogram of bitstrings$/.test((await p.textContent(ocard('readout_counts') + ' .uses')).trim()),
    'an output should say in words what it shows', [await p.textContent(ocard('xxx') + ' .uses'), await p.textContent(ocard('readout_counts') + ' .uses')]);
  const offers = sel => p.$$eval(sel + ' option', os => os.map(o => o.value));
  let picks = await offers('#out-xxx-pick');
  check(['${tasks.scan.values.xxx}', '${tasks.scan.std_errors.yyy}', '${tasks.scan.values}', '${tasks.readout.counts}', '${tasks.readout.samples}', '${tasks.scan.job_id}'].every(x => picks.includes(x))
    && !picks.includes('${tasks.scan.counts}') && !picks.includes('${tasks.readout.values}') && !picks.includes(''), 'the picker should offer what each task produces, and nothing else', picks);
  await p.selectOption('#out-xxx-pick', '${tasks.scan.std_errors.xxx}');
  await type(p, '#out-pairs', '${tasks.scan.values.zz_pairs[3]}');
  let ov = await yamlNow(p, 'outputs');
  check(/^  xxx: \$\{tasks\.scan\.std_errors\.xxx\}$/m.test(ov.y) && /^  pairs: \$\{tasks\.scan\.values\.zz_pairs\[3\]\}$/m.test(ov.y) && !(await sendOff(p)), 'a picked value and a typed reference should both be written', ov.y);
  check((await p.inputValue('#out-pairs-pick')) === '' && (await p.inputValue('#out-xxx-pick')) === '${tasks.scan.std_errors.xxx}', 'the picker should show the picked value, or that the value is typed');
  validFile('outputs-changed.qwl.yaml', ov.y);
  await refuses(p, '#out-yyy', '${tasks.scan.values.nope}', /scan does not measure nope/, 'an output');
  await refuses(p, '#out-yyy', '${tasks.nope.counts}', /there is no task named nope/, 'an output');
  await refuses(p, '#out-yyy', '${tasks.scan.counts}', /counts/, 'an output');
  await refuses(p, '#out-yyy', '${loop.index}', /repeat/, 'an output');
  await refuses(p, '#out-yyy', '${tasks.scan}', /incomplete/, 'an output');
  await type(p, '#out-yyy', '{"mean": "${tasks.scan.values.yyy}", "error": "${tasks.scan.std_errors.yyy}"}');
  ov = await yamlNow(p, 'outputs');
  check(/^  yyy:\n    mean: \$\{tasks\.scan\.values\.yyy\}\n    error: \$\{tasks\.scan\.std_errors\.yyy\}$/m.test(ov.y) && !(await sendOff(p)), 'an output typed as JSON should be saved as a mapping of values', ov.y);
  validFile('outputs-mapping.qwl.yaml', ov.y);
  await declines(p, '#out-yyy', '', /remove the output/, 'an output with no value');
  // names
  await declines(p, '#out-pairs-name', 'ZZ pairs', /small letter/, 'an output name');
  await declines(p, '#out-pairs-name', 'xxx', /already exists/, 'an output name');
  await type(p, '#out-pairs-name', 'zz');
  ov = await yamlNow(p, 'outputs');
  check(/\n    error: .*\n  zz: \$\{tasks\.scan\.values\.zz_pairs\[3\]\}\n  readout_counts: /.test(ov.y), 'renaming an output should keep its place', ov.y);
  // add
  const addOut = async (pick, name) => { if (pick !== null) await p.selectOption('#newoutput-pick', pick); await p.fill('#newoutput', name); await p.click('#addoutput button[type=submit]'); };
  await addOut(null, '');
  check(/Choose what the output shows/.test(await p.textContent('#outputerr')), 'a new output needs a value', await p.textContent('#outputerr'));
  await addOut('${tasks.readout.samples}', 'Bad name');
  check(/small letter/.test(await p.textContent('#outputerr')), 'a new output needs a valid name', await p.textContent('#outputerr'));
  await addOut('${tasks.readout.samples}', 'zz');
  check(/already exists/.test(await p.textContent('#outputerr')), 'a new output cannot take a name that is in use', await p.textContent('#outputerr'));
  await addOut('${tasks.readout.samples}', '');
  await addOut('${tasks.readout.samples}', '');
  await addOut('${tasks.scan.values.xxx}', '');
  await addOut('${tasks.readout.result}', 'raw');
  ov = await yamlNow(p, 'outputs');
  check(/^  readout_samples: \$\{tasks\.readout\.samples\}\n  readout_samples_2: \$\{tasks\.readout\.samples\}\n  scan_xxx: \$\{tasks\.scan\.values\.xxx\}\n  raw: \$\{tasks\.readout\.result\}$/m.test(ov.y) && !(await sendOff(p)),
    'a new output should be added at the end, named after its task and value unless a name is given', ov.y);
  validFile('outputs-added.qwl.yaml', ov.y);
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'outputs.png'), fullPage: true });
  // remove
  await p.click(ocard('readout_samples_2') + ' button[data-act="out-remove"]');
  check((await p.$(ocard('readout_samples_2'))) === null && (await p.$(ocard('readout_samples'))) !== null, 'removing an output should remove only that one');
  for (const k of await p.$$eval("[data-output-card]", els => els.map(e => e.dataset.outputCard))) await p.click(ocard(k) + ' button[data-act="out-remove"]');
  ov = await yamlNow(p, 'outputs');
  check(!/outputs/.test(ov.y) && /No outputs/.test(await p.textContent('#view')) && !(await sendOff(p)), 'removing every output should remove the outputs section', ov.y);
  validFile('outputs-none.qwl.yaml', ov.y);
  // what other kinds of task offer
  await fresh(p, 'feedforward', 'outputs');
  picks = await offers('#newoutput-pick');
  check(['${tasks.run.counts[0]}', '${tasks.run.counts[1]}', '${tasks.run.registers[0].out}', '${tasks.run.registers[0].bell}'].every(x => picks.includes(x)) && !picks.includes('${tasks.run.counts}') && !picks.includes('${tasks.run.registers[1].out}'),
    'a task that runs a list of circuits should offer each circuit by its index, with its own registers', picks);
  await fresh(p, 'feedback-search', 'outputs');
  picks = await offers('#newoutput-pick');
  check(['${tasks.search.iterations}', '${tasks.search.converged}', '${tasks.search.state.angle}', '${tasks.measure.values.z}', '${tasks.narrow.result}'].every(x => picks.includes(x)), 'a repeat should offer its state, and the tasks inside it their values', picks);
  await fresh(p, 'vqe', 'outputs');
  picks = await offers('#newoutput-pick');
  check(['${tasks.search.parameters}', '${tasks.search.value}', '${tasks.search.history}'].every(x => picks.includes(x)), 'a minimize task should offer its parameters, value and history', picks);
  await p.selectOption('#out-energy-pick', '${tasks.search.value}');
  validFile('outputs-vqe.qwl.yaml', (await yamlNow(p, 'outputs')).y);
  }

  if (want('verbs')) {
  // The other verbs: every field of every task has a control, and the settings that change from run to run can be edited
  const T = (...keys) => F('tasks', ...keys);
  const removeBtn = keys => `button[data-act="unset"][data-path='${JSON.stringify(['tasks', ...keys])}']`;
  const addRow = async (keys, text) => { const f = `form[data-act="row-add"][data-path='${JSON.stringify(['tasks', ...keys])}']`; await p.fill(f + ' input', text); await p.click(f + ' button[type=submit]');
    return p.$eval(f, el => el.nextElementSibling.textContent); };
  const offered = title => p.$$eval(`select[aria-label="Add a setting to ${title}"] option`, os => os.map(o => o.value));
  // the page's verdict on a workload changed by hand, for rules no control can break on its own
  const has = selector => p.evaluate(s => !!document.querySelector(s), selector);
  const says = (name, change) => p.evaluate(({ doc, change }) => { new Function('doc', change)(doc); return window.qwlBench.checks(doc).map(e => e.m).join(' | '); }, { doc: JSON.parse(JSON.stringify(seed[name].doc)), change });

  // every key of every task is on its card
  for (const name of Object.keys(seed)) {
    await fresh(p, name, 'tasks');
    const missing = await p.evaluate(doc => {
      const { OWN } = window.qwlBench, out = [], id = keys => 'f-' + keys.join('-').replace(/[^A-Za-z0-9_-]/g, '_');
      const walk = (tasks, path) => { for (const [tn, t] of Object.entries(tasks)) {
        const verb = Object.keys(OWN).find(v => v in t) || ['compute', 'launch', 'invoke'].find(v => v in t);
        for (const k of Object.keys(t)) { if ((OWN[verb] || []).includes(k)) continue;
          const at = id([...path, tn, k]); if (![...document.querySelectorAll('#view [id]')].some(el => el.id === at || el.id.startsWith(at + '-'))) out.push(`${tn}.${k}`); }
        if (t.repeat) walk(t.repeat, [...path, tn, 'repeat']); } };
      walk(doc.tasks, ['tasks']);
      return out; }, seed[name].doc);
    check(missing.length === 0, `${name}: every field of a task should have a control`, missing);
  }

  // minimize
  await fresh(p, 'vqe', 'tasks');
  check((await p.inputValue(T('search', 'initial'))) === '{"random":{"seed":3}}' && (await p.inputValue(T('search', 'optimizer', 'method'))) === 'COBYLA' && (await p.$eval(T('search', 'circuit'), el => el.selectedOptions[0].textContent)) === 'ansatz',
    'a minimize task should show its observable, circuit, starting point and optimizer');
  for (const k of ['minimize', 'circuit', 'initial']) check((await p.$(removeBtn(['search', k]))) === null, `minimize: ${k} cannot be removed, so it should have no Remove button`);
  await refuses(p, T('search', 'initial'), '[0, 0, 0]', /3 starting values for 4 parameters/, 'minimize initial');
  await refuses(p, T('search', 'initial'), '["abc", 0, 0, 0]', /a number or an expression such as pi\/2/, 'minimize initial');
  await refuses(p, T('search', 'initial'), '{"random": {"seed": 1.5}}', /seed of a random start is a whole number/, 'minimize initial');
  await refuses(p, T('search', 'initial'), '{"random": {"low": "junk"}}', /low of a random start is a number or an expression/, 'minimize initial');
  await refuses(p, T('search', 'initial'), '5', /a JSON list with a starting value for each of the 4 parameters/, 'minimize initial');
  await type(p, T('search', 'initial'), '[0, "pi/2", 0, 0.5]');
  await refuses(p, T('search', 'optimizer', 'max_iterations'), '0', /whole number of at least 1/, 'optimizer.max_iterations');
  await type(p, T('search', 'optimizer', 'max_iterations'), '50');
  await addSetting(p, 'search', ['optimizer', 'tolerance']);
  check(await sendOff(p), 'a setting just added and still empty should hold Send back');
  await refuses(p, T('search', 'optimizer', 'tolerance'), '${inputs.nope}', /a reference cannot be used here: type a number/, 'optimizer.tolerance');
  await type(p, T('search', 'optimizer', 'tolerance'), '1e-4');
  await addSetting(p, 'search', ['precision']);
  await refuses(p, T('search', 'precision'), '0', /a number above 0/, 'minimize precision');
  await refuses(p, T('search', 'precision'), '1/100', /a number above 0/, 'minimize precision');
  await type(p, T('search', 'precision'), '0.05');
  await addSetting(p, 'search', ['description']);
  await type(p, T('search', 'description'), 'Find the ground state');
  let vy = await yamlNow(p, 'tasks');
  check(/^    initial: \[0, pi\/2, 0, 0\.5\]$/m.test(vy.y) && /max_iterations: 50/.test(vy.y) && /tolerance: 0\.0001/.test(vy.y) && /^    precision: 0\.05$/m.test(vy.y) && /^    description: Find the ground state$/m.test(vy.y) && !(await sendOff(p)),
    'minimize: a starting point, optimizer settings, precision and a description should be written', vy.y);
  check(/^  search:\n    description: Find the ground state\n    minimize: hamiltonian\n    circuit: ansatz$/m.test(vy.y) && /max_iterations: 50\}\n    precision: 0\.05\n  confirm:/.test(vy.y), 'a new field of a task should be written where a person would put it, not last', vy.y);
  validFile('verbs-minimize.qwl.yaml', vy.y);
  for (const k of ['method', 'max_iterations', 'tolerance']) await p.click(removeBtn(['search', 'optimizer', k]));
  vy = await yamlNow(p, 'tasks');
  check(!/optimizer/.test(vy.y) && !(await sendOff(p)), 'removing every optimizer setting should remove the optimizer section', vy.y);
  validFile('verbs-minimize-bare.qwl.yaml', vy.y);
  check(/has no parameters to vary/.test(await says('vqe', "doc.circuits.flat = {qubits: 2, ops: [{h: 0}]}; doc.tasks.search.circuit = 'flat'; doc.tasks.search.initial = [];")), 'minimize: a circuit with no parameters should be refused');
  check(/(^| \| )search: circuit ansatz uses for or while loops/.test(await says('vqe', "doc.circuits.ansatz.ops.push({for: 2, do: [{h: 0}]});")), 'minimize: a circuit with loops should be refused');
  check(/a minimize task needs initial/.test(await says('vqe', 'delete doc.tasks.search.initial;')), 'minimize: a task without initial should be refused');
  check(/search, shots is not a field QWL has here/.test(await says('vqe', 'doc.tasks.search.shots = 100;')), 'a field of another verb should be refused');
  check(/a task has one of sample, estimate/.test(await says('vqe', "doc.tasks.confirm.sample = 'ansatz';")), 'a task with two verbs should be refused');
  check(/precision must be above 0/.test(await says('vqe', "doc.inputs = {p: 0}; doc.tasks.search.precision = '${inputs.p}';")), 'minimize: precision from an input that is out of range should be refused');
  check(/sweep says how the parameter values written under bind combine/.test(await says('bell', "doc.tasks.readout.sweep = 'grid';")), 'sweep with no parameter values should be refused');

  // repeat, with a compute task inside it
  await fresh(p, 'feedback-search', 'tasks');
  await refuses(p, T('search', 'max_iterations'), '0', /whole number of at least 1/, 'repeat max_iterations');
  await refuses(p, T('search', 'max_iterations'), '${inputs.tolerance}', /whole number of at least 1 \(input tolerance is /, 'repeat max_iterations from an input that is not a whole number');
  await type(p, T('search', 'max_iterations'), '12');
  check(await has(T('search', 'state', 'low')) && await has(T('search', 'update', 'angle')), 'each entry of a mapping should have its own box');
  await type(p, T('search', 'state', 'low'), 'pi/4');
  check(/small letter/.test(await addRow(['search', 'state'], 'Step Size')), 'a state entry with a bad name should be turned down with what to type');
  check(/low already exists/.test(await addRow(['search', 'state'], 'low')), 'a state entry that exists should be turned down');
  await addRow(['search', 'state'], 'step');
  await type(p, T('search', 'state', 'step'), '0.1');
  await addRow(['search', 'update'], 'extra');
  check(await sendOff(p) && /update sets extra, which state does not declare/.test(await errAt(p, T('search', 'update', 'extra'))), 'repeat: update of something state does not declare should be refused', await errText(p));
  await p.click(removeBtn(['search', 'update', 'extra']));
  await p.click(removeBtn(['search', 'until', 'below']));
  check(await sendOff(p) && /until holds value with one of below, at_most/.test(await errText(p)), 'repeat: until with a value and nothing to compare it with should be refused', await errText(p));
  await addSetting(p, 'search', ['until', 'at_most']);
  await type(p, T('search', 'until', 'at_most'), '0.01');
  await refuses(p, T('search', 'until', 'value'), 'error', /use a reference to a task result/, 'repeat until.value');
  await type(p, T('search', 'until', 'value'), '${tasks.narrow.result.error}');
  const inner = ['search', 'repeat', 'narrow'];
  check((await p.$(removeBtn([...inner, 'compute', 'python']))) === null, 'compute: the function cannot be removed, so it should have no Remove button');
  await refuses(p, T(...inner, 'compute', 'python'), 'not a function', /module:function, such as lib\.ising:report/, 'compute.python');
  await type(p, T(...inner, 'compute', 'python'), 'lib.search:golden');
  await type(p, T(...inner, 'args', 'target'), '0.25');
  await addSetting(p, 'narrow', ['resources', 'memory']);
  await refuses(p, T(...inner, 'resources', 'memory'), 'lots', /a size in M or G, such as 120G/, 'resources.memory');
  await type(p, T(...inner, 'resources', 'memory'), '4G');
  vy = await yamlNow(p, 'tasks');
  check(/^    max_iterations: 12$/m.test(vy.y) && /low: pi\/4/.test(vy.y) && /step: 0\.1/.test(vy.y) && /until: \{value: "\$\{tasks\.narrow\.result\.error\}", at_most: 0\.01\}/.test(vy.y) && /compute: \{python: lib\.search:golden\}/.test(vy.y)
    && /target: 0\.25/.test(vy.y) && /resources: \{memory: 4G\}/.test(vy.y) && !/extra/.test(vy.y) && !(await sendOff(p)), 'repeat and compute: state, until, the function, its arguments and resources should be written', vy.y);
  validFile('verbs-repeat.qwl.yaml', vy.y);
  await p.click(removeBtn(['search', 'state', 'angle']));
  check(await sendOff(p) && /update sets angle, which state does not declare/.test(await errText(p)), 'repeat: removing a state entry that update sets should be refused', await errText(p));
  await p.click('#undo');
  await p.click(removeBtn(['search', 'until', 'value'])); await p.click(removeBtn(['search', 'until', 'at_most']));
  vy = await yamlNow(p, 'tasks');
  check(!/until/.test(vy.y) && !(await sendOff(p)), 'repeat: removing both parts of until should remove it', vy.y);
  validFile('verbs-repeat-no-until.qwl.yaml', vy.y);
  check(/change_in|until holds/.test(await says('feedback-search', "doc.tasks.search.until = {change_in: '${tasks.narrow.result.error}', above: 1};")), 'repeat: change_in with anything but below should be refused');

  // execute: a list of circuits, each with its own settings
  await fresh(p, 'directed-execution', 'tasks');
  const e0 = ['run', 'execute', 0], e1 = ['run', 'execute', 1];
  const forTask = await offered('run');
  check(!forTask.includes('["randomizations"]') && !forTask.includes('["as"]') && forTask.includes('["meas_level"]') && forTask.includes('["dry_run"]'), 'a task that runs a list should not offer, for the task, what belongs inside each circuit', forTask);
  check(await has(T(...e0, 'randomizations')) && await has('select[aria-label="Add a setting to run, circuit 2"]'), 'each circuit of a list should show its own settings, and offer the others');
  await refuses(p, T(...e0, 'randomizations'), '0', /whole number of at least 1/, 'execute randomizations');
  await type(p, T(...e0, 'randomizations'), '8');
  await addSetting(p, 'run, circuit 1', ['shape']);
  await type(p, T(...e0, 'shape'), '2, 4');
  check(await sendOff(p) && /give randomizations or shape, not both/.test(await errAt(p, T(...e0, 'shape'))), 'execute: randomizations and shape together should be refused', await errText(p));
  await p.click(removeBtn([...e0, 'randomizations']));
  await addSetting(p, 'run, circuit 2', ['as']);
  check(await sendOff(p), 'a choice just added and not yet made should hold Send back');
  await p.selectOption(T(...e1, 'as'), { label: 'samplex' });
  check(await sendOff(p) && /samplex needs a boxed circuit, and plain is not boxed/.test(await errAt(p, T(...e1, 'as'))), 'execute: samplex for a circuit without boxes should be refused', await errText(p));
  await p.selectOption(T(...e1, 'as'), { label: 'circuit' });
  await addSetting(p, 'run, circuit 2', ['randomizations']);
  await type(p, T(...e1, 'randomizations'), '4');
  check(await sendOff(p) && /randomizations only applies to a boxed circuit/.test(await errAt(p, T(...e1, 'randomizations'))), 'execute: randomizations for a circuit that is not boxed should be refused', await errText(p));
  await p.click(removeBtn([...e1, 'randomizations']));
  await addSetting(p, 'run', ['meas_level']);
  await p.selectOption(T('run', 'meas_level'), { label: 'kerneled' });
  await addSetting(p, 'run', ['dry_run']);
  vy = await yamlNow(p, 'tasks');
  check(/- circuit: ghz\n +shape: \[2, 4\]\n/.test(vy.y) && /- circuit: plain\n +as: circuit\n/.test(vy.y) && /^    meas_level: kerneled$/m.test(vy.y) && /^    dry_run: true$/m.test(vy.y) && !(await sendOff(p)),
    'execute: settings of each circuit and of the task should be written, and a circuit named alone should become an entry', vy.y);
  validFile('verbs-execute-list.qwl.yaml', vy.y);
  await p.click(removeBtn([...e1, 'as']));
  vy = await yamlNow(p, 'tasks');
  check(/- circuit: plain\n    shots/.test(vy.y) && !(await sendOff(p)), 'execute: removing the last setting of a circuit should keep the circuit', vy.y);
  validFile('verbs-execute-list-2.qwl.yaml', vy.y);
  check(/belongs inside each entry/.test(await says('directed-execution', 'doc.tasks.run.randomizations = 4;')), 'execute: a per-circuit setting on a task that runs a list should be refused');
  check(/there is no circuit named nope/.test(await says('directed-execution', "doc.tasks.run.execute[1] = 'nope';")), 'execute: a circuit that does not exist should be refused');

  // execute one circuit, calibrate, and needs
  await fresh(p, 'calibrated', 'tasks');
  check((await p.inputValue(T('tune', 'calibrate'))) !== '' && (await p.$(removeBtn(['tune', 'calibrate']))) === null, 'calibrate: what is calibrated should be shown, with no Remove button');
  await addSetting(p, 'run', ['as']);
  await p.selectOption(T('run', 'as'), { label: 'circuit' });
  check(await sendOff(p) && /randomizations only applies to a boxed circuit run as a samplex: remove it, or choose auto or samplex/.test(await errAt(p, T('run', 'randomizations'))), 'execute: randomizations for a circuit run as a plain circuit should be refused', await errText(p));
  await p.selectOption(T('run', 'as'), { label: 'samplex' });
  await addSetting(p, 'run', ['chunk_size']);
  await refuses(p, T('run', 'chunk_size'), '0', /whole number of at least 1/, 'execute chunk_size');
  await type(p, T('run', 'chunk_size'), '4');
  await addSetting(p, 'run', ['dry_run']);
  check(await sendOff(p) && /run: IBM runs dry runs in job and batch modes only: change the mode on the Target tab/.test(await errAt(p, T('run', 'dry_run'))), 'a dry run of one task in session mode should be refused at the task', await errText(p));
  await p.click(removeBtn(['run', 'dry_run']));
  check(await p.evaluate(s => { const b = document.querySelector(s); return !!b && b.textContent.trim() === 'tune' && b.getAttribute('aria-pressed') === 'true'; }, T('run', 'needs') + ' button'), 'needs should show the other tasks, with the ones needed switched on');
  await addSetting(p, 'tune', ['needs']);
  await p.click(T('tune', 'needs') + ' button');
  check(await sendOff(p) && /wait for each other/.test(await errText(p)), 'two tasks that need each other should be refused', await errText(p));
  await p.click(T('tune', 'needs') + ' button');
  vy = await yamlNow(p, 'tasks');
  check(/^    as: samplex$/m.test(vy.y) && /^    chunk_size: 4$/m.test(vy.y) && /^    needs: \[\]$/m.test(vy.y) && !(await sendOff(p)), 'execute: as, chunk_size and an emptied needs should be written', vy.y);
  validFile('verbs-execute.qwl.yaml', vy.y);
  check(/an execute task needs shots/.test(await says('calibrated', 'delete doc.tasks.run.shots;')), 'execute: a task without shots should be refused');
  check((await says('calibrated', "doc.tasks.plan = {compute: {python: 'lib.plan:shots'}}; doc.tasks.run.shots = '${tasks.plan.result}';")) === '', 'shots set by another task’s result should be accepted', await says('calibrated', "doc.tasks.plan = {compute: {python: 'lib.plan:shots'}}; doc.tasks.run.shots = '${tasks.plan.result}';"));

  // learn_noise
  await fresh(p, 'noise-learning', 'tasks');
  await p.click(T('learn', 'learn_noise') + ' button');
  check(await sendOff(p) && /choose at least one circuit/.test(await errText(p)), 'learn_noise: no circuit should be refused', await errText(p));
  await p.click(T('learn', 'learn_noise') + ' button');
  vy = await yamlNow(p, 'tasks');
  check(vy.marked === 0, 'learn_noise: choosing the same circuit again should leave the workload as it was', vy.y);
  await addSetting(p, 'learn', ['implementation']);
  await p.selectOption(T('learn', 'implementation'), { label: 'server' });
  check(await sendOff(p) && /server-side noise learner does not run on a simulator/.test(await errAt(p, T('learn', 'implementation'))), 'learn_noise: the server-side learner on a simulator should be refused', await errText(p));
  await p.selectOption(T('learn', 'implementation'), { label: 'client' });
  await type(p, T('amplified', 'execute', 0, 'samplex_arguments', 'noise_scales'), '0.25');
  vy = await yamlNow(p, 'tasks');
  check(/^    implementation: client$/m.test(vy.y) && /samplex_arguments: \{noise_scales: 0\.25\}/.test(vy.y) && !(await sendOff(p)), 'learn_noise and execute: implementation and a samplex argument should be written', vy.y);
  validFile('verbs-learn.qwl.yaml', vy.y);
  check(/noise learning works on twirled boxes, and circuit plain has none/.test(await says('directed-execution', "doc.tasks.learn = {learn_noise: 'plain'};")), 'learn_noise: a circuit without boxes should be refused');
  check(/inject_noise_targets: none/.test(await says('noise-learning', "doc.circuits.ghz.boxing.inject_noise_targets = 'none';")), 'learn_noise: boxing that injects no noise should be refused');

  // launch
  await fresh(p, 'native-solver', 'tasks');
  check(await p.evaluate(s => { const el = document.querySelector(s); return !!el && el.value === '--bits=${task.dir}/bits.txt'; }, T('solve', 'launch', 1)) && (await p.$(removeBtn(['solve', 'launch']))) === null, 'launch: each argument should have its own box, and the command no Remove button');
  await type(p, T('solve', 'launch', 3), '--h=0.9');
  await addRow(['solve', 'launch'], '--verbose');
  await p.click(removeBtn(['solve', 'launch', 2]));
  check(/ends in \.npy, \.json, \.pkl or \.txt/.test(await addRow(['solve', 'files'], 'notes.md')), 'launch: a file of another kind should be turned down with what to type');
  await addRow(['solve', 'files'], 'notes.txt');
  await type(p, T('solve', 'files', 'notes.txt'), 'hello');
  await addSetting(p, 'solve', ['env']);
  await addRow(['solve', 'env'], 'OMP_NUM_THREADS');
  check(await sendOff(p) && /give each variable some text/.test(await errText(p)), 'launch: an environment variable with no value should be refused', await errText(p));
  await type(p, T('solve', 'env', 'OMP_NUM_THREADS'), '4');
  await refuses(p, T('solve', 'timeout'), '10 minutes', /a number of seconds, or a time such as 90s, 30m/, 'launch timeout');
  await type(p, T('solve', 'timeout'), '15m');
  await p.selectOption(T('solve', 'capture'), { label: 'text' });
  await addSetting(p, 'solve', ['mpi']);
  await addSetting(p, 'solve', ['resources', 'nodes']);
  await type(p, T('solve', 'resources', 'nodes'), '2');
  vy = await yamlNow(p, 'tasks');
  check(/launch:\n +- native\/tfim_solver\n +- "--bits=\$\{task\.dir\}\/bits\.txt"\n +- "--h=0\.9"\n +- "--verbose"\n/.test(vy.y) && /notes\.txt: hello/.test(vy.y) && /env: \{OMP_NUM_THREADS: "4"\}/.test(vy.y) && /^    timeout: 15m$/m.test(vy.y)
    && /^    capture: text$/m.test(vy.y) && /^    mpi: true$/m.test(vy.y) && /resources: \{nodes: 2\}/.test(vy.y) && !(await sendOff(p)), 'launch: the command, files, environment, timeout, capture, mpi and resources should be written', vy.y);
  validFile('verbs-launch.qwl.yaml', vy.y);
  for (const i of [3, 2, 1, 0]) await p.click(removeBtn(['solve', 'launch', i]));
  check(await sendOff(p) && /give the program, then each argument/.test(await errText(p)), 'launch: an empty command should be refused', await errText(p));
  check(/at most 24 hours/.test(await says('native-solver', "doc.runtime = {type: 'managed_workflow'}; doc.tasks.solve.resources = {walltime: '2d'};")), 'a managed workflow job longer than 24 hours should be refused');
  check(/each job on one node/.test(await says('native-solver', "doc.runtime = {type: 'managed_workflow'}; doc.tasks.solve.mpi = true; doc.tasks.solve.resources = {nodes: 2};")), 'a managed workflow MPI job on two nodes should be refused');

  // invoke
  await fresh(p, 'catalog-function', 'tasks');
  await refuses(p, T('solve', 'invoke'), 'optimizer', /a function in the catalog is named provider\/title/, 'invoke');
  await addSetting(p, 'solve', ['service']);
  await p.selectOption(T('solve', 'service'), { label: 'managed_workflow' });
  check(!(await sendOff(p)), 'invoke: a title alone should be accepted for a managed workflow', await errText(p));
  await refuses(p, T('solve', 'invoke'), 'two words', /provider\/title for a function in the catalog/, 'invoke');
  await type(p, T('solve', 'invoke'), 'my-optimizer');
  await type(p, T('solve', 'args', 'problem_type'), 'spin');
  await type(p, T('solve', 'args', 'options'), '{"shots": 100}');
  vy = await yamlNow(p, 'tasks');
  check(/^    invoke: my-optimizer$/m.test(vy.y) && /^    service: managed_workflow$/m.test(vy.y) && /problem_type: spin/.test(vy.y) && /options: \{shots: 100\}/.test(vy.y) && !(await sendOff(p)), 'invoke: the function, its service and its arguments should be written', vy.y);
  validFile('verbs-invoke.qwl.yaml', vy.y);

  // sample: a dry run needs a place that can price it
  await fresh(p, 'bell', 'tasks');
  await addSetting(p, 'readout', ['dry_run']);
  check(await sendOff(p) && /readout: A dry run prices a job on an IBM backend/.test(await errAt(p, T('readout', 'dry_run'))), 'a dry run of one task on the ideal simulator should be refused at the task', await errText(p));
  await p.selectOption(T('readout', 'dry_run'), { label: 'off' });
  check(!(await sendOff(p)), 'a dry run switched off should be accepted', await errText(p));
  }

  if (want('circuits')) {
  // The settings of a circuit: its sizes and registers, description, measure_all, compilation and boxing, and the source of a circuit that comes from elsewhere
  const C = (...keys) => F('circuits', ...keys);
  const cRemove = keys => `button[data-act="unset"][data-path='${JSON.stringify(['circuits', ...keys])}']`;
  const cAdd = (cn, keys) => p.selectOption(`select[aria-label="Add a setting to circuit ${cn}"]`, JSON.stringify(keys));
  const cOffered = cn => p.$$eval(`select[aria-label="Add a setting to circuit ${cn}"] option`, os => os.map(o => o.value));
  const regForm = keys => `button[data-act="reg-form"][data-path='${JSON.stringify(['circuits', ...keys])}']`;
  const regAdd = async (keys, text) => { const f = `form[data-act="row-add"][data-path='${JSON.stringify(['circuits', ...keys])}']`; await p.fill(f + ' input', text); await p.click(f + ' button[type=submit]');
    return p.$eval(f, el => el.nextElementSibling.textContent); };
  const drawn = cn => p.evaluate(n => { const el = document.querySelector(`[data-circuit="${n}"]`);
    return { svg: !!el.querySelector('svg'), rows: [...el.querySelectorAll('svg .qname')].map(t => t.textContent), meas: el.querySelectorAll('svg .meas').length, facts: el.querySelector('.facts-inline').textContent, text: el.textContent }; }, cn);
  const has = selector => p.evaluate(s => !!document.querySelector(s), selector);
  const says = (name, change) => p.evaluate(({ doc, change }) => { new Function('doc', change)(doc); return window.qwlBench.checks(doc).map(e => e.m).join(' | '); }, { doc: JSON.parse(JSON.stringify(seed[name].doc)), change });
  const fact = label => p.evaluate(l => { const dt = [...document.querySelectorAll('#facts dt')].find(x => x.textContent === l); return dt ? dt.nextElementSibling.textContent : null; }, label);

  // every setting of every circuit is on its card
  for (const name of Object.keys(seed)) {
    await fresh(p, name, 'circuit');
    const missing = await p.evaluate(doc => {
      const out = [], id = keys => 'f-' + keys.join('-').replace(/[^A-Za-z0-9_-]/g, '_');
      for (const [cn, c] of Object.entries(doc.circuits || {})) for (const [k, v] of Object.entries(c)) {
        if (k === 'ops' || k === 'parameters') continue;
        const paths = v && typeof v === 'object' && !Array.isArray(v) ? Object.keys(v).map(x => ['circuits', cn, k, x]) : [['circuits', cn, k]];
        for (const path of paths) if (!document.getElementById(id(path))) out.push(path.join('.'));
      }
      return out;
    }, seed[name].doc);
    check(missing.length === 0, `${name}: every setting of every circuit should have a control`, missing);
    check((await p.$$('#view .circ')).length === Object.keys(seed[name].doc.circuits || {}).length, `${name}: every circuit should have its card`);
  }

  // the number of qubits: one number
  await fresh(p, 'bell', 'circuit');
  let d0 = await drawn('bell');
  check(d0.svg && d0.rows.length === 2 && d0.meas === 2 && /^2 qubits · /.test(d0.facts) && /Run by readout\./.test(d0.text), 'bell: the card should draw the circuit, say its size and which task runs it', d0);
  check((await cOffered('bell')).join(' ') === ['', '["description"]', '["clbits"]', '["measure_all"]', ...Object.keys(await p.evaluate(() => window.qwlBench.CAT.circuit.transpile.fields)).map(k => `["transpile","${k}"]`),
    ...Object.keys(await p.evaluate(() => window.qwlBench.CAT.circuit.boxing.fields)).map(k => `["boxing","${k}"]`)].join(' '), 'bell: a circuit written as gates should be offered description, clbits, measure_all, and every compilation and boxing setting', await cOffered('bell'));
  check((await p.$(cRemove(['bell', 'qubits']))) === null, 'bell: qubits should have no Remove button');
  await type(p, C('bell', 'qubits'), '3');
  let cy = await yamlNow(p, 'circuit');
  d0 = await drawn('bell');
  check(/^  bell:\n    qubits: 3\n/m.test(cy.y) && cy.marked === 1 && d0.rows.length === 3 && d0.meas === 3 && (await fact('Qubits')) === '3', 'bell: typing 3 qubits should write it, draw three wires and measure all three', [cy.y, d0]);
  validFile('circuit-qubits.qwl.yaml', cy.y);
  await refuses(p, C('bell', 'qubits'), '0', /a whole number of at least 1/, 'bell qubits');
  await refuses(p, C('bell', 'qubits'), 'two', /a whole number of at least 1/, 'bell qubits');
  await type(p, C('bell', 'qubits'), '1');
  d0 = await drawn('bell');
  check(await sendOff(p), 'bell: fewer qubits than the gates use should disable Send');
  check(!d0.svg && /operation 2: it uses qubit 1, and the circuit has only qubit 0: give qubits at least 2, or ask Claude to change the gates\./.test(d0.text) && /The drawing comes back/.test(d0.text), 'bell: fewer qubits than the gates use should say which gate, and what to type', d0.text);
  await type(p, C('bell', 'qubits'), '5000');
  d0 = await drawn('bell');
  check(!d0.svg && /too large to draw/.test(d0.text) && (await fact('Qubits')) === '5000' && !(await sendOff(p)), 'bell: a very large circuit should be described, not drawn', d0.text);
  await type(p, C('bell', 'qubits'), '2');

  // named registers
  await p.click(regForm(['bell', 'qubits']));
  cy = await yamlNow(p, 'circuit');
  d0 = await drawn('bell');
  check(/^    qubits: \{q: 2\}$/m.test(cy.y) && d0.svg && d0.rows.join(' ') === 'q[0] q[1]' && await has(C('bell', 'qubits', 'q')), 'bell: naming the registers should write one register named q, and keep the drawing', [cy.y, d0.rows]);
  validFile('circuit-named.qwl.yaml', cy.y);
  check(/starts with a small letter/.test(await regAdd(['bell', 'qubits'], 'Anc')), 'a register name with a capital should be refused, with the rule');
  await regAdd(['bell', 'qubits'], 'anc');
  cy = await yamlNow(p, 'circuit');
  d0 = await drawn('bell');
  check(/^    qubits: \{q: 2, anc: 1\}$/m.test(cy.y) && d0.rows.join(' ') === 'q[0] q[1] anc[0]' && d0.meas === 3, 'bell: a new register should start with one qubit, and be drawn', [cy.y, d0.rows]);
  validFile('circuit-registers.qwl.yaml', cy.y);
  await refuses(p, C('bell', 'qubits', 'anc'), '0', /the register anc needs a whole number of at least 1/, 'a register of no qubits');
  await type(p, C('bell', 'qubits', 'anc'), '2');
  check((await p.textContent(regForm(['bell', 'qubits']))).trim() === 'Use one number: 4 qubits', 'named registers whose gates use numbers should offer one number instead', await p.textContent(regForm(['bell', 'qubits'])));
  await p.click(cRemove(['bell', 'qubits', 'q']));
  await p.click(cRemove(['bell', 'qubits', 'anc']));
  check(await sendOff(p) && /add at least one register, or use one number instead/.test(await p.textContent('[data-circuit="bell"]')), 'bell: no registers at all should be refused, with what to do');
  await p.click('#undo'); await p.click('#undo');
  await p.click(regForm(['bell', 'qubits']));
  cy = await yamlNow(p, 'circuit');
  check(/^    qubits: 4$/m.test(cy.y), 'bell: going back to one number should write the total', cy.y);

  // registers the gates name
  await fresh(p, 'feedforward', 'circuit');
  check(!(await has(regForm(['teleport', 'qubits']))) && /The gates use these register names, so the qubits stay in named registers\./.test(await p.textContent('[data-circuit="teleport"]')), 'teleport: registers the gates name cannot be turned into one number, and the card should say why');
  await type(p, C('teleport', 'qubits', 'link'), '1');
  check(await sendOff(p) && /it uses link\[1\], and the register link has 1 bit: give link at least 2, or ask Claude to change the gates\./.test(await p.textContent('[data-circuit="teleport"]')), 'teleport: a register smaller than the gates need should be refused, with what to type', await p.textContent('#errs'));
  await type(p, C('teleport', 'qubits', 'link'), '3');
  cy = await yamlNow(p, 'circuit');
  d0 = await drawn('teleport');
  check(/^    qubits: \{msg: 1, link: 3\}$/m.test(cy.y) && d0.rows.join(' ') === 'msg[0] link[0] link[1] link[2]' && !(await sendOff(p)), 'teleport: a larger register should be written and drawn', [cy.y, d0.rows]);
  validFile('circuit-teleport.qwl.yaml', cy.y);
  await p.click(cRemove(['teleport', 'qubits', 'msg']));
  check(await sendOff(p) && /it uses the register msg, and qubits has link: add a register named msg to qubits, or ask Claude to change the gates\./.test(await p.textContent('#errs')), 'teleport: removing a register the gates use should be refused, with what to do', await p.textContent('#errs'));
  await p.click('#undo');
  await p.click(cRemove(['teleport', 'clbits']));
  check(await sendOff(p) && /it measures into classical bits, and the circuit has none: add clbits/.test(await p.textContent('#errs')), 'teleport: removing the classical bits its measurements use should be refused', await p.textContent('#errs'));
  await p.click('#undo');
  await type(p, C('teleport', 'clbits', 'out'), '2');
  cy = await yamlNow(p, 'circuit');
  validFile('circuit-clbits.qwl.yaml', cy.y);

  // OpenQASM text
  check(await p.$eval(C('ghz', 'qasm3'), el => el.tagName === 'TEXTAREA' && el.value.startsWith('OPENQASM 3.0;\n')) && (await p.$(cRemove(['ghz', 'qasm3']))) === null, 'a circuit written as OpenQASM should show its program in a box of several lines, with no Remove button');
  check(/not drawn here/.test((await drawn('ghz')).text) && !(await cOffered('ghz')).some(v => ['["qubits"]', '["clbits"]', '["args"]', '["index"]'].includes(v)), 'a circuit written as OpenQASM is not drawn, and is not offered qubits, classical bits, arguments or an index', await cOffered('ghz'));
  await p.fill(C('ghz', 'qasm3'), 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\nh q[0];\ncx q[0], q[1];\nc = measure q;');
  await p.dispatchEvent(C('ghz', 'qasm3'), 'change');
  cy = await yamlNow(p, 'circuit');
  check(cy.y.includes('qasm3: "OPENQASM 3.0;\\ninclude \\"stdgates.inc\\";\\nqubit[2] q;\\nbit[2] c;\\nh q[0];\\ncx q[0], q[1];\\nc = measure q;\\n"'), 'an edited OpenQASM program should be written with its lines', cy.y);
  validFile('circuit-qasm.qwl.yaml', cy.y);
  await p.fill(C('ghz', 'qasm3'), '  ');
  await p.dispatchEvent(C('ghz', 'qasm3'), 'change');
  check(await sendOff(p) && /type an OpenQASM 3 program/.test(await p.textContent('[data-circuit="ghz"]')), 'an empty OpenQASM program should be refused');

  // classical bits, a description and measure_all, added and removed
  await fresh(p, 'estimate', 'circuit');
  await cAdd('ansatz', ['clbits']);
  await cAdd('ansatz', ['description']);
  check(await sendOff(p) && /type a line on what the circuit is for/.test(await errAt(p, C('ansatz', 'description'))), 'a new description should have to be typed before it is sent');
  await type(p, C('ansatz', 'description'), 'Two layers of rotations');
  await cAdd('ansatz', ['measure_all']);
  cy = await yamlNow(p, 'circuit');
  d0 = await drawn('ansatz');
  check(/^  ansatz:\n    description: Two layers of rotations\n    qubits: 4\n    clbits: 1\n    parameters:\n/m.test(cy.y) && /\n    measure_all: true\n/.test(cy.y) && d0.meas === 4, 'new settings of a circuit should be written where a person would put them, and measure_all drawn', [cy.y, d0.meas]);
  validFile('circuit-settings.qwl.yaml', cy.y);
  await p.selectOption(C('ansatz', 'measure_all'), { label: 'off' });
  cy = await yamlNow(p, 'circuit');
  check(/measure_all: false/.test(cy.y) && (await drawn('ansatz')).meas === 0, 'measure_all switched off should be written, and the measurements not drawn', cy.y);
  for (const k of ['measure_all', 'clbits', 'description']) await p.click(cRemove(['ansatz', k]));
  check(await p.$eval('#reset', b => b.disabled), 'removing the settings that were added should leave the circuit as it was');
  check(/measures nothing, so sampling it returns nothing: switch on measure_all/.test(await says('bell', 'doc.circuits.bell.ops.pop();')), 'a sampled circuit that measures nothing should be refused, with what to switch on');
  check((await says('bell', 'doc.circuits.bell.ops.pop(); doc.circuits.bell.measure_all = true;')) === '', 'measure_all should count as a measurement');

  // compilation
  await fresh(p, 'bell', 'circuit');
  await cAdd('bell', ['transpile', 'optimization_level']);
  await p.selectOption(C('bell', 'transpile', 'optimization_level'), { label: '3' });
  await cAdd('bell', ['transpile', 'initial_layout']);
  await refuses(p, C('bell', 'transpile', 'initial_layout'), 'a, b', /whole numbers, separated by commas/, 'circuit initial_layout');
  await type(p, C('bell', 'transpile', 'initial_layout'), '1, 0');
  await cAdd('bell', ['transpile', 'approximation_degree']);
  await refuses(p, C('bell', 'transpile', 'approximation_degree'), '2', /a number of at least 0 and at most 1/, 'circuit approximation_degree');
  await type(p, C('bell', 'transpile', 'approximation_degree'), '0.9');
  await cAdd('bell', ['transpile', 'skip']);
  cy = await yamlNow(p, 'circuit');
  check(/\n    transpile:\n      skip: true\n      optimization_level: 3\n      initial_layout: \[1, 0\]\n      approximation_degree: 0\.9\n/.test(cy.y), 'compilation settings of a circuit should be written in the order of the catalog', cy.y);
  validFile('circuit-transpile.qwl.yaml', cy.y);
  for (const k of ['skip', 'optimization_level', 'initial_layout', 'approximation_degree']) await p.click(cRemove(['bell', 'transpile', k]));
  check(await p.$eval('#reset', b => b.disabled), 'removing every compilation setting should remove the section');

  // boxing, and the tasks that need it
  await fresh(p, 'directed-execution', 'circuit');
  await cAdd('plain', ['boxing', 'remove_barriers']);
  await p.selectOption(C('plain', 'boxing', 'remove_barriers'), { label: 'never' });
  await cAdd('plain', ['boxing', 'enable_gates']);
  cy = await yamlNow(p, 'circuit');
  check(/\n    boxing: \{enable_gates: true, remove_barriers: never\}\n/.test(cy.y), 'boxing settings should be written, in the order of the catalog', cy.y);
  validFile('circuit-boxing.qwl.yaml', cy.y);
  for (const k of ['enable_gates', 'enable_measures', 'twirling_group']) await p.click(cRemove(['ghz', 'boxing', k]));
  check(await sendOff(p) && /run, circuit 1: randomizations only applies to a boxed circuit/.test(await p.textContent('#errs')), 'removing the boxing of a circuit that a task runs with randomizations should be refused', await p.textContent('#errs'));
  await fresh(p, 'noise-learning', 'circuit');
  await p.selectOption(C('ghz', 'boxing', 'inject_noise_targets'), { label: 'none' });
  check(await sendOff(p) && /inject_noise_targets: none, so there is no noise to learn/.test(await p.textContent('#errs')), 'boxing that marks no noise should be refused for a circuit whose noise is learned', await p.textContent('#errs'));

  // a circuit built by a Python function
  await fresh(p, 'diagonalization', 'circuit');
  check(/built by a Python function, so it is not drawn here/.test((await drawn('evolve')).text) && (await p.$(cRemove(['evolve', 'python']))) === null, 'a circuit from Python is not drawn, and its function has no Remove button');
  check(!(await cOffered('evolve')).some(v => ['["qubits"]', '["clbits"]', '["index"]'].includes(v)) && (await cOffered('evolve')).includes('["measure_all"]'), 'a circuit from Python is not offered qubits, classical bits or an index', await cOffered('evolve'));
  await refuses(p, C('evolve', 'python'), 'build', /a Python function as module:function/, 'circuit python');
  await type(p, C('evolve', 'python'), 'lib.ising:other_circuit');
  await type(p, C('evolve', 'args', 'sites'), '6');
  await regAdd(['evolve', 'args'], 'depth');
  await type(p, C('evolve', 'args', 'depth'), '2');
  cy = await yamlNow(p, 'circuit');
  check(/\n    python: lib\.ising:other_circuit\n    args: \{sites: 6, j: "\$\{inputs\.j\}", h: "\$\{inputs\.h\}", depth: 2\}\n/.test(cy.y), 'the function and arguments of a Python circuit should be written', cy.y);
  validFile('circuit-python.qwl.yaml', cy.y);

  // rules no control can break on its own
  check(/is written in more than one way \(ops and qasm3\): keep one/.test(await says('bell', "doc.circuits.bell.qasm3 = 'OPENQASM 3.0;';")), 'a circuit written in two ways should be refused');
  check(/only a circuit written as gates has qubits, and this one is built by a Python function: remove it/.test(await says('diagonalization', 'doc.circuits.evolve.qubits = 2;')), 'qubits on a circuit from Python should be refused');
  check(/args does not apply to a circuit written as gates: remove it/.test(await says('bell', 'doc.circuits.bell.args = {a: 1};')), 'arguments on a circuit written as gates should be refused');
  check(/operation 2: cnot is not a gate QWL has/.test(await says('bell', 'doc.circuits.bell.ops[1] = {cnot: [0, 1]};')), 'a gate QWL does not have should be refused');
  check(/the gate cx is given the same qubit twice/.test(await says('bell', 'doc.circuits.bell.ops[1] = {cx: [0, 0]};')), 'a gate on the same qubit twice should be refused');
  check(/the gate rz takes 1 angle, and here it has 0/.test(await says('bell', 'doc.circuits.bell.ops[1] = {rz: 0};')), 'a gate with too few angles should be refused');
  check(/theta is not a parameter of this circuit: add it to the circuit's parameters/.test(await says('bell', "doc.circuits.bell.ops[1] = {'rz(theta)': 0};")), 'an angle that uses an undeclared parameter should be refused');
  check(/pi pi cannot be read as an angle/.test(await says('bell', "doc.circuits.bell.ops[1] = {'rz(pi pi)': 0};")), 'an angle that is not an expression should be refused');
  check((await says('bell', "doc.circuits.bell.ops[1] = {'rz(2 * (pi + 1) / 3 - 0.5 ** 2)': 0};")) === '', 'an angle written with numbers, pi, operators and brackets should be accepted');
  check(/phi\[2\] does not exist: phi has 2 parameters, phi\[0\] to phi\[1\]/.test(await says('estimate', "doc.circuits.ansatz.ops[3] = {'rzz(phi[2])': [1, 2]};")), 'an entry beyond the end of a vector should be refused');
  check(/no gate uses the parameter extra, so a run cannot give it a value: remove it/.test(await says('estimate', "doc.circuits.ansatz.parameters.push('extra'); doc.tasks.energy.bind.extra = 0.1;")), 'a parameter no gate uses should be refused');
  check(/no gate uses phi\[2\], and a run gives a value to each parameter of phi/.test(await says('estimate', 'doc.circuits.ansatz.parameters[1].length = 3; doc.tasks.energy.bind.phi = [0.4, 0.8, 0.1];')), 'a vector longer than the gates use should be refused');
  check(/its gates use input nope, which does not exist: add it on the Inputs tab/.test(await says('bell', "doc.circuits.bell.ops[1] = {'rz(${inputs.nope})': 0};")), 'a gate that uses an input that is not there should be refused');
  check(/an angle takes a number, and input word is abc/.test(await says('bell', "doc.inputs = {word: 'abc'}; doc.circuits.bell.ops[1] = {'rz(${inputs.word})': 0};")), 'an angle from a text input should be refused');
  check(/for takes a whole number of rounds, and input rounds is 2\.5/.test(await says('active-correction', 'doc.inputs.rounds = 2.5;')), 'a loop count from an input that is not a whole number should be refused');
  check(/Circuits bell → twin → bell use each other in a circle/.test(await says('bell', "doc.circuits.twin = {qubits: '${circuits.bell}', ops: [{h: 0}]}; doc.circuits.bell.qubits = '${circuits.twin}';")), 'circuits that use each other in a circle should be refused');
  const condSays = await says('bell', "doc.circuits.bell.clbits = 1; doc.circuits.bell.ops.splice(1, 0, {if: 'c[0] = 1', then: [{x: 1}]});");
  check(/the condition c\[0\] = 1 must look like c\[0\] == 1/.test(condSays), 'a condition that cannot be read should be refused', condSays);
  check(/operation 2, then 1: it uses qubit 7/.test(await says('bell', "doc.circuits.bell.clbits = 1; doc.circuits.bell.ops.splice(1, 0, {if: 'c[0] == 1', then: [{x: 7}]});")), 'a gate inside a branch should be checked, and its place given');
  check(/is written with box operations, which only execute and learn_noise run/.test(await says('bell', 'doc.circuits.bell.ops = [{box: [{h: 0}]}, "measure_all"];')), 'a sampled circuit written with boxes should be refused');
  check(/uses for or while loops, which only sample and execute run/.test(await says('estimate', 'doc.circuits.ansatz.ops = [{for: 2, do: doc.circuits.ansatz.ops}];')), 'an estimated circuit with a loop should be refused');
  // the qubits of a measurement, written as numbers, stay numbers in the YAML
  const my = await p.evaluate(doc => { const c = doc.circuits.bell; c.clbits = 2; c.ops = [{ h: 0 }, { measure: { 0: 0, 1: 1 } }]; return { y: window.qwlBench.toYAML(doc), errs: window.qwlBench.checks(doc).length }; }, JSON.parse(JSON.stringify(seed.bell.doc)));
  check(/- measure: \{0: 0, 1: 1\}/.test(my.y) && my.errs === 0, 'the qubits of a measurement written as numbers should stay numbers in the YAML', my.y);
  validFile('circuit-measure.qwl.yaml', my.y);

  // the parameters of a circuit: a new name goes into the gates and into the values that tasks give
  const par = (cn, i) => `#par-${cn}-${i}`;
  const parSays = (cn, i) => p.$eval(par(cn, i), el => el.closest('.prow').querySelector('.fielderr.live').textContent);
  const parNames = cn => p.$$eval(`[data-params="${cn}"] input[data-act="param-name"]`, els => els.map(e => e.value));
  const parRemove = (cn, i) => `button[data-act="param-remove"][data-circuit="${cn}"][data-i="${i}"]`;
  // a workload as it would arrive with something wrong in it: put in as an unsent draft
  const arrives = async (name, tab, change) => { await fresh(p, name, tab); const doc = JSON.parse(JSON.stringify(seed[name].doc)); change(doc);
    await p.evaluate(({ name, doc }) => localStorage.setItem('qwl-draft:' + name, JSON.stringify({ base_version: 1, doc })), { name, doc });
    await show(p, Object.keys(seed).find(n => n !== name)); await show(p, name); await p.click('#tab-' + tab); };
  for (const name of Object.keys(seed)) {
    await fresh(p, name, 'circuit');
    for (const [cn, c] of Object.entries(seed[name].doc.circuits || {})) {
      const want = (c.parameters || []).map(q => (typeof q === 'string' ? q : q.vector));
      check(JSON.stringify(await parNames(cn).catch(() => [])) === JSON.stringify(want), `${name}: every parameter of ${cn} should have a box for its name`, await parNames(cn).catch(() => []));
      check(!(await has(`button[data-act="param-remove"][data-circuit="${cn}"]`)), `${name}: a parameter that a gate uses should not be offered for removal`);
    }
    // in a drawing, a gate with a long angle does not run into the gate after it
    const over = await p.$$eval('#view .circ svg', svgs => svgs.flatMap(svg => { const bs = [...svg.querySelectorAll('rect.gatebox, rect.meas')].map(r => ({ x: +r.getAttribute('x'), y: +r.getAttribute('y'), w: +r.getAttribute('width') })).sort((a, b) => a.y - b.y || a.x - b.x);
      return bs.filter((b, i) => i && bs[i - 1].y === b.y && bs[i - 1].x + bs[i - 1].w > b.x).map(b => `at ${b.x}, ${b.y}`); }));
    check(over.length === 0, `${name}: no gate of a drawing should lie over another`, over);
  }
  await fresh(p, 'sweep', 'circuit');
  await type(p, par('rotate', 0), 'angle');
  cy = await yamlNow(p, 'circuit');
  check(/parameters: \[angle\]/.test(cy.y) && /- ry\(angle\): 0/.test(cy.y) && /bind: \{angle: \{from: 0, to: pi, points: "\$\{inputs\.points\}"\}\}/.test(cy.y) && !/theta/.test(cy.y.replace(/#.*/g, '')) && !(await sendOff(p)),
    'a renamed parameter should be renamed in the list, in the gate and in the task that gives it values', cy.y);
  validFile('param-rename.qwl.yaml', cy.y);
  check(/angle in scan/.test((await drawn('rotate')).text), 'the values a task gives should be listed under the new name');
  await p.click('#tab-tasks');
  check(await has('[aria-label="How angle is set"]') && !(await has('[aria-label="How theta is set"]')), 'the Tasks tab should set the parameter under its new name');
  await p.click('#tab-circuit');
  for (const [bad, why] of [['Theta', /starts with a small letter/], ['2nd', /starts with a small letter/], ['', /starts with a small letter/], ['pi', /pi is the number π/], ['lambda', /lambda is a word of Python.*try lambda_/], ['not', /word of Python/]]) {
    await type(p, par('rotate', 0), bad);
    check(why.test(await parSays('rotate', 0)) && (await p.getAttribute(par('rotate', 0), 'aria-invalid')) === 'true', `a parameter should not take the name ${JSON.stringify(bad)}, and say why`, await parSays('rotate', 0));
  }
  check((await yamlNow(p, 'circuit')).y === cy.y, 'a name that is turned down should change nothing');
  await type(p, par('rotate', 0), 'lambda_');
  check(/ry\(lambda_\): 0/.test((await yamlNow(p, 'circuit')).y) && (await parSays('rotate', 0)) === '', 'lambda_ is a name a parameter can have');
  await type(p, par('rotate', 0), 'theta');
  check(await p.$eval('#reset', b => b.disabled), 'giving a parameter its first name back should leave the workload as it was');
  // a vector, in a circuit with another parameter: only its own name changes, and the order of the values stays
  await fresh(p, 'estimate', 'circuit');
  await type(p, par('ansatz', 1), 'theta');
  check(/already has a parameter named theta/.test(await parSays('ansatz', 1)), 'two parameters of a circuit should not get the same name', await parSays('ansatz', 1));
  await type(p, par('ansatz', 1), 'beta');
  cy = await yamlNow(p, 'circuit');
  check(/- vector: beta\n        length: 2\n/.test(cy.y) && /- "rzz\(beta\[0\]\)": \[1, 2\]/.test(cy.y) && /- "rx\(beta\[1\] \/ 2\)": \[0, 1, 2, 3\]/.test(cy.y) && /- ry\(theta\): \[0, 1, 2, 3\]/.test(cy.y) && /bind:\n      theta: [^\n]*\n      beta: \[0\.4, 0\.8\]/.test(cy.y),
    'a renamed vector should be renamed in every angle that uses it, with the values of the task in the order they had', cy.y);
  validFile('param-vector.qwl.yaml', cy.y);
  await type(p, par('ansatz', 0), 'phi');
  cy = await yamlNow(p, 'circuit');
  check(/- phi\n/.test(cy.y) && /- ry\(phi\): \[0, 1, 2, 3\]/.test(cy.y) && /- "rzz\(beta\[0\]\)"/.test(cy.y) && /bind:\n      phi: \{from/.test(cy.y), 'a parameter can take a name that another has just given up', cy.y);
  validFile('param-swap.qwl.yaml', cy.y);
  // a circuit in a list, a task in a loop, a value that is a reference, and two circuits with a parameter of the same name
  await fresh(p, 'feedforward', 'circuit');
  await type(p, par('teleport', 0), 'message');
  cy = await yamlNow(p, 'circuit');
  check(/- ry\(message\): "?msg\[0\]"?/.test(cy.y) && /bind: \{message: \[0, pi\/2, pi\]\}/.test(cy.y), 'a renamed parameter should be renamed in the list of circuits a task runs', cy.y);
  validFile('param-entry.qwl.yaml', cy.y);
  await fresh(p, 'feedback-search', 'circuit');
  await type(p, par('probe', 0), 'tilt');
  cy = await yamlNow(p, 'circuit');
  check(/bind: \{tilt: "?\$\{loop\.state\.angle\}"?\}/.test(cy.y) && /- ry\(tilt\): 0/.test(cy.y), 'a renamed parameter should be renamed in a task inside a loop', cy.y);
  validFile('param-loop.qwl.yaml', cy.y);
  await fresh(p, 'vqe', 'circuit');
  await type(p, par('ansatz', 0), 'w');
  cy = await yamlNow(p, 'circuit');
  check(/- vector: w\n        length: 4\n/.test(cy.y) && /- "ry\(w\[3\]\)": 1/.test(cy.y) && /bind: \{w: "?\$\{tasks\.search\.parameters\}"?\}/.test(cy.y) && /parameters: "?\$\{tasks\.search\.parameters\}"?/.test(cy.y), 'a renamed vector should keep the reference that sets it', cy.y);
  validFile('param-vqe.qwl.yaml', cy.y);
  await fresh(p, 'native-solver', 'circuit');
  await type(p, par('evolve', 1), 'coupling');
  await type(p, par('evolve', 2), 'field');
  cy = await yamlNow(p, 'circuit');
  check(/- rzz\(-coupling \* \(k \+ 1\) \* 0\.3\): \[0, 1\]/.test(cy.y) && /- rx\(-field \* \(k \+ 1\) \* 0\.3\)/.test(cy.y) && /bind: \{k: \[0, 1, 2, 3\], coupling: "\$\{inputs\.j\}", field: "\$\{inputs\.h\}"\}/.test(cy.y) && /inputs: \{j: 1, h: 0\.7, /.test(cy.y),
    'a renamed parameter should leave alone the input of its old name', cy.y);
  validFile('param-native.qwl.yaml', cy.y);
  await fresh(p, 'ghz-phase', 'circuit');
  await type(p, par('ghz_phase', 1), 'lean');
  cy = await yamlNow(p, 'circuit');
  check(/parameters: \[theta, lean\]/.test(cy.y) && /parameters: \[phi\]/.test(cy.y) && /lean: \{from: 0, to: pi, points: 13\}/.test(cy.y) && /phi: "?\$\{inputs\.readout_phase\}"?/.test(cy.y) && (cy.y.match(/rz\(phi\)/g) || []).length === 1,
    'a renamed parameter should leave alone a parameter of the same name in another circuit', cy.y);
  validFile('param-two-circuits.qwl.yaml', cy.y);
  // the words of an angle: a number such as 1e3 and an input are not the parameter, whatever their letters
  const tricky = await p.evaluate(doc => { const c = doc.circuits.rotate; c.parameters = ['e3']; c.ops[0] = { 'ry(2*e3 + 1e3 - 1.5e3*e3 + ${inputs.e3})': 0 }; doc.inputs.e3 = 0.5; doc.tasks.scan.bind = { e3: 0.25 }; delete doc.outputs.halfway;
    window.qwlBench.renameParam(doc, 'rotate', 0, 'tilt'); return { key: Object.keys(c.ops[0])[0], bind: doc.tasks.scan.bind, y: window.qwlBench.toYAML(doc), errs: window.qwlBench.checks(doc).map(e => e.m) }; }, JSON.parse(JSON.stringify(seed.sweep.doc)));
  check(tricky.key === 'ry(2*tilt + 1e3 - 1.5e3*tilt + ${inputs.e3})' && JSON.stringify(tricky.bind) === '{"tilt":0.25}' && !tricky.errs.length, 'renaming should change the parameter and not a number or an input written with the same letters', tricky);
  validFile('param-tricky.qwl.yaml', tricky.y);
  // a gate with the name of the parameter keeps its name
  const gname = await p.evaluate(doc => { const c = doc.circuits.rotate; c.parameters = ['h']; c.ops = [{ h: 0 }, { 'ry(h)': 0 }, 'measure_all']; doc.tasks.scan.bind = { h: doc.tasks.scan.bind.theta };
    window.qwlBench.renameParam(doc, 'rotate', 0, 'tilt'); return { ops: JSON.stringify(c.ops), y: window.qwlBench.toYAML(doc) }; }, JSON.parse(JSON.stringify(seed.sweep.doc)));
  check(gname.ops === '[{"h":0},{"ry(tilt)":0},"measure_all"]', 'renaming a parameter should leave alone a gate of the same name', gname.ops);
  validFile('param-gate-name.qwl.yaml', gname.y);
  // gates inside a branch, a loop and a box
  const boxed = await p.evaluate(doc => { const c = doc.circuits.rotate; c.ops = [{ box: [{ 'ry(theta)': 0 }], annotations: ['twirl'] }, 'measure_all']; window.qwlBench.renameParam(doc, 'rotate', 0, 'tilt'); return JSON.stringify(c.ops); }, JSON.parse(JSON.stringify(seed.sweep.doc)));
  check(boxed === '[{"box":[{"ry(tilt)":0}],"annotations":["twirl"]},"measure_all"]', 'renaming should reach the gates inside a box', boxed);
  const nested = await p.evaluate(doc => { const c = doc.circuits.rotate; c.clbits = 1; c.ops = [{ if: 'c[0] == 1', then: [{ 'ry(theta)': 0 }], else: [{ 'rx(theta/2)': 0 }] }, { for: 2, do: [{ 'rz(theta)': 0 }] }, { while: 'c[0] == 0', do: [{ 'p(-theta)': 0 }, { measure: { 0: 0 } }] }, 'measure_all'];
    window.qwlBench.renameParam(doc, 'rotate', 0, 'tilt'); return { ops: JSON.stringify(c.ops), y: window.qwlBench.toYAML(doc), errs: window.qwlBench.checks(doc).map(e => e.m) }; }, JSON.parse(JSON.stringify(seed.sweep.doc)));
  check(!/theta/.test(nested.ops) && (nested.ops.match(/tilt/g) || []).length === 4 && !nested.errs.length, 'renaming should reach the gates inside a branch and a loop', nested);
  validFile('param-nested.qwl.yaml', nested.y);
  // a parameter no gate uses: the workload arrives with it, and it can be removed with the values tasks give it
  await arrives('ghz-phase', 'circuit', doc => { doc.circuits.ghz_phase.parameters.splice(1, 0, 'spare'); doc.tasks.scan.bind = { theta: 'pi/2', spare: 0.3, phi: doc.tasks.scan.bind.phi }; });
  check(await sendOff(p) && /no gate uses the parameter spare/.test(await p.$eval('[data-params="ghz_phase"]', el => el.textContent)) && (await has(parRemove('ghz_phase', 1))) && !(await has(parRemove('ghz_phase', 0))) && !(await has(parRemove('ghz_phase', 2))),
    'a parameter that no gate uses should be refused where its name is, and only it offered for removal', await p.$eval('[data-params="ghz_phase"]', el => el.textContent));
  await p.click(parRemove('ghz_phase', 1));
  check(await p.$eval('#reset', b => b.disabled), 'removing the parameter no gate uses, with the value a task gives it, should leave the workload as it was');
  await arrives('sweep', 'circuit', doc => { doc.circuits.rotate.parameters = ['spare']; doc.circuits.rotate.ops[0] = { h: 0 }; doc.tasks.scan.bind = { spare: [0, 1] }; doc.tasks.scan.sweep = 'grid'; delete doc.outputs.halfway; });
  await p.click(parRemove('rotate', 0));
  cy = await yamlNow(p, 'circuit');
  check(!/parameters|bind|sweep: grid/.test(cy.y.replace(/#.*/g, '')) && !(await sendOff(p)) && !(await has('[data-params="rotate"]')), 'removing the only parameter should remove the list and the values of the task', cy.y);
  validFile('param-removed.qwl.yaml', cy.y);
  await arrives('feedforward', 'circuit', doc => { doc.circuits.teleport.parameters = ['spare']; doc.circuits.teleport.ops[0] = { h: 'msg[0]' }; doc.tasks.run.sample[0] = { circuit: 'teleport', bind: { spare: [0, 1] }, sweep: 'grid' }; });
  await p.click(parRemove('teleport', 0));
  cy = await yamlNow(p, 'circuit');
  check(/sample:\n      - circuit: teleport\n      - ghz\n/.test(cy.y) && !(await sendOff(p)), 'removing the only parameter of a circuit in a list should remove its values and their sweep there', cy.y);
  validFile('param-removed-entry.qwl.yaml', cy.y);
  await arrives('vqe', 'circuit', doc => { doc.circuits.ansatz.parameters.unshift('spare'); doc.tasks.search.initial = [9, 0.1, 0.2, 0.3, 0.4]; doc.tasks.confirm.bind = { spare: 1, t: doc.tasks.confirm.bind.t }; });
  await p.click(parRemove('ansatz', 0));
  cy = await yamlNow(p, 'circuit');
  check(/initial: \[0\.1, 0\.2, 0\.3, 0\.4\]/.test(cy.y) && /bind: \{t: /.test(cy.y) && !(await sendOff(p)), 'removing a parameter should remove its starting value from a minimize task', cy.y);
  validFile('param-removed-minimize.qwl.yaml', cy.y);
  await arrives('estimate', 'circuit', doc => { doc.circuits.ansatz.ops[3] = { 'rzz(phi[1])': [1, 2] }; });
  check(await sendOff(p) && /no gate uses phi\[0\].*ask Claude/.test(await p.$eval('[data-params="ansatz"]', el => el.textContent)) && !(await has(parRemove('ansatz', 1))), 'a vector with one parameter unused should be refused, and not offered for removal while a gate uses another');
  await arrives('estimate', 'circuit', doc => { doc.circuits.ansatz.ops[0] = { 'ry(theta, 1)': [0, 1, 2, 3] }; });
  check(await sendOff(p) && !(await has(parRemove('ansatz', 0))), 'while a gate cannot be read, no parameter should be offered for removal');
  await fresh(p, 'estimate', 'circuit');
  check(/lambda is a word of Python.*rename it, for example to lambda_/.test(await says('sweep', "doc.circuits.rotate.parameters = ['lambda']; doc.circuits.rotate.ops[0] = {'ry(lambda)': 0}; doc.tasks.scan.bind = {lambda: 1};")), 'a parameter named with a word of Python should be refused, with a name to use instead');

  // a whole register of qubits is measured into a register of its size
  await fresh(p, 'active-correction', 'circuit');
  await type(p, C('bitflip', 'clbits', 'final'), '2');
  let fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('Circuit bitflip, operation 3: it measures the register data, which has 3 qubits, into the register final, which has 2 classical bits: a register is read into a register of the same size, '
    + 'so give the two the same size, or ask Claude to measure one qubit at a time, such as data[0] into final[0].'), 'active-correction: a register measured into a smaller one should be refused, with what to do', fit);
  check((await p.textContent('[data-circuit="bitflip"]')).includes('it measures the register data, which has 3 qubits, into the register final'), 'active-correction: the card of the circuit should say which measurement does not fit');
  await type(p, C('bitflip', 'clbits', 'final'), '3');
  check((await p.textContent('#errs')).trim() === '', 'active-correction: registers of the same size again should leave no problem', await p.textContent('#errs'));
  await type(p, C('bitflip', 'clbits', 'final'), '1');
  fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('into the register final, which has 1 classical bit: a register'), 'active-correction: a register of one classical bit should be counted as one bit', fit);
  const measured = (measure, more) => arrives('bell', 'circuit', doc => { Object.assign(doc.circuits.bell, more); doc.circuits.bell.ops = [{ h: 0 }, { measure }]; });
  await measured({ q: 0 }, { clbits: 2 });
  fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('Circuit bell, operation 2: it measures the register q, which has 2 qubits, into the single classical bit 0: a register is read into a register of the same size, so ask Claude to measure one qubit at a time, such as q[0] into 0.'),
    'a register measured into a single bit should be refused, with what to do', fit);
  await measured({ q: 'c[1]' }, { clbits: 2 });
  fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('into the single classical bit c[1]: a register is read into a register of the same size, so ask Claude to measure one qubit at a time, such as q[0] into c[1].'), 'a register measured into one bit of a register should be refused', fit);
  for (const [measure, more, what] of [[{ q: 'c' }, { clbits: 2 }, 'a register into one of its size'], [{ 'q[1]': 'c' }, { clbits: 3 }, 'one qubit into a whole register'], [{ q: 'c' }, { qubits: 1, clbits: 3 }, 'a register of one qubit into a larger register'],
    [{ a: 'c', b: 'c' }, { qubits: { a: 2, b: 1 }, clbits: 2 }, 'two registers into one, when each fits'], [{ q: 'c' }, { qubits: '${inputs.n}', clbits: 2, inputs: 2 }, 'a size from an input that fits'],
    [{ q: 'c' }, { qubits: '${inputs.n}', clbits: '${inputs.n}', inputs: 5 }, 'both sizes from one input'], [{ q: 'c' }, { qubits: '${inputs.n}', clbits: 2, inputs: 'two' }, 'a size from an input that is not a number, which is said of the size'],
    [{ q: 'c' }, { qubits: '${inputs.n}', clbits: 2, inputs: 0 }, 'a size from an input that holds 0, which is said of the size']]) {
    await arrives('bell', 'circuit', doc => { const { inputs, ...rest } = more; if (inputs !== undefined) doc.inputs = { n: inputs }; Object.assign(doc.circuits.bell, rest); doc.circuits.bell.ops = [{ h: 0 }, { measure }]; });
    check(!(await p.textContent('#errs')).includes('it measures the register'), `${what} should not be refused as a measurement`, await p.textContent('#errs'));
    if (more.inputs === undefined || more.inputs >= 1) check(!(await sendOff(p)), `${what} should be accepted`, await p.textContent('#errs'));
    else check(await sendOff(p), `${what} should still be refused`);
  }
  const sizedBy = async (n, more, measure = { q: 'c' }) => { await arrives('bell', 'circuit', doc => { doc.inputs = { n, m: 2 }; Object.assign(doc.circuits.bell, more); doc.circuits.bell.ops = [{ h: 0 }, { measure }]; }); return p.textContent('#errs'); };
  fit = await sizedBy(3, { qubits: '${inputs.n}', clbits: 2 });
  check(await sendOff(p) && fit.includes('Circuit bell, operation 2: with input n at 3, it measures the register q, which has 3 qubits, into the register c, which has 2 classical bits: a register'), 'a size that an input sets should be the size the input holds, and the input named', fit);
  fit = await sizedBy(3, { qubits: 2, clbits: '${inputs.n}' });
  check(await sendOff(p) && fit.includes('with input n at 3, it measures the register q, which has 2 qubits, into the register c, which has 3 classical bits'), 'classical bits that an input sets should be counted too', fit);
  fit = await sizedBy(3, { qubits: '${inputs.n}', clbits: '${inputs.m}' });
  check(await sendOff(p) && fit.includes('with input n at 3 and input m at 2, it measures the register q, which has 3 qubits, into the register c, which has 2 classical bits'), 'two sizes from two inputs should both be named', fit);
  fit = await sizedBy(3, { qubits: { a: 2, b: 1 }, clbits: '${inputs.n}' }, { a: 0 });
  check(await sendOff(p) && fit.includes('operation 2: it measures the register a, which has 2 qubits, into the single classical bit 0') && !fit.includes('with input'), 'an input that does not decide should not be named', fit);
  // changing the input changes the verdict
  await sizedBy(2, { qubits: '${inputs.n}', clbits: 2 });
  check(!(await sendOff(p)), 'a size from an input that fits should be accepted', await p.textContent('#errs'));
  await p.click('#tab-inputs');
  await type(p, '#in-n', '4');
  fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('with input n at 4, it measures the register q, which has 4 qubits, into the register c, which has 2 classical bits'), 'changing the input that sets a size should be checked against the measurements', fit);

  // the operations of a circuit fit the size an input gives it
  const sizedOps = async (n, more, ...ops) => { await arrives('bell', 'circuit', doc => { doc.inputs = { n, m: 2 }; Object.assign(doc.circuits.bell, more); doc.circuits.bell.ops = [{ h: 0 }, ...ops, 'measure_all']; }); return p.textContent('#errs'); };
  const QN = { qubits: '${inputs.n}' }, CN = { clbits: '${inputs.n}' };
  fit = await sizedOps(2, QN, { cx: [0, 5] });
  check(await sendOff(p) && fit.includes('Circuit bell, operation 2: with input n at 2, it uses qubit 5, and the circuit has qubits 0 to 1: give qubits at least 6, or ask Claude to change the gates.'), 'a gate on a qubit past the size an input holds should be refused, with the input', fit);
  check((await p.textContent('[data-circuit="bell"]')).includes('with input n at 2, it uses qubit 5'), 'the card of the circuit should say which gate does not fit the input');
  fit = await sizedOps(6, QN, { cx: [0, 5] });
  check(!(await sendOff(p)) && fit.trim() === '', 'a gate inside the size an input holds should be accepted', fit);
  fit = await sizedOps(2, QN, { h: 'q[2]' });
  check(await sendOff(p) && fit.includes('operation 2: with input n at 2, it uses q[2], and the register q has 2 bits: give q at least 3'), 'a qubit past the end of the register an input sizes should be refused', fit);
  fit = await sizedOps(2, QN, { h: 'data[0]' });
  check(await sendOff(p) && fit.includes('operation 2: with input n at 2, it uses the register data, and qubits has q: '), 'a register that a circuit sized by an input has not should be refused', fit);
  fit = await sizedOps(2, QN, { for: 2, do: [{ x: 1 }, { reset: 3 }] });
  check(await sendOff(p) && fit.includes('operation 2, do 2: with input n at 2, it uses qubit 3'), 'a qubit past the size an input holds should be refused inside a loop too', fit);
  fit = await sizedOps(2, CN, { measure: { 0: 2 } });
  check(await sendOff(p) && fit.includes('operation 2: with input n at 2, it uses classical bit 2, and the circuit has classical bits 0 to 1: give clbits at least 3'), 'a classical bit past the size an input holds should be refused', fit);
  fit = await sizedOps(2, CN, { measure: { 0: 0 } }, { if: 'c[3] == 1', then: [{ x: 1 }] });
  check(await sendOff(p) && fit.includes('operation 3: with input n at 2, it uses c[3], and the register c has 2 bits'), 'a condition on a classical bit past the size an input holds should be refused', fit);
  fit = await sizedOps(3, CN, { measure: { 0: 2, 1: 'c[1]' } }, { if: 'c == 5', then: [{ x: 1 }] });
  check(!(await sendOff(p)) && fit.trim() === '', 'classical bits inside the size an input holds should be accepted', fit);
  fit = await sizedOps(3, { qubits: '${inputs.n}', clbits: '${inputs.m}' }, { h: 4 }, { measure: { 0: 5 } });
  check(fit.includes('operation 2: with input n at 3, it uses qubit 4') && fit.includes('operation 3: with input m at 2, it uses classical bit 5') && !fit.includes('input n at 3 and input m at 2'), 'of two inputs that set sizes, the one that decides should be named', fit);
  fit = await sizedOps(3, QN, { cx: [0, 0] });
  check(await sendOff(p) && fit.includes('operation 2: the gate cx is given the same qubit twice') && !fit.includes('with input'), 'what is wrong at any size should be said without the input, and once', fit);
  check(fit.split('the same qubit twice').length === 2, 'what is wrong at any size should be said once', fit);
  for (const bad of [0, 2.5, 'two']) {
    fit = await sizedOps(bad, QN, { h: 7 });
    check(await sendOff(p) && !fit.includes('it uses qubit 7') && /Circuit bell, qubits: /.test(fit), `an input holding ${JSON.stringify(bad)} should be refused as a size, not for the gates`, fit);
  }
  await sizedOps(6, QN, { cx: [0, 5] });
  await p.click('#tab-inputs');
  await type(p, '#in-n', '4');
  fit = await p.textContent('#errs');
  check(await sendOff(p) && fit.includes('with input n at 4, it uses qubit 5, and the circuit has qubits 0 to 3'), 'making the input that sets a size smaller should be checked against the gates', fit);
  await type(p, '#in-n', '8');
  check(!(await sendOff(p)), 'making the input that sets a size larger should be accepted', await p.textContent('#errs'));
  }

  if (want('runs')) {
  // What a task runs: its circuit, and for a list of circuits each one with its parameter values and observables
  const has = selector => p.evaluate(s => !!document.querySelector(s), selector);
  const cardText = tn => p.$eval(`[data-task-card="${tn}"]`, el => el.textContent);
  const pickOf = (tn, i) => (i === undefined ? `#circ-${tn}` : `select[data-act="task-circuit"][data-task="${tn}"][data-entry="${i}"]`);
  const E = (act, tn, i, param) => `[data-act="${act}"][data-task="${tn}"][data-entry="${i}"]${param ? `[data-param="${param}"]` : ''}`;
  const entryText = (tn, i) => p.$eval(`[data-task-card="${tn}"] [data-entry-card="${i}"]`, el => el.textContent);
  const removeAt = (tn, i) => `button[data-act="entry-remove"][data-task="${tn}"][data-entry="${i}"]`;
  const arrives = async (name, tab, change) => { await fresh(p, name, tab); const doc = JSON.parse(JSON.stringify(seed[name].doc)); change(doc);
    await p.evaluate(({ name, doc }) => localStorage.setItem('qwl-draft:' + name, JSON.stringify({ base_version: 1, doc })), { name, doc });
    await show(p, Object.keys(seed).find(n => n !== name)); await show(p, name); await p.click('#tab-' + tab); };
  const onPage = (doc, change) => p.evaluate(({ doc, change }) => { const out = new Function('doc', 'B', change)(doc, window.qwlBench); return { out, doc, y: window.qwlBench.toYAML(doc), errs: window.qwlBench.checks(doc).map(e => e.m) }; }, { doc: JSON.parse(JSON.stringify(doc)), change });

  // every task that runs circuits has a control for each
  for (const name of Object.keys(seed)) {
    await fresh(p, name, 'tasks');
    const missing = await p.evaluate(doc => { const out = [];
      const walk = tasks => { for (const [tn, t] of Object.entries(tasks)) { const v = ['sample', 'estimate', 'execute'].find(k => k in t);
        if (v && Array.isArray(t[v])) t[v].forEach((e, i) => { const s = document.querySelector(`select[data-act="task-circuit"][data-task="${tn}"][data-entry="${i}"]`); if (!s || s.value !== (typeof e === 'string' ? e : e.circuit)) out.push(`${tn} ${i + 1}`); });
        else if (v) { const s = document.getElementById('circ-' + tn); if (!s || s.value !== t[v]) out.push(tn); }
        if (t.repeat) walk(t.repeat); } };
      walk(doc.tasks); return out; }, seed[name].doc);
    check(missing.length === 0, `${name}: every circuit a task runs should have a control that shows it`, missing);
  }

  // a task that runs one circuit: choosing another keeps the values of the parameters both have
  await fresh(p, 'ghz-phase', 'tasks');
  check(JSON.stringify(await p.$$eval(pickOf('scan') + ' option', os => os.map(o => o.value))) === '["ghz_phase","ghz_phase_xbasis"]', 'the circuits of the workload should be offered to a task');
  await p.selectOption(pickOf('scan'), 'ghz_phase_xbasis');
  let ry = await yamlNow(p, 'tasks');
  check(/scan:\n    estimate: ghz_phase_xbasis\n    observables: \[xxx, yyy, zz_pairs\]\n    bind: \{phi: \{from: 0, to: pi, points: 13\}\}/.test(ry.y) && !(await sendOff(p)) && !(await has(sel('bind-single', 'theta', 'scan'))),
    'another circuit should keep the value of the parameter it also has, and drop the value of the one it has not', ry.y);
  validFile('runs-switch.qwl.yaml', ry.y);
  await p.selectOption(pickOf('readout'), 'ghz_phase');
  check(await sendOff(p) && /readout: parameter theta needs a value/.test(await cardText('readout')) && /measures nothing, so sampling it returns nothing/.test(await cardText('readout')), 'a circuit that needs more than the task gives should be refused, with what is missing', await cardText('readout'));
  await p.click(sel('bind-mode', 'theta', 'readout') + '[data-mode="single"]');
  check(/theta: 0/.test((await yamlNow(p, 'tasks')).y) && !/parameter theta needs a value/.test(await cardText('readout')), 'a parameter of the new circuit should be given a value on the card');
  // values the circuit has no parameter for, and a bind that is one reference
  await arrives('sweep', 'tasks', doc => { doc.tasks.scan.bind.extra = 1; });
  check(await sendOff(p) && /circuit rotate has no parameter extra: remove this value/.test(await cardText('scan')), 'a value for a parameter the circuit does not have should be refused', await cardText('scan'));
  await p.click('button[data-act="bind-drop"][data-task="scan"][data-param="extra"]');
  check(await p.$eval('#reset', b => b.disabled), 'removing the value the circuit has no parameter for should leave the workload as it was');
  await arrives('vqe', 'tasks', doc => { doc.tasks.confirm.bind = '${tasks.search.parameters}'; });
  check(!(await sendOff(p)) && /All set together by a reference: \$\{tasks\.search\.parameters\}/.test(await cardText('confirm')), 'a bind that is one reference should be accepted and shown', await cardText('confirm'));
  await p.click('button[data-act="bind-clear"][data-task="confirm"]');
  check(await sendOff(p) && /confirm: parameter t needs a value/.test(await cardText('confirm')), 'setting each parameter instead of one reference should ask for the values');
  await fresh(p, 'vqe', 'tasks');

  // a list of circuits: the values of each
  await fresh(p, 'feedforward', 'tasks');
  await type(p, E('bind-list', 'run', 0, 'alpha'), '0, pi');
  ry = await yamlNow(p, 'tasks');
  check(/- circuit: teleport\n        bind: \{alpha: \[0, pi\]\}\n      - ghz\n/.test(ry.y) && !(await sendOff(p)), 'the values of a circuit in a list should be written into its entry', ry.y);
  validFile('runs-entry-values.qwl.yaml', ry.y);
  await p.click(E('bind-mode', 'run', 0, 'alpha') + '[data-mode="range"]');
  await p.fill(E('bind-points', 'run', 0, 'alpha'), '5'); await p.press(E('bind-points', 'run', 0, 'alpha'), 'Enter');
  ry = await yamlNow(p, 'tasks');
  check(/bind: \{alpha: \{from: 0, to: pi, points: 5\}\}/.test(ry.y) && /It runs at 5 parameter points/.test(await entryText('run', 0)), 'a range in a list of circuits should be written, and its points counted', ry.y);
  validFile('runs-entry-range.qwl.yaml', ry.y);
  await p.click(E('bind-mode', 'run', 0, 'alpha') + '[data-mode="single"]');
  await type(p, E('bind-single', 'run', 0, 'alpha'), 'abc');
  check(await sendOff(p) && /run, circuit 1, alpha: enter a number or an expression such as pi\/2/.test(await entryText('run', 0)), 'a bad value in a list of circuits should be refused where it is', await entryText('run', 0));
  await type(p, E('bind-single', 'run', 0, 'alpha'), 'pi/3');
  check(!(await sendOff(p)) && /bind: \{alpha: pi\/3\}/.test((await yamlNow(p, 'tasks')).y), 'an expression should be kept as typed in a list of circuits');
  await p.click(E('bind-mode', 'run', 0, 'alpha') + '[data-mode="input"]');
  ry = await yamlNow(p, 'tasks');
  check(/inputs: \{alpha: pi\/3\}/.test(ry.y) && /bind: \{alpha: "\$\{inputs\.alpha\}"\}/.test(ry.y) && !(await sendOff(p)), 'a parameter of a circuit in a list should be set from an input', ry.y);
  validFile('runs-entry-input.qwl.yaml', ry.y);
  // removing a circuit: not while its results are used
  await fresh(p, 'feedforward', 'tasks');
  check(!(await has(removeAt('run', 0))) && !(await has(removeAt('run', 1))) && /used by output teleported/.test(await entryText('run', 0)) && /used by output ghz/.test(await entryText('run', 1)), 'a circuit whose results an output shows should not be offered for removal, with the output named', await entryText('run', 0));
  await arrives('feedforward', 'tasks', doc => { doc.tasks.run.sample.push('ghz'); doc.outputs = { last: '${tasks.run.counts[2]}', bits: '${tasks.run.registers[0].out}' }; });
  check(!(await has(removeAt('run', 0))) && (await has(removeAt('run', 1))) && !(await has(removeAt('run', 2))), 'only a circuit whose results nothing uses should be offered for removal');
  await p.click(removeAt('run', 1));
  ry = await yamlNow(p, 'tasks');
  check(/sample:\n      - circuit: teleport\n        bind: \{alpha: \[0, pi\/2, pi\]\}\n      - ghz\n    shots/.test(ry.y) && /last: \$\{tasks\.run\.counts\[1\]\}/.test(ry.y) && /bits: \$\{tasks\.run\.registers\[0\]\.out\}/.test(ry.y) && !(await sendOff(p)),
    'removing a circuit should move the references to the circuits after it up one place, and leave the others', ry.y);
  validFile('runs-entry-removed.qwl.yaml', ry.y);
  await arrives('feedforward', 'tasks', doc => { doc.outputs = { last: '${tasks.run.counts[-1]}' }; });
  check(!(await has(removeAt('run', 0))) && !(await has(removeAt('run', 1))) && /output last counts the circuits of this task from the end/.test(await entryText('run', 0)), 'no circuit should be removed while a reference counts them from the end', await entryText('run', 0));
  await arrives('feedforward', 'tasks', doc => { delete doc.outputs; });
  await p.click(removeAt('run', 0));
  ry = await yamlNow(p, 'tasks');
  check(/sample: \[ghz\]/.test(ry.y) && !(await has(removeAt('run', 0))) && !(await sendOff(p)), 'the last circuit of a list should stay', ry.y);
  validFile('runs-entry-last.qwl.yaml', ry.y);
  // adding a circuit, and choosing another in a place
  await fresh(p, 'feedforward', 'tasks');
  await p.selectOption('select[data-act="entry-add"][data-task="run"]', 'teleport');
  check(await sendOff(p) && /run, circuit 3: parameter alpha needs a value/.test(await entryText('run', 2)), 'a new circuit with a parameter should ask for its value', await entryText('run', 2));
  await p.click(E('bind-mode', 'run', 2, 'alpha') + '[data-mode="single"]');
  ry = await yamlNow(p, 'tasks');
  check(/      - ghz\n      - circuit: teleport\n        bind: \{alpha: 0\}\n/.test(ry.y) && !(await sendOff(p)), 'a new circuit should go at the end of the list, with the value it is given', ry.y);
  validFile('runs-entry-added.qwl.yaml', ry.y);
  await p.selectOption(pickOf('run', 1), 'teleport');
  check(await sendOff(p) && /run, circuit 2: parameter alpha needs a value/.test(await entryText('run', 1)), 'another circuit in a place should ask for the values it needs');
  await p.click('#undo');
  await p.selectOption(pickOf('run', 2), 'ghz');
  ry = await yamlNow(p, 'tasks');
  check(/      - ghz\n      - circuit: ghz\n        bind: \{alpha: 0\}\n/.test(ry.y) && (await has(E('bind-drop', 'run', 2, 'alpha'))), 'a circuit that is not written as gates should keep the values, since the page cannot see its parameters', ry.y);
  await p.click(E('bind-drop', 'run', 2, 'alpha'));
  ry = await yamlNow(p, 'tasks');
  check(/      - ghz\n      - circuit: ghz\n    shots/.test(ry.y) && !(await sendOff(p)), 'removing the only value should remove the bind', ry.y);
  validFile('runs-entry-switched.qwl.yaml', ry.y);

  // a circuit that is not written as gates: values by the name of the parameter
  await fresh(p, 'diagonalization', 'tasks');
  const addForm = 'form[data-act="bind-add"][data-task="sample"]';
  const addSays = () => p.$eval(addForm, f => f.nextElementSibling.textContent);
  check((await has(sel('bind-single', 'k', 'sample'))) && (await p.inputValue(sel('bind-single', 'k', 'sample'))) === '${loop.index}' && /evolve is built by a Python function, so the page cannot see its parameters/.test(await cardText('sample')), 'the values of a circuit from Python should be shown', await cardText('sample'));
  for (const [bad, why] of [['Kk', /starts with a small letter/], ['', /starts with a small letter/], ['k', /k already has a value/]]) {
    await p.fill(addForm + ' input', bad); await p.click(addForm + ' button[type=submit]');
    check(why.test(await addSays()), `a value should not be added for the name ${JSON.stringify(bad)}`, await addSays());
  }
  await p.fill(addForm + ' input', 'steps'); await p.click(addForm + ' button[type=submit]');
  await type(p, sel('bind-single', 'steps', 'sample'), '3');
  ry = await yamlNow(p, 'tasks');
  check(/bind: \{k: "\$\{loop\.index\}", steps: 3\}/.test(ry.y) && !(await sendOff(p)), 'a value for a parameter of a circuit from Python should be added by its name', ry.y);
  validFile('runs-python-values.qwl.yaml', ry.y);
  await p.click(sel('bind-drop', 'steps', 'sample'));
  check(await p.$eval('#reset', b => b.disabled), 'removing the added value should leave the workload as it was');
  await p.click(sel('bind-drop', 'k', 'sample'));
  ry = await yamlNow(p, 'tasks');
  check(!/bind/.test(ry.y) && !(await sendOff(p)), 'removing the last value should remove the bind', ry.y);
  validFile('runs-python-no-values.qwl.yaml', ry.y);
  await arrives('diagonalization', 'tasks', doc => { doc.tasks.refine.repeat.sample.bind = { k: [[0, 1], [2, 3]] }; });
  check(!(await sendOff(p)) && /\[\[0,1\],\[2,3\]\]\. Ask Claude to change this one/.test((await cardText('sample')).replace(/\s+/g, ' ').replace(/, /g, ',')) && !(await has(sel('bind-list', 'k', 'sample'))), 'a list of lists for a circuit from Python should be shown and left alone', await cardText('sample'));
  await fresh(p, 'diagonalization', 'tasks');

  // estimating a list of circuits: the observables of each
  const listed = doc => { const t = doc.tasks.energy; t.estimate = [{ circuit: 'ansatz', observables: t.observables, bind: t.bind }]; delete t.observables; delete t.bind;
    doc.outputs = { zz: '${tasks.energy.values[0].zz_chain}' }; };
  await arrives('estimate', 'tasks', listed);
  const obsBox = (i, name) => `input[data-act="obs-toggle"][data-task="energy"][data-entry="${i}"][value="${name}"]`;
  check(!(await sendOff(p)) && (await p.isChecked(obsBox(0, 'zz_chain'))) && (await p.isChecked(obsBox(0, 'x_field'))) && !(await has('input[data-act="obs-toggle"][data-task="energy"]:not([data-entry])')),
    'each circuit of an estimated list should have its own observables to tick, and the task none');
  await p.click(obsBox(0, 'x_field'));
  ry = await yamlNow(p, 'tasks');
  check(/- circuit: ansatz\n        observables: \[zz_chain\]\n/.test(ry.y) && !(await sendOff(p)), 'an observable unticked in a list of circuits should be taken out of that entry', ry.y);
  validFile('runs-entry-observables.qwl.yaml', ry.y);
  await p.selectOption('select[data-act="entry-add"][data-task="energy"]', 'ansatz');
  ry = await yamlNow(p, 'tasks');
  check(/      - circuit: ansatz\n        observables: \[zz_chain\]\n    precision/.test(ry.y) && /energy, circuit 2: parameter theta needs a value/.test(await entryText('energy', 1)), 'a circuit added to an estimated list should start with the observables of the one before it', ry.y);
  await p.click(E('bind-mode', 'energy', 1, 'theta') + '[data-mode="single"]');
  check(await sendOff(p) && /energy, circuit 2: parameter phi needs a value/.test(await entryText('energy', 1)), 'each parameter of a circuit in a list should need its own value', await entryText('energy', 1));
  await p.uncheck(obsBox(1, 'zz_chain'));
  check(await sendOff(p) && /energy, circuit 2: choose at least one observable/.test(await entryText('energy', 1)) && !/choose at least one observable/.test(await entryText('energy', 0)), 'a circuit of an estimated list with no observable should be refused at its own place', await entryText('energy', 1));
  await p.check(obsBox(1, 'x_field'));
  await p.click(removeAt('energy', 1));
  check(/- circuit: ansatz\n        observables: \[zz_chain\]\n        bind:/.test((await yamlNow(p, 'tasks')).y) && !(await sendOff(p)), 'a circuit added to an estimated list should be removable again');
  // two sweeps of different lengths in one circuit of a list: refused there, until every combination is chosen there
  await arrives('estimate', 'tasks', doc => { listed(doc); doc.tasks.energy.estimate[0].bind.phi = [[0.1, 0.2], [0.3, 0.4]]; });
  check(await sendOff(p) && /energy, circuit 1: swept parameters advance together/.test(await entryText('energy', 0)), 'sweeps of different lengths in a list of circuits should be refused where they are', await entryText('energy', 0));
  await p.click('input[data-act="sweep-grid"][data-task="energy"][data-entry="0"]');
  ry = await yamlNow(p, 'tasks');
  check(/        sweep: grid\n    precision/.test(ry.y) && !(await sendOff(p)) && /It runs at 10 parameter points: 10 × 2 observables = 20 values/.test(await entryText('energy', 0)), 'every combination should be chosen for one circuit of a list, in its entry', ry.y);
  validFile('runs-entry-grid.qwl.yaml', ry.y);
  await fresh(p, 'estimate', 'tasks');

  // a list the Executor runs: the other settings of each circuit stay with it
  await fresh(p, 'directed-execution', 'tasks');
  await p.selectOption(pickOf('run', 1), 'ghz');
  await p.selectOption(pickOf('run', 0), 'plain');
  check(await sendOff(p) && /run, circuit 1: randomizations only applies to a boxed circuit/.test(await entryText('run', 0)), 'a setting the new circuit cannot take should be refused, with what to do', await entryText('run', 0));
  await p.click(`button[data-act="unset"][data-path='${JSON.stringify(['tasks', 'run', 'execute', 0, 'randomizations'])}']`);
  ry = await yamlNow(p, 'tasks');
  check(/execute:\n      - circuit: plain\n      - ghz\n/.test(ry.y) && !(await sendOff(p)), 'the circuits of an executed list should be exchanged', ry.y);
  validFile('runs-execute.qwl.yaml', ry.y);
  await fresh(p, 'directed-execution', 'tasks');

  // the rules behind the controls
  const sw = await onPage(seed['ghz-phase'].doc, "B.setCircuit(doc, 'scan', null, 'ghz_phase_xbasis'); B.setCircuit(doc, 'readout', null, 'ghz_phase'); return [doc.tasks.scan.bind, doc.tasks.readout.bind];");
  check(JSON.stringify(sw.out) === '[{"phi":{"from":0,"to":"pi","points":13}},{"phi":"${inputs.readout_phase}"}]', 'choosing another circuit should keep exactly the values of the parameters both have', sw.out);
  const gone = await onPage(seed['ghz-phase'].doc, "doc.circuits.none = {qubits: 3, ops: [{h: 0}, 'measure_all']}; doc.tasks.readout.sweep = 'grid'; B.setCircuit(doc, 'readout', null, 'none'); return doc.tasks.readout;");
  check(!('bind' in gone.out) && !('sweep' in gone.out) && gone.errs.length === 0, 'a circuit with no parameters should leave the task without values and without a sweep', [gone.out, gone.errs]);
  validFile('runs-no-parameters.qwl.yaml', gone.y);
  const uses = await onPage(seed['directed-execution'].doc, "return B.entryUses(doc, 'run');");
  check(JSON.stringify(uses.out) === '{"uses":{"0":["output first_randomization"],"1":["output plain"]},"fromEnd":[]}', 'the uses of each circuit of a list should be found', uses.out);
  const shifted = await onPage(seed['directed-execution'].doc, "doc.tasks.run.execute.push('plain', 'plain'); doc.outputs = {a: '${tasks.run.counts[0][0]}', b: '${tasks.run.counts[1]}', c: '${tasks.run.counts[3]}', d: '${tasks.run.job_id}', e: '${tasks.other.counts[3]}'}; B.removeEntry(doc, 'run', 2); return doc.outputs;");
  check(JSON.stringify(shifted.out) === '{"a":"${tasks.run.counts[0][0]}","b":"${tasks.run.counts[1]}","c":"${tasks.run.counts[2]}","d":"${tasks.run.job_id}","e":"${tasks.other.counts[3]}"}', 'removing a circuit should renumber only the references to the circuits after it, in that task', shifted.out);
  }

  if (want('gates')) {
  // The operations of a circuit written as gates: change a gate, its qubits and its angles, move it, remove it
  const has = selector => p.evaluate(s => !!document.querySelector(s), selector);
  const CAT = { gates: await p.evaluate(() => window.qwlBench.CAT.gates) };
  const row = (cn, i) => `[data-ops="${cn}"] button[data-act="op-open"][data-i="${i}"]`;
  const open = async (cn, i) => { if (!(await has(`[data-ops="${cn}"] .oprow.open > button[data-i="${i}"]`))) await p.click(row(cn, i)); };
  const G = (cn, i, part) => `#op-${cn}-${i}-${part}`;
  const live = cn => p.evaluate(n => { const el = document.querySelector(`[data-ops="${n}"] .opedit .fielderr.live`); return el ? el.textContent : ''; }, cn);
  const rows = cn => p.$$eval(`[data-ops="${cn}"] .op-open .mono`, els => els.map(e => e.textContent));
  const options = selector => p.$$eval(selector + ' option', os => os.map(o => ({ v: o.value, t: o.textContent, off: o.disabled, on: o.selected })));
  const chosen = selector => p.$eval(selector, el => el.options[el.selectedIndex].textContent);
  const pick = (selector, label) => p.selectOption(selector, { label });
  const act = (cn, name, extra = '') => `[data-ops="${cn}"] .opedit button[data-act="${name}"]${extra}`;
  const editorText = cn => p.$eval(`[data-ops="${cn}"] .opedit`, e => e.textContent);
  const arrives = async (name, tab, change) => { await fresh(p, name, tab); const doc = JSON.parse(JSON.stringify(seed[name].doc)); change(doc);
    await p.evaluate(({ name, doc }) => localStorage.setItem('qwl-draft:' + name, JSON.stringify({ base_version: 1, doc })), { name, doc });
    await show(p, Object.keys(seed).find(n => n !== name)); await show(p, name); await p.click('#tab-' + tab); };
  const yamlHas = async (re, what, file) => { const y = await yamlNow(p, 'circuit'); check(re.test(y.y) && !(await sendOff(p)), what, y.y); if (file) validFile(file, y.y); return y.y; };

  // every operation of every circuit written as gates has its row, and opening one changes nothing
  for (const name of Object.keys(seed)) {
    await fresh(p, name, 'circuit');
    for (const [cn, c] of Object.entries(seed[name].doc.circuits || {})) {
      if (!Array.isArray(c.ops)) { check(!(await has(`[data-ops="${cn}"]`)), `${name}: circuit ${cn} is not written as gates, so it should have no list of operations`); continue; }
      const texts = await rows(cn);
      check(texts.length === c.ops.length && texts.every(t => t.trim() !== ''), `${name}: every operation of ${cn} should have its row`, texts);
      for (let i = 0; i < c.ops.length; i++) {
        await p.click(row(cn, i));
        const ed = await p.evaluate(n => { const el = document.querySelector(`[data-ops="${n}"] .opedit`); return el ? { earlier: !!el.querySelector('[data-by="-1"]'), later: !!el.querySelector('[data-by="1"]'), remove: !!el.querySelector('[data-act="op-remove"]'), n: document.querySelectorAll(`[data-ops="${n}"] .opedit`).length } : null; }, cn);
        check(ed && ed.n === 1 && ed.earlier === (i > 0) && ed.later === (i < c.ops.length - 1) && ed.remove === (c.ops.length > 1), `${name}: operation ${i + 1} of ${cn} should open, alone, with the ways to move and remove it that apply`, ed);
        const drawn = await p.evaluate(n => { const el = document.querySelector(`.circ[data-circuit="${n}"] svg`); return el ? el.querySelectorAll('.sel').length : null; }, cn);
        check(drawn === null || drawn >= 1, `${name}: the open operation ${i + 1} of ${cn} should be marked in the drawing`, drawn);
      }
      await p.click(row(cn, c.ops.length - 1));
      check(!(await has(`[data-ops="${cn}"] .opedit`)) && !(await has(`.circ[data-circuit="${cn}"] svg .sel`)), `${name}: choosing the open operation again should close it`);
    }
    check((await yamlNow(p, 'circuit')).marked === 0 && await p.$eval('#reset', b => b.disabled), `${name}: opening operations should change nothing`);
  }

  // the rows say what each operation is
  await fresh(p, 'bell', 'circuit');
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['h on q0', 'cx on q0, q1', 'measure all qubits']), 'bell: the rows should name the gates and their qubits', await rows('bell'));
  await fresh(p, 'feedforward', 'circuit');
  check(JSON.stringify((await rows('teleport')).slice(5, 7)) === JSON.stringify(['measure msg[0] → bell[0], link[0] → bell[1]', 'if bell[1] == 1 · 1 operation inside']), 'feedforward: a measurement and an if should be described', await rows('teleport'));
  await fresh(p, 'estimate', 'circuit');
  check((await rows('ansatz'))[4] === 'rx(φ[1] / 2) on q0, q1, q2, q3', 'estimate: a gate with an angle on several qubits should be described', await rows('ansatz'));

  // the qubits of a gate
  await fresh(p, 'bell', 'circuit');
  await open('bell', 1);
  check(await chosen(G('bell', 1, 'q0')) === 'q0' && await chosen(G('bell', 1, 'q1')) === 'q1' && /control/.test(await editorText('bell')) && /target/.test(await editorText('bell')), 'bell: cx should show its control and its target');
  check(await p.$eval(G('bell', 1, 'q0'), el => el.getAttribute('aria-label')) === 'Control of operation 2 of bell' && await p.$eval(G('bell', 1, 'q1'), el => el.getAttribute('aria-label')) === 'Target of operation 2 of bell', 'bell: the qubits of cx should be labeled by what they are to the gate');
  await p.focus(G('bell', 1, 'q1'));
  await pick(G('bell', 1, 'q1'), 'q0');
  check((await rows('bell'))[1] === 'cx on q1, q0', 'bell: choosing the control as the target should exchange the two', await rows('bell'));
  check(await has(`${G('bell', 1, 'q0')}`) && await p.evaluate(() => document.activeElement && document.activeElement.id) === 'op-bell-1-q1', 'bell: the list that was changed should keep the keyboard focus');
  await yamlHas(/^    ops:\n      - h: 0\n      - cx: \[1, 0\]\n      - measure_all$/m, 'bell: the exchanged qubits should be written', 'gates-bell-swap.qwl.yaml');
  // a gate that takes one qubit can act on several
  await open('bell', 0);
  check(JSON.stringify((await options(G('bell', 0, 'qadd'))).map(o => o.t)) === JSON.stringify(['also on…', 'q1']) && !(await has(act('bell', 'op-qubit-drop'))), 'bell: h on one qubit should offer the other qubit, and no way to take its only qubit out');
  await pick(G('bell', 0, 'qadd'), 'q1');
  check((await rows('bell'))[0] === 'h on q0, q1' && !(await has(G('bell', 0, 'qadd'))) && (await p.$$(act('bell', 'op-qubit-drop'))).length === 2, 'bell: one more qubit should be added to h', await rows('bell'));
  await pick(G('bell', 0, 'q0'), 'q1');
  check((await rows('bell'))[0] === 'h on q1, q0', 'bell: choosing a qubit the gate already acts on should exchange the two', await rows('bell'));
  await yamlHas(/^    ops:\n      - h: \[1, 0\]\n      - cx: \[1, 0\]\n      - measure_all$/m, 'bell: the list of qubits should be written', 'gates-bell-many.qwl.yaml');
  await p.click(act('bell', 'op-qubit-drop', '[data-k="0"]'));
  check((await rows('bell'))[0] === 'h on q0', 'bell: a qubit should be taken out of h', await rows('bell'));
  await yamlHas(/^    ops:\n      - h: 0\n      - cx: \[1, 0\]\n      - measure_all$/m, 'bell: one qubit left should be written alone');

  // another gate in its place
  await fresh(p, 'bell', 'circuit');
  await open('bell', 1);
  const gateOpts = await options(G('bell', 1, 'gate'));
  check(gateOpts.length === Object.keys(CAT.gates).length && gateOpts.find(o => o.v === 'cx').on && gateOpts.filter(o => o.off).map(o => o.v).sort().join() === Object.keys(CAT.gates).filter(g => CAT.gates[g][1] > 2).sort().join(),
    'bell: every gate QWL has should be offered, and those that need more qubits than the circuit has should be off', gateOpts.filter(o => o.off).map(o => o.v));
  check(gateOpts.find(o => o.v === 'rz').t === 'rz (1 angle)' && gateOpts.find(o => o.v === 'cu').t === 'cu (4 angles)' && gateOpts.find(o => o.v === 'h').t === 'h', 'the list of gates should say how many angles each takes');
  await p.selectOption(G('bell', 1, 'gate'), 'cz');
  check((await rows('bell'))[1] === 'cz on q0, q1', 'bell: cx should become cz on the same qubits', await rows('bell'));
  await p.selectOption(G('bell', 1, 'gate'), 'rzz');
  check((await rows('bell'))[1] === 'rzz(π/2) on q0, q1' && await p.inputValue(G('bell', 1, 'a0')) === 'pi/2', 'bell: a gate with an angle should start at pi/2', await rows('bell'));
  await p.selectOption(G('bell', 1, 'gate'), 'h');
  check((await rows('bell'))[1] === 'h on q0' && !(await has(G('bell', 1, 'a0'))), 'bell: a gate on one qubit should keep the first qubit and drop the angle', await rows('bell'));
  await p.selectOption(G('bell', 1, 'gate'), 'u');
  check((await rows('bell'))[1] === 'u(π/2, π/2, π/2) on q0' && (await p.$$(`[data-ops="bell"] .opedit input[data-act="op-angle"]`)).length === 3, 'bell: u should have three angles', await rows('bell'));
  await p.selectOption(G('bell', 1, 'gate'), 'cx');
  check((await rows('bell'))[1] === 'cx on q0, q1', 'bell: a gate on two qubits should take the first qubit it does not use yet', await rows('bell'));
  check((await yamlNow(p, 'circuit')).marked === 0, 'bell: back to the gate it had, nothing should be marked as changed');
  await fresh(p, 'sweep', 'circuit');
  await open('rotate', 0);
  check((await options(G('rotate', 0, 'gate'))).filter(o => !o.off).every(o => CAT.gates[o.v][1] === 1), 'sweep: a circuit of one qubit should offer only gates on one qubit');
  await p.selectOption(G('rotate', 0, 'gate'), 'rx');
  await yamlHas(/^    ops:\n      - rx\(theta\): 0\n      - measure_all$/m, 'sweep: another gate should keep the angle', 'gates-sweep-rx.qwl.yaml');
  await fresh(p, 'directed-execution', 'circuit');
  await open('ghz', 1);
  await p.selectOption(G('ghz', 1, 'gate'), 'ccx');
  check((await rows('ghz'))[1] === 'ccx on q0, q1, q2' && await p.$eval(G('ghz', 1, 'q1'), el => el.getAttribute('aria-label')) === 'Control 2 of operation 2 of ghz' && await p.$eval(G('ghz', 1, 'q2'), el => el.getAttribute('aria-label')) === 'Target of operation 2 of ghz',
    'directed-execution: ccx should take a third qubit and name its controls and its target', await rows('ghz'));
  await pick(G('ghz', 1, 'q2'), 'q0');
  await yamlHas(/^    ops:\n      - h: 0\n      - ccx: \[2, 1, 0\]\n      - cx: \[1, 2\]\n      - measure_all$/m, 'directed-execution: the qubits of ccx should be exchanged and written', 'gates-ghz-ccx.qwl.yaml');
  await p.selectOption(G('ghz', 1, 'gate'), 'swap');
  check((await rows('ghz'))[1] === 'swap on q2, q1' && await p.$eval(G('ghz', 1, 'q0'), el => el.getAttribute('aria-label')) === 'Qubit 1 of operation 2 of ghz', 'directed-execution: swap should keep the first two qubits, which are not a control and a target', await rows('ghz'));

  await fresh(p, 'bell', 'circuit');
  await open('bell', 0);
  await p.selectOption(G('bell', 0, 'gate'), 'u');
  await type(p, G('bell', 0, 'a1'), '0.1');
  check((await rows('bell'))[0] === 'u(π/2, 0.1, π/2) on q0' && await p.$eval(G('bell', 0, 'a1'), el => el.getAttribute('aria-label')) === 'Angle 2 of operation 1 of bell', 'bell: the second angle of u should be the one changed', await rows('bell'));
  await yamlHas(/^      - u\(pi\/2, 0\.1, pi\/2\): 0$/m, 'bell: a gate with several angles should be written', 'gates-bell-u.qwl.yaml');
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 2);
  check(await chosen(G('teleport', 2, 'q0')) === 'link[0]' && await chosen(G('teleport', 2, 'q1')) === 'link[1]', 'feedforward: the qubits of a gate on named registers should be shown');
  await arrives('bell', 'circuit', doc => { doc.circuits.bell.qubits = 300; });
  await open('bell', 1);
  check(await p.$eval(G('bell', 1, 'q0'), el => el.tagName) === 'INPUT', 'a circuit with more qubits than a list can show should take its qubits typed');
  await arrives('bell', 'circuit', doc => { doc.circuits.bell.ops[1] = { cx: 0 }; });
  await open('bell', 1);
  check((await rows('bell'))[1] === '{"cx": 0}' && !(await has(`[data-ops="bell"] .opedit select`)) && /This operation can be moved and removed here; to change it, ask Claude in the chat\./.test(await editorText('bell')), 'bell: a gate that is not written as QWL reads it should be shown as written, with no controls for its parts', [await rows('bell'), await editorText('bell')]);

  // angles
  await fresh(p, 'ghz-phase', 'circuit');
  await open('ghz_phase', 3);
  await p.selectOption(G('ghz_phase', 3, 'gate'), 'rx');
  check((await rows('ghz_phase'))[3] === 'rx(φ) on q0, q1, q2', 'ghz-phase: another gate on one qubit should keep every qubit the gate acts on', await rows('ghz_phase'));
  await p.selectOption(G('ghz_phase', 3, 'gate'), 'rz');
  check(await p.inputValue(G('ghz_phase', 3, 'a0')) === 'phi', 'ghz-phase: the angle of rz should be shown as it is written');
  await type(p, G('ghz_phase', 3, 'a0'), 'phi/2 + theta');
  check((await rows('ghz_phase'))[3] === 'rz(φ/2 + θ) on q0, q1, q2', 'ghz-phase: an angle made of two parameters should be taken', await rows('ghz_phase'));
  await yamlHas(/^      - rz\(phi\/2 \+ theta\): \[0, 1, 2\]$/m, 'ghz-phase: the angle should be written as typed', 'gates-phase-angle.qwl.yaml');
  for (const [bad, says] of [['Nope', /Nope is not a parameter of this circuit\./], ['', /An empty angle cannot be read as an angle/], ['phi/', /cannot be read as an angle/], ['phi, 2', /cannot be read as an angle/], ['sin(phi)', /cannot be read as an angle/],
    ['${tasks.scan.values}', /inside an angle only an input can be used/i], ['2*${inputs.readout_phase}', null]]) {
    await p.fill(G('ghz_phase', 3, 'a0'), bad); await p.press(G('ghz_phase', 3, 'a0'), 'Enter');
    if (says) check(says.test(await live('ghz_phase')) && await p.getAttribute(G('ghz_phase', 3, 'a0'), 'aria-invalid') === 'true' && await p.inputValue(G('ghz_phase', 3, 'a0')) === bad && (await rows('ghz_phase'))[3] === 'rz(φ/2 + θ) on q0, q1, q2',
      `ghz-phase: the angle ${JSON.stringify(bad)} should be refused where it is typed, and the gate left as it was`, [await live('ghz_phase'), await rows('ghz_phase')]);
    else check((await rows('ghz_phase'))[3] === 'rz(2*${inputs.readout_phase}) on q0, q1, q2', 'ghz-phase: an angle may use an input', await rows('ghz_phase'));
  }

  // a parameter that the change leaves without a gate goes, with the values tasks give it
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 0);
  check(/No other operation uses α\. If this one stops using it, or is removed, the parameter and the values tasks give it are removed too\./.test((await editorText('teleport')).replace('alpha', 'α')), 'feedforward: the only gate that uses alpha should say what removing it takes along', await editorText('teleport'));
  await open('teleport', 1);
  check(!/No other operation uses/.test(await editorText('teleport')), 'feedforward: a gate without parameters should not warn about any');
  await fresh(p, 'native-solver', 'circuit');
  await open('evolve', 0);
  check(!/No other operation uses/.test(await editorText('evolve')), 'native-solver: a gate whose parameters other gates use too should not warn about any', await editorText('evolve'));
  // a parameter that no gate used before the change is left alone
  await arrives('ghz-phase', 'circuit', doc => { doc.circuits.ghz_phase.parameters.push('spare'); doc.tasks.scan.bind.spare = 0.3; });
  await open('ghz_phase', 1);
  await pick(G('ghz_phase', 1, 'q1'), 'q2');
  const spared = await yamlNow(p, 'circuit');
  check(/^    parameters: \[theta, phi, spare\]$/m.test(spared.y) && /spare: 0\.3/.test(spared.y) && /^      - cx: \[0, 2\]$/m.test(spared.y), 'ghz-phase: a parameter that no gate used before should stay when another gate is changed', spared.y);
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 0);
  await p.click(act('teleport', 'op-remove'));
  check((await rows('teleport')).length === 8 && !(await has(`[data-ops="teleport"] .opedit`)) && !(await has('[data-params="teleport"]')), 'feedforward: removing the gate should close its editor and take the parameter along', await rows('teleport'));
  const ffy = await yamlHas(/^    ops:\n      - h: "link\[0\]"$/m, 'feedforward: the gate should be gone from the YAML', 'gates-ff-removed.qwl.yaml');
  check(!/parameters|alpha|bind/.test(ffy), 'feedforward: the parameter and the value the task gave it should be gone', ffy);
  await p.click('#undo');
  check((await rows('teleport')).length === 9 && (await yamlNow(p, 'circuit')).marked === 0, 'feedforward: Undo should bring the gate, the parameter and its value back');
  await open('teleport', 0);
  await type(p, G('teleport', 0, 'a0'), 'pi/4');
  const ffa = await yamlHas(/^      - ry\(pi\/4\): "msg\[0\]"$/m, 'feedforward: an angle that no longer uses alpha should be written', 'gates-ff-angle.qwl.yaml');
  check(!/parameters|alpha|bind/.test(ffa), 'feedforward: an angle that stops using alpha should take the parameter along', ffa);
  // a vector that would be left with a gap is not touched: the change is refused
  await fresh(p, 'vqe', 'circuit');
  await open('ansatz', 4);
  await p.click(act('ansatz', 'op-remove'));
  check(/^Not changed, since that would leave a problem\. Circuit ansatz: no gate uses t\[3\]/.test(await live('ansatz')) && (await rows('ansatz')).length === 5 && (await yamlNow(p, 'circuit')).marked === 0,
    'vqe: removing the only gate that uses one of a vector of parameters should be refused, with the reason', await live('ansatz'));
  await type(p, G('ansatz', 4, 'a0'), 't[2]');
  check(/no gate uses t\[3\]/.test(await live('ansatz')) && await p.inputValue(G('ansatz', 4, 'a0')) === 't[2]' && (await rows('ansatz'))[4] === 'ry(t[3]) on q1', 'vqe: an angle that leaves one of a vector unused should be refused where it is typed', await live('ansatz'));
  await type(p, G('ansatz', 4, 'a0'), 't[3]');
  check(await live('ansatz') === '' && await p.getAttribute(G('ansatz', 4, 'a0'), 'aria-invalid') === null, 'vqe: typing the angle the gate has should clear the message');
  await type(p, G('ansatz', 4, 'a0'), 't[4]');
  check(/T\[4\] does not exist: t has 4 parameters, t\[0\] to t\[3\]/.test(await live('ansatz')), 'vqe: an angle past the end of a vector should be refused', await live('ansatz'));
  // a change that would break a task is refused with what the task needs
  await fresh(p, 'sweep', 'circuit');
  await open('rotate', 0);
  await type(p, G('rotate', 0, 'a0'), '0.3');
  check(/^Not changed, since that would leave a problem\. \$\{tasks\.scan\.counts\[2\]\}: scan runs at one point/.test(await live('rotate')) && await p.inputValue(G('rotate', 0, 'a0')) === '0.3' && (await yamlNow(p, 'circuit')).marked === 0, 'sweep: an angle that takes away the swept parameter should be refused while an output shows one point of the sweep', await live('rotate'));
  await open('rotate', 1);
  await p.click(act('rotate', 'op-remove'));
  check(/Not changed, since that would leave a problem\. scan: circuit rotate measures nothing, so sampling it returns nothing/.test(await live('rotate')) && (await rows('rotate')).length === 2, 'sweep: removing the measurement of a circuit that is sampled should be refused', await live('rotate'));
  await fresh(p, 'feedback-search', 'circuit');
  await open('probe', 0);
  check(!(await has(act('probe', 'op-remove'))) && !(await has(act('probe', 'op-move'))) && /A circuit needs at least one operation, so this one cannot be removed\./.test(await editorText('probe')), 'feedback-search: the only operation of a circuit should not be removable');

  // moving
  await fresh(p, 'bell', 'circuit');
  await open('bell', 0);
  await p.click(act('bell', 'op-move', '[data-by="1"]'));
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['cx on q0, q1', 'h on q0', 'measure all qubits']) && await has(`[data-ops="bell"] .oprow.open > button[data-i="1"]`), 'bell: Move later should move the gate and keep it open', await rows('bell'));
  check(await p.evaluate(() => { const a = document.activeElement; return a && a.dataset.act === 'op-move' && a.dataset.by === '1' && a.dataset.i === '1'; }), 'bell: the keyboard focus should follow the gate that moved');
  await p.click(act('bell', 'op-move', '[data-by="1"]'));
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['cx on q0, q1', 'measure all qubits', 'h on q0']) && !(await has(act('bell', 'op-move', '[data-by="1"]'))) && await p.evaluate(() => document.activeElement && document.activeElement.dataset.act === 'op-open'), 'bell: at the end there should be no way to move later', await rows('bell'));
  await yamlHas(/^    ops:\n      - cx: \[0, 1\]\n      - measure_all\n      - h: 0$/m, 'bell: the new order should be written', 'gates-bell-moved.qwl.yaml');
  await p.click(act('bell', 'op-move', '[data-by="-1"]')); await p.click(act('bell', 'op-move', '[data-by="-1"]'));
  check((await yamlNow(p, 'circuit')).marked === 0 && !(await has(act('bell', 'op-move', '[data-by="-1"]'))), 'bell: moved back, nothing should be marked as changed');
  // removing
  await p.click(act('bell', 'op-remove'));
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['cx on q0, q1', 'measure all qubits']) && await p.evaluate(() => { const a = document.activeElement; return a && a.dataset.act === 'op-open' && a.dataset.i === '0'; }), 'bell: Remove should take the gate out and put the focus on the one now in its place', await rows('bell'));
  await yamlHas(/^    ops:\n      - cx: \[0, 1\]\n      - measure_all$/m, 'bell: the gate should be gone from the YAML', 'gates-bell-removed.qwl.yaml');

  // measurements
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 5);
  check(await chosen(G('teleport', 5, 'mq0')) === 'msg[0]' && await chosen(G('teleport', 5, 'mc1')) === 'bell[1]' && (await options(G('teleport', 5, 'madd'))).map(o => o.t).join() === 'also measure…,link[1]', 'feedforward: a measurement should show each qubit and its classical bit, and offer the qubit not yet measured');
  await pick(G('teleport', 5, 'mq0'), 'link[0]');
  check(/link\[0\] is already measured by this operation: choose another qubit\./.test(await live('teleport')) && await chosen(G('teleport', 5, 'mq0')) === 'msg[0]', 'feedforward: a qubit that the operation already measures should be refused, and the list put back', await live('teleport'));
  await pick(G('teleport', 5, 'madd'), 'link[1]');
  check((await rows('teleport'))[5] === 'measure msg[0] → bell[0], link[0] → bell[1], link[1] → out[0]', 'feedforward: one more qubit should be read into the first classical bit the operation does not write', await rows('teleport'));
  await pick(G('teleport', 5, 'mc0'), 'out[0]');
  await yamlHas(/^      - measure: \{"msg\[0\]": "out\[0\]", "link\[0\]": "bell\[1\]", "link\[1\]": "out\[0\]"\}$/m, 'feedforward: the measurement should be written', 'gates-ff-measure.qwl.yaml');
  await p.click(act('teleport', 'op-meas-drop', '[data-k="1"]'));
  check((await rows('teleport'))[5] === 'measure msg[0] → out[0], link[1] → out[0]', 'feedforward: one measurement should be taken out', await rows('teleport'));
  await p.click(act('teleport', 'op-meas-drop', '[data-k="0"]'));
  check(!(await has(act('teleport', 'op-meas-drop'))), 'feedforward: the last measurement of the operation should not be removable on its own');
  // qubits written as numbers stay numbers
  await arrives('bell', 'circuit', doc => { doc.circuits.bell.clbits = 2; doc.circuits.bell.ops[2] = { measure: { 0: 0, 1: 1 } }; });
  check((await rows('bell'))[2] === 'measure q0 → c0, q1 → c1', 'bell: a measurement of numbered qubits should be described', await rows('bell'));
  await open('bell', 2);
  await pick(G('bell', 2, 'mc0'), 'c1');
  await yamlHas(/^    ops:\n      - h: 0\n      - cx: \[0, 1\]\n      - measure: \{0: 1, 1: 1\}$/m, 'bell: the qubits of a measurement should stay numbers in the YAML', 'gates-bell-measure.qwl.yaml');
  await p.click(act('bell', 'op-meas-drop', '[data-k="0"]'));
  await pick(G('bell', 2, 'madd'), 'q0');
  await yamlHas(/^      - measure: \{0: 0, 1: 1\}$/m, 'bell: a qubit measured again should be read into the free classical bit', 'gates-bell-measure2.qwl.yaml');
  // whole registers are shown, not changed
  await arrives('active-correction', 'circuit', doc => { doc.circuits.bitflip.ops.push({ measure: { data: 'final' } }); });
  const lastOp = seed['active-correction'].doc.circuits.bitflip.ops.length;
  await open('bitflip', lastOp);
  check(/data → final/.test(await editorText('bitflip')) && /whole registers: to change this, ask Claude in the chat/.test(await editorText('bitflip')) && !(await has(G('bitflip', lastOp, 'mq0'))), 'active-correction: a measurement of a whole register should be shown, not changed', await editorText('bitflip'));
  await open('bitflip', 0);
  check(await chosen(G('bitflip', 0, 'q0')) === 'all of data' && await p.getAttribute(G('bitflip', 0, 'q0'), 'aria-invalid') === null, 'active-correction: a gate on a whole register should say so');
  await pick(G('bitflip', 0, 'q0'), 'data[1]');
  check((await rows('bitflip'))[0] === 'x on data[1]', 'active-correction: a gate on a whole register can be put on one qubit', await rows('bitflip'));

  // reset, barrier and delay
  await arrives('directed-execution', 'circuit', doc => { doc.circuits.ghz.ops = [{ h: 0 }, { reset: [1, 2] }, { barrier: [0, 1] }, 'barrier', { delay: { duration: 16, qubits: [0] } }, { cx: [0, 1] }, { cx: [1, 2] }, 'measure_all']; });
  check(JSON.stringify((await rows('ghz')).slice(1, 5)) === JSON.stringify(['reset q1, q2', 'barrier on q0, q1', 'barrier on all qubits', 'delay 16 dt on q0']), 'reset, barrier and delay should be described', await rows('ghz'));
  await open('ghz', 1);
  await p.click(act('ghz', 'op-qubit-drop', '[data-k="0"]'));
  await open('ghz', 2);
  await pick(G('ghz', 2, 'qadd'), 'q2');
  await open('ghz', 3);
  check(!(await has(`[data-ops="ghz"] .opedit select`)) && !(await has(`[data-ops="ghz"] .opedit input`)) && await has(act('ghz', 'op-remove')), 'a barrier on all qubits should only be moved or removed');
  await open('ghz', 4);
  for (const [bad, says] of [['16.5', /A delay counted in dt lasts a whole number: give a whole number, or choose a unit such as ns\./], ['-1', /A delay cannot last less than 0\./], ['long', /Type a number such as 16, or a reference to an input such as \$\{inputs\.wait\}\./],
    ['${inputs.wait}', /Not changed, since that would leave a problem\. Circuit ghz: its gates use input wait, which does not exist/]]) {
    await p.fill(G('ghz', 4, 'dur'), bad); await p.press(G('ghz', 4, 'dur'), 'Enter');
    check(says.test(await live('ghz')) && (await rows('ghz'))[4] === 'delay 16 dt on q0', `a delay of ${bad} should be refused`, await live('ghz'));
  }
  await type(p, G('ghz', 4, 'dur'), '32');
  await p.selectOption(G('ghz', 4, 'unit'), 'ns');
  await type(p, G('ghz', 4, 'dur'), '16.5');
  check((await rows('ghz'))[4] === 'delay 16.5 ns on q0', 'a delay in ns may last a number that is not whole', await rows('ghz'));
  await p.selectOption(G('ghz', 4, 'unit'), 'dt');
  check(/Not changed, since that would leave a problem\. Circuit ghz, operation 5: the duration 16\.5 does not do: a delay counted in dt lasts a whole number/.test(await live('ghz')) && await chosen(G('ghz', 4, 'unit')) === 'ns', 'a unit that does not suit the duration should be refused, and the list put back', await live('ghz'));
  await pick(G('ghz', 4, 'qadd'), 'q2');
  await yamlHas(/^      - reset: 2\n      - barrier: \[0, 1, 2\]\n      - barrier\n      - delay: \{duration: 16\.5, unit: ns, qubits: \[0, 2\]\}$/m, 'reset, barrier and delay should be written as changed', 'gates-ghz-others.qwl.yaml');

  // an if, a loop or a box: moved and removed whole, not changed inside
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 6);
  check(await has('.circ[data-circuit="teleport"] svg rect.sel'), 'feedforward: the frame of the open if should be marked in the drawing');
  check(!(await has(`[data-ops="teleport"] .opedit select`)) && /This is an if, with operations inside\. It can be moved and removed here; to change what is inside, ask Claude in the chat\./.test(await editorText('teleport')), 'feedforward: an if should say that what is inside is not changed here', await editorText('teleport'));
  await p.click(act('teleport', 'op-move', '[data-by="1"]'));
  await yamlHas(/^      - if: "bell\[0\] == 1"\n        then:\n          - z: "link\[1\]"\n      - if: "bell\[1\] == 1"\n        then:\n          - x: "link\[1\]"$/m, 'feedforward: an if should move whole', 'gates-ff-if-moved.qwl.yaml');
  await p.click(act('teleport', 'op-remove'));
  await yamlHas(/^      - if: "bell\[0\] == 1"\n        then:\n          - z: "link\[1\]"\n      - measure: \{"link\[1\]": "out\[0\]"\}$/m, 'feedforward: an if should be removed whole', 'gates-ff-if-removed.qwl.yaml');
  await fresh(p, 'active-correction', 'circuit');
  await open('bitflip', 1);
  check(/This is a for loop, with operations inside\./.test(await editorText('bitflip')) && /^repeat \$\{inputs\.rounds\} times · \d+ operations inside$/.test((await rows('bitflip'))[1]), 'active-correction: a loop should be described and not changed inside', await rows('bitflip'));

  // a circuit whose size only a run can tell: qubits are typed
  await arrives('bell', 'circuit', doc => { doc.inputs = { n: 2 }; doc.circuits.bell.qubits = '${inputs.n}'; });
  await open('bell', 1);
  check(await p.$eval(G('bell', 1, 'q0'), el => el.tagName) === 'INPUT' && await p.inputValue(G('bell', 1, 'q1')) === '1' && !(await has(G('bell', 0, 'qadd'))), 'a circuit sized by an input should take its qubits typed');
  await type(p, G('bell', 1, 'q1'), '0');
  check((await rows('bell'))[1] === 'cx on q1, q0', 'a typed qubit that the gate already uses should change places', await rows('bell'));
  await p.fill(G('bell', 1, 'q0'), 'q'); await p.press(G('bell', 1, 'q0'), 'Enter');
  check(/^Not changed, since that would leave a problem\. Circuit bell, operation 2: q names a whole register, and a single qubit is needed here/.test(await live('bell')) && (await rows('bell'))[1] === 'cx on q1, q0', 'a whole register typed where one qubit is needed should be refused', [await rows('bell'), await live('bell')]);
  // the input that sets the size holds 2, so the circuit has qubits 0 and 1 and the register q
  await p.fill(G('bell', 1, 'q0'), '5'); await p.press(G('bell', 1, 'q0'), 'Enter');
  check((await live('bell')) === 'Not changed, since that would leave a problem. Circuit bell, operation 2: with input n at 2, it uses qubit 5, and the circuit has qubits 0 to 1: give qubits at least 6, or ask Claude to change the gates.' && (await rows('bell'))[1] === 'cx on q1, q0',
    'a typed qubit past the size the input holds should be refused, with the input', [await rows('bell'), await live('bell')]);
  await p.fill(G('bell', 1, 'q0'), 'q[2]'); await p.press(G('bell', 1, 'q0'), 'Enter');
  check(/^Not changed, since that would leave a problem\. Circuit bell, operation 2: with input n at 2, it uses q\[2\], and the register q has 2 bits: give q at least 3/.test(await live('bell')), 'a typed qubit past the end of the register the input sizes should be refused', await live('bell'));
  await p.fill(G('bell', 1, 'q0'), 'first[0]'); await p.press(G('bell', 1, 'q0'), 'Enter');
  check(/^Not changed, since that would leave a problem\. Circuit bell, operation 2: with input n at 2, it uses the register first, and qubits has q: /.test(await live('bell')), 'a register the circuit has not, when an input sets its size, should be refused', await live('bell'));
  await type(p, G('bell', 1, 'q0'), 'q[0]'); await type(p, G('bell', 1, 'q1'), 'q[1]');
  check((await rows('bell'))[1] === 'cx on q[0], q[1]' && (await live('bell')) === '', 'typed qubits inside the size the input holds should be taken', [await rows('bell'), await live('bell')]);
  await p.fill(G('bell', 1, 'q0'), 'the first'); await p.press(G('bell', 1, 'q0'), 'Enter');
  check(/Type a qubit: a number such as 0, or a register and a number such as q\[0\]\./.test(await live('bell')), 'text that is not a qubit should be refused', await live('bell'));
  check(JSON.stringify((await options(G('bell', 1, 'gate'))).filter(o => o.off)) === '[]', 'a circuit sized by an input should offer every gate');

  // a circuit that arrives with a problem can still be changed, and put right
  await arrives('bell', 'circuit', doc => { doc.circuits.bell.ops[1] = { cx: [0, 5] }; });
  check(await sendOff(p) && /operation 2: it uses qubit 5/.test(await p.$eval('.circ[data-circuit="bell"]', el => el.textContent)), 'bell: a gate on a qubit the circuit has not should be reported');
  await open('bell', 0);
  await p.click(act('bell', 'op-move', '[data-by="1"]'));
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['cx on q0, q5', 'h on q0', 'measure all qubits']) && /operation 1: it uses qubit 5/.test(await p.$eval('.circ[data-circuit="bell"]', el => el.textContent)), 'bell: a problem that was there already should not stop another change', await rows('bell'));
  await open('bell', 2);
  await p.click(act('bell', 'op-remove'));
  check(/^Not changed, since that would leave a problem\. readout: circuit bell measures nothing/.test(await live('bell')) && (await rows('bell')).length === 3, 'bell: a change that adds a problem should still be refused', await live('bell'));
  await open('bell', 0);
  check(await p.getAttribute(G('bell', 0, 'q1'), 'aria-invalid') === 'true' && await chosen(G('bell', 0, 'q1')) === 'q5', 'bell: the qubit that does not exist should be shown as it is written, and marked');
  await pick(G('bell', 0, 'q1'), 'q1');
  check(!(await sendOff(p)) && (await rows('bell'))[0] === 'cx on q0, q1', 'bell: choosing a qubit the circuit has should put the gate right', await rows('bell'));

  // Reset closes the open operation
  await fresh(p, 'bell', 'circuit');
  await open('bell', 0);
  await p.selectOption(G('bell', 0, 'gate'), 'x');
  await p.click('#reset');
  check(!(await has(`[data-ops="bell"] .opedit`)) && (await rows('bell'))[0] === 'h on q0', 'bell: Reset should close the open operation and bring the gate back');

  // adding an operation
  const ADD = cn => `#opadd-${cn}`, addLive = cn => p.$eval(`[data-ops="${cn}"] .addlive`, e => e.textContent), paramsText = cn => p.evaluate(n => { const el = document.querySelector(`[data-params="${n}"]`); return el ? [...el.querySelectorAll('input')].map(x => x.value).join(',') : null; }, cn);
  const newBtn = cn => `[data-ops="${cn}"] .opedit button[data-act="op-param-new"]`;
  await fresh(p, 'bell', 'circuit');
  const addOpts = await options(ADD('bell'));
  check(addOpts[0].t === 'Add an operation at the end…' && addOpts[0].v === '' && addOpts.length === 1 + Object.keys(CAT.gates).length + 6 && addOpts.filter(o => o.off).map(o => o.v).sort().join() === Object.keys(CAT.gates).filter(g => CAT.gates[g][1] > 2).sort().join()
    && addOpts.slice(-6).map(o => o.t).join('|') === 'measure|measure all qubits|reset|barrier on all qubits|barrier on some qubits|delay', 'bell: every gate and every other operation should be offered for adding, and gates too large for the circuit should be off', addOpts.slice(-7));
  await p.selectOption(ADD('bell'), 'rx');
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['h on q0', 'cx on q0, q1', 'measure all qubits', 'rx(π/2) on q0']) && await has(`[data-ops="bell"] .oprow.open > button[data-i="3"]`), 'bell: a gate should be added at the end and opened', await rows('bell'));
  check(await p.evaluate(() => { const a = document.activeElement; return a && a.dataset.act === 'op-open' && a.dataset.i === '3'; }), 'bell: the keyboard focus should go to the operation that was added');
  await open('bell', 0);
  check((await options(ADD('bell')))[0].t === 'Add an operation after operation 1…' && await p.getAttribute(ADD('bell'), 'aria-label') === 'Add an operation to bell, after operation 1', 'bell: with an operation open, the list should say where the new operation goes');
  await p.selectOption(ADD('bell'), 'cz');
  check(JSON.stringify(await rows('bell')) === JSON.stringify(['h on q0', 'cz on q0, q1', 'cx on q0, q1', 'measure all qubits', 'rx(π/2) on q0']) && await has(`[data-ops="bell"] .oprow.open > button[data-i="1"]`), 'bell: a new operation should go after the open operation', await rows('bell'));
  await yamlHas(/^    ops:\n      - h: 0\n      - cz: \[0, 1\]\n      - cx: \[0, 1\]\n      - measure_all\n      - rx\(pi\/2\): 0$/m, 'bell: the added gates should be written', 'gates-bell-added.qwl.yaml');
  // each other kind of operation, as it starts
  await fresh(p, 'directed-execution', 'circuit');
  await p.selectOption(ADD('ghz'), 'measure');
  check(/^Not changed, since that would leave a problem\. Circuit ghz, operation 5: it measures into classical bits, and the circuit has none: add clbits/.test(await addLive('ghz')) && (await rows('ghz')).length === 4 && await p.$eval(ADD('ghz'), el => el.value) === '',
    'directed-execution: a measurement in a circuit without classical bits should be refused, with the reason under the list', await addLive('ghz'));
  await arrives('directed-execution', 'circuit', doc => { doc.circuits.ghz.clbits = 2; });
  for (const [what, says] of [['measure', 'measure q0 → c0'], ['measure_all', 'measure all qubits'], ['reset', 'reset q0'], ['barrier', 'barrier on all qubits'], ['barrier_some', 'barrier on q0, q1'], ['delay', 'delay 16 dt on q0'], ['ccx', 'ccx on q0, q1, q2'], ['u', 'u(π/2, π/2, π/2) on q0']]) {
    const before = (await rows('ghz')).length;
    await p.selectOption(ADD('ghz'), what);
    const now = await rows('ghz'), at = before === 4 ? 4 : before;      // the first goes at the end, the next ones after the one just added, which is open
    check(now.length === before + 1 && now[at] === says, `directed-execution: a new ${what} should start as "${says}"`, now);
  }
  await yamlHas(/^      - measure_all\n      - measure: \{0: 0\}\n      - measure_all\n      - reset: 0\n      - barrier\n      - barrier: \[0, 1\]\n      - delay: \{duration: 16, qubits: 0\}\n      - ccx: \[0, 1, 2\]\n      - u\(pi\/2, pi\/2, pi\/2\): 0$/m, 'directed-execution: each new operation should be written as QWL reads it', 'gates-ghz-added.qwl.yaml');
  await arrives('bell', 'circuit', doc => { doc.inputs = { n: 2 }; doc.circuits.bell.qubits = '${inputs.n}'; });
  await p.selectOption(ADD('bell'), 'cx');
  check((await rows('bell'))[3] === 'cx on q0, q1', 'a gate added to a circuit sized by an input should take the first qubits', await rows('bell'));

  // a name typed in an angle that is not a parameter yet
  await fresh(p, 'bell', 'circuit');
  await p.selectOption(ADD('bell'), 'rx');
  await p.fill(G('bell', 3, 'a0'), 'theta/2'); await p.press(G('bell', 3, 'a0'), 'Enter');
  check(/^theta is not a parameter of this circuit yet\. As a parameter it starts at 0 in every task that runs the circuit\. Make theta a parameter$/.test((await live('bell')).trim()) && await has(newBtn('bell')) && (await rows('bell'))[3] === 'rx(π/2) on q0' && await paramsText('bell') === null,
    'bell: an angle with a new name should offer to make it a parameter, and change nothing yet', await live('bell'));
  await p.click(newBtn('bell'));
  check((await rows('bell'))[3] === 'rx(θ/2) on q0' && await paramsText('bell') === 'theta', 'bell: making the name a parameter should add it to the circuit and set the angle', [await rows('bell'), await paramsText('bell')]);
  const made = await yamlHas(/^    parameters: \[theta\]\n    ops:\n      - h: 0\n      - cx: \[0, 1\]\n      - measure_all\n      - rx\(theta\/2\): 0$/m, 'bell: the new parameter should be written before the gates', 'gates-bell-param.qwl.yaml');
  check(/^  readout: \{sample: bell, bind: \{theta: 0\}, shots: 1024\}$/m.test(made), 'bell: the task that runs the circuit should give the new parameter 0', made);
  check(/A parameter is added by typing a new name in the angle of a gate, and goes when no gate uses it any more\./.test(await p.$eval('[data-params="bell"]', el => el.textContent)), 'the parameters of a circuit should say how one is added');
  for (const [text, says] of [['Theta', /^Theta is not a parameter of this circuit\.$/], ['lambda', /^Lambda is not a parameter of this circuit\.$/], ['theta + ', /cannot be read as an angle/], ['nope[0]', /only a vector of parameters can be followed by \[ \]/]]) {
    await p.fill(G('bell', 3, 'a0'), text); await p.press(G('bell', 3, 'a0'), 'Enter');
    check(says.test((await live('bell')).trim()) && !(await has(newBtn('bell'))), `bell: the angle ${JSON.stringify(text)} should be refused without an offer to make a parameter`, await live('bell'));
  }
  await p.fill(G('bell', 3, 'a0'), 'theta + a*b'); await p.press(G('bell', 3, 'a0'), 'Enter');
  check(/^a and b are not parameters of this circuit yet\. As parameters they start at 0 in every task that runs the circuit\. Make a and b parameters$/.test((await live('bell')).trim()), 'bell: two new names in one angle should be offered together', await live('bell'));
  await p.click(newBtn('bell'));
  const two = await yamlHas(/^    parameters: \[theta, a, b\]$/m, 'bell: both names should become parameters', 'gates-bell-params.qwl.yaml');
  check(/bind: \{theta: 0, a: 0, b: 0\}/.test(two), 'bell: the task should give each new parameter 0', two);
  // the values of a task that runs a list of circuits, and the starting point of a minimize
  await fresh(p, 'feedforward', 'circuit');
  await open('teleport', 0);
  await p.fill(G('teleport', 0, 'a0'), 'alpha + beta'); await p.press(G('teleport', 0, 'a0'), 'Enter');
  await p.click(newBtn('teleport'));
  const ffn = await yamlHas(/^    parameters: \[alpha, beta\]$/m, 'feedforward: the new name should become a parameter', 'gates-ff-param.qwl.yaml');
  check(/^      - circuit: teleport\n        bind:\n          alpha: \[0, pi\/2, pi\]\n          beta: 0$/m.test(ffn) || /bind: \{alpha: \[0, pi\/2, pi\], beta: 0\}/.test(ffn), 'feedforward: the circuit in the task\'s list should give the new parameter 0, after the values it had', ffn);
  await fresh(p, 'directed-execution', 'circuit');
  await p.selectOption(ADD('plain'), 'rz');
  await p.fill(G('plain', 4, 'a0'), 'lam'); await p.press(G('plain', 4, 'a0'), 'Enter');
  await p.click(newBtn('plain'));
  const den = await yamlHas(/^    parameters: \[lam\]$/m, 'directed-execution: the new name should become a parameter', 'gates-de-param.qwl.yaml');
  check(/^      - circuit: plain\n        bind: \{lam: 0\}$/m.test(den) || /\{circuit: plain, bind: \{lam: 0\}\}/.test(den), 'directed-execution: a circuit named alone in a list should get a value for the new parameter', den);
  await arrives('vqe', 'circuit', doc => { doc.tasks.search.initial = [0, 0.1, 0.2, 0.3]; });
  await open('ansatz', 0);
  await p.fill(G('ansatz', 0, 'a0'), 't[0] + shift'); await p.press(G('ansatz', 0, 'a0'), 'Enter');
  await p.click(newBtn('ansatz'));
  const vqn = await yamlHas(/^    initial: \[0, 0\.1, 0\.2, 0\.3, 0\]$/m, 'vqe: the starting point of the search should get a value for the new parameter', 'gates-vqe-param.qwl.yaml');
  check(/^    parameters:\n      - vector: t\n        length: 4\n      - shift$/m.test(vqn) || /parameters: \[\{vector: t, length: 4\}, shift\]/.test(vqn), 'vqe: the new parameter should come after the vector', vqn);
  // a new parameter in the place of the one a sweep runs over: refused, since an output shows one point of the sweep
  await fresh(p, 'sweep', 'circuit');
  await open('rotate', 0);
  await p.fill(G('rotate', 0, 'a0'), 'phi'); await p.press(G('rotate', 0, 'a0'), 'Enter');
  await p.click(newBtn('rotate'));
  check(/^Not changed, since that would leave a problem\./.test(await live('rotate')) && (await rows('rotate'))[0] === 'ry(θ) on q0' && (await yamlNow(p, 'circuit')).marked === 0, 'sweep: a new parameter that takes the place of the swept one should be refused while an output shows one point of the sweep', await live('rotate'));
  }


  if (want('agree')) {
  // 7. the page's checks against qwl validate: every workload on every kind of target
  const variants = [];
  for (const where of [{}, { simulator: 'ideal' }, { simulator: 'aer' }, { simulator: 'FakeManilaV2' }, { simulator: { aer: { method: 'statevector' } } },
    { backend: 'least_busy', min_qubits: 5 }, { backend: 'ibm_kingston' }, { backend: 'least_busy', calibration_id: 'c1' }, { simulator: 'FakeManilaV2', backend: 'ibm_kingston' }])
    for (const how of [{}, { mode: 'batch', max_time: '30m' }, { mode: 'session', max_time: 3600 }, { dry_run: true }, { mode: 'batch', dry_run: true }, { mode: 'session', dry_run: true },
      { seed: 3, max_execution_time: 300, use_fractional_gates: true, transpile: { optimization_level: 2, initial_layout: [0, 1, 2, 3, 4].slice(0, 2) } }])
      variants.push({ ...where, ...how });
  const made = await p.evaluate(({ seed, variants }) => {
    const out = [];
    for (const [name, w] of Object.entries(seed)) variants.forEach((v, i) => {
      const doc = JSON.parse(JSON.stringify(w.doc)), keep = {};
      for (const k of ['account']) if (doc.target && k in doc.target) keep[k] = doc.target[k];
      doc.target = { ...v, ...keep };
      if (!Object.keys(doc.target).length) delete doc.target;
      out.push({ id: `${name}-${i}`, errors: window.qwlBench.checks(doc).map(e => e.m), yaml: window.qwlBench.toYAML(doc) });
    });
    return out;
  }, { seed, variants });
  const dir = path.join(out, 'variants');
  fs.mkdirSync(dir, { recursive: true });
  for (const v of made) fs.writeFileSync(path.join(dir, v.id + '.qwl.yaml'), v.yaml);
  const verdicts = await validateMany(py, made.map(v => path.join(dir, v.id + '.qwl.yaml')), path.join(repo, 'src'));
  const loose = [], strict = [];
  for (const v of made) {
    const q = verdicts[path.join(dir, v.id + '.qwl.yaml')];
    if (!v.errors.length && !q.valid) loose.push({ id: v.id, qwl: q.errors });
    if (v.errors.length && q.valid) strict.push({ id: v.id, page: v.errors });
  }
  check(loose.length === 0, `the page accepts ${loose.length} of ${made.length} target variants that qwl validate rejects`, loose.slice(0, 5));
  check(strict.length === 0, `the page refuses ${strict.length} of ${made.length} target variants that qwl validate accepts`,
    Object.entries(strict.reduce((a, v) => { (a[v.page[0]] = a[v.page[0]] || []).push(v.id); return a; }, {})).map(([m, ids]) => `${m} (${ids.length}: ${ids.slice(0, 3).join(', ')})`));
  check(made.filter(v => v.errors.length).length > 20, 'some target variants should be refused, or this comparison tests nothing');

  // the same for options: every option of every primitive, with values it takes and values it does not
  const hosts = { sample: ['bell', 'readout'], estimate: ['estimate', 'energy'], execute: ['directed-execution', 'run'], learn_noise: ['noise-learning', 'learn'], minimize: ['vqe', 'search'] };
  const tried = await p.evaluate(({ seed, hosts, words }) => {
    const { CAT, MODEL, leaves, checks, toYAML } = window.qwlBench, out = [];
    const good = s => {
      const v = [];
      if (s.default !== undefined) v.push(s.default);
      if (s.or) v.push(...s.or);
      if (s.nullable && s.type !== 'choice') v.push(null);
      const num = (t, whole) => { const lo = t.min !== undefined ? t.min : t.above !== undefined ? t.above + (whole ? 1 : 0.5) : 1; return [lo, ...(t.max !== undefined ? [t.max] : [lo + 2])]; };
      if (s.type === 'boolean') v.push(true, false);
      else if (s.type === 'choice') v.push(...s.choices);
      else if (s.type === 'integer') v.push(...num(s, true));
      else if (s.type === 'number') v.push(...num(s, false), 0.75 + (s.min || s.above || 0));
      else if (s.type === 'text') v.push(s.pattern ? 'repo/image:1.0' : 'abc');
      else if (s.type === 'mapping') v.push({ a: 1 }, {});
      else if (s.type === 'duration') v.push(60, '30m');
      else if (s.type === 'any') v.push(1, 'a', { a: 1 }, [1]);
      else if (s.type === 'list'){ const one = good(s.items).filter(x => x !== null); v.push(one.slice(0, 2).length >= (s.min_items || 0) ? one.slice(0, 2) : [one[0], one[0] + 1, one[0] + 2]); if (s.or_one) v.push(one[0]); }
      return v;
    };
    const bad = s => {
      const v = [];
      if (s.type === 'boolean') v.push('maybe', 3);
      else if (s.type === 'choice') v.push('nope', 99);
      else if (s.type === 'integer'){ v.push('x', 1.5); if (s.min !== undefined) v.push(s.min - 1); if (s.above !== undefined) v.push(s.above); if (s.max !== undefined) v.push(s.max + 1); }
      else if (s.type === 'number'){ v.push('x'); if (s.min !== undefined) v.push(s.min - 0.5); if (s.above !== undefined) v.push(s.above); }
      else if (s.type === 'text'){ v.push(5, ['a']); if (s.pattern) v.push('not an image!'); }
      else if (s.type === 'mapping') v.push(5, 'x');
      else if (s.type === 'duration') v.push('x', 0, 1.5, '5 minutes');
      else if (s.type === 'object') v.push(5, 'model.json');
      else if (s.type === 'list'){ v.push(5, { a: 1 }, bad(s.items).slice(0, 1)); if (s.min_items) v.push(good(s.items).filter(x => x !== null).slice(0, s.min_items - 1)); }
      if (!s.nullable) v.push(null);
      return v;
    };
    const nest = (keys, v) => keys.reduceRight((x, k) => ({ [k]: x }), v);
    for (const [verb, [wl, task]] of Object.entries(hosts)){
      const fields = CAT.options[MODEL[verb]];
      const cases = [[['not_an_option'], 1, false], [['twirlin'], { enable_gates: true }, false], [[], 5, false], [[], '${inputs.' + Object.keys(seed[wl].doc.inputs || { x: 1 })[0] + '}', false]];
      for (const [keys, spec] of leaves(fields)){
        for (const v of good(spec)) cases.push([keys, v, true]);
        for (const v of bad(spec)) cases.push([keys, v, false]);
        if (keys.length > 1) cases.push([[...keys.slice(0, -1), 'nope'], 1, false], [keys.slice(0, 1), 5, false]);
      }
      cases.forEach(([keys, v, ok], i) => {
        // each value in the task's own options; every fourth one in defaults as well (minimize shares the Estimator's options, so a third of them do)
        if (verb === 'minimize' && i % 3) return;
        for (const place of i % 4 ? ['task'] : ['task', 'defaults']){
          const doc = JSON.parse(JSON.stringify(seed[wl].doc));
          if (place === 'task') doc.tasks[task].options = nest(keys, v); else doc.defaults = { [verb]: { options: nest(keys, v) } };
          out.push({ id: `${verb}-${place}-${i}`, what: `${verb} ${place} ${keys.join('.')} = ${JSON.stringify(v)}`, expect: ok, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) });
        }
      });
    }
    // defaults: shots and precision with their limits, written there or given by an input, and what defaults cannot hold
    const spare = { spare_n: 3, spare_zero: 0, spare_half: 0.5, spare_text: 'abc', spare_expr: '2**4', spare_none: null, spare_list: [1, 2], spare_on: true };
    for (const [verb, [wl]] of Object.entries(hosts)){
      const sets = [{ shots: 100 }, { precision: 0.1 }, { shots: 0 }, { shots: -5 }, { shots: 1 }, { precision: 0 }, { precision: 1 }, { precision: 1.5 }, { precision: -0.1 },
        ...Object.keys(spare).flatMap(k => [{ shots: '${inputs.' + k + '}' }, { precision: '${inputs.' + k + '}' }]), { shots: 1.5 }, { shots: 'x' }, { shots: null }, { shots: '${inputs.nope}' }, { shots: '${tasks.nope.counts}' }, { precision: 'x' }, { precision: [1] }, { depth: 3 }, { options: 5 }];
      sets.forEach((v, i) => { const doc = JSON.parse(JSON.stringify(seed[wl].doc)); doc.defaults = { [verb]: v }; doc.inputs = { ...(doc.inputs || {}), ...spare };
        out.push({ id: `${verb}-dflt-${i}`, what: `defaults ${verb} = ${JSON.stringify(v)}`, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); });
      const doc = JSON.parse(JSON.stringify(seed[wl].doc)); doc.defaults = { compute: { shots: 1 } };
      out.push({ id: `${verb}-dflt-verb`, what: 'defaults compute', errors: checks(doc).map(e => e.m), yaml: toYAML(doc) });
    }
    // observables: forms the language has and forms it does not
    const O3 = [[{ paulis: { XXX: 1 } }, true], [{ paulis: { XXX: 0.5, ZZI: -1 } }, true], [{ paulis: { XXX: '${inputs.shots}' } }, true], [{ num_qubits: 3, sparse: [['ZZ', [0, 1], 1]] }, true],
      [{ paulis: { XXX: 1 }, description: 'd' }, true], [{ paulis: { XXX: 1 }, num_qubits: 3 }, true], [{ file: 'h.json' }, true], [{ python: 'lib.mod:fn', args: { a: 1 } }, true],
      [{ paulis: {} }, false], [{ paulis: { XX: 1 } }, false], [{ paulis: { XXX: 1, ZZ: 1 } }, false], [{ paulis: { XAX: 1 } }, false], [{ paulis: { XXX: 'half' } }, false],
      [{ sparse: [['ZZ', [0, 1], 1]] }, false], [{ num_qubits: 3, sparse: [['ZZ', [0], 1]] }, false], [{ num_qubits: 3, sparse: [] }, false], [{ num_qubits: 3, sparse: [['ZZ', [0, 1]]] }, false],
      [{ num_qubits: 3, sparse: [['ZZ', [0, -1], 1]] }, false], [{ num_qubits: 3, sparse: [['ZQ', [0, 1], 1]] }, false], [{ num_qubits: 3, sparse: [['ZZ', [0, 1], 'x']] }, false],
      [{ paulis: { XXX: 1 }, sparse: [['ZZ', [0, 1], 1]], num_qubits: 3 }, false], [{}, false], [{ paulis: { XXX: 1 }, foo: 1 }, false], [{ python: 'not a function' }, false], [{ file: 5 }, false],
      [{ num_qubits: 2, sparse: [['ZZ', [0, 1], 1]] }, false], [{ paulis: { XXX: 1 }, args: 5 }, false], [{ paulis: { XXX: 1 }, description: 5 }, false], [{ paulis: { XXX: '${inputs.nope}' } }, false]];
    O3.forEach(([o, ok], i) => { const doc = JSON.parse(JSON.stringify(seed['ghz-phase'].doc)); doc.observables.xxx = o;
      out.push({ id: `obs-${i}`, what: `observable ${JSON.stringify(o)}`, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); });
    [[['xxx', 'yyy'], true], ['xxx', true], [[], false], [['xxx', 'xxx'], false], [['nope'], false], [undefined, false]].forEach(([names, ok], i) => {
      const doc = JSON.parse(JSON.stringify(seed['ghz-phase'].doc)); if (names === undefined) delete doc.tasks.scan.observables; else doc.tasks.scan.observables = names;
      for (const k of ['pairs', 'yyy', 'xxx']) if (k !== 'xxx' || !(names || []).includes('xxx')) delete doc.outputs[k];
      out.push({ id: `obs-task-${i}`, what: `scan observables ${JSON.stringify(names)}`, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); });
    { const doc = JSON.parse(JSON.stringify(seed['ghz-phase'].doc)); doc.observables.Bad = { paulis: { XXX: 1 } };
      out.push({ id: 'obs-name', what: 'an observable named Bad', errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); }
    // inputs: the forms an input takes, with a value nothing uses (QWL does not check that the value suits the place it is used; the page does)
    const I = [5, 0.5, 'abc', 'pi/3', '1/0', true, null, [1, 2], '', { a: 1 }, {}, { default: 5 }, { default: { a: 1 } }, { default: 5, description: 'd' }, { description: 'd' }, { type: 'integer' },
      { default: 5, extra: 1 }, { default: 5, type: 'float' }, { default: 5, description: 5 },
      { type: 'integer', default: 5 }, { type: 'integer', default: '2**10' }, { type: 'integer', default: '4/2' }, { type: 'integer', default: '10/4' }, { type: 'integer', default: 0.5 }, { type: 'integer', default: true }, { type: 'integer', default: 'abc' }, { type: 'integer', default: [1] },
      { type: 'number', default: 0.5 }, { type: 'number', default: 'pi/3' }, { type: 'number', default: true }, { type: 'number', default: 'x' },
      { type: 'text', default: 'pi/3' }, { type: 'text', default: '' }, { type: 'text', default: 3 }, { type: 'text', default: false },
      { type: 'boolean', default: false }, { type: 'boolean', default: 1 }, { type: 'boolean', default: 'true' },
      { type: 'list', default: [1, 'a'] }, { type: 'list', default: [] }, { type: 'list', default: 'a' }, { type: 'list', default: 5 },
      { type: 'any', default: { a: 1 } }, { type: 'any', default: 'abc' }, { type: 'any', default: [1] },
      ...['integer', 'number', 'text', 'boolean', 'list', 'any'].map(type => ({ type, default: null }))];
    const withInputs = (id, what, change) => { const doc = JSON.parse(JSON.stringify(seed['ghz-phase'].doc)); change(doc); out.push({ id, what, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); };
    I.forEach((v, i) => withInputs(`input-${i}`, `an input holding ${JSON.stringify(v)}`, doc => { doc.inputs.spare = v; }));
    ['Spare', '1a', 'a-b', 'a1_b', 'tasks'].forEach((name, i) => withInputs(`input-name-${i}`, `an input named ${name}`, doc => { doc.inputs[name] = 1; }));
    // outputs: any value, as long as its references are good
    ['${tasks.scan.values.xxx}', '${tasks.scan.values}', '${tasks.scan.values.xxx[3]}', '${tasks.readout.counts[0]}', '${tasks.readout.registers.meas}', '${tasks.scan.job_id}', '${tasks.scan.result[0].data.evs}',
      null, 5, '', 'hello', 'x=${tasks.scan.values.xxx}', ['${tasks.scan.values.xxx}', '${tasks.readout.counts}'], { a: '${tasks.scan.values.xxx}' }, '${inputs.shots}', '${target.backend_name}', '${observables.xxx}', '${circuits.ghz_phase}', '${env.HOME}',
      '${tasks.nope.counts}', '${tasks.scan.counts}', '${tasks.scan.values.nope}', '${tasks.scan.values[0]}', '${loop.index}', '${task.dir}', '${nope.x}', '${tasks.scan}', ['${tasks.nope.counts}'], { a: '${inputs.nope}' }]
      .forEach((v, i) => withInputs(`output-${i}`, `an output holding ${JSON.stringify(v)}`, doc => { doc.outputs.extra = v; }));
    withInputs('output-name', 'an output named Bad', doc => { doc.outputs.Bad = '${tasks.readout.counts}'; });
    withInputs('output-empty', 'outputs: {}', doc => { doc.outputs = {}; });
    withInputs('output-gone', 'no outputs', doc => { delete doc.outputs; });
    withInputs('output-number', 'outputs: 5', doc => { doc.outputs = 5; });
    withInputs('output-list', 'outputs as a list', doc => { doc.outputs = ['${tasks.readout.counts}']; });
    withInputs('input-gone', 'an input that is used, removed', doc => { delete doc.inputs.shots; });
    withInputs('input-none', 'inputs: 5', doc => { doc.inputs = 5; });
    withInputs('input-expr', 'a parameter written with an input', doc => { doc.tasks.scan.bind.theta = '2*${inputs.readout_phase} + pi/4'; });
    withInputs('input-expr-range', 'a range written with an input', doc => { doc.tasks.scan.bind.phi = { from: '${inputs.readout_phase}', to: '${inputs.readout_phase} + pi', points: 5 }; });
    withInputs('input-sweep', 'a list input that sweeps a parameter', doc => { doc.inputs.readout_phase = [0, 0.5, 1]; });
    withInputs('input-sweep-long', 'a list input in the long form that sweeps a parameter', doc => { doc.inputs.readout_phase = { type: 'list', default: [0, 'pi/2'] }; });
    withInputs('input-long-used', 'long-form inputs that set shots and a parameter', doc => { doc.inputs = { shots: { type: 'integer', default: '2**10', description: 'd' }, readout_phase: { type: 'number', default: 'pi/3' } }; });
    // the fields of each task: values the catalog says they take and values it does not, references, fields of other verbs, and each field removed
    // a count or a precision is also tried at its limits, and given by inputs whose values suit it and do not
    const { taskFields, OWN } = window.qwlBench, copy = x => JSON.parse(JSON.stringify(x));
    const put = (obj, keys, v) => { let o = obj; keys.slice(0, -1).forEach(k => { if (!o[k] || typeof o[k] !== 'object') o[k] = {}; o = o[k]; }); o[keys[keys.length - 1]] = v; };
    const withDoc = (name, id, what, change) => { const doc = copy(seed[name].doc); doc.inputs = { ...(doc.inputs || {}), ...spare }; change(doc); out.push({ id, what, errors: checks(doc).map(e => e.m), yaml: toYAML(doc) }); };
    const valuesFor = (fields, skip) => { const cases = [];
      for (const [keys, spec] of leaves(fields)){
        if (skip.includes(keys[0])) continue;
        for (const v of spec.check ? [] : [...good(spec), ...bad(spec)]) if (v !== '') cases.push([keys, v]);
        cases.push([keys, '${inputs.spare_n}']);
        if (spec.ref && ['integer', 'number'].includes(spec.type)) for (const k of Object.keys(spare)) cases.push([keys, '${inputs.' + k + '}']);
        cases.push([keys, '${tasks.nope.result}']);
        if (keys.length > 1) cases.push([[...keys.slice(0, -1), 'nope'], 1], [keys.slice(0, 1), 5], [keys.slice(0, 1), '${inputs.spare_n}']);
      }
      return cases; };
    const vhosts = { sample: ['bell', 'readout'], estimate: ['estimate', 'energy'], execute: ['calibrated', 'run'], learn_noise: ['noise-learning', 'learn'], calibrate: ['calibrated', 'tune'], minimize: ['vqe', 'search'],
      compute: ['diagonalization-pipeline', 'summary'], launch: ['native-solver', 'solve'], invoke: ['catalog-function', 'solve'], repeat: ['feedback-search', 'search'] };
    for (const [verb, [wl, task]] of Object.entries(vhosts)){
      const fields = taskFields(seed[wl].doc, verb, task), cases = valuesFor(fields, OWN[verb] || []);
      cases.push([['nope'], 1]);
      for (const k of ['shots', 'precision', 'dry_run', 'bind', 'options', 'observables', 'resources', 'args', 'needs']) if (!(k in fields)) cases.push([[k], k === 'dry_run' ? true : k === 'shots' ? 10 : k === 'precision' ? 0.1 : k === 'needs' ? [] : {}]);
      cases.forEach(([keys, v], i) => withDoc(wl, `task-${verb}-${i}`, `${verb} ${keys.join('.')} = ${JSON.stringify(v)}`, doc => put(doc.tasks[task], keys, v)));
      Object.keys(seed[wl].doc.tasks[task]).forEach(k => withDoc(wl, `task-${verb}-without-${k}`, `${verb} without ${k}`, doc => { delete doc.tasks[task][k]; }));
    }
    { // the circuits of a task that runs a list: one written as an entry, one by its name alone
      const fields = taskFields(seed['directed-execution'].doc, 'execute', 'run').execute.items.fields;
      valuesFor(fields, ['bind']).forEach(([keys, v], i) => { for (const n of i % 3 ? [0] : [0, 1])
        withDoc('directed-execution', `entry-${n}-${i}`, `execute circuit ${n + 1} ${keys.join('.')} = ${JSON.stringify(v)}`, doc => { const e = doc.tasks.run.execute; if (typeof e[n] === 'string') e[n] = { circuit: e[n] }; put(e[n], keys, v); }); });
    }
    let handN = 0;
    const hand = (name, cases) => cases.forEach(([what, change]) => withDoc(name, `hand-${name}-${handN++}`, `${name}: ${what}`, change));
    // shots and precision of a task, which have their own controls
    const amounts = (key, values) => [...values, ...Object.keys(spare).map(k => '${inputs.' + k + '}')].map(v => [key, v]);
    for (const [name, task, key, values] of [['bell', 'readout', 'shots', [0, -1, 1, 1.5]], ['calibrated', 'run', 'shots', [0, -1, 1]], ['estimate', 'energy', 'precision', [0, 1, 1.5, -0.1, 0.001]], ['vqe', 'search', 'precision', [0, 1, 1.5, -0.1]]])
      hand(name, amounts(key, values).map(([k, v]) => [`${task} ${k} ${JSON.stringify(v)}`, doc => { doc.tasks[task][k] = v; }]));
    hand('vqe', [[0, 0, 0, 0], ['pi/2', 0, 0, 0], [0.1], [true, 0, 0, 0], [[0], 0, 0, 0], [], 5, null, { random: {} }, { random: { seed: 1 } }, { random: { low: '-pi', high: 'pi' } }, { random: { seed: 1, x: 1 } }, { random: { seed: 1.5 } },
      { random: 5 }, { random: {}, x: 1 }, '${inputs.spare_n}', '${tasks.confirm.values.hamiltonian}',
      ['abc', 0, 0, 0], ['some text', 0, 0, 0], ['2*${inputs.spare_n}', 0, 0, 0], ['${inputs.spare_n}', 0, 0, 0], ['2*${inputs.spare_text}', 0, 0, 0], ['${inputs.spare_text}', 0, 0, 0], ['2*${tasks.confirm.values.hamiltonian}', 0, 0, 0], ['1/0', 0, 0, 0],
      { random: { low: 'abc' } }, { random: { low: 'some text', high: 1 } }, { random: { low: '${inputs.spare_n}' } }, { random: { low: '-${inputs.spare_n}', high: '${inputs.spare_n}' } }, { random: { low: true } }].map(v => [`initial ${JSON.stringify(v)}`, doc => { doc.tasks.search.initial = v; }]));
    hand('vqe', [['a circuit with no parameters', doc => { doc.circuits.flat = { qubits: 2, ops: [{ h: 0 }] }; doc.tasks.search.circuit = 'flat'; doc.tasks.search.initial = []; }],
      ['a circuit with a loop', doc => { doc.circuits.ansatz.ops.push({ for: 2, do: [{ h: 0 }] }); }], ['a circuit with box ops', doc => { doc.circuits.ansatz.ops.push({ box: [{ h: 0 }] }); }],
      ['a task with no verb', doc => { doc.tasks.extra = { shots: 5 }; }], ['a task with two verbs', doc => { doc.tasks.confirm.sample = 'ansatz'; }]]);
    const until = (v, also) => [`until ${JSON.stringify(v)}`, doc => { if (v === undefined) delete doc.tasks.search.until; else doc.tasks.search.until = v; if (also) also(doc); }], err = '${tasks.narrow.result.error}';
    hand('feedback-search', [until(err), until({ value: err }), until({ value: err, below: 1, above: 0 }), until({ change_in: err, above: 1 }), until({ change_in: err, below: 1 }), until({ change_in: err, value: err }), until({ below: 1, above: 0 }),
      until({ value: 3, below: 1 }), until({ value: err, equals: 'done' }), until({ value: err, below: '${loop.index}' }), until({ value: err, below: 'x' }), until({ value: err, nope: 1 }), until(undefined), until({}), until(5),
      until({ value: '${tasks.nope.result}', below: 1 }), until({ value: err, below: '${inputs.spare_n}' }), until({ value: err, at_least: '${inputs.spare_text}' }), until({ change_in: err, below: '${inputs.spare_none}' }), until({ value: err, above: '${inputs.spare_expr}' }),
      ['update of something state does not declare', doc => { doc.tasks.search.update.extra = 1; }], ['no state', doc => { delete doc.tasks.search.state; }], ['a state entry named Bad', doc => { doc.tasks.search.state.Bad = 1; }],
      ['max_iterations from the loop index', doc => { doc.tasks.search.max_iterations = '${loop.index}'; }], ['a state entry more', doc => { doc.tasks.search.state.step = 'pi/8'; }]]);
    hand('native-solver', [[], ['a'], ['a', 5], 'prog', ['${inputs.j}'], null, ['prog', '--n=${inputs.spare_n}']].map(v => [`launch ${JSON.stringify(v)}`, doc => { doc.tasks.solve.launch = v; }]));
    hand('native-solver', [['a file of another kind', doc => { doc.tasks.solve.files['a.md'] = 1; }], ['a text file more', doc => { doc.tasks.solve.files['a.txt'] = 1; }], ['env of text', doc => { doc.tasks.solve.env = { A: 'x' }; }],
      ['env of a number', doc => { doc.tasks.solve.env = { A: 1 }; }], ['resources', doc => { doc.tasks.solve.resources = { cpus: 4, memory: '8G', gpus: 0, nodes: 2, mpi_tasks: 8, walltime: '2h' }; doc.tasks.solve.mpi = true; }],
      ['a managed workflow', doc => { doc.runtime = { type: 'managed_workflow' }; }], ['a managed workflow job of two days', doc => { doc.runtime = { type: 'managed_workflow' }; doc.tasks.solve.resources = { walltime: '2d' }; }],
      ['a managed workflow job of one day', doc => { doc.runtime = { type: 'managed_workflow' }; doc.tasks.solve.resources = { walltime: '1d' }; }],
      ['a managed workflow job of 90000 seconds', doc => { doc.runtime = { type: 'managed_workflow' }; doc.tasks.solve.resources = { walltime: 90000 }; }],
      ['a managed workflow MPI job on two nodes', doc => { doc.runtime = { type: 'managed_workflow' }; doc.tasks.solve.mpi = true; doc.tasks.solve.resources = { nodes: 2 }; }],
      ['a managed workflow job on two nodes without MPI', doc => { doc.runtime = { type: 'managed_workflow' }; doc.tasks.solve.resources = { nodes: 2 }; }]]);
    hand('catalog-function', [['a title alone in the catalog', doc => { doc.tasks.solve.invoke = 'optimizer'; }], ['a title alone as a managed workflow', doc => { doc.tasks.solve.invoke = 'optimizer'; doc.tasks.solve.service = 'managed_workflow'; }],
      ['provider/title with the catalog named', doc => { doc.tasks.solve.service = 'catalog'; }], ['a title of two words', doc => { doc.tasks.solve.invoke = 'two words'; }]]);
    hand('diagonalization-pipeline', [['a function', doc => { doc.tasks.summary.compute.python = 'lib.mod:fn'; }], ['a function with no module', doc => { doc.tasks.summary.compute.python = 'fn'; }], ['no function', doc => { doc.tasks.summary.compute = {}; }],
      ['a function in another language', doc => { doc.tasks.summary.compute.julia = 'x'; }], ['memory', doc => { doc.tasks.summary.resources = { memory: '512M' }; }], ['needs', doc => { doc.tasks.summary.needs = ['sample', 'diagonalize']; }],
      ['needs a task that is not there', doc => { doc.tasks.summary.needs = ['nope']; }], ['needs as text', doc => { doc.tasks.summary.needs = 'sample'; }], ['needs itself', doc => { doc.tasks.summary.needs = ['summary']; }]]);
    hand('calibrated', [['a boxed circuit run as a circuit, with randomizations', doc => { doc.tasks.run.as = 'circuit'; }], ['a boxed circuit run as a circuit', doc => { doc.tasks.run.as = 'circuit'; delete doc.tasks.run.randomizations; }],
      ['shape in place of randomizations', doc => { delete doc.tasks.run.randomizations; doc.tasks.run.shape = [2, 3]; }], ['shape and randomizations', doc => { doc.tasks.run.shape = [2, 3]; }], ['an empty shape', doc => { delete doc.tasks.run.randomizations; doc.tasks.run.shape = []; }],
      ['shots from another task', doc => { doc.tasks.plan = { compute: { python: 'lib.plan:shots' } }; doc.tasks.run.shots = '${tasks.plan.result}'; }], ['no shots', doc => { delete doc.tasks.run.shots; }],
      ['a dry run of one task in a session', doc => { doc.tasks.run.dry_run = true; }], ['a dry run switched off', doc => { doc.tasks.run.dry_run = false; }]]);
    hand('directed-execution', [['a setting of one circuit on a task that runs a list', doc => { doc.tasks.run.randomizations = 4; }], ['a circuit that is not there', doc => { doc.tasks.run.execute[1] = 'nope'; }], ['no circuits', doc => { doc.tasks.run.execute = []; }],
      ['an entry with no circuit', doc => { doc.tasks.run.execute[1] = { as: 'circuit' }; }], ['an entry that is a number', doc => { doc.tasks.run.execute[1] = 5; }], ['a dry run of one task', doc => { doc.tasks.run.dry_run = true; }],
      ['noise learning on a circuit without boxes', doc => { doc.tasks.learn = { learn_noise: 'plain' }; }], ['noise learning on a boxed circuit that injects no noise', doc => { doc.tasks.learn = { learn_noise: 'ghz' }; }],
      ['samplex for a circuit without boxes', doc => { doc.tasks.run.execute[1] = { circuit: 'plain', as: 'samplex' }; }], ['bind on a task that runs a list', doc => { doc.tasks.run.bind = {}; }]]);
    hand('noise-learning', [['boxing that injects no noise', doc => { doc.circuits.ghz.boxing.inject_noise_targets = 'none'; }], ['two circuits', doc => { doc.circuits.more = copy(doc.circuits.ghz); doc.tasks.learn.learn_noise = ['ghz', 'more']; }],
      ['no circuits', doc => { doc.tasks.learn.learn_noise = []; }], ['the server-side learner', doc => { doc.tasks.learn.implementation = 'server'; }]]);
    // parameter values: numbers, expressions and inputs that work out and that do not; lists; ranges by points and by step
    hand('ghz-phase', ['1/0', '2*${inputs.spare_text}', '${inputs.spare_text}', '${inputs.spare_list}', [], [0, 'abc'], [0, 1], [0, '1/0'], 'abc', '${inputs.spare_none}', '${inputs.spare_on}', '${inputs.spare_expr}', '2*${inputs.spare_n}', '2**100', '2**2000', true, null, { a: 1 }]
      .map(v => [`scan theta ${JSON.stringify(v)}`, doc => { doc.tasks.scan.bind.theta = v; if (Array.isArray(v) || /list/.test(String(v))) doc.tasks.scan.sweep = 'grid'; }]));
    hand('ghz-phase', [{ from: 0, to: 'pi', points: 1 }, { from: 0, to: 1, points: 1000 }, { from: 0, to: 1, points: 0 }, { from: 0, to: 1, points: -3 }, { from: 0, to: 1, points: 2.5 }, { from: 0, to: 1, points: '${inputs.spare_n}' },
      { from: 0, to: 1, points: '${inputs.spare_text}' }, { from: 0, to: 1, points: '${inputs.spare_zero}' }, { from: 0, to: 1, points: '2*4' }, { from: 0, to: 1, step: 0 }, { from: 0, to: 1, step: -1 }, { from: 1, to: 0, step: 0.1 }, { from: 1, to: 0, step: -0.1 },
      { from: 0, to: 1, step: 0.25 }, { from: 'abc', to: 1, points: 3 }, { from: 0, to: 1, points: 3, spacing: 'log' }, { from: 1, to: 10, points: 3, spacing: 'log' }, { from: '1/0', to: 1, points: 3 }, { from: '${inputs.spare_text}', to: 1, points: 3 },
      { from: 0, to: 1, step: '${inputs.spare_half}' }, { from: 0, to: 1, step: '${inputs.spare_zero}' }, { from: 1, to: 1, points: 3 }, { from: 0, to: 0, step: 0.1 }, { from: 0, to: 1 }, { from: 0, to: 1, points: 3, step: 0.5 }, { from: 0, to: 1, points: 3, extra: 1 },
      { from: 0, to: 1, points: 3, spacing: 'cubic' }, { from: 1, to: 2, step: 0.5, spacing: 'log' }, { to: 1, points: 3 }, { from: 0, to: 1, points: 3, spacing: 'even' }]
      .map(v => [`scan phi ${JSON.stringify(v)}`, doc => { doc.tasks.scan.bind.phi = v; }]));
    // a vector of parameters: a value for each entry, or a list of such lists
    hand('estimate', [[0.1, 0.2], [0.1], [0.1, 0.2, 0.3], ['pi/2', '2*${inputs.points}'], ['abc', 0], [[0.1, 0.2], [0.3, 0.4]], [[0.1, 0.2], [0.3]], [[0.1, 0.2], ['abc', 0.4]], [[0.1, 0.2], 0.3], [], 0.5, 'pi', '${tasks.nope.result}', '${inputs.spare_list}', '${inputs.spare_n}', '${inputs.spare_text}', { from: 0, to: 1, points: 3 }]
      .map(v => [`energy phi ${JSON.stringify(v)}`, doc => { doc.tasks.energy.bind.phi = v; doc.tasks.energy.sweep = 'grid'; }]));
    hand('bell', [['a dry run of one task on the ideal simulator', doc => { doc.tasks.readout.dry_run = true; }], ['a description', doc => { doc.tasks.readout.description = 'Read the Bell pair out'; }]]);
    // circuits: every setting with values it takes and values it does not, on a circuit of each kind
    let circN = 0;
    const circ = (name, cases) => cases.forEach(([what, change]) => withDoc(name, `circ-${name}-${circN++}`, `${name}: ${what}`, change));
    for (const [wl, cn] of [['bell', 'bell'], ['directed-execution', 'ghz'], ['feedforward', 'teleport'], ['feedforward', 'ghz'], ['diagonalization', 'evolve']]){
      const cases = valuesFor(Object.fromEntries(Object.entries(CAT.circuit).filter(([k]) => k !== 'ops')), []);
      cases.push([['nope'], 1], [['transpile'], {}], [['boxing'], {}], [['library'], { name: 'QFT', args: { num_qubits: 3 } }], [['python'], 'lib.mod:build'], [['qasm_file'], 'ghz.qasm'], [['qpy_file'], 'ghz.qpy']);
      circ(wl, cases.map(([keys, v]) => [`circuit ${cn} ${keys.join('.')} = ${JSON.stringify(v)}`, doc => put(doc.circuits[cn], keys, v)]));
      circ(wl, Object.keys(seed[wl].doc.circuits[cn]).map(k => [`circuit ${cn} without ${k}`, doc => { delete doc.circuits[cn][k]; }]));
    }
    // the sizes of a circuit: one number, named registers, an input; and gates that then fit or do not
    const sizes = [0, 1, 2, 3, 1000, -1, 2.5, '2', true, null, ...Object.keys(spare).map(k => '${inputs.' + k + '}'), '${inputs.nope}', '${tasks.readout.counts}', '${env.N}', '${circuits.bell}',
      { q: 2 }, { q: 1 }, { a: 1, b: 1 }, { a: 2 }, { a: 3, b: 4 }, {}, { A: 2 }, { a: 0 }, { a: '2' }, { a: 1.5 }, { '9a': 2 }, { a: '${inputs.spare_n}' }];
    for (const key of ['qubits', 'clbits']) circ('bell', sizes.map(v => [`bell ${key} = ${JSON.stringify(v)}`, doc => { doc.circuits.bell[key] = v; }]));
    circ('bell', sizes.map(v => [`bell clbits = ${JSON.stringify(v)}, with a measurement into them`, doc => { const c = doc.circuits.bell; c.clbits = v; c.ops = [{ h: 0 }, { measure: { 0: 0, 1: 1 } }]; }]));
    circ('estimate', sizes.map(v => [`estimate ansatz qubits = ${JSON.stringify(v)}`, doc => { doc.circuits.ansatz.qubits = v; }]));
    circ('feedforward', [['teleport with a smaller register', c => { c.qubits.link = 1; }], ['teleport with a larger register', c => { c.qubits.link = 5; }], ['teleport without a register the gates use', c => { delete c.qubits.msg; }],
      ['teleport with a spare register', c => { c.qubits.spare = 2; }], ['teleport with one number of qubits', c => { c.qubits = 3; }], ['teleport with one number of classical bits', c => { c.clbits = 3; }], ['teleport with no classical bits', c => { delete c.clbits; }],
      ['teleport with a smaller classical register', c => { c.clbits.bell = 1; }], ['teleport without its classical output', c => { delete c.clbits.out; }], ['teleport with registers in another order', c => { c.qubits = { link: 2, msg: 1 }; }],
      ['teleport with sizes from an input', c => { c.qubits = '${inputs.spare_n}'; }], ['teleport with classical sizes from an input', c => { c.clbits = '${inputs.spare_n}'; }]]
      .map(([what, f]) => [what, doc => f(doc.circuits.teleport)]));
    // one operation at a time, in a circuit that otherwise samples: what a gate, a measurement, a branch, a loop and a box may hold
    const op = (v, more) => [`bell with ${JSON.stringify(v)}${more ? ' and ' + JSON.stringify(more) : ''}`, doc => { const c = doc.circuits.bell; Object.assign(c, more || {}); c.ops = [{ h: 0 }, v, 'measure_all'];
      if (Array.isArray(c.parameters)) doc.tasks.readout.bind = Object.fromEntries(c.parameters.filter(p => typeof p === 'string' || (p && typeof p.vector === 'string' && p.length > 0)).map(p => (typeof p === 'string' ? [p, 0.1] : [p.vector, Array(p.length).fill(0.1)]))); }];
    const TH = { parameters: ['theta'] }, PH = { parameters: [{ vector: 'phi', length: 2 }] }, CL = { clbits: 2 }, CR = { clbits: { c: 1, d: 1 } };
    circ('bell', [0, 1, 2, -1, 1.5, true, null, 'q', 'q[0]', 'q[1]', 'q[2]', 'q[01]', 'r', 'r[0]', 'Q[0]', '0', 'q[0', [0, 1], [0, 5], ['q', 1], [], { a: 1 }, [[0]]].map(v => op({ h: v })));
    circ('bell', [[0, 1], [1, 0], [0, 0], [0], 0, [0, 1, 0], ['q[0]', 'q[1]'], ['q[0]', 'q[0]'], ['q[0]', 0], ['q', 'q[1]'], ['q[0]', 'q[2]'], [0, 2], [0, 'r[0]'], 'q', [0, null], [0, 1.5]].map(v => op({ cx: v })));
    circ('bell', [op({ ccx: [0, 1, 0] }), op({ ccx: [0, 1, 2] }, { qubits: 3 }), op({ swap: [1, 0] }), op({ cnot: [0, 1] }), op({ toffoli: [0, 1, 1] }), op({ CX: [0, 1] }), op({ h: 0, x: 1 }), op({}), op(5), op(null), op([{ h: 0 }]), op('barrier'), op('measure_all'), op('nope'), op('h'),
      op({ reset: 0 }), op({ reset: [0, 1] }), op({ reset: 'q' }), op({ reset: 5 }), op({ barrier: [0, 1] }), op({ barrier: 'q' }), op({ barrier: 7 }), op({ barrier: [] }), op({ 'reset(1)': 0 }), op({ 'h h': 0 }), op({ '9h': 0 }), op({ 'h(': 0 }),
      op({ delay: { duration: 10, qubits: 0 } }), op({ delay: { duration: 10, qubits: [0, 1], unit: 'ns' } }), op({ delay: { duration: 10, qubits: 0, unit: 'years' } }), op({ delay: { duration: 10 } }), op({ delay: { qubits: 0 } }), op({ delay: 10 }), op({ delay: { duration: 10, qubits: [0, 5] } }),
      op({ delay: { duration: 'x', qubits: 0 } }), op({ delay: { duration: 10, qubits: 'q', unit: null } }), op({ delay: { duration: 10, qubits: 0, units: 'ns' } }), op({ delay: { duration: 10, qubits: 0, unit: 'ns', note: 'idle' } }),
      op({ instruction: { python: 'lib.gates:Custom', qubits: [0], arg: { a: 1 } } }), op({ instruction: { python: 'lib.gates:Custom', qubits: [0], args: { a: 1 }, clbit: [0] } }, CL),
      op({ instruction: { python: 'lib.gates:Custom', qubits: [0] } }), op({ instruction: { python: 'Custom', qubits: [0] } }), op({ instruction: { python: 'lib.gates:Custom' } }), op({ instruction: { qubits: [0] } }), op({ instruction: 5 }),
      op({ instruction: { python: 'lib.gates:Custom', qubits: [0, 9] } }), op({ instruction: { python: 'lib.gates:Custom', qubits: [0], clbits: [0] } }), op({ instruction: { python: 'lib.gates:Custom', qubits: [0], clbits: [0] } }, CL),
      op({ instruction: { python: 'lib.gates:Custom', qubits: [0], clbits: [5] } }, CL), op({ instruction: { python: 'lib.gates:Custom', qubits: 'q', clbits: null, args: { a: 1 } } })]);
    circ('bell', [[{ 0: 0 }], [{ 0: 0 }, CL], [{ 0: 0, 1: 1 }, CL], [{ 0: 2 }, CL], [{ 2: 0 }, CL], [{ 'q[0]': 'c[0]' }, CL], [{ 'q[0]': 'c[0]' }, CR], [{ 'q[0]': 'd[0]' }, CR], [{ 'q[0]': 'd[1]' }, CR], [{ q: 'c' }, CL], [{ q: 'd' }, CL], [{ r: 'c' }, CL],
      [{}, CL], [5, CL], [[0, 0], CL], [{ 0: 'c' }, CL], [{ 0: null }, CL], [{ 0: 0 }, { clbits: '${inputs.spare_n}' }], [{ 0: 9 }, { clbits: '${inputs.spare_n}' }], [{ 'q[0]': 'zz[4]' }, { clbits: '${inputs.spare_n}' }], [{ 0: 0 }, { qubits: '${inputs.spare_n}', clbits: 1 }],
      [{ 9: 0 }, { qubits: '${inputs.spare_n}', clbits: 1 }], [{ '-1': 0 }, CL], [{ 1.5: 0 }, CL]].map(([v, more]) => op({ measure: v }, more)));
    // a whole register is measured into a register of its size; one qubit may go into every bit of a register
    const QR = { qubits: { a: 2, b: 1 } }, N = '${inputs.spare_n}', inLoop = m => ({ for: 2, do: [{ measure: m }] });
    circ('bell', [[{ q: 'c' }, { clbits: 3 }], [{ q: 'c' }, { clbits: 1 }], [{ q: 'c' }, CR], [{ q: 'd' }, { clbits: { c: 1, d: 2 } }], [{ q: 'd' }, { clbits: { c: 2, d: 3 } }], [{ q: 0 }, CL], [{ q: 1 }, CL], [{ q: 'c[1]' }, CL], [{ q: 'c[0]' }, { clbits: 1 }],
      [{ 'q[1]': 'c' }, { clbits: 3 }], [{ 1: 'c' }, { clbits: 3 }], [{ q: 'c' }, { qubits: 1, clbits: 3 }], [{ q: 0 }, { qubits: 1, clbits: 3 }], [{ q: 'c' }, { qubits: 1, clbits: 1 }], [{ q: 'c' }, { qubits: 3, clbits: 3 }], [{ q: 'c' }, { qubits: 3, clbits: 2 }],
      [{ a: 'c', b: 'c' }, { ...QR, clbits: 2 }], [{ a: 'c' }, { ...QR, clbits: 3 }], [{ b: 'c' }, { ...QR, clbits: 3 }], [{ a: 'c[0]' }, { ...QR, clbits: 2 }], [{ b: 'c[0]' }, { ...QR, clbits: 2 }], [{ 2: 'c' }, { ...QR, clbits: 3 }], [{ a: 'c', b: 2 }, { ...QR, clbits: 3 }],
      [{ a: 'x', b: 'y' }, { ...QR, clbits: { x: 2, y: 1 } }], [{ a: 'y', b: 'x' }, { ...QR, clbits: { x: 2, y: 1 } }], [{ 'a[0]': 'x', 'a[1]': 'y' }, { ...QR, clbits: { x: 2, y: 1 } }], [{ 0: 0, a: 'y' }, { ...QR, clbits: { x: 2, y: 1 } }],
      [{ q: 'c' }, { qubits: N, clbits: 3 }], [{ q: 'c' }, { qubits: N, clbits: 2 }], [{ q: 'c' }, { qubits: N, clbits: N }], [{ q: 'c' }, { qubits: 3, clbits: N }], [{ q: 'c' }, { qubits: 2, clbits: N }], [{ q: 'c' }, { qubits: 1, clbits: N }], [{ q: 0 }, { qubits: N, clbits: 1 }],
      [{ q: 'c[0]' }, { qubits: N, clbits: 3 }], [{ 'q[0]': 'c' }, { qubits: N, clbits: 2 }], [{ 0: 'c' }, { qubits: 2, clbits: N }], [{ q: 'x' }, { qubits: N, clbits: { x: 3 } }], [{ q: 'x' }, { qubits: N, clbits: { x: 2, y: 1 } }], [{ a: 'c' }, { ...QR, clbits: N }],
      [{ b: 'c' }, { ...QR, clbits: N }], [{ a: 0 }, { ...QR, clbits: N }], [{ q: 'c' }, { qubits: N, clbits: '${inputs.spare_half}' }], [{ q: 'c' }, { qubits: '${inputs.spare_zero}', clbits: 3 }]]
      .map(([v, more]) => { const [what, change] = op({ measure: v }, more); return ['a measured register: ' + what, change]; }));
    circ('bell', [[inLoop({ q: 'c' }), CL], [inLoop({ q: 'c' }), { clbits: 3 }], [inLoop({ q: 'c' }), { qubits: N, clbits: 2 }], [inLoop({ q: 'c' }), { qubits: N, clbits: N }], [{ if: 'c[0] == 1', then: [{ measure: { q: 'c' } }] }, { clbits: 3 }], [{ if: 'c[0] == 1', then: [{ x: 1 }], else: [{ measure: { q: 1 } }] }, CL],
      [{ if: 'c[0] == 1', then: [{ measure: { q: 'c' } }], else: [{ measure: { q: 'c' } }] }, CL], [{ for: 2, do: [{ if: 'c[0] == 1', then: [{ measure: { q: 'c' } }] }] }, { clbits: 1 }], [{ while: 'c[0] == 0', do: [{ measure: { q: 0 } }] }, { qubits: N, clbits: 1 }], [{ while: 'c[0] == 0', do: [{ measure: { 'q[0]': 0 } }] }, { qubits: N, clbits: 1 }]]
      .map(([v, more]) => { const [what, change] = op(v, more); return ['a measured register, inside: ' + what, change]; }));
    // an input sets the size (spare_n holds 3): the operations fit that many qubits, or classical bits
    const QS = { qubits: N }, CS = { clbits: N }, sized = (v, more) => { const [what, change] = op(v, more); return ['sized by an input: ' + what, change]; };
    circ('bell', [...[0, 2, 3, 7, 'q[2]', 'q[3]', 'q', 'r[0]', [0, 2], [0, 3]].map(v => sized({ h: v }, QS)), ...[[0, 2], [2, 0], [0, 3], ['q[0]', 'q[2]'], ['q[0]', 'q[3]'], [0, 'r[0]']].map(v => sized({ cx: v }, QS)),
      sized({ ccx: [0, 1, 2] }, QS), sized({ ccx: [0, 1, 3] }, QS), sized({ reset: 2 }, QS), sized({ reset: 3 }, QS), sized({ barrier: [0, 2] }, QS), sized({ barrier: [0, 3] }, QS), sized({ delay: { duration: 8, qubits: [2] } }, QS), sized({ delay: { duration: 8, qubits: [3] } }, QS),
      sized({ instruction: { python: 'lib.g:G', qubits: [2] } }, QS), sized({ instruction: { python: 'lib.g:G', qubits: [3] } }, QS), sized({ for: 2, do: [{ x: 2 }] }, QS), sized({ for: 2, do: [{ x: 3 }] }, QS), sized({ for: 2, do: [{ for: 2, do: [{ cx: [3, 0] }] }] }, QS),
      ...[{ 0: 2 }, { 0: 3 }, { 0: 'c[2]' }, { 0: 'c[3]' }, { 0: 'd[0]' }, { 1: 'c' }, { 0: 0, 1: 4 }].map(v => sized({ measure: v }, CS)), sized({ if: 'c[2] == 1', then: [{ x: 1 }] }, CS), sized({ if: 'c[3] == 1', then: [{ x: 1 }] }, CS), sized({ if: 'c == 7', then: [{ x: 1 }] }, CS),
      sized({ if: 'd == 1', then: [{ x: 1 }] }, CS), sized({ if: '2 == 1', then: [{ x: 1 }] }, CS), sized({ if: '3 == 1', then: [{ x: 1 }] }, CS), sized({ while: 'c[3] == 0', do: [{ x: 1 }] }, CS), sized({ while: 'c[2] == 0', do: [{ x: 1 }] }, CS),
      sized({ instruction: { python: 'lib.g:G', qubits: [0], clbits: [2] } }, CS), sized({ instruction: { python: 'lib.g:G', qubits: [0], clbits: [3] } }, CS), sized({ measure: { 2: 2 } }, { qubits: N, clbits: N }), sized({ measure: { 3: 0 } }, { qubits: N, clbits: N }),
      sized({ measure: { 0: 3 } }, { qubits: N, clbits: N }), sized({ h: 7 }, { qubits: '${inputs.spare_zero}' }), sized({ h: 7 }, { qubits: '${inputs.spare_half}' }), sized({ h: 7 }, { qubits: '${inputs.spare_text}' }), sized({ h: 7 }, { qubits: '${inputs.nope}' })]);
    circ('bell', ['rz', 'rz()', 'rz(0.1)', 'rz(0.1, 0.2)', 'h(0.1)', 'rz(pi/2)', 'rz(2*pi)', 'rz(-pi)', 'rz(+pi)', 'rz(2**-1)', 'rz(1e-3)', 'rz(.5)', 'rz(5.)', 'rz(2pi)', 'rz(pi pi)', 'rz((pi))', 'rz((pi)', 'rz(pi))', 'rz(sin(pi))', 'rz(pi//2)', 'rz(pi % 2)', 'rz(pi,)', 'rz(,)',
      'rz(a.b)', 'rz("x")', 'RZ(pi)', 'rz(pi', 'rz (pi)', ' rz( pi ) ', 'rz(Pi)', 'rz(theta)', 'rz(1/0)', 'rz(2 * (pi + 1) / 3 - 0.5)', 'rz(pi[0])', 'rz(1[0])', 'rz(${inputs.spare_n})', 'rz(2*${inputs.spare_half})', 'rz(${inputs.spare_text})', 'rz(${inputs.nope})',
      'rz(${tasks.readout.counts})', 'rz(${env.X})', 'rz(${inputs})', 'rz(2${inputs.spare_n})', 'rz(${inputs.spare_n}${inputs.spare_n})', 'u(0.1, 0.2, 0.3)', 'u(0.1, 0.2)', 'u(pi, (1, 2), 3)', 'u(pi, [1, 2], 3)', 'p(pi)', 'rz(1 if 1 else 2)', 'rz(~1)', 'rz(1j)', 'rz(- - 1)', 'rz(2 ** 3 ** 2)',
      'rz(1 +)', 'rz(* 1)', 'rz(1 2)', 'rz(1..2)', 'rz(1e)', 'rz(e1)'].map(k => op({ [k]: 0 })));
    circ('bell', [['rz(theta)', TH], ['rz(2*theta + pi)', TH], ['rz(-theta**2)', TH], ['rz(theta[0])', TH], ['rz(Theta)', TH], ['rz(thet)', TH], ['rz(theta theta)', TH], ['rz(0.5)', TH], ['rz(phi[0])', PH], ['rz(phi[1])', PH], ['rz(phi[2])', PH], ['rz(phi)', PH], ['rz(phi[-1])', PH],
      ['rz(phi[1.0])', PH], ['rz(phi[0][0])', PH], ['rz((phi)[0])', PH], ['rz(phi[0] + phi[1])', PH], ['rz(phi[0] + phi[1.0])', PH], ['rz(phi[0] + phi[2 - 1])', PH], ['rz(phi[0] + (phi)[1])', PH], ['rz(phi[1 - 1])', PH], ['rz(phi[ 1 ])', PH], ['rz(phi [1])', PH], ['rz(phi[theta])', PH], ['rz(phi[])', PH], ['rz(2*phi[0]/pi)', PH],
      ['rz(theta + phi[0])', { parameters: ['theta', { vector: 'phi', length: 2 }] }], ['rz(theta)', { parameters: ['theta', 'theta'] }], ['rz(Theta)', { parameters: ['Theta'] }], ['rz(a) ', { parameters: ['a', 'a'] }], ['rz(theta)', { parameters: [{ vector: 'theta', length: 2 }, 'theta'] }], ['rz(pi)', { parameters: ['pi'] }], ['rz(a)', { parameters: ['A'] }],
      ['rz(v[0])', { parameters: [{ vector: 'v', length: 0 }] }], ['rz(v[0])', { parameters: [{ vector: 'v' }] }], ['rz(v[0])', { parameters: [{ vector: 'v', length: 2, more: 1 }] }], ['rz(v[0])', { parameters: [{ vector: 'v', length: '2' }] }], ['rz(a)', { parameters: [5] }], ['rz(a)', { parameters: 'a' }],
      ['rz(a)', { parameters: [null] }], ['rz(a)', { parameters: ['a', 'b'] }], ['rz(a)', { parameters: [] }], ['rz(0.1)', { parameters: [] }], ['rz(a_1)', { parameters: ['a_1'] }], ['rz(a)', { parameters: ['${inputs.spare_n}'] }], ['rz(v[1])', { parameters: [{ vector: 'v', length: 1 }] }]]
      .map(([k, more]) => op({ [k]: 0 }, more)));
    const M = { measure: { 0: 0 } }, X = [{ x: 1 }];
    circ('bell', [[{ if: 'c[0] == 1', then: X }, CL], [{ if: 'c[0] == 1', then: X }], [{ if: 'c == 1', then: X }, CL], [{ if: 'c == 3', then: X, else: [{ h: 1 }] }, CL], [{ if: '0 == 1', then: X }, CL], [{ if: '5 == 1', then: X }, CL], [{ if: 'c[0] = 1', then: X }, CL], [{ if: 'c[0] == x', then: X }, CL],
      [{ if: 'd[0] == 1', then: X }, CR], [{ if: 'e[0] == 1', then: X }, CR], [{ if: 'c[1] == 1', then: X }, CR], [{ if: 'c[0] == 1' }, CL], [{ if: 'c[0] == 1', then: [] }, CL], [{ if: 'c[0] == 1', then: X, else: [] }, CL], [{ if: 'c[0] == 1', then: X, more: 1 }, CL], [{ if: 'c[0] == 1', then: [{ h: 9 }] }, CL],
      [{ if: 'c[0] == 1', then: X, else: [{ h: 9 }] }, CL], [{ if: 1, then: X }, CL], [{ if: 'c[0] == 1', then: 'x' }, CL], [{ if: ' c[0]==1 ', then: X }, CL], [{ if: 'c[0] == 1', then: [{ if: 'c[1] == 0', then: [{ cx: [0, 0] }] }] }, CL],
      [{ for: 3, do: X }], [{ for: 0, do: X }], [{ for: -1, do: X }], [{ for: '3', do: X }], [{ for: 2.5, do: X }], [{ for: true, do: X }], [{ for: '${inputs.spare_n}', do: X }], [{ for: '${inputs.nope}', do: X }], [{ for: '${tasks.readout.counts}', do: X }], [{ for: 3 }], [{ for: 3, do: [] }], [{ for: 3, do: X, more: 1 }],
      [{ for: 3, do: [{ h: 9 }] }], [{ for: 3, then: X }], [{ while: 'c[0] == 0', do: X }, CL], [{ while: 'c[0] == 0', do: X }], [{ while: 'nope', do: X }, CL], [{ while: 'c[0] == 0' }, CL], [{ for: 2, while: 'c[0] == 0', do: X }, CL], [{ for: 2, do: [{ for: 2, do: [{ rz: 0 }] }] }],
      [{ box: X }], [{ box: [] }], [{ box: X, annotations: ['twirl'] }], [{ box: X, annotations: [{ twirl: { group: 'pauli' } }] }], [{ box: X, annotations: [{ twirl: { nope: 1 } }] }], [{ box: X, annotations: ['nope'] }], [{ box: X, annotations: [{ inject_noise: {} }] }], [{ box: X, annotations: [{ inject_noise: { ref: 'r' } }] }],
      [{ box: X, annotations: [{ change_basis: { mode: 'measure' } }, 'twirl'] }], [{ box: X, annotations: [{ twirl: 5 }] }], [{ box: X, annotations: [{ twirl: {}, inject_noise: { ref: 'r' } }] }], [{ box: X, annotations: [] }], [{ box: X, annotations: null }], [{ box: X, annotations: [5] }], [{ box: X, more: 1 }], [{ box: [{ h: 9 }] }],
      [{ if: 'c[0] == 1', then: X, for: 2, do: X }, CL], [{ box: X, for: 2, do: X }]].map(([v, more]) => op(v, more)));
    circ('bell', [['no operations', doc => { doc.circuits.bell.ops = []; }], ['operations that are not a list', doc => { doc.circuits.bell.ops = 'h'; }], ['no measurement', doc => { doc.circuits.bell.ops = [{ h: 0 }]; }], ['no measurement, with measure_all on', doc => { const c = doc.circuits.bell; c.ops = [{ h: 0 }]; c.measure_all = true; }],
      ['no measurement, with measure_all off', doc => { const c = doc.circuits.bell; c.ops = [{ h: 0 }]; c.measure_all = false; }], ['a measurement inside a branch only', doc => { const c = doc.circuits.bell; c.clbits = 2; c.ops = [M, { if: 'c[0] == 1', then: X }]; }],
      ['an instruction with classical bits as its only measurement', doc => { const c = doc.circuits.bell; c.clbits = 2; c.ops = [{ instruction: { python: 'lib.g:M', qubits: [0], clbits: [0] } }]; }],
      ['two ways of writing it', doc => { doc.circuits.bell.qasm3 = 'OPENQASM 3.0;'; }], ['arguments, which a Python source takes', doc => { doc.circuits.bell.args = { a: 1 }; }], ['an index, which a QPY file takes', doc => { doc.circuits.bell.index = 0; }],
      ['a parameter no gate uses', doc => { doc.circuits.bell.parameters = ['theta']; doc.tasks.readout.bind = { theta: 0.1 }; }], ['a parameter no gate uses and no task sets', doc => { doc.circuits.bell.parameters = ['theta']; }],
      ['a circuit that is a number', doc => { doc.circuits.bell = 5; }], ['a second circuit nothing runs', doc => { doc.circuits.spare = { qubits: 1, ops: [{ h: 0 }] }; }], ['a second circuit with a bad gate', doc => { doc.circuits.spare = { qubits: 1, ops: [{ h: 3 }] }; }]]);
    // circuits that come from elsewhere: only their source and what it takes
    circ('diagonalization', [['qubits', c => { c.qubits = 2; }], ['classical bits', c => { c.clbits = 2; }], ['parameters', c => { c.parameters = ['k']; }], ['an index', c => { c.index = 0; }], ['measure_all', c => { c.measure_all = true; }], ['no arguments', c => { delete c.args; }],
      ['arguments that are a list', c => { c.args = [1]; }], ['a function with no module', c => { c.python = 'build'; }], ['a function in a package', c => { c.python = 'a.b.c:d.e'; }], ['a library circuit', c => { delete c.python; delete c.args; c.library = { name: 'QFT', args: { num_qubits: 3 } }; }],
      ['a library circuit with no arguments', c => { delete c.python; delete c.args; c.library = { name: 'QFT' }; }], ['a library circuit with no name', c => { delete c.python; delete c.args; c.library = { args: {} }; }], ['a library name with a space', c => { delete c.python; delete c.args; c.library = { name: 'Q FT' }; }],
      ['a library name that is a number', c => { delete c.python; delete c.args; c.library = { name: 5 }; }], ['a library circuit with something else', c => { delete c.python; delete c.args; c.library = { name: 'QFT', more: 1 }; }], ['a library that is text', c => { delete c.python; delete c.args; c.library = 'QFT'; }],
      ['a QPY file', c => { delete c.python; delete c.args; c.qpy_file = 'c.qpy'; }], ['the second circuit of a QPY file', c => { delete c.python; delete c.args; c.qpy_file = 'c.qpy'; c.index = 1; }], ['a QPY index below 0', c => { delete c.python; delete c.args; c.qpy_file = 'c.qpy'; c.index = -1; }],
      ['an OpenQASM file', c => { delete c.python; delete c.args; c.qasm_file = 'c.qasm'; }], ['OpenQASM text', c => { delete c.python; delete c.args; c.qasm3 = 'OPENQASM 3.0;\nqubit q;\nbit c;\nc = measure q;\n'; }], ['OpenQASM text that measures nothing', c => { delete c.python; delete c.args; c.qasm3 = 'OPENQASM 3.0;\nqubit q;\nh q;\n'; }],
      ['OpenQASM text that measures nothing, with measure_all', c => { delete c.python; delete c.args; c.qasm3 = 'OPENQASM 3.0;\nqubit q;\nh q;\n'; c.measure_all = true; }], ['no source at all', c => { delete c.python; delete c.args; }], ['two sources', c => { c.qasm_file = 'c.qasm'; }]]
      .map(([what, f]) => [`evolve with ${what}`, doc => f(doc.circuits.evolve)]));
    // what a task needs of the circuit it runs, when the circuit's settings change
    circ('noise-learning', [['no boxing', c => { delete c.boxing; }], ['empty boxing', c => { c.boxing = {}; }], ['boxing that injects noise at measurements', c => { c.boxing.inject_noise_targets = 'measures'; }], ['boxes written by hand', c => { delete c.boxing; c.ops = [{ box: c.ops.slice(0, -1) }, 'measure_all']; }]]
      .map(([what, f]) => [`ghz with ${what}`, doc => f(doc.circuits.ghz)]));
    circ('directed-execution', [['no boxing', c => { delete c.boxing; }], ['empty boxing', c => { c.boxing = {}; }], ['boxes written by hand', c => { delete c.boxing; c.ops = [{ box: c.ops.slice(0, -1) }, 'measure_all']; }], ['no measurement', c => { c.ops = c.ops.slice(0, -1); }], ['a loop', c => { c.ops = [{ for: 2, do: c.ops.slice(0, -1) }, 'measure_all']; }]]
      .map(([what, f]) => [`ghz with ${what}`, doc => f(doc.circuits.ghz)]));
    // boxes written by hand, in a circuit the Executor runs: what an annotation may be
    circ('directed-execution', [undefined, ['twirl'], [{ twirl: { group: 'pauli' } }], [{ twirl: { nope: 1 } }], ['nope'], [{ inject_noise: {} }], [{ inject_noise: { ref: 'r' } }], [{ inject_noise: { ref: 'r', site: 'before', nope: 1 } }], [{ change_basis: { mode: 'measure' } }, 'twirl'],
      [{ twirl: 5 }], [{ twirl: {}, inject_noise: { ref: 'r' } }], [], null, [5], 'twirl', { twirl: {} }, { nope: {} }, [null], [['twirl']]]
      .map(a => [`plain as a box with the annotations ${JSON.stringify(a)}`, doc => { const c = doc.circuits.plain; c.ops = [{ box: c.ops.slice(0, -1), ...(a === undefined ? {} : { annotations: a }) }, 'measure_all']; }]));
    for (const wl of ['estimate', 'vqe', 'feedback-search', 'bell']){ const cn = Object.keys(seed[wl].doc.circuits)[0];
      circ(wl, [['a loop', c => { c.ops = [{ for: 2, do: c.ops.filter(o => o !== 'measure_all') }]; }], ['a branch', c => { c.clbits = 1; c.ops = [...c.ops.filter(o => o !== 'measure_all'), { measure: { 0: 0 } }, { if: 'c[0] == 1', then: [{ x: 0 }] }]; }],
        ['a box', c => { c.ops = [{ box: c.ops.filter(o => o !== 'measure_all') }]; }], ['boxing', c => { c.boxing = { enable_gates: true }; }], ['measure_all', c => { c.measure_all = true; }], ['no parameters', c => { delete c.parameters; }], ['one more qubit', c => { c.qubits += 1; }],
        ['named registers', c => { c.qubits = { a: 1, b: c.qubits - 1 || 1 }; }], ['a parameter more', c => { c.parameters = [...(c.parameters || []), 'extra']; }], ['a longer vector', c => { c.parameters = (c.parameters || []).map(p => (typeof p === 'string' ? p : { ...p, length: p.length + 1 })); }],
        ['a shorter vector', c => { c.parameters = (c.parameters || []).map(p => (typeof p === 'string' ? p : { ...p, length: p.length - 1 })); }], ['its scalar parameters as vectors', c => { c.parameters = (c.parameters || []).map(p => (typeof p === 'string' ? { vector: p, length: 1 } : p)); }]]
        .map(([what, f]) => [`${cn} with ${what}`, doc => f(doc.circuits[cn])]));
    }
    // the values a task gives to the parameters of a circuit: in a list of circuits, for a circuit from Python, and as one reference
    let bindN = 0;
    const binds = (name, cases) => cases.forEach(([what, change]) => withDoc(name, `bindc-${bindN++}`, `${name}: ${what}`, change));
    const values = [0.5, 'pi/2', 'abc', [], [0, 1], [0, 'pi'], [0, 'abc'], [[0, 1], [2, 3]], [[0, 1], 2], { from: 0, to: 1, points: 3 }, { from: 0, to: 1 }, { from: 0, to: 1, step: 0 }, { from: 0, to: 'abc', points: 2 }, {}, { nope: 1 }, '${inputs.spare_n}', '${inputs.spare_list}', '${inputs.spare_text}', '${inputs.nope}', '${tasks.nope.result}', null, true];
    const wholes = [{}, null, 5, 'abc', [1], '${inputs.spare_n}', '${tasks.nope.result}'];
    binds('feedforward', values.map(v => [`alpha of circuit 1 = ${JSON.stringify(v)}`, doc => { doc.tasks.run.sample[0].bind.alpha = v; }]));
    binds('feedforward', [...wholes, { alpha: 1, extra: 2 }, { extra: 2 }].map(v => [`the bind of circuit 1 = ${JSON.stringify(v)}`, doc => { doc.tasks.run.sample[0].bind = v; }]));
    binds('feedforward', [['circuit 1 without bind', doc => { delete doc.tasks.run.sample[0].bind; }], ['circuit 1 by its name alone', doc => { doc.tasks.run.sample[0] = 'teleport'; }], ['circuit 1 with a grid of one sweep', doc => { doc.tasks.run.sample[0].sweep = 'grid'; }],
      ['circuit 1 with a sweep and no bind', doc => { doc.tasks.run.sample[0] = { circuit: 'teleport', sweep: 'grid' }; }], ['circuit 2 with values it has no parameters for', doc => { doc.tasks.run.sample[1] = { circuit: 'ghz', bind: { a: 1 } }; }],
      ['circuit 2 with an empty bind', doc => { doc.tasks.run.sample[1] = { circuit: 'ghz', bind: {} }; }], ['circuit 2 with two ranges of different lengths', doc => { doc.tasks.run.sample[1] = { circuit: 'ghz', bind: { a: { from: 0, to: 1, points: 2 }, b: { from: 0, to: 1, points: 3 } } }; }],
      ['circuit 2 with two ranges of different lengths, as a grid', doc => { doc.tasks.run.sample[1] = { circuit: 'ghz', bind: { a: { from: 0, to: 1, points: 2 }, b: { from: 0, to: 1, points: 3 } }, sweep: 'grid' }; }]]);
    binds('diagonalization', values.map(v => [`k of a circuit from Python = ${JSON.stringify(v)}`, doc => { doc.tasks.refine.repeat.sample.bind.k = v; }]));
    binds('diagonalization', [...wholes, { k: 1, other: 2 }].map(v => [`the bind of a circuit from Python = ${JSON.stringify(v)}`, doc => { doc.tasks.refine.repeat.sample.bind = v; }]));
    binds('diagonalization', [['a circuit from Python without bind', doc => { delete doc.tasks.refine.repeat.sample.bind; }]]);
    binds('sweep', [...wholes, { theta: 1, extra: 2 }, { extra: 2 }].map(v => [`the bind of scan = ${JSON.stringify(v)}`, doc => { doc.tasks.scan.bind = v; delete doc.outputs.halfway; }]));
    binds('vqe', [['the whole bind of confirm as one reference', doc => { doc.tasks.confirm.bind = '${tasks.search.parameters}'; }], ['confirm with a value more', doc => { doc.tasks.confirm.bind.extra = 1; }]]);
    const listed = doc => { const t = doc.tasks.energy; t.estimate = [{ circuit: 'ansatz', observables: t.observables, bind: t.bind }]; delete t.observables; delete t.bind; return t.estimate[0]; };
    binds('estimate', [['energy as a list of one circuit', doc => { listed(doc); }], ['energy as a list, with a value missing', doc => { delete listed(doc).bind.phi; }], ['energy as a list, with a value more', doc => { listed(doc).bind.extra = 1; }],
      ['energy as a list, with a vector too short', doc => { listed(doc).bind.phi = [0.4]; }], ['energy as a list, with sweeps of different lengths', doc => { listed(doc).bind.phi = [[0.1, 0.2], [0.3, 0.4]]; }],
      ['energy as a list, with sweeps of different lengths as a grid', doc => { const e = listed(doc); e.bind.phi = [[0.1, 0.2], [0.3, 0.4]]; e.sweep = 'grid'; }], ['energy as a list, with the bind left on the task', doc => { const b = listed(doc).bind; doc.tasks.energy.bind = b; }]]);
    binds('directed-execution', [['circuit 2 with an empty bind', doc => { doc.tasks.run.execute[1] = { circuit: 'plain', bind: {} }; }], ['circuit 2 with a value it has no parameter for', doc => { doc.tasks.run.execute[1] = { circuit: 'plain', bind: { a: 1 } }; }]]);
    // every task given each circuit of its workload in turn, and every list with one circuit taken out or one added
    const { setCircuit, removeEntry } = window.qwlBench;
    let runN = 0;
    for (const name of Object.keys(seed)){
      const walk = tasks => { for (const [tn, t] of Object.entries(tasks)){
        const v = ['sample', 'estimate', 'execute'].find(k => k in t);
        if (v) for (const cn of Object.keys(seed[name].doc.circuits)){
          if (!Array.isArray(t[v])) withDoc(name, `runc-${runN++}`, `${name}: ${tn} given the circuit ${cn}`, doc => setCircuit(doc, tn, null, cn));
          else t[v].forEach((e, i) => {
            withDoc(name, `runc-${runN++}`, `${name}: circuit ${i + 1} of ${tn} exchanged for ${cn}`, doc => setCircuit(doc, tn, i, cn));
            if (!i) withDoc(name, `runc-${runN++}`, `${name}: ${cn} added to ${tn}`, doc => { const l = doc.tasks[tn][v]; l.push(v === 'estimate' ? { circuit: cn, observables: l[l.length - 1].observables } : cn); });
          });
        }
        if (v && Array.isArray(t[v])) t[v].forEach((e, i) => withDoc(name, `runc-${runN++}`, `${name}: circuit ${i + 1} of ${tn} removed`, doc => removeEntry(doc, tn, i)));
        if (t.repeat) walk(t.repeat); } };
      walk(seed[name].doc.tasks);
    }
    // a parameter renamed by the page, in every circuit that has one, and removed while a gate uses it
    const { renameParam, removeParam } = window.qwlBench;
    let parN = 0;
    for (const name of Object.keys(seed)) for (const [cn, c] of Object.entries(seed[name].doc.circuits || {})) (Array.isArray(c.parameters) ? c.parameters : []).forEach((q, i) => {
      for (const to of ['zz_new', 'e3', 'rz']) withDoc(name, `par-ren-${parN++}`, `${name}: parameter ${i + 1} of ${cn} renamed to ${to}`, doc => renameParam(doc, cn, i, to));
      withDoc(name, `par-cut-${parN++}`, `${name}: parameter ${i + 1} of ${cn} removed while a gate uses it`, doc => removeParam(doc, cn, i));
    });
    // gates: every operation of every circuit removed, moved, given another gate, other qubits and other angles, the way the page's editor does each
    const B = window.qwlBench; let opN = 0;
    const gated = (name, kind, what, change) => withDoc(name, `opg-${kind}-${opN++}`, what, change);
    const opsOf = (doc, cn) => doc.circuits[cn].ops;
    const editAll = (name, cn, c, pre = () => {}) => (Array.isArray(c.ops) ? c.ops : []).forEach((op, i) => {
      const k = B.opKind(op), n = c.ops.length, tag = `${name}: operation ${i + 1} of ${cn}`, set = (doc, next) => B.setOp(doc, cn, i, next);
      gated(name, 'del', `${tag} removed`, doc => { pre(doc); B.removeOp(doc, cn, i); });
      if (i < n - 1) gated(name, 'mov', `${tag} moved later`, doc => { pre(doc); B.moveOp(doc, cn, i, 1); });
      if (i > 1) gated(name, 'mov', `${tag} moved to the start`, doc => { pre(doc); B.moveOp(doc, cn, i, -i); });
      const ch = B.bitChoices(c, 'q') || [], cch = B.bitChoices(c, 'c') || [];
      if (k.kind === 'gate'){
        for (const g of ['h', 'rz', 'r', 'u', 'cx', 'rzz', 'cu', 'ccx', 'cswap', 'rcccx']) if (g !== k.name) gated(name, 'gate', `${tag} made ${g}`, doc => { pre(doc); set(doc, B.regate(doc.circuits[cn], opsOf(doc, cn)[i], g)); });
        k.args.forEach((a, j) => { for (const text of ['0.5', 'pi/2', `-(${a})`, `2*(${a}) + \${inputs.spare_half}`, 'nope', '', 'pi/', a + ', 1', ...(Array.isArray(c.parameters) ? c.parameters : []).map(q => (typeof q === 'string' ? q : `${q.vector}[0]`))])
          gated(name, 'ang', `${tag}: angle ${j + 1} set to ${JSON.stringify(text)}`, doc => { pre(doc); set(doc, B.opWithAngle(opsOf(doc, cn)[i], j, text)); }); });
      }
      if (['gate', 'reset', 'barrier', 'delay'].includes(k.kind)){
        const qs = B.opQubits(k), any = !(k.kind === 'gate' && CAT.gates[k.name][1] > 1);
        qs.forEach((_, j) => ch.forEach(o => gated(name, 'qub', `${tag}: qubit ${j + 1} set to ${o.t}`, doc => { pre(doc); set(doc, B.opWithQubit(doc.circuits[cn], opsOf(doc, cn)[i], j, o.v)); })));
        if (any) ch.forEach(o => gated(name, 'qub', `${tag}: also on ${o.t}`, doc => { pre(doc); set(doc, B.opWithMore(opsOf(doc, cn)[i], o.v)); }));
        if (any) qs.forEach((_, j) => gated(name, 'qub', `${tag}: without qubit ${j + 1}`, doc => { pre(doc); set(doc, B.opWithout(opsOf(doc, cn)[i], j)); }));
      }
      if (k.kind === 'measure'){
        Object.keys(k.val).forEach((_, j) => {
          for (const [side, list] of [['q', ch], ['c', cch]]) list.forEach(o => gated(name, 'mea', `${tag}: ${side} of measurement ${j + 1} set to ${o.t}`, doc => { pre(doc); const next = B.measWith(doc.circuits[cn], opsOf(doc, cn)[i], j, side, o.v); if (!next.error) set(doc, next); }));
          gated(name, 'mea', `${tag}: without measurement ${j + 1}`, doc => { pre(doc); set(doc, B.measWithout(opsOf(doc, cn)[i], j)); });
        });
        ch.forEach(o => gated(name, 'mea', `${tag}: also measures ${o.t}`, doc => { pre(doc); set(doc, B.measMore(doc.circuits[cn], opsOf(doc, cn)[i], o.v)); }));
      }
      if (k.kind === 'delay') for (const [f, v] of [['duration', 0], ['duration', 16.5], ['duration', -1], ['duration', 1e-7], ['duration', 'long'], ['duration', '${inputs.spare_n}'], ['duration', '${inputs.spare_half}'], ['duration', '${inputs.spare_text}'], ['duration', '${inputs.nope}'],
        ['duration', '${tasks.run.result}'], ['duration', true], ['duration', null], ['unit', 'ns'], ['unit', 's'], ['unit', 'dt'], ['unit', 'years']])
        for (const unit of [undefined, 'us']) gated(name, 'dly', `${tag}: ${f} set to ${JSON.stringify(v)}${unit ? ' in us' : ''}`, doc => { pre(doc); if (unit) set(doc, B.delayWith(opsOf(doc, cn)[i], 'unit', unit)); set(doc, B.delayWith(opsOf(doc, cn)[i], f, v)); });
    });
    for (const name of Object.keys(seed)) for (const [cn, c] of Object.entries(seed[name].doc.circuits || {})) editAll(name, cn, c);
    // every kind of operation added, at the end and at the start; and a new parameter made from the angle of each gate that has one
    for (const name of Object.keys(seed)) for (const [cn, c] of Object.entries(seed[name].doc.circuits || {})){ if (!Array.isArray(c.ops)) continue;
      for (const what of ['h', 'rz', 'u', 'cx', 'rzz', 'cu', 'ccx', 'rcccx', 'measure', 'measure_all', 'reset', 'barrier', 'barrier_some', 'delay']) for (const at of [c.ops.length, 0])
        gated(name, 'add', `${name}: a new ${what} in ${cn} at ${at}`, doc => B.addOp(doc, cn, at, B.newOp(doc.circuits[cn], what)));
      c.ops.forEach((op, i) => { const k = B.opKind(op); if (k.kind !== 'gate') return;
        k.args.forEach((a, j) => { for (const [text, names] of [[`(${a}) + zz_new`, ['zz_new']], ['zz_new', ['zz_new']], ['zz_a * zz_b', ['zz_a', 'zz_b']]])
          gated(name, 'new', `${name}: angle ${j + 1} of operation ${i + 1} of ${cn} set to ${text}, with new parameters`, doc => B.angleWithNew(doc, cn, i, j, text, names)); });
        if (!k.args.length && i < 2) gated(name, 'new', `${name}: operation ${i + 1} of ${cn} made rz with a new parameter`, doc => { B.setOp(doc, cn, i, B.regate(doc.circuits[cn], doc.circuits[cn].ops[i], 'rz')); B.angleWithNew(doc, cn, i, 0, 'zz_new', ['zz_new']); });
      });
    }
    // the operations no example has: reset, barrier, delay, and a measurement of numbered qubits
    const others = [{ h: 0 }, { reset: [1, 2] }, { barrier: [0, 1] }, 'barrier', { delay: { duration: 16, qubits: [0, 2] } }, { cx: [0, 1] }, { measure: { 0: 0, 2: 1 } }, { cx: [1, 2] }, 'measure_all'];
    editAll('directed-execution', 'ghz', { ...seed['directed-execution'].doc.circuits.ghz, clbits: 2, ops: others }, doc => { doc.circuits.ghz.clbits = 2; doc.circuits.ghz.ops = copy(others); });
    // the names a parameter cannot have, and names close to them
    for (const to of [...words, 'pi', 'Theta', 'match', 'case', 'lambda_', 'pi_2', 'print', 'none', 'true'])
      withDoc('sweep', `par-word-${to}`, `sweep: theta renamed to ${to}`, doc => renameParam(doc, 'rotate', 0, to));
    return out;
  }, { seed, hosts, words: PY_WORDS });
  check(new Set(tried.map(v => v.id)).size === tried.length, 'every case compared with qwl validate needs its own name', tried.map(v => v.id).filter((id, i, all) => all.indexOf(id) !== i));
  for (const v of tried) fs.writeFileSync(path.join(dir, 'opt-' + v.id + '.qwl.yaml'), v.yaml);
  const optVerdicts = await validateMany(py, tried.map(v => path.join(dir, 'opt-' + v.id + '.qwl.yaml')), path.join(repo, 'src'));
  const optLoose = [], optStrict = [];
  for (const v of tried) {
    const q = optVerdicts[path.join(dir, 'opt-' + v.id + '.qwl.yaml')];
    if (!v.errors.length && !q.valid) optLoose.push(`${v.what}: qwl says ${JSON.stringify(q.errors[0])}`);
    if (v.errors.length && q.valid) optStrict.push(`${v.what}: the page says ${v.errors[0]}`);
  }
  const crashed = [...Object.entries(verdicts), ...Object.entries(optVerdicts)].filter(([, q]) => q.crashed).map(([f, q]) => `${path.basename(f)}: ${q.errors[0]}`);
  check(crashed.length === 0, `qwl validate itself failed on ${crashed.length} workloads`, crashed.slice(0, 5));
  check(optLoose.length === 0, `the page accepts ${optLoose.length} of ${tried.length} option values that qwl validate rejects`, optLoose.slice(0, 12));
  check(optStrict.length === 0, `the page refuses ${optStrict.length} of ${tried.length} option values that qwl validate accepts`, optStrict.slice(0, 12));
  check(tried.filter(v => v.errors.length).length > 200 && tried.filter(v => !v.errors.length).length > 200, 'the option values tried should include many good and many bad ones', tried.length);
  const ofCircuits = tried.filter(v => /^circ-/.test(v.id));
  check(ofCircuits.filter(v => v.errors.length).length > 300 && ofCircuits.filter(v => !v.errors.length).length > 300, 'the circuits tried should include many that are good and many that are not', [ofCircuits.filter(v => !v.errors.length).length, ofCircuits.filter(v => v.errors.length).length]);
  const ofSizes = tried.filter(v => v.what.includes('a measured register'));
  check(ofSizes.filter(v => !v.errors.length).length >= 20 && ofSizes.filter(v => v.errors.length).length >= 20, 'the measurements of whole registers tried should include enough that fit and enough that do not', [ofSizes.filter(v => !v.errors.length).length, ofSizes.filter(v => v.errors.length).length]);
  const offSize = ofSizes.filter(v => v.errors.length && !/spare_half|spare_zero/.test(v.what));
  check(offSize.every(v => v.errors.length === 1 && /it measures the register [a-z], which has \d qubits, into .*a register is read into a register of the same size/.test(v.errors[0])), 'a register measured into another size should be refused for that, and once',
    offSize.filter(v => !(v.errors.length === 1 && /a register is read into a register of the same size/.test(v.errors[0]))).map(v => `${v.what}: ${v.errors.join(' | ')}`).slice(0, 5));
  check(ofSizes.filter(v => /with input spare_n at 3, it measures/.test(v.errors[0] || '')).length >= 6 && !ofSizes.some(v => /"q":0\},\{"qubits":2|"a":0/.test(v.what) && /with input/.test(v.errors[0] || '')),
    'a size that an input sets should be named with the input, and only when the input decides', ofSizes.filter(v => /with input/.test(v.errors[0] || '')).map(v => v.what));
  const bySize = tried.filter(v => v.what.includes('sized by an input: ')), offEnd = bySize.filter(v => v.errors.length && !/spare_zero|spare_half|spare_text|nope/.test(v.what));
  check(bySize.filter(v => !v.errors.length).length >= 18 && offEnd.length >= 24, 'the operations tried on a circuit sized by an input should include enough that fit and enough that do not', [bySize.filter(v => !v.errors.length).length, offEnd.length]);
  check(offEnd.every(v => v.errors.length === 1 && / with input spare_n at 3, it uses /.test(v.errors[0])), 'an operation past the size an input holds should be refused for that, once, with the input', offEnd.filter(v => !(v.errors.length === 1 && / with input spare_n at 3, it uses /.test(v.errors[0]))).map(v => `${v.what}: ${v.errors.join(' | ')}`).slice(0, 5));
  if (process.env.BENCH_COUNTS) console.log('sized by an input accepted, refused:', bySize.filter(v => !v.errors.length).length, bySize.filter(v => v.errors.length).length);
  if (process.env.BENCH_COUNTS) console.log('measured registers accepted, refused:', ofSizes.filter(v => !v.errors.length).length, ofSizes.filter(v => v.errors.length).length);
  if (process.env.BENCH_COUNTS) console.log('circuit cases accepted, refused:', ofCircuits.filter(v => !v.errors.length).length, ofCircuits.filter(v => v.errors.length).length);
  const qwlSays = v => optVerdicts[path.join(dir, 'opt-' + v.id + '.qwl.yaml')].valid;
  const renamed = tried.filter(v => /^par-ren-/.test(v.id)), cut = tried.filter(v => /^par-cut-/.test(v.id)), worded = tried.filter(v => /^par-word-/.test(v.id));
  check(renamed.length >= 30 && renamed.every(v => !v.errors.length && qwlSays(v)), 'a parameter renamed by the page should leave a workload that QWL accepts, in every circuit', renamed.filter(v => v.errors.length || !qwlSays(v)).map(v => `${v.what}: ${v.errors[0] || 'qwl refuses it'}`).slice(0, 5));
  check(cut.length >= 10 && cut.every(v => v.errors.length && !qwlSays(v)), 'a parameter removed while a gate uses it should be refused', cut.filter(v => !v.errors.length).map(v => v.what).slice(0, 5));
  const fine = ['match', 'case', 'lambda_', 'pi_2', 'print', 'none', 'true'];
  check(worded.length === PY_WORDS.length + 9 && worded.every(v => !v.errors.length === fine.includes(v.id.slice(9)) && qwlSays(v) === fine.includes(v.id.slice(9))), 'a word of Python, pi and a name with a capital should be refused as the name of a parameter, and nothing else',
    worded.filter(v => !v.errors.length !== fine.includes(v.id.slice(9)) || qwlSays(v) !== fine.includes(v.id.slice(9))).map(v => v.what));
  const ofGates = kind => tried.filter(v => v.id.startsWith(`opg-${kind}-`)), split = list => [list.filter(v => !v.errors.length).length, list.filter(v => v.errors.length).length];
  for (const [kind, good, bad] of [['del', 50, 10], ['mov', 80, 0], ['gate', 300, 60], ['ang', 80, 80], ['qub', 300, 0], ['mea', 40, 1], ['dly', 12, 12], ['add', 200, 20], ['new', 20, 3]])
    check(split(ofGates(kind))[0] >= good && split(ofGates(kind))[1] >= bad, `the gate edits tried (${kind}) should include enough that are accepted and enough that are refused`, split(ofGates(kind)));
  if (process.env.BENCH_COUNTS) console.log('gate edits accepted, refused:', Object.fromEntries(['del', 'mov', 'gate', 'ang', 'qub', 'mea', 'dly', 'add', 'new'].map(k => [k, split(ofGates(k))])));
  const ofRuns = tried.filter(v => /^runc-/.test(v.id));
  check(ofRuns.filter(v => v.errors.length).length >= 5 && ofRuns.filter(v => !v.errors.length).length >= 15, 'the circuits given to tasks should include some that fit and some that do not', [ofRuns.filter(v => !v.errors.length).length, ofRuns.filter(v => v.errors.length).length]);
  const ofBinds = tried.filter(v => /^bindc-/.test(v.id));
  check(ofBinds.filter(v => v.errors.length).length > 40 && ofBinds.filter(v => !v.errors.length).length > 20, 'the parameter values tried in lists of circuits should include many good and many bad ones', [ofBinds.filter(v => !v.errors.length).length, ofBinds.filter(v => v.errors.length).length]);
  const ofTasks = tried.filter(v => /^(task|entry|hand)-/.test(v.id));
  check(ofTasks.filter(v => v.errors.length).length > 150 && ofTasks.filter(v => !v.errors.length).length > 150, 'the task fields tried should include many good and many bad values', [ofTasks.filter(v => !v.errors.length).length, ofTasks.filter(v => v.errors.length).length]);

  // which keys are QWL's words: every key of every workload is given another spelling, and qwl validate says what it was.
  // A word of QWL cannot be respelled: the validator refuses the new spelling itself. A name can: at most, what referred
  // to the old name no longer finds it. A key that is neither is left to whoever owns it (Qiskit's options, a function's arguments).
  const WORDS = { qwl: '0.3', name: 'words', 'x-note': 'mine', labels: { team: 'chem' }, inputs: { angle: { type: 'number', default: 0.5, description: 'tilt' }, n: 3 },
    target: { simulator: { aer: { method: 'statevector' } }, seed: 3, transpile: { optimization_level: 1 } },
    circuits: { c: { qubits: { data: 2 }, clbits: { out: 2 }, parameters: ['theta', { vector: 't', length: 2 }],
      ops: [{ 'rx(${inputs.angle})': 'data[0]' }, { 'ry(theta)': 'data[1]' }, { 'rz(t[0] + t[1])': 'data[0]' }, { delay: { duration: 16, unit: 'dt', qubits: ['data[0]'] } }, 'barrier', { reset: 'data[1]' }, { measure: { data: 'out' } }] } },
    observables: { zz: { sparse: [['ZZ', [0, 1], 1]], num_qubits: 2 } },
    tasks: { s: { sample: 'c', bind: { theta: { from: 0, to: 'pi', points: 3 }, t: [0.1, 0.2] }, shots: 100 } }, outputs: { h: '${tasks.s.counts}' } };
  const respelled = await p.evaluate(({ seed, WORDS }) => {
    const { keyKinds, toYAML } = window.qwlBench, out = [];
    for (const [name, doc] of [...Object.entries(seed).map(([n, w]) => [n, w.doc]), ['words', WORDS]]) {
      out.push({ id: `key-${name}-base`, yaml: toYAML(doc) });
      keyKinds(doc).forEach((e, i) => {
        const k = String(e.path[e.path.length - 1]), m = /^x-/.test(k) ? [k, k, ''] : /^([A-Za-z_]\w*)([^]*)$/.exec(k);   // an x- key stays an x- key
        if (e.bare || !m) return;
        const d = JSON.parse(JSON.stringify(doc)), parent = e.path.slice(0, -1).reduce((v, s) => v[s], d), fresh = m[1] + (e.kind === 'n' ? '_zz' : 'zz') + m[2];
        const kept = Object.entries(parent); for (const [s] of kept) delete parent[s]; for (const [s, v] of kept) parent[s === k ? fresh : s] = v;
        out.push({ id: `key-${name}-${i}`, kind: e.kind, path: e.path.join('.'), yaml: toYAML(d) });
      });
    }
    return out;
  }, { seed, WORDS });
  const kdir = path.join(out, 'keys');
  fs.mkdirSync(kdir, { recursive: true });
  for (const v of respelled) fs.writeFileSync(path.join(kdir, v.id + '.qwl.yaml'), v.yaml);
  const said = await validateMany(py, respelled.map(v => path.join(kdir, v.id + '.qwl.yaml')), path.join(repo, 'src'));
  const REFERS = /\bno (circuit|observable|task|input|quantum register|classical register)\b|\bhas no parameter\b|\bnot declared under\b|\bmissing values for\b/;   // something that named the old spelling no longer finds it
  const THEIRS = /\bnot an option of\b|\bdoes not match\b/;                                                                              // Qiskit's own words, and the letters of a Pauli label
  const text = e => (typeof e === 'string' ? e : `${e.where}: ${e.message}`);
  const wrongWords = [], wrongNames = [], missed = [];
  for (const v of respelled) {
    const q = said[path.join(kdir, v.id + '.qwl.yaml')], errors = q.errors.map(text), own = errors.filter(m => !REFERS.test(m));
    if (v.kind === undefined) check(q.valid, `${v.id}: the workload itself should validate before its keys are respelled`, errors.slice(0, 2));
    else if (v.kind === 'k' && !own.length) wrongWords.push(`${v.id} ${v.path}: ${q.valid ? 'still valid' : errors[0]}`);
    else if (v.kind === 'n' && !q.valid && own.length === errors.length) wrongNames.push(`${v.id} ${v.path}: ${own[0]}`);   // what follows from a name not being found may be said as well
    else if (v.kind === '' && !q.valid && own.length === errors.length && own.some(m => !THEIRS.test(m))) missed.push(`${v.id} ${v.path}: ${own.filter(m => !THEIRS.test(m))[0]}`);
  }
  const ofKind = k => respelled.filter(v => v.kind === k).length;
  check(wrongWords.length === 0, `the YAML tab marks ${wrongWords.length} of ${ofKind('k')} keys as words of QWL that qwl validate lets be respelled`, wrongWords.slice(0, 6));
  check(wrongNames.length === 0, `the YAML tab marks ${wrongNames.length} of ${ofKind('n')} keys as names that qwl validate does not let be respelled`, wrongNames.slice(0, 6));
  check(missed.length === 0, `the YAML tab leaves ${missed.length} of ${ofKind('')} keys unmarked that qwl validate does not let be respelled`, missed.slice(0, 6));
  check(ofKind('k') > 400 && ofKind('n') > 100 && ofKind('') > 50, 'the keys respelled should include many words, many names and some that are neither', [ofKind('k'), ofKind('n'), ofKind('')]);
  if (process.env.BENCH_COUNTS) console.log('keys respelled: words, names, neither:', ofKind('k'), ofKind('n'), ofKind(''));
  }

  if (want('catalog')) {
  // 8. the embedded catalog is the repository's
  try { execFileSync(process.execPath, [path.join(here, '../catalog.js'), '--check', '--page', page.replace('file://', '')], { stdio: 'pipe' }); }
  catch (e) { check(false, 'the catalog in index.html should match schema/ and options.json', String(e.stderr)); }
  }

  if (want('phone')) {
  // 9. phone width, light and dark
  const m = await newPage(browser, { width: 390, height: 844 }, errs, 'phone: ');
  await m.goto(page + '#ghz-phase');
  await m.waitForSelector('#picker a');
  for (const tab of ["circuit", "tasks", "target", "inputs", "observables", "outputs", "yaml"]) {
    await m.click('#tab-' + tab);
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the ${tab} tab should not scroll sideways`);
  }
  await m.click('#tab-tasks');
  await m.click('details[data-open="defaults"] > summary');
  check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), 'phone: the open defaults card should not scroll sideways');
  const small = await m.evaluate(() => { const bad = [];
    for (const tab of ['circuit', 'tasks', 'target', 'inputs', 'observables', 'outputs']){ document.querySelector('#tab-' + tab).click();
      for (const el of document.querySelectorAll('#view button, #view select, #view input[type=text], #view label.choice, #view label.checkrow, #view summary')){
        const r = el.getBoundingClientRect(); if (r.width && r.height < 43.5) bad.push(`${tab}: ${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} is ${Math.round(r.height)}px tall`); }
      for (const el of document.querySelectorAll('#view input, #view select')){
        if (!(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')) bad.push(`${tab}: ${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} has no label`); } }
    return bad; });
  check(small.length === 0, 'phone: every control should be at least 44px tall and labeled', small.slice(0, 8));
  await m.click('#tab-tasks');
  await openGroup(m, 'readout', 'environment');
  await addSetting(m, 'readout, Environment', ['environment', 'job_tags']);
  check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), 'phone: an open group of options should not scroll sideways');
  if (keepAt > 0) await (await m.$('.task:has(#shots-readout), .task:has([data-open="tasks/readout/options/twirling"])')).screenshot({ path: path.join(out, 'options-phone.png') });
  // the cards of the other verbs: a loop, a program, a list of circuits, an optimization
  for (const name of ['feedback-search', 'native-solver', 'directed-execution', 'vqe', 'feedforward', 'diagonalization']) {
    await m.goto(page + '#' + name);
    await m.waitForFunction(n => document.querySelector('#wname').textContent === n, name);
    await m.click('#tab-tasks');
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the tasks of ${name} should not scroll sideways`);
    const poor = await m.evaluate(() => { const bad = [];
      for (const el of document.querySelectorAll('#view button, #view select, #view input[type=text]')){ const r = el.getBoundingClientRect(); if (r.width && r.height < 43.5) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} is ${Math.round(r.height)}px tall`); }
      for (const el of document.querySelectorAll('#view input, #view select')) if (!(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} has no label`);
      return bad; });
    check(poor.length === 0, `phone: every control of the tasks of ${name} should be at least 44px tall and labeled`, poor.slice(0, 8));
    if (keepAt > 0) await m.screenshot({ path: path.join(out, `tasks-${name}-phone.png`), fullPage: true });
  }
  // the settings of circuits: named registers, a program in OpenQASM, boxing, a Python function with arguments
  for (const name of ['feedforward', 'directed-execution', 'diagonalization', 'estimate']) {
    await m.goto(page + '#' + name);
    await m.waitForFunction(n => document.querySelector('#wname').textContent === n, name);
    await m.click('#tab-circuit');
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the circuits of ${name} should not scroll sideways`);
    const poor = await m.evaluate(() => { const bad = [];
      for (const el of document.querySelectorAll('#view button, #view select, #view input[type=text], #view textarea')){ const r = el.getBoundingClientRect(); if (r.width && r.height < 43.5) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} is ${Math.round(r.height)}px tall`); }
      for (const el of document.querySelectorAll('#view input, #view select, #view textarea')) if (!(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} has no label`);
      return bad; });
    check(poor.length === 0, `phone: every control of the circuits of ${name} should be at least 44px tall and labeled`, poor.slice(0, 8));
    if (keepAt > 0) await m.screenshot({ path: path.join(out, `circuits-${name}-phone.png`), fullPage: true });
  }
  // the editor of one operation: a measurement, a gate on several qubits, a gate with a control, a delay
  const others = JSON.parse(JSON.stringify(seed['directed-execution'].doc));
  others.circuits.plain.ops = [{ h: 0 }, { delay: { duration: 16, unit: 'ns', qubits: [0, 1] } }, { reset: [1, 2] }, { 'cu(pi/2, pi/4, 0, 0)': [0, 1] }, { cx: [1, 2] }, 'measure_all'];
  await m.evaluate(doc => localStorage.setItem('qwl-draft:directed-execution', JSON.stringify({ base_version: 1, doc })), others);
  for (const [name, cn, i] of [['feedforward', 'teleport', 5], ['feedforward', 'teleport', 8], ['estimate', 'ansatz', 4], ['directed-execution', 'ghz', 1], ['directed-execution', 'plain', 1], ['directed-execution', 'plain', 3]]) {
    await m.goto(page + '#' + name);
    await m.waitForFunction(n => document.querySelector('#wname').textContent === n, name);
    await m.click('#tab-circuit');
    await m.click(`[data-ops="${cn}"] button[data-act="op-open"][data-i="${i}"]`);
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the open operation ${i + 1} of ${cn} should not make the page scroll sideways`);
    const poor = await m.evaluate(n => { const bad = [], box = document.querySelector(`[data-ops="${n}"]`);
      for (const el of box.querySelectorAll('button, select, input')){ const r = el.getBoundingClientRect(); if (r.width && r.height < 43.5) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} is ${Math.round(r.height)}px tall`);
        if (r.right > window.innerWidth || r.left < 0) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} runs off the page`); }
      for (const el of box.querySelectorAll('input, select')) if (!el.getAttribute('aria-label')) bad.push(`${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} has no label`);
      return bad; }, cn);
    check(poor.length === 0, `phone: every control of operation ${i + 1} of ${cn} should be at least 44px tall, labeled and on the page`, poor.slice(0, 8));
    if (name === 'feedforward' && i === 8) check(await m.evaluate(() => document.querySelector('.circ[data-circuit="teleport"] .scroll').scrollLeft > 0), 'phone: the drawing should move to show the open operation when it is off to the side');
    if (keepAt > 0) await m.screenshot({ path: path.join(out, `op-${cn}-${i}-phone.png`), fullPage: true });
  }
  await m.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'op-plain-3-phone-dark.png'), fullPage: true });
  await m.evaluate(() => { document.documentElement.removeAttribute('data-theme'); localStorage.removeItem('qwl-draft:directed-execution'); });
  await m.goto(page + '#sweep');
  await m.waitForFunction(() => document.querySelector('#wname').textContent === 'sweep');
  await m.click('#tab-target');
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'target-phone.png'), fullPage: true });
  await m.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'target-phone-dark.png'), fullPage: true });
  await m.click('#tab-circuit');
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'phone-dark.png'), fullPage: true });
  }

  check(errs.length === 0, 'the page should have no script errors', errs);
  await browser.close();

  const n = Object.keys(seed).length;
  if (failures.length) {
    console.error(`FAIL: ${failures.length} check(s) failed\n- ` + failures.join('\n- '));
    process.exit(1);
  }
  console.log(`ok: ${n} workloads read back unchanged; ${parts ? 'checked ' + parts.join(', ') : 'editors, Send and phone layout checked'}${keepAt > 0 ? '; files in ' + out : ''}`);
})().catch(e => {   // a step could not be done at all: say which checks had already failed, then why it stopped
  if (failures.length) console.error(`FAIL: ${failures.length} check(s) failed before the test stopped\n- ` + failures.join('\n- '));
  console.error(e);
  process.exit(1);
});
