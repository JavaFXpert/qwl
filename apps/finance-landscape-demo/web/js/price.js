import * as M from './model.js';

// The Price page: the course notebook's option (its section 1.3), priced four ways, with amplitude estimation's
// counts replayed power by power. Copied from the portfolio-selection demo's page and adapted.
{
  const PAGE = 'price';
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
  const SHOTS = [64, 128, 256, 512, 1024];       // per circuit point; the job has seven
  const POINTS = M.POWERS.length + 3;            // A alone at four points, and three amplified circuits
  const LAST = M.POWERS.length;                  // frames 0 .. LAST - 1 add a power's counts; frame LAST adds the rest
  const LIMITS = { down: [40, 195], up: [45, 200], strike: [50, 200], rate: [0, 0.1] };
  let RECORDED = [];
  const stored = (k, ok, fallback) => { const t = store.get(k), v = Number(t); return t !== null && t !== '' && ok(v) ? v : fallback; };
  const S = {
    option: null, preset: 'k100',
    undo: [], editing: false, before: null,
    shots: stored('shots', (v) => SHOTS.includes(v), 256),
    run: null,                 // { kind, source, outputs, phase, view, token, machine, key, shots }
    frame: -1, playing: false, timer: 0,
    owner: store.get('owner') === '1',
    hwRuns: 1, hwSeconds: 6,   // prototype: today's use of the template's budget
    budget: null, failure: null,
    machine: store.get('machine') || LEAST_BUSY, machines: null, machinesAt: 0,
  };
  const STEP_MS = 700, HW_QUEUE_MS = 2600;
  let part = 'contract';

  // ------------------------------------------------------------------------------------------ the model, cached
  let MC = null;
  function cur() {
    const key = JSON.stringify(S.option);
    if (!MC || MC.key !== key) {
      const inputs = M.option(S.option), { scenario_qubits: n, probabilities, payoffs, bound, discount } = inputs;
      MC = { key, inputs, prepared: M.prepare(n, probabilities, payoffs, bound, discount) };
    }
    return MC;
  }
  function snapshot() { return { option: { ...S.option }, preset: S.preset }; }
  function remember() { S.undo.push(snapshot()); if (S.undo.length > 40) S.undo.shift(); }
  function edited() { S.preset = matchPreset(); clearRun(); syncTools(); draw(); panels(); }

  function loadPreset(key) {
    const p = RECORDED.find((r) => r.key === key);
    S.option = { ...p.option }; S.preset = key;
    clearRun(); syncTools(); draw(); panels();
  }
  function matchPreset() {
    const mine = JSON.stringify(S.option), p = RECORDED.find((r) => JSON.stringify(r.option) === mine);
    return p ? p.key : null;
  }
  function matchRecorded() {
    const mine = JSON.stringify(S.option);
    return RECORDED.find((r) => JSON.stringify(r.option) === mine && r.shots === S.shots);
  }

  // ------------------------------------------------------------------------------------------ the run
  const done = () => S.run && S.run.phase === 'done';
  function clearRun() {
    if (S.run && S.run.timer) clearTimeout(S.run.timer);
    clearTimeout(S.timer); S.run = null; S.frame = -1; S.playing = false;
  }
  function start(kind, replay = false) {
    if (API.live && !replay) { liveStart(kind); return; }
    const rec = matchRecorded();
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: rec ? 'recorded' : 'computed', outputs: null, phase: 'queued', key: cur().key, shots: S.shots };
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
        run.outputs = rec ? rec.ideal : M.computeRun(cur().inputs, S.shots);
        run.seconds = rec ? rec.ideal.seconds : null;
        run.timer = setTimeout(finish, kind === 'hardware' ? 1500 : 300);
      }, 60);
    }, kind === 'hardware' ? HW_QUEUE_MS : 300);
  }

  // ------------------------------------------------------------------------------------------ a live run
  // Posted to the page's server, then followed: the outputs arrive together when the run has finished (one job).
  // The page sends its option; the server checks it and works out the workload's inputs, as option() does here.
  function body() { return { option: { ...S.option }, shots: S.shots }; }    // the server works out the inputs
  async function liveStart(kind) {
    clearRun(); S.editing = false; S.failure = null;
    const run = { kind, source: 'live', outputs: null, phase: 'queued', view: {}, key: cur().key, shots: S.shots };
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
    if (view.status === 'completed' && view.outputs && Array.isArray(view.outputs.trace)) {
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
  const validOption = (o) => o && ['down', 'up', 'rate', 'strike'].every((k) => typeof o[k] === 'number') &&
    (() => { try { M.checkOption(o); return true; } catch { return false; } })();
  // A hardware run of this page that is going (started from another page, or before a reload): follow it.
  function resume() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', `${PAGE}/hardware-runs/current`).then((found) => {
      const o = found && found.model;
      if (!validOption(o) || (S.run && S.run.source === 'live' && S.run.phase !== 'done')) return;
      S.editing = false; S.option = { down: o.down, up: o.up, rate: o.rate, strike: o.strike }; S.preset = matchPreset();
      if (SHOTS.includes(found.shots)) S.shots = found.shots;
      clearRun(); S.failure = null;
      const run = { kind: 'hardware', source: 'live', outputs: null, phase: 'queued', key: cur().key, shots: S.shots,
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
  const trace = () => (done() ? S.run.outputs.trace : []);
  const seen = () => trace().slice(0, Math.min(S.frame, LAST - 1) + 1);

  // ------------------------------------------------------------------------------------------ drawing helpers
  const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(v).toFixed(2)}`;
  const whole = (v) => `$${Math.abs(v - Math.round(v)) < 1e-9 ? Math.round(v) : v.toFixed(2)}`;
  const fmt = (v, d = 2) => v.toFixed(d).replace('-', '−');
  const pct = (v) => `${(100 * v).toFixed(v * 100 % 1 ? 1 : 0)}%`;
  function ticks(max, n = 4) {
    const raw = max / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((s) => s >= raw);
    const out = []; for (let v = 0; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const say = (el, text) => { el.innerHTML = `<text x="${el.clientWidth / 2}" y="${el.clientHeight / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">${text}</text>`; };
  const tag = (x, y, text, anchor = 'start', colour = 'var(--ink)', weight = 600) =>
    `<text x="${x}" y="${y}" font-size="11" font-weight="${weight}" text-anchor="${anchor}" fill="${colour}" paint-order="stroke" stroke="var(--sheet)" stroke-width="4">${text}</text>`;

  // ------------------------------------------------------------------------------------------ Fig. 1
  const svg = $('plane');
  const fig = $('plane-fig');
  let box = { w: 600, h: 420 };
  const ROWS = [['amplified', 'Amplitude estimation'], ['ordinary', 'Ordinary sampling'], ['monte_carlo', 'Monte Carlo']];
  // The likelihood drawn over the prices in view, densely: log L(a) = sum of hits log p + misses log(1 - p), with
  // p = sin^2((2k + 1) theta) and a = sin^2 theta, scaled so its highest point in view is 1.
  function curve(rows, X, Y, lo, hi, points = 600) {
    const P = cur().prepared, ll = [];
    for (let i = 0; i <= points; i++) {
      const price = lo + ((hi - lo) * i) / points, a = Math.min(1, Math.max(0, (price * P.discount) / P.bound)), theta = Math.asin(Math.sqrt(a));
      let v = 0;
      for (const r of rows) {
        const p = Math.sin((2 * r.power + 1) * theta) ** 2;
        v += (r.hits ? r.hits * Math.log(p) : 0) + (r.shots - r.hits ? (r.shots - r.hits) * Math.log(1 - p) : 0);
      }
      ll.push([price, v]);
    }
    const top = Math.max(...ll.map(([, v]) => v).filter(Number.isFinite));
    return ll.map(([price, v]) => `${X(price).toFixed(1)},${Y(Number.isFinite(v) ? Math.exp(v - top) : 0).toFixed(1)}`).join(' ');
  }
  // The prices in view: all of them before a run; after one, where A alone's counts leave the price plausible (the
  // widest curve), with every estimate and the exact price, so each later power visibly narrows the curve.
  function view() {
    const P = cur().prepared, pmax = P.bound / P.discount;
    if (!done()) return [0, pmax];
    if (S.run.view0) return S.run.view0;
    const o = S.run.outputs, first = o.trace.slice(0, 1), { amplitudes, loglike } = M.likelihood(first, 4001);
    let top = -Infinity; for (const v of loglike) top = Math.max(top, v);
    const keep = [P.exact, o.estimate, ...o.ordinary.interval, ...o.monte_carlo.interval];
    amplitudes.forEach((a, g) => { if (loglike[g] - top > Math.log(1e-3)) keep.push((P.bound * a) / P.discount); });
    const lo = Math.min(...keep), hi = Math.max(...keep);
    const room = Math.max(0.15 * (hi - lo), 0.02 * pmax);
    S.run.view0 = [Math.max(0, lo - room), Math.min(pmax, hi + room)];
    return S.run.view0;
  }
  function spanTicks(lo, hi, n) {
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((f) => f * mag).find((x) => x >= raw);
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  function draw() {
    if (!S.option || box.w < 80 || box.h < 80) return;     // not loaded yet, or hidden (another view on a phone)
    if (S.editing) { drawEditor(); return; }
    const P = cur().prepared, w = box.w, h = box.h, [lo, hi] = view();
    const pad = { l: 16, r: 16, t: 26, b: 30 }, rowH = 26, stripH = ROWS.length * rowH + 8;
    const base = h - pad.b - stripH;                  // the likelihood sits above the strip of estimates
    const X = (v) => pad.l + ((v - lo) / (hi - lo)) * (w - pad.l - pad.r), Y = (v) => base - v * (base - pad.t - 14);
    let out = '';
    for (const v of spanTicks(lo, hi, w < 420 ? 4 : 8)) {
      out += `<line x1="${X(v)}" x2="${X(v)}" y1="${pad.t}" y2="${h - pad.b}" stroke="var(--grid)"/><text x="${X(v)}" y="${h - pad.b + 14}" font-size="10" text-anchor="middle" fill="var(--muted)">$${hi - lo < 4 ? v.toFixed(1) : v}</text>`;
    }
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${base}" y2="${base}" stroke="var(--ink)"/><line x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}" stroke="var(--ink)"/>`;
    out += `<text x="${(pad.l + w - pad.r) / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="var(--muted)">the option’s price today</text>`;
    out += `<text x="${pad.l + 2}" y="${pad.t - 10}" font-size="10" fill="var(--muted)">how well each price explains the counts</text>`;
    const rows = seen(), estimates = {};
    if (rows.length) {
      if (rows.length > 1) out += `<polyline points="${curve(rows.slice(0, -1), X, Y, lo, hi)}" fill="none" stroke="var(--muted)" stroke-width="1" stroke-dasharray="3 3"/>`;
      const pts = curve(rows, X, Y, lo, hi);
      out += `<polygon points="${X(lo)},${base} ${pts} ${X(hi)},${base}" fill="var(--accent)" opacity="0.12"/>`;
      out += `<polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
      estimates.amplified = (P.bound * M.mostLikely(rows)) / P.discount;
    } else {
      out += `<text x="${(pad.l + w - pad.r) / 2}" y="${(pad.t + base) / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">${S.run && !done() ? 'Running…' : 'Press Simulate: each amplified circuit’s counts narrow the curve'}</text>`;
    }
    const o = done() && S.frame >= LAST ? S.run.outputs : null;
    // the strip: each method's estimate, with its interval where it has one
    ROWS.forEach(([key, label], i) => {
      const top = base + 6 + i * rowH, y = top + 17;
      out += `<text x="${pad.l + 2}" y="${top + 8}" font-size="10" fill="var(--muted)">${label}</text>`;
      const at = key === 'amplified' ? estimates.amplified : o ? o[key].estimate : null;
      if (at == null) return;
      if (key !== 'amplified') {
        const [lo, hi] = o[key].interval;
        out += `<line x1="${X(lo)}" x2="${X(hi)}" y1="${y}" y2="${y}" stroke="var(--ink)" stroke-width="2"/><line x1="${X(lo)}" x2="${X(lo)}" y1="${y - 4}" y2="${y + 4}" stroke="var(--ink)"/><line x1="${X(hi)}" x2="${X(hi)}" y1="${y - 4}" y2="${y + 4}" stroke="var(--ink)"/>`;
      }
      out += `<circle cx="${X(at)}" cy="${y}" r="4.5" fill="${key === 'amplified' ? 'var(--accent)' : 'var(--ink)'}" stroke="var(--sheet)"/>`;
      const right = key === 'amplified' ? X(at) + 8 : X(o[key].interval[1]) + 6;
      out += `<text x="${right}" y="${y + 4}" font-size="10" fill="var(--ink)" paint-order="stroke" stroke="var(--sheet)" stroke-width="3">${money(at)}</text>`;
    });
    // the exact price: the answer key, used only to grade
    out += `<line x1="${X(P.exact)}" x2="${X(P.exact)}" y1="${pad.t - 2}" y2="${h - pad.b}" stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="6 4"/>`;
    out += tag(X(P.exact) + (X(P.exact) > w * 0.7 ? -6 : 6), pad.t + 8, `exact ${money(P.exact)}`, X(P.exact) > w * 0.7 ? 'end' : 'start');
    svg.innerHTML = out;
    svg.setAttribute('aria-label', describe());
    $('p-meta').textContent = `strike ${whole(S.option.strike)} · ${(S.run && S.run.shots) || S.shots} shots`;
    hintText();
  }
  function describe() {
    const P = cur().prepared;
    if (!done() || S.frame < 0) return `The exact price is ${money(P.exact)}; run it to estimate it`;
    const rows = seen(), est = (P.bound * M.mostLikely(rows)) / P.discount;
    return `After the counts of ${rows.length} of 4 circuits, the most likely price is ${money(est)}, against ${money(P.exact)} exactly`;
  }

  // ------------------------------------------------------------------------------------------ editing the model
  // Edit mode draws the model: the asset today, its two prices on the date with their weights, money in the bank,
  // the strike, and what the option pays in each scenario.
  function drawEditor() {
    const o = S.option, w = box.w, h = box.h, pad = { l: 46, r: 12, t: 22, b: 26 };
    const lo = 40, hi = 200, Y = (v) => h - pad.b - ((v - lo) / (hi - lo)) * (h - pad.t - pad.b);
    const x0 = pad.l + (w - pad.l - pad.r) * 0.12, x1 = pad.l + (w - pad.l - pad.r) * 0.62, xp = pad.l + (w - pad.l - pad.r) * 0.82;
    const p = M.riskNeutral(o.down, o.up, o.rate), bank = M.TODAY * (1 + o.rate);
    let out = '';
    for (let v = lo; v <= hi; v += 20) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 6}" y="${Y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">$${v}</text>`;
    out += `<text x="${x0}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">today</text><text x="${x1}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">on the date</text><text x="${xp}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">the option pays</text>`;
    // the strike
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(o.strike)}" y2="${Y(o.strike)}" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="6 4"/>`;
    out += tag(w - pad.r - 4, Y(o.strike) - 5, `strike ${whole(o.strike)}`, 'end', 'var(--accent)');
    // money in the bank
    out += `<line x1="${x0}" y1="${Y(M.TODAY)}" x2="${x1}" y2="${Y(bank)}" stroke="var(--muted)" stroke-dasharray="2 3"/>`;
    out += tag(x0 + 0.7 * (x1 - x0), Y(M.TODAY + 0.7 * (bank - M.TODAY)) - 5, `in the bank ${money(bank)}`, 'middle', 'var(--muted)', 400);
    for (const [price, weight, name] of [[o.up, p, 'up'], [o.down, 1 - p, 'down']]) {
      out += `<line x1="${x0}" y1="${Y(M.TODAY)}" x2="${x1}" y2="${Y(price)}" stroke="var(--ink)" stroke-width="2"/>`;
      out += tag((x0 + x1) / 2, (Y(M.TODAY) + Y(price)) / 2 + (name === 'up' ? -8 : 16), `weight ${fmt(weight, 3)}`, 'middle', 'var(--ink)', 400);
      out += `<circle cx="${x1}" cy="${Y(price)}" r="6" fill="var(--sheet)" stroke="var(--ink)" stroke-width="2"/>`;
      out += tag(x1 - 10, Y(price) + 4, `${name} ${whole(price)}`, 'end');
      const pay = M.payoff(price, o.strike);
      if (pay > 0) out += `<line x1="${xp}" x2="${xp}" y1="${Y(o.strike)}" y2="${Y(price)}" stroke="var(--accent)" stroke-width="6"/>`;
      out += tag(xp + 8, pay > 0 ? Y(price) + 4 : Y(o.strike) + (name === 'up' ? -6 : 16), `${name}: ${whole(pay)}`, 'start', pay > 0 ? 'var(--accent)' : 'var(--muted)');
    }
    out += `<circle cx="${x0}" cy="${Y(M.TODAY)}" r="6" fill="var(--ink)"/>`;
    out += tag(x0, Y(M.TODAY) - 10, `${whole(M.TODAY)}`, 'middle');
    svg.innerHTML = out;
    svg.setAttribute('aria-label', `The asset is worth $100 today and ${whole(o.down)} or ${whole(o.up)} on the date; the strike is ${whole(o.strike)}`);
    $('p-meta').textContent = `rate ${pct(o.rate)} · weights from no free money`;
    hintText();
  }
  function knob(name, by) {
    const next = { ...S.option, [name]: +(S.option[name] + by).toFixed(4) };
    const [lo, hi] = LIMITS[name];
    if (next[name] < lo - 1e-9 || next[name] > hi + 1e-9) { hint(`${name === 'rate' ? 'The rate' : 'Prices'} stay within ${name === 'rate' ? '0% and 10%' : `$${lo} and $${hi}`}.`); return; }
    try { M.checkOption(next); } catch (e) { hint(e.message, 6000); return; }
    remember(); S.option = next; edited(); syncKnobs();
  }
  document.querySelectorAll('[data-knob]').forEach((b) => b.addEventListener('click', () => knob(b.dataset.knob, +b.dataset.by)));
  function syncKnobs() {
    const o = S.option;
    $('k-strike').textContent = whole(o.strike); $('k-up').textContent = whole(o.up);
    $('k-down').textContent = whole(o.down); $('k-rate').textContent = pct(o.rate);
  }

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
    $('scrub').style.visibility = done() && !S.editing ? 'visible' : 'hidden';
    $('tools-view').hidden = S.editing;
    $('tools-edit').hidden = !S.editing;
    $('editbar').hidden = !S.editing;
    $('open-edit').hidden = S.editing;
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
    $('step-out').textContent = S.frame >= LAST ? 'All four methods' : `${M.POWERS[Math.max(0, S.frame)]} steps · ${S.frame + 1}/${LAST}`;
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
      Object.assign(S, { option: b.option, preset: b.preset, run: b.run, frame: b.frame });
      S.undo.length = Math.min(S.undo.length, b.undo);
    }
    S.before = null; S.editing = false;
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
  $('target').addEventListener('change', (ev) => {        // the shots select lives in the Backend's spec grid
    if (ev.target.id !== 'shots') return;
    S.shots = +ev.target.value; store.set('shots', S.shots); clearRun(); syncTools(); draw(); panels();
  });

  function hintText() {
    if (S.hintMsg) return;
    $('hint').textContent = S.editing
      ? 'The weights follow from the prices and the rate: they are the ones that price the asset itself at $100 today. Change the strike, the prices or the rate; the option pays what the price ends above the strike.'
      : !S.run ? 'Press Simulate to price the option four ways, or “Edit model” to change it.'
        : S.run.phase !== 'done' ? (S.run.kind === 'hardware' ? 'One job on the quantum computer: A alone, and after 1, 2 and 4 steps of amplification…' : 'Sampling the four circuits…')
          : `${describe()}. The dashed line is the exact price: it grades the estimates, never makes them.`;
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
  const PARTS = ['contract', 'price', 'circuit', 'amplify', 'estimate', 'judge'];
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
    part = PARTS.includes(name) ? name : 'contract';
    document.querySelectorAll('.subtabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.part === part)));
    document.querySelectorAll('.part').forEach((a) => { a.hidden = a.dataset.part !== part; });
    store.set('part', part); panelsLive();
  }
  document.querySelectorAll('.subtabs button').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.part)));
  document.querySelectorAll('.part .next').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.go)));
  $('tab-algorithm').addEventListener('click', () => showTab('algorithm'));
  $('tab-backend').addEventListener('click', () => showTab('backend'));
  document.querySelectorAll('.phone-tabs button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('look').addEventListener('change', (ev) => { document.documentElement.dataset.look = ev.target.value; store.set('look', ev.target.value); draw(); panels(); });

  // ------------------------------------------------------------------------------------------ the algorithm tab
  const visible = (id) => { const el = $(id); return el && el.offsetParent !== null && el.clientWidth > 0; };
  function panels() { panelsLive(); }
  function panelsLive() {
    if (!S.option) return;                            // the recorded runs have not loaded yet
    if (part === 'contract') contract();
    if (part === 'price') priceSteps();
    if (part === 'circuit') circuitPart();
    if (part === 'amplify') wave();
    if (part === 'estimate') methods();
    if (part === 'judge') judge();
    backend();
  }

  // 1. The payoff, a hockey stick, with the two scenarios on it
  function contract() {
    const o = S.option, P = cur().prepared, p = P.probabilities;
    const avgPrice = p[0] * o.down + p[1] * o.up, wrong = M.payoff(avgPrice, o.strike), right = p[0] * P.payoffs[0] + p[1] * P.payoffs[1];
    $('scen-rows').innerHTML = ['<span class="head">scenario</span><span class="head num">price on the date</span><span class="head num">payoff</span><span class="head num">weight</span>']
      .concat([['down', o.down, P.payoffs[0], p[0]], ['up', o.up, P.payoffs[1], p[1]]].map(([n, s, pay, wt]) =>
        `<span>${n}</span><span class="num">${whole(s)}</span><span class="num">${whole(pay)}</span><span class="num">${fmt(wt, 3)}</span>`)).join('');
    $('first-note').innerHTML = `Apply the payoff first, then average: ${fmt(p[0], 3)} × ${whole(P.payoffs[0])} + ${fmt(p[1], 3)} × ${whole(P.payoffs[1])} = <b>${money(right)}</b> on the date. Averaging the prices first (${money(avgPrice)}) and then the payoff would give ${money(wrong)}${Math.abs(wrong - right) > 1e-9 ? ', which is wrong' : ', the same here only by chance'}.`;
    const s = $('payoff');
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 10, b: 24 };
    const lo = Math.min(o.down, o.strike) - 20, hi = Math.max(o.up, o.strike) + 20, top = Math.max(10, M.payoff(hi, o.strike)) * 1.1;
    const X = (v) => pad.l + ((v - lo) / (hi - lo)) * (w - pad.l - pad.r), Y = (v) => h - pad.b - (v / top) * (h - pad.t - pad.b);
    let out = '';
    for (const v of ticks(top, 3)) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">$${v}</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--ink)"/>`;
    out += `<polyline points="${X(lo)},${Y(0)} ${X(o.strike)},${Y(0)} ${X(hi)},${Y(M.payoff(hi, o.strike))}" fill="none" stroke="var(--ink)" stroke-width="2"/>`;
    out += `<text x="${X(o.strike)}" y="${h - 6}" font-size="9" text-anchor="middle" fill="var(--accent)">K ${whole(o.strike)}</text>`;
    for (const [price, name] of [[o.down, 'down'], [o.up, 'up']]) {
      const pay = M.payoff(price, o.strike);
      out += `<circle cx="${X(price)}" cy="${Y(pay)}" r="5" fill="var(--accent)" stroke="var(--sheet)"/>`;
      out += tag(X(price), Y(pay) - 8, `${name} ${whole(price)} → ${whole(pay)}`, 'middle', 'var(--ink)', 500);
    }
    s.innerHTML = out;
    $('payoff-key').textContent = 'S, the price on the date →';
  }

  // 2. The exact price, step by step
  function priceSteps() {
    const o = S.option, P = cur().prepared, p = P.probabilities, bank = M.TODAY * (1 + o.rate);
    const avg = p[0] * P.payoffs[0] + p[1] * P.payoffs[1];
    const cell = (label, value, small) => `<div><span class="label">${label}</span><b>${value}</b><small>${small}</small></div>`;
    $('price-steps').innerHTML = [
      cell('Weights', `${fmt(p[0], 3)} down, ${fmt(p[1], 3)} up`, `${fmt(p[0], 3)} × ${whole(o.down)} + ${fmt(p[1], 3)} × ${whole(o.up)} = ${money(bank)} = $100 × ${fmt(1 + o.rate, 2)}: the asset priced right`),
      cell('Average payoff', money(avg), `on the date: ${fmt(p[0], 3)} × ${whole(P.payoffs[0])} + ${fmt(p[1], 3)} × ${whole(P.payoffs[1])}`),
      cell('Discount', `÷ ${fmt(1 + o.rate, 2)}`, `a dollar on the date is worth ${money(1 / (1 + o.rate))} today`),
      cell('Price today', money(P.exact), 'the exact sum: what every estimate is graded against'),
    ].join('');
  }

  // 3. The payoffs as the ancilla's probabilities, and the circuit A
  function circuitPart() {
    const P = cur().prepared, p = P.probabilities, A = P.scenario_angles;
    $('amp-rows').innerHTML = ['<span class="head">scenario</span><span class="head num">weight</span><span class="head num">payoff</span><span class="head num">reads 1</span>']
      .concat(['down', 'up'].map((n, k) => `<span>${n}</span><span class="num">${fmt(p[k], 3)}</span><span class="num">${whole(P.payoffs[k])}</span><span class="num">${whole(P.payoffs[k])}/${whole(P.bound)} = ${fmt(P.payoffs[k] / P.bound, 3)}</span>`))
      .concat([`<span><b>a</b></span><span></span><span></span><span class="num"><b>${fmt(P.a_exact, 4)}</b></span>`]).join('');
    $('circuit-note').innerHTML = `The notebook writes one controlled rotation per scenario: RY(${fmt(A.value[0], 3)}) on the ancilla when down, RY(${fmt(A.value[1], 3)}) when up. Here it is two plain rotations of ${fmt(P.value[0], 3)} and ${fmt(P.value[1], 3)} between two CNOTs (a multiplexed rotation): the same circuit, with two two-qubit gates instead of four. ${whole(P.bound)} × ${fmt(P.a_exact, 4)} = ${money(P.bound * P.a_exact)} on the date, ${money(P.exact)} today. The model is only angles, so one approved circuit runs whatever the model.`;
    const s = $('circuit');
    if (!s.clientWidth) return;
    const w = s.clientWidth, y0 = 24, y1 = 66, x0 = 64;
    const cols = 5, span = (w - x0 - 40) / cols;
    const at = (k) => x0 + span * (k + 0.5);
    let out = `<text x="0" y="${y0 + 3}" font-size="10" fill="var(--muted)">scenario</text><text x="0" y="${y1 + 3}" font-size="10" fill="var(--muted)">ancilla</text>`;
    out += `<line x1="${x0 - 6}" x2="${w - 8}" y1="${y0}" y2="${y0}" stroke="var(--ink)"/><line x1="${x0 - 6}" x2="${w - 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/>`;
    const gate = (x, y, label, sub) => `<rect x="${x - 26}" y="${y - 12}" width="52" height="24" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x}" y="${y + 1}" font-size="10" text-anchor="middle" fill="var(--ink)">${label}</text><text x="${x}" y="${y + 10}" font-size="8" text-anchor="middle" fill="var(--muted)">${sub}</text>`;
    const cx = (x) => `<line x1="${x}" x2="${x}" y1="${y0}" y2="${y1 + 8}" stroke="var(--ink)"/><circle cx="${x}" cy="${y0}" r="3.5" fill="var(--ink)"/><circle cx="${x}" cy="${y1}" r="8" fill="var(--sheet)" stroke="var(--ink)"/><line x1="${x - 8}" x2="${x + 8}" y1="${y1}" y2="${y1}" stroke="var(--ink)"/><line x1="${x}" x2="${x}" y1="${y1 - 8}" y2="${y1 + 8}" stroke="var(--ink)"/>`;
    out += gate(at(0), y0, 'RY', fmt(P.load[0], 3));
    out += gate(at(1), y1, 'RY', fmt(P.value[0], 3)) + cx(at(2)) + gate(at(3), y1, 'RY', fmt(P.value[1], 3)) + cx(at(4));
    out += `<rect x="${w - 34}" y="${y1 - 11}" width="22" height="22" fill="var(--sheet)" stroke="var(--ink)"/><path d="M${w - 30} ${y1 + 5} Q${w - 23} ${y1 - 7} ${w - 16} ${y1 + 5}" fill="none" stroke="var(--ink)"/>`;
    out += `<text x="${at(0)}" y="${y0 - 16}" font-size="9" text-anchor="middle" fill="var(--muted)">up with ${fmt(P.probabilities[1], 3)}</text>`;
    out += `<text x="${(at(1) + at(4)) / 2}" y="${y1 + 26}" font-size="9" text-anchor="middle" fill="var(--muted)">reads 1 with payoff / bound</text>`;
    s.innerHTML = out;
  }

  // 4. sin^2((2k + 1) theta): the noise-free curve, the integer steps, and the run's frequencies
  function wave() {
    const P = cur().prepared, theta = Math.asin(Math.sqrt(P.a_exact)), at = (k) => Math.sin((2 * k + 1) * theta) ** 2;
    const vals = [0, 1, 2, 3, 4].map(at);
    $('wave-note').innerHTML = `At a = ${fmt(P.a_exact, 3)}, after 1, 2 and 4 steps the ancilla reads 1 with probability ${M.POWERS.slice(1).map((k) => fmt(at(k), 2)).join(', ')}: more steps need not mean more 1s. Each step uses A twice more (A⁻¹ then A), so the circuits grow deeper; the four powers together rule out the angles that would explain one count as well.`;
    $('amp-key').innerHTML = `● noise-free · <span style="color:var(--accent)">×</span> ${done() ? 'this run' : 'run it'}`;
    const s = $('wave');
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 8, b: 24 }, kmax = 4.4;
    const X = (k) => pad.l + (k / kmax) * (w - pad.l - pad.r), Y = (v) => h - pad.b - v * (h - pad.t - pad.b);
    let out = '';
    for (const v of [0, 0.5, 1]) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${v}</text>`;
    for (let k = 0; k <= 4; k++) out += `<text x="${X(k)}" y="${h - 8}" font-size="9" text-anchor="middle" fill="var(--muted)">${k}</text>`;
    out += `<text x="${w - pad.r}" y="${h - 8}" font-size="9" text-anchor="end" fill="var(--muted)">steps k</text>`;
    const pts = Array.from({ length: 177 }, (_, i) => { const k = (i / 176) * kmax; return `${X(k).toFixed(1)},${Y(at(k)).toFixed(1)}`; }).join(' ');
    out += `<polyline points="${pts}" fill="none" stroke="var(--muted)" stroke-dasharray="3 3"/>`;
    vals.forEach((v, k) => { out += `<circle cx="${X(k)}" cy="${Y(v)}" r="4" fill="var(--ink)"/>`; });
    if (done()) for (const r of seen()) {
      const x = X(r.power), y = Y(r.hits / r.shots);
      out += `<path d="M${x - 5} ${y - 5}L${x + 5} ${y + 5}M${x + 5} ${y - 5}L${x - 5} ${y + 5}" stroke="var(--accent)" stroke-width="2.5"/>`;
    }
    s.innerHTML = out;
  }

  // 5. The four methods, and the work each took
  function methods() {
    const P = cur().prepared, o = done() ? S.run.outputs : null, n = M.POWERS.length * S.shots;
    const cell = (label, value, small) => `<div><span class="label">${label}</span><b>${value}</b><small>${small}</small></div>`;
    const iv = (x) => `${money(x.interval[0])} to ${money(x.interval[1])}`;
    $('methods').innerHTML = [
      cell('Exact sum', money(P.exact), 'each payoff times its weight, discounted: possible only with few scenarios'),
      cell('Monte Carlo', o ? money(o.monte_carlo.estimate) : '—', o ? `${o.monte_carlo.draws.toLocaleString()} random scenarios; 95%: ${iv(o.monte_carlo)}` : `${n.toLocaleString()} random scenarios, averaged`),
      cell('Ordinary sampling', o ? money(o.ordinary.estimate) : '—', o ? `A alone, ${o.ordinary.shots.toLocaleString()} shots: the fraction of 1s; 95%: ${iv(o.ordinary)}` : 'A alone, measured over and over: Monte Carlo on a quantum computer'),
      cell('Amplitude estimation', o ? money(o.estimate) : '—', o ? `${o.work.shots.toLocaleString()} shots after 0, 1, 2 and 4 steps, one likelihood over all their counts` : 'A after 0, 1, 2 and 4 steps, and one likelihood over all the counts'),
    ].join('');
    if (!o) { $('work-note').textContent = 'Run it to count the work.'; return; }
    const deepest = Math.max(...o.trace.map((r) => r.depth)), shallow = o.trace[0].depth;
    $('work-note').innerHTML = `<b>Count the work, not just the shots.</b> Both quantum methods used ${o.work.shots.toLocaleString()} shots. Ordinary sampling used A ${o.ordinary.a_calls.toLocaleString()} times; the amplified circuits used A or its inverse ${(o.work.a_calls + o.work.a_inverse_calls).toLocaleString()} times, in circuits up to ${Math.round(deepest / shallow)} times deeper (depth ${deepest} against ${shallow}). With one run of each on two scenarios, whichever lands closest says nothing about which method is better.`;
  }

  // 6. What this run showed
  function judge() {
    const P = cur().prepared, o = done() && S.frame >= LAST ? S.run.outputs : null;
    $('judge-note').innerHTML = !o ? 'Run it, and this says what the run showed.'
      : `This run: amplitude estimation ${money(o.estimate)}, ordinary sampling ${money(o.ordinary.estimate)}, Monte Carlo ${money(o.monte_carlo.estimate)}, against ${money(P.exact)} exactly. ` +
        (S.run.kind === 'hardware' && S.run.source === 'live'
          ? 'On hardware, noise pulls the amplified counts toward 1/2, and this likelihood has no noise term (as in the paper), so the deeper circuits can mislead the fit: the Backend tab’s Fig. 6 shows how far each count moved.'
          : 'On a simulator the only error is the shots’. On hardware, noise adds its own, most in the deepest circuits.');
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
    const shots = r ? r.shots : S.shots, depths = M.POWERS.map((k) => M.depth(1, k));
    $('target').innerHTML = [
      ['Backend', name], ['Status', phase], ...extra,
      ['Execution', hw ? 'Classical preparation, then one Sampler job' : 'Classical preparation, then sampling'],
      ['Circuits', `4 × 2 qubits · depth ${depths[0]} to ${depths[depths.length - 1]}`],
      ...next,
    ].map(([k, val]) => `<div><span class="label">${k}</span><b>${val}</b></div>`).join('') +
      `<div><label class="label" for="shots">Shots: ${POINTS} × ${shots} = ${(POINTS * shots).toLocaleString()}</label><select id="shots"${S.run && S.run.phase !== 'done' ? ' disabled' : ''}>${SHOTS.map((x) => `<option value="${x}"${x === S.shots ? ' selected' : ''}>${x} a circuit</option>`).join('')}</select></div>`;
    const prepDone = r && r.phase !== 'queued', jobDone = r && r.phase === 'done';
    const boxes = Array.from({ length: POINTS }, () => `<i class="${jobDone ? 'done' : r && r.phase === 'running' ? 'now' : ''}"></i>`).join('');
    $('lane-h').textContent = hw ? `Fig. 5 — One job on ${machine}: seven circuit points` : 'Fig. 5 — Execution: seven circuit points';
    $('lanes').innerHTML =
      `<div class="lane"><span>prepare</span><div class="track"><i class="sample${prepDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>sample</span><div class="track">${boxes}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : `${(POINTS * shots).toLocaleString()} shots`}</span></div>` +
      `<div class="lane"><span>estimate</span><div class="track"><i class="sample${jobDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>`;
    $('lane-note').textContent = failed ? S.failure.msg
      : !r ? 'The angles are worked out on a classical computer; one job samples A alone four times and after 1, 2 and 4 steps; a classical fit makes the estimate.'
      : live && hw ? 'The circuits go to IBM Quantum in one job. A run takes a few minutes, most of it in the queue.'
      : live ? (jobDone ? `Run just now on a Qiskit simulator${r.seconds ? `, ${r.seconds.toFixed(1)} s in all` : ''}.` : 'Sent to a Qiskit simulator.')
      : hw ? 'On hardware the circuits go in one job, and the run takes a few minutes, most of it in the queue; this replay uses the simulator’s numbers.'
        : r.source === 'computed' ? 'This model has no recorded run, so the page ran it here: the same circuits, simulated exactly, with the shots drawn in your browser.'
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

  // Noise, power by power: the ancilla's noise-free probability, the band the shots alone allow (two standard
  // errors), and the run's own frequency. A device answering at random reads 1 half the time.
  function noise() {
    const s = $('noise');
    if (!s.clientWidth) return;
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 34, r: 10, t: 8, b: 24 };
    const o = done() ? S.run.outputs : null;
    if (!o) { say(s, 'Run it to compare'); $('noise-key').textContent = ''; $('noise-note').textContent = ''; return; }
    const P = cur().prepared, theta = Math.asin(Math.sqrt(P.a_exact));
    const rows = o.trace.map((r) => {
      const ideal = Math.sin((2 * r.power + 1) * theta) ** 2, e = 2 * Math.sqrt((ideal * (1 - ideal)) / r.shots);
      return { ...r, ideal, lo: Math.max(0, ideal - e), hi: Math.min(1, ideal + e), seen: r.hits / r.shots };
    });
    const X = (i) => pad.l + ((i + 0.5) / rows.length) * (w - pad.l - pad.r), Y = (v) => h - pad.b - v * (h - pad.t - pad.b);
    let out = '';
    for (const v of [0, 0.5, 1]) out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${pad.l - 4}" y="${Y(v) + 3}" font-size="9" text-anchor="end" fill="var(--muted)">${v}</text>`;
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0.5)}" y2="${Y(0.5)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    rows.forEach((r, i) => {
      out += `<rect x="${X(i) - 10}" y="${Y(r.hi)}" width="20" height="${Math.max(1, Y(r.lo) - Y(r.hi))}" fill="var(--ink)" opacity="0.1"/>`;
      out += `<line x1="${X(i) - 12}" x2="${X(i) + 12}" y1="${Y(r.ideal)}" y2="${Y(r.ideal)}" stroke="var(--ink)" stroke-width="2"/>`;
      out += `<circle cx="${X(i)}" cy="${Y(r.seen)}" r="4.5" fill="var(--accent)"/>`;
      out += `<text x="${X(i)}" y="${h - 8}" font-size="9" text-anchor="middle" fill="var(--muted)">${r.power} step${r.power === 1 ? '' : 's'}</text>`;
    });
    s.innerHTML = out;
    $('noise-key').innerHTML = `— no noise · ░ ${rows[0].shots} shots’ spread · <span style="color:var(--accent)">●</span> measured · ┄ at random`;
    const off = rows.filter((r) => r.seen < r.lo - 1e-9 || r.seen > r.hi + 1e-9).length;
    $('noise-note').textContent = S.run.kind === 'hardware' && S.run.source === 'live'
      ? `${off} of ${rows.length} measured frequencies sit outside what the shots alone explain: that is the hardware’s noise, which pulls them toward 1/2, most in the deepest circuits.`
      : 'On a simulator each frequency stays within about the band its shots allow. On hardware, noise pulls them toward 1/2, the more the deeper the circuit.';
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
    showPart(store.get('part') || 'contract');
    loadPreset('k100');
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
  Promise.all([session(), fetch('data/price.json').then((r) => r.json())])
    .then(([, data]) => boot(data))
    .catch(() => { $('hint').textContent = 'The recorded runs did not load.'; });
}
