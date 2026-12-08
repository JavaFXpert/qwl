import * as M from './model.js';
import { openSandbox } from './sandbox.js';
import { mountReview } from './review.js';
import { fillAudit } from './audit.js';

{
  const $ = (id) => document.getElementById(id);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const store = {
    get(k) { try { return localStorage.getItem('portfolio-allocation-demo.' + k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem('portfolio-allocation-demo.' + k, v); } catch { /* private mode */ } },
  };

  // The page's own server, when it has one: it runs cases on the service, and lets the presenter use hardware.
  // Without it (a static copy of the page) the page replays the recorded runs, and computes a changed case here.
  // server: the page's server answered. live: it can run cases (it has the service's key). A page with a server
  // signs the presenter in only through it, whether or not it is live; the mock sign-in is for a copy without one.
  const API = { server: false, live: false, hardware: false, presenter: false };
  const LEAST_BUSY = 'least_busy';
  // A copy with no server shows example machines and queues, as it shows an example budget.
  const EXAMPLE_MACHINES = [{ name: 'ibm_kingston', pending_jobs: 2 }, { name: 'ibm_fez', pending_jobs: 7 },
    { name: 'ibm_torino', pending_jobs: 15 }];
  async function api(method, path, body) {
    const r = await fetch('api/' + path, {
      method, credentials: 'same-origin',
      headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
    });
    let said = null;
    try { said = await r.json(); } catch { /* no body */ }
    if (!r.ok) {
      const e = new Error(said && typeof said.detail === 'string' ? said.detail : `The server answered ${r.status}.`);
      e.status = r.status; throw e;
    }
    return said;
  }

  // ------------------------------------------------------------------------------------------ state
  const MENU = M.MENU, NAMES = M.NAMES;
  const METHODS = ['QAOA weak', 'QAOA sufficient', 'Local 80', 'Local grid 237', 'Uniform 3072'];
  const LAST = METHODS.length;          // frames 0 .. LAST - 1 are the methods; frame LAST is the comparison
  const SHOTS = [256, 512, 1024];
  const CIRCUITS = [0, 1, 2, 3, 4, 5].map((c) => ({ penalty: c < 3 ? 'weak' : 'sufficient', weight: M.WEIGHTS[c % 3] }));
  let RECORDED = [];
  const full = (c) => ({ ...M.CASE, ...c });
  const sameCase = (a, b) => JSON.stringify(full(a)) === JSON.stringify(full(b));
  const feesOf = (c) => (c.rebalance ? [true, c.fee_rate, c.fixed_fee] : [false, 0, 0]);
  const sameFees = (a, b) => JSON.stringify(feesOf(full(a))) === JSON.stringify(feesOf(full(b)));
  const stored = (k, ok, fallback) => { const t = store.get(k), v = Number(t); return t !== null && t !== '' && ok(v) ? v : fallback; };
  const S = {
    case: full({}), preset: 'base', name: 'Base budget',
    editing: false, draft: null,
    shots: stored('shots', (v) => SHOTS.includes(v), 1024),
    run: null,                 // { kind, source, outputs, phase, view, token, machine, case, shots }
    frame: -1, playing: false, timer: 0,
    circuit: 4,                // the circuit the Algorithm tab shows: the sufficient penalty at w = 0.5
    seed: 11,                  // the seed whose classical runs Fig. 1 shows
    pick: null,                // the holding tapped in Fig. 1 (an index)
    owner: store.get('owner') === '1',
    hwRuns: 1, hwSeconds: 12,  // prototype: today's use of the template's budget
    budget: null, failure: null,
    machine: store.get('machine') || LEAST_BUSY, machines: null, machinesAt: 0,
  };
  const STEP_MS = 1100, HW_QUEUE_MS = 2600;
  let part = 'holdings';

  // ------------------------------------------------------------------------------------------ the model, cached
  const MODEL = M.model(MENU);
  const ON_BUDGET = Array.from({ length: M.HOLDINGS }, (_, i) => M.counts(i).reduce((a, b) => a + b, 0) === M.TARGET_UNITS);
  let RC = null;
  function cur() {                       // every holding under the rules now
    const key = JSON.stringify(S.case);
    if (!RC || RC.key !== key) RC = { key, rows: M.every(MENU, S.case), rules: M.rules(S.case) };
    return RC;
  }
  const TC = new Map();                  // trained circuits, by the fees that make their score
  function trainedAll() {
    const key = JSON.stringify(feesOf(S.case));
    if (!TC.has(key)) TC.set(key, M.train(MENU, S.case));
    return TC.get(key);
  }
  function circuitInfo(c) {             // a circuit's angles and averages: the run's if it has them, else training here
    const o = done() ? S.run.outputs : null, t = trainedAll().circuits[c];
    return o && o.per_circuit ? { ...t, ...o.per_circuit[c] } : t;
  }

  // ------------------------------------------------------------------------------------------ the run
  const done = () => S.run && S.run.phase === 'done';
  function proposedMap(o) {              // holding index -> the circuits that proposed it
    return new Map(o.archive.map((a) => [M.indexOf(a.holding.split('').map(Number)), new Set(a.circuits)]));
  }
  // The run's results under the rules the page has now. A rule that never enters the circuit (a cap, the risk
  // limit) needs no new run: the same proposals are graded again. A change of fees changes the score, and the run.
  function results() {
    if (!done()) return null;
    const o = S.run.outputs;
    if (sameCase(S.run.case, S.case)) return o;
    const key = JSON.stringify(S.case);
    if (!S.run.regraded || S.run.regraded.key !== key) {
      S.run.regraded = { key, out: M.grade(MENU, S.case, { strengths: o.strengths, circuits: o.per_circuit }, proposedMap(o)) };
    }
    return { ...o, ...S.run.regraded.out };
  }
  function methodRuns(name) {
    const r = results();
    return r ? r.methods.filter((m) => m.method === name) : [];
  }
  function frameArchive(f) {             // the holdings (indices) the method of frame f proposed, at the chosen seed
    const r = results();
    if (!r || f < 0 || f >= LAST) return [];
    const runs = methodRuns(METHODS[f]), m = runs.find((x) => x.seed === null || x.seed === S.seed) || runs[0];
    return m ? m.archive.map((h) => M.indexOf(h.split('').map(Number))) : [];
  }
  function matchRecorded() { return RECORDED.find((r) => sameCase(r.case, S.case) && r.shots === S.shots); }

  function clearRun() {
    if (S.run && S.run.timer) clearTimeout(S.run.timer);
    clearTimeout(S.timer); S.run = null; S.frame = -1; S.playing = false;
  }

  function start(kind, replay = false) {
    if (API.live && !replay) { liveStart(kind); return; }
    const rec = matchRecorded();
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: rec ? 'recorded' : 'computed', outputs: null, phase: 'queued', case: { ...S.case }, shots: S.shots };
    if (kind === 'hardware') { S.hwRuns += 1; run.machine = machineName(); }
    S.run = run; syncTools(); panels(); draw();
    const finish = () => {
      if (S.run !== run) return;
      run.phase = 'done';
      if (kind === 'hardware') S.hwSeconds += 9;
      syncTools(); play(true); panels();
    };
    run.timer = setTimeout(() => {
      if (S.run !== run) return;
      run.phase = 'running'; panels();
      run.timer = setTimeout(() => {                    // computing a case takes a moment: let the page show it first
        if (S.run !== run) return;
        run.outputs = rec ? rec.ideal : M.computeRun(MENU, S.case, S.shots, 23, trainedAll());
        run.seconds = rec ? rec.ideal.seconds : null;
        run.timer = setTimeout(finish, kind === 'hardware' ? 1500 : 300);
      }, 60);
    }, kind === 'hardware' ? HW_QUEUE_MS : 300);
  }

  // ------------------------------------------------------------------------------------------ a live run
  // Posted to the page's server, then followed: the outputs arrive together when the run has finished (one job).
  function inputs() {
    const c = S.case;
    return { menu: MENU.map((r) => r.slice()), sector_cap: c.sector_cap, held_cap: c.held_cap, rebalance: c.rebalance,
      fee_rate: c.fee_rate, fixed_fee: c.fixed_fee, risk_model: c.risk_model, confidence: c.confidence,
      limit_risk: c.limit_risk, cvar_limit: c.cvar_limit, scenarios: c.scenarios.map((r) => r.slice()), shots: S.shots };
  }
  async function liveStart(kind) {
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: 'live', outputs: null, phase: 'queued', view: {}, case: { ...S.case }, shots: S.shots };
    S.run = run; syncTools(); panels(); draw();
    try {
      if (kind === 'hardware') run.machine = machineName();
      const said = await api('POST', kind === 'hardware' ? 'hardware-runs' : 'simulations',
        kind === 'hardware' ? { ...inputs(), backend: S.machine } : inputs());
      if (S.run !== run) return;
      run.token = said.run; run.view = { status: said.status, ahead: said.ahead, backend: said.backend };
      if (said.backend) run.machine = said.backend;
      if (kind === 'hardware') { refreshBudget(); loadMachines(true); }
      panels(); follow(run);
    } catch (e) {
      if (S.run !== run) return;
      failRun(e.message);
      // The run may have started all the same, if the answer was lost on the way (a proxy's timeout): look for it.
      if (kind === 'hardware' && (!e.status || e.status >= 500)) setTimeout(resume, 5000);
      if (kind === 'hardware' && e.status === 409) loadMachines(true);   // the chosen machine may have stopped
    }
  }
  function follow(run) {
    run.timer = setTimeout(async () => {
      if (S.run !== run) return;
      let view;
      try { view = await api('GET', 'runs/' + run.token); run.misses = 0; } catch (e) {
        run.misses = (run.misses || 0) + 1;
        if (e.status === 404 || run.misses > 20) { if (S.run === run) failRun(e.message); return; }
        follow(run); return;
      }
      if (S.run !== run) return;
      arrive(run, view);
      if (S.run === run && run.phase !== 'done') follow(run);
    }, run.kind === 'hardware' ? 4000 : 700);
  }
  function arrive(run, view) {
    run.view = view;
    if (view.status === 'completed' && view.outputs && Array.isArray(view.outputs.methods)) {
      run.outputs = view.outputs; run.phase = 'done';
      if (view.started_at && view.finished_at) run.seconds = (Date.parse(view.finished_at) - Date.parse(view.started_at)) / 1000;
      if (run.kind === 'hardware') refreshBudget();
      syncTools(); play(true); panels(); return;
    }
    if (['completed', 'failed', 'interrupted'].includes(view.status)) { failRun(view.error || 'The run ended without an answer.'); return; }
    if (view.status === 'running') run.phase = 'running';
    panels();
  }
  function failRun(msg) {
    S.failure = { kind: S.run ? S.run.kind : 'simulator', msg, machine: S.run && ((S.run.view || {}).backend || S.run.machine) };
    clearRun(); syncTools(); draw(); panels(); hint(msg, 9000);
  }
  // A hardware run that is going (started from another page, or before a reload): follow it, with its case.
  function resume() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', 'hardware-runs/current').then((found) => {
      const g = found && found.inputs;
      if (!g || typeof g.rebalance !== 'boolean' || (S.run && S.run.source === 'live' && S.run.phase !== 'done')) return;
      S.editing = false;
      S.case = full(Object.fromEntries(Object.keys(M.CASE).filter((k) => k in g).map((k) => [k, g[k]])));
      const rec = RECORDED.find((r) => sameCase(r.case, S.case));
      S.preset = rec ? rec.key : null; S.name = rec ? rec.name : 'Your own case';
      if (SHOTS.includes(g.shots)) S.shots = g.shots;
      clearRun(); S.failure = null;
      const run = { kind: 'hardware', source: 'live', outputs: null, phase: 'queued', case: { ...S.case }, shots: S.shots,
        view: { status: found.status, backend: found.backend }, token: found.run, machine: found.backend };
      S.run = run; syncTools(); draw(); panels(); hint('Following the hardware run that is going.', 6000); follow(run);
    }).catch(() => { /* none going */ });
  }
  function refreshBudget() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', 'budget').then((b) => { S.budget = b; syncTools(); backend(); }).catch(() => { /* shown as unknown */ });
    loadMachines();
  }

  // ------------------------------------------------------------------------------------------ the machine
  // The presenter runs on a machine of their choice, or on the least busy one when the run starts. The server
  // lists the machines the approved template allows that are taking jobs now, least busy first.
  function loadMachines(fresh = false) {
    if (!S.owner) return;
    if (!API.server) { S.machines = EXAMPLE_MACHINES; syncMachines(); return; }
    if (!API.live || !API.hardware || (!fresh && S.machines && Date.now() - S.machinesAt < 60000)) return;
    S.machinesAt = Date.now();
    api('GET', 'machines').then((m) => { S.machines = m.machines || []; syncMachines(); backend(); })
      .catch(() => { S.machinesAt = 0; /* the list stays as it was; the server picks the least busy */ });
  }
  const waiting = (m) => (m.pending_jobs == null ? '' : ` · ${m.pending_jobs} waiting`);
  function machineName() {
    if (S.machine !== LEAST_BUSY) return S.machine;
    return S.machines && S.machines.length ? S.machines[0].name : null;
  }
  function syncMachines() {
    const list = S.machines || [];
    if (S.machine !== LEAST_BUSY && list.length && !list.some((m) => m.name === S.machine)) S.machine = LEAST_BUSY;
    const first = list[0];
    const opts = [`<option value="${LEAST_BUSY}">Least busy${first && !narrow.matches ? ` (${first.name})` : ''}</option>`]
      .concat(list.map((m) => `<option value="${m.name}">${m.name}${waiting(m)}</option>`));
    if (S.machine !== LEAST_BUSY && !list.length) opts.push(`<option value="${S.machine}">${S.machine}</option>`);
    $('machine').innerHTML = opts.join('');
    $('machine').value = S.machine;
  }
  const narrow = matchMedia('(max-width: 600px)');
  narrow.addEventListener('change', syncMachines);
  $('machine').addEventListener('change', (ev) => { S.machine = ev.target.value; store.set('machine', S.machine); backend(); });
  $('machine').addEventListener('focus', () => loadMachines());

  // ------------------------------------------------------------------------------------------ playing the run
  // Frame k shows what method k proposed; the last frame is the comparison, with the exact references.
  function play(fromStart) {
    if (!done()) return;
    clearTimeout(S.timer);
    if (fromStart || S.frame >= LAST) S.frame = reduced ? LAST : 0;
    S.playing = S.frame < LAST;
    const tick = () => {
      draw(); panelsLive(); syncScrub();
      if (!S.playing) return;
      if (S.frame >= LAST) { S.playing = false; syncScrub(); return; }
      S.timer = setTimeout(() => { S.frame += 1; tick(); }, STEP_MS);
    };
    tick();
  }

  // ------------------------------------------------------------------------------------------ the plane
  const svg = $('plane');
  const fig = $('plane-fig');
  let box = { w: 600, h: 420 };
  const PAD = { l: 50, r: 16, t: 14, b: 36 };
  const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v - Math.round(v)) < 1e-9 ? Math.abs(Math.round(v)) : Math.abs(v).toFixed(2)}`;
  const fmt = (v, d = 2) => (Number.isInteger(v) ? String(v) : v.toFixed(d)).replace('-', '−');   // a true minus
  const pct = (v, d = 0) => `${(100 * v).toFixed(d)}%`;
  const sd = (row) => Math.sqrt(row.variance);

  function ticks(lo, hi) {
    const raw = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((s) => s >= raw);
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 1e6) / 1e6);
    return out;
  }
  function frame(xlo, xhi, ylo, yhi, X, Y, w, h, pad, xl, yl) {
    let out = '';
    for (const v of ticks(xlo, xhi)) out += `<line x1="${X(v)}" x2="${X(v)}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--grid)"/><text x="${X(v)}" y="${h - pad.b + 14}" font-size="10" text-anchor="middle" fill="var(--muted)">${fmt(v)}</text>`;
    for (const v of ticks(ylo, yhi)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${Math.abs(v) < 1e-9 ? 'var(--muted)' : 'var(--grid)'}"/><text x="${pad.l - 6}" y="${Y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${fmt(v)}</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}" stroke="var(--ink)"/><line x1="${pad.l}" x2="${pad.l}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
    out += `<text x="${(pad.l + w - pad.r) / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="var(--muted)">${xl}</text>`;
    out += `<text x="12" y="${(pad.t + h - pad.b) / 2}" font-size="10" text-anchor="middle" fill="var(--muted)" transform="rotate(-90 12 ${(pad.t + h - pad.b) / 2})">${yl}</text>`;
    return out;
  }
  let plane = null;
  function extent(rows) {
    let xhi = 1, ylo = 0, yhi = 1;
    for (const r of rows) { xhi = Math.max(xhi, sd(r)); ylo = Math.min(ylo, r.net_profit); yhi = Math.max(yhi, r.net_profit); }
    const pad = 0.06 * (yhi - ylo);
    return { xhi: xhi * 1.06, ylo: ylo < 0 ? ylo - pad : 0, yhi: yhi + pad };
  }

  function draw() {
    if (box.w < 80 || box.h < 80) return;            // hidden (another view on a phone): drawn when shown
    if (S.editing) { editor(); return; }
    const { rows, rules } = cur(), w = box.w, h = box.h, { xhi, ylo, yhi } = extent(rows);
    const X = (v) => PAD.l + (v / xhi) * (w - PAD.l - PAD.r), Y = (v) => h - PAD.b - ((v - ylo) / (yhi - ylo)) * (h - PAD.t - PAD.b);
    let out = '<defs><clipPath id="plot"><rect x="' + PAD.l + '" y="' + PAD.t + '" width="' + (w - PAD.l - PAD.r) + '" height="' + (h - PAD.t - PAD.b) + '"/></clipPath></defs>';
    out += frame(0, xhi, ylo, yhi, X, Y, w, h, PAD, 'risk: standard deviation of profit ($)', 'expected net profit ($)');
    if (rules.risk_model === 'gaussian' && rules.limit_risk) {      // CVaR <= limit  <=>  profit >= kappa * sd - limit
      const k = rules.kappa, L = rules.cvar_limit;
      out += `<g clip-path="url(#plot)"><polygon points="${X(0)},${Y(-L)} ${X(xhi)},${Y(k * xhi - L)} ${X(xhi)},${Y(ylo)} ${X(0)},${Y(ylo)}" fill="var(--cut)" opacity="0.06"/>`;
      out += `<line x1="${X(0)}" y1="${Y(-L)}" x2="${X(xhi)}" y2="${Y(k * xhi - L)}" stroke="var(--cut)" stroke-width="1.5" stroke-dasharray="6 4"/></g>`;
    }
    // every holding: off the budget faintly, on it as a ring, allowed by every rule filled
    let dots = '';
    rows.forEach((r, i) => {
      const x = X(sd(r)).toFixed(1), y = Y(r.net_profit).toFixed(1);
      if (!ON_BUDGET[i]) dots += `<circle cx="${x}" cy="${y}" r="1.6" fill="var(--uncut)" opacity="0.55"/>`;
      else if (r.feasible) dots += `<circle cx="${x}" cy="${y}" r="3.6" fill="var(--ink)"/>`;
      else dots += `<circle cx="${x}" cy="${y}" r="3.2" fill="var(--sheet)" stroke="var(--muted)" stroke-width="1.2"/>`;
    });
    out += `<g>${dots}</g>`;
    const f = Math.min(S.frame, LAST - 1), show = done() && S.frame >= 0 && S.frame < LAST ? frameArchive(f) : [];
    for (const i of show) {
      const r = rows[i], x = X(sd(r)), y = Y(r.net_profit);
      out += r.feasible ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5.5" fill="var(--accent)" stroke="var(--sheet)" stroke-width="1"/>`
        : `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="none" stroke="var(--accent)" stroke-width="1.3" opacity="${ON_BUDGET[i] ? 1 : 0.55}"/>`;
    }
    if (part === 'score') out += equalScore(rows, X, Y, xhi);       // the setting, drawn while its part is open
    if (part === 'rules') out += fronts(rows, X, Y);
    if (done() && S.frame >= LAST) out += references(rows, X, Y);
    if (S.pick !== null) {
      const r = rows[S.pick], x = X(sd(r)), y = Y(r.net_profit);
      plane = { X, Y };
      const b = beater(rows, S.pick);
      if (b !== null) {                                 // up and to the left of it: more net profit, less risk
        const bx = X(sd(rows[b])), by = Y(rows[b].net_profit);
        out += `<rect data-corner="1" x="${X(0)}" y="${PAD.t}" width="${Math.max(0, x - X(0))}" height="${Math.max(0, y - PAD.t)}" fill="var(--accent)" opacity="0.06"/>`;
        out += `<circle data-beater="${b}" cx="${bx}" cy="${by}" r="9" fill="none" stroke="var(--accent)" stroke-width="2" stroke-dasharray="3 2"/>`;
      }
      out += `<circle cx="${x}" cy="${y}" r="9" fill="none" stroke="var(--ink)" stroke-width="2.5"/>` +
        `<text x="${x + 12}" y="${y + 14}" font-size="11" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${M.holding(M.counts(S.pick))}</text>`;
    }
    svg.innerHTML = out;
    plane = { X, Y };
    if (S.pick !== null) card();
    svg.setAttribute('aria-label', describe());
    const feasible = rows.filter((r) => r.feasible).length;
    $('p-meta').textContent = `256 holdings · 31 on the budget · ${feasible} allowed`;
    hintText();
  }
  // The chosen circuit's line of equal score, through its lowest-scoring holding on the budget (as the portfolio
  // page draws its weight's): score = w(1 − net profit/M) + (1 − w)·variance/V, so on the budget, where the penalty is
  // nothing, every holding lies on or below the line. At w = 0 the score is variance alone: the line is upright.
  const [M_SCALE, V_SCALE] = M.scales(MODEL.mu, MODEL.sigma);
  const scoreAt = (r, w) => w * (1 - r.net_profit / M_SCALE) + (1 - w) * r.variance / V_SCALE;
  function lowestOnBudget(rows, w) {
    let best = null;
    rows.forEach((r, i) => { if (ON_BUDGET[i] && (best === null || scoreAt(r, w) < scoreAt(rows[best], w) - 1e-12)) best = i; });
    return best;
  }
  function equalScore(rows, X, Y, xhi) {
    const w = CIRCUITS[S.circuit].weight, k = lowestOnBudget(rows, w), r = rows[k], s = scoreAt(r, w);
    let line;
    if (w < 1e-9) line = `<line x1="${X(sd(r))}" x2="${X(sd(r))}" y1="${PAD.t}" y2="${Y(-1e6)}" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="1 4" stroke-linecap="round"/>`;
    else {
      const pts = Array.from({ length: 81 }, (_, i) => { const x = (i / 80) * xhi; return `${X(x).toFixed(1)},${Y(M_SCALE * (1 - (s - (1 - w) * x * x / V_SCALE) / w)).toFixed(1)}`; });
      line = `<polyline points="${pts.join(' ')}" fill="none" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="1 4" stroke-linecap="round"/>`;
    }
    const x = X(sd(r)), y = Y(r.net_profit);
    return `<g data-equal="${k}" clip-path="url(#plot)">${line}<path d="M${x} ${y - 7}L${x + 7} ${y}L${x} ${y + 7}L${x - 7} ${y}Z" fill="var(--accent)"/>`
      + `<text x="${x + 10}" y="${y - 8}" font-size="11" font-weight="600" fill="var(--accent)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">lowest score, w = ${fmt(w, 1)}</text></g>`;
  }
  // The allowed front: the holdings no allowed holding beats on both net profit and risk. Filtering the old
  // budget-only front by the case's rules can miss some of it (the notebook's eight against six, with a sector cap of
  // 2): a holding dominated only by holdings the new rule excludes.
  function frontOf(rows, pool) {
    return pool.filter((i) => !pool.some((j) => j !== i && rows[j].net_profit >= rows[i].net_profit - EPS && sd(rows[j]) <= sd(rows[i]) + EPS
      && (rows[j].net_profit > rows[i].net_profit + EPS || sd(rows[j]) < sd(rows[i]) - EPS)));
  }
  function frontsOf(rows) {
    const all = rows.map((r, i) => i), allowed = frontOf(rows, all.filter((i) => rows[i].feasible));
    const kept = frontOf(rows, all.filter((i) => ON_BUDGET[i])).filter((i) => rows[i].feasible);
    return { allowed, kept, missed: allowed.filter((i) => !kept.includes(i)) };
  }
  function fronts(rows, X, Y) {
    const { allowed, missed } = frontsOf(rows), pts = allowed.slice().sort((a, b) => sd(rows[a]) - sd(rows[b]));
    let out = `<g data-front="${allowed.length}"><polyline points="${pts.map((i) => `${X(sd(rows[i])).toFixed(1)},${Y(rows[i].net_profit).toFixed(1)}`).join(' ')}" fill="none" stroke="var(--accent)" stroke-width="1.5"/>`;
    for (const i of missed) {
      const x = X(sd(rows[i])), y = Y(rows[i].net_profit);
      out += `<rect data-missed="${i}" x="${x - 6}" y="${y - 6}" width="12" height="12" fill="none" stroke="var(--accent)" stroke-width="2"/>`
        + `<text x="${x + 9}" y="${y + 16}" font-size="10" fill="var(--accent)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${M.holding(rows[i].counts)}</text>`;
    }
    return out + '</g>';
  }
  function frontNote() {
    const { rows } = cur(), { allowed, kept, missed } = frontsOf(rows), n = rows.filter((r) => r.feasible).length;
    $('front-note').innerHTML = `In Fig. 1, the line is the front of the ${n} allowed holdings: <b>${allowed.length}</b> that no allowed holding beats on both net profit and risk. `
      + (missed.length ? `Filtering the old budget-only front by this case’s rules keeps only <b>${kept.length}</b>: it misses ${missed.map((i) => `<b>${M.holding(rows[i].counts)}</b>`).join(' and ')} (boxed), each beaten before only by holdings the rules now exclude. Keep every holding, and work the front out again.`
        : 'Here filtering the old budget-only front by the rules would find the same front.');
  }

  function references(rows, X, Y) {     // the exact references: the lowest score (◆) and the most net profit (★)
    const r = results(), at = (h) => M.indexOf(h.split('').map(Number));
    let out = '';
    const mark = (i, label, shape, dy) => {
      const x = X(sd(rows[i])), y = Y(rows[i].net_profit);
      const glyph = shape === 'diamond' ? `<path d="M${x} ${y - 9}L${x + 9} ${y}L${x} ${y + 9}L${x - 9} ${y}Z" fill="none" stroke="var(--ink)" stroke-width="2"/>`
        : `<circle cx="${x}" cy="${y}" r="10" fill="none" stroke="var(--accent)" stroke-width="2.5"/>`;
      return glyph + `<text x="${x + 13}" y="${y + dy}" font-size="11" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${label}</text>`;
    };
    r.exact.profit_best.forEach((b) => { out += mark(at(b.holding), `most profit ${b.holding}`, 'ring', -8); });
    r.exact.score_best.forEach((b) => { out += mark(at(b.holding), `lowest score ${b.holding}`, 'diamond', 16); });
    return out;
  }
  function describe() {
    if (!done() || S.frame < 0) return 'Every holding of four assets, by risk and expected net profit';
    if (S.frame < LAST) return `${METHODS[S.frame]}: ${frameArchive(S.frame).length} holdings proposed`;
    const r = results();
    return r.exact.profit_best.length ? `The exact references: most profit ${r.exact.profit_best.map((b) => b.holding).join(', ')}` : 'No holding passes every rule';
  }

  // ------------------------------------------------------------------------------------------ a tapped holding
  // Any dot can be tapped: its card says what the holding is (its counts and switches), what it gives and risks,
  // which rules it breaks, and which methods proposed it. The Rules part follows it.
  function nearest(at) {
    if (!plane) return null;
    const rows = cur().rows;
    let found = null, best = 14;                      // within 14 px of the tap
    rows.forEach((r, i) => {
      const d = Math.hypot(plane.X(sd(r)) - at[0], plane.Y(r.net_profit) - at[1]) - (ON_BUDGET[i] ? 3 : 0);
      if (d < best) { best = d; found = i; }
    });
    return found;
  }
  const RULE_SAYS = {
    budget: (v, k) => `invests ${money(M.UNIT * k.reduce((a, b) => a + b, 0))}, not $400`,
    sector: (v) => `${v} unit${v === 1 ? '' : 's'} over the sector cap`,
    held: (v) => `${v} asset${v === 1 ? '' : 's'} too many`,
    cash: (v) => `cash short by ${money(v)}`,
    risk: (v) => `CVaR ${money(v)} over the limit`,
  };
  function holdingWords(k) {
    const parts = k.map((c, a) => (c ? `${NAMES[a]} ${money(M.UNIT * c)}` : null)).filter(Boolean);
    return parts.length ? parts.join(', ') : 'all cash';
  }
  function proposers(i) {
    const r = results(), h = M.holding(M.counts(i));
    if (!r) return [];
    return METHODS.filter((name) => methodRuns(name).some((m) => m.archive.includes(h)));
  }
  const EPS = 1e-9;
  function dominators(rows, i) {
    const r = rows[i];
    return rows.map((x, j) => j).filter((j) => j !== i && rows[j].feasible && rows[j].net_profit >= r.net_profit - EPS && sd(rows[j]) <= sd(r) + EPS
      && (rows[j].net_profit > r.net_profit + EPS || sd(rows[j]) < sd(r) - EPS));
  }
  function beater(rows, i) {
    const d = dominators(rows, i).filter((j) => dominators(rows, j).length === 0);       // on the allowed front
    if (!d.length || !plane) return null;
    const at = (j) => [plane.X(sd(rows[j])), plane.Y(rows[j].net_profit)], [x, y] = at(i);
    return d.reduce((a, j) => (Math.hypot(at(j)[0] - x, at(j)[1] - y) < Math.hypot(at(a)[0] - x, at(a)[1] - y) ? j : a));
  }
  function compareWords(rows, i) {
    const b = beater(rows, i), r = rows[i];
    if (b !== null) {
      const dp = rows[b].net_profit - r.net_profit, dr = sd(r) - sd(rows[b]);
      const how = [dp > EPS ? `${money(dp)} more net profit` : 'the same net profit', dr > EPS ? `${money(dr)} less risk` : 'the same risk'].join(' and ');
      return `Beaten on both by <b>${M.holding(rows[b].counts)}</b> (ringed in Fig. 1), which is allowed: ${how}. Anything in the shaded corner would beat it too.`;
    }
    return r.feasible ? 'On the allowed front: no allowed holding beats it on both net profit and risk.' : 'No allowed holding beats it on both net profit and risk, but it is not allowed itself.';
  }
  function card() {
    const { rows, rules } = cur(), i = S.pick, r = rows[i], k = r.counts;
    const pairs = k.map((c) => `${c & 1}${(c >> 1) & 1}`).join(' · ');
    const worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[rules.confidence];
    const broken = Object.entries(r.broken).map(([rule, v]) => RULE_SAYS[rule](v, k));
    const by = proposers(i);
    $('pick').innerHTML = `<button class="btn icon" data-act="close" aria-label="Close" title="Close">×</button>` +
      `<p><b class="mono">${M.holding(k)}</b>: <b>${holdingWords(k)}</b>. <span class="muted">Switches ${pairs} (one-unit, two-unit, STDY first); Qiskit prints <span class="mono">${M.qiskitLabel(i)}</span>.</span></p>` +
      `<p>Net profit ${money(r.net_profit)} a year${r.fees ? ` (after ${money(r.fees)} of fees)` : ''}, risk ${money(sd(r))}; its worst ${worst} of years lose ${money(r.cvar)} on average (${rules.risk_model === 'scenario' ? 'stress scenarios' : 'Gaussian'}).</p>` +
      `<p>${broken.length ? `<b>Not allowed</b>: ${broken.join('; ')}.` : '<b>Allowed</b> by every rule of the case.'}${done() ? ` ${by.length ? `Proposed by ${by.join(', ')}.` : 'No method proposed it.'}` : ''}</p>` +
      `<p>${compareWords(rows, i)}</p>`;
    $('pick').hidden = false; $('hint').hidden = true;
  }
  function closePick() { $('pick').hidden = true; $('hint').hidden = false; }
  $('pick').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-act="close"]')) { S.pick = null; closePick(); draw(); panelsLive(); }
  });
  function point(ev) { const r = svg.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; }
  svg.addEventListener('pointerup', (ev) => {
    if (S.editing) return;
    const k = nearest(point(ev));
    S.pick = k === null || k === S.pick ? null : k;
    if (S.pick === null) closePick();
    draw(); panelsLive();
  });

  // ------------------------------------------------------------------------------------------ editing the case
  // The rules are the case: what changes the circuit's score (the starting point and the fees) and what is only
  // checked after the run (the caps and the risk limit). Done keeps the changes; Cancel puts the case back.
  const ED = [
    { key: 'sector_cap', label: 'STDY + GROW at most', small: 'units of the two assets in one sector', min: 0, max: 6, step: 1, show: (v) => (v >= 6 ? 'no cap' : `${v} unit${v === 1 ? '' : 's'}`) },
    { key: 'held_cap', label: 'Assets held at most', small: 'how many of the four may be held', min: 1, max: 4, step: 1, show: (v) => (v >= 4 ? 'no cap' : String(v)) },
    { key: 'fee_rate', label: 'Fee on traded dollars', small: 'buys and sells both count', min: 0, max: 0.2, step: 0.005, show: (v) => `${fmt(100 * v, 1)}%`, needs: 'rebalance' },
    { key: 'fixed_fee', label: 'Fee per changed asset', small: 'for each asset whose count changes', min: 0, max: 10, step: 0.5, show: money, needs: 'rebalance' },
    { key: 'cvar_limit', label: 'Worst years lose at most', small: 'the CVaR limit', min: 0, max: 100, step: 1, show: money, needs: 'limit_risk' },
  ];
  function editor() {
    const d = S.draft, rows = M.every(MENU, d), allowed = rows.filter((r) => r.feasible).length;
    const SAYS = { rebalance: 'Where the holding starts', risk_model: 'How the worst years are worked out', confidence: 'The share of years CVaR averages', limit_risk: 'Whether CVaR is a limit or only reported' };
    const seg = (key, options) => `<div class="seg" role="group">${options.map(([v, t]) => `<button class="btn" data-set="${key}" data-v='${JSON.stringify(v)}' aria-pressed="${d[key] === v}" title="${SAYS[key]}: ${t}">${t}</button>`).join('')}</div>`;
    const stepper = (e) => `<div class="ed-row${e.needs && !d[e.needs] ? ' off' : ''}"><span><b>${e.label}</b><small>${e.small}</small></span><div class="stepper"><button class="btn icon" data-step="${e.key}" data-by="-1" aria-label="Less" title="Lower: ${e.label.toLowerCase()}" ${e.needs && !d[e.needs] ? 'disabled' : ''}>−</button><span>${e.show(d[e.key])}</span><button class="btn icon" data-step="${e.key}" data-by="1" aria-label="More" title="Raise: ${e.label.toLowerCase()}" ${e.needs && !d[e.needs] ? 'disabled' : ''}>+</button></div></div>`;
    $('editor').innerHTML =
      `<div class="ed-row"><span><b>Start from</b><small>the funding: the circuit’s score changes with it</small></span>${seg('rebalance', [[false, '$400 cash'], [true, 'one of each + $25']])}</div>` +
      stepper(ED[2]) + stepper(ED[3]) + stepper(ED[0]) + stepper(ED[1]) +
      `<div class="ed-row"><span><b>Risk model</b><small>how the worst years are worked out</small></span>${seg('risk_model', [['gaussian', 'Gaussian'], ['scenario', 'Stress scenarios']])}</div>` +
      `<div class="ed-row"><span><b>Worst years</b><small>the share of years CVaR averages</small></span>${seg('confidence', [[0.9, '10%'], [0.95, '5%'], [0.99, '1%']])}</div>` +
      `<div class="ed-row"><span><b>Risk limit</b><small>or CVaR only reported</small></span>${seg('limit_risk', [[false, 'reported'], [true, 'a limit']])}</div>` +
      stepper(ED[4]) +
      `<p class="preview">With these rules ${allowed} of the 256 holdings are allowed (31 meet the budget). ${sameFees(d, S.case) ? (done() ? 'The circuit’s score is unchanged: Done grades the run’s proposals again, with no new run.' : 'The circuit’s score is unchanged.') : 'The funding or the fees change the circuit’s score: a new run is needed.'}</p>`;
    $('edit-note').textContent = '';
    svg.innerHTML = '';
    $('p-meta').textContent = `${allowed} of 256 allowed`;
    hintText();
  }
  $('editor').addEventListener('click', (ev) => {
    const b = ev.target.closest('button'); if (!b || !S.draft) return;
    const d = S.draft;
    if (b.dataset.set) {
      d[b.dataset.set] = JSON.parse(b.dataset.v);
      if (b.dataset.set === 'rebalance' && !d.rebalance) { d.fee_rate = 0; d.fixed_fee = 0; }
      if (b.dataset.set === 'rebalance' && d.rebalance && !d.fee_rate && !d.fixed_fee) { d.fee_rate = 0.01; d.fixed_fee = 1; }
    }
    if (b.dataset.step) {
      const e = ED.find((x) => x.key === b.dataset.step);
      d[e.key] = Math.round(Math.min(e.max, Math.max(e.min, d[e.key] + Number(b.dataset.by) * e.step)) * 1000) / 1000;
    }
    editor();
  });
  function openEdit() {
    if (S.run && S.run.phase !== 'done') return;
    S.draft = { ...S.case, scenarios: S.case.scenarios.map((r) => r.slice()) };
    S.editing = true; S.playing = false; S.pick = null; closePick(); clearTimeout(S.timer);
    syncTools(); draw();
  }
  function closeEdit(keep) {
    if (keep && S.draft && !sameCase(S.draft, S.case)) {
      const refees = !sameFees(S.draft, S.case);
      S.case = full(S.draft);
      const rec = RECORDED.find((r) => sameCase(r.case, S.case));
      S.preset = rec ? rec.key : null; S.name = rec ? rec.name : 'Your own case';
      if (refees) { clearRun(); hint('The funding or the fees changed the score: press Simulate for a new run.', 6000); }
      else if (done()) { S.frame = LAST; hint('The same proposals, graded under the new rules: no new run.', 6000); }
    }
    S.draft = null; S.editing = false;
    if (done() && S.frame < 0) S.frame = LAST;
    syncTools(); draw(); panels();
  }
  $('open-edit').addEventListener('click', openEdit);
  $('cancel-edit').addEventListener('click', () => closeEdit(false));
  $('done-edit').addEventListener('click', () => closeEdit(true));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && S.editing && !$('signin').open) closeEdit(false); });

  function loadPreset(key) {
    const p = RECORDED.find((r) => r.key === key);
    S.case = full(p.case); S.preset = key; S.name = p.name; S.capFrom = key;
    S.pick = null; closePick(); clearRun(); syncTools(); draw(); panels();
  }

  // ------------------------------------------------------------------------------------------ toolbars
  function chips() {
    const c = S.case, worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[c.confidence];
    const list = [
      [c.rebalance ? 'start: one of each + $25' : 'start: $400 cash', true],
      [c.rebalance ? `fees ${fmt(100 * c.fee_rate, 1)}% + ${money(c.fixed_fee)}` : 'no fees', c.rebalance],
      [c.sector_cap >= 6 ? 'no sector cap' : `STDY + GROW ≤ ${c.sector_cap}`, c.sector_cap < 6],
      ...(c.held_cap < 4 ? [[`≤ ${c.held_cap} assets held`, true]] : []),
      [`${c.risk_model === 'scenario' ? 'stress-scenario' : 'Gaussian'} CVaR, worst ${worst}${c.limit_risk ? ` ≤ ${money(c.cvar_limit)}` : ', reported'}`, c.limit_risk],
    ];
    $('chips').innerHTML = list.map(([t, on]) => `<span class="${on ? 'on' : ''}">${t}</span>`).join('');
  }
  function syncTools() {
    $('preset').value = S.preset || 'custom';
    const busy = S.run && S.run.phase !== 'done';
    $('simulate').disabled = !!busy;
    $('preset').disabled = !!busy;
    $('hardware').hidden = !S.owner || (API.server && !API.hardware);
    $('machine-pick').hidden = $('hardware').hidden;
    $('machine').disabled = !!busy;
    const spent = API.live ? !!(S.budget && S.budget.per_day_runs && S.budget.runs >= S.budget.per_day_runs) : S.hwRuns >= 6;
    $('hardware').disabled = !!busy || spent;
    $('scrub').style.visibility = done() && !S.editing ? 'visible' : 'hidden';
    $('chips').hidden = S.editing;
    $('tools-view').hidden = S.editing;
    $('tools-edit').hidden = !S.editing;
    $('editbar').hidden = !S.editing;
    $('editor').hidden = !S.editing;
    $('open-edit').hidden = S.editing;
    $('open-edit').disabled = !!busy;
    fig.classList.toggle('editing', S.editing);
    chips(); who(); syncScrub();
  }
  function syncScrub() {
    const r = $('step');
    r.max = String(LAST); r.value = String(Math.max(0, S.frame));
    $('play').textContent = S.playing ? '❚❚' : '▶';
    $('play').setAttribute('aria-label', S.playing ? 'Pause' : 'Play');
    if (!done()) { $('step-out').textContent = ''; return; }
    $('step-out').textContent = S.frame >= LAST ? 'Exact references' : `${METHODS[Math.max(0, S.frame)]} · ${S.frame + 1}/${LAST}`;
  }
  $('play').addEventListener('click', () => { if (S.playing) { S.playing = false; clearTimeout(S.timer); syncScrub(); } else play(false); });
  $('step').addEventListener('input', (ev) => {
    if (!done()) return;
    S.playing = false; clearTimeout(S.timer); S.frame = +ev.target.value;
    draw(); panelsLive(); syncScrub();
  });
  $('preset').addEventListener('change', (ev) => { if (ev.target.value !== 'custom') loadPreset(ev.target.value); });
  $('simulate').addEventListener('click', () => start('simulator'));
  $('hardware').addEventListener('click', () => start('hardware'));
  $('target').addEventListener('change', (ev) => {        // the shots select lives in the Backend's spec grid
    if (ev.target.id !== 'shots') return;
    S.shots = +ev.target.value; store.set('shots', S.shots); clearRun(); syncTools(); draw(); panels();
  });

  function hintText() {
    if (S.hintMsg) return;
    $('hint').textContent = S.editing
      ? 'Change the case’s rules. The funding and the fees are in the circuit’s score; the caps and the risk limit are only checked after the run.'
      : !S.run ? 'Press Simulate to have QAOA, two local searches and random guessing propose holdings, or “Edit case” to change the rules. Filled dots are allowed by every rule; rings meet the budget but break another rule; specks break the budget. Tap any dot.'
        : S.run.phase !== 'done' ? (S.run.kind === 'hardware' ? 'Training on a classical computer, then one job of six circuits on the quantum computer…' : 'Training, then sampling, then the classical rivals…')
          : S.frame >= LAST ? 'The exact references, found by checking all 256 holdings: they grade every method and guide none. Tap any dot.'
            : `${describe()}: filled where every rule allows it, a ring where it breaks one. Tap any dot.`;
  }
  function hint(msg, ms = 3200) { S.hintMsg = msg; $('hint').textContent = msg; clearTimeout(hint.t); hint.t = setTimeout(() => { S.hintMsg = null; hintText(); }, ms); }

  // ------------------------------------------------------------------------------------------ presenter
  function who() {
    const el = $('who');
    el.innerHTML = S.owner
      ? `<span class="dot" aria-hidden="true"></span><span>Presenter · ${API.server && !API.hardware ? 'hardware not set up' : 'hardware runs on'}</span><button class="btn link" id="signout">Sign out</button>`
      : '<button class="btn link" id="signin-open">Presenter sign-in</button>';
    const o = $('signin-open'), x = $('signout');
    if (o) o.onclick = () => { $('pass').value = ''; $('signin-err').hidden = true; $('signin').showModal(); };
    if (x) x.onclick = () => {
      if (API.server) api('DELETE', 'presenter').catch(() => { /* signed out here either way */ });
      S.owner = false; S.budget = null; store.set('owner', '0'); syncTools(); panels();
    };
  }
  $('signin-form').addEventListener('submit', async (ev) => {
    const ok = ev.submitter && ev.submitter.value === 'ok';
    if (!API.server) { if (ok && $('pass').value) { S.owner = true; store.set('owner', '1'); loadMachines(); syncTools(); panels(); } return; }
    if (!ok) return;
    ev.preventDefault();
    const sent = $('pass').value;
    $('signin-err').hidden = true;
    try {
      await api('POST', 'presenter', { passphrase: sent });
      $('pass').value = ''; $('signin').close(); S.owner = true; refreshBudget(); loadMachines(); syncTools(); panels(); resume();
    } catch (e) { $('signin-err').textContent = e.message; $('signin-err').hidden = false; }
  });

  // ------------------------------------------------------------------------------------------ tabs and views
  const PARTS = ['holdings', 'score', 'circuit', 'training', 'rules', 'comparison'];
  function showTab(name, phone = true) {
    for (const t of ['algorithm', 'backend']) {
      $('tab-' + t).setAttribute('aria-selected', String(t === name));
      $(t).hidden = t !== name;
    }
    if (phone && document.body.dataset.view !== 'plane') setView(name);
    store.set('tab', name); panelsLive();
  }
  function setView(v) {
    document.body.dataset.view = v;
    document.querySelectorAll('.phone-tabs button').forEach((b) => (b.dataset.view === v ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
    if (v !== 'plane') showTab(v, false);
    panelsLive();
  }
  function showPart(name) {
    part = PARTS.includes(name) ? name : 'holdings';
    document.querySelectorAll('.subtabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.part === part)));
    document.querySelectorAll('.part').forEach((a) => { a.hidden = a.dataset.part !== part; });
    $('cpick').hidden = !['score', 'circuit', 'training'].includes(part);
    store.set('part', part); draw(); panelsLive();        // Fig. 1 draws what the open part teaches
  }
  document.querySelectorAll('.subtabs button').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.part)));
  document.querySelectorAll('.part .next').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.go)));
  $('tab-algorithm').addEventListener('click', () => showTab('algorithm'));
  $('tab-backend').addEventListener('click', () => showTab('backend'));
  document.querySelectorAll('.phone-tabs button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('look').addEventListener('change', (ev) => { document.documentElement.dataset.look = ev.target.value; store.set('look', ev.target.value); draw(); panels(); });
  $('c-prev').addEventListener('click', () => { S.circuit = Math.max(0, S.circuit - 1); draw(); panelsLive(); });
  $('c-next').addEventListener('click', () => { S.circuit = Math.min(5, S.circuit + 1); draw(); panelsLive(); });

  // ------------------------------------------------------------------------------------------ the algorithm tab
  const visible = (id) => { const el = $(id); return el && el.offsetParent !== null && el.clientWidth > 0; };
  function panels() { holdingsPart(); panelsLive(); }
  const circuitName = (c) => `w = ${fmt(CIRCUITS[c].weight, 1)} · ${CIRCUITS[c].penalty} penalty`;
  function panelsLive() {
    $('c-label').textContent = `Circuit ${S.circuit + 1} of 6 · ${circuitName(S.circuit)}`;
    $('c-prev').disabled = S.circuit <= 0; $('c-next').disabled = S.circuit >= 5;
    if (part === 'score' && visible('qmap')) { qMap(); qNote(); }
    if (part === 'circuit' && visible('circuit')) drawCircuit();
    if (part === 'training' && !$('algorithm').hidden) landscape();
    if (part === 'rules' && !$('algorithm').hidden) { rulesPart(); frontNote(); capstone(); }
    if (part === 'comparison' && !$('algorithm').hidden) comparison();
    fillCheck();
    backend();
  }

  function holdingsPart() {
    const { mu, sigma } = MODEL, top = Math.max(...sigma.map((row, a) => Math.sqrt(row[a])));
    $('menu-rows').innerHTML = MENU.map((r, a) => {
      const s = Math.sqrt(sigma[a][a]);
      return `<span class="row-name">${NAMES[a]}</span><span class="num">${money(mu[a])}</span><div class="bar"><i style="width:${(100 * s / top).toFixed(1)}%"></i></div><span class="num">sd ${money(s)}</span>`;
    }).join('');
    $('switch-rows').innerHTML = '<span class="label">units</span><span class="label">switches</span><span class="label">holding</span>' +
      [0, 1, 2, 3].map((c) => `<span>${c}</span><span class="mono">${c & 1} ${(c >> 1) & 1}</span><span class="num">${money(M.UNIT * c)}</span>`).join('');
    $('encode-note').innerHTML = 'Each asset’s count is two switches, one worth one unit and one worth two: <span class="math">count = s₁ + 2·s₂</span>. Four assets, eight switches, eight qubits: 2⁸ = 256 holdings, of which only <b>31</b> invest exactly $400. Profit per unit and its spread (sd) are each asset’s own; holding two units doubles the spread and quadruples the variance. Tap any holding in Fig. 1 to read its switches.';
  }

  // The QUBO matrix over the eight switches, from the circuit's fields and couplings: a bit's own coefficient on the
  // diagonal, half of a pair's off it.
  const SW = ['S1', 'S2', 'G1', 'G2', 'U1', 'U2', 'H1', 'H2'];
  function qMap() {
    const t = trainedAll(), c = t.circuits[S.circuit], P = M.pairs();
    const q = Array.from({ length: M.QUBITS }, () => new Array(M.QUBITS).fill(0));
    for (let i = 0; i < M.QUBITS; i++) q[i][i] = -2 * c.fields[i];
    P.forEach(([i, j], n) => { q[i][i] -= 2 * c.couplings[n]; q[j][j] -= 2 * c.couplings[n]; q[i][j] = q[j][i] = 2 * c.couplings[n]; });
    heat($('qmap'), q, SW, `The score's coefficients for circuit ${S.circuit + 1}`);
    const s = t.strengths;
    $('score-note').innerHTML = `Diagonal: a switch’s own coefficient (<span style="color:var(--accent)">■</span> where turning it on lowers the score); off it, a pair’s. Here λ = ${fmt(c.strength, 2)} (${c.penalty}). The score’s range is at most <b>${fmt(s.width, 4)}</b>${S.case.rebalance ? ' (1 plus the largest fees over M)' : ''}, so λ = <b>${s.sufficient}</b> is enough to make every lowest score meet the budget; 0.01 is not. At λ = ${s.sufficient} the penalty’s pairs dominate the matrix, whatever the weight.`;
  }
  function heat(svgEl, matrix, labels, title) {
    const n = matrix.length, w = svgEl.clientWidth, h = svgEl.clientHeight, L = 28, T = 4;
    const cell = Math.min((w - L - 4) / n, (h - T - 16) / n);
    const top = Math.max(...matrix.flat().map(Math.abs)) || 1;
    let out = '';
    matrix.forEach((row, i) => row.forEach((v, j) => {
      const a = Math.abs(v) / top;
      out += `<rect x="${L + j * cell}" y="${T + i * cell}" width="${cell - 1}" height="${cell - 1}" fill="${v < 0 ? 'var(--accent)' : 'var(--ink)'}" opacity="${(0.06 + 0.94 * a).toFixed(3)}"><title>${labels[i]} · ${labels[j]}: ${fmt(v, 4)}</title></rect>`;
    }));
    if (svgEl.id === 'qmap') matrix.forEach((row, i) => row.forEach((v, j) => {     // tappable, above the cells
      const on = S.qcell && S.qcell[0] === i && S.qcell[1] === j;
      out += `<rect data-q="${i},${j}" x="${L + j * cell}" y="${T + i * cell}" width="${cell - 1}" height="${cell - 1}" fill="transparent" stroke="${on ? 'var(--accent)' : 'none'}" stroke-width="2.5" style="cursor:pointer"/>`;
    }));
    labels.forEach((t, i) => { out += `<text x="${L - 4}" y="${T + i * cell + cell / 2 + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${t}</text>`; });
    if (cell >= 14) labels.forEach((t, j) => { out += `<text x="${L + j * cell + cell / 2}" y="${T + n * cell + 11}" font-size="8" text-anchor="middle" fill="var(--muted)">${t}</text>`; });
    svgEl.innerHTML = out; svgEl.setAttribute('aria-label', title);
  }

  // The pair calculator: a cell of Q, worked out as the notebook works the 76a₀a₁ and 104 terms. A switch is worth
  // u = 1 or 2 units of its asset; σ is the per-unit covariance, M and V the scales. Off the diagonal each symmetric
  // entry is (1 − w)·uᵢuⱼ·σ/V from the variance, plus λ·uᵢuⱼ from the budget penalty (so a pair's coefficient is twice
  // that); on it, a switch's own −w·u·μ/M + (1 − w)·u²·σ/V + λ(u² − 8u). With fees, the rest is the fees' part.
  function qNote() {
    if (!S.qcell) return;
    const [i, j] = S.qcell, c = trainedAll().circuits[S.circuit], w = c.weight, lam = c.strength;
    const u = (x) => (x % 2 ? 2 : 1), a = (x) => x >> 1, sig = MODEL.sigma, mu = MODEL.mu;
    const shown = qEntry(c, i, j), name = (x) => `${NAMES[a(x)]}’s ${u(x)}-unit switch`;
    let parts, made;
    if (i === j) {
      const p = -w * u(i) * mu[a(i)] / M_SCALE, v = (1 - w) * u(i) ** 2 * sig[a(i)][a(i)] / V_SCALE, pen = lam * (u(i) ** 2 - 8 * u(i));
      made = p + v + pen;
      parts = `profit −${fmt(w, 1)} × ${u(i)} × ${mu[a(i)]} / ${M_SCALE} = ${fmt(p, 4)}; variance (1 − ${fmt(w, 1)}) × ${u(i)}² × ${sig[a(i)][a(i)]} / ${V_SCALE} = ${fmt(v, 4)}; penalty ${fmt(lam, 2)} × (${u(i)}² − 8 × ${u(i)}) = ${fmt(pen, 4)}`;
    } else {
      const s = sig[a(i)][a(j)], v = (1 - w) * u(i) * u(j) * s / V_SCALE, pen = lam * u(i) * u(j);
      made = v + pen;
      parts = `variance (1 − ${fmt(w, 1)}) × ${u(i)} × ${u(j)} × ${s} / ${V_SCALE} = ${fmt(v, 5)} (the pair’s ${2 * u(i) * u(j) * s} = 2 × ${u(i)} × ${u(j)} × ${s} squared dollars, split over two entries); penalty ${fmt(lam, 2)} × ${u(i)} × ${u(j)} = ${fmt(pen, 4)}`;
    }
    const rest = shown - made;
    $('q-note').innerHTML = `<b>${i === j ? name(i) : `${name(i)} and ${name(j)}`}</b>: ${parts}.`
      + ` Together <b>${fmt(made, 4)}</b>${Math.abs(rest) > 1e-9 ? `; the fees add ${fmt(rest, 4)}, for the ${fmt(shown, 4)} shown` : ', as shown'}.`;
  }
  function qEntry(c, i, j) {
    const P = M.pairs(), n = P.findIndex(([x, y]) => (x === Math.min(i, j) && y === Math.max(i, j)));
    if (i !== j) return 2 * c.couplings[n];
    let d = -2 * c.fields[i];
    P.forEach(([x, y], k) => { if (x === i || y === i) d -= 2 * c.couplings[k]; });
    return d;
  }
  $('qmap').addEventListener('click', (ev) => {
    const r = ev.target.closest('[data-q]'); if (!r) return;
    S.qcell = r.dataset.q.split(',').map(Number); panelsLive();
  });

  function drawCircuit() {
    const s = $('circuit'), n = M.QUBITS, rowH = 15, top = 6;
    s.parentElement.style.height = (top * 2 + rowH * n + 18) + 'px';
    const w = s.clientWidth, c = circuitInfo(S.circuit);
    const cols = ['H', 'RZ', 'RZZ', 'RX', 'M'], x0 = 40, span = (w - x0 - 4) / cols.length;
    let out = '';
    for (let i = 0; i < n; i++) {
      const y = top + i * rowH + rowH / 2;
      out += `<text x="0" y="${y + 3}" font-size="9" fill="var(--muted)">${SW[i]}</text><line x1="${x0 - 4}" x2="${w - 4}" y1="${y}" y2="${y}" stroke="var(--ink)" stroke-width="0.8"/>`;
    }
    cols.forEach((col, k) => {
      const x = x0 + k * span + 3, bw = span - 6;
      if (col === 'RZZ') {
        out += `<rect x="${x}" y="${top + 1}" width="${bw}" height="${rowH * n - 2}" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x + bw / 2}" y="${top + rowH * n / 2 + 3}" font-size="10" text-anchor="middle" fill="var(--ink)">RZZ ×28</text>`;
      } else {
        for (let i = 0; i < n; i++) {
          const y = top + i * rowH + 2;
          out += `<rect x="${x}" y="${y}" width="${bw}" height="${rowH - 4}" fill="var(--sheet)" stroke="var(--ink)"/>`;
          if (bw > 20) out += `<text x="${x + bw / 2}" y="${y + rowH / 2 + 1}" font-size="8" text-anchor="middle" fill="var(--ink)">${col}</text>`;
        }
      }
    });
    out += `<text x="${x0 + 2 * span}" y="${top + rowH * n + 14}" font-size="9" text-anchor="middle" fill="var(--muted)">γ ${fmt(c.gamma, 3)} on the score ÷ ${fmt(c.kappa, 3)} · β ${fmt(c.beta, 3)}</text>`;
    s.innerHTML = out;
    $('circuit-note').textContent = 'Eight RZ, 28 RZZ and eight RX: the case’s numbers are only angles, so the approved circuit runs every case. Six of them, bound with each circuit’s angles, go in one job. Routed on a heavy-hex IBM machine, the 28 couplings take about 100 to 120 two-qubit gates.';
  }

  function landscape() {
    const s = $('landscape');
    if (!s.clientWidth) return;
    const key = JSON.stringify(feesOf(S.case));
    if (!TC.has(key)) {                    // a moment's work: let the page draw first
      s.innerHTML = `<text x="${s.clientWidth / 2}" y="${s.clientHeight / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Training…</text>`;
      clearTimeout(landscape.t); landscape.t = setTimeout(() => { trainedAll(); landscape(); }, 30);
      return;
    }
    const t = trainedAll().circuits[S.circuit], all = trainedAll().circuits;
    const same = all.filter((c) => c.penalty === 'sufficient').every((c) => Math.abs(c.gamma - all[3].gamma) < 0.02 && Math.abs(c.beta - all[3].beta) < 0.02);
    $('train-note').innerHTML = `Average score ${fmt(t.ideal, 3)} trained, against ${fmt(t.uniform, 3)} for a random bitstring and ${fmt(t.minimum, 3)} at best. Kept: γ ${fmt(t.gamma, 3)}, β ${fmt(t.beta, 3)}. The trained circuit puts <b>${pct(t.budget_ideal)}</b> of its weight on the budget, against 12% (31 in 256) by chance.` +
      (same ? ' At the sufficient penalty all three weights train to nearly the same angles: the penalty swamps the finance.' : '');
    likeliest(t);
    const w = s.clientWidth, h = s.clientHeight, L = 44, B = 30, T = 6, R = 8;
    const flat = t.grid.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
    const cw = (w - L - R) / M.GRID, ch = (h - T - B) / M.GRID;
    let out = '';
    t.grid.forEach((row, i) => row.forEach((v, j) => {
      out += `<rect x="${(L + j * cw).toFixed(1)}" y="${(h - B - (i + 1) * ch).toFixed(1)}" width="${(cw + 0.5).toFixed(1)}" height="${(ch + 0.5).toFixed(1)}" fill="var(--ink)" opacity="${(0.04 + 0.9 * (1 - (v - lo) / (hi - lo || 1))).toFixed(3)}"/>`;
    }));
    const gx = (b) => L + ((b + Math.PI / 2) / Math.PI) * (w - L - R - cw) + cw / 2;
    const gy = (g) => h - B - (g / Math.PI) * (h - T - B - ch) - ch / 2;
    const [g0, b0] = t.gridBest;
    out += `<rect x="${gx(b0) - cw / 2}" y="${gy(g0) - ch / 2}" width="${cw}" height="${ch}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    out += `<circle cx="${gx(t.beta)}" cy="${gy(t.gamma)}" r="4" fill="var(--accent)" stroke="var(--sheet)"/>`;
    out += `<text x="${(L + w - R) / 2}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">β, −π/2 to π/2</text>`;
    out += `<text x="12" y="${(T + h - B) / 2}" font-size="10" text-anchor="middle" fill="var(--muted)" transform="rotate(-90 12 ${(T + h - B) / 2})">γ, 0 to π</text>`;
    s.innerHTML = out;
  }
  // Most likely is not best: the trained circuit's likeliest holdings, before noise.
  function likeliest(t) {
    const rows = cur().rows, order = Array.from(t.p.keys()).sort((a, b) => t.p[b] - t.p[a]).slice(0, 5);
    $('dist').innerHTML = '<div class="rows">' + order.map((k) => {
      const r = rows[k], tag = r.feasible ? 'allowed' : ON_BUDGET[k] ? 'breaks a rule' : 'off the budget';
      return `<span class="mono">${M.holding(r.counts)}</span><div class="bar${r.feasible ? '' : ' cut'}"><i style="width:${(100 * t.p[k] / t.p[order[0]]).toFixed(1)}%"></i></div><span class="num">${pct(t.p[k], 1)}</span><span class="num${r.feasible ? '' : ' mark'}">${tag}</span>`;
    }).join('') + '</div>' + '<p class="note">Its likeliest holdings, before noise (units of STDY, GROW, UTIL, HEDG).</p>';
  }

  // Every rule of the case, and what it leaves of the 31 holdings on the budget; then one holding's year.
  // The capstone (the notebook's 3.9): the sector cap changed here, before against after. It is a rule checked after
  // the run, so the same proposals are graded again; before is the case as loaded or run.
  function capstone() {
    const before = (S.run && done() ? S.run.case : null) || (RECORDED.find((r) => r.key === S.capFrom) || {}).case || S.case;
    const was = M.every(MENU, before), now = cur().rows;
    const best = (rows) => { let k = -1; rows.forEach((r, i) => { if (r.feasible && (k < 0 || r.net_profit > rows[k].net_profit + 1e-9)) k = i; }); return k; };
    const bw = best(was), bn = best(now), capWord = (v) => (v >= 6 ? 'no cap' : `${v} unit${v === 1 ? '' : 's'}`);
    const res = results(), found = (rows) => { if (!res) return '—'; const k = best(rows.map((r, i) => ({ ...r, feasible: r.feasible && proposedIndex().has(i) }))); return k < 0 ? 'none' : `${M.holding(rows[k].counts)}, ${money(rows[k].net_profit)}`; };
    $('cap-out').textContent = capWord(S.case.sector_cap);
    $('cap-less').disabled = S.case.sector_cap <= 0; $('cap-more').disabled = S.case.sector_cap >= 6;
    $('cap-rows').innerHTML = ['<span class="head"></span><span class="head num">before</span><span class="head num">now</span>']
      .concat([['STDY + GROW at most', capWord(before.sector_cap ?? 6), capWord(S.case.sector_cap)],
        ['allowed holdings', was.filter((r) => r.feasible).length, now.filter((r) => r.feasible).length],
        ['the best allowed (exact)', bw < 0 ? 'none' : `${M.holding(was[bw].counts)}, ${money(was[bw].net_profit)}`, bn < 0 ? 'none' : `${M.holding(now[bn].counts)}, ${money(now[bn].net_profit)}`],
        ['the best the run proposed', found(was), found(now)]]
        .map(([k, a, b]) => `<span>${k}</span><span class="num">${a}</span><span class="num"><b>${b}</b></span>`)).join('');
    const nw = was.filter((r) => r.feasible).length, nn = now.filter((r) => r.feasible).length;
    $('cap-why').innerHTML = nn === nw ? 'Nothing changed: the cap does not bind on these holdings.'
      : `${nn < nw ? `A stricter cap only removes holdings: ${nw} → ${nn} allowed` : `A looser cap only adds holdings: ${nw} → ${nn} allowed`}, so the best available ${nn < nw ? 'can fall or stay, never rise' : 'can rise or stay, never fall'}${bw >= 0 && bn >= 0 ? ` (${money(was[bw].net_profit)} → ${money(now[bn].net_profit)})` : ''}. `
        + 'The circuit never saw the cap: the same proposals are graded again, with no new run. A holding that was beaten only by holdings the cap now excludes can join the front (the Rules part’s boxed points), which is why the archive keeps every holding.';
  }
  function proposedIndex() {
    const r = results(), set = new Set();
    if (!r) return set;
    for (const name of METHODS) for (const m of methodRuns(name)) for (const h of m.archive) set.add(M.indexOf(h.split('').map(Number)));
    return set;
  }
  function setCap(v) {
    S.capFrom = S.capFrom || S.preset;
    S.case = full({ ...S.case, sector_cap: Math.max(0, Math.min(6, v)) });
    const rec = RECORDED.find((r) => sameCase(r.case, S.case));
    S.preset = rec ? rec.key : null; S.name = rec ? rec.name : 'Your own case';
    if (done()) S.frame = LAST;
    syncTools(); draw(); panels();
  }
  $('cap-less').addEventListener('click', () => setCap(S.case.sector_cap - 1));
  $('cap-more').addEventListener('click', () => setCap(S.case.sector_cap + 1));

  // A check on each part, worked out from the case on the page (HANDOFF.md: in the part, the question, "think it
  // through first", the answer behind a toggle). Redrawn only when it changes, so an open answer stays open.
  const WORKED = {
    holdings: () => {
      const { rows } = cur(); let k = -1;
      rows.forEach((r, i) => { if (r.feasible && (k < 0 || r.net_profit > rows[k].net_profit + 1e-9)) k = i; });
      if (k < 0) return null;
      const c = rows[k].counts, pairs = c.map((n) => `(${n & 1},${(n >> 1) & 1})`).join(' ');
      return [`Decode the switch pairs ${pairs}, STDY first, each one-unit then two-unit. What holding is it, and does it meet the budget?`,
        `Counts (${c.join(',')}): ${holdingWords(c)}, ${money(M.UNIT * c.reduce((a, b) => a + b, 0))} in all, so it <b>${c.reduce((a, b) => a + b, 0) === 4 ? 'meets' : 'breaks'}</b> the $400 budget. It is this case’s most profitable allowed holding. Qiskit prints it <span class="mono">${M.qiskitLabel(k)}</span>: reverse before decoding.`];
    },
    score: () => {
      const c = trainedAll().circuits[S.circuit], w = c.weight, lam = c.strength, s19 = MODEL.sigma[0][0];
      const v = (1 - w) * 2 * s19 / V_SCALE;
      return [`For the circuit chosen (w = ${fmt(w, 1)}, λ = ${fmt(lam, 2)}), what is the entry of Q for STDY’s two switches, and where do its parts come from?`,
        `The variance’s part: (1 − ${fmt(w, 1)}) × 1 × 2 × ${s19} / ${V_SCALE} = ${fmt(v, 5)}, half of the ${4 * s19}a₀a₁ term over V. The penalty’s: ${fmt(lam, 2)} × 1 × 2 = ${fmt(2 * lam, 2)}. Together <b>${fmt(v + 2 * lam, 4)}</b>${lam >= 1 ? ': the penalty dominates' : ''}. Tap that cell of Fig. 2 to check.`];
    },
    circuit: () => [`How many two-qubit RZZ gates does one layer need, and why does the budget penalty demand every one?`,
      `<b>${(M.QUBITS * (M.QUBITS - 1)) / 2}</b>, one for each pair of the ${M.QUBITS} switches. The penalty λ·(units − 4)² squares a sum of every switch, so every pair of switches gets a coupling, whatever the assets’ covariances.`],
    training: () => [`How many average scores does the grid work out for one circuit before its local search, and why can they be exact here?`,
      `${M.GRID} × ${M.GRID} = <b>${M.GRID * M.GRID}</b>, each the circuit’s average over all ${M.HOLDINGS} holdings, worked out exactly from its state. With 8 qubits that is cheap; with many assets it is not, which is why training is a cost to count.`],
    rules: () => {
      const { rows } = cur(), on = rows.filter((_, i) => ON_BUDGET[i]), n = on.filter((r) => r.feasible).length;
      const by = Object.fromEntries(M.RULES.filter((x) => x !== 'budget').map((x) => [x, on.filter((r) => x in r.broken).length]));
      const most = Object.entries(by).sort((a, b) => b[1] - a[1])[0];
      return [`Of the 31 holdings on the budget, how many does this case allow, and which rule removes the most?`,
        `<b>${n}</b> of 31.${most && most[1] ? ` The ${({ sector: 'sector cap', held: 'cap on assets held', cash: 'cash after fees', risk: 'risk limit' })[most[0]]} removes the most: ${most[1]}.` : ' No rule beyond the budget removes any.'} Each rule is checked on the decoded holding after the run; none is in the circuit but the budget.`];
    },
    comparison: () => {
      const p = 1 - (1 - 1 / M.HOLDINGS) ** M.UNIFORM_DRAWS;
      return [`Uniform guessing draws ${M.UNIFORM_DRAWS.toLocaleString()} holdings of ${M.HOLDINGS}. What is the chance the exact best is among them?`,
        `1 − (1 − 1/${M.HOLDINGS})<sup>${M.UNIFORM_DRAWS}</sup> ≈ <b>${(100 * p).toFixed(p > 0.9999 ? 4 : 1)}%</b>: guessing all but surely finds it, so finding it here establishes nothing. The board compares worst gaps over seeds, and the work each method did.`];
    },
  };
  function fillCheck() {
    const el = $(`check-${part}`), make = WORKED[part];
    if (!el || !make) return;
    const got = make();
    if (!got) { el.innerHTML = ''; el.dataset.html = ''; return; }
    const html = `<p class="label">Check · worked out from this page</p><p>${got[0]}</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the answer</summary><p class="note">${got[1]}</p></details>`;
    if (el.dataset.html === html) return;
    const open = !!(el.querySelector('details') || {}).open;
    el.innerHTML = html; el.dataset.html = html;
    if (open) el.querySelector('details').open = true;
  }

  // The sandbox: one QAOA layer on the notebook's smallest example, STDY's two switches (its 3.2 and 3.3): the
  // one-unit switch a₀ is qubit 0, the two-unit switch a₁ qubit 1, so state k holds k = a₀ + 2a₁ units. Its score at
  // weight w is the page's, w(1 − 5k/M) + (1 − w)·19k²/V, plus the budget penalty λ(k − 4)²: one asset cannot reach four
  // units, so the penalty pulls it toward three, the most it can hold. At w = 0 the score is variance alone and favours
  // none; the penalty's pull shows there. The cost layer turns each state's phase by γ
  // times its score over the scores' span (a global phase aside); the mixer is exp(−iβX) on both qubits.
  const STDY = { mu: MODEL.mu[0], var: MODEL.sigma[0][0] };
  const stdyScore = (k, w, lam) => w * (1 - STDY.mu * k / M_SCALE) + (1 - w) * STDY.var * k * k / V_SCALE + lam * (k - 4) ** 2;
  function stdyLayer(gamma, beta, w, lam, stage) {
    const s = [0, 1, 2, 3].map((k) => stdyScore(k, w, lam)), lo = Math.min(...s), span = Math.max(...s) - lo || 1;
    const amps = [0, 1, 2, 3].map(() => ({ re: 0.5, im: 0 }));
    if (stage !== 'start') amps.forEach((a, k) => { const t = -gamma * (s[k] - lo) / span; a.re = 0.5 * Math.cos(t); a.im = 0.5 * Math.sin(t); });
    if (stage === 'mix') {
      const c = Math.cos(beta), sn = Math.sin(beta);
      for (const bit of [1, 2]) for (let k = 0; k < 4; k++) {
        if (k & bit) continue;
        const a = amps[k], b = amps[k | bit], r0 = a.re, i0 = a.im, r1 = b.re, i1 = b.im;
        a.re = c * r0 + sn * i1; a.im = c * i0 - sn * r1; b.re = c * r1 + sn * i0; b.im = c * i1 - sn * r0;
      }
    }
    return { amps, s };
  }
  const SANDBOX = {
    id: 'sandbox', title: 'One layer, STDY’s two switches',
    intro: `The notebook’s smallest example: STDY’s one-unit switch a₀ and two-unit switch a₁, so a state holds k = a₀ + 2a₁ units, 0 to 3. Each k scores w(1 − 5k/57) + (1 − w)·19k²/2952, plus the budget penalty λ(k − 4)². One asset cannot reach four units, so the penalty pulls toward three. At w = 0 the score is variance alone and, with no penalty, wants none: there the penalty’s pull shows. Start every state equally likely, turn each phase by its score (γ), then let the phases interfere (β).`,
    stages: [{ key: 'start', label: 'Start' }, { key: 'cost', label: '+ cost layer' }, { key: 'mix', label: '+ mixer' }], stage: 'mix',
    sliders: [{ key: 'gamma', label: 'γ', min: 0, max: 3.14, step: 0.01, value: 1.2, title: 'How far the cost layer turns each phase' },
      { key: 'beta', label: 'β', min: -1.57, max: 1.57, step: 0.01, value: -0.5, title: 'How far the mixer turns each qubit' },
      { key: 'w', label: 'w', min: 0, max: 1, step: 0.05, value: 0, title: 'The return weight: 0 cares only about variance, 1 only about profit' },
      { key: 'lam', label: 'λ', min: 0, max: 3, step: 0.01, value: 2, title: 'The budget penalty’s strength: none at 0, the workload’s weak 0.01, its sufficient 2' }],
    state: (v, stage) => stdyLayer(v.gamma, v.beta, v.w, v.lam, stage),
    columns: (st) => {
      const low = st.s.indexOf(Math.min(...st.s));
      return [0, 1, 2, 3].map((k) => ({ index: k, top: `k = ${k}`, sub: `a₀a₁ ${k & 1}${k >> 1}`, sub2: `Qiskit ${k >> 1}${k & 1}`, accent: k === low }));
    },
    says: (v, stage, st) => {
      const pr = st.amps.map((a) => a.re * a.re + a.im * a.im), avg = pr.reduce((t, x, k) => t + x * k, 0), low = st.s.indexOf(Math.min(...st.s));
      return `Lowest score: <b>k = ${low}</b> at w = ${v.w.toFixed(2)}, λ = ${v.lam.toFixed(2)}${low === 3 ? ', the most one asset can hold' : low === 0 ? ': none, the variance wins' : ''}. Average units sampled <b>${avg.toFixed(2)}</b> (1.5 at the start); k = ${low} is likely ${(100 * pr[low]).toFixed(0)}% of the time.<br>`
        + ({ start: 'Every state equally likely: a quarter each, all with the same phase.', cost: 'Each phase has turned by its score, yet every probability is still a quarter: a phase alone changes nothing you can measure.',
          mix: pr[low] > 0.26 ? 'The mixer makes the phases interfere: probability moves toward the lowest score. At w = 0, set λ to 0 and the lowest becomes none: only the penalty wanted units. Even the weak 0.01 pulls to two, because the variance term is small.' : 'At these angles the interference has not favoured the lowest score. Try others, or the best ones.' })[stage];
    },
    best: () => {
      const el = (k) => document.querySelector(`#sandbox [data-slider="${k}"]`), lam = +el('lam').value, w = +el('w').value;
      let best = { p: -1 };
      for (let g = 0; g <= 314; g += 2) for (let b = -157; b <= 157; b += 2) {
        const st = stdyLayer(g / 100, b / 100, w, lam, 'mix'), low = st.s.indexOf(Math.min(...st.s)), pr = st.amps[low].re ** 2 + st.amps[low].im ** 2;
        if (pr > best.p + 1e-12) best = { p: pr, gamma: g / 100, beta: b / 100 };
      }
      return { gamma: best.gamma, beta: best.beta };
    },
    note: 'The notebook’s logical order puts each pair’s lower-value bit first: a₀ then a₁. Qiskit prints a label from the highest qubit down, so its label is the pair reversed: the page’s a₀a₁ = 10 (one unit) is Qiskit’s 01. Reverse before decoding.',
  };
  $('sandbox-open').addEventListener('click', () => openSandbox(SANDBOX));

  // The notebook's closing "Review across the course" (its 3.10) and the course glossary's terms this page uses
  mountReview({
    label: 'Review and glossary',
    intro: '<p>The quantum circuit proposes candidates; classical calculations establish what they mean and whether they are allowed. The comparison keeps every seed, including failures, so its conclusion applies to the complete experiment. A different architecture or financial model needs its own matched reference and cost accounting.</p>',
    review: [
      ['Unit 1 covered settlement, option pricing, credit risk, and prediction. Which is optimization, which are estimation, and which is learning?',
        'Settlement is optimization: choosing among allowed batches. Pricing and credit risk are estimation: calculating a quantity from a supplied model. Prediction is learning: fitting to observed data and judging on data that was held out.'],
      ['In Units 2 and 3, what does the quantum circuit do, and what stays classical?',
        'The QAOA circuit proposes candidate portfolios as measured bitstrings. Classical code builds the score, trains the circuit’s settings, and then evaluates every candidate’s profit, fees, cash, and risk, applies the rules, and makes the final selection. On this page: the Circuit part proposes, the Rules and Compare parts decide.'],
      ['In Unit 3, which rules decide whether a holding is allowed?',
        'The budget (exactly $400 in final holdings), the limit of 0 to 3 units per asset, any sector cap or cap on the number of assets held, cash that stays nonnegative after fees, and a CVaR limit when the case sets one. A candidate that breaks any of them is not allowed, however often it was sampled. The editor (✎ Edit case) holds every one of them.'],
      ['Several methods tie on this small example. Is that evidence of a quantum benefit?',
        'No. A small grid can be covered by several methods, so matching the exact answer need not distinguish them. Further investigation needs a useful difference under matched rules and a capable classical comparison, counting preparation, training, sampling, and evaluation. A tie with extra quantum work supports keeping the simpler classical approach for this example; it does not settle larger cases.'],
    ],
    terms: ['Optimization', 'Expected value', 'Variance and standard deviation', 'Covariance', 'CVaR (conditional value at risk)',
      'Return weight (w)', 'QUBO', 'Penalty (λ)', 'Feasible', 'Dominance and Pareto front', 'QAOA', 'Cost layer and mixer', 'Shot',
      'Archive', 'Exact reference', 'Random (uniform) baseline'],
  });

  function rulesPart() {
    const { rows, rules } = cur(), budget = rows.filter((_, i) => ON_BUDGET[i]);
    const passes = (rule) => budget.filter((r) => !(rule in r.broken)).length;
    const line = (name, n, of, note) => `<span>${name}</span><div class="bar"><i style="width:${(100 * n / of).toFixed(1)}%"></i></div><span class="num">${n} of ${of}${note ? ` · ${note}` : ''}</span>`;
    const list = [line('budget: exactly $400', 31, 256)];
    if (rules.sector_cap < 6) list.push(line(`STDY + GROW ≤ ${rules.sector_cap}`, passes('sector'), 31));
    if (rules.held_cap < 4) list.push(line(`≤ ${rules.held_cap} assets held`, passes('held'), 31));
    if (rules.rebalance) list.push(line('cash after fees ≥ $0', passes('cash'), 31));
    if (rules.limit_risk) list.push(line(`CVaR ≤ ${money(rules.cvar_limit)}`, passes('risk'), 31));
    const allowed = rows.filter((r) => r.feasible).length;
    list.push(`<span><b>every rule</b></span><div class="bar cut"><i style="width:${(100 * allowed / 31).toFixed(1)}%"></i></div><span class="num"><b>${allowed} of 31</b></span>`);
    $('rule-rows').innerHTML = list.join('');
    ledger();
  }
  function ledger() {
    const { rows, rules } = cur(), r0 = results();
    const fallback = r0 && r0.exact.profit_best.length ? M.indexOf(r0.exact.profit_best[0].holding.split('').map(Number)) : M.indexOf(M.START);
    const i = S.pick !== null ? S.pick : fallback, r = rows[i], k = r.counts;
    $('ledger-h').textContent = `Fig. 4 — ${M.holding(k)}’s year${S.pick !== null ? ' (tapped)' : r0 ? ' (the most profitable allowed)' : ' (no trade)'}`;
    const worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[rules.confidence], tailMass = 1 - rules.confidence;
    const losses = r.gross.map((g) => r.fees - g), order = losses.map((_, s) => s).sort((a, b) => losses[b] - losses[a] || a - b);
    let left = tailMass; const take = {};
    for (const s of order) { take[s] = Math.min(rules.probabilities[s], left); left -= take[s]; if (take[s] < 1e-12) delete take[s]; if (left <= 1e-12) break; }
    const top = Math.max(...losses.map(Math.abs), 1);
    $('ledger').innerHTML =
      `<p>${holdingWords(k)}: <b>${money(M.UNIT * r.units)}</b> held + <b>${money(r.cash)}</b> cash + <b>${money(r.fees)}</b> fees = <b>${money(rules.wealth)}</b>, the starting wealth. Expected net profit ${money(r.mean)} − ${money(r.fees)} = <b>${money(r.net_profit)}</b> a year; variance ${fmt(r.variance, 0)} $².</p>` +
      `<p>Worst ${worst} of years, two ways: <b>Gaussian</b> CVaR ${money(r.gaussian_cvar)} (a bell curve from the mean and variance), <b>stress scenarios</b> ${money(r.scenario_cvar)} (the scenarios below, worst first). The case uses the ${rules.risk_model === 'scenario' ? 'scenarios' : 'Gaussian model'}${rules.limit_risk ? `, limit ${money(rules.cvar_limit)}` : ', reported only'}. The score uses neither.</p>` +
      '<div class="rows">' + M.SCENARIO_NAMES.map((name, s) => (s < losses.length ? `<span class="${take[s] ? 'tail-row' : ''}">${name}</span><div class="bar${losses[s] > 0 ? ' cut' : ''}"><i style="width:${(100 * Math.abs(losses[s]) / top).toFixed(1)}%"></i></div><span class="num">${losses[s] > 0 ? 'loss' : 'gain'} ${money(Math.abs(losses[s]))}</span><span class="num">${pct(rules.probabilities[s])}${take[s] ? ` · ${pct(take[s], take[s] < 0.01 ? 1 : 0)} in the tail` : ''}</span>` : '')).join('') + '</div>';
  }

  // The notebook's comparison board: for each method, how many seeds found an allowed holding, and the worst gap of
  // each selector from the exact references. A dash is no allowed holding found, not a gap of zero.
  function comparison() {
    const r = results(), rows = cur().rows;
    $('seed').innerHTML = M.SEEDS.map((s) => `<button class="btn small" data-seed="${s}" aria-pressed="${s === S.seed}" title="Show the classical methods’ run at seed ${s}">${s}</button>`).join('');
    if (!r) {
      const ex = { score: M.select(rows), profit: M.select(rows, 'net_profit', true) };
      $('exact').innerHTML = exactCells(ex.score.map((x) => ({ holding: M.holding(x.counts), score: x.score, net_profit: x.net_profit })),
        ex.profit.map((x) => ({ holding: M.holding(x.counts), net_profit: x.net_profit, cvar: x.cvar })), rows);
      $('board').innerHTML = '<p class="note">Run it to compare the methods.</p>'; $('board-note').textContent = '';
      scaleRows(); $('conclusion').textContent = ''; audit(null); return;
    }
    $('exact').innerHTML = exactCells(r.exact.score_best, r.exact.profit_best, rows);
    const gap = (v, money_) => (v === null || v === undefined ? '—' : Math.abs(v) < 1e-9 ? '0' : `<span class="miss">${money_ ? money(v) : fmt(v, 4)}</span>`);
    const body = METHODS.map((name, f) => {
      const runs = methodRuns(name), found = runs.filter((m) => m.found).length;
      const worst = (key) => (runs.some((m) => m[key] === null) ? null : Math.max(...runs.map((m) => m[key])));
      const shots = runs.reduce((a, m) => a + (m.proposals || 0), 0), ok = runs.every((m) => m.feasible_proposals !== null)
        ? runs.reduce((a, m) => a + m.feasible_proposals, 0) : null;
      const distinct = runs.map((m) => m.distinct);
      return `<tr class="${f === S.frame ? 'now' : ''}"><td>${name}</td><td>${found}/${runs.length}</td><td>${gap(worst('score_gap'))}</td><td>${gap(worst('profit_gap'), true)}</td><td>${ok === null ? '—' : pct(ok / shots)}</td><td>${Math.min(...distinct) === Math.max(...distinct) ? distinct[0] : `${Math.min(...distinct)}–${Math.max(...distinct)}`}/256</td></tr>`;
    }).join('');
    $('board').innerHTML = `<table><thead><tr><th>method</th><th>found</th><th>score gap</th><th>profit gap</th><th>allowed</th><th>visited</th></tr></thead><tbody>${body}</tbody></table>`;
    const q = methodRuns('QAOA sufficient')[0].work, pool = methodRuns('Local grid 237')[0].work;
    const regraded = !sameCase(S.run.case, S.case);
    $('board-note').innerHTML = `Found: runs (seeds 11, 29, 47; QAOA is one run a penalty) with an allowed holding. Gaps: the best found against the exact best, worst over the runs; a dash means nothing allowed was found. Allowed: the share of proposals every rule allows${regraded ? ' (not known for QAOA once the rules change: no counts come back)' : ''}. The work is of different kinds: each QAOA pool took ${q.simulations.toLocaleString()} exact simulations of its circuits in training (on a classical computer) and ${S.run.shots * 3} shots; Local 80, 80 evaluations of a holding; Local grid 237, ${pool.evaluations} (its three searches’, then each holding again at w = 0.5); Uniform 3072, 3072 draws.` +
      (regraded ? ' <b>Graded again</b> under the rules you set, from the same proposals.' : '');
    scaleRows();
    const sufficient = methodRuns('QAOA sufficient')[0], uni = methodRuns('Uniform 3072');
    const all = r.methods.every((m) => m.score_gap === 0 && m.profit_gap === 0);
    $('conclusion').innerHTML = `Under <b>${S.preset ? S.name : 'your own case'}</b>, QAOA at the sufficient penalty ${sufficient.found ? `found an allowed holding, with a score gap of ${fmt(sufficient.score_gap ?? 0, 4)} and a profit gap of ${money(sufficient.profit_gap ?? 0)}` : 'found no allowed holding'}. ${all ? 'Every method reached both exact references.' : 'Not every method reached both exact references.'} Random draws visited ${Math.min(...uni.map((m) => m.distinct))} or more of the 256 holdings, so on a problem this small reaching the best shows no quantum advantage, nor anything about future returns.`;
    audit(r);
  }
  // "Audit this run" (the course's section 1.7): the seven evidence questions, answered for the case and the run on show
  function audit(r) {
    const c = S.case, rows = cur().rows, allowed = rows.filter((x) => x.feasible).length;
    const worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[c.confidence], shots = (S.run && S.run.shots) || S.shots;
    const rules = [`exactly $400 invested${c.rebalance ? `, from one unit of each and $25 cash, with fees of ${fmt(100 * c.fee_rate, 1)}% and ${money(c.fixed_fee)} a trade` : ', from cash, with no fees'}`,
      c.sector_cap < 6 ? `STDY + GROW at most ${c.sector_cap}` : '', c.held_cap < 4 ? `at most ${c.held_cap} assets held` : '',
      c.limit_risk ? `CVaR at most ${money(c.cvar_limit)}` : ''].filter(Boolean).join('; ');
    let metric = 'For each method, whether it found an allowed holding, and its gaps to the exact lowest score and the most net profit.';
    let work = `Training each QAOA circuit by exact simulation on a classical computer, ${6 * shots} shots in all, two local searches, 3072 random draws, and the classical check of every holding proposed; on hardware, the queue too.`;
    if (r) {
      const q = methodRuns('QAOA sufficient'), all = r.methods.every((m) => m.score_gap === 0 && m.profit_gap === 0);
      metric = `QAOA at the sufficient penalty ${q[0].found ? `found an allowed holding: score gap ${fmt(q[0].score_gap ?? 0, 4)}, profit gap ${money(q[0].profit_gap ?? 0)}` : 'found no allowed holding'}. ${all ? 'Every method reached both exact references.' : 'Not every method reached both exact references.'}`;
      work = `${q[0].work.simulations.toLocaleString()} exact simulations of its circuits to train each QAOA pool (on a classical computer), ${6 * S.run.shots} shots, ${methodRuns('Local grid 237')[0].work.evaluations} evaluations for Local grid 237 and 80 for Local 80, 3072 random draws, and the classical check of every holding proposed${S.run.kind === 'hardware' ? ', and the queue' : ''}.`;
    }
    fillAudit($('audit'), { task: 'optimization', S, done, answers: [
      `Four fictional assets, 0 to 3 units of $100 each: 256 holdings, ${allowed} of them allowed under ${S.preset ? S.name : 'your own case'}. Small enough to check every holding.`,
      `A ${c.risk_model === 'scenario' ? 'stress-scenario' : 'Gaussian'} model of a year, its worst ${worst} averaged for CVaR; the rules: ${rules}. The return weights (0, 0.5, 1) and the two penalty strengths are fixed, not tuned.`,
      'The exact references, from checking all 256 holdings: the lowest score at w = 0.5 and the most net profit allowed. Against them, two local searches and 3072 random draws, each at seeds 11, 29 and 47.',
      metric, work,
      'One run of one case: QAOA once a penalty, the classical methods at three seeds. The model’s means and risks are assumptions, not forecasts; and with only 256 holdings, random draws cover nearly all of them, so it says nothing about larger cases (Fig. 6).'] });
  }
  function exactCells(score, profit, rows) {
    const cell = (label, value, hint) => `<div><span class="label">${label}</span><b>${value}</b><small>${hint}</small></div>`;
    const allowed = rows.filter((x) => x.feasible).length;
    if (!score.length) return cell('Exact references', 'none', 'no holding passes every rule') + cell('Allowed', '0 of 256', 'every holding breaks a rule');
    return cell('Lowest score', score.map((x) => x.holding).join(', '), `score ${fmt(score[0].score, 4)}, ${money(score[0].net_profit)} a year`) +
      cell('Most net profit', profit.map((x) => x.holding).join(', '), `${money(profit[0].net_profit)} a year, CVaR ${money(profit[0].cvar)}`) +
      cell('Allowed', `${allowed} of 256`, 'by every rule of the case') + cell('Checked', '256 holdings', 'the answer key: it grades, never guides');
  }
  // The notebook's scaling table: with the same rules and more assets, the chance that 3072 random draws include one
  // given holding (the best, say) falls fast: what covers 256 holdings covers almost nothing of 4^10.
  function scaleRows() {
    $('scale-rows').innerHTML = '<span class="label">assets</span><span class="label">holdings</span><span class="label">3072 draws hit a given one</span><span></span>' +
      [4, 6, 8, 10, 12].map((n) => {
        const N = 4 ** n, p = -Math.expm1(3072 * Math.log1p(-1 / N));
        return `<span>${n} (${2 * n} qubits)</span><span class="num">${N.toLocaleString()}</span><div class="bar"><i style="width:${(100 * p).toFixed(1)}%"></i></div><span class="num">${pct(p, p < 0.1 ? 1 : 0)}</span>`;
      }).join('');
  }
  $('seed').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-seed]'); if (!b) return;
    S.seed = +b.dataset.seed; draw(); panelsLive();
  });

  // ------------------------------------------------------------------------------------------ the backend tab
  function backend() {
    const r = S.run, hw = r && r.kind === 'hardware', live = r && r.source === 'live', v = (r && r.view) || {};
    const failed = !r && S.failure;
    const machine = hw ? v.backend || r.machine || 'IBM Quantum hardware' : null;
    const name = failed ? (S.failure.kind === 'hardware' ? `${S.failure.machine || 'IBM Quantum hardware'} · IBM Quantum` : 'Qiskit simulator')
      : !r ? 'Nothing run yet' : hw ? `${machine} · IBM Quantum` : r.source === 'computed' ? 'Computed in your browser' : 'Qiskit simulator (Aer)';
    const next = S.owner && !$('hardware').hidden
      ? [['Next hardware run', S.machine === LEAST_BUSY ? `The least busy machine${machineName() ? `, now ${machineName()}` : ''}` : S.machine]] : [];
    const ahead = live && v.ahead ? ` · ${v.ahead} ahead` : '';
    const phase = failed ? 'Did not finish' : !r ? '—' : r.phase === 'queued' ? (hw ? 'Waiting for the QPU' : 'Queued' + ahead) : r.phase === 'running' ? 'Running' : 'Completed';
    const extra = live && hw ? [['IBM Quantum job', (v.jobs || []).slice(-1)[0] || '—'],
      ...(v.qpu_seconds != null ? [['QPU time charged', `${Math.round(v.qpu_seconds)} s`]] : [])] : [];
    const shots = r ? r.shots : S.shots;
    $('target').innerHTML = [
      ['Backend', name], ['Status', phase], ...extra,
      ['Execution', hw ? 'Classical training, one Sampler job, classical rivals' : 'Classical training, sampling, classical rivals'],
      ['Circuits', '6 × 8 qubits · 1 layer · 28 couplings'],
      ...next,
    ].map(([k, val]) => `<div><span class="label">${k}</span><b>${val}</b></div>`).join('') +
      `<div><label class="label" for="shots">Shots: 6 × ${shots} = ${6 * shots}</label><select id="shots" title="Shots for each of the six circuits: more shots, a fuller sample and a longer job"${S.run && S.run.phase !== 'done' ? ' disabled' : ''}>${SHOTS.map((n) => `<option value="${n}"${n === S.shots ? ' selected' : ''}>${n} a circuit</option>`).join('')}</select></div>`;

    const trainDone = r && r.phase !== 'queued', jobDone = r && r.phase === 'done';
    const boxes = CIRCUITS.map(() => `<i class="${jobDone ? 'done' : r && r.phase === 'running' ? 'now' : ''}"></i>`).join('');
    $('lane-h').textContent = hw ? `Fig. 7 — One job on ${machine}: six circuits` : 'Fig. 7 — Execution: six circuits';
    $('lanes').innerHTML =
      `<div class="lane"><span>train</span><div class="track"><i class="sample${trainDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>sample</span><div class="track">${boxes}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : `${6 * shots} shots`}</span></div>` +
      `<div class="lane"><span>rivals</span><div class="track"><i class="sample${jobDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>`;
    $('lane-note').textContent = failed ? S.failure.msg
      : !r ? 'The angles are trained on a classical computer; one job samples the six trained circuits; then the local searches and random guessing run classically, and everything is graded.'
        : live && hw ? 'The six circuits go to IBM Quantum in one job. A run takes a few minutes, most of it in the queue.'
          : live ? (jobDone ? `Run just now on a Qiskit simulator${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.` : 'Sent to a Qiskit simulator.')
            : hw ? 'On hardware the six circuits go in one job, and the run takes a few minutes, most of it in the queue; this replay uses the simulator’s numbers.'
              : r.source === 'computed' ? 'This case has no recorded run, so the page ran it here: the same training and circuits, simulated exactly, with the samples drawn in your browser.'
                : `Recorded run of the real workload with Qiskit${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.`;
    noise();
    const b = API.live ? S.budget : { runs: S.hwRuns, per_day_runs: 6, seconds: S.hwSeconds, per_day_seconds: 1800 };
    const share = (a, z) => (a != null && z ? Math.min(100, (a / z) * 100) : 0);
    $('budget').innerHTML = S.owner && (!API.server || API.hardware)
      ? `<div class="figline" style="margin-top:14px"><span class="label">Today’s hardware budget</span><span class="label">${API.live ? 'UTC day' : 'example figures'}</span></div>
         <div class="meter rows"><span>runs</span><div class="bar"><i style="width:${share(b && b.runs, b && b.per_day_runs)}%"></i></div><span class="num">${b ? `${b.runs} of ${b.per_day_runs}` : '—'}</span>
         <span>QPU time</span><div class="bar"><i style="width:${share(b && b.seconds, b && b.per_day_seconds)}%"></i></div><span class="num">${b ? `${Math.round(b.seconds)} of ${b.per_day_seconds} s` : '—'}</span></div>`
      : '';
  }

  // Noise, on the budget: for each circuit, the share of its samples that invest exactly $400, against the trained
  // circuit's own share before noise and the share of random bitstrings (31 in 256). Noise pulls toward chance.
  function noise() {
    const s = $('noise');
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 36, r: 8, t: 10, b: 34 };
    const o = done() ? S.run.outputs : null;
    if (!o) {
      s.innerHTML = `<text x="${w / 2}" y="${h / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Run it to compare</text>`;
      $('noise-key').textContent = ''; $('noise-note').textContent = ''; return;
    }
    const pc = o.per_circuit, top = Math.max(0.4, ...pc.map((p) => Math.max(p.budget_share, p.budget_ideal))) * 1.1;
    const span = (w - pad.l - pad.r) / pc.length, Y = (v) => h - pad.b - (v / top) * (h - pad.t - pad.b);
    $('noise-key').innerHTML = '<span style="color:var(--accent)">■</span> sampled · — no noise · ┄ chance';
    let out = '';
    for (const v of [0, 0.1, 0.2, 0.3, 0.4].filter((x) => x <= top)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 5}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${pct(v)}</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(31 / 256)}" y2="${Y(31 / 256)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    pc.forEach((p, i) => {
      const x = pad.l + i * span + span * 0.2, bw = span * 0.6;
      out += `<rect x="${x}" y="${Y(p.budget_share)}" width="${bw}" height="${Y(0) - Y(p.budget_share)}" fill="var(--accent)" opacity="0.85"/>`;
      out += `<line x1="${x - 3}" x2="${x + bw + 3}" y1="${Y(p.budget_ideal)}" y2="${Y(p.budget_ideal)}" stroke="var(--ink)" stroke-width="2"/>`;
      out += `<text x="${x + bw / 2}" y="${h - pad.b + 13}" font-size="9" text-anchor="middle" fill="var(--muted)">w ${fmt(p.weight, 1)}</text>`;
    });
    out += `<text x="${pad.l + span * 1.5}" y="${h - 4}" font-size="9" text-anchor="middle" fill="var(--muted)">weak λ</text><text x="${pad.l + span * 4.5}" y="${h - 4}" font-size="9" text-anchor="middle" fill="var(--muted)">sufficient λ</text>`;
    s.innerHTML = out;
    const hwLive = S.run.kind === 'hardware' && S.run.source === 'live';
    $('noise-note').textContent = `${hwLive ? 'On the hardware' : 'Here'}, ${pct(o.budget_share)} of the sufficient penalty’s samples met the budget, against 12% by chance; the samples’ average score came ${fmt(o.beats_guessing, 2)} of the way from a random bitstring’s to the lowest (0 random, 1 best). ` +
      (hwLive ? 'Noise pulls both toward chance.' : 'On hardware, noise pulls both toward chance.');
  }

  // ------------------------------------------------------------------------------------------ sizes and start
  const sizer = new ResizeObserver(() => { box = { w: fig.clientWidth, h: fig.clientHeight }; draw(); });
  sizer.observe(fig);
  const panesizer = new ResizeObserver(() => panelsLive());
  panesizer.observe($('algorithm')); panesizer.observe($('backend'));

  function boot(data) {
    RECORDED = data;
    $('preset').innerHTML = RECORDED.map((r) => `<option value="${r.key}">${r.name}</option>`).join('') + '<option value="custom" disabled>Your own case</option>';
    const look = store.get('look');
    if (look) { document.documentElement.dataset.look = look; $('look').value = look; }
    showTab(store.get('tab') === 'backend' ? 'backend' : 'algorithm', false);
    showPart(store.get('part') || 'holdings');
    loadPreset('base');
    syncMachines(); loadMachines();
    if (S.shots === RECORDED[0].shots) start('simulator', true);     // the opening run is a recorded one
    resume();                              // unless the presenter has a hardware run going
  }
  async function session() {
    try {
      const r = await fetch('api/session', { credentials: 'same-origin' });
      const s = r.ok ? await r.json() : null;
      if (!s || typeof s.live !== 'boolean') return;
      Object.assign(API, s, { server: true });
      S.owner = !!API.presenter; $('signin-note').hidden = true;
      $('proto').hidden = API.live;
      refreshBudget();
    } catch { /* no server: the recorded runs */ }
  }
  Promise.all([session(), fetch('data/recorded.json').then((r) => r.json())])
    .then(([, data]) => boot(data))
    .catch(() => { $('hint').textContent = 'The recorded runs did not load.'; });
}
