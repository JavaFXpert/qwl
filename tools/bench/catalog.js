#!/usr/bin/env node
// The bench's catalog: what the page knows about QWL's fields and the primitives' options.
// It is built from two files of this repository and written into index.html between the
// catalog markers, so the page's editors follow the language instead of listing fields by hand:
//   src/qwl/data/options.json     every primitive option per kind of task (type, choices, limits, default)
//   schema/qwl-0.3.schema.json    the fields of target, of a circuit, of each verb and of defaults
//   src/qwl/gates.py              the gates QWL has, with how many parameters and qubits each takes, and its other operations
//   src/qwl/validate.py           the keys of a range ({from, to, points})
// From the schema it also takes `keys`: which keys of a document are QWL's own words and which are names the
// workload gives, so the YAML tab can tell `tasks` from the name of a task.
// Usage: node tools/bench/catalog.js          rewrite the catalog in index.html
//        node tools/bench/catalog.js --check  exit 1 if index.html's catalog is out of date
//        (--page FILE works on another copy of the page)
const fs = require('fs');
const path = require('path');

const repo = path.resolve(__dirname, '../..');
const at = process.argv.indexOf('--page');
const page = at > 0 ? path.resolve(process.argv[at + 1]) : path.join(__dirname, 'index.html');
const START = '<script type="application/json" id="catalog">', END = '</script>';

const isRef = s => s && s.type === 'string' && typeof s.pattern === 'string' && s.pattern.includes('\\$\\{');
const isDuration = s => s && Array.isArray(s.anyOf) && s.anyOf.length === 2 && s.anyOf[0].type === 'integer' &&
  s.anyOf[1].type === 'string' && /\[smhd\]/.test(s.anyOf[1].pattern || '');

// One JSON Schema node -> the catalog's description of a field (the same shape options.json uses).
function field(s) {
  const out = {};
  if (s.description) out.desc = s.description;
  if (!Object.keys(s).filter(k => k !== 'description').length) return { ...out, type: 'any' };
  if (isRef(s)) return { ...out, type: 'ref' };
  if (isDuration(s)) return { ...out, type: 'duration' };
  if (s.anyOf) {
    const rest = s.anyOf.filter(x => !isRef(x));
    if (rest.length === 1 && rest.length < s.anyOf.length) return { ...field(rest[0]), ...out, ref: true };
    return { ...out, type: 'any' };
  }
  if ('const' in s) return { ...out, type: 'choice', choices: [s.const] };
  if (s.enum) return { ...out, type: 'choice', choices: s.enum };
  if (s.type === 'boolean') return { ...out, type: 'boolean' };
  if (s.type === 'integer' || s.type === 'number') {
    out.type = s.type;
    if ('minimum' in s) out.min = s.minimum;
    if ('exclusiveMinimum' in s) out.above = s.exclusiveMinimum;
    if ('maximum' in s) out.max = s.maximum;
    return out;
  }
  if (s.type === 'string') return { ...out, type: 'text', ...(s.pattern ? { pattern: s.pattern } : {}) };
  if (s.type === 'array') return { ...out, type: 'list', items: field(s.items || {}), ...(s.minItems ? { min_items: s.minItems } : {}) };
  if (s.type === 'object') {
    if (s.properties && s.additionalProperties === false) {
      return { ...out, fields: Object.fromEntries(Object.entries(s.properties).map(([k, v]) => [k, field(v)])),
        ...(s.required ? { required: s.required } : {}) };
    }
    return { ...out, type: 'mapping',
      ...(s.propertyNames && s.propertyNames.pattern ? { keys: s.propertyNames.pattern } : {}),
      ...(s.additionalProperties && typeof s.additionalProperties === 'object' && Object.keys(s.additionalProperties).length ? { values: field(s.additionalProperties) } : {}) };
  }
  return { ...out, type: 'any' };
}

