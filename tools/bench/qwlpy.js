// Helpers shared by preview.js and the bench test: find a Python that can
// read YAML, load a workload, and run `qwl validate`.
const { execFileSync } = require('child_process');
const fs = require('fs');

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

// `qwl validate --json` for one file. Never throws: a failure to run is reported as an error.
function validate(file) {
  try {
    return JSON.parse(execFileSync('qwl', ['validate', file, '--json'], { stdio: ['ignore', 'pipe', 'pipe'] }).toString());
  } catch (e) {
    try { return JSON.parse(e.stdout.toString()); } catch { return { valid: false, errors: [{ message: 'qwl validate failed to run' }] }; }
  }
}

module.exports = { findPython, loadYAML, validate };
