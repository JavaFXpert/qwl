#!/usr/bin/env node
// Render a QWL workload as one picture: circuit, tasks and settings, observables, inputs, outputs.
// Usage: node preview.js <workload.qwl.yaml> [out.png]   (default: <workload>.preview.png)
// Needs: qwl on the PATH, and Node with the playwright package and its Chromium.
const path = require('path');
const { chromium } = require('playwright');
const { findPython, loadYAML, validate } = require('./qwlpy');

if (!process.argv[2]) { console.error('usage: node preview.js <workload.qwl.yaml> [out.png]'); process.exit(2); }
const src = path.resolve(process.argv[2]);
if (!require('fs').existsSync(src)) { console.error('no such file: ' + src); process.exit(2); }
const out = path.resolve(process.argv[3] || src.replace(/\.qwl\.ya?ml$|\.ya?ml$/, '') + '.preview.png');

const doc = loadYAML(findPython(), [src])[src];
const check = validate(src);

const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pretty = s => String(s).replace(/\btheta\b/g, 'θ').replace(/\bphi\b/g, 'φ').replace(/\bpi\b/g, 'π').replace(/\*\*/g, '^');

// ---------- circuit drawing ----------
function qubitNames(q) {
  if (typeof q === 'number') return Array.from({ length: q }, (_, i) => `q${i}`);
  const names = [];
  for (const [reg, n] of Object.entries(q)) for (let i = 0; i < n; i++) names.push(`${reg}[${i}]`);
  return names;
}
function qIndex(ref, circ) {
  if (typeof ref === 'number') return ref;
  if (typeof circ.qubits === 'number') return Number(ref);
  const names = qubitNames(circ.qubits);
  const i = names.indexOf(String(ref));
  if (i >= 0) return i;
  const reg = Object.keys(circ.qubits);
  if (reg.includes(String(ref))) { let o = 0; for (const r of reg) { if (r === ref) return o; o += circ.qubits[r]; } }
  return 0;
}
const CONTROLLED = { cx: 'X', cy: 'Y', cz: 'Z', ch: 'H', crx: 'RX', cry: 'RY', crz: 'RZ', cp: 'P' };

function layoutCircuit(circ) {
  const n = qubitNames(circ.qubits).length;
  const next = Array(n).fill(0);
  const items = [];
  const groups = [];
  const all = [...Array(n).keys()];
  const place = (span) => {
    const lo = Math.min(...span), hi = Math.max(...span);
    let col = 0;
    for (let q = lo; q <= hi; q++) col = Math.max(col, next[q]);
    for (let q = lo; q <= hi; q++) next[q] = col + 1;
    return col;
  };
  const walk = (ops) => {
    for (const op of ops) {
      if (op === 'barrier') { items.push({ kind: 'barrier', col: place(all), qubits: all }); continue; }
      if (op === 'measure_all') {
        items.push({ kind: 'barrier', col: place(all), qubits: all });
        all.forEach(q => items.push({ kind: 'measure', col: place([q]), qubits: [q], label: 'meas' }));
        continue;
      }
      const key = Object.keys(op)[0];
      const val = op[key];
      if (key === 'if' || key === 'for' || key === 'while') {
        const body = op.then || op.do || [];
        const start = Math.max(...next);
        for (let q = 0; q < n; q++) next[q] = start;
        const before = items.length;
        walk(body);
        const used = items.slice(before);
        const end = Math.max(start + 1, ...next);
        for (let q = 0; q < n; q++) next[q] = end;
        const qs = used.flatMap(i => i.qubits);
        groups.push({ label: key === 'for' ? `for × ${val}` : `${key} ${val}`, c0: start, c1: end - 1,
          q0: qs.length ? Math.min(...qs) : 0, q1: qs.length ? Math.max(...qs) : n - 1 });
        continue;
      }
      if (key === 'measure') {
        for (const [q, c] of Object.entries(val)) {
          const qi = qIndex(isNaN(q) ? q : Number(q), circ);
          items.push({ kind: 'measure', col: place([qi]), qubits: [qi], label: String(c) });
        }
        continue;
      }
      if (key === 'reset') {
        [].concat(val).forEach(q => { const qi = qIndex(q, circ); items.push({ kind: 'box', col: place([qi]), qubits: [qi], label: '|0⟩' }); });
        continue;
      }
      const m = key.match(/^([a-z]+)(?:\((.*)\))?$/);
      const name = m ? m[1] : key;
      const param = m && m[2] ? pretty(m[2]) : null;
      const qs = [].concat(val).map(q => qIndex(q, circ));
      const label = name.toUpperCase() + (param ? `(${param})` : '');
      if (!Array.isArray(val) || (qs.length > 1 && /^(h|x|y|z|s|sdg|t|tdg|sx|id|rx|ry|rz|p|u)$/.test(name))) {
        // a one-qubit gate on one or several qubits
        qs.forEach(q => items.push({ kind: 'box', col: place([q]), qubits: [q], label }));
        continue;
      }
      const col = place(qs);
      if (name in CONTROLLED) {
        const t = CONTROLLED[name];
        items.push({ kind: 'ctrl', col, qubits: qs, controls: [qs[0]], target: qs[1],
          tgt: name === 'cx' ? 'plus' : name === 'cz' ? 'dot' : 'box', label: t + (param ? `(${param})` : '') });
      } else if (name === 'ccx' || name === 'ccz') {
        items.push({ kind: 'ctrl', col, qubits: qs, controls: qs.slice(0, 2), target: qs[2], tgt: name === 'ccx' ? 'plus' : 'dot' });
      } else if (name === 'swap') {
        items.push({ kind: 'swap', col, qubits: qs });
      } else if (name === 'cswap') {
        items.push({ kind: 'cswap', col, qubits: qs });
      } else {
        items.push({ kind: 'multi', col, qubits: qs, label });
      }
    }
  };
  walk(circ.ops || []);
  return { n, cols: Math.max(1, ...next), items, groups, names: qubitNames(circ.qubits) };
}

