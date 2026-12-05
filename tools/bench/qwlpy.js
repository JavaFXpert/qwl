// Helpers shared by preview.js and the bench test: find a Python that can
// read YAML, load a workload, and run `qwl validate`.
const { execFileSync, execFile } = require('child_process');
const fs = require('fs');
const os = require('os');

// A Python that can import yaml: $QWL_PYTHON, then the interpreter named in
// the `qwl` command's first line (the environment qwl was installed into),
// then python3 and python on the PATH.
function findPython() {
  const tried = [];
  if (process.env.QWL_PYTHON) tried.push(process.env.QWL_PYTHON);
  try {
    const qwl = execFileSync('sh', ['-c', 'command -v qwl'], { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
    const first = fs.readFileSync(qwl, 'utf8').split('\n', 1)[0];
    if (first.startsWith('#!')) {
      const interp = first.slice(2).trim().split(/\s+/)[0];
      if (!interp.endsWith('/env')) tried.push(interp);
    }
  } catch { /* qwl not on the PATH, or not a script */ }
  tried.push('python3', 'python');
  for (const py of tried) {
    try { execFileSync(py, ['-I', '-c', 'import yaml'], { stdio: 'ignore' }); return py; } catch { /* next */ }
  }
  throw new Error('No Python that can import yaml was found (tried ' + tried.join(', ') +
    '). Install qwl, or set QWL_PYTHON to such a Python.');
}

// Parse YAML files into plain objects, through Python so the result matches what qwl reads.
function loadYAML(py, files) {
  const out = execFileSync(py, ['-I', '-c',
    'import sys,json,yaml\nprint(json.dumps({f: yaml.safe_load(open(f)) for f in sys.argv[1:]}))', ...files]);
  return JSON.parse(out.toString());
}

// `qwl validate --static --json` for one file: what the document says. (Without --static, validate also builds
// the circuits and checks the workload's own code, which is not beside a file the bench holds.)
// Never throws: a failure to run is reported as an error.
function validate(file) {
  try {
    return JSON.parse(execFileSync('qwl', ['validate', file, '--static', '--json'], { stdio: ['ignore', 'pipe', 'pipe'] }).toString());
  } catch (e) {
    try { return JSON.parse(e.stdout.toString()); } catch { return { valid: false, errors: [{ message: 'qwl validate failed to run' }] }; }
  }
}

// `qwl validate` for many files: {file: {valid, errors}}, from a few Python processes side by side.
// With `src` (a folder that holds the qwl package), that copy of QWL is used in place of the installed one.
// A file that makes the validator itself fail is reported with crashed: true. Falls back to one
// `qwl validate` per file when that Python cannot import qwl.
const VALIDATE_MANY = [
  'import sys, json, warnings', 'warnings.filterwarnings("ignore")',
  'if len(sys.argv) > 1: sys.path.insert(0, sys.argv[1])',
  'from qwl.loader import load, QwlError', 'from qwl.validate import analyze', 'from qwl import report',
  'out = {}',
  'for f in json.load(sys.stdin):',
  '    try:',
  '        a = analyze(load(f))    # what the document says: the page checks that much, and builds nothing',
  '        r = {"valid": True, "errors": []} if a.ok else report.invalid(a.errors)',
  '    except QwlError as e:',
  '        r = report.from_error(e)',
  '    except Exception as e:',
  '        r = {"valid": False, "errors": ["qwl validate failed: %s: %s" % (type(e).__name__, e)], "crashed": True}',
  '    out[f] = {"valid": r["valid"], "errors": r["errors"], "crashed": r.get("crashed", False)}',
  'print(json.dumps(out, default=str))'].join('\n');
async function validateMany(py, files, src, workers = Math.max(1, Math.min(4, os.cpus().length))) {
  const part = i => files.filter((_, n) => n % workers === i);
  const one = list => new Promise((resolve, reject) => {
    const child = execFile(py, ['-I', '-c', VALIDATE_MANY, ...(src ? [src] : [])], { maxBuffer: 1 << 28 }, (err, stdout) => {
      if (err) return reject(err);
      try { resolve(JSON.parse(stdout)); } catch (e) { reject(e); }
    });
    child.stdin.end(JSON.stringify(list));
  });
  try {
    return Object.assign({}, ...(await Promise.all(Array.from({ length: workers }, (_, i) => one(part(i))))));
  } catch {
    return Object.fromEntries(files.map(f => [f, validate(f)]));
  }
}

module.exports = { findPython, loadYAML, validate, validateMany };
