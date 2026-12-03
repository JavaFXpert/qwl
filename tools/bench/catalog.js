#!/usr/bin/env node
// The bench's catalog: what the page knows about QWL's fields and the primitives' options.
// It is built from two files of this repository and written into index.html between the
// catalog markers, so the page's editors follow the language instead of listing fields by hand:
//   src/qwl/data/options.json     every primitive option per kind of task (type, choices, limits, default)
//   schema/qwl-0.3.schema.json    the fields of target, of a circuit, of each verb and of defaults
//   src/qwl/gates.py              the gates QWL has, with how many parameters and qubits each takes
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
    verbs, required,
  };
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