function circuitSVG(circ) {
  const L = layoutCircuit(circ);
  const colW = 64, rowH = 56, left = 64, top = 30, right = 28;
  const W = left + L.cols * colW + right, H = top + L.n * rowH + 6;
  const cx = c => left + c * colW + colW / 2;
  const cy = q => top + q * rowH + rowH / 2 - 10;
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">`;
  L.groups.forEach(g => {
    const x0 = left + g.c0 * colW + 4, x1 = left + (g.c1 + 1) * colW - 4;
    s += `<rect x="${x0}" y="${cy(g.q0) - 26}" width="${x1 - x0}" height="${cy(g.q1) - cy(g.q0) + 52}" rx="6" fill="none" stroke="var(--muted)" stroke-dasharray="4 3"/>`;
    s += `<text x="${x0 + 4}" y="${cy(g.q0) - 30}" class="glabel">${esc(pretty(g.label))}</text>`;
  });
  for (let q = 0; q < L.n; q++) {
    s += `<text x="${left - 12}" y="${cy(q) + 4}" text-anchor="end" class="qname">${esc(L.names[q])}</text>`;
    s += `<line x1="${left}" x2="${W - right}" y1="${cy(q)}" y2="${cy(q)}" stroke="var(--wire)" stroke-width="1.5"/>`;
  }
  const box = (x, y, label) => {
    const w = Math.max(36, label.length * 8 + 14);
    return `<rect x="${x - w / 2}" y="${y - 17}" width="${w}" height="34" rx="5" fill="var(--gate)" stroke="var(--gate-edge)"/>` +
      `<text x="${x}" y="${y + 5}" text-anchor="middle" class="glyph">${esc(label)}</text>`;
  };
  const dot = (x, y) => `<circle cx="${x}" cy="${y}" r="5" fill="var(--ink)"/>`;
  const plus = (x, y) => `<circle cx="${x}" cy="${y}" r="12" fill="var(--surface)" stroke="var(--ink)" stroke-width="1.5"/>` +
    `<line x1="${x - 12}" x2="${x + 12}" y1="${y}" y2="${y}" stroke="var(--ink)" stroke-width="1.5"/>` +
    `<line x1="${x}" x2="${x}" y1="${y - 12}" y2="${y + 12}" stroke="var(--ink)" stroke-width="1.5"/>`;
  const cross = (x, y) => `<path d="M${x - 7} ${y - 7}L${x + 7} ${y + 7}M${x + 7} ${y - 7}L${x - 7} ${y + 7}" stroke="var(--ink)" stroke-width="2"/>`;
  const vline = (x, qs) => `<line x1="${x}" x2="${x}" y1="${cy(Math.min(...qs))}" y2="${cy(Math.max(...qs))}" stroke="var(--ink)" stroke-width="1.5"/>`;
  for (const it of L.items) {
    const x = cx(it.col);
    if (it.kind === 'box') s += box(x, cy(it.qubits[0]), it.label);
    else if (it.kind === 'barrier') s += `<line x1="${x}" x2="${x}" y1="${cy(0) - 20}" y2="${cy(L.n - 1) + 20}" stroke="var(--muted)" stroke-width="2" stroke-dasharray="3 4"/>`;
    else if (it.kind === 'measure') {
      const y = cy(it.qubits[0]);
      s += `<rect x="${x - 18}" y="${y - 17}" width="36" height="34" rx="5" fill="var(--meas)" stroke="var(--meas-edge)"/>`;
      s += `<path d="M${x - 10} ${y + 7}A10 10 0 0 1 ${x + 10} ${y + 7}" fill="none" stroke="var(--ink)" stroke-width="1.5"/>`;
      s += `<line x1="${x}" x2="${x + 8}" y1="${y + 7}" y2="${y - 8}" stroke="var(--ink)" stroke-width="1.5"/>`;
    } else if (it.kind === 'ctrl') {
      s += vline(x, it.qubits);
      it.controls.forEach(q => { s += dot(x, cy(q)); });
      const ty = cy(it.target);
      s += it.tgt === 'plus' ? plus(x, ty) : it.tgt === 'dot' ? dot(x, ty) : box(x, ty, it.label);
    } else if (it.kind === 'swap') {
      s += vline(x, it.qubits) + cross(x, cy(it.qubits[0])) + cross(x, cy(it.qubits[1]));
    } else if (it.kind === 'cswap') {
      s += vline(x, it.qubits) + dot(x, cy(it.qubits[0])) + cross(x, cy(it.qubits[1])) + cross(x, cy(it.qubits[2]));
    } else if (it.kind === 'multi') {
      s += vline(x, it.qubits);
      it.qubits.forEach(q => { s += box(x, cy(q), it.label); });
    }
  }
  return s + '</svg>';
}

