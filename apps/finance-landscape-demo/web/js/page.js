// The page engine every page of the demo runs on: the run (recorded, computed here, or on the server), the
// presenter, the machines and the budget, the tabs, edit mode, and the Backend tab's frame. A page passes a spec: its
// model and how it is edited, its own figure and parts, its setting (shots, or a precision) and its words. The
// estimation pages (Price, Risk) get theirs through estimation.js. Copied from the portfolio-selection demo's page
// and adapted.
//
// A page's spec:
//   page, firstPreset, firstPart, parts       its name (api/PAGE/, data/PAGE.json), what it opens on, its parts
//   setting: { key, choices, fallback,        what the visitor sets besides the model: shots, or a precision
//              label(value), option(value) }
//   inputs(model)                              the workload's inputs (throws with the reason if the model is not one)
//   prepare(inputs), compute(inputs, value)    what the page works out from the inputs; a run done in the browser
//   complete(outputs), frames                  whether a run's outputs are whole; how many frames its replay has
//   valid(model)                               whether a model from the server is one this page can show
//   figure(ctx) -> { html, label }             Fig. 1
//   scrubText(ctx), doneHint(ctx)              the replay's readout; the hint once a run is shown
//   meta(model, value), editMeta(model)        Fig. 1's corner, viewing and editing
//   editable, drawEditor(ctx), change(model,   edit mode (false: the page has none): its figure; a knob, how is
//     name, how), syncKnobs(model, ctx)          { by } or { value }; the knobs' readouts
//   shows: { part: fn(ctx) }                   the page's parts
//   backendRows(ctx), lanes(ctx), noise(ctx)   the Backend tab's own rows, its execution lanes, its last figure
//   words: { idle, editing, sampling, hardware, plan, computed }
//   checks: { part: (ctx) -> [question, answer] }   a check on each part, worked out from the page; answer hidden
//   audit(ctx) -> [six answers]              "Audit this run" in the Judge part: the evidence questions but execution
//   fits: { task, steps }                     "Where this fits": the page's kind of task, and its six workflow steps
import { mountFits } from './fits.js';
import { fillAudit } from './audit.js';
import { hideCard } from './card.js';

