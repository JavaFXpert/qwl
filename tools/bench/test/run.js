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
  seed[doc.name] = { name: doc.name, file: path.relative(repo, f), version: 1, doc, yaml: fs.readFileSync(f, 'utf8'),
    validation: { valid: true, errors: [], warnings: [] }, updated_at: '2026-01-01T00:00:00Z' };
}

// A stand-in for the artifact runtime: an in-memory db, comments and user.
const fakeRuntime = (seedData) => {
  const data = { workloads: {}, edits: {} };
  for (const [k, v] of Object.entries(seedData)) data.workloads[k] = v;
  const listeners = { workloads: [], edits: [] };
  const snap = col => ({ metadata: { fromCache: false, hasPendingWrites: false }, docs: Object.entries(data[col]).map(([id, v]) => ({ id, exists: true, data: () => v, metadata: {} })) });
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
const type = async (p, selector, value) => { await p.fill(selector, value); await p.press(selector, 'Enter'); };
const sendOff = p => p.$eval('#send', b => b.disabled);
// The message shown under one control.
const errAt = (p, selector) => p.$eval(selector, el => { const box = el.closest('.field, .opt'); const e = box && box.querySelector('.fielderr'); return e ? e.textContent : ''; });
const yamlNow = async (p, back) => { await p.click('#tab-yaml'); const y = await yamlOf(p); const marked = await p.$$eval('pre .ln.chg', els => els.length); await p.click('#tab-' + back); return { y, marked }; };
// A value the page must refuse: Send is off and the control says what to type; then a value it must take.
async function refuses(p, selector, bad, says, what) {
  await type(p, selector, bad);
  const m = await errAt(p, selector);
  check(await sendOff(p), `${what}: ${JSON.stringify(bad)} should disable Send`);
  check(says.test(m), `${what}: ${JSON.stringify(bad)} should be refused with what to type instead`, m);
}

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
  await p.fill('#in-readout_phase', 'pi/3');
  await p.press('#in-readout_phase', 'Enter');
  check((await p.inputValue('#in-readout_phase')) === 'pi/3', 'an input typed as pi/3 should still read pi/3', await p.inputValue('#in-readout_phase'));
  await p.fill('#in-shots', '2**10');
  await p.press('#in-shots', 'Enter');
  check((await p.inputValue('#in-shots')) === '2**10' && (await errText(p)).trim() === '' && !(await p.$eval('#send', b => b.disabled)),
    'shots set by an input written as 2**10 should be accepted as typed', await errText(p));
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

  // 6. the page's checks against qwl validate: every workload on every kind of target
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
  const verdicts = validateMany(py, made.map(v => path.join(dir, v.id + '.qwl.yaml')));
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

  // 7. the embedded catalog is the repository's
  try { execFileSync(process.execPath, [path.join(here, '../catalog.js'), '--check', '--page', page.replace('file://', '')], { stdio: 'pipe' }); }
  catch (e) { check(false, 'the catalog in index.html should match schema/ and options.json', String(e.stderr)); }

  // 8. phone width, light and dark
  const m = await newPage(browser, { width: 390, height: 844 }, errs, 'phone: ');
  await m.goto(page + '#ghz-phase');
  await m.waitForSelector('#picker a');
  for (const tab of ["circuit", "tasks", "target", "observables", "yaml"]) {
    await m.click('#tab-' + tab);
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the ${tab} tab should not scroll sideways`);
  }
  const small = await m.evaluate(() => { const bad = [];
    for (const tab of ['tasks', 'target', 'observables']){ document.querySelector('#tab-' + tab).click();
      for (const el of document.querySelectorAll('#view button, #view select, #view input[type=text], #view label.choice, #view label.checkrow')){
        const r = el.getBoundingClientRect(); if (r.width && r.height < 43.5) bad.push(`${tab}: ${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} is ${Math.round(r.height)}px tall`); }
      for (const el of document.querySelectorAll('#view input, #view select')){
        if (!(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')) bad.push(`${tab}: ${el.tagName.toLowerCase()} ${el.id || el.dataset.act || ''} has no label`); } }
    return bad; });
  check(small.length === 0, 'phone: every control should be at least 44px tall and labelled', small.slice(0, 8));
  await m.goto(page + '#sweep');
  await m.waitForFunction(() => document.querySelector('#wname').textContent === 'sweep');
  await m.click('#tab-target');
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'target-phone.png'), fullPage: true });
  await m.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'target-phone-dark.png'), fullPage: true });
  await m.click('#tab-circuit');
  if (keepAt > 0) await m.screenshot({ path: path.join(out, 'phone-dark.png'), fullPage: true });

  check(errs.length === 0, 'the page should have no script errors', errs);
  await browser.close();

  const n = Object.keys(seed).length;
  if (failures.length) {
    console.error(`FAIL: ${failures.length} check(s) failed\n- ` + failures.join('\n- '));
    process.exit(1);
  }
  console.log(`ok: ${n} workloads read back unchanged; editors, Send and phone layout checked${keepAt > 0 ? '; files in ' + out : ''}`);
})().catch(e => {   // a step could not be done at all: say which checks had already failed, then why it stopped
  if (failures.length) console.error(`FAIL: ${failures.length} check(s) failed before the test stopped\n- ` + failures.join('\n- '));
  console.error(e);
  process.exit(1);
});
