#!/usr/bin/env node
// Makes sure run.js notices a broken editor. Each mutant below is one small break of
// tools/bench/index.html (a piece of text swapped for another); run.js is run against the broken
// copy and must fail with the check named in `fails`. A mutant that run.js lets through means a
// check is missing or too weak.
// Each mutant names the part of run.js that should catch it, and only that part is run.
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
  { name: 'target: a calibration with least_busy is accepted', part: 'agree',
    from: "if (t.calibration_id && t.backend === 'least_busy') E(", to: "if (false) E(",
    fails: /the page accepts \d+ of \d+ target variants that qwl validate rejects/ },
  { name: 'target: a simulator and a backend together are accepted', part: 'agree',
    from: "if ('simulator' in t && 'backend' in t) E(", to: "if (false) E(",
    fails: /the page accepts \d+ of \d+ target variants that qwl validate rejects/ },
  { name: 'target: a sweep set by a reference is refused', part: 'agree',
    from: "const n = inputNum(inputVal(doc, v.points));", to: "const n = v.points;",
    fails: /the page refuses \d+ of \d+ target variants that qwl validate accepts/ },
  // ---- options ----
  { name: 'options: a group with settings in it starts closed',
    from: "open = S.open[id] === undefined ? r.count > 0 : S.open[id];", to: "open = S.open[id] === undefined ? false : S.open[id];",
    fails: /a group with a setting in it should be open/ },
  { name: 'options: an added option starts empty instead of at its default',
    from: "if (spec.default !== undefined) return clone(spec.default);", to: "",
    fails: /an option should start at the default the catalog gives it/ },
  { name: 'options: a list may be shorter than the primitive allows',
    from: "Array.isArray(a) && a.length >= (spec.min_items || 0) &&", to: "Array.isArray(a) &&",
    fails: /zne\.noise_factors: "3" should disable Send/ },
  { name: 'options: "above" limits are ignored',
    from: "(s.above !== undefined && x <= s.above) ||", to: "",
    fails: /pec\.max_overhead: "0" should disable Send/ },
  { name: 'options: an option that takes a task result accepts any text',
    from: "case 'object': case 'ref': return 'use ' + say(spec);", to: "case 'object': case 'ref': return null;",
    fails: /layer_noise_model: "model\.json" should disable Send/ },
  { name: 'options: a reference to a task that does not exist is accepted',
    from: "if (!byName[r.head]){ no('task'); continue; }", to: "if (!byName[r.head]) continue;",
    fails: /layer_noise_model: "\$\{tasks\.nope\.result\}" should disable Send/ },
  { name: 'options: a reference to a result the task does not give is accepted',
    from: "if (!outs.includes(out)) E(at,", to: "if (false) E(at,",
    fails: /layer_noise_model: "\$\{tasks\.readout\.values\}" should disable Send/ },
  { name: 'options: new options are written in the order they were added',
    from: "    if (m && isMap(t.options)) orderFields(t.options, b && isMap(b.options) ? b.options : undefined, CAT.options[m]); }", to: "    }",
    fails: /the mitigation options should be written under options\.resilience, in the catalog's order/ },
  { name: 'options: removing the last option of a group leaves the group behind',
    from: "function delAt(o, p, keep = 0){", to: "function delAt(o, p, keep = 0){ keep = p.length - 1;",
    fails: /removing every option that was added should leave the workload as it was/ },
  { name: 'options: "auto" is not accepted where the primitive takes it',
    from: "  if (spec.or && spec.or.includes(v)) return null;", to: "",
    fails: /an option should start at the default|the page refuses \d+ of \d+ option values/, part: 'options,agree' },
  { name: 'options: the alternative "auto" is not offered in the message',
    from: "const or = spec.or ? `, or ${spec.or.join(' or ')}` : '';", to: "const or = '';",
    fails: /twirling\.num_randomizations: "0" should be refused with what to type instead/ },
  { name: 'options: a mapping accepts any text',
    from: "case 'mapping': return isMap(v) ? null : type();", to: "case 'mapping': return null;",
    fails: /experimental: "x" should disable Send/ },
  { name: 'options: dynamical decoupling on plain Aer is accepted',
    from: "if (isMap(opts.dynamical_decoupling) && opts.dynamical_decoupling.enable === true && access === 'device' && !fake)", to: "if (false)",
    fails: /dynamical decoupling on plain Aer should be refused/ },
  { name: 'options: the Executor is offered the Sampler\'s options',
    from: "const MODEL = {sample: 'sampler', estimate: 'estimator', execute: 'executor',", to: "const MODEL = {sample: 'sampler', estimate: 'estimator', execute: 'sampler',",
    fails: /the Executor has no twirling or mitigation options/ },
  { name: 'options: the Executor\'s time limit is not checked',
    from: "if (Number.isInteger(v) && !(v >= 1 && v <= 10800)) E(", to: "if (false) E(",
    fails: /the Executor's max_execution_time: "20000" should disable Send/ },
  { name: 'options: a minimize task has no options',
    from: "learn_noise: 'noise_learner', calibrate: 'calibrate', minimize: 'estimator'};", to: "learn_noise: 'noise_learner', calibrate: 'calibrate'};",
    fails: /a minimize task should be offered the Estimator's options/ },
  { name: 'options: an option the primitive does not have is accepted',
    from: "if (!spec){ out.push([keys, `is not ${what}: remove it`]); continue; }", to: "if (!spec) continue;",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
  { name: 'options: a choice outside the list is accepted',
    from: "case 'choice': return spec.choices.includes(v) ? null : `choose ${say(spec)}`;", to: "case 'choice': return null;",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
  { name: 'options: a default that every task overrides is refused',
    from: "const eff = shared ? mergeOptions(doc.defaults[verb].options, own ? t.options : {}) : t.options;", to: "const eff = shared && !own ? doc.defaults[verb].options : shared ? {...doc.defaults[verb].options, ...t.options} : t.options;",
    fails: /the page (refuses|accepts) \d+ of \d+ option values/, part: 'agree' },
  { name: 'options: null is accepted for an option that cannot be empty',
    from: "if (v === null) return spec.nullable && spec.type !== 'choice' ? null : `type ${say(spec)}`;", to: "if (v === null) return null;",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
  // ---- defaults ----
  { name: 'defaults: the card starts open with nothing in it',
    from: "const open = S.open.defaults === undefined ? n > 0 : S.open.defaults;", to: "const open = true;",
    fails: /with no defaults, the defaults card should be closed/ },
  { name: 'defaults: shots are offered for estimate, which does not take them',
    from: "if (!used && !(k in v)) return '';", to: "",
    fails: /only what a verb takes from defaults should be offered/ },
  { name: 'defaults: default shots are not checked',
    from: "const m = leafError(spec, val); if (m) E(p, `Defaults for ${verb}, ${k}:", to: "const m = null; if (m) E(p, `Defaults for ${verb}, ${k}:",
    fails: /default shots: "0" should disable Send/ },
  { name: 'defaults: references in defaults are not checked',
    from: "if (isMap(dflt)) for (const k of ['shots', 'precision', 'options']) if (k in dflt && !(k in t && k !== 'options')) add(", to: "if (false) for (const k of []) add(",
    fails: /default precision: "\$\{inputs\.nope\}" should disable Send/ },
  { name: 'defaults: the card does not say who takes a default',
    from: ": takers.length ? `Used by ${esc(takers.join(', '))}.` :", to: ": takers.length ? '' :",
    fails: /a task with no precision of its own should say what defaults gives it/ },
  { name: 'defaults: a task does not say what defaults gives it',
    from: "? `Not set here: defaults gives ${esc(showLoose(given('precision')))}.`", to: "? ''",
    fails: /a task with no precision of its own should say what defaults gives it/ },
  { name: 'defaults: a default option is checked nowhere',
    from: "const path = mine ? [...tp, 'options', ...keys] : ['defaults', verb, 'options', ...keys], id = JSON.stringify(path);", to: "if (!mine) continue; const path = [...tp, 'options', ...keys], id = JSON.stringify(path);",
    fails: /a default option: "1" should disable Send/ },
  { name: 'defaults: verbs are written in the order they were filled in',
    from: "    orderNew(S.draft.defaults, bd, Object.keys(DEFAULTS_USED));", to: "",
    fails: /defaults should be written before the tasks, each verb with shots, precision, then options/ },
  { name: 'defaults: emptying a default leaves an empty section',
    from: "return `<div class=\"field\"><label for=\"${pid(p)}\">${label} <span class=\"mono pcode\">${k}</span></label><div class=\"row\">${control(spec, v[k], p, {optional: true, bad: !!e, keep: 0})}", to: "return `<div class=\"field\"><label for=\"${pid(p)}\">${label} <span class=\"mono pcode\">${k}</span></label><div class=\"row\">${control(spec, v[k], p, {optional: true, bad: !!e, keep: 2})}",
    fails: /emptying every default should remove the defaults section/ },
  { name: 'defaults: something defaults cannot hold is accepted',
    from: "else E(p, `Defaults for ${verb}: ${k} is not something defaults can give;", to: "else if (false) E(p, `Defaults for ${verb}: ${k} is not something defaults can give;",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
  { name: 'defaults: defaults for a verb that has none are accepted',
    from: "if (!DEFAULTS_USED[verb]){ E(['defaults', verb],", to: "if (!DEFAULTS_USED[verb]){ if (false) E(['defaults', verb],",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
  { name: 'options: options written as one value are accepted',
    from: "if (own && !isMap(t.options)){ E([...tp, 'options'],", to: "if (own && !isMap(t.options)){ if (false) E([...tp, 'options'],",
    fails: /the page accepts \d+ of \d+ option values that qwl validate rejects/, part: 'agree' },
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
    execFile(process.execPath, [path.join(here, 'run.js')], { env: { ...process.env, BENCH_PAGE: file, BENCH_PARTS: m.part || m.name.split(':')[0] }, maxBuffer: 1 << 26 }, (err, stdout, stderr) => {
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