export function run(spec) {
  const PAGE = spec.page;
  if (spec.fits) mountFits(spec.fits, PAGE);
  // What each shared control does, in plain words (a tooltip; the hint under Fig. 1 says the rest)
  const TITLES = {
    preset: spec.presetTitle || 'Pick a recorded example to show',
    simulate: 'Run this model on Qiskit’s simulator, then replay it step by step',
    hardware: 'Run this model on the chosen IBM Quantum machine: one job, within today’s budget',
    machine: 'The IBM Quantum machine to run on; least busy first',
    play: 'Replay the run step by step, or pause it',
    step: 'Drag to replay the run up to a step',
    'open-edit': 'Change the model; Cancel puts it back, Done keeps it',
    undo: 'Undo the last change', 'cancel-edit': 'Leave edit mode and put the model back', 'done-edit': 'Keep the changes',
    look: 'Change how the page looks; nothing else changes',
    'open-fits': 'Where this example fits in finance, a self-check and a glossary',
    setting: spec.settingTitle || 'What each run uses: more costs more and spreads less',
  };
  setTimeout(() => Object.entries(TITLES).forEach(([id, t]) => { const el = document.getElementById(id); if (el && !el.title) el.title = t; }), 0);
  const $ = (id) => document.getElementById(id);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const store = {                       // the look, the presenter and the machine are the app's; the rest the page's
    key(k) { return 'finance-landscape-demo.' + (['look', 'owner', 'machine'].includes(k) ? '' : PAGE + '.') + k; },
    get(k) { try { return localStorage.getItem(this.key(k)); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(this.key(k), v); } catch { /* private mode */ } },
  };

  // The page's own server, when it has one: it runs models on the service, and lets the presenter use hardware.
  // Without it (a static copy of the page) the page replays the recorded runs, and computes a changed model here.
  // server: the page's server answered. live: it can run models (it has the service's key). A page with a server
  // signs the presenter in only through it, whether or not it is live; the mock sign-in is for a copy without one.
  const API = { server: false, live: false, hardware: false, presenter: false };
  const LEAST_BUSY = 'least_busy';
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
  const SET = spec.setting;                      // what the visitor sets besides the model, and sends with it
  const LAST = spec.frames;                      // the replay's frames: 0 .. LAST - 1, then LAST, the whole run
  let RECORDED = [];
  const stored = (k, ok, fallback) => { const t = store.get(k), v = Number(t); return t !== null && t !== '' && ok(v) ? v : fallback; };
  const S = {
    model: null, preset: spec.firstPreset,
    undo: [], editing: false, before: null,
    value: stored(SET.key, (v) => SET.choices.includes(v), SET.fallback),
    run: null,                 // { kind, source, outputs, phase, view, token, machine, key, value }
    frame: -1, playing: false, timer: 0,
    owner: store.get('owner') === '1',
    hwRuns: 1, hwSeconds: 6,   // prototype: today's use of the template's budget
    budget: null, failure: null,
    machine: store.get('machine') || LEAST_BUSY, machines: null, machinesAt: 0,
  };
  const STEP_MS = 700, HW_QUEUE_MS = 2600;
  let part = spec.firstPart;

  // ------------------------------------------------------------------------------------------ the model, cached
  let MC = null;
  function cur() {
    const key = JSON.stringify(S.model);
    if (!MC || MC.key !== key) {
      const inputs = spec.inputs(S.model);
      MC = { key, inputs, prepared: spec.prepare ? spec.prepare(inputs) : null };
    }
    return MC;
  }
  function snapshot() { return { model: { ...S.model }, preset: S.preset }; }
  function remember() { S.undo.push(snapshot()); if (S.undo.length > 40) S.undo.shift(); }
  function edited() { S.preset = matchPreset(); clearRun(); syncTools(); draw(); panels(); }

  function loadPreset(key) {
    const p = RECORDED.find((r) => r.key === key);
    S.model = { ...p.model }; S.preset = key;
    clearRun(); syncTools(); draw(); panels();
  }
  function matchPreset() {
    const mine = JSON.stringify(S.model), p = RECORDED.find((r) => JSON.stringify(r.model) === mine);
    return p ? p.key : null;
  }
  function matchRecorded() {
    const mine = JSON.stringify(S.model);
    return RECORDED.find((r) => JSON.stringify(r.model) === mine && r[SET.key] === S.value);
  }

  // ------------------------------------------------------------------------------------------ the run
  const done = () => S.run && S.run.phase === 'done';
  function clearRun() {
    hideCard();
    if (S.run && S.run.timer) clearTimeout(S.run.timer);
    clearTimeout(S.timer); S.run = null; S.frame = -1; S.playing = false;
  }
  function start(kind, replay = false) {
    if (API.live && !replay) { liveStart(kind); return; }
    const rec = matchRecorded();
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: rec ? 'recorded' : 'computed', outputs: null, phase: 'queued', key: cur().key, value: S.value };
    if (kind === 'hardware') { S.hwRuns += 1; run.machine = machineName(); }
    S.run = run; syncTools(); panels(); draw();
    const finish = () => {
      if (S.run !== run) return;
      run.phase = 'done';
      if (kind === 'hardware') S.hwSeconds += 4;
      syncTools(); play(true); panels();
    };
    run.timer = setTimeout(() => {
      if (S.run !== run) return;
      run.phase = 'running'; panels();
      run.timer = setTimeout(() => {
        if (S.run !== run) return;
        run.outputs = rec ? rec.ideal : spec.compute(cur().inputs, S.value);
        run.seconds = rec ? rec.ideal.seconds : null;
        run.timer = setTimeout(finish, kind === 'hardware' ? 1500 : 300);
      }, 60);
    }, kind === 'hardware' ? HW_QUEUE_MS : 300);
  }

  // ------------------------------------------------------------------------------------------ a live run
  // Posted to the page's server, then followed: the outputs arrive together when the run has finished (one job).
  // The page sends its model; the server checks it and works out the workload's inputs, as spec.inputs() does here.
  function body() { return { model: { ...S.model }, [SET.key]: S.value }; }
  async function liveStart(kind) {
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: 'live', outputs: null, phase: 'queued', view: {}, key: cur().key, value: S.value };
    S.run = run; syncTools(); panels(); draw();
    try {
      if (kind === 'hardware') run.machine = machineName();
      const said = await api('POST', `${PAGE}/${kind === 'hardware' ? 'hardware-runs' : 'simulations'}`,
        kind === 'hardware' ? { ...body(), backend: S.machine } : body());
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
      if (kind === 'hardware' && e.status === 409) loadMachines(true);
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
    if (view.status === 'completed' && view.outputs && spec.complete(view.outputs)) {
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
  // A hardware run of this page that is going (started from another page, or before a reload): follow it.
  function resume() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', `${PAGE}/hardware-runs/current`).then((found) => {
      const m = found && found.model;
      if (!spec.valid(m) || (S.run && S.run.source === 'live' && S.run.phase !== 'done')) return;
      S.editing = false; S.model = { ...m }; S.preset = matchPreset();
      if (SET.choices.includes(found[SET.key])) S.value = found[SET.key];
      clearRun(); S.failure = null;
      const run = { kind: 'hardware', source: 'live', outputs: null, phase: 'queued', key: cur().key, value: S.value,
        view: { status: found.status, backend: found.backend }, token: found.run, machine: found.backend };
      S.run = run; syncTools(); draw(); panels(); hint('Following the hardware run that is going.', 6000); follow(run);
    }).catch(() => { /* none going */ });
  }
  function refreshBudget() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', `${PAGE}/budget`).then((b) => { S.budget = b; syncTools(); backend(); }).catch(() => { /* unknown */ });
    loadMachines();
  }

  // ------------------------------------------------------------------------------------------ the machine
  function loadMachines(fresh = false) {
    if (!S.owner) return;
    if (!API.server) { S.machines = EXAMPLE_MACHINES; syncMachines(); return; }
    if (!API.live || !API.hardware || (!fresh && S.machines && Date.now() - S.machinesAt < 60000)) return;
    S.machinesAt = Date.now();
    api('GET', `${PAGE}/machines`).then((m) => { S.machines = m.machines || []; syncMachines(); backend(); })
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
  // Frame k (0 to 3) shows the likelihood of the counts of the powers up to the k-th; the last adds the other methods.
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

  // ------------------------------------------------------------------------------------------ drawing helpers
  const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v).toFixed(2)}`;
  const whole = (v) => `$${Math.abs(v - Math.round(v)) < 1e-9 ? Math.round(v) : v.toFixed(2)}`;
  const fmt = (v, d = 2) => v.toFixed(d).replace('-', '−');
  const pct = (v, d) => `${(100 * v).toFixed(d ?? (Math.abs(v * 100 - Math.round(v * 100)) > 1e-9 ? 1 : 0))}%`;
  function ticks(max, n = 4) {
    const raw = max / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((s) => s >= raw);
    const out = []; for (let v = 0; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const say = (el, text) => { el.innerHTML = `<text x="${el.clientWidth / 2}" y="${el.clientHeight / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">${text}</text>`; };
  const tag = (x, y, text, anchor = 'start', colour = 'var(--ink)', weight = 600) =>
    `<text x="${x}" y="${y}" font-size="11" font-weight="${weight}" text-anchor="${anchor}" fill="${colour}" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${text}</text>`;
  const unit = () => (spec.unit ? spec.unit(S.model) : null);
  const ctx = { $, S, cur, done, LAST, money, whole, fmt, pct, tag, ticks, say, unit, box: () => box, hint: (m, ms) => hint(m, ms),
    refresh: () => { draw(); panelsLive(); }, store, part: () => part };

  // ------------------------------------------------------------------------------------------ Fig. 1
  const svg = $('plane');
  const fig = $('plane-fig');
  let box = { w: 600, h: 420 };
  function draw() {
    if (!S.model || box.w < 80 || box.h < 80) return;      // not loaded yet, or hidden (another view on a phone)
    if (S.editing) { drawEditor(); return; }
    const drawn = spec.figure(ctx);
    svg.innerHTML = drawn.html;
    svg.setAttribute('aria-label', drawn.label);
    $('p-meta').textContent = spec.meta(S.model, (S.run && S.run.value) || S.value);
    hintText();
  }

  // ------------------------------------------------------------------------------------------ editing the model
  function drawEditor() {
    const drawn = spec.drawEditor(ctx);
    svg.innerHTML = drawn.html;
    svg.setAttribute('aria-label', drawn.label);
    $('p-meta').textContent = spec.editMeta(S.model);
    hintText();
  }
  function knob(name, how) {
    let next;
    try { next = spec.change({ ...S.model }, name, how); } catch (e) { hint(e.message, 6000); return; }
    if (JSON.stringify(next) === JSON.stringify(S.model)) { syncKnobs(); return; }
    remember(); S.model = next; edited(); syncKnobs();
  }
  document.querySelectorAll('[data-knob]').forEach((b) => b.addEventListener('click', () =>
    knob(b.dataset.knob, b.dataset.by !== undefined ? { by: +b.dataset.by } : { value: b.dataset.value })));
  function syncKnobs() { if (S.model) spec.syncKnobs(S.model, ctx); }

  // ------------------------------------------------------------------------------------------ toolbars
  function syncTools() {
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
    $('scrub').style.visibility = done() && !S.editing && LAST > 0 ? 'visible' : 'hidden';
    $('tools-view').hidden = S.editing;
    $('tools-edit').hidden = !S.editing;
    $('editbar').hidden = !S.editing;
    $('open-edit').hidden = S.editing || spec.editable === false;
    $('open-edit').disabled = !!busy;
    fig.classList.toggle('editing', S.editing);
    syncKnobs(); who(); syncScrub();
  }
  function syncScrub() {
    const r = $('step');
    r.max = String(LAST); r.value = String(Math.max(0, S.frame));
    $('play').textContent = S.playing ? '❚❚' : '▶';
    $('play').setAttribute('aria-label', S.playing ? 'Pause' : 'Play');
    if (!done()) { $('step-out').textContent = ''; return; }
    $('step-out').textContent = spec.scrubText(ctx);
  }
  $('play').addEventListener('click', () => { if (S.playing) { S.playing = false; clearTimeout(S.timer); syncScrub(); } else play(false); });
  $('step').addEventListener('input', (ev) => {
    if (!done()) return;
    S.playing = false; clearTimeout(S.timer); S.frame = +ev.target.value;
    draw(); panelsLive(); syncScrub();
  });
  $('undo').addEventListener('click', () => {
    const u = S.undo.pop(); if (!u) return;
    Object.assign(S, u); clearRun(); syncTools(); draw(); panels();
  });
  // Edit mode keeps the last run until the model actually changes: leaving it unchanged goes back to that result.
  // Done keeps the changes; Cancel puts the model, its last result and Undo back as they were before editing.
  function openEdit() {
    if (S.run && S.run.phase !== 'done') return;
    S.before = { ...snapshot(), run: S.run, frame: S.frame, undo: S.undo.length };
    S.editing = true; S.playing = false; clearTimeout(S.timer);
    syncTools(); draw();
  }
  function closeEdit(keep) {
    if (!keep && S.before) {
      const b = S.before;
      Object.assign(S, { model: b.model, preset: b.preset, run: b.run, frame: b.frame });
      S.undo.length = Math.min(S.undo.length, b.undo);
    }
    S.before = null; S.editing = false;
    if (done() && S.frame < 0) S.frame = LAST;
    syncTools(); draw(); panels();
  }
  $('open-edit').addEventListener('click', openEdit);
  $('cancel-edit').addEventListener('click', () => closeEdit(false));
  $('done-edit').addEventListener('click', () => closeEdit(true));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && S.editing && !$('signin').open && !($('fits') && $('fits').open)) closeEdit(false); });
  $('preset').addEventListener('change', (ev) => { if (ev.target.value !== 'custom') { remember(); loadPreset(ev.target.value); } });
  $('simulate').addEventListener('click', () => start('simulator'));
  $('hardware').addEventListener('click', () => start('hardware'));
  $('target').addEventListener('change', (ev) => {        // the setting's select lives in the Backend's spec grid
    if (ev.target.id !== 'setting') return;
    S.value = +ev.target.value; store.set(SET.key, S.value); clearRun(); syncTools(); draw(); panels();
  });

  function hintText() {
    if (S.hintMsg) return;
    const W = spec.words;
    $('hint').textContent = S.editing ? W.editing
      : !S.run ? W.idle
        : S.run.phase !== 'done' ? (S.run.kind === 'hardware' ? W.hardware : W.sampling)
          : spec.doneHint(ctx);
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
    part = spec.parts.includes(name) ? name : spec.firstPart;
    document.querySelectorAll('.subtabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.part === part)));
    document.querySelectorAll('.part').forEach((a) => { a.hidden = a.dataset.part !== part; });
    store.set('part', part); draw(); panelsLive();       // Fig. 1 may draw what the open part teaches
  }
  document.querySelectorAll('.subtabs button').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.part)));
  document.querySelectorAll('.part .next').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.go)));
  $('tab-algorithm').addEventListener('click', () => showTab('algorithm'));
  $('tab-backend').addEventListener('click', () => showTab('backend'));
  document.querySelectorAll('.phone-tabs button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('look').addEventListener('change', (ev) => { document.documentElement.dataset.look = ev.target.value; store.set('look', ev.target.value); draw(); panels(); });

  // ------------------------------------------------------------------------------------------ the algorithm tab
  function panels() { panelsLive(); }
  function panelsLive() {
    if (!S.model) return;                             // the recorded runs have not loaded yet
    const own = spec.shows[part];
    if (own) own(ctx);
    if (part === 'judge' && spec.audit && spec.fits) fillAudit($('audit'), { task: spec.fits.task, answers: spec.audit(ctx), S, done });
    fillCheck();
    backend();
  }

  // A check on the part shown, worked out from the model on the page, its answer hidden until asked for. Redrawn only
  // when it changes, so a replay does not close an answer that is open.
  function fillCheck() {
    const make = spec.checks && spec.checks[part];
    if (!make) return;
    let el = $(`check-${part}`);
    if (!el) {
      const host = $(`part-${part}`);
      el = document.createElement('div'); el.id = `check-${part}`; el.className = 'check computed';
      host.insertBefore(el, host.querySelector('.next'));
    }
    const [question, answer] = make(ctx);
    const html = `<p class="label">Check · worked out from this page</p><p>${question}</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the answer</summary><p class="note">${answer}</p></details>`;
    if (el.dataset.html === html) return;
    const open = !!(el.querySelector('details') || {}).open;
    el.innerHTML = html; el.dataset.html = html;
    if (open) el.querySelector('details').open = true;
  }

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
    const value = r ? r.value : S.value;
    $('target').innerHTML = [['Backend', name], ['Status', phase], ...extra, ...spec.backendRows(ctx, hw), ...next]
      .map(([k, val]) => `<div><span class="label">${k}</span><b>${val}</b></div>`).join('') +
      `<div><label class="label" for="setting">${SET.label(value)}</label><select id="setting" title="${TITLES.setting}"${S.run && S.run.phase !== 'done' ? ' disabled' : ''}>${SET.choices.map((x) => `<option value="${x}"${x === S.value ? ' selected' : ''}>${SET.option(x)}</option>`).join('')}</select></div>`;
    const lanes = spec.lanes(ctx, { hw, machine, value, prepDone: !!(r && r.phase !== 'queued'), jobDone: !!(r && r.phase === 'done'), running: !!(r && r.phase === 'running') });
    $('lane-h').textContent = lanes.title;
    $('lanes').innerHTML = lanes.html;
    $('lane-note').textContent = failed ? S.failure.msg
      : !r ? spec.words.plan
      : live && hw ? 'The circuits go to IBM Quantum in one job. A run takes a few minutes, most of it in the queue.'
      : live ? (r.phase === 'done' ? `Run just now on a Qiskit simulator${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.` : 'Sent to a Qiskit simulator.')
      : hw ? 'On hardware the circuits go in one job, and the run takes a few minutes, most of it in the queue; this replay uses the simulator’s numbers.'
        : r.source === 'computed' ? (spec.words.computed || 'This model has no recorded run, so the page ran it here: the same circuits, simulated exactly, with the shots drawn in your browser.')
          : `Recorded run of the real workload with Qiskit${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.`;
    spec.noise(ctx);
    const b = API.live ? S.budget : { runs: S.hwRuns, per_day_runs: 6, seconds: S.hwSeconds, per_day_seconds: 1800 };
    const share = (a, z) => (a != null && z ? Math.min(100, (a / z) * 100) : 0);
    $('budget').innerHTML = S.owner && (!API.server || API.hardware)
      ? `<div class="figline" style="margin-top:14px"><span class="label">Today’s hardware budget</span><span class="label">${API.live ? 'UTC day' : 'example figures'}</span></div>
         <div class="meter rows"><span>runs</span><div class="bar"><i style="width:${share(b && b.runs, b && b.per_day_runs)}%"></i></div><span class="num">${b ? `${b.runs} of ${b.per_day_runs}` : '—'}</span>
         <span>QPU time</span><div class="bar"><i style="width:${share(b && b.seconds, b && b.per_day_seconds)}%"></i></div><span class="num">${b ? `${Math.round(b.seconds)} of ${b.per_day_seconds} s` : '—'}</span></div>`
      : '';
  }

  // ------------------------------------------------------------------------------------------ sizes and start
  const sizer = new ResizeObserver(() => { box = { w: fig.clientWidth, h: fig.clientHeight }; draw(); });
  sizer.observe(fig);
  const panesizer = new ResizeObserver(() => panelsLive());
  panesizer.observe($('algorithm')); panesizer.observe($('backend'));

  function boot(data) {
    RECORDED = data;
    $('preset').innerHTML = RECORDED.map((r) => `<option value="${r.key}">${r.name}</option>`).join('') + '<option value="custom" disabled>Your own model</option>';
    const look = store.get('look');
    if (look) { document.documentElement.dataset.look = look; $('look').value = look; }
    showTab(store.get('tab') === 'backend' ? 'backend' : 'algorithm', false);
    showPart(store.get('part') || spec.firstPart);
    loadPreset(spec.firstPreset);
    syncMachines(); loadMachines();
    start('simulator', true);              // the opening run is a recorded one, even with a server
    resume();                              // unless the presenter has a hardware run going
  }
  async function session() {
    try {
      const r = await fetch('api/session', { credentials: 'same-origin' });
      const s = r.ok ? await r.json() : null;
      if (!s || typeof s.live !== 'boolean') return;
      Object.assign(API, s, { server: true, hardware: Array.isArray(s.hardware) && s.hardware.includes(PAGE) });
      S.owner = !!API.presenter; $('signin-note').hidden = true;
      $('proto').hidden = API.live;
      refreshBudget();
    } catch { /* no server: the recorded runs */ }
  }
  Promise.all([session(), fetch(`data/${PAGE}.json`).then((r) => r.json())])
    .then(([, data]) => boot(data))
    .catch(() => { $('hint').textContent = 'The recorded runs did not load.'; });
}
