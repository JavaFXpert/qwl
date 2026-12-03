#!/usr/bin/env node
// Makes sure run.js notices a broken editor. Each mutant below is one small break of
// tools/bench/index.html (a piece of text swapped for another); run.js is run against the broken
// copy and must fail with the check named in `fails`. A mutant that run.js lets through means a
// check is missing or too weak.
// Usage: node tools/bench/test/mutants.js [text]    (only the mutants whose name contains text)
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFile } = require('child_process');

const here = __dirname;
const source = fs.readFileSync(path.join(here, '../index.html'), 'utf8');

const mutants = [
  // ---- target ----
  { name: 'target: choosing a device simulator writes nothing',
    from: "else if (el.value === 'sim') t.simulator =", to: "else if (el.value === 'sim') t.simulatr =",
    fails: /choosing a device simulator should write/ },
  { name: 'target: a fake backend of any name is accepted',
    from: "pattern: '^Fake[A-Za-z0-9]+$'", to: "pattern: '^[A-Za-z0-9]+$'",
    fails: /fake backend: "manila" should disable Send/ },
  { name: 'target: Aer arguments are not checked',
    from: "if (Object.keys(v).length !== 1 || !isMap(v.aer)) E(", to: "if (false) E(",
    fails: /Aer arguments: "method=mps" should disable Send/ },
  { name: 'target: choosing a backend keeps the simulator',
    from: "for (const k of ['simulator', 'backend', 'min_qubits', 'calibration_id']) delete t[k];", to: "",
    fails: /choosing an IBM backend should write backend: least_busy and drop the simulator/ },
  { name: 'target: limits on whole numbers are ignored',
    from: "case 'integer': return Number.isInteger(v) && inLimits(spec, v) ? null : type();", to: "case 'integer': return Number.isInteger(v) ? null : type();",
    fails: /min_qubits: "0" should disable Send/ },
  { name: 'target: a named backend keeps min_qubits',
    from: "else { t.backend = typeof base === 'string' && base !== 'least_busy' ? base : ''; delete t.min_qubits; }", to: "else { t.backend = typeof base === 'string' && base !== 'least_busy' ? base : ''; }",
    fails: /a named backend should replace least_busy and its min_qubits/ },
  { name: 'target: an emptied setting is kept as empty text',
    from: "else if (el.value.trim() === '' && el.dataset.opt) change(d => delAt(d, path, keep));", to: "",
    fails: /emptying the only target setting should remove the target section/ },
  { name: 'target: a dry run in session mode is accepted',
    from: "if (dry && (t.mode || 'job') === 'session') E(", to: "if (false) E(",
    fails: /a dry run in session mode should be refused/ },
  { name: 'target: a dry run on the ideal simulator is accepted',
    from: "if (dry && access === 'ideal') E(", to: "if (false) E(",
    fails: /a dry run on the ideal simulator should be refused/ },
  { name: 'target: any text is a duration',
    from: "case 'duration': return (Number.isInteger(v) && v >= 1) || (typeof v === 'string' && /^\\d+\\s*[smhd]$/.test(v)) ? null : type();", to: "case 'duration': return null;",
    fails: /max_time: "soon" should disable Send/ },
  { name: 'target: limits on numbers are ignored',
    from: "case 'number': return typeof v === 'number' && Number.isFinite(v) && inLimits(spec, v) ? null : type();", to: "case 'number': return typeof v === 'number' ? null : type();",
    fails: /approximation_degree: "2" should disable Send/ },
  { name: 'target: list entries are not checked',
    from: "a.every(x => !isRefStr(x) && !leafError(spec.items, x)) ? null : type();", to: "true ? null : type();",
    fails: /initial_layout: "a, b" should disable Send/ },
  { name: 'target: new settings are written in the order they were added',
    from: "  orderFields(S.draft.target, base.target, CAT.target);", to: "",
    fails: /the target settings should be written in the schema's order/ },
  { name: 'target: Remove leaves an empty group behind',
    from: "else if (act === 'unset') change(d => delAt(d, JSON.parse(b.dataset.path), Number(b.dataset.keep || 0)));", to: "else if (act === 'unset') change(d => { const q = JSON.parse(b.dataset.path); delete getAt(d, q.slice(0, -1))[q[q.length - 1]]; });",
    fails: /removing every compilation setting should remove transpile/ },
  { name: 'target: an unticked flag is written as false',
    from: "else if (act === 'flag'){ const path = JSON.parse(el.dataset.path); change(d => setOrDefault(d, path, el.checked, false)); }", to: "else if (act === 'flag'){ const path = JSON.parse(el.dataset.path); change(d => setAt(d, path, el.checked)); }",
    fails: /unticking a flag should remove it/ },
  { name: 'target: execute may run on the ideal simulator',
    from: "if (verb === 'execute' && access === 'ideal') E(", to: "if (false) E(",
    fails: /execute on the ideal simulator should be refused/ },
  { name: 'target: noise learning may run on plain Aer',
    from: "if (local && !fake) E(at,", to: "if (false) E(at,",
    fails: /noise learning on plain Aer should be refused/ },
  { name: 'target: a calibration with least_busy is accepted',
    from: "if (t.calibration_id && t.backend === 'least_busy') E(", to: "if (false) E(",
    fails: /the page accepts \d+ of \d+ target variants that qwl validate rejects/ },
  { name: 'target: a simulator and a backend together are accepted',
    from: "if ('simulator' in t && 'backend' in t) E(", to: "if (false) E(",
    fails: /the page accepts \d+ of \d+ target variants that qwl validate rejects/ },
  { name: 'target: a sweep set by a reference is refused',
    from: "const n = inputNum(inputVal(doc, v.points));", to: "const n = v.points;",
    fails: /the page refuses \d+ of \d+ target variants that qwl validate accepts/ },
  // ---- the catalog ----
  { name: 'catalog: the embedded catalog is stale',
    from: '"max":4294967295', to: '"max":4294967296',
    fails: /the catalog in index\.html should match/ },
];

const only = process.argv[2];
const chosen = mutants.filter(m => !only || m.name.includes(only));
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qwl-bench-mutants-'));

function run(m, i) {
  return new Promise(resolve => {
    const n = source.split(m.from).length - 1;
    if (n !== 1) return resolve(`${m.name}: the text to break appears ${n} times in index.html, not once`);
    const file = path.join(dir, `mutant-${i}.html`);
    fs.writeFileSync(file, source.replace(m.from, () => m.to));
    execFile(process.execPath, [path.join(here, 'run.js')], { env: { ...process.env, BENCH_PAGE: file }, maxBuffer: 1 << 26 }, (err, stdout, stderr) => {
      const text = stdout + stderr;
      if (!err) return resolve(`${m.name}: run.js passed on the broken page`);
      if (!m.fails.test(text)) return resolve(`${m.name}: run.js failed, but not with ${m.fails}:\n    ${text.split('\n').slice(0, 6).join('\n    ').slice(0, 900)}`);
      resolve(null);
    });
  });
}

(async () => {
  const problems = [];
  const width = Math.max(1, Math.min(4, os.cpus().length - 1));
  for (let i = 0; i < chosen.length; i += width) {
    const got = await Promise.all(chosen.slice(i, i + width).map((m, j) => run(m, i + j)));
    problems.push(...got.filter(Boolean));
  }
  fs.rmSync(dir, { recursive: true, force: true });
  if (problems.length) { console.error(`FAIL: ${problems.length} of ${chosen.length} mutants were not caught\n- ` + problems.join('\n- ')); process.exit(1); }
  console.log(`ok: run.js caught all ${chosen.length} broken editors`);
})();