// ---------- keys: QWL's words and the workload's names ----------
// A node describes a mapping or a list:
//   k      {key: node or 0}   the keys QWL fixes here, each with the node of its value (0: nothing more to say)
//   names  1                  any other key is a name the workload gives (the schema asks for an identifier)
//   n      node               what such a key holds
//   i      node               the items of a list
//   r      "task"             another definition, under keys.defs
//   ops    1                  a list of circuit operations, which the schema leaves open: the page reads them with the gates
const IDENT = '^[a-z][a-z0-9_]*$';
function mergeKeys(a, b) {
  if (!b) return a;
  if (!a) return b;
  if (a.r || b.r || a.ops || b.ops) {
    if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error('keys: cannot merge ' + JSON.stringify(a) + ' with ' + JSON.stringify(b));
    return a;
  }
  const out = {};
  if (a.k || b.k) { out.k = { ...(a.k || {}) }; for (const [k, v] of Object.entries(b.k || {})) out.k[k] = mergeKeys(out.k[k] || 0, v || 0) || 0; }
  if (a.names || b.names) out.names = 1;
  for (const f of ['n', 'i']) { const m = mergeKeys(a[f], b[f]); if (m) out[f] = m; }
  return out;
}
function keyTree(s, special) {
  if (!s || typeof s !== 'object') return null;
  if (s.$ref) return { r: s.$ref.split('/').pop() };
  let out = null;
  const own = {};
  if (s.properties) own.k = Object.fromEntries(Object.entries(s.properties).map(([k, v]) => [k, special[k] || keyTree(v, special) || 0]));
  if (s.propertyNames && s.propertyNames.pattern === IDENT) own.names = 1;
  if (s.additionalProperties && typeof s.additionalProperties === 'object') { const n = keyTree(s.additionalProperties, special); if (n) own.n = n; }
  if (s.items) { const i = keyTree(s.items, special); if (i) own.i = i; }
  if (Object.keys(own).length) out = own;
  for (const alt of [...(s.anyOf || []), ...(s.oneOf || []), ...(s.allOf || []), ...(s.then ? [s.then] : []), ...(s.else ? [s.else] : [])]) out = mergeKeys(out, keyTree(alt, special));
  return out;
}
// A Python set of strings in a source file: NAME = {"a", "b"}
function pySet(file, name) {
  const m = fs.readFileSync(path.join(repo, file), 'utf8').match(new RegExp('^' + name + ' = \\{([^}]*)\\}', 'm'));
  const words = m ? [...m[1].matchAll(/"([a-z_]+)"/g)].map(x => x[1]) : [];
  if (!words.length) throw new Error(file + ' has no ' + name + ' the catalog can read');
  return words.sort();
}

function build() {
  const options = JSON.parse(fs.readFileSync(path.join(repo, 'src/qwl/data/options.json'), 'utf8'));
  const schema = JSON.parse(fs.readFileSync(path.join(repo, 'schema/qwl-0.3.schema.json'), 'utf8'));
  const verbs = {}, required = {};
  for (const rule of schema.$defs.task.allOf) {
    const verb = rule.if.required[0];
    verbs[verb] = Object.fromEntries(Object.entries(rule.then.properties).map(([k, v]) => [k, field(v)]));
    required[verb] = rule.then.required.filter(k => k !== verb);
  }
  // GATES = {"ccx": (0, 3), ...}: name -> [parameters, qubits]
  const py = fs.readFileSync(path.join(repo, 'src/qwl/gates.py'), 'utf8');
  const body = (py.match(/^GATES = \{([^}]*)\}/m) || [])[1];
  if (!body) throw new Error('src/qwl/gates.py has no GATES table the catalog can read');
  const gates = Object.fromEntries([...body.matchAll(/"([a-z0-9_]+)":\s*\((\d+),\s*(\d+)\)/g)].map(m => [m[1], [Number(m[2]), Number(m[3])]]));
  if (Object.keys(gates).length < 10) throw new Error('src/qwl/gates.py: too few gates were read');
  return {
    qiskit_ibm_runtime: options.qiskit_ibm_runtime,
    options: options.models,
    target: field(schema.properties.target).fields,
    defaults: field(schema.properties.defaults).fields,
    circuit: field(schema.properties.circuits.additionalProperties).fields,
    gates,
    structural: pySet('src/qwl/gates.py', 'STRUCTURAL'), bare: pySet('src/qwl/gates.py', 'BARE_OPS'),
    verbs, required,
    keys: keys(schema),
  };
}

// The schema leaves two places open that the validator's code decides: the values `bind` gives (the keys are a
// circuit's parameters, and a mapping there is a range), and a circuit's `ops`.
function keys(schema) {
  const special = {
    bind: { names: 1, n: { k: Object.fromEntries(pySet('src/qwl/validate.py', 'RANGE_KEYS').map(k => [k, 0])) } },
    ops: { ops: 1 },
  };
  const defs = Object.fromEntries(Object.entries(schema.$defs).map(([name, s]) => [name, keyTree(s, special)]));
  return { root: keyTree(schema, special), defs };
}

// JSON that is safe inside a <script> element.
const text = cat => JSON.stringify(cat).replace(/</g, '\\u003c');

function embedded(html) {
  const a = html.indexOf(START);
  if (a < 0) throw new Error('index.html has no catalog block');
  const b = html.indexOf(END, a);
  return { a: a + START.length, b };
}

if (require.main === module) {
  const html = fs.readFileSync(page, 'utf8');
  const { a, b } = embedded(html), fresh = text(build());
  if (process.argv.includes('--check')) {
    if (html.slice(a, b) !== fresh) { console.error(path.relative(repo, page) + ': the catalog is out of date; run node tools/bench/catalog.js'); process.exit(1); }
    console.log('catalog is up to date');
  } else {
    fs.writeFileSync(page, html.slice(0, a) + fresh + html.slice(b));
    console.log('wrote the catalog into ' + path.relative(repo, page) + ' (' + fresh.length + ' bytes)');
  }
}

module.exports = { build, text, embedded, START, END };
