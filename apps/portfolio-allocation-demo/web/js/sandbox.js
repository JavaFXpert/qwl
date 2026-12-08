// A sandbox of a page's quantum step on the notebook's smallest example, stepped through its layers: each basis
// (Copied from the finance-landscape demo's sandbox.js.)
// state's probability (a bar) and amplitude (a dial: its length and phase), written in the page's order with Qiskit's
// bitstring (qubit 0 on the right) beside it. Copied from the portfolio-selection page's two-asset sandbox and made
// general: a page gives its stages, its sliders and the state at each, and the dialog does the rest.
//
//   openSandbox({ id, title, intro, stages: [{ key, label }], stage, sliders: [{ key, label, min, max, step, value, fmt }],
//                 state(values, stage) -> { amps: [{ re, im }], ... },
//                 columns(state) -> [{ index, top, sub, accent }],   which basis states to draw, and what to say under each
//                 says(values, stage, state) -> html,                  what the stage shows
//                 best?() -> values,                                   "Best angles"
//                 note })                                              Qiskit's bit order, in the page's words

const built = {};

export function openSandbox(spec) {
  const d = built[spec.id] || build(spec);
  d.showModal();
  draw(spec, d);
}

function build(spec) {
  const d = document.createElement('dialog');
  d.id = spec.id; d.className = 'sandbox'; d.setAttribute('aria-labelledby', `${spec.id}-h`);
  d.innerHTML = `<div class="sandbox-body">
    <h2 id="${spec.id}-h">${spec.title}</h2>
    <p>${spec.intro}</p>
    <div class="seg sb-stage" role="group" aria-label="How far the circuit has run">${spec.stages.map((s) => `<button class="btn" data-stage="${s.key}" title="Run the circuit up to here">${s.label}</button>`).join('')}</div>
    ${spec.sliders.map((s) => `<label class="sb-slider"><span>${s.label}</span><input type="range" data-slider="${s.key}" min="${s.min}" max="${s.max}" step="${s.step}" value="${s.value}" title="${s.title || ''}"><output></output></label>`).join('')}
    <div class="sb-fig"><svg role="img" aria-label="Each basis state's probability and amplitude"></svg></div>
    <p class="sb-says"></p>
    <p class="note">${spec.note}</p>
    <div class="row">${spec.best ? '<button class="btn" data-best title="Set the angles that do best">Best angles</button>' : ''}<button class="btn primary" data-close>Close</button></div>
  </div>`;
  document.body.append(d);
  d.addEventListener('click', (ev) => {
    if (ev.target === d || ev.target.closest('[data-close]')) { d.close(); return; }
    const st = ev.target.closest('[data-stage]');
    if (st) { spec.stage = st.dataset.stage; draw(spec, d); }
    if (ev.target.closest('[data-best]')) {
      const v = spec.best();
      Object.entries(v).forEach(([k, x]) => { d.querySelector(`[data-slider="${k}"]`).value = x; });
      spec.stage = spec.stages[spec.stages.length - 1].key; draw(spec, d);
    }
  });
  d.addEventListener('input', () => draw(spec, d));
  built[spec.id] = d;
  return d;
}

function draw(spec, d) {
  const values = Object.fromEntries(spec.sliders.map((s) => [s.key, +d.querySelector(`[data-slider="${s.key}"]`).value]));
  spec.sliders.forEach((s) => { d.querySelector(`[data-slider="${s.key}"]`).nextElementSibling.textContent = (s.fmt || ((v) => v.toFixed(2)))(values[s.key]); });
  d.querySelectorAll('[data-stage]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.stage === spec.stage)));
  const state = spec.state(values, spec.stage), cols = spec.columns(state), svg = d.querySelector('svg');
  const W = Math.max(300, svg.clientWidth || 520), many = cols.length > 8;
  const perRow = many && W / cols.length < 34 ? Math.ceil(cols.length / 2) : cols.length;     // a phone: two rows of 8
  const colW = W / perRow, h = many ? 80 : 104, R = many ? 7 : 18, bw = Math.min(52, colW * 0.6);
  const block = h + (many ? 64 : 108) + 18;                       // one row: the bars, their labels, the dials
  svg.setAttribute('viewBox', `0 0 ${W} ${block * Math.ceil(cols.length / perRow) + 4}`);
  let out = '';
  cols.forEach((c, i) => {
    const row = Math.floor(i / perRow), y0 = row * block, top = y0 + 22, base = top + h, cy = base + (many ? 52 : 84);
    if (i % perRow === 0) out += `<text x="2" y="${y0 + 12}" font-size="10" fill="var(--muted)">PROBABILITY</text><text x="2" y="${cy - R - 4}" font-size="10" fill="var(--muted)">AMPLITUDE: LENGTH AND PHASE</text>`;
    const a = state.amps[c.index], p = a.re * a.re + a.im * a.im, x = (i % perRow) * colW + colW / 2, bh = h * p;
    out += `<g data-basis="${c.index}"><rect x="${x - bw / 2}" y="${base - bh}" width="${bw}" height="${bh}" fill="${c.accent ? 'var(--accent)' : 'var(--ink)'}"/>`;
    out += `<line x1="${x - colW * 0.45}" x2="${x + colW * 0.45}" y1="${base}" y2="${base}" stroke="var(--rule)"/>`;
    if (!many || p > 0.04) out += `<text x="${x}" y="${base - bh - 4}" font-size="${many ? 8 : 12}" text-anchor="middle" fill="var(--ink)">${(100 * p).toFixed(many ? 0 : 1)}%</text>`;
    out += `<text x="${x}" y="${base + (many ? 11 : 17)}" font-size="${many ? 8 : 13}" font-weight="600" text-anchor="middle" fill="var(--ink)">${c.top}</text>`;
    out += `<text x="${x}" y="${base + (many ? 20 : 33)}" font-size="${many ? 7 : 11}" text-anchor="middle" fill="var(--muted)">${c.sub}</text>`;
    if (c.sub2) out += `<text x="${x}" y="${base + (many ? 28 : 48)}" font-size="${many ? 7 : 11}" text-anchor="middle" fill="var(--muted)">${c.sub2}</text>`;
    const mag = Math.hypot(a.re, a.im), ang = Math.atan2(a.im, a.re), scale = many ? 2 : 1;
    out += `<circle cx="${x}" cy="${cy}" r="${R}" fill="none" stroke="var(--hair)"/>`;
    out += `<line x1="${x}" y1="${cy}" x2="${x + R * Math.min(1, scale * mag) * Math.cos(ang)}" y2="${cy - R * Math.min(1, scale * mag) * Math.sin(ang)}" stroke="var(--accent)" stroke-width="${many ? 1.5 : 2.5}" stroke-linecap="round"/></g>`;
  });
  svg.innerHTML = out;
  d.querySelector('.sb-says').innerHTML = spec.says(values, spec.stage, state);
}
