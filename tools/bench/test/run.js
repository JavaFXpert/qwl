#!/usr/bin/env node
// Bench test: loads every example and the fixtures into tools/bench/index.html with a
// stand-in for the artifact runtime (window.claude), then checks that
//   1. each workload's YAML tab reads back as the same document, with no lines marked changed;
//   2. the editors produce YAML that `qwl validate` accepts, and reject bad values;
//   3. "Send changes to Claude" saves the edit and sends a comment only when a session is there;
//   4. the page has no script errors and no sideways scroll on a phone.
// Usage: node tools/bench/test/run.js [--keep DIR]   (--keep writes the edited YAML and screenshots there)
// Needs: qwl on the PATH, and Node with the playwright package and its Chromium.
const { chromium } = require('playwright');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { findPython, loadYAML, validate } = require('../qwlpy');

const here = __dirname;
const repo = path.resolve(here, '../../..');
const page = 'file://' + path.resolve(here, '../index.html');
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

async function newPage(browser, viewport, errs, label) {
  const p = await browser.newPage({ viewport });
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
  await p.click('#tab-settings');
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
  await p.click('#tab-settings');
  await p.click('button[data-act="prec-preset"][data-v="0.02"]');
  await p.click('#send');
  await p.waitForFunction(() => /Sent to Claude/.test(document.querySelector('#status').textContent));
  const sent = await p.evaluate(() => window.__sent);
  check(sent.length === 1 && /ghz-fidelity/.test(JSON.stringify(sent[0])), 'with a session, Send should send one comment naming the workload', sent);
  if (keepAt > 0) await p.screenshot({ path: path.join(out, 'sent.png'), fullPage: true });

  // 3. bell: an invalid shot count blocks Send; a preset fixes it
  await show(p, 'bell');
  await p.click('#tab-settings');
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
  await p.click('#tab-settings');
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

  // 5. phone width, light and dark
  const m = await newPage(browser, { width: 390, height: 844 }, errs, 'phone: ');
  await m.goto(page + '#ghz-phase');
  await m.waitForSelector('#picker a');
  for (const tab of ['circuit', 'settings', 'observables', 'yaml']) {
    await m.click('#tab-' + tab);
    check(!(await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), `phone: the ${tab} tab should not scroll sideways`);
  }
  await m.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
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
})().catch(e => { console.error(e); process.exit(1); });
