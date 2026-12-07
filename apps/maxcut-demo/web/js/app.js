import * as M from './model.js';

{
  const $ = (id) => document.getElementById(id);
  const svgNS = 'http://www.w3.org/2000/svg';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const store = {
    get(k) { try { return localStorage.getItem('maxcut-demo.' + k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem('maxcut-demo.' + k, v); } catch { /* private mode */ } },
  };

  // The page's own server, when it has one: it runs graphs on the service, and lets the presenter use hardware.
  // Without it (a static copy of the page) the page replays the recorded runs.
  // server: the page's server answered. live: it can run graphs (it has the service's key). A page with a server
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

  // ------------------------------------------------------------------------------------------ presets and layout
  const ring = (n, turn = 0) => Array.from({ length: n }, (_, k) => {
    const a = turn + (2 * Math.PI * k) / n - Math.PI / 2;
    return [0.5 + 0.36 * Math.cos(a), 0.5 + 0.38 * Math.sin(a)];
  });
  const LAYOUT = {
    triangle: ring(3),
    square: ring(4, Math.PI / 4),
    pentagon: ring(5),
    triangles: [[0.4, 0.32], [0.14, 0.22], [0.27, 0.78], [0.6, 0.32], [0.86, 0.22], [0.73, 0.78]],
    weighted: ring(6),
    wheel: [[0.5, 0.5], ...ring(6)],
    cube: [[0.14, 0.14], [0.86, 0.14], [0.86, 0.86], [0.14, 0.86], [0.34, 0.34], [0.66, 0.34], [0.66, 0.66], [0.34, 0.66]],
  };
  let RECORDED = [];

  // ------------------------------------------------------------------------------------------ state
  const S = {
    nodes: 5, graph: [], pos: [], preset: 'pentagon',
    undo: [], selNode: -1, selEdge: -1,
    mode: 'edit',              // edit: the graph as drawn; cut: nodes placed by the run
    editing: false,            // edit mode: the graph can be changed
    run: null,                 // { kind, source, data, arrived, phase, started, clock }
    frame: 0, target: 0, playing: false,
    owner: store.get('owner') === '1',
    shown: [],                 // positions on screen, eased toward their targets
    hwRuns: 1, hwSeconds: 288, // prototype: today's use of the template's budget
    budget: null,              // live: today's use of the template's budget, from the server
    failure: null,             // live: why the last run did not finish
    machine: store.get('machine') || LEAST_BUSY,   // the presenter's choice: a machine, or the least busy
    machines: null,            // the machines a hardware run may use now, least busy first
    machinesAt: 0,             // when they were asked for
  };
  const STEP_MS = 330, HW_STEP_MS = 1160, HW_QUEUE_MS = 1800;

  function snapshot() { return { nodes: S.nodes, graph: S.graph.map((e) => e.slice()), pos: S.pos.map((p) => p.slice()), preset: S.preset }; }
  function remember() { S.undo.push(snapshot()); if (S.undo.length > 40) S.undo.shift(); }
  function edited() { S.preset = null; clearRun(); syncTools(); draw(); panels(); }

  function loadPreset(key) {
    const p = RECORDED.find((r) => r.key === key);
    S.nodes = p.nodes; S.graph = p.graph.map((e) => e.slice()); S.pos = LAYOUT[key].map((q) => q.slice());
    S.preset = key; S.selNode = -1; S.selEdge = -1; clearRun();
    S.shown = [];
    syncTools(); draw(); panels();
  }

  function matchRecorded() {
    const norm = (g) => g.map(([i, j, w]) => [Math.min(i, j), Math.max(i, j), w ?? 1].join(',')).sort().join(';');
    const mine = norm(S.graph);
    return RECORDED.find((r) => r.nodes === S.nodes && norm(r.graph) === mine);
  }

  // ------------------------------------------------------------------------------------------ the run, frame by frame
  const steps = () => S.run ? S.run.data.steps : [];
  const W = () => M.totalWeight(S.graph);
  function bestIndex() {
    const st = steps(); let b = 0;
    st.forEach((s, i) => { if (s.value < st[b].value) b = i; });
    return b;
  }
  function leanAt(k) {                          // k in 0..n-1 is a step; k = n is the answer
    const st = steps();
    if (!st.length) return null;
    if (k >= st.length) {
      const side1 = new Set(S.run.data.outputs.partition[1]);
      return Array.from({ length: S.nodes }, (_, i) => (side1.has(i) ? 1 : 0));
    }
    return M.leanings(st[Math.max(0, Math.min(st.length - 1, k))].x);
  }
  function leanFrame(f) {
    const a = Math.floor(f), b = Math.min(a + 1, maxFrame()), t = f - a;
    const pa = leanAt(a), pb = leanAt(b);
    if (!pa) return null;
    return pa.map((v, i) => v + (pb[i] - v) * t);
  }
  const maxFrame = () => (S.run ? (S.run.arrived >= steps().length && S.run.phase === 'done' ? steps().length : Math.max(0, S.run.arrived - 1)) : 0);
  const expectedAt = (k) => W() / 2 - steps()[k].value;

  function clearRun() {
    if (S.run && S.run.timer) clearTimeout(S.run.timer);
    S.run = null; S.mode = 'edit'; S.frame = 0; S.target = 0; S.playing = false;
  }

  function start(kind, replay = false) {
    if (!S.graph.length) { hint('Add at least one edge first.'); return; }
    if (API.live && !replay) { liveStart(kind); return; }
    const rec = matchRecorded();
    const data = rec ? rec.ideal : M.standIn(S.nodes, S.graph);
    clearRun(); S.editing = false;
    S.run = { kind, source: rec ? 'recorded' : 'standin', data, arrived: 0, phase: 'queued', t0: performance.now(), log: [] };
    S.selNode = -1; S.selEdge = -1; closePop();
    if (kind === 'hardware') { S.hwRuns += 1; S.run.machine = machineName(); }
    syncTools(); panels(); draw();
    const n = data.steps.length;
    if (kind === 'simulator') {
      S.run.timer = setTimeout(() => {
        S.run.phase = 'running'; panels();
        S.run.timer = setTimeout(() => {
          S.run.arrived = n; S.run.phase = 'done'; S.mode = 'cut'; S.frame = 0;
          syncTools(); play(true); panels();
        }, 900);
      }, 500);
    } else {
      S.run.timer = setTimeout(() => {
        S.run.phase = 'running'; S.mode = 'cut'; S.frame = 0; syncTools();
        const next = () => {
          S.run.arrived += 1;
          S.target = S.run.arrived - 1; S.playing = true; kick();
          if (S.run.arrived < n) S.run.timer = setTimeout(next, HW_STEP_MS);
          else S.run.timer = setTimeout(() => {
            S.run.phase = 'done'; S.hwSeconds += 288; S.target = n; S.playing = true; kick(); panels();
          }, HW_STEP_MS * 1.4);
          panels(); syncScrub();
        };
        next();
      }, HW_QUEUE_MS);
    }
  }

  // ------------------------------------------------------------------------------------------ a live run
  // Posted to the page's server, then followed: a simulation's steps arrive together when it has finished; a
  // hardware run's arrive one by one, each an IBM Quantum job.
  async function liveStart(kind) {
    clearRun(); S.editing = false; S.selNode = -1; S.selEdge = -1; S.failure = null; closePop();
    const run = { kind, source: 'live', data: { steps: [], outputs: null }, arrived: 0, phase: 'queued', view: {} };
    S.run = run; syncTools(); panels(); draw();
    try {
      const graph = { nodes: S.nodes, graph: S.graph.map((e) => e.slice()) };
      if (kind === 'hardware') run.machine = machineName();
      const said = await api('POST', kind === 'hardware' ? 'hardware-runs' : 'simulations',
        kind === 'hardware' ? { ...graph, backend: S.machine } : graph);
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
    run.view = view; run.data.steps = view.steps || [];
    const n = run.data.steps.length;
    if (view.status === 'completed' && view.outputs) {
      run.data.outputs = view.outputs; run.arrived = n; run.phase = 'done'; S.mode = 'cut';
      if (run.kind === 'hardware') { S.target = n; S.playing = true; kick(); refreshBudget(); } else play(true);
      syncTools(); panels(); return;
    }
    if (['completed', 'failed', 'interrupted'].includes(view.status)) { failRun(view.error || 'The run ended without an answer.'); return; }
    if (view.status === 'running' || n) run.phase = 'running';
    if (run.kind === 'hardware' && n > run.arrived) {
      run.arrived = n; S.mode = 'cut'; S.target = n - 1; S.playing = true; kick(); syncTools();
    }
    panels(); syncScrub();
  }
  function failRun(msg) {
    S.failure = { kind: S.run ? S.run.kind : 'simulator', msg, machine: S.run && ((S.run.view || {}).backend || S.run.machine) };
    clearRun(); syncTools(); draw(); panels(); hint(msg, 9000);
  }
  // A hardware run that is going (started from another page, or before a reload): follow it, with its graph.
  function resume() {
    if (!API.live || !S.owner || !API.hardware) return;
    api('GET', 'hardware-runs/current').then((found) => {
      const g = found && found.inputs;
      if (!g || !Array.isArray(g.graph) || (S.run && S.run.source === 'live' && S.run.phase !== 'done')) return;
      S.editing = false; S.nodes = g.nodes; S.graph = g.graph.map((e) => e.slice());
      const rec = matchRecorded();
      S.preset = rec ? rec.key : null; S.pos = (rec ? LAYOUT[rec.key] : ring(g.nodes)).map((q) => q.slice()); S.shown = [];
      clearRun(); S.failure = null;
      const run = { kind: 'hardware', source: 'live', data: { steps: [], outputs: null }, arrived: 0, phase: 'queued',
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
  function machineName() {          // the machine a run would use now, as far as the page knows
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
  const narrow = matchMedia('(max-width: 600px)');     // a phone: the machine it picks is on the Backend tab
  narrow.addEventListener('change', syncMachines);
  $('machine').addEventListener('change', (ev) => { S.machine = ev.target.value; store.set('machine', S.machine); backend(); });
  $('machine').addEventListener('focus', () => loadMachines());

  function play(fromStart) {
    if (!S.run) return;
    if (fromStart || S.frame >= maxFrame()) S.frame = 0;
    S.target = maxFrame(); S.playing = true; kick();
  }

  // ------------------------------------------------------------------------------------------ drawing the graph
  const svg = $('graph');
  const fig = $('graph-fig');
  let box = { w: 600, h: 420 };
  const PAD = 46;

  const padTop = () => (S.editing ? 70 : PAD);          // room for the editing bar
  function home(i) { const [x, y] = S.pos[i]; return [PAD + x * (box.w - 2 * PAD), padTop() + y * (box.h - padTop() - PAD)]; }
  // In the cut view a node's x follows how far it leans to a side; as it becomes sure of its side it also
  // takes its own row in that side's column (zigzagged, so edges inside a side stay visible).
  function targets() {
    const p = S.mode === 'cut' ? leanFrame(S.frame) : null;
    if (!p) return S.pos.map((_, i) => home(i));
    const cx = box.w / 2, D = Math.min(box.w * 0.32, 280), top = PAD, span = box.h - 2 * PAD;
    const slot = new Array(p.length);
    for (const side of [0, 1]) {
      const mine = p.map((v, i) => i).filter((i) => (p[i] > 0.5 ? 1 : 0) === side).sort((a, b) => home(a)[1] - home(b)[1]);
      mine.forEach((i, k) => { slot[i] = { y: top + ((k + 0.5) / mine.length) * span, k }; });
    }
    return p.map((v, i) => {
      const [hx, hy] = home(i), c = Math.abs(2 * v - 1), s = slot[i];
      const zig = (s.k % 2 ? 1 : -1) * 0.16 * D * c;
      return [cx + (2 * v - 1) * D + (hx - cx) * 0.16 * (1 - c) + zig, hy + (s.y - hy) * c];
    });
  }
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  function draw() {
    const T = targets();
    if (S.shown.length !== T.length) S.shown = T.map((t) => t.slice());
    const p = S.mode === 'cut' ? leanFrame(S.frame) : null;
    const square = css('--node') === 'square';
    const R = box.w < 420 ? 15 : 18;
    const showW = S.editing || S.graph.some((e) => (e[2] ?? 1) !== 1);
    let out = '';
    if (p) {
      const cx = box.w / 2;
      out += `<line x1="${cx}" y1="10" x2="${cx}" y2="${box.h - 10}" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="7 5"/>`;
      out += `<text x="14" y="${box.h - 14}" font-size="11" fill="var(--muted)" style="text-transform:var(--label-case);letter-spacing:var(--label-track)">Side 0</text><text x="${box.w - 14}" y="${box.h - 14}" font-size="11" fill="var(--muted)" text-anchor="end" style="text-transform:var(--label-case);letter-spacing:var(--label-track)">Side 1</text>`;
    }
    S.graph.forEach(([i, j, w = 1], k) => {
      const [x1, y1] = S.shown[i], [x2, y2] = S.shown[j];
      const q = p ? p[i] * (1 - p[j]) + p[j] * (1 - p[i]) : 0;
      const sw = 1.5 + Math.min(w, 5) * 0.9;
      const sel = k === S.selEdge;
      out += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${sel ? 'var(--accent)' : 'var(--uncut)'}" stroke-width="${sw}" stroke-linecap="round"${p ? ' stroke-dasharray="3 4"' : ''}/>`;
      if (p) out += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--cut)" stroke-width="${sw + 0.5}" stroke-linecap="round" opacity="${q.toFixed(3)}"/>`;
      if (showW) {
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        out += `<text x="${mx}" y="${my + 4}" font-size="11" text-anchor="middle" fill="var(--muted)" paint-order="stroke" stroke="var(--sheet)" stroke-width="5">${w}</text>`;
      }
      if (S.editing) out += `<line class="edge-hit" data-edge="${k}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="transparent" stroke-width="22"/>`;
    });
    S.shown.forEach(([x, y], i) => {
      const lean = p ? p[i] : 0;
      const sel = i === S.selNode;
      const shape = (fill, extra = '') => square
        ? `<rect x="${x - R}" y="${y - R}" width="${2 * R}" height="${2 * R}" fill="${fill}" ${extra}/>`
        : `<circle cx="${x}" cy="${y}" r="${R}" fill="${fill}" ${extra}/>`;
      out += `<g class="node" data-node="${i}">`;
      out += shape('var(--side0)', `stroke="${sel ? 'var(--accent)' : 'var(--ink)'}" stroke-width="${sel ? 3 : 2}"`);
      if (p) out += shape('var(--side1)', `opacity="${lean.toFixed(3)}"`);
      out += `<text x="${x}" y="${y + 5}" font-size="14" font-weight="600" text-anchor="middle" fill="${lean > 0.5 ? 'var(--side1-ink)' : 'var(--side0-ink)'}">${i}</text></g>`;
    });
    svg.innerHTML = out;
    svg.setAttribute('aria-label', describe(p));
    $('g-meta').textContent = `${S.nodes} nodes · ${S.graph.length} edges · weight ${W()}`;
    hintText(p);
  }

  function describe(p) {
    if (!p) return `A graph of ${S.nodes} nodes and ${S.graph.length} edges`;
    const side1 = p.map((v, i) => (v > 0.5 ? i : -1)).filter((i) => i >= 0);
    const sure = p.every((v) => v < 0.02 || v > 0.98);
    return `${side1.length ? 'Nodes ' + side1.join(', ') : 'No node'} ${sure ? 'on' : 'leaning to'} side 1, the rest ${sure ? 'on' : 'to'} side 0`;
  }

  // easing loop: runs while anything moves, then stops
  let raf = 0, last = 0;
  function kick() { if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); } }
  function tick(now) {
    const dt = Math.min(64, now - last); last = now;
    if (S.playing) {
      const pace = S.run && S.run.kind === 'hardware' && S.run.phase !== 'done' ? HW_STEP_MS * 0.6 : STEP_MS;
      S.frame = reduced ? S.target : Math.min(S.target, S.frame + dt / pace);
      if (S.frame >= S.target) { S.frame = S.target; S.playing = S.run && S.run.phase !== 'done' && S.run.kind === 'hardware'; }
      syncScrub(); panelsLive();
    }
    const T = targets();
    let moving = false;
    if (S.shown.length !== T.length) S.shown = T.map((t) => t.slice());
    S.shown = S.shown.map(([x, y], i) => {
      const [tx, ty] = T[i];
      if (reduced) return [tx, ty];
      const nx = x + (tx - x) * Math.min(1, dt / 90), ny = y + (ty - y) * Math.min(1, dt / 90);
      if (Math.abs(nx - tx) > 0.3 || Math.abs(ny - ty) > 0.3) moving = true;
      return [nx, ny];
    });
    draw();
    raf = moving || S.playing ? requestAnimationFrame(tick) : 0;
  }

  const sizer = new ResizeObserver(() => { box = { w: fig.clientWidth, h: fig.clientHeight }; S.shown = []; draw(); drawChart(); drawCircuit(); });
  sizer.observe(fig);
  const panesizer = new ResizeObserver(() => { drawChart(); drawCircuit(); });
  panesizer.observe($('chart').parentElement);

  // ------------------------------------------------------------------------------------------ editing
  function point(ev) { const r = svg.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; }
  function toNorm([x, y]) {
    return [Math.max(0, Math.min(1, (x - PAD) / (box.w - 2 * PAD))), Math.max(0, Math.min(1, (y - padTop()) / (box.h - padTop() - PAD)))];
  }
  let press = null;
  svg.addEventListener('pointerdown', (ev) => {
    const nodeEl = ev.target.closest('[data-node]'), edgeEl = ev.target.closest('[data-edge]');
    press = { at: point(ev), node: nodeEl ? +nodeEl.dataset.node : -1, edge: edgeEl ? +edgeEl.dataset.edge : -1, moved: false, saved: false };
    if (press.node >= 0 && S.editing) svg.setPointerCapture(ev.pointerId);
  });
  svg.addEventListener('pointermove', (ev) => {
    if (!press || press.node < 0 || !S.editing) return;
    const at = point(ev);
    if (!press.moved && Math.hypot(at[0] - press.at[0], at[1] - press.at[1]) < 6) return;
    if (!press.saved) { remember(); press.saved = true; }
    press.moved = true;
    S.pos[press.node] = toNorm(at); S.shown[press.node] = at; closePop(); draw();
  });
  svg.addEventListener('pointerup', (ev) => {
    const p = press; press = null;
    if (!p || p.moved) { syncTools(); return; }
    if (!S.editing) { hint('Press “Edit graph” to change the graph.'); return; }
    if (p.node >= 0) return tapNode(p.node);
    if (p.edge >= 0) return tapEdge(p.edge);
    if (S.selNode >= 0 || S.selEdge >= 0) { S.selNode = -1; S.selEdge = -1; closePop(); draw(); return; }
    addNode(toNorm(point(ev)));
  });

  function tapNode(i) {
    S.selEdge = -1;
    if (S.selNode < 0) { S.selNode = i; openNodePop(i); }
    else if (S.selNode === i) { S.selNode = -1; closePop(); }
    else { toggleEdge(S.selNode, i); S.selNode = -1; closePop(); }
    draw();
  }
  function tapEdge(k) { S.selNode = -1; S.selEdge = k; openEdgePop(k); draw(); }

  function toggleEdge(a, b) {
    remember();
    const k = S.graph.findIndex(([i, j]) => (i === a && j === b) || (i === b && j === a));
    if (k >= 0) S.graph.splice(k, 1); else S.graph.push([Math.min(a, b), Math.max(a, b)]);
    edited();
  }
  function addNode(at) {
    if (S.nodes >= M.MAX_NODES) { hint(`At most ${M.MAX_NODES} nodes: each is a qubit, and the hardware runs are approved for 3 to 8.`); return; }
    remember();
    S.pos.push(at || freeSpot()); S.nodes += 1; S.shown = [];
    edited();
  }
  function removeNode(i) {
    if (S.nodes <= M.MIN_NODES) { hint(`At least ${M.MIN_NODES} nodes.`); return; }
    remember();
    S.graph = S.graph.filter(([a, b]) => a !== i && b !== i).map(([a, b, w]) => {
      const e = [a > i ? a - 1 : a, b > i ? b - 1 : b]; if (w !== undefined) e.push(w); return e;
    });
    S.pos.splice(i, 1); S.nodes -= 1; S.selNode = -1; S.shown = []; closePop();
    edited();
  }
  function freeSpot() {
    let best = [0.5, 0.5], far = -1;
    for (let k = 0; k < 24; k++) {
      const a = (2 * Math.PI * k) / 24, c = [0.5 + 0.42 * Math.cos(a), 0.5 + 0.42 * Math.sin(a)];
      const d = Math.min(...S.pos.map(([x, y]) => Math.hypot(x - c[0], y - c[1])));
      if (d > far) { far = d; best = c; }
    }
    return best;
  }

  const pop = $('edge-pop');
  function placePop(x, y) {
    pop.hidden = false;
    const w = pop.offsetWidth, h = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(box.w - w - 8, x - w / 2)) + 'px';
    pop.style.top = (y + 26 + h < box.h ? y + 26 : Math.max(8, y - h - 26)) + 'px';
  }
  function openEdgePop(k) {
    const w = S.graph[k][2] ?? 1;
    pop.innerHTML = '<span class="label">Weight</span><div class="seg">' +
      [1, 2, 3, 4, 5].map((v) => `<button class="btn" data-w="${v}" aria-pressed="${v === w}">${v}</button>`).join('') +
      '</div><button class="btn ghost" data-del="1">Remove edge</button>';
    const [i, j] = S.graph[k];
    placePop((S.shown[i][0] + S.shown[j][0]) / 2, (S.shown[i][1] + S.shown[j][1]) / 2);
  }
  function openNodePop(i) {
    pop.innerHTML = `<span class="label">Node ${i}</span><span class="note">tap another node to connect</span><button class="btn ghost" data-rm="${i}">Remove node</button>`;
    placePop(S.shown[i][0], S.shown[i][1]);
  }
  function closePop() { pop.hidden = true; }
  pop.addEventListener('click', (ev) => {
    const b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.w) { remember(); const e = S.graph[S.selEdge]; e[2] = +b.dataset.w; if (e[2] === 1) e.length = 2; edited(); openEdgePop(S.selEdge); }
    if (b.dataset.del) { const [a, c] = S.graph[S.selEdge]; S.selEdge = -1; closePop(); toggleEdge(a, c); }
    if (b.dataset.rm) removeNode(+b.dataset.rm);
  });

  // ------------------------------------------------------------------------------------------ toolbars
  function syncTools() {
    $('count').textContent = `${S.nodes} nodes`;
    $('fewer').disabled = S.nodes <= M.MIN_NODES;
    $('more').disabled = S.nodes >= M.MAX_NODES;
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
    $('scrub').style.visibility = S.mode === 'cut' ? 'visible' : 'hidden';
    $('tools-view').hidden = S.editing;
    $('tools-edit').hidden = !S.editing;
    $('editbar').hidden = !S.editing;
    $('open-edit').hidden = S.editing;
    $('open-edit').disabled = !!busy;
    fig.classList.toggle('editing', S.editing);
    who();
    syncScrub();
  }
  function syncScrub() {
    const n = steps().length;
    const r = $('step');
    r.max = String(n || 30); r.value = String(Math.round(S.frame));
    const k = Math.round(S.frame);
    $('play').textContent = S.playing ? '❚❚' : '▶';
    $('play').setAttribute('aria-label', S.playing ? 'Pause' : 'Play');
    if (!S.run || !n) { $('step-out').textContent = ''; return; }
    $('step-out').textContent = k >= n ? `Answer · cut ${fmt(S.run.data.outputs.cut)}` : `Step ${k + 1}/${n} · cut ≈ ${expectedAt(k).toFixed(2)}`;
  }
  $('play').addEventListener('click', () => { if (S.playing) { S.playing = false; syncScrub(); } else play(false); });
  $('step').addEventListener('input', (ev) => { S.playing = false; S.frame = Math.min(+ev.target.value, maxFrame()); kick(); syncScrub(); panelsLive(); });
  $('fewer').addEventListener('click', () => removeNode(S.nodes - 1));
  $('more').addEventListener('click', () => addNode());
  $('undo').addEventListener('click', () => {
    const u = S.undo.pop(); if (!u) return;
    Object.assign(S, u); S.selNode = -1; S.selEdge = -1; S.shown = []; closePop(); clearRun(); syncTools(); draw(); panels();
  });
  // Edit mode keeps the last run until the graph actually changes: leaving it unchanged goes back to that result.
  // Done keeps the changes; Cancel puts the graph, its last result and Undo back as they were before editing.
  function openEdit() {
    if (S.run && S.run.phase !== 'done') return;
    S.before = { ...snapshot(), run: S.run, undo: S.undo.length };
    S.editing = true; S.mode = 'edit'; S.playing = false;
    syncTools(); kick(); draw();
  }
  function closeEdit(keep) {
    if (!keep && S.before) {
      const b = S.before;
      Object.assign(S, { nodes: b.nodes, graph: b.graph, pos: b.pos, preset: b.preset, run: b.run });
      S.undo.length = Math.min(S.undo.length, b.undo); S.shown = [];
    }
    S.before = null; S.editing = false; S.selNode = -1; S.selEdge = -1; closePop();
    S.mode = S.run && S.run.phase !== 'queued' ? 'cut' : 'edit';
    if (S.mode === 'cut') S.frame = maxFrame();
    syncTools(); kick(); draw(); panels();
  }
  $('open-edit').addEventListener('click', openEdit);
  $('cancel-edit').addEventListener('click', () => closeEdit(false));
  $('done-edit').addEventListener('click', () => closeEdit(true));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && S.editing && !$('signin').open) closeEdit(false); });
  $('preset').addEventListener('change', (ev) => { if (ev.target.value !== 'custom') { remember(); loadPreset(ev.target.value); } });
  $('simulate').addEventListener('click', () => start('simulator'));
  $('hardware').addEventListener('click', () => start('hardware'));

  function hintText(p) {
    if (S.hintMsg) return;
    $('hint').textContent = p ? describe(p) + '.'
      : !S.editing ? 'Press Simulate to find this graph’s cut, or “Edit graph” to change it.'
        : S.selNode >= 0 ? 'Tap another node to connect or disconnect it.'
          : 'Tap space to add a node · tap two nodes to join them · tap an edge for its weight · drag to move.';
  }
  function hint(msg, ms = 3200) { S.hintMsg = msg; $('hint').textContent = msg; clearTimeout(hint.t); hint.t = setTimeout(() => { S.hintMsg = null; draw(); }, ms); }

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
    if (!ok) return;                                     // Cancel closes the dialog
    ev.preventDefault();                                 // it stays open until the server agrees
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
    if (phone && document.body.dataset.view !== 'graph') setView(name);
    store.set('tab', name);
  }
  function setView(v) {
    document.body.dataset.view = v;
    document.querySelectorAll('.phone-tabs button').forEach((b) => (b.dataset.view === v ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
    if (v !== 'graph') showTab(v, false);
    drawChart(); drawCircuit();
  }
  function showPart(name) {
    document.querySelectorAll('.subtabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.part === name)));
    document.querySelectorAll('.part').forEach((a) => { a.hidden = a.dataset.part !== name; });
    store.set('part', name); drawChart(); drawCircuit();
  }
  document.querySelectorAll('.subtabs button').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.part)));
  document.querySelectorAll('.part .next').forEach((b) => b.addEventListener('click', () => showPart(b.dataset.go)));
  $('tab-algorithm').addEventListener('click', () => { showTab('algorithm'); drawChart(); drawCircuit(); });
  $('tab-backend').addEventListener('click', () => showTab('backend'));
  document.querySelectorAll('.phone-tabs button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
  $('look').addEventListener('change', (ev) => { document.documentElement.dataset.look = ev.target.value; store.set('look', ev.target.value); draw(); drawChart(); drawCircuit(); });

  // ------------------------------------------------------------------------------------------ the algorithm tab
  const fmt = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(2));
  const currentStep = () => Math.min(Math.round(S.frame), Math.max(0, steps().length - 1));

  function panels() { terms(); panelsLive(); backend(); }
  function panelsLive() { dist(); answer(); drawChart(); drawCircuit(); if (S.run && S.run.kind === 'hardware') backend(); }

  function terms() {
    $('terms').innerHTML = S.graph.map(([i, j, w = 1]) => `<span>${fmt(w / 2)}·Z${sub(i)}Z${sub(j)}</span>`).join('') +
      `<span>W = ${fmt(W())}</span>`;
  }
  const sub = (n) => String(n).split('').map((d) => '₀₁₂₃₄₅₆₇₈₉'[d]).join('');

  function angles() {
    if (!S.run || !steps().length) return null;
    const k = Math.round(S.frame);
    return steps()[k >= steps().length ? bestIndex() : k].x;
  }

  function drawCircuit() {
    const s = $('circuit'); if (!s.clientWidth) return;
    const n = S.nodes, rowH = 26, top = 16;
    s.parentElement.style.height = (top * 2 + rowH * n) + 'px';
    const Wd = s.clientWidth, x = angles();
    const p = x ? M.leanings(x) : null;
    let out = '';
    for (let i = 0; i < n; i++) {
      const y = top + i * rowH + rowH / 2;
      out += `<text x="0" y="${y + 4}" font-size="12" fill="var(--muted)">q${sub(i)}</text>`;
      out += `<line x1="30" y1="${y}" x2="${Wd - 70}" y2="${y}" stroke="var(--ink)" stroke-width="1"/>`;
      out += `<rect x="54" y="${y - 10}" width="120" height="20" fill="var(--sheet)" stroke="var(--ink)"/>`;
      out += `<text x="114" y="${y + 4}" font-size="12" text-anchor="middle" fill="var(--ink)">RY(${x ? x[i].toFixed(2) : 'θ' + sub(i)})</text>`;
      out += `<rect x="${Wd - 110}" y="${y - 10}" width="30" height="20" fill="var(--sheet)" stroke="var(--ink)"/>`;
      out += `<path d="M${Wd - 104} ${y + 5} A 9 9 0 0 1 ${Wd - 86} ${y + 5} M${Wd - 95} ${y + 5} L${Wd - 89} ${y - 6}" fill="none" stroke="var(--ink)"/>`;
      out += `<text x="${Wd}" y="${y + 4}" font-size="12" text-anchor="end" fill="${p && p[i] > 0.5 ? 'var(--cut)' : 'var(--muted)'}">${p ? 'P₁ ' + p[i].toFixed(2) : ''}</text>`;
    }
    s.innerHTML = out;
  }

  function drawChart() {
    const s = $('chart'); if (!s.clientWidth) return;
    const Wd = s.clientWidth, H = s.clientHeight, L = 34, Rm = 12, T = 12, B = 26;
    const st = steps(), largest = S.run && S.run.data.outputs ? S.run.data.outputs.largest_cut : M.largestCut(S.nodes, S.graph);
    const hi = Math.ceil(largest + 0.5), lo = Math.max(0, Math.floor(Math.min(W() / 2, ...st.map((_, k) => expectedAt(k))) - 0.5));
    const n = st.length || 30;
    const X = (k) => L + (k * (Wd - L - Rm)) / Math.max(1, n - 1), Y = (v) => T + ((hi - v) / (hi - lo)) * (H - T - B);
    let out = '';
    const ticks = [];
    for (let v = lo; v <= hi; v += Math.max(1, Math.round((hi - lo) / 4))) ticks.push(v);
    for (const v of ticks) out += `<line x1="${L}" x2="${Wd - Rm}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${L - 6}" y="${Y(v) + 4}" font-size="11" text-anchor="end" fill="var(--muted)">${v}</text>`;
    out += `<line x1="${L}" x2="${Wd - Rm}" y1="${Y(largest)}" y2="${Y(largest)}" stroke="var(--ink)" stroke-dasharray="4 4"/>`;
    out += `<text x="${Wd - Rm}" y="${Y(largest) - 6}" font-size="11" text-anchor="end" fill="var(--ink)">largest cut ${fmt(largest)}</text>`;
    out += `<line x1="${L}" x2="${Wd - Rm}" y1="${H - B}" y2="${H - B}" stroke="var(--ink)"/>`;
    out += `<text x="${L}" y="${H - 8}" font-size="11" fill="var(--muted)">1</text><text x="${Wd - Rm}" y="${H - 8}" font-size="11" text-anchor="end" fill="var(--muted)">${n}</text><text x="${(L + Wd) / 2}" y="${H - 8}" font-size="11" text-anchor="middle" fill="var(--muted)">step</text>`;
    if (st.length && S.run.arrived) {
      const upto = Math.min(S.run.arrived, st.length);
      const pts = st.slice(0, upto).map((_, k) => `${X(k).toFixed(1)},${Y(expectedAt(k)).toFixed(1)}`).join(' ');
      out += `<polyline points="${pts}" fill="none" stroke="var(--trace)" stroke-width="2" stroke-linejoin="round"/>`;
      const k = currentStep();
      if (k < upto) out += `<circle cx="${X(k)}" cy="${Y(expectedAt(k))}" r="4.5" fill="var(--paper)" stroke="var(--trace)" stroke-width="2"/>`;
    } else {
      out += `<text x="${(L + Wd) / 2}" y="${H / 2}" font-size="12" text-anchor="middle" fill="var(--muted)">Run it to draw the search</text>`;
    }
    s.innerHTML = out;
  }

  function dist() {
    const x = angles();
    if (!x) { $('dist').innerHTML = '<p class="note">Run it to see what measuring the circuit would give.</p>'; return; }
    const rows = M.distribution(M.leanings(x), S.graph, 6);
    $('dist').innerHTML = '<div class="rows">' + rows.map((r) =>
      `<span>${r.label}</span><div class="bar${r.largest ? ' cut' : ''}"><i style="width:${(r.prob * 100).toFixed(1)}%"></i></div><span class="num">${(r.prob * 100).toFixed(1)}%</span><span class="num${r.largest ? ' mark' : ''}">cut ${fmt(r.cut)}</span>`).join('') + '</div>' +
      '<p class="note">Bitstrings in Qiskit’s order: node 0 is the last digit.</p>';
  }

  function answer() {
    if (!S.run || S.run.phase !== 'done') { $('answer').innerHTML = '<div><span class="label">Best cut</span><b>—</b></div><div><span class="label">Largest cut</span><b>' + fmt(M.largestCut(S.nodes, S.graph)) + '</b></div>'; return; }
    const o = S.run.data.outputs;
    const share = o.share_on_largest == null ? '—' : (o.share_on_largest * 100).toFixed(1) + '%';
    $('answer').innerHTML = [
      ['Best cut found', `${fmt(o.cut)} of ${fmt(W())}`],
      ['Largest cut (all tried)', fmt(o.largest_cut)],
      ['Sides', `{${o.partition[0].join(', ')}} · {${o.partition[1].join(', ')}}`],
      ['Shots on a largest cut', share],
      ['Average cut of a shot', o.mean_cut.toFixed(2)],
      ['Evaluations', String(o.evaluations)],
    ].map(([k, v]) => `<div><span class="label">${k}</span><b>${v}</b></div>`).join('');
  }

  // ------------------------------------------------------------------------------------------ the backend tab
  function backend() {
    const r = S.run, hw = r && r.kind === 'hardware', live = r && r.source === 'live', v = (r && r.view) || {};
    const failed = !r && S.failure;
    const machine = hw ? v.backend || r.machine || 'IBM Quantum hardware' : null;
    const name = failed ? (S.failure.kind === 'hardware' ? `${S.failure.machine || 'IBM Quantum hardware'} · IBM Quantum` : 'Qiskit simulator')
      : !r ? 'Nothing run yet' : hw ? `${machine} · IBM Quantum` : r.source === 'standin' ? 'In-browser stand-in' : 'Qiskit statevector simulator';
    const next = S.owner && !$('hardware').hidden
      ? [['Next hardware run', S.machine === LEAST_BUSY ? `The least busy machine${machineName() ? `, now ${machineName()}` : ''}` : S.machine]] : [];
    const ahead = live && v.ahead ? ` · ${v.ahead} ahead` : '';
    const phase = failed ? 'Did not finish' : !r ? '—' : r.phase === 'queued' ? (hw ? 'Waiting for the QPU' : 'Queued' + ahead) : r.phase === 'running' ? 'Running' : 'Completed';
    const extra = live && hw ? [['IBM Quantum jobs', String((v.jobs || []).length)],
      ...(v.qpu_seconds != null ? [['QPU time charged', `${Math.round(v.qpu_seconds)} s`]] : [])] : [];
    $('target').innerHTML = [
      ['Backend', name],
      ['Status', phase],
      ...extra,
      ['Execution', hw ? 'Qiskit Runtime session' : 'Simulation'],
      ['Primitives', 'Estimator ×30 · Sampler ×1'],
      ['Circuit', `${S.nodes} qubits · ${S.nodes} RY · measure`],
      ['Search · readout', '30 evaluations · 2000 shots'],
      ...next,
    ].map(([k, v]) => `<div><span class="label">${k}</span><b>${v}</b></div>`).join('');

    const n = live && r.phase !== 'done' ? 30 : steps().length || 30;
    const arrived = r ? r.arrived : 0;
    const searchTicks = Array.from({ length: n }, (_, k) => `<i class="${k < arrived ? 'done' : k === arrived && r && r.phase === 'running' ? 'now' : ''}"></i>`).join('');
    const readDone = r && r.phase === 'done';
    const t = r ? r.data.tasks : null;
    const dur = (task) => (t && t[task] && readDone ? ((t[task].end - t[task].start)).toFixed(3) + ' s' : '');
    $('lane-h').textContent = hw ? `Fig. 4 — Session on ${machine}: one job per box` : 'Fig. 4 — Execution: one estimate per box';
    $('lanes').innerHTML =
      `<div class="lane"><span>search</span><div class="track">${searchTicks}</div><span class="num">${hw ? arrived + '/' + n + ' jobs' : dur('search')}</span></div>` +
      `<div class="lane"><span>readout</span><div class="track"><i class="sample${readDone ? ' done' : ''}" style="flex:none;width:${hw ? 'calc((100% - 58px) / 30)' : '40%'}"></i></div><span class="num">${hw ? (readDone ? '1/1 job' : '0/1 job') : dur('readout')}</span></div>`;
    const secs = v.started_at && v.finished_at ? (Date.parse(v.finished_at) - Date.parse(v.started_at)) / 1000 : null;
    const lastJob = (v.jobs || []).slice(-1)[0];
    $('lane-note').textContent = failed ? S.failure.msg
      : !r ? 'Each box is one estimate of the circuit’s energy; the last is 2000 shots of the best circuit.'
      : live && hw ? 'Each box is one IBM Quantum job, sent in turn inside one session, which holds the QPU for the whole search. A run takes 5 to 10 minutes, depending on the queue.' + (lastJob ? ` Latest job: ${lastJob}.` : '')
      : live ? (r.phase === 'done' ? `Run just now on a Qiskit simulator${secs != null && secs >= 0 ? `, ${secs.toFixed(1)} s in all` : ''}. On a simulator every estimate is exact.` : 'Sent to a Qiskit simulator; the steps arrive when the search has finished.')
      : hw ? 'Each box is one IBM Quantum job, sent in turn inside one session, which holds the QPU for the whole search. A real run takes 5 to 10 minutes, depending on the queue; this replay runs faster, with the simulator’s numbers.'
        : r.source === 'standin' ? 'This graph has no recorded run, so the prototype ran a stand-in in your browser: the same cost and circuit, a simpler optimizer than COBYLA.'
          : `Recorded run of the real workload with Qiskit, ${r.data.seconds.toFixed(2)} s in all. On a simulator every estimate is exact and instant.`;
    const b = API.live ? S.budget : { runs: S.hwRuns, per_day_runs: 6, seconds: S.hwSeconds, per_day_seconds: 1800 };
    const pct = (a, z) => (a != null && z ? Math.min(100, (a / z) * 100) : 0);
    $('budget').innerHTML = S.owner && (!API.server || API.hardware)
      ? `<div class="figline" style="margin-top:14px"><span class="label">Today’s hardware budget</span><span class="label">${API.live ? 'UTC day' : 'example figures'}</span></div>
         <div class="meter rows"><span>runs</span><div class="bar"><i style="width:${pct(b && b.runs, b && b.per_day_runs)}%"></i></div><span class="num">${b ? `${b.runs} of ${b.per_day_runs}` : '—'}</span>
         <span>QPU time</span><div class="bar"><i style="width:${pct(b && b.seconds, b && b.per_day_seconds)}%"></i></div><span class="num">${b ? `${Math.round(b.seconds)} of ${b.per_day_seconds} s` : '—'}</span></div>`
      : '';
  }

  // ------------------------------------------------------------------------------------------ start
  function boot(data) {
    RECORDED = data;
    $('preset').innerHTML = RECORDED.map((r) => `<option value="${r.key}">${r.name} (${r.nodes})</option>`).join('') + '<option value="custom" disabled>Your own graph</option>';
    const look = store.get('look');
    if (look) { document.documentElement.dataset.look = look; $('look').value = look; }
    showTab(store.get('tab') === 'backend' ? 'backend' : 'algorithm', false);
    showPart(store.get('part') || 'energy');
    loadPreset('pentagon');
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
      $('proto').hidden = API.live;           // not live: the recorded runs and the stand-in, as the note says
      refreshBudget();
    } catch { /* no server: the recorded runs */ }
  }
  Promise.all([session(), fetch('data/recorded.json').then((r) => r.json())])
    .then(([, data]) => boot(data))
    .catch(() => { $('hint').textContent = 'The recorded runs did not load.'; });
}