// ---------- panels ----------
function flatten(obj, prefix = '') {
  const rows = [];
  for (const [k, v] of Object.entries(obj || {})) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) rows.push(...flatten(v, key));
    else rows.push([key, Array.isArray(v) ? v.join(', ') : v]);
  }
  return rows;
}
const VERBS = ['sample', 'estimate', 'minimize', 'repeat', 'compute', 'launch', 'execute', 'learn_noise', 'calibrate', 'invoke'];
function tasksHTML(tasks) {
  return Object.entries(tasks || {}).map(([name, t]) => {
    const verb = VERBS.find(v => v in t) || Object.keys(t)[0];
    const rows = [];
    const subject = t[verb];
    rows.push([verb === 'minimize' ? 'observable' : 'circuit', typeof subject === 'object' ? JSON.stringify(subject) : subject]);
    if (t.circuit) rows.push(['circuit', t.circuit]);
    if (t.observables) rows.push(['observables', [].concat(t.observables).length + ' (see right)']);
    for (const k of ['shots', 'precision', 'max_iterations', 'sweep']) if (k in t) rows.push([k, t[k]]);
    if (t.bind) for (const [p, v] of Object.entries(t.bind)) rows.push([`${pretty(p)}`, Array.isArray(v) ? `sweep [${v.join(', ')}]` : v && typeof v === 'object' ? `sweep ${v.from} → ${v.to}, ${'points' in v ? v.points + ' points' : 'step ' + v.step}` : pretty(v)]);
    if (t.sweep) rows.push(['sweep', t.sweep]);
    if (t.optimizer) flatten(t.optimizer, 'optimizer').forEach(r => rows.push(r));
    const opts = flatten(t.options);
    const mitigation = opts.length ? opts : [['options', 'none (no mitigation)']];
    return `<div class="task"><div class="task-head"><span class="verb">${esc(verb)}</span><span class="tname">${esc(name)}</span></div>
      <table>${rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('')}
      ${mitigation.map(([k, v]) => `<tr class="opt"><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('')}</table></div>`;
  }).join('');
}
function observablesHTML(obs) {
  const entries = Object.entries(obs || {});
  if (!entries.length) return '<p class="none">No observables: the tasks sample bitstrings.</p>';
  return entries.map(([name, o]) => {
    let terms = [];
    if (o.paulis) terms = Object.entries(o.paulis).map(([label, c]) => ({ label, c }));
    else if (o.sparse) terms = o.sparse.map(([l, qs, c]) => {
      const arr = Array(o.num_qubits).fill('I');
      qs.forEach((q, i) => { arr[o.num_qubits - 1 - q] = l[i]; });
      return { label: arr.join(''), c };
    });
    return `<div class="obs"><span class="oname">${esc(name)}</span>` + terms.map(t =>
      `<span class="term">${t.c !== 1 ? `<span class="coef">${esc(t.c)}×</span>` : ''}${[...t.label].map(p =>
        `<span class="p p-${esc(p)}">${esc(p)}</span>`).join('')}</span>`).join('') + '</div>';
  }).join('');
}

function targetText(t) {
  if (!t) return 'chosen at run time';
  const parts = [];
  if (t.backend) parts.push(`backend ${t.backend}`);
  if (t.simulator) parts.push(`simulator ${t.simulator}`);
  if (!t.backend && !t.simulator) parts.push('ideal simulator by default; set at run time');
  if (t.seed !== undefined) parts.push(`seed ${t.seed}`);
  if (t.mode) parts.push(`mode ${t.mode}`);
  return parts.join(' · ');
}

const circuits = Object.entries(doc.circuits || {});
const nQubits = circuits.length ? Math.max(...circuits.map(([, c]) => c.qasm3 ? 0 : qubitNames(c.qubits).length)) : 0;
const status = check.valid
  ? `<span class="badge ok">✓ Valid</span>`
  : `<span class="badge bad">✕ ${check.errors.length} error${check.errors.length === 1 ? '' : 's'}</span>`;
const errorsHTML = check.valid ? '' : `<div class="errors">${check.errors.map(e => `<div>${esc(e.where || e.path || '')} ${esc(e.message || JSON.stringify(e))}</div>`).join('')}</div>`;

const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
:root{--surface:#fff;--page:#f4f5f7;--ink:#191919;--muted:#666;--line:#e7e7e7;--wire:#9a9a9a;
--gate:#e8f1fc;--gate-edge:#257de0;--meas:#f2f2f2;--meas-edge:#8a8a8a;--x:#257de0;--y:#f47230;--z:#00b894}
body{margin:0;background:var(--page);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink)}
.card{width:1040px;background:var(--surface);border:1px solid rgba(0,0,0,.08);border-radius:14px;margin:16px;overflow:hidden}
header{display:flex;align-items:baseline;gap:14px;padding:18px 24px 14px;border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:22px;margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.meta{color:var(--muted);font-size:13px}
.badge{font-size:12px;font-weight:600;padding:3px 9px;border-radius:99px;margin-left:auto}
.ok{background:#e3f6e6;color:#006c10}.bad{background:#fde7e7;color:#a11d1d}
.tabs{display:flex;gap:4px;padding:0 24px;border-bottom:1px solid var(--line);background:#fafafa}
.tabs span{font-size:12px;font-weight:600;color:var(--muted);padding:9px 12px}
section{padding:14px 24px}
h2{font-size:12px;font-weight:600;color:var(--muted);margin:0 0 8px;text-transform:none}
.cname{font-family:ui-monospace,Menlo,monospace;font-size:13px;margin:6px 0 2px}
.qname{font:12px ui-monospace,Menlo,monospace;fill:var(--muted)}
.glyph{font:600 13px ui-monospace,Menlo,monospace;fill:var(--ink)}
.glabel{font:11px system-ui;fill:var(--muted)}
.grid{display:grid;grid-template-columns:1fr 1fr;border-top:1px solid var(--line)}
.grid section+section{border-left:1px solid var(--line)}
.task{margin-bottom:10px}.task-head{display:flex;gap:8px;align-items:center;margin-bottom:4px}
.verb{font-size:11px;font-weight:700;background:#191919;color:#fff;border-radius:4px;padding:2px 6px}
.tname{font-family:ui-monospace,Menlo,monospace}
table{border-collapse:collapse;width:100%;font-size:13px}
td{padding:4px 0;border-bottom:1px solid var(--line);vertical-align:top}
td:first-child{color:var(--muted);width:46%}
td:last-child{font-family:ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums}
.obs{display:flex;align-items:center;gap:8px;padding:5px 0;border-bottom:1px solid var(--line)}
.oname{font-family:ui-monospace,Menlo,monospace;min-width:56px;padding-right:8px;color:var(--muted)}
.term{display:inline-flex;gap:3px;align-items:center;margin-right:8px}
.coef{font-size:12px;color:var(--muted);margin-right:2px}
.p{display:inline-block;width:22px;height:22px;line-height:20px;text-align:center;border-radius:4px;border:2px solid #d0d0d0;font:600 12px ui-monospace,Menlo,monospace;color:var(--ink)}
.p-X{border-color:var(--x)}.p-Y{border-color:var(--y)}.p-Z{border-color:var(--z)}.p-I{color:#aaa}
.qhint{font-size:11px;color:var(--muted);margin:2px 0 6px}
.none{color:var(--muted);margin:0}
.outs{border-top:1px solid var(--line)}
.out{font-family:ui-monospace,Menlo,monospace;font-size:13px;padding:2px 0}
.out b{font-weight:600}.out span{color:var(--muted)}
.errors{background:#fde7e7;color:#a11d1d;padding:10px 24px;font-size:13px}
</style></head><body><div class="card">
<header><h1>${esc(doc.name)}</h1><span class="meta">${esc(path.basename(src))} · QWL ${esc(doc.qwl)} · ${nQubits} qubit${nQubits === 1 ? '' : 's'} · ${Object.keys(doc.tasks || {}).length} task(s) · runs on: ${esc(targetText(doc.target))}</span>${status}</header>
${errorsHTML}
<section><h2>Circuit</h2>${circuits.map(([name, c]) => `<div class="cname">${esc(name)}${c.parameters ? ` · parameters: ${esc(pretty(c.parameters.map(p => typeof p === 'string' ? p : `${p.vector}[${p.length}]`).join(', ')))}` : ''}</div>` +
  (c.qasm3 ? '<p class="none">Written as OpenQASM 3: not drawn here.</p>' : circuitSVG(c))).join('')}</section>
<div class="grid"><section><h2>Tasks &amp; settings</h2>${tasksHTML(doc.tasks)}</section>
<section><h2>Observables</h2>${Object.keys(doc.observables || {}).length ? '<div class="qhint">Letters read left to right from the highest qubit to q0.</div>' : ''}${observablesHTML(doc.observables)}</section></div>
${doc.inputs && Object.keys(doc.inputs).length ? `<section class="outs"><h2>Run inputs</h2>${Object.entries(doc.inputs).map(([k, v]) => `<div class="out"><b>${esc(k)}</b> <span>= ${esc(v)}</span></div>`).join('')}</section>` : ''}
<section class="outs"><h2>Outputs</h2>${Object.entries(doc.outputs || {}).map(([k, v]) => `<div class="out"><b>${esc(k)}</b> <span>← ${esc(v)}</span></div>`).join('')}</section>
</div></body></html>`;

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 900 }, deviceScaleFactor: 2 });
  await p.setContent(html);
  await p.locator('.card').screenshot({ path: out });
  await b.close();
  console.log(out);
})();
