import * as M from './model.js';
import { mountReview } from './review.js';
import { fillAudit } from './audit.js';

{
  const $ = (id) => document.getElementById(id);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const store = {
    get(k) { try { return localStorage.getItem('portfolio-selection-demo.' + k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem('portfolio-selection-demo.' + k, v); } catch { /* private mode */ } },
  };

  // The page's own server, when it has one: it runs menus on the service, and lets the presenter use hardware.
  // Without it (a static copy of the page) the page replays the recorded runs, and computes a changed menu here.
  // server: the page's server answered. live: it can run menus (it has the service's key). A page with a server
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
  const SPARE = ['NOVA', 'PEAK', 'CORE', 'WAVE', 'GRID', 'LINK', 'PORT', 'DUNE', 'OAKS', 'RAIL'];
  const W = M.weights();
  const LAST = W.length;                 // frame LAST is the choice; frames 0 .. LAST - 1 are the preferences
  let RECORDED = [];
  const stored = (k, ok, fallback) => { const t = store.get(k), v = Number(t); return t !== null && t !== '' && ok(v) ? v : fallback; };
  const S = {
    names: [], menu: [], preset: 'ten',
    undo: [], editing: false, sel: -1, before: null,
    conf: stored('conf', (v) => v in M.KAPPA, 0.95),
    limit: stored('limit', (v) => v >= 0 && v <= 100, 10),
    shots: stored('shots', (v) => [16, 32, 64, 128].includes(v), 16),
    run: null,                 // { kind, source, outputs, phase, view, token, machine, key }
    frame: -1, playing: false, timer: 0,
    weight: 4,                 // the preference the Algorithm tab shows
    pick: null,                // the portfolio tapped in Fig. 1 (an index), shown in its card and in Fig. 6
    pair: [],                  // up to two assets tapped in the Model part's table
    owner: store.get('owner') === '1',
    hwRuns: 1, hwSeconds: 12,  // prototype: today's use of the template's budget
    budget: null, failure: null,
    machine: store.get('machine') || LEAST_BUSY, machines: null, machinesAt: 0,
  };
  const STEP_MS = 420, HW_QUEUE_MS = 2600;
  let part = 'model';                 // the Algorithm part on show: Fig. 1 draws the weight's line while it is Score

  // ------------------------------------------------------------------------------------------ the model, cached
  let MC = null;
  function cur() {
    const key = JSON.stringify(S.menu);
    if (!MC || MC.key !== key) MC = { key, m: M.model(S.menu), trained: [], front: null, guess: new Map(), dist: [] };
    return MC;
  }
  function trained(wi) { const c = cur(); if (!c.trained[wi]) c.trained[wi] = M.trainWeight(c.m, W[wi]); return c.trained[wi]; }
  function exactFront() { const c = cur(); if (!c.front) c.front = new Set(M.exactFront(c.m)); return c.front; }
  function lowest(w) {                   // the portfolio of lowest score at a weight (ties: less variance)
    const m = cur().m, s = M.scores(m, w);
    let win = 0;
    for (let k = 0; k < s.length; k++) if (s[k] < s[win] - 1e-12 || (Math.abs(s[k] - s[win]) <= 1e-12 && m.variance[k] < m.variance[win])) win = k;
    return { win, score: s[win] };
  }
  function supported() {                 // the portfolios that are the lowest score at some weight (on the front)
    const c = cur();
    if (!c.supported) {
      c.supported = new Set();
      for (let i = 0; i <= 400; i++) c.supported.add(lowest(i / 400).win);
    }
    return c.supported;
  }
  // the slopes the run used at a weight, or the ones training gives here
  function slopesAt(wi) {
    const pw = S.run && S.run.outputs && S.run.outputs.per_weight;
    return pw ? pw[wi].slopes : trained(wi).slopes;
  }
  function distAt(wi) {                  // the trained circuit's exact distribution, and its score's spread
    const c = cur(), key = JSON.stringify(slopesAt(wi));
    if (!c.dist[wi] || c.dist[wi].key !== key) {
      const s = M.scores(c.m, W[wi]), p = M.probabilities(s, M.ising(c.m, W[wi]).kappa, slopesAt(wi));
      let e = 0, e2 = 0;
      for (let k = 0; k < s.length; k++) { e += p[k] * s[k]; e2 += p[k] * s[k] * s[k]; }
      c.dist[wi] = { key, p, s, mean: e, sd: Math.sqrt(Math.max(0, e2 - e * e)) };
    }
    return c.dist[wi];
  }

  function snapshot() { return { names: S.names.slice(), menu: S.menu.map((r) => r.slice()), preset: S.preset }; }
  function remember() { S.undo.push(snapshot()); if (S.undo.length > 40) S.undo.shift(); }
  function edited() { S.preset = null; S.pick = null; S.pair = []; closePick(); clearRun(); syncTools(); draw(); panels(); }

  function loadPreset(key) {
    const p = RECORDED.find((r) => r.key === key);
    S.names = p.names.slice(); S.menu = p.menu.map((r) => r.slice()); S.preset = key;
    S.sel = -1; S.pick = null; S.pair = []; closePop(); closePick(); clearRun(); syncTools(); draw(); panels();
  }
  function matchRecorded() {
    const mine = JSON.stringify(S.menu);
    return RECORDED.find((r) => JSON.stringify(r.menu) === mine && r.shots === S.shots);
  }

  // ------------------------------------------------------------------------------------------ the run
  const done = () => S.run && S.run.phase === 'done';
  function archive() {                  // [{ k, first, weights }] of the run's proposals
    if (!done()) return [];
    if (!S.run.found) S.run.found = S.run.outputs.archive.map((a) => ({ k: M.index(a.bits), first: Math.min(...a.weights), weights: a.weights }));
    return S.run.found;
  }
  function shown() { return archive().filter((a) => a.first <= Math.min(S.frame, LAST - 1)); }
  function choice() {                   // under the rule the page has now: no new run is needed for a new rule
    const c = cur(), idx = archive().map((a) => a.k);
    return { chosen: M.best(c.m, idx, S.conf, S.limit), exact: M.best(c.m, Array.from(c.m.profit.keys()), S.conf, S.limit) };
  }

  function clearRun() {
    if (S.run && S.run.timer) clearTimeout(S.run.timer);
    clearTimeout(S.timer); S.run = null; S.frame = -1; S.playing = false;
  }

  function start(kind, replay = false) {
    if (API.live && !replay) { liveStart(kind); return; }
    const rec = matchRecorded();
    clearRun(); S.editing = false; S.sel = -1; closePop(); S.failure = null;
    const run = { kind, source: rec ? 'recorded' : 'computed', outputs: null, phase: 'queued', key: cur().key, shots: S.shots };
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
      run.timer = setTimeout(() => {                    // computing a menu takes a moment: let the page show it first
        if (S.run !== run) return;
        run.outputs = rec ? rec.ideal : M.computeRun(S.menu, S.shots, S.conf, S.limit).outputs;
        run.seconds = rec ? rec.ideal.seconds : null;
        run.timer = setTimeout(finish, kind === 'hardware' ? 1500 : 300);
      }, 60);
    }, kind === 'hardware' ? HW_QUEUE_MS : 300);
  }

  // ------------------------------------------------------------------------------------------ a live run
  // Posted to the page's server, then followed: the outputs arrive together when the run has finished (one job).
  function inputs() {
    return { assets: S.menu.length, menu: S.menu.map((r) => r.slice()), shots: S.shots, confidence: S.conf, cvar_limit: S.limit };
  }
  async function liveStart(kind) {
    clearRun(); S.editing = false; S.sel = -1; S.failure = null; closePop();
    const run = { kind, source: 'live', outputs: null, phase: 'queued', view: {}, key: cur().key, shots: S.shots };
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
    if (view.status === 'completed' && view.outputs && Array.isArray(view.outputs.archive)) {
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
  // A hardware run that is going (started from another page, or before a reload): follow it, with its menu.
  function resume() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', 'hardware-runs/current').then((found) => {
      const g = found && found.inputs;
      if (!g || !Array.isArray(g.menu) || (S.run && S.run.source === 'live' && S.run.phase !== 'done')) return;
      S.editing = false; S.menu = g.menu.map((r) => r.slice());
      const rec = RECORDED.find((r) => JSON.stringify(r.menu) === JSON.stringify(S.menu));
      S.preset = rec ? rec.key : null;
      S.names = rec ? rec.names.slice() : S.menu.map((_, i) => SPARE[i]);
      if (g.confidence in M.KAPPA) S.conf = g.confidence;
      if (typeof g.cvar_limit === 'number') S.limit = g.cvar_limit;
      if ([16, 32, 64, 128].includes(g.shots)) S.shots = g.shots;
      clearRun(); S.failure = null;
      const run = { kind: 'hardware', source: 'live', outputs: null, phase: 'queued', key: cur().key, shots: S.shots,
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
  // Frame k shows the proposals of the preferences up to k; the last frame is the choice, graded.
  function play(fromStart) {
    if (!done()) return;
    clearTimeout(S.timer);
    if (fromStart || S.frame >= LAST) S.frame = reduced ? LAST : 0;
    S.playing = S.frame < LAST;
    const tick = () => {
      draw(); panelsLive(); syncScrub();
      if (!S.playing) return;
      if (S.frame >= LAST) { S.playing = false; syncScrub(); return; }
      S.timer = setTimeout(() => { S.frame += 1; if (S.frame < LAST) S.weight = S.frame; tick(); }, STEP_MS);
    };
    if (S.frame < LAST) S.weight = S.frame;
    tick();
  }

  // ------------------------------------------------------------------------------------------ the plane
  const svg = $('plane');
  const fig = $('plane-fig');
  let box = { w: 600, h: 420 };
  const PAD = { l: 50, r: 16, t: 14, b: 36 };
  const tint = (wi) => `color-mix(in srgb, var(--accent) ${Math.round(25 + 75 * W[wi])}%, var(--muted))`;
  const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v - Math.round(v)) < 1e-9 ? Math.abs(Math.round(v)) : Math.abs(v).toFixed(2)}`;
  const fmt = (v, d = 2) => (Number.isInteger(v) ? String(v) : v.toFixed(d)).replace('-', '−');   // a true minus

  function axes(xmax, ymax, w = box.w, h = box.h, pad = PAD) {
    const X = (v) => pad.l + (v / xmax) * (w - pad.l - pad.r), Y = (v) => h - pad.b - (v / ymax) * (h - pad.t - pad.b);
    return { X, Y };
  }
  function ticks(max) {
    const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((s) => s >= raw);
    const out = []; for (let v = 0; v <= max + 1e-9; v += step) out.push(v);
    return out;
  }
  function frame(xmax, ymax, X, Y, w, h, pad, xl, yl) {
    let out = '';
    for (const v of ticks(xmax)) out += `<line x1="${X(v)}" x2="${X(v)}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--grid)"/><text x="${X(v)}" y="${h - pad.b + 14}" font-size="10" text-anchor="middle" fill="var(--muted)">${v}</text>`;
    for (const v of ticks(ymax)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 6}" y="${Y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${v}</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}" stroke="var(--ink)"/><line x1="${pad.l}" x2="${pad.l}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
    out += `<text x="${(pad.l + w - pad.r) / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="var(--muted)">${xl}</text>`;
    out += `<text x="12" y="${(pad.t + h - pad.b) / 2}" font-size="10" text-anchor="middle" fill="var(--muted)" transform="rotate(-90 12 ${(pad.t + h - pad.b) / 2})">${yl}</text>`;
    return out;
  }
  function frontLine(ks, m, X, Y) {     // the guide through the non-dominated ones, by risk
    if (!ks.length) return '';
    const keep = M.nondominated(ks.map((k) => m.profit[k]), ks.map((k) => m.variance[k]));
    const pts = ks.filter((_, i) => keep[i]).sort((a, b) => m.variance[a] - m.variance[b] || m.profit[a] - m.profit[b]);
    return `<polyline points="${pts.map((k) => `${X(Math.sqrt(m.variance[k])).toFixed(1)},${Y(m.profit[k]).toFixed(1)}`).join(' ')}" fill="none" stroke="var(--trace)" stroke-width="2" stroke-linejoin="round"/>`;
  }

  function draw() {
    if (box.w < 80 || box.h < 80) return;            // hidden (another view on a phone): drawn when shown
    if (S.editing) { drawEditor(); return; }
    const c = cur(), m = c.m, w = box.w, h = box.h;
    let xmax = 0; for (const v of m.variance) xmax = Math.max(xmax, Math.sqrt(v));
    xmax = Math.max(1, xmax * 1.06); const ymax = Math.max(1, m.total * 1.06);
    const { X, Y } = axes(xmax, ymax);
    let out = '<defs><clipPath id="plot"><rect x="' + PAD.l + '" y="' + PAD.t + '" width="' + (w - PAD.l - PAD.r) + '" height="' + (h - PAD.t - PAD.b) + '"/></clipPath></defs>';
    out += frame(xmax, ymax, X, Y, w, h, PAD, 'risk: standard deviation of profit ($)', 'expected profit ($)');
    // the rule: CVaR <= limit  <=>  profit >= kappa * sd - limit, a straight line here; the side that fails is shaded
    const k = M.KAPPA[S.conf], lo = -ymax;
    out += `<g clip-path="url(#plot)"><polygon points="${X(0)},${Y(-S.limit)} ${X(xmax)},${Y(k * xmax - S.limit)} ${X(xmax)},${Y(lo)} ${X(0)},${Y(lo)}" fill="var(--cut)" opacity="0.07"/>`;
    out += `<line x1="${X(0)}" y1="${Y(-S.limit)}" x2="${X(xmax)}" y2="${Y(k * xmax - S.limit)}" stroke="var(--cut)" stroke-width="1.5" stroke-dasharray="6 4"/></g>`;
    const sdAtTop = (ymax * 0.92 + S.limit) / k;
    if (sdAtTop < xmax * 0.95) {             // the line's label, on the side of it with room
      const left = X(sdAtTop) > w * 0.55;
      out += `<text x="${X(sdAtTop) + (left ? -6 : 6)}" y="${Y(ymax * 0.92)}" font-size="10" text-anchor="${left ? 'end' : 'start'}" fill="var(--cut)" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">worst ${Math.round(100 - S.conf * 100)}% lose ≤ ${money(S.limit)}</text>`;
    }
    // every portfolio, faintly: the answer key, used only to grade
    let dots = '';
    for (let i = 0; i < m.profit.length; i++) dots += `<circle cx="${X(Math.sqrt(m.variance[i])).toFixed(1)}" cy="${Y(m.profit[i]).toFixed(1)}" r="1.8" fill="var(--uncut)" opacity="0.6"/>`;
    out += `<g>${dots}</g>`;
    const show = shown();
    if (S.frame >= LAST) for (const i of exactFront()) out += `<circle cx="${X(Math.sqrt(m.variance[i]))}" cy="${Y(m.profit[i])}" r="6" fill="none" stroke="var(--ink)" stroke-width="1" stroke-dasharray="2 2"/>`;
    out += frontLine(show.map((a) => a.k), m, X, Y);
    for (const a of show) out += `<circle class="dot" cx="${X(Math.sqrt(m.variance[a.k])).toFixed(1)}" cy="${Y(m.profit[a.k]).toFixed(1)}" r="4.5" style="fill:${tint(a.first)}" stroke="var(--sheet)" stroke-width="1"/>`;
    if (part === 'score') out += equalScore(m, X, Y, xmax, ymax);
    if (S.pick !== null) out += pickMarks(m, X, Y, xmax, ymax);
    if (S.frame >= LAST) {
      const { chosen, exact } = choice();
      const mark = (i, label, strong) => {
        const x = X(Math.sqrt(m.variance[i])), y = Y(m.profit[i]);
        return `<circle cx="${x}" cy="${y}" r="${strong ? 9 : 7}" fill="none" stroke="var(--accent)" stroke-width="${strong ? 3 : 1.5}"/>` +
          `<text x="${x + 12}" y="${y + (strong ? -6 : 12)}" font-size="11" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${label}</text>`;
      };
      if (exact !== null && exact !== chosen) out += mark(exact, `best ${money(m.profit[exact])}`, false);
      if (chosen !== null) out += mark(chosen, `chosen ${money(m.profit[chosen])}`, true);
    }
    svg.innerHTML = out;
    plane = { X, Y };
    if (S.pick !== null) card();
    svg.setAttribute('aria-label', describe());
    $('p-meta').textContent = `${S.menu.length} assets · ${m.profit.length.toLocaleString()} portfolios`;
    hintText();
  }

  // ------------------------------------------------------------------------------------------ a weight, as a line
  // With the Score part open, Fig. 1 shows what one weight asks for: its line of equal score, through the portfolio of
  // lowest score. Every portfolio lies on or below it, so the line touches the front there. In this plane (risk across)
  // the line is a parabola: profit = M (1 - s/w) + M (1 - w) sd^2 / (w V). Front portfolios that no weight's line can
  // touch are unsupported: a weighted score never picks them, though sampling can propose them. The supported ones,
  // which some weight's line does touch, are hollow diamonds.
  function equalScore(m, X, Y, xmax, ymax) {
    const w = W[S.weight], { win, score } = lowest(w);
    let out = '<g clip-path="url(#plot)">';
    if (w > 1e-9) {
      const pts = Array.from({ length: 81 }, (_, i) => {
        const sd = (i / 80) * xmax;
        return [sd, m.total * (1 - score / w) + (m.total * (1 - w) * sd * sd) / (w * m.absSum)];
      });
      out += `<polyline points="${pts.map(([sd, pr]) => `${X(sd).toFixed(1)},${Y(pr).toFixed(1)}`).join(' ')}" fill="none" stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="1 4" stroke-linecap="round"/>`;
    } else {
      out += `<line x1="${X(0)}" x2="${X(0)}" y1="${Y(0)}" y2="${Y(ymax)}" stroke="var(--ink)" stroke-width="2" stroke-dasharray="1 4" stroke-linecap="round"/>`;
    }
    out += '</g>';
    for (const k of supported()) {          // the only front portfolios a weighted score can pick
      const x = X(Math.sqrt(m.variance[k])), y = Y(m.profit[k]);
      out += `<path d="M${x} ${y - 7}L${x + 7} ${y}L${x} ${y + 7}L${x - 7} ${y}Z" fill="none" stroke="var(--ink)" stroke-width="1.5"/>`;
    }
    const x = X(Math.sqrt(m.variance[win])), y = Y(m.profit[win]);
    out += `<path d="M${x} ${y - 8}L${x + 8} ${y}L${x} ${y + 8}L${x - 8} ${y}Z" fill="var(--ink)"/>`;
    out += `<text x="${x + 11}" y="${y + 16}" font-size="11" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">lowest score, w = ${w.toFixed(3)}</text>`;
    return out;
  }

  // ------------------------------------------------------------------------------------------ a tapped portfolio
  // Any dot can be tapped: its card says what the portfolio is (a row of switches), what it gives and risks, and
  // whether another portfolio beats it on both profit and risk (the notebook's dominance). Fig. 6 follows it.
  let plane = null;
  function nearest(at) {
    if (!plane) return null;
    const m = cur().m;
    let found = null, best = 14;                      // within 14 px of the tap
    for (let k = 0; k < m.profit.length; k++) {
      const d = Math.hypot(plane.X(Math.sqrt(m.variance[k])) - at[0], plane.Y(m.profit[k]) - at[1]);
      if (d < best) { best = d; found = k; }
    }
    return found;
  }
  function dominators(m, k) {                         // the portfolios with at least its profit and at most its risk
    const out = [];
    for (let j = 0; j < m.profit.length; j++) {
      if (j !== k && m.profit[j] >= m.profit[k] - 1e-9 && m.variance[j] <= m.variance[k] + 1e-9 &&
        (m.profit[j] > m.profit[k] + 1e-9 || m.variance[j] < m.variance[k] - 1e-9)) out.push(j);
    }
    return out;
  }
  function beater(m, k) {                             // the nearest of them on the front, to point at
    const front = exactFront(), d = dominators(m, k).filter((j) => front.has(j));
    if (!d.length || !plane) return null;
    const at = (j) => [plane.X(Math.sqrt(m.variance[j])), plane.Y(m.profit[j])];
    const [x, y] = at(k);
    return d.reduce((a, j) => (Math.hypot(at(j)[0] - x, at(j)[1] - y) < Math.hypot(at(a)[0] - x, at(a)[1] - y) ? j : a));
  }
  function pickMarks(m, X, Y, xmax, ymax) {
    const k = S.pick, x = X(Math.sqrt(m.variance[k])), y = Y(m.profit[k]);
    let out = '';
    const b = beater(m, k);
    if (b !== null) {                                 // everything up and to the left of it would beat it
      out += `<rect x="${X(0)}" y="${Y(ymax)}" width="${x - X(0)}" height="${y - Y(ymax)}" fill="var(--accent)" opacity="0.06"/>`;
      const bx = X(Math.sqrt(m.variance[b])), by = Y(m.profit[b]);
      out += `<line x1="${x}" y1="${y}" x2="${bx}" y2="${by}" stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="4 3"/>`;
      out += `<circle cx="${bx}" cy="${by}" r="9" fill="none" stroke="var(--ink)" stroke-width="2.5"/>`;
      out += `<text x="${bx - 12}" y="${by - 10}" font-size="11" font-weight="600" text-anchor="end" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">beats it</text>`;
    }
    return out + `<circle cx="${x}" cy="${y}" r="9" fill="none" stroke="var(--ink)" stroke-width="2.5"/>` +
      `<text x="${x + 12}" y="${y + 14}" font-size="11" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">tapped</text>`;
  }
  function card() {
    const m = cur().m, k = S.pick, bits = M.bits(k, S.menu.length), c = M.cvar(m, k, S.conf);
    const worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[S.conf], passes = c <= S.limit + 1e-10;
    const b = beater(m, k), proposed = archive().some((a) => a.k === k);
    const chosen = done() && choice().chosen === k;
    const beat = b === null ? 'On the front: no portfolio beats it on both profit and risk.'
      : `Beaten on both by <b>${holdings(b)}</b> (ringed in Fig. 1): ${money(m.profit[b] - m.profit[k])} more profit, ${money(Math.sqrt(m.variance[k]) - Math.sqrt(m.variance[b]))} less risk. Anything in the shaded corner would beat it.`;
    // below the figure, in place of the hint, so it covers none of the portfolios it speaks of
    $('pick').innerHTML = `<button class="btn icon" data-act="close" aria-label="Close">×</button>` +
      `<p><b class="mono">${bits}</b> <span class="muted">(one switch per asset, in order; 1 buys a lot)</span>: <b>${holdings(k)}</b>.` +
      `${chosen ? ' The choice.' : proposed ? ' Proposed by the search.' : ''}</p>` +
      `<p>Profit ${money(m.profit[k])} a year, risk ${money(Math.sqrt(m.variance[k]))}; its worst ${worst} of years lose ${money(c)} on average: <b>${passes ? 'passes' : 'fails'}</b> the rule.</p>` +
      `<p>${beat}</p>`;
    $('pick').hidden = false; $('hint').hidden = true;
  }
  function closePick() { $('pick').hidden = true; $('hint').hidden = false; }
  $('pick').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-act="close"]')) { S.pick = null; closePick(); draw(); panelsLive(); }
  });

  function describe() {
    if (!done() || S.frame < 0) return `Every portfolio of ${S.menu.length} assets, by risk and expected profit`;
    if (S.frame < LAST) return `${shown().length} portfolios proposed by the first ${S.frame + 1} preferences`;
    const { chosen } = choice();
    return chosen === null ? 'No proposed portfolio passes the rule' : `Chosen: ${holdings(chosen)}, expected profit ${money(cur().m.profit[chosen])}`;
  }
  function holdings(k) {
    const n = S.menu.length, names = S.names.filter((_, i) => (k >> i) & 1);
    return names.length ? names.join(', ') : 'cash only';
  }

  // ------------------------------------------------------------------------------------------ editing the menu
  // Each asset is a disc on the plane of the two shared factors: across, how it moves with the economy; up, with
  // rates. Its size is its own risk. Drag to move it; tap it for its profit and own risk; tap space to add one.
  const ED = { l: 30, r: 14, t: 52, b: 26 };
  const FMAX = 10;
  const radius = (own) => 9 + own * 1.5;
  function editorAxes() {
    const X = (v) => ED.l + ((v + FMAX) / (2 * FMAX)) * (box.w - ED.l - ED.r);
    const Y = (v) => box.h - ED.b - ((v + FMAX) / (2 * FMAX)) * (box.h - ED.t - ED.b);
    const inv = ([x, y]) => [((x - ED.l) / (box.w - ED.l - ED.r)) * 2 * FMAX - FMAX, ((box.h - ED.b - y) / (box.h - ED.t - ED.b)) * 2 * FMAX - FMAX];
    return { X, Y, inv };
  }
  function drawEditor() {
    const { X, Y } = editorAxes();
    let out = `<line x1="${X(-FMAX)}" x2="${X(FMAX)}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    out += `<line x1="${X(0)}" x2="${X(0)}" y1="${Y(-FMAX)}" y2="${Y(FMAX)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    const label = (x, y, anchor, text) => `<text x="${x}" y="${y}" font-size="10" text-anchor="${anchor}" fill="var(--muted)" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">${text}</text>`;
    out += label(X(FMAX), Y(0) - 6, 'end', 'rises with the economy →');
    out += label(X(-FMAX), Y(0) - 6, 'start', '← falls with the economy');
    out += label(X(0) + 6, Y(FMAX) + 10, 'start', '↑ rises with interest rates');
    out += label(X(0) + 6, Y(-FMAX) - 4, 'start', '↓ falls with interest rates');
    // The asset tapped: a line to each other asset, as thick as the risk the two share through the factors; ink if
    // they move together, the accent if one offsets the other.
    if (S.sel >= 0) {
      const a = S.menu[S.sel], shared = S.menu.map((b) => a[1] * b[1] + a[2] * b[2]);
      const top = Math.max(1, ...shared.map(Math.abs));
      S.menu.forEach((b, j) => {
        if (j === S.sel || Math.abs(shared[j]) < 0.5) return;
        out += `<line x1="${X(a[1])}" y1="${Y(a[2])}" x2="${X(b[1])}" y2="${Y(b[2])}" stroke="${shared[j] < 0 ? 'var(--accent)' : 'var(--ink)'}" stroke-width="${(1 + 5 * Math.abs(shared[j]) / top).toFixed(1)}" opacity="0.45"${shared[j] < 0 ? ' stroke-dasharray="6 4"' : ''}/>`;
      });
    }
    S.menu.forEach((r, i) => {
      const x = X(r[1]), y = Y(r[2]), R = radius(r[3]), sel = i === S.sel;
      out += `<g class="asset" data-asset="${i}"><circle cx="${x}" cy="${y}" r="${R}" fill="var(--sheet)" stroke="${sel ? 'var(--accent)' : 'var(--ink)'}" stroke-width="${sel ? 3 : 1.5}"/>` +
        `<text x="${x}" y="${y - R - 4}" font-size="11" font-weight="600" text-anchor="middle" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">${S.names[i]}</text>` +
        `<text x="${x}" y="${y + 4}" font-size="10" text-anchor="middle" fill="var(--muted)">${money(r[0])}</text></g>`;
    });
    svg.innerHTML = out;
    svg.setAttribute('aria-label', `${S.menu.length} assets on the plane of the two shared factors`);
    $('p-meta').textContent = `${S.menu.length} assets · disc size is own risk`;
    hintText();
  }
  function point(ev) { const r = svg.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; }
  const half = (v) => Math.round(v * 2) / 2;
  let press = null;
  svg.addEventListener('pointerdown', (ev) => {
    const el = ev.target.closest('[data-asset]');
    press = { at: point(ev), asset: el ? +el.dataset.asset : -1, moved: false, saved: false };
    if (press.asset >= 0 && S.editing) svg.setPointerCapture(ev.pointerId);
  });
  svg.addEventListener('pointermove', (ev) => {
    if (!press || press.asset < 0 || !S.editing) return;
    const at = point(ev);
    if (!press.moved && Math.hypot(at[0] - press.at[0], at[1] - press.at[1]) < 6) return;
    if (!press.saved) { remember(); press.saved = true; }
    press.moved = true;
    const [e, r] = editorAxes().inv(at), row = S.menu[press.asset];
    row[1] = Math.max(-FMAX, Math.min(FMAX, half(e))); row[2] = Math.max(-FMAX, Math.min(FMAX, half(r)));
    closePop(); drawEditor(); menuRows(); if (visible('cov')) covMap();
  });
  svg.addEventListener('pointerup', (ev) => {
    const p = press; press = null;
    if (!p) return;
    if (p.moved) { edited(); return; }
    if (!S.editing) {                                 // a tap on a portfolio opens its card; a tap elsewhere closes it
      const k = nearest(point(ev));
      S.pick = k === null || k === S.pick ? null : k;
      if (S.pick === null) closePick();
      draw(); panelsLive();
      return;
    }
    if (p.asset >= 0) { S.sel = S.sel === p.asset ? -1 : p.asset; drawEditor(); if (S.sel >= 0) openPop(S.sel); else closePop(); return; }
    if (S.sel >= 0) { S.sel = -1; closePop(); drawEditor(); return; }
    const [e, r] = editorAxes().inv(point(ev));
    addAsset([Math.max(-FMAX, Math.min(FMAX, half(e))), Math.max(-FMAX, Math.min(FMAX, half(r)))]);
  });
  function addAsset(at) {
    if (S.menu.length >= M.MAX_ASSETS) { hint(`At most ${M.MAX_ASSETS} assets: each is a qubit, and the hardware runs are approved for 4 to 10.`); return; }
    remember();
    const name = SPARE.find((n) => !S.names.includes(n)) || `A${S.menu.length + 1}`;
    S.names.push(name); S.menu.push([5, at ? at[0] : 0, at ? at[1] : 0, 3]);
    edited();
  }
  function removeAsset(i) {
    if (S.menu.length <= M.MIN_ASSETS) { hint(`At least ${M.MIN_ASSETS} assets.`); return; }
    remember();
    S.names.splice(i, 1); S.menu.splice(i, 1); S.sel = -1; closePop();
    edited();
  }
  const pop = $('pop');
  function openPop(i) {
    const r = S.menu[i];
    pop.innerHTML = `<b class="pop-name">${S.names[i]}</b>` +
      `<div class="pop-row"><span><b>Profit</b><small>expected, a year</small></span><div class="stepper"><button class="btn icon" data-act="p-" aria-label="Less profit">−</button><span>${money(r[0])}</span><button class="btn icon" data-act="p+" aria-label="More profit">+</button></div></div>` +
      `<div class="pop-row"><span><b>Own risk</b><small>swings no other asset shares</small></span><div class="stepper"><button class="btn icon" data-act="o-" aria-label="Less own risk">−</button><span>${money(r[3])}</span><button class="btn icon" data-act="o+" aria-label="More own risk">+</button></div></div>` +
      `<button class="btn ghost" data-act="rm">Remove ${S.names[i]}</button>`;
    pop.hidden = false;
    // in the corner of the figure that covers the fewest assets (then the farthest from this one), so the asset
    // and its lines stay in view
    const { X, Y } = editorAxes(), x = X(r[1]), y = Y(r[2]), w = pop.offsetWidth, h = pop.offsetHeight;
    const W0 = fig.clientWidth, H0 = fig.clientHeight;               // as laid out now, after the hint changed
    const corners = [[8, ED.t - 4], [W0 - w - 8, ED.t - 4], [8, H0 - h - 8], [W0 - w - 8, H0 - h - 8]];
    const covered = ([cx, cy]) => S.menu.filter((row) => {           // assets the box would sit on
      const ax = X(row[1]), ay = Y(row[2]), R = radius(row[3]) + 14;
      return ax + R > cx && ax - R < cx + w && ay + R > cy && ay - R < cy + h;
    }).length;
    const far = ([cx, cy]) => Math.hypot(cx + w / 2 - x, cy + h / 2 - y);
    const [left, top] = corners.reduce((a, c) => (covered(c) < covered(a) || (covered(c) === covered(a) && far(c) > far(a)) ? c : a));
    pop.style.left = Math.max(8, left) + 'px';
    pop.style.top = Math.max(8, top) + 'px';
  }
  function closePop() { pop.hidden = true; }
  pop.addEventListener('click', (ev) => {
    const b = ev.target.closest('button');
    if (!b || S.sel < 0) return;
    const r = S.menu[S.sel], act = b.dataset.act;
    if (act === 'rm') { removeAsset(S.sel); return; }
    remember();
    if (act === 'p-') r[0] = Math.max(0, r[0] - 0.5);
    if (act === 'p+') r[0] = Math.min(15, r[0] + 0.5);
    if (act === 'o-') r[3] = Math.max(0.5, r[3] - 0.5);
    if (act === 'o+') r[3] = Math.min(10, r[3] + 0.5);
    if (!S.menu.some((row) => row[0] > 0)) { r[0] = 0.5; hint('At least one asset has a profit above $0.'); }
    const keep = S.sel; edited(); S.sel = keep; drawEditor(); openPop(keep);
  });

  // ------------------------------------------------------------------------------------------ toolbars
  function syncTools() {
    $('count').textContent = `${S.menu.length} assets`;
    $('fewer').disabled = S.menu.length <= M.MIN_ASSETS;
    $('more').disabled = S.menu.length >= M.MAX_ASSETS;
    $('undo').disabled = !S.undo.length;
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
    $('rule').hidden = S.editing;
    $('tools-view').hidden = S.editing;
    $('tools-edit').hidden = !S.editing;
    $('editbar').hidden = !S.editing;
    $('open-edit').hidden = S.editing;
    $('open-edit').disabled = !!busy;
    fig.classList.toggle('editing', S.editing);
    document.querySelectorAll('[data-conf]').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.conf === S.conf)));
    document.querySelectorAll('.limit-out').forEach((el) => { el.textContent = money(S.limit); });
    document.querySelectorAll('.limit-less').forEach((el) => { el.disabled = S.limit <= 0; });
    document.querySelectorAll('.limit-more').forEach((el) => { el.disabled = S.limit >= 100; });
    who();
    syncScrub();
  }
  function syncScrub() {
    const r = $('step');
    r.max = String(LAST); r.value = String(Math.max(0, S.frame));
    $('play').textContent = S.playing ? '❚❚' : '▶';
    $('play').setAttribute('aria-label', S.playing ? 'Pause' : 'Play');
    if (!done()) { $('step-out').textContent = ''; return; }
    if (S.frame >= LAST) {
      const { chosen } = choice();
      $('step-out').textContent = chosen === null ? 'Choice · none passes' : `Choice · ${money(cur().m.profit[chosen])}`;
    } else $('step-out').textContent = `w = ${W[Math.max(0, S.frame)].toFixed(3)} · ${S.frame + 1}/${LAST}`;
  }
  $('play').addEventListener('click', () => { if (S.playing) { S.playing = false; clearTimeout(S.timer); syncScrub(); } else play(false); });
  $('step').addEventListener('input', (ev) => {
    if (!done()) return;
    S.playing = false; clearTimeout(S.timer); S.frame = +ev.target.value; if (S.frame < LAST) S.weight = S.frame;
    draw(); panelsLive(); syncScrub();
  });
  $('fewer').addEventListener('click', () => removeAsset(S.menu.length - 1));
  $('more').addEventListener('click', () => addAsset());
  $('undo').addEventListener('click', () => {
    const u = S.undo.pop(); if (!u) return;
    Object.assign(S, u); S.sel = -1; S.pick = null; S.pair = []; closePop(); closePick(); clearRun(); syncTools(); draw(); panels();
  });
  // Edit mode keeps the last run until the menu actually changes: leaving it unchanged goes back to that result.
  // Done keeps the changes; Cancel puts the menu, its last result and Undo back as they were before editing.
  function openEdit() {
    if (S.run && S.run.phase !== 'done') return;
    S.before = { ...snapshot(), run: S.run, frame: S.frame, undo: S.undo.length };
    S.editing = true; S.playing = false; S.pick = null; closePick(); clearTimeout(S.timer);
    syncTools(); draw();
  }
  function closeEdit(keep) {
    if (!keep && S.before) {
      const b = S.before;
      Object.assign(S, { names: b.names, menu: b.menu, preset: b.preset, run: b.run, frame: b.frame });
      S.undo.length = Math.min(S.undo.length, b.undo);
    }
    S.before = null; S.editing = false; S.sel = -1; closePop();
    if (done() && S.frame < 0) S.frame = LAST;
    syncTools(); draw(); panels();
  }
  $('open-edit').addEventListener('click', openEdit);
  $('cancel-edit').addEventListener('click', () => closeEdit(false));
  $('done-edit').addEventListener('click', () => closeEdit(true));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && S.editing && !$('signin').open) closeEdit(false); });
  $('preset').addEventListener('change', (ev) => { if (ev.target.value !== 'custom') { remember(); loadPreset(ev.target.value); } });
  $('simulate').addEventListener('click', () => start('simulator'));
  $('hardware').addEventListener('click', () => start('hardware'));
  // The rule is applied after the run, classically: changing it chooses again from the same archive.
  function setRule() { store.set('conf', S.conf); store.set('limit', S.limit); syncTools(); draw(); panels(); }
  document.querySelectorAll('[data-conf]').forEach((b) => b.addEventListener('click', () => { S.conf = +b.dataset.conf; setRule(); }));
  document.querySelectorAll('.limit-less').forEach((el) => el.addEventListener('click', () => { S.limit = Math.max(0, S.limit - 1); setRule(); }));
  document.querySelectorAll('.limit-more').forEach((el) => el.addEventListener('click', () => { S.limit = Math.min(100, S.limit + 1); setRule(); }));
  $('target').addEventListener('change', (ev) => {        // the shots select lives in the Backend's spec grid
    if (ev.target.id !== 'shots') return;
    S.shots = +ev.target.value; store.set('shots', S.shots); clearRun(); syncTools(); draw(); panels();
  });

  function hintText() {
    if (S.hintMsg) return;
    $('hint').textContent = S.editing
      ? (S.sel >= 0 ? `The lines show what ${S.names[S.sel]} moves with: thick for much shared risk, dashed where one offsets the other. Drag it to change how it moves with the economy and rates.`
        : 'Each disc is an asset: across, how its profit moves with the economy; up, with interest rates. Assets out the same way from the centre rise and fall together, the farther out the more; opposite ways, one offsets the other; near the centre, little is shared. Disc size: its own risk. Inside: its expected profit a year. Tap one to change it, drag to move it, tap space to add one.')
      : !S.run ? 'Press Simulate to have QAOA propose portfolios, or “Edit menu” to change the assets. Tap any dot to see that portfolio.'
        : S.run.phase !== 'done' ? (S.run.kind === 'hardware' ? 'Training on a classical computer, then one job on the quantum computer…' : 'Training, then sampling…')
          : `${describe()}. The rule is a line: what is below it fails; change the rule to choose again. Tap any dot to see that portfolio.`;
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
  const PARTS = ['model', 'score', 'circuit', 'training', 'archive', 'choice'];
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
    part = PARTS.includes(name) ? name : 'model';
    document.querySelectorAll('.subtabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.part === part)));
    document.querySelectorAll('.part').forEach((a) => { a.hidden = a.dataset.part !== part; });
    $('wpick').hidden = !['score', 'circuit', 'training', 'archive'].includes(part);
    store.set('part', part); panelsLive(); draw();          // Fig. 1 shows the weight's line while Score is open
  }
  document.querySelectorAll('.subtabs button').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.part)));
  document.querySelectorAll('.part .next').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.go)));
  $('tab-algorithm').addEventListener('click', () => showTab('algorithm'));
  $('tab-backend').addEventListener('click', () => showTab('backend'));
  document.querySelectorAll('.phone-tabs button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('look').addEventListener('change', (ev) => { document.documentElement.dataset.look = ev.target.value; store.set('look', ev.target.value); draw(); panels(); });
  $('w-prev').addEventListener('click', () => { S.weight = Math.max(0, S.weight - 1); panelsLive(); if (part === 'score') draw(); });
  $('w-next').addEventListener('click', () => { S.weight = Math.min(LAST - 1, S.weight + 1); panelsLive(); if (part === 'score') draw(); });

  // ------------------------------------------------------------------------------------------ the algorithm tab
  const visible = (id) => { const el = $(id); return el && el.offsetParent !== null && el.clientWidth > 0; };
  function panels() { menuRows(); panelsLive(); }
  function panelsLive() {
    $('w-label').textContent = `Preference ${S.weight + 1} of ${LAST} · w = ${W[S.weight].toFixed(3)}`;
    $('w-prev').disabled = S.weight <= 0; $('w-next').disabled = S.weight >= LAST - 1;
    if (visible('cov')) covMap();
    if (visible('qmap')) qMap();
    if (visible('circuit')) drawCircuit();
    if (part === 'training' && !$('algorithm').hidden) landscape();
    if (visible('archive')) drawArchive();
    if (part === 'choice') answer();
    fillCheck();
    backend();
  }

  function menuRows() {
    const m = cur().m, sd = m.sigma.map((row, i) => Math.sqrt(row[i])), top = Math.max(...sd);
    $('menu-rows').innerHTML = S.menu.map((r, i) => {
      const on = S.pair.includes(i) ? ' on' : '';
      return `<span class="row-name${on}" data-asset="${i}" role="button" tabindex="0" aria-pressed="${!!on}">${S.names[i]}</span><span class="num${on}" data-asset="${i}">${money(r[0])}</span><div class="bar" data-asset="${i}"><i style="width:${(100 * sd[i] / top).toFixed(1)}%"></i></div><span class="num${on}" data-asset="${i}">sd ${money(sd[i])}</span>`;
    }).join('');
    pairNote();
  }
  // Two assets held together (the notebook's section 2.3): a pair's variance is the two variances and twice their
  // covariance, so it can be less than one alone when the second moves against the first.
  function pairNote() {
    const m = cur().m, [a, b] = S.pair;
    if (a === undefined) { $('pair-note').innerHTML = 'Tap two assets to see what holding both does to the risk.'; return; }
    if (b === undefined) { $('pair-note').innerHTML = `Now tap a second asset to pair with <b>${S.names[a]}</b>.`; return; }
    const va = m.sigma[a][a], vb = m.sigma[b][b], cv = m.sigma[a][b], v = va + vb + 2 * cv;
    const alone = va >= vb ? a : b;
    $('pair-note').innerHTML = `<b>${S.names[a]} + ${S.names[b]}</b>: variance ${fmt(va, 1)} + ${fmt(vb, 1)} + 2 × (${fmt(cv, 1)}) = <b>${fmt(v, 1)}</b>, ` +
      `so risk ${money(Math.sqrt(v))} for ${money(m.mu[a] + m.mu[b])} of profit; ${S.names[alone]} alone: risk ${money(Math.sqrt(m.sigma[alone][alone]))} for ${money(m.mu[alone])}. ` +
      (Math.sqrt(v) < Math.sqrt(m.sigma[alone][alone]) ? 'Less risk than one of them alone: the second offsets the first.'
        : cv > 0 ? 'They move together, so their risks add up.' : 'They hardly share risk.');
  }
  $('menu-rows').addEventListener('click', (ev) => {
    const el = ev.target.closest('[data-asset]'); if (!el) return;
    const i = +el.dataset.asset;
    S.pair = S.pair.includes(i) ? S.pair.filter((j) => j !== i) : [...S.pair, i].slice(-2);
    menuRows(); if (visible('cov')) covMap();
  });
  $('menu-rows').addEventListener('keydown', (ev) => { if ((ev.key === 'Enter' || ev.key === ' ') && ev.target.dataset.asset) { ev.preventDefault(); ev.target.click(); } });
  function heat(svgEl, matrix, labels, title, pair = null) {
    const n = matrix.length, w = svgEl.clientWidth, h = svgEl.clientHeight, L = 40, T = 4;
    const cell = Math.min((w - L - 4) / n, (h - T - 16) / n);
    const top = Math.max(...matrix.flat().map(Math.abs)) || 1;
    let out = '';
    matrix.forEach((row, i) => row.forEach((v, j) => {
      const a = Math.abs(v) / top;
      out += `<rect x="${L + j * cell}" y="${T + i * cell}" width="${cell - 1}" height="${cell - 1}" fill="${v < 0 ? 'var(--accent)' : 'var(--ink)'}" opacity="${(0.06 + 0.94 * a).toFixed(3)}"><title>${labels[i]} · ${labels[j]}: ${fmt(v, 4)}</title></rect>`;
    }));
    labels.forEach((t, i) => { out += `<text x="${L - 4}" y="${T + i * cell + cell / 2 + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${t}</text>`; });
    if (pair) for (const [i, j] of [pair, [pair[1], pair[0]]]) {      // the pair's two cells
      out += `<rect x="${L + j * cell - 1}" y="${T + i * cell - 1}" width="${cell + 1}" height="${cell + 1}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    }
    if (cell >= 14) labels.forEach((t, j) => { out += `<text x="${L + j * cell + cell / 2}" y="${T + n * cell + 11}" font-size="8" text-anchor="middle" fill="var(--muted)">${t.slice(0, 2)}</text>`; });
    svgEl.innerHTML = out; svgEl.setAttribute('aria-label', title);
  }
  function covMap() {
    heat($('cov'), cur().m.sigma, S.names, 'The covariance of every pair of assets', S.pair.length === 2 ? S.pair : null);
    $('cov-key').innerHTML = '<span style="color:var(--ink)">■</span> move together · <span style="color:var(--accent)">■</span> against';
  }
  function qMap() {
    const m = cur().m, w = W[S.weight];
    const q = m.sigma.map((row, i) => row.map((v, j) => ((1 - w) * v) / m.absSum - (i === j ? (w * m.mu[i]) / m.total : 0)));
    const front = exactFront().size, reach = [...supported()].filter((k) => exactFront().has(k)).length;
    $('score-note').innerHTML = `Q’s diagonal: each asset’s variance less its profit (<span style="color:var(--accent)">■</span> where profit wins); off it, covariance. In Fig. 1, ◆ is the lowest score at <i>w</i> = ${w.toFixed(3)}, on its dotted line of equal score: every portfolio is on or below it. ` +
      (front > reach ? `Only ${reach} of the ${front} front portfolios (◇) are lowest at some weight; the other ${front - reach} sit in dents no line touches, so a weighted score never picks them, but sampling can propose them.`
        : 'Here every front portfolio is the lowest score at some weight.');
    heat($('qmap'), q, S.names, `The score's coefficients at w = ${w.toFixed(3)}`);
  }

  function drawCircuit() {
    const s = $('circuit'), n = S.menu.length, rowH = 15, top = 6;
    s.parentElement.style.height = (top * 2 + rowH * n + 18) + 'px';
    const w = s.clientWidth, P = M.pairs(n).length;
    const t = trainedOrRun(S.weight), { gammas, betas } = M.ramp(t.slopes, t.kappa);
    const cols = ['H', 'RZ', 'RZZ', 'RX', 'RZ', 'RZZ', 'RX', 'M'], x0 = 40, span = (w - x0 - 4) / cols.length;
    let out = '';
    for (let i = 0; i < n; i++) {
      const y = top + i * rowH + rowH / 2;
      out += `<text x="0" y="${y + 3}" font-size="9" fill="var(--muted)">${S.names[i]}</text><line x1="${x0 - 4}" x2="${w - 4}" y1="${y}" y2="${y}" stroke="var(--ink)" stroke-width="0.8"/>`;
    }
    cols.forEach((c, k) => {
      const x = x0 + k * span + 3, bw = span - 6;
      if (c === 'RZZ') {
        out += `<rect x="${x}" y="${top + 1}" width="${bw}" height="${rowH * n - 2}" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x + bw / 2}" y="${top + rowH * n / 2 + 3}" font-size="10" text-anchor="middle" fill="var(--ink)">RZZ ×${P}</text>`;
      } else {
        for (let i = 0; i < n; i++) {
          const y = top + i * rowH + 2;
          out += `<rect x="${x}" y="${y}" width="${bw}" height="${rowH - 4}" fill="var(--sheet)" stroke="var(--ink)"/>`;
          if (bw > 20) out += `<text x="${x + bw / 2}" y="${y + rowH / 2 + 1}" font-size="8" text-anchor="middle" fill="var(--ink)">${c}</text>`;
        }
      }
    });
    out += `<text x="${x0 + 2.5 * span}" y="${top + rowH * n + 14}" font-size="9" text-anchor="middle" fill="var(--muted)">layer 1 · γ ${gammas[0].toFixed(1)}, β ${betas[0].toFixed(2)}</text>`;
    out += `<text x="${x0 + 5.5 * span}" y="${top + rowH * n + 14}" font-size="9" text-anchor="middle" fill="var(--muted)">layer 2 · γ ${gammas[1].toFixed(1)}, β ${betas[1].toFixed(2)}</text>`;
    s.innerHTML = out;
    $('circuit-note').textContent = `Per layer ${n} RZ, ${P} RZZ, ${n} RX. The menu is only angles, so the approved circuit runs whatever the menu. Routed on a heavy-hex IBM machine, 10 assets take about 300 two-qubit gates.`;
  }
  function trainedOrRun(wi) {          // slopes and divisor at a weight: the run's, or training here
    const c = cur(), kappa = M.ising(c.m, W[wi]).kappa;
    return { slopes: slopesAt(wi), kappa };
  }

  function landscape() {
    const s = $('landscape');
    if (!s.clientWidth) return;
    const c = cur();
    if (!c.trained[S.weight]) {            // a moment's work for ten assets: let the page draw first
      s.innerHTML = `<text x="${s.clientWidth / 2}" y="${s.clientHeight / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Training…</text>`;
      clearTimeout(landscape.t); landscape.t = setTimeout(() => { trained(S.weight); landscape(); }, 30);
      return;
    }
    const t = trained(S.weight);
    $('train-note').textContent = `Average score: ${t.ideal.toFixed(3)} trained, against ${t.uniform.toFixed(3)} for a random portfolio and ${t.minimum.toFixed(3)} at best. Kept: Δγ ${t.slopes[0].toFixed(2)}, Δβ ${t.slopes[1].toFixed(2)}.`;
    likeliest();
    const w = s.clientWidth, h = s.clientHeight, L = 44, B = 30, T = 6, R = 8;
    const flat = t.grid.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
    const cw = (w - L - R) / M.BETAS.length, ch = (h - T - B) / M.GAMMAS.length;
    let out = '';
    t.grid.forEach((row, i) => row.forEach((v, j) => {
      out += `<rect x="${L + j * cw}" y="${h - B - (i + 1) * ch}" width="${cw + 0.5}" height="${ch + 0.5}" fill="var(--ink)" opacity="${(0.04 + 0.9 * (1 - (v - lo) / (hi - lo || 1))).toFixed(3)}"/>`;
    }));
    const gx = (b) => L + (b / (3 * Math.PI)) * (w - L - R) + cw / 2;
    const gy = (g) => h - B - (Math.log(g / 0.25) / Math.log(160)) * (h - T - B - ch) - ch / 2;
    const [g0, b0] = t.gridBest, [g1, b1] = t.slopes;
    out += `<rect x="${gx(b0) - cw / 2}" y="${gy(g0) - ch / 2}" width="${cw}" height="${ch}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    out += `<circle cx="${gx(b1)}" cy="${gy(g1)}" r="4" fill="var(--accent)" stroke="var(--sheet)"/>`;
    out += `<text x="${(L + w - R) / 2}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">Δβ, 0 to 3π</text>`;
    out += `<text x="12" y="${(T + h - B) / 2}" font-size="10" text-anchor="middle" fill="var(--muted)" transform="rotate(-90 12 ${(T + h - B) / 2})">Δγ, 0.25 to 40</text>`;
    s.innerHTML = out;
  }

  // Most likely is not best: the trained circuit's likeliest portfolios at this weight, before noise.
  function likeliest() {
    const d = distAt(S.weight), order = Array.from(d.p.keys()).sort((a, b) => d.p[b] - d.p[a]).slice(0, 4);
    const lowest = order.reduce((b, k) => (d.s[k] < d.s[b] ? k : b), order[0]);
    $('dist').innerHTML = '<div class="rows">' + order.map((k) =>
      `<span>${M.bits(k, S.menu.length)}</span><div class="bar${k === lowest ? ' cut' : ''}"><i style="width:${(100 * d.p[k] / d.p[order[0]]).toFixed(1)}%"></i></div><span class="num">${(100 * d.p[k]).toFixed(1)}%</span><span class="num${k === lowest ? ' mark' : ''}">score ${d.s[k].toFixed(3)}</span>`).join('') + '</div>' +
      `<p class="note">Its likeliest portfolios, before noise (asset order). The likeliest is not always the best: marked, the lowest score.</p>`;
  }

  function drawArchive() {
    archiveStats();
    $('arch-key').innerHTML = '<span style="color:var(--trace)">●</span> proposed · ○ exact front · <span style="color:var(--accent)">◇</span> weighted-sum winners';
    const s = $('archive'), c = cur(), m = c.m, w = s.clientWidth, h = s.clientHeight;
    const pad = { l: 40, r: 8, t: 8, b: 28 };
    let xmax = 0; for (const v of m.variance) xmax = Math.max(xmax, Math.sqrt(v));
    xmax = Math.max(1, xmax * 1.06); const ymax = Math.max(1, m.total * 1.06);
    const { X, Y } = axes(xmax, ymax, w, h, pad);
    let out = frame(xmax, ymax, X, Y, w, h, pad, 'risk ($)', 'profit ($)');
    const all = archive().map((a) => a.k);
    for (const i of exactFront()) out += `<circle cx="${X(Math.sqrt(m.variance[i]))}" cy="${Y(m.profit[i])}" r="5" fill="none" stroke="var(--ink)" stroke-width="0.8" stroke-dasharray="2 2"/>`;
    out += frontLine(all, m, X, Y);
    for (const k of all) out += `<circle cx="${X(Math.sqrt(m.variance[k])).toFixed(1)}" cy="${Y(m.profit[k]).toFixed(1)}" r="3" fill="var(--trace)"/>`;
    const winners = new Set(W.map((wt) => { const sc = M.scores(m, wt); let b = 0; for (let k = 0; k < sc.length; k++) if (sc[k] < sc[b] - 1e-12 || (Math.abs(sc[k] - sc[b]) <= 1e-12 && m.variance[k] < m.variance[b])) b = k; return b; }));
    for (const k of winners) { const x = X(Math.sqrt(m.variance[k])), y = Y(m.profit[k]); out += `<path d="M${x} ${y - 6}L${x + 6} ${y}L${x} ${y + 6}L${x - 6} ${y}Z" fill="none" stroke="var(--accent)" stroke-width="1.5"/>`; }
    if (!all.length) out += `<text x="${w / 2}" y="${h / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Run it to fill the archive</text>`;
    s.innerHTML = out;
  }

  function archiveStats() {
    const m = cur().m;
    const o = done() ? S.run.outputs : null, chance = exactFront().size / m.profit.length;
    const row = (k, v, label) => `<span>${k}</span><div class="bar"><i style="width:${(100 * Math.max(0, Math.min(1, v || 0))).toFixed(1)}%"></i></div><span class="num">${label}</span>`;
    $('arch-stats').innerHTML = o ? [
      row('on the exact front', o.on_front, `${(100 * o.on_front).toFixed(0)}% of shots (${(100 * chance).toFixed(0)}% by chance)`),
      row('front covered', o.front_coverage, `${(100 * o.front_coverage).toFixed(1)}% of its hypervolume`),
      row('beats guessing', o.beats_guessing, `${o.beats_guessing.toFixed(2)} (0 random, 1 best)`),
    ].join('') : '';
  }

  // Each figure of the choice says what it is: a visitor need not know CVaR to read it.
  function answer() {
    const c = cur(), m = c.m, n = S.menu.length, worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[S.conf];
    const cell = (label, value, hint) => `<div><span class="label">${label}</span><b>${value}</b><small>${hint}</small></div>`;
    const { chosen, exact } = done() ? choice() : { chosen: null, exact: M.best(m, Array.from(m.profit.keys()), S.conf, S.limit) };
    const none = done() ? 'none passes' : '—';
    const cv = chosen === null ? null : M.cvar(m, chosen, S.conf);
    $('answer').innerHTML = [
      cell('Chosen', chosen === null ? none : holdings(chosen), done() ? 'one lot of each' : 'run it first'),
      cell('Expected profit', chosen === null ? '—' : money(m.profit[chosen]), 'a year’s profit, on average'),
      cell('Risk', chosen === null ? '—' : money(Math.sqrt(m.variance[chosen])), 'a year’s typical swing around it'),
      cell(`Loss in the worst ${worst}`, cv === null ? '—' : money(cv), cv !== null && cv < 0
        ? `still a gain, on average: passes` : `on average (CVaR); limit ${money(S.limit)}`),
      cell('Best possible', exact === null ? 'none passes' : money(m.profit[exact]), `of all ${(2 ** n).toLocaleString()} portfolios, by this rule`),
      cell('Missed', chosen === null || exact === null ? '—' : money(m.profit[exact] - m.profit[chosen]), 'profit the search left behind'),
    ].join('');
    lossTail(S.pick !== null ? S.pick : chosen, S.pick !== null);
    audit(chosen, exact);
    if (!done()) { $('baseline').textContent = ''; return; }
    const shots = W.length * S.run.shots, key = `${S.conf}|${S.limit}|${shots}`;
    if (!c.guess.has(key)) c.guess.set(key, M.guessing(m, shots, S.conf, S.limit, 1000));
    const g = c.guess.get(key).map((v) => (v === null ? -1 : v)).sort((a, b) => a - b), med = g[Math.floor(g.length / 2)];
    const hit = exact === null ? 0 : g.filter((v) => v >= m.profit[exact] - 1e-9).length / g.length;
    $('baseline').textContent = `The bar to clear: ${shots} portfolios picked at random instead of proposed. Their best that passes is typically ${med < 0 ? 'none at all' : money(med)}, and the best possible ${(100 * hit).toFixed(0)}% of the time.`;
  }

  // "Audit this run" (the course's section 1.7): the seven evidence questions, answered for the menu and the run on show
  function audit(chosen, exact) {
    const m = cur().m, n = S.menu.length, N = 2 ** n, worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[S.conf];
    const shots = W.length * ((S.run && S.run.shots) || S.shots);
    let metric = 'The chosen portfolio’s expected profit against the best possible under the rule, and how much of the exact front the proposals hold.';
    if (done()) {
      const front = exactFront(), held = archive().filter((a) => front.has(a.k)).length;
      metric = `${chosen === null ? 'No proposal passes the rule' : `Chosen: ${money(m.profit[chosen])} a year`}, against the best possible ${exact === null ? '(none passes)' : money(m.profit[exact])}${chosen !== null && exact !== null ? `: ${Math.abs(m.profit[exact] - m.profit[chosen]) < 1e-9 ? 'nothing missed' : `${money(m.profit[exact] - m.profit[chosen])} missed`}` : ''}. The proposals hold ${held} of the exact front’s ${front.size} portfolios.`;
    }
    fillAudit($('audit'), { task: 'optimization', S, done, answers: [
      `${n} fictional assets, one lot of each, bought or not: ${N.toLocaleString()} portfolios. Small enough to check every one.`,
      `Expected profits and a covariance from two shared factors; a Gaussian model of a year, its worst ${worst} averaged for CVaR, with a limit of ${money(S.limit)}. The ${W.length} return weights are fixed, not tuned; the most profitable proposal that passes is chosen.`,
      `The best portfolio under the rule and the exact front, from checking all ${N.toLocaleString()}; and ${shots} portfolios picked at random.`,
      metric,
      `Training the circuit at each of the ${W.length} weights by exact simulation on a classical computer, ${shots} shots, and the classical CVaR check of every portfolio proposed${S.run && S.run.kind === 'hardware' ? ', and the queue' : ''}.`,
      'One run on one menu, with the shots’ spread. The profits and risks are assumptions, not forecasts; and a menu small enough to list says nothing about menus where a search would matter.'] });
  }

  // The notebook's picture of the risk rule (its section 2.6), for the chosen portfolio: under the Gaussian model its
  // loss in a year is a bell curve centred on minus its expected profit. The worst years are shaded; VaR is where
  // they begin, CVaR their average. It passes when CVaR is at or left of the limit.
  function lossTail(chosen, picked = false) {
    const s = $('tail');
    $('tail-title').textContent = `Fig. 6 — The ${picked ? 'tapped' : 'chosen'} portfolio’s year, modelled`;
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 8, r: 8, t: 28, b: 22 }, m = cur().m;
    const say = (text) => { s.innerHTML = `<text x="${w / 2}" y="${h / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">${text}</text>`; $('tail-key').textContent = ''; };
    if (!done() && !picked) { say('Run it, or tap a portfolio in Fig. 1, to see its worst years'); return; }
    if (chosen === null) { say('No proposed portfolio passes this rule'); return; }
    const mean = -m.profit[chosen], sd = Math.sqrt(m.variance[chosen]);
    if (sd < 1e-9) { say(`No risk: it gains ${money(-mean)} every year`); return; }
    const varLoss = mean + M.Z[S.conf] * sd, cvar = mean + M.KAPPA[S.conf] * sd;
    const lo = Math.min(mean - 3.2 * sd, S.limit - sd), hi = Math.max(mean + 3.6 * sd, S.limit + 0.5 * sd);
    const X = (v) => pad.l + ((v - lo) / (hi - lo)) * (w - pad.l - pad.r);
    const pdf = (v) => Math.exp(-0.5 * ((v - mean) / sd) ** 2);
    const Y = (d) => h - pad.b - d * (h - pad.t - pad.b);
    const pts = Array.from({ length: 121 }, (_, k) => lo + (k / 120) * (hi - lo));
    const curve = pts.map((v) => `${X(v).toFixed(1)},${Y(pdf(v)).toFixed(1)}`).join(' ');
    const tail = pts.filter((v) => v >= varLoss);
    let out = `<polygon points="${X(varLoss)},${Y(0)} ${X(varLoss)},${Y(pdf(varLoss))} ${tail.map((v) => `${X(v).toFixed(1)},${Y(pdf(v)).toFixed(1)}`).join(' ')} ${X(hi)},${Y(0)}" fill="var(--cut)" opacity="0.25"/>`;
    out += `<polyline points="${curve}" fill="none" stroke="var(--ink)" stroke-width="1.5"/>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--ink)"/>`;
    if (lo < 0 && hi > 0) out += `<line x1="${X(0)}" x2="${X(0)}" y1="${Y(0)}" y2="${Y(0) + 4}" stroke="var(--ink)"/><text x="${X(0)}" y="${h - 6}" font-size="9" text-anchor="middle" fill="var(--muted)">$0</text>`;
    out += `<text x="${pad.l}" y="${h - 6}" font-size="9" fill="var(--muted)">← gain</text><text x="${w - pad.r}" y="${h - 6}" font-size="9" text-anchor="end" fill="var(--muted)">loss →</text>`;
    // the three lines carry short tags, staggered so close lines stay legible; the key below gives the numbers
    const mark = (v, colour, dash, tag, row) => `<line x1="${X(v)}" x2="${X(v)}" y1="${pad.t - 2}" y2="${Y(0)}" stroke="${colour}" stroke-width="${dash ? 1.5 : 2.5}"${dash ? ` stroke-dasharray="${dash}"` : ''}/>` +
      `<text x="${X(v)}" y="${pad.t - 5 - row * 10}" font-size="9" text-anchor="middle" fill="${colour}" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">${tag}</text>`;
    out += mark(varLoss, 'var(--muted)', '3 3', 'VaR', 0);
    out += mark(S.limit, 'var(--ink)', '7 4', 'limit', 1);
    out += mark(cvar, 'var(--accent)', '', 'CVaR', 0);
    s.innerHTML = out;
    const worst = { 0.9: '10%', 0.95: '5%', 0.99: '1%' }[S.conf];
    $('tail-key').innerHTML = `Each year’s loss, as the model spreads it: left of $0 a gain. Shaded, the worst ${worst} of years, from <b>VaR</b> ${money(varLoss)}. ` +
      `Their average loss, <b style="color:var(--accent)">CVaR</b>, is ${money(cvar)}: ${cvar <= S.limit + 1e-10 ? 'within' : 'over'} the dashed <b>limit</b> of ${money(S.limit)}${cvar <= S.limit + 1e-10 ? ', so it passes' : ''}. Single bad years can still lose more.`;
    s.setAttribute('aria-label', `Loss in a year: on average ${money(mean)}; the worst ${worst} begin at ${money(varLoss)} and average ${money(cvar)}, against a limit of ${money(S.limit)}`);
  }

  // ------------------------------------------------------------------------------------------ checks
  // One question per Algorithm part, after the course notebook's "Check your understanding". The answers are worked
  // out from the menu on the page, so they stay right when the menu changes.
  const CHECKS = {
    model() {
      const m = cur().m, n = S.menu.length, own = m.sigma.map((row, i) => row[i]);
      const a = own.indexOf(Math.max(...own));
      const others = Array.from({ length: n }, (_, j) => j).filter((j) => j !== a);
      const b = others.reduce((x, j) => (m.sigma[a][j] < m.sigma[a][x] ? j : x));
      const va = own[a], vb = own[b], cv = m.sigma[a][b], sum = va + vb + 2 * cv, A = S.names[a], B = S.names[b];
      return {
        q: `Hold one lot of ${A} and one of ${B}. Is the variance of the pair more or less than ${A}’s alone (${fmt(va, 1)})?`,
        a: `A pair’s variance adds the two variances and twice their covariance: ${fmt(va, 1)} + ${fmt(vb, 1)} + 2 × (${fmt(cv, 1)}) = <b>${fmt(sum, 1)}</b>. ` +
          (sum < va ? `Less than ${A} alone, though you hold more: ${B} tends to move the other way and offsets it. That is diversification.`
            : `More than ${A} alone: they move together, so their risks add up more than they cancel.`) +
          ` (Counting the covariance once would give ${fmt(va + vb + cv, 1)}: the matrix holds it twice, for ${A}–${B} and ${B}–${A}.)`,
      };
    },
    score() {
      const m = cur().m, lo = lowest(0.25).win, hi = lowest(0.75).win;
      return {
        q: 'You move the return weight from 0.25 to 0.75. Does any asset’s expected profit change?',
        a: `No: every asset keeps its profit and risk. The weight only changes which portfolio the score prefers: at 0.25 the lowest score is <b>${holdings(lo)}</b> (${money(m.profit[lo])}); at 0.75 it is <b>${holdings(hi)}</b> (${money(m.profit[hi])}). A preference, not a forecast.`,
      };
    },
    circuit() {
      const N = 2 ** S.menu.length;
      return {
        q: 'After the start and the first cost layer, every portfolio carries a phase from its score. If you measured then, which portfolio would come up most often?',
        a: `None more than another: each of the ${N.toLocaleString()} portfolios still comes up one time in ${N.toLocaleString()}. A phase alone changes nothing you can measure. The mixer makes the phases interfere, and that is what moves probability toward low scores, so QAOA needs both layers.`,
      };
    },
    training() {
      const d = distAt(S.weight), w = W[S.weight];
      const order = Array.from(d.p.keys()).sort((a, b) => d.p[b] - d.p[a]).slice(0, 8);
      const scoresSeen = order.map((k) => d.s[k]);
      return {
        q: `At w = ${w.toFixed(3)} the trained circuit’s average score is ${d.mean.toFixed(3)}. Must each shot’s portfolio score close to that?`,
        a: `No. The average mixes good and poorer portfolios: its eight likeliest score from ${Math.min(...scoresSeen).toFixed(3)} to ${Math.max(...scoresSeen).toFixed(3)}, and one shot’s score typically strays by ${d.sd.toFixed(3)}. Training lowers the average; the shots still spread, which is why every portfolio proposed is kept and judged on its own.`,
      };
    },
    archive() {
      return {
        q: 'A portfolio turns up in 40% of one preference’s shots. Does that give it a 40% chance of earning its expected profit?',
        a: 'No. The 40% says how often the circuit proposes it; it says nothing about markets. Its year is just as uncertain however often it is proposed (Fig. 6 shows how its profit spreads). Two kinds of randomness: the shots choose which portfolios to look at, and the model of the markets says what each could earn.',
      };
    },
    choice() {
      const m = cur().m, all = Array.from(m.profit.keys());
      const at = (conf) => { const k = M.best(m, all, conf, S.limit); return k === null ? 'none passes' : money(m.profit[k]); };
      return {
        q: `Make the rule stricter: the worst 1% of years instead of the worst 5%, the same limit of ${money(S.limit)}. Can the best possible profit go up?`,
        a: `No. The worst 1% of years are, on average, worse than the worst 5%, so every portfolio’s CVaR rises or stays the same. Fewer portfolios pass, and the best that passes can only fall or stay. With this menu: <b>${at(0.95)}</b> at 5%, <b>${at(0.99)}</b> at 1%. Nothing about the markets changed; the rule asked for more.`,
      };
    },
  };
  // The check at the end of the part shown: its question, and its answer behind a toggle, worked out from the menu.
  // Redrawn only when it changes, so an answer that is open stays open.
  function fillCheck() {
    const el = $(`check-${part}`);
    if (!el || !CHECKS[part] || !S.menu || S.menu.length < 2) return;      // the menu may not have loaded yet
    const { q, a } = CHECKS[part]();
    const html = `<p class="label">Check · worked out from this page</p><p>${q}</p><p class="note">Think it through first, then look.</p><details class="about"><summary>Show the answer</summary><p class="note">${a}</p></details>`;
    if (el.dataset.html === html) return;
    const open = !!(el.querySelector('details') || {}).open;
    el.innerHTML = html; el.dataset.html = html;
    if (open) el.querySelector('details').open = true;
  }

  // ------------------------------------------------------------------------------------------ the two-asset sandbox
  // The course notebook's two assets at w = 0.5. Index k: bit 0 is asset A, bit 1 asset B (Z = +1 on a 0).
  // The cost layer is exp(-i gamma H / kappa) with H / kappa = Z_A - 0.25 Z_A Z_B (kappa = 0.10, the offset a global
  // phase), so its gates are RZ(2 gamma) on A and RZZ(-gamma / 2) on A, B; the mixer is RX(2 beta) on each.
  const SB = { score: [0.50, 0.35, 0.55, 0.30], names: ['none', 'A', 'B', 'A + B'], stage: 'mix' };
  function sbState(gamma, beta, stage) {
    const re = [0.5, 0.5, 0.5, 0.5], im = [0, 0, 0, 0];
    if (stage === 'start') return { re, im };
    for (let k = 0; k < 4; k++) {
      const za = k & 1 ? -1 : 1, zb = k & 2 ? -1 : 1, a = -gamma * (za - 0.25 * za * zb);
      re[k] = 0.5 * Math.cos(a); im[k] = 0.5 * Math.sin(a);
    }
    if (stage === 'cost') return { re, im };
    const c = Math.cos(beta), s = Math.sin(beta);           // exp(-i beta X) on each qubit
    for (const bit of [1, 2]) for (let k = 0; k < 4; k++) {
      if (k & bit) continue;
      const j = k | bit, r0 = re[k], i0 = im[k], r1 = re[j], i1 = im[j];
      re[k] = c * r0 + s * i1; im[k] = c * i0 - s * r1;
      re[j] = c * r1 + s * i0; im[j] = c * i1 - s * r0;
    }
    return { re, im };
  }
  const sbProbs = ({ re, im }) => re.map((r, k) => r * r + im[k] * im[k]);
  const sbAverage = (p) => p.reduce((t, x, k) => t + x * SB.score[k], 0);
  function sbBest() {                         // the lowest average one layer reaches, on a grid of 0.01
    let best = { avg: Infinity };
    for (let g = 0; g <= 314; g++) for (let b = -157; b <= 157; b++) {
      const avg = sbAverage(sbProbs(sbState(g / 100, b / 100, 'mix')));
      if (avg < best.avg - 1e-12) best = { avg, gamma: g / 100, beta: b / 100 };
    }
    return best;
  }
  const logical = (k) => `${k & 1}${(k >> 1) & 1}`;       // A first
  const qiskit = (k) => `${(k >> 1) & 1}${k & 1}`;        // qubit 0 on the right
  function sandbox() {
    const gamma = Number($('sb-gamma').value), beta = Number($('sb-beta').value), stage = SB.stage;
    $('sb-gamma-v').textContent = gamma.toFixed(2); $('sb-beta-v').textContent = beta.toFixed(2);
    document.querySelectorAll('#sb-stage .btn').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.stage === stage)));
    $('sb-gates').textContent = `Cost layer: RZ(${fmt(2 * gamma, 2)}) on A, RZZ(${fmt(-gamma / 2, 2)}) on A and B, nothing on B. Mixer: RX(${fmt(2 * beta, 2)}) on each.`;
    const st = sbState(gamma, beta, stage), p = sbProbs(st), avg = sbAverage(p);
    const svg = $('sb-bars'), W = Math.max(300, svg.clientWidth || 480);   // drawn at the size shown, so text stays legible
    svg.setAttribute('viewBox', `0 0 ${W} 250`);
    const order = [0, 2, 1, 3], colW = W / 4, top = 26, h = 104, R = 18, bw = Math.min(52, colW * 0.5);   // 00, 01, 10, 11
    let out = '';
    order.forEach((k, col) => {
      const x = col * colW + colW / 2, bh = h * p[k], base = top + h, cy = 226;
      out += `<rect x="${x - bw / 2}" y="${base - bh}" width="${bw}" height="${bh}" fill="${SB.score[k] === 0.3 ? 'var(--accent)' : 'var(--ink)'}"/>`;
      out += `<line x1="${x - colW * 0.42}" x2="${x + colW * 0.42}" y1="${base}" y2="${base}" stroke="var(--rule)"/>`;
      out += `<text x="${x}" y="${base - bh - 6}" font-size="12" text-anchor="middle" fill="var(--ink)">${(100 * p[k]).toFixed(1)}%</text>`;
      out += `<text x="${x}" y="${base + 17}" font-size="13" font-weight="600" text-anchor="middle" fill="var(--ink)">${logical(k)} · ${SB.names[k]}</text>`;
      out += `<text x="${x}" y="${base + 33}" font-size="11" text-anchor="middle" fill="var(--muted)">Qiskit ${qiskit(k)}</text>`;
      out += `<text x="${x}" y="${base + 48}" font-size="11" text-anchor="middle" fill="var(--muted)">score ${SB.score[k].toFixed(2)}</text>`;
      const mag = Math.hypot(st.re[k], st.im[k]), ang = Math.atan2(st.im[k], st.re[k]);
      out += `<circle cx="${x}" cy="${cy}" r="${R}" fill="none" stroke="var(--hair)"/>`;
      out += `<line x1="${x}" y1="${cy}" x2="${x + R * mag * Math.cos(ang)}" y2="${cy - R * mag * Math.sin(ang)}" stroke="var(--accent)" stroke-width="2.5" stroke-linecap="round"/>`;
    });
    out += `<text x="2" y="12" font-size="10" fill="var(--muted)">PROBABILITY</text><text x="2" y="200" font-size="10" fill="var(--muted)">AMPLITUDE: LENGTH AND PHASE</text>`;
    $('sb-bars').innerHTML = out;
    $('sb-avg').innerHTML = `Average score <b>${avg.toFixed(3)}</b> · a random guess averages 0.425 · the best portfolio scores 0.300`;
    const top1 = order.reduce((a, k) => (p[k] > p[a] + 1e-9 ? k : a), order[0]);
    $('sb-says').textContent = stage === 'start'
      ? 'The Hadamards: every portfolio equally likely, 25% each, all with the same phase.'
      : stage === 'cost'
        ? 'The cost layer turns each portfolio’s phase by its score (the hands turn as you move γ), yet every probability is still 25%: a phase alone changes nothing you can measure.'
        : avg < 0.425 - 5e-4
          ? `The mixer makes the phases interfere: probability has moved toward low scores, and ${SB.names[top1]} (${logical(top1)}) is now likeliest. One layer cannot put it all on the best; the page’s circuit uses two.`
          : 'The mixer makes the phases interfere, but at these angles probability has not moved toward low scores. Try other angles, or the best ones.';
  }
  $('sandbox-open').addEventListener('click', () => { $('sandbox').showModal(); sandbox(); });
  // The course glossary's terms this page uses (the notebook's closing review lives on the allocation page)
  mountReview({
    label: 'Glossary',
    terms: ['Optimization', 'Expected value', 'Variance and standard deviation', 'Covariance', 'CVaR (conditional value at risk)',
      'VaR (value at risk)', 'Return weight (w)', 'QUBO', 'Ising operator', 'Dominance and Pareto front', 'QAOA', 'Cost layer and mixer',
      'Shot', 'Archive', 'Exact reference', 'Random (uniform) baseline'],
  });
  $('sb-close').addEventListener('click', () => $('sandbox').close());
  $('sb-gamma').addEventListener('input', sandbox);
  $('sb-beta').addEventListener('input', sandbox);
  $('sb-stage').addEventListener('click', (e) => { const b = e.target.closest('[data-stage]'); if (b) { SB.stage = b.dataset.stage; sandbox(); } });
  $('sb-best').addEventListener('click', () => {
    SB.best = SB.best || sbBest();
    $('sb-gamma').value = SB.best.gamma; $('sb-beta').value = SB.best.beta; SB.stage = 'mix'; sandbox();
  });

  // ------------------------------------------------------------------------------------------ the backend tab
  function backend() {
    const r = S.run, hw = r && r.kind === 'hardware', live = r && r.source === 'live', v = (r && r.view) || {};
    const failed = !r && S.failure, n = S.menu.length;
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
      ['Execution', hw ? 'Classical training, then one Sampler job' : 'Classical training, then sampling'],
      ['Circuits', `9 × ${n} qubits · 2 layers`],
      ...next,
    ].map(([k, val]) => `<div><span class="label">${k}</span><b>${val}</b></div>`).join('') +
      `<div><label class="label" for="shots">Shots: 9 × ${shots} = ${9 * shots}</label><select id="shots"${S.run && S.run.phase !== 'done' ? ' disabled' : ''}>${[16, 32, 64, 128].map((v) => `<option value="${v}"${v === S.shots ? ' selected' : ''}>${v} a preference</option>`).join('')}</select></div>`;

    const trainDone = r && r.phase !== 'queued', jobDone = r && r.phase === 'done';
    const boxes = W.map(() => `<i class="${jobDone ? 'done' : r && r.phase === 'running' ? 'now' : ''}"></i>`).join('');
    $('lane-h').textContent = hw ? `Fig. 7 — One job on ${machine}: a circuit per preference` : 'Fig. 7 — Execution: a circuit per preference';
    $('lanes').innerHTML =
      `<div class="lane"><span>train</span><div class="track"><i class="sample${trainDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>sample</span><div class="track">${boxes}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : `${9 * shots} shots`}</span></div>`;
    $('lane-note').textContent = failed ? S.failure.msg
      : !r ? 'The angles are trained on a classical computer; then one job samples the nine trained circuits.'
      : live && hw ? 'The nine circuits go to IBM Quantum in one job. A run takes a few minutes, most of it in the queue.'
      : live ? (jobDone ? `Run just now on a Qiskit simulator${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.` : 'Sent to a Qiskit simulator.')
      : hw ? 'On hardware the nine circuits go in one job, and the run takes a few minutes, most of it in the queue; this replay uses the simulator’s numbers.'
        : r.source === 'computed' ? 'This menu has no recorded run, so the page ran it here: the same training and circuits, simulated exactly, with the samples drawn in your browser.'
          : `Recorded run of the real workload with Qiskit${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.`;
    noise();
    const b = API.live ? S.budget : { runs: S.hwRuns, per_day_runs: 6, seconds: S.hwSeconds, per_day_seconds: 1800 };
    const pct = (a, z) => (a != null && z ? Math.min(100, (a / z) * 100) : 0);
    $('budget').innerHTML = S.owner && (!API.server || API.hardware)
      ? `<div class="figline" style="margin-top:14px"><span class="label">Today’s hardware budget</span><span class="label">${API.live ? 'UTC day' : 'example figures'}</span></div>
         <div class="meter rows"><span>runs</span><div class="bar"><i style="width:${pct(b && b.runs, b && b.per_day_runs)}%"></i></div><span class="num">${b ? `${b.runs} of ${b.per_day_runs}` : '—'}</span>
         <span>QPU time</span><div class="bar"><i style="width:${pct(b && b.seconds, b && b.per_day_seconds)}%"></i></div><span class="num">${b ? `${Math.round(b.seconds)} of ${b.per_day_seconds} s` : '—'}</span></div>`
      : '';
  }

  // Noise, as the paper's Fig. 1(a) shows it: for each preference, the trained circuit's average score before
  // noise, the band that the run's shots alone can move a sample's average (two standard errors), the average of
  // the run's own samples, its best sample, and a random portfolio's average.
  function noise() {
    const s = $('noise');
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 40, r: 8, t: 8, b: 26 };
    const o = done() ? S.run.outputs : null;
    if (!o) {
      s.innerHTML = `<text x="${w / 2}" y="${h / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Run it to compare</text>`;
      $('noise-key').textContent = ''; $('noise-note').textContent = ''; return;
    }
    const pw = o.per_weight, shots = S.run.shots;
    const band = pw.map((p, i) => { const d = distAt(i), e = 2 * d.sd / Math.sqrt(shots); return [p.ideal - e, p.ideal + e]; });
    $('noise-key').innerHTML = `— no noise · ░ ${shots} shots’ spread · <span style="color:var(--accent)">●</span> sampled · <span style="color:var(--accent)">–</span> best · ┄ random`;
    const above = pw.filter((p, i) => p.sampled > band[i][1]).length;
    $('noise-note').textContent = S.run.kind === 'hardware' && S.run.source === 'live'
      ? `${above} of 9 sampled averages sit above what ${shots} shots alone explain: that is the hardware’s noise. The best samples show whether good portfolios still came through.`
      : `On a simulator the sampled averages stay near the noise-free line, within about the band ${shots} shots allow. On hardware, noise lifts them toward a random portfolio’s.`;
    const ymax = Math.max(...pw.map((p) => Math.max(p.uniform, p.sampled))) * 1.1;
    const X = (i) => pad.l + (i / (LAST - 1)) * (w - pad.l - pad.r), Y = (v) => h - pad.b - (v / ymax) * (h - pad.t - pad.b);
    let out = '';
    for (const v of ticks(ymax)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 5}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${fmt(v, 1)}</text>`;
    out += `<polygon points="${band.map(([, hi], i) => `${X(i)},${Y(hi)}`).join(' ')} ${band.map(([lo], i) => `${X(i)},${Y(Math.max(0, lo))}`).reverse().join(' ')}" fill="var(--ink)" opacity="0.1"/>`;
    out += `<polyline points="${pw.map((p, i) => `${X(i)},${Y(p.uniform)}`).join(' ')}" fill="none" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    out += `<polyline points="${pw.map((p, i) => `${X(i)},${Y(p.ideal)}`).join(' ')}" fill="none" stroke="var(--ink)" stroke-width="1.5"/>`;
    pw.forEach((p, i) => {
      out += `<circle cx="${X(i)}" cy="${Y(p.sampled)}" r="4" fill="var(--accent)"/>`;
      out += `<line x1="${X(i) - 5}" x2="${X(i) + 5}" y1="${Y(p.best_sampled)}" y2="${Y(p.best_sampled)}" stroke="var(--accent)" stroke-width="2"/>`;
    });
    out += `<text x="${pad.l}" y="${h - 6}" font-size="9" fill="var(--muted)">w = 0</text><text x="${w - pad.r}" y="${h - 6}" font-size="9" text-anchor="end" fill="var(--muted)">w = 1</text>`;
    s.innerHTML = out;
  }

  // ------------------------------------------------------------------------------------------ sizes and start
  const sizer = new ResizeObserver(() => { box = { w: fig.clientWidth, h: fig.clientHeight }; draw(); });
  sizer.observe(fig);
  const panesizer = new ResizeObserver(() => panelsLive());
  panesizer.observe($('algorithm')); panesizer.observe($('backend'));

  function boot(data) {
    RECORDED = data;
    $('preset').innerHTML = RECORDED.map((r) => `<option value="${r.key}">${r.name} (${r.menu.length})</option>`).join('') + '<option value="custom" disabled>Your own menu</option>';
    const look = store.get('look');
    if (look) { document.documentElement.dataset.look = look; $('look').value = look; }
    showTab(store.get('tab') === 'backend' ? 'backend' : 'algorithm', false);
    showPart(store.get('part') || 'model');
    loadPreset('ten');
    syncMachines(); loadMachines();
    start('simulator', true);              // the opening run is a recorded one, even with a server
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
