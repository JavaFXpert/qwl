import * as T from './settlement.js';
import { run } from './page.js';
import { showCard } from './card.js';
import { openSandbox } from './sandbox.js';

// The Decide page: the course notebook's settlement (its section 1.2). Its model is the ledger: { accounts, trades },
// accounts [cash, shares] and trades [buyer, seller, cash, shares, priority] with accounts numbered from 0. QAOA
// proposes batches at five strengths of a penalty, and the ledger check chooses. Its setting is the shots a strength.
const NAMES = 'ABCD';
const money = (v) => `${v < -1e-9 ? '−' : ''}$${Math.abs(Math.round(v))}`;
const units = (v) => `${v < -1e-9 ? '−' : ''}${Math.abs(Math.round(v))}`;
const signed = (v, f) => (Math.abs(v) < 1e-9 ? '0' : v > 0 ? `+${f(v)}` : f(v));
const pct = (v) => `${Math.round(100 * v)}%`;
const trade = (t) => `T${t + 1}`;
const BOUNDS = { cash: [0, 200, 10], shares: [0, 5, 1], tcash: [0, 200, 10], tshares: [0, 3, 1], priority: [1, 20, 1] };

let engine = null;              // the page engine's context, kept from its last call
let picked = null;              // the batch the Ledger part traces: its index, or null for the run's choice
let qStrength = 1;              // the strength Fig. 3 draws Q at
let sel = { table: 'trade', row: 0, col: 'tcash' };      // the number tapped in edit mode
let LC = null;                  // the ledger worked out, for the model it was worked out for
const ledgerOf = (m) => { const key = JSON.stringify(m); if (!LC || LC.key !== key) LC = { key, L: T.ledger(m.accounts, m.trades) }; return LC.L; };

function check(m) {
  const { accounts: A, trades: R } = m;
  if (!Array.isArray(A) || A.length < T.MIN_ACCOUNTS || A.length > T.MAX_ACCOUNTS) throw new Error('A ledger has 2 to 4 accounts.');
  if (!Array.isArray(R) || R.length < T.MIN_TRADES || R.length > T.MAX_TRADES) throw new Error('A ledger has 3 to 8 trades.');
  const whole = (v, [lo, hi]) => Number.isInteger(v) && v >= lo && v <= hi;
  if (!A.every((a) => Array.isArray(a) && a.length === 2 && whole(a[0], BOUNDS.cash) && whole(a[1], BOUNDS.shares))) throw new Error('An account holds $0 to $200 and 0 to 5 shares.');
  for (const [k, t] of R.entries()) {
    if (!Array.isArray(t) || t.length !== 5) throw new Error(`${trade(k)} is not a trade.`);
    const [b, s, c, u, p] = t;
    if (!Number.isInteger(b) || !Number.isInteger(s) || b < 0 || s < 0 || b >= A.length || s >= A.length || b === s) throw new Error(`${trade(k)}: the buyer and the seller are two different accounts.`);
    if (!whole(c, BOUNDS.tcash) || !whole(u, BOUNDS.tshares) || c + u === 0) throw new Error(`${trade(k)}: $0 to $200 and 0 to 3 shares, not both 0.`);
    if (!whole(p, BOUNDS.priority)) throw new Error(`${trade(k)}: a priority is 1 to 20.`);
  }
}
const valid = (m) => !!m && typeof m === 'object' && (() => { try { check(m); return true; } catch { return false; } })();
const copy = (m) => ({ accounts: m.accounts.map((a) => [...a]), trades: m.trades.map((t) => [...t]) });

// The batches, highest priority first (then the fewest trades, then in order): the order Fig. 1 lays them out in
function order(L) {
  const count = (k) => T.bits(k, L.n).split('1').length - 1;
  return Array.from({ length: L.N }, (_, k) => k).sort((a, b) => L.priority[b] - L.priority[a] || count(a) - count(b) || a - b);
}
// The archive so far: the batches the strengths up to this frame proposed, and how many strengths proposed each
function proposedSoFar({ S, done, LAST }) {
  if (!done()) return null;
  const upTo = S.frame >= LAST ? LAST - 1 : Math.max(0, S.frame), found = new Map();
  for (const b of S.run.outputs.archive) {
    const n = b.strengths.filter((w) => w <= upTo).length;
    if (n) found.set(T.index(b.bits), n);
  }
  return found;
}
const shown = ({ S, done, LAST }) => done() && S.frame >= LAST;
function current(ctx) {          // the batch the Ledger part traces
  const L = ledgerOf(ctx.S.model);
  if (picked !== null && picked < L.N) return picked;
  const o = ctx.done() ? ctx.S.run.outputs : null;
  return T.index((o && o.choice ? o.choice : T.batch(L, T.best(L, Array.from({ length: L.N }, (_, k) => k)))).bits);
}

// The knob's readout: which number is tapped, and its value; what can be added or removed
function syncCell(m, $) {
  if (sel.table === 'account' && sel.row >= m.accounts.length) sel = { table: 'account', row: m.accounts.length - 1, col: 'cash' };
  if (sel.table === 'trade' && sel.row >= m.trades.length) sel = { table: 'trade', row: m.trades.length - 1, col: 'tcash' };
  const label = { cash: 'cash', shares: 'shares', buyer: 'buyer', seller: 'seller', tcash: 'cash', tshares: 'shares', priority: 'priority' }[sel.col];
  const who = sel.table === 'account' ? NAMES[sel.row] : trade(sel.row);
  const v = sel.table === 'account' ? m.accounts[sel.row][sel.col === 'cash' ? 0 : 1]
    : m.trades[sel.row][{ buyer: 0, seller: 1, tcash: 2, tshares: 3, priority: 4 }[sel.col]];
  $('k-cell-name').textContent = `${who} ${label}`;
  $('k-cell').textContent = sel.col === 'buyer' || sel.col === 'seller' ? NAMES[v] : sel.col === 'cash' || sel.col === 'tcash' ? money(v) : String(v);
  $('k-more-trades').disabled = m.trades.length >= T.MAX_TRADES; $('k-less-trades').disabled = m.trades.length <= T.MIN_TRADES;
  $('k-more-accounts').disabled = m.accounts.length >= T.MAX_ACCOUNTS; $('k-less-accounts').disabled = m.accounts.length <= T.MIN_ACCOUNTS;
}

run({
  fits: { task: 'optimization', steps: [
    'Which of the trades agreed today can settle now?',
    'The accounts’ cash and shares, the trades and their priorities; every trade in a batch settles at once',
    'A batch that keeps every account at zero or more, of the highest total priority',
    'QAOA samples candidate batches (the quantum step); its angles are trained classically',
    'Every batch proposed is checked against the ledger; the exact answer, from every batch, grades the search',
    'Which trades settle, and which wait: priority points are not dollars',
  ] },
  presetTitle: 'Pick a ledger: the notebook’s, or a variation on it',
  settingTitle: 'Shots at each strength of the penalty: more samples, a fuller archive',
  page: 'decide', firstPreset: 'nb', firstPart: 'ledger',
  parts: ['ledger', 'batches', 'penalty', 'propose', 'judge'],
  setting: { key: 'shots', choices: [16, 32, 64, 128], fallback: 32, label: (v) => `Shots: ${v} a strength`,
    option: (v) => `${v} (${5 * v} in all)` },
  frames: T.STRENGTHS.length,
  inputs: (m) => { check(m); return { trade_count: m.trades.length, accounts: m.accounts, trades: m.trades }; },
  compute: (inputs, shots) => T.computeRun(inputs.accounts, inputs.trades, shots).outputs,
  complete: (o) => Array.isArray(o.archive) && Array.isArray(o.per_strength),
  valid,
  meta: (m, shots) => `${m.trades.length} trades · ${m.accounts.length} accounts · ${2 ** m.trades.length} batches · ${shots} shots a strength`,
  editMeta: (m) => {
    const L = ledgerOf(m), best = T.best(L, Array.from({ length: L.N }, (_, k) => k));
    return `${L.feasible.reduce((a, b) => a + b, 0)} of ${L.N} batches settle · best ${T.bits(best, L.n)}, ${L.priority[best]} pts`;
  },
  editable: true,
  scrubText: ({ S, LAST }) => (S.frame >= LAST ? 'Every strength, checked' : `Strength ${T.STRENGTHS[Math.max(0, S.frame)]} · ${S.frame + 1}/${LAST}`),
  doneHint: ({ S }) => {
    const o = S.run.outputs, c = o.choice;
    return c ? `Chosen: ${c.bits}, ${c.priority} points, the feasible batch of highest priority among the ${o.batches.proposed} proposed${o.found_best ? ', and the best there is' : `; the best is ${o.exact_best.bits}, ${o.exact_best.priority} points`}. ${pct(o.feasible_share)} of the samples settle; ${pct(o.feasible_by_chance)} of all batches do.`
      : `None of the ${o.batches.proposed} batches proposed settles: the choice falls back to settling nothing.`;
  },
  words: {
    idle: 'Each tile is a batch: its trades in order (1 in, 0 out) and its priority. Solid tiles settle; faint ones leave an account short. Press Simulate, or tap a tile to trace it.',
    editing: 'Tap a number in the ledger, then change it with − and +. In each trade the buyer pays the cash and receives the shares from the seller; a buyer or seller steps through the accounts. Priority is points, not dollars. + Trade and + Account add one; − removes the trade or the last account.',
    sampling: 'Training the circuit’s angles, then sampling it at five strengths…',
    hardware: 'One job on the quantum computer: the circuit at five strengths of the penalty…',
    plan: 'The circuit’s angles are trained on a classical computer; one job samples it at five strengths; a classical check of every batch proposed chooses.',
    computed: 'This ledger or these shots have no recorded run, so the page ran it here as the simulator does.',
  },

  // Fig. 1: every batch as a tile, highest priority first; after a run, the batches proposed so far, and the choice
  figure(ctx) {
    engine = ctx;
    const { S, box, tag } = ctx, { w, h } = box(), L = ledgerOf(S.model), seenNow = proposedSoFar(ctx), all = shown(ctx);
    const o = ctx.done() ? S.run.outputs : null, best = T.best(L, Array.from({ length: L.N }, (_, k) => k));
    const chosen = all && o && o.choice ? T.index(o.choice.bits) : null, trace = current(ctx);
    const pad = { l: 6, r: 6, t: 26, b: 6 }, N = L.N, aspect = (w - pad.l - pad.r) / (h - pad.t - pad.b);
    const cols = Math.max(1, Math.min(N, Math.round(Math.sqrt(N * aspect)))), rows = Math.ceil(N / cols);
    const cw = (w - pad.l - pad.r) / cols, ch = (h - pad.t - pad.b) / rows, big = cw > 46 && ch > 30;
    let out = '';
    // the setting, drawn: at the replay's strength, the batch of lowest score (◆), which the circuit favours
    const atStrength = o && !all && S.frame >= 0 ? T.STRENGTHS[Math.min(S.frame, T.STRENGTHS.length - 1)] : null;
    const lowest = atStrength === null ? null : (() => { const sc = T.scores(L, atStrength); let k = 0; for (let j = 1; j < N; j++) if (sc[j] < sc[k]) k = j; return k; })();
    order(L).forEach((k, i) => {
      const x = pad.l + (i % cols) * cw, y = pad.t + Math.floor(i / cols) * ch, ok = !!L.feasible[k], n = seenNow ? seenNow.get(k) || 0 : 0;
      const fill = n ? `fill="var(--accent)" fill-opacity="${(0.1 + 0.07 * n).toFixed(2)}"` : `fill="${ok ? 'var(--sheet)' : 'var(--paper)'}"`;
      const stroke = k === chosen ? 'stroke="var(--accent)" stroke-width="3"' : ok ? 'stroke="var(--ink)" stroke-width="1.2"' : 'stroke="var(--muted)" stroke-dasharray="3 2"';
      out += `<g data-batch="${k}" style="cursor:pointer"><rect x="${(x + 2).toFixed(1)}" y="${(y + 2).toFixed(1)}" width="${(cw - 4).toFixed(1)}" height="${(ch - 4).toFixed(1)}" ${fill} ${stroke}/>`;
      if (k === lowest) out += `<text data-lowest="${k}" x="${(x + cw - 7).toFixed(1)}" y="${(y + 15).toFixed(1)}" font-size="13" text-anchor="end" fill="var(--accent)">◆</text>`;
      if (k === trace) out += `<rect x="${(x + 5).toFixed(1)}" y="${(y + 5).toFixed(1)}" width="${(cw - 10).toFixed(1)}" height="${(ch - 10).toFixed(1)}" fill="none" stroke="var(--ink)" stroke-width="1" stroke-dasharray="1 2"/>`;
      if (big) {
        const fs = Math.min(13, cw / (L.n * 0.8 + 1));
        out += `<text x="${(x + cw / 2).toFixed(1)}" y="${(y + ch / 2 - 1).toFixed(1)}" font-size="${fs.toFixed(1)}" text-anchor="middle" fill="${ok ? 'var(--ink)' : 'var(--muted)'}" font-family="var(--mono)">${T.bits(k, L.n)}</text>`;
        out += `<text x="${(x + cw / 2).toFixed(1)}" y="${(y + ch / 2 + fs).toFixed(1)}" font-size="${(fs * 0.8).toFixed(1)}" text-anchor="middle" fill="${ok ? 'var(--ink)' : 'var(--muted)'}">${L.priority[k]} pts${ok ? '' : ' ✗'}${k === best ? ' ★' : ''}</text>`;
      } else if (k === best) out += `<text x="${(x + cw / 2).toFixed(1)}" y="${(y + ch / 2 + 4).toFixed(1)}" font-size="${Math.min(11, ch * 0.6).toFixed(1)}" text-anchor="middle" fill="var(--ink)">★</text>`;
      out += '</g>';
    });
    const settles = L.feasible.reduce((a, b) => a + b, 0);
    const narrow = w < 560;                    // a phone: the same, in fewer words
    out += tag(pad.l + 2, 16, !o ? `${N} batches, highest priority first · ${settles} settle · ★ the best`
      : all ? (narrow ? `${o.batches.proposed}/${N} proposed · highest priority first · ★ best` : `${o.batches.proposed} of ${N} proposed, shaded · highest priority first · ★ the best · outlined: the choice`)
        : (narrow ? `Strength ${T.STRENGTHS[Math.max(0, S.frame)]} · ◆ lowest score` : `Strength ${T.STRENGTHS[Math.max(0, S.frame)]}: ◆ its lowest score; proposed so far, shaded · highest priority first`), 'start');
    return { html: out, label: `${N} batches of ${L.n} trades, highest priority first: ${settles} settle${o ? `; ${o.batches.proposed} were proposed` : ''}` };
  },

  // Edit mode: the ledger as two tables; tap a number to change it
  drawEditor(ctx) {
    engine = ctx;
    const { S, box } = ctx, { w } = box(), m = S.model;
    // the accounts beside the trades when there is room, else above them; rows as tall as the figure allows
    const { h } = box(), A = m.accounts.length, n = m.trades.length, side = w >= 560, top = side ? 56 : 50;
    const rowH = Math.max(17, Math.min(32, (h - top - (side ? 30 : 52)) / (side ? Math.max(A, n) : A + n)));
    const cw = side ? Math.min(84, (w - 120) / 7) : Math.min(84, (w - 50) / 5);
    const cell = (x, y, text, table, row, col, strong) => {
      const on = sel.table === table && sel.row === row && sel.col === col;
      return `<g data-cell="${table}:${row}:${col}" style="cursor:pointer"><rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(cw - 4).toFixed(1)}" height="${(rowH - 4).toFixed(1)}" fill="${on ? 'var(--accent)' : 'var(--sheet)'}" fill-opacity="${on ? 0.25 : 1}" stroke="${on ? 'var(--accent)' : 'var(--muted)'}" stroke-width="${on ? 2 : 1}"/><text x="${(x + (cw - 4) / 2).toFixed(1)}" y="${(y + rowH / 2 + 3).toFixed(1)}" font-size="${Math.min(13, rowH * 0.5).toFixed(1)}" text-anchor="middle" fill="var(--ink)"${strong ? ' font-weight="600"' : ''}>${text}</text></g>`;
    };
    const head = (x, y, text) => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" font-size="11" fill="var(--muted)">${text}</text>`;
    const name = (x, y, text) => `<text x="${x.toFixed(1)}" y="${(y + rowH / 2 + 3).toFixed(1)}" font-size="13" fill="var(--ink)" font-weight="600">${text}</text>`;
    let out = '';
    const ax = 10, ay = top + 18;
    out += head(ax, top, 'ACCOUNTS') + head(ax + 26, top + 13, 'cash') + head(ax + 26 + cw, top + 13, 'shares');
    m.accounts.forEach((a, i) => {
      const y = ay + i * rowH;
      out += name(ax, y, NAMES[i]) + cell(ax + 26, y, money(a[0]), 'account', i, 'cash') + cell(ax + 26 + cw, y, a[1], 'account', i, 'shares');
    });
    const tx = side ? ax + 26 + 2 * cw + 30 : ax, ty0 = side ? top : ay + A * rowH + 16, ty = ty0 + 18;
    out += head(tx, ty0, 'TRADES: THE BUYER PAYS CASH FOR SHARES') + ['buyer', 'seller', 'cash', 'shares', 'priority'].map((c, j) => head(tx + 30 + j * cw, ty0 + 13, c)).join('');
    m.trades.forEach((t, i) => {
      const y = ty + i * rowH;
      out += name(tx, y, trade(i)) + cell(tx + 30, y, NAMES[t[0]], 'trade', i, 'buyer') + cell(tx + 30 + cw, y, NAMES[t[1]], 'trade', i, 'seller')
        + cell(tx + 30 + 2 * cw, y, money(t[2]), 'trade', i, 'tcash') + cell(tx + 30 + 3 * cw, y, t[3], 'trade', i, 'tshares')
        + cell(tx + 30 + 4 * cw, y, t[4], 'trade', i, 'priority', true);
    });
    return { html: out, label: 'The ledger: accounts and trades; tap a number to change it' };
  },
  change(m, name, how) {
    const next = copy(m);
    picked = null;
    if (name === 'cell') {
      const by = how.by;
      if (sel.table === 'account') {
        const a = next.accounts[sel.row], r = sel.col === 'cash' ? 0 : 1, [lo, hi, step] = BOUNDS[sel.col];
        a[r] = Math.min(hi, Math.max(lo, a[r] + by * step));
      } else {
        const t = next.trades[sel.row], A = next.accounts.length;
        if (sel.col === 'buyer' || sel.col === 'seller') {
          const j = sel.col === 'buyer' ? 0 : 1;
          let v = t[j];
          do { v = (v + by + A) % A; } while (v === t[1 - j]);
          t[j] = v;
        } else {
          const j = { tcash: 2, tshares: 3, priority: 4 }[sel.col], [lo, hi, step] = BOUNDS[sel.col];
          t[j] = Math.min(hi, Math.max(lo, t[j] + by * step));
          if (t[2] + t[3] === 0) throw new Error(`${trade(sel.row)} has to move cash or shares.`);
        }
      }
    } else if (name === 'trades') {
      if (how.by > 0) {
        if (next.trades.length >= T.MAX_TRADES) throw new Error('At most 8 trades: 256 batches, on 8 qubits.');
        next.trades.push([1 % next.accounts.length, 0, 10, 1, 5]);
        sel = { table: 'trade', row: next.trades.length - 1, col: 'tcash' };
      } else {
        if (next.trades.length <= T.MIN_TRADES) throw new Error('At least 3 trades.');
        const drop = sel.table === 'trade' ? sel.row : next.trades.length - 1;
        next.trades.splice(drop, 1);
        sel = { table: 'trade', row: Math.min(drop, next.trades.length - 1), col: sel.col === 'cash' || sel.col === 'shares' ? 'tcash' : sel.col };
      }
    } else if (name === 'accounts') {
      if (how.by > 0) {
        if (next.accounts.length >= T.MAX_ACCOUNTS) throw new Error('At most 4 accounts.');
        next.accounts.push([0, 0]);
        sel = { table: 'account', row: next.accounts.length - 1, col: 'cash' };
      } else {
        const last = next.accounts.length - 1;
        if (last < T.MIN_ACCOUNTS) throw new Error('At least 2 accounts.');
        const using = next.trades.findIndex((t) => t[0] === last || t[1] === last);
        if (using >= 0) throw new Error(`${trade(using)} uses account ${NAMES[last]}: change it first.`);
        next.accounts.pop();
        if (sel.table === 'account' && sel.row >= next.accounts.length) sel = { ...sel, row: next.accounts.length - 1 };
      }
    }
    check(next);
    return next;
  },
  syncKnobs: (m, { $ }) => syncCell(m, $),

  audit: ({ S, done }) => {
    const L = ledgerOf(S.model), o = done() ? S.run.outputs : null, shots = (S.run && S.run.value) || S.value;
    return [`${L.n} invented trades between ${L.A} accounts: ${L.N} batches in all. Synthetic, and small enough to check every batch.`,
      'Every trade in a batch settles at once (simultaneous net settlement); priorities are given; the penalty’s five strengths are fixed, not tuned.',
      `The exact best batch, from checking all ${L.N}; and random guessing with the same shots.`,
      o ? `Best batch found: ${o.found_best ? 'yes' : 'no'}. ${pct(o.feasible_share)} of samples settle, against ${pct(o.feasible_by_chance)} by chance; the scores sit ${Math.round(100 * o.beats_guessing)}% of the way from random toward the lowest.`
        : 'Whether the best batch is found, the share of samples that settle, and how far the scores sit from random.',
      `Training on all ${L.N} batches at five strengths, compiling five circuits, ${5 * shots} shots, and the ledger check of every batch proposed; on hardware, the queue too.`,
      'One run on one ledger, with the shots’ spread; it says nothing about ledgers too large to list, where a search would matter.'];
  },
  checks: {
    ledger: ({ S }) => {
      const L = ledgerOf(S.model), all = Array.from({ length: L.N }, (_, k) => k);
      const inCompany = S.model.trades.map((_, t) => t).filter((t) => !L.feasible[1 << t] && all.some((k) => L.feasible[k] && (k >> t) & 1));
      const company = inCompany.length ? inCompany.reduce((a, c) => (T.short(L, 1 << c).length > T.short(L, 1 << a).length ? c : a)) : undefined;
      const k = company !== undefined ? 1 << company : L.N - 1, b = T.batch(L, k);
      return [`Without tapping it: does batch ${b.bits} (${company !== undefined ? `${trade(company)} alone` : 'every trade'}) settle? If not, which balances end below zero?`,
        b.feasible ? `Yes: every account ends at zero or more.` : `No. ${b.short.map(([a, r]) => `${NAMES[a]} ends at ${r === 'cash' ? money(b.closing[a][0]) : `${units(b.closing[a][1])} shares`}`).join('; ')}.${company !== undefined ? ` ${trade(company)} needs other trades beside it to supply what it sends.` : ''} Switch the trades above to check.`];
    },
    batches: ({ S }) => {
      const n = S.model.trades.length, A = S.model.accounts.length;
      return [`Two more trades: how many batches would there be, and how many balance checks to try them all?`,
        `2<sup>${n + 2}</sup> = <b>${2 ** (n + 2)}</b> batches, each with ${A} accounts × 2 balances: <b>${(2 ** (n + 2) * A * 2).toLocaleString()}</b> checks. Each trade added doubles both.`];
    },
    penalty: ({ S }) => {
      const L = ledgerOf(S.model), sc = T.scores(L, 0.25), best = T.best(L, Array.from({ length: L.N }, (_, k) => k));
      let k = 0; for (let j = 1; j < L.N; j++) if (sc[j] < sc[k]) k = j;
      return [`At the weakest strength, 0.25, is the lowest-scoring batch the best one that settles?`,
        k === best ? `Yes: ${T.bits(k, L.n)} scores lowest and is the best that settles, even with a weak penalty.`
          : `No. ${T.bits(k, L.n)} scores lowest, worth ${L.priority[k]} points, but it ${L.feasible[k] ? 'is not the best that settles' : 'does not settle'}; the best is ${T.bits(best, L.n)} (${L.priority[best]}). A weak penalty lets priority win over the ledger.`];
    },
    propose: ({ S, done }) => {
      const L = ledgerOf(S.model), shots = (S.run && S.run.value) || S.value, o = done() ? S.run.outputs : null;
      return [`With ${shots} shots at each of the five strengths, how many different batches can the archive hold at most?`,
        `At most ${Math.min(5 * shots, L.N)}: ${5 * shots} samples, but only ${L.N} batches exist${o ? `. This run’s archive holds ${o.batches.proposed}: the circuit repeats the batches it favours` : ''}.`];
    },
    judge: ({ S }) => {
      const L = ledgerOf(S.model), shots = 5 * ((S.run && S.run.value) || S.value), p = 1 - (1 - 1 / L.N) ** shots;
      return [`If ${shots} batches were guessed at random, what is the chance the best one is among them?`,
        `1 − (1 − 1/${L.N})<sup>${shots}</sup> = <b>${pct(p)}</b>. ${p > 0.9 ? 'Guessing almost surely finds it too, so finding it here proves little.' : 'Guessing would often miss it, so finding it says more.'}`];
    },
  },
  shows: {
    // 1. The trades, and one batch traced account by account
    ledger(ctx) {
      const { $, S } = ctx, m = S.model, L = ledgerOf(m), k = current(ctx), b = T.batch(L, k);
      $('trade-rows').innerHTML = ['<span class="head">trade</span><span class="head">cash</span><span class="head">shares</span><span class="head num">priority</span>']
        .concat(m.trades.map((t, i) => `<span>${trade(i)}</span><span>${NAMES[t[0]]} → ${NAMES[t[1]]}: ${money(t[2])}</span><span>${NAMES[t[1]]} → ${NAMES[t[0]]}: ${t[3]}</span><span class="num">${t[4]}</span>`)).join('');
      $('net-h').textContent = `Batch ${b.bits}: opening + net change = closing`;
      $('trade-switch').innerHTML = m.trades.map((_, i) => `<button class="btn" data-t="${i}" aria-pressed="${b.bits[i] === '1'}">${trade(i)}</button>`).join('');
      balances(ctx, L, k);
      $('net-rows').innerHTML = ['<span class="head">account</span><span class="head num">cash</span><span class="head num">change</span><span class="head num">closing</span><span class="head num">shares</span><span class="head num">change</span><span class="head num">closing</span>']
        .concat(m.accounts.map((a, i) => {
          const c = b.closing[i], cls = (v) => (v < -1e-9 ? ' class="num short"' : ' class="num"');
          return `<span>${NAMES[i]}</span><span class="num">${money(a[0])}</span><span class="num">${signed(c[0] - a[0], money)}</span><span${cls(c[0])}><b>${money(c[0])}</b></span><span class="num">${a[1]}</span><span class="num">${signed(c[1] - a[1], units)}</span><span${cls(c[1])}><b>${units(c[1])}</b></span>`;
        })).join('');
      const inTrades = b.bits.split('').map((v, i) => (v === '1' ? trade(i) : null)).filter(Boolean);
      $('net-note').innerHTML = `${inTrades.length ? inTrades.join(', ') : 'No trades'}: ${b.priority} points. ` + (b.feasible
        ? 'Every account ends at zero or more, so the batch settles. The totals of cash and shares are what they were: settlement moves them, and creates none.'
        : `It does not settle: ${b.short.map(([a, r]) => `${NAMES[a]} ends short of ${r}`).join(' and ')}.`);
    },
    // 2. The three lessons, worked out for this ledger
    batches({ $, S }) {
      const m = S.model, L = ledgerOf(m), n = L.n, all = Array.from({ length: L.N }, (_, k) => k), best = T.best(L, all);
      const settles = all.filter((k) => L.feasible[k]), lessons = [];
      lessons.push(`<p><b>${settles.length} of ${L.N} batches settle.</b> The best is <b>${T.bits(best, n)}</b>, worth ${L.priority[best]} points.</p>`);
      const never = m.trades.map((_, t) => t).filter((t) => !settles.some((k) => (k >> t) & 1));
      if (never.length) {
        const t = never.reduce((a, b) => (m.trades[b][4] > m.trades[a][4] ? b : a)), alone = 1 << t, sh = T.short(L, alone)[0];
        lessons.push(`<p><b>${trade(t)} can never settle</b>, in any batch${m.trades[t][4] === Math.max(...m.trades.map((x) => x[4])) ? ', though it has the highest priority' : ''}. On its own it leaves ${NAMES[sh[0]]} at ${sh[1] === 'cash' ? money(L.closing[alone][sh[0]][0]) : `${units(L.closing[alone][sh[0]][1])} shares`}. Ranking trades by their own priority points straight at it.</p>`);
      }
      const company = m.trades.map((_, t) => t).filter((t) => !L.feasible[1 << t] && settles.some((k) => (k >> t) & 1));
      if (company.length) {
        const t = company.reduce((a, b) => (T.short(L, 1 << b).length > T.short(L, 1 << a).length ? b : a)), with_ = settles.filter((k) => (k >> t) & 1).reduce((a, b) => (L.priority[b] > L.priority[a] ? b : a));
        lessons.push(`<p><b>${trade(t)} settles only in company.</b> Alone (${T.bits(1 << t, n)}) it leaves ${T.short(L, 1 << t).map(([a, r]) => `${NAMES[a]} short of ${r}`).join(' and ')}; in ${T.bits(with_, n)} the other trades supply what it needs. Feasibility belongs to the whole batch, not to each trade.</p>`);
      }
      const every = L.N - 1;
      if (!L.feasible[every]) lessons.push(`<p><b>More is not always better.</b> Every trade at once (${T.bits(every, n)}) would be worth ${L.priority[every]} points, but leaves ${T.short(L, every).map(([a, r]) => `${NAMES[a]} short of ${r}`).join(' and ')}.</p>`);
      $('lessons').innerHTML = lessons.join('');
    },
    // 3. The lowest-scoring batch at each strength, whether it settles, and Q itself
    penalty({ $, S }) {
      const L = ledgerOf(S.model);
      drawQ($, L);
      $('ladder-rows').innerHTML = ['<span class="head num">strength</span><span class="head">lowest score</span><span class="head num">priority</span><span class="head">settles?</span>']
        .concat(T.STRENGTHS.map((w) => {
          const s = T.scores(L, w);
          let k = 0;
          for (let j = 1; j < L.N; j++) if (s[j] < s[k]) k = j;
          return `<span class="num">${w}</span><span>${T.bits(k, L.n)}</span><span class="num">${L.priority[k]}</span><span${L.feasible[k] ? '>yes' : ' class="short">no: ' + T.short(L, k).map(([a, r]) => `${NAMES[a]} ${r}`).join(', ')}</span>`;
        })).join('');
    },
    // 4. The circuit, and each strength's samples
    propose(ctx) {
      const { $, S, done } = ctx, L = ledgerOf(S.model), o = done() ? S.run.outputs : null;
      $('circuit-meta').textContent = `${L.n} qubits · 2 layers · ${L.n * (L.n - 1) / 2} pairs`;
      $('propose-rows').innerHTML = ['<span class="head num">strength</span><span class="head num">trained: settles</span><span class="head num">sampled: settles</span><span class="head num">chance</span>']
        .concat(T.STRENGTHS.map((w, i) => {
          const p = o ? o.per_strength[i] : null;
          return `<span class="num">${w}</span><span class="num">${p ? pct(p.ideal_feasible) : '—'}</span><span class="num">${p ? `<b>${pct(p.feasible)}</b>` : '—'}</span><span class="num">${pct(L.feasible.reduce((a, b) => a + b, 0) / L.N)}</span>`;
        })).join('');
      const s = $('circuit');
      if (!s.clientWidth) return;
      const w = s.clientWidth, n = Math.min(L.n, 4), gap = 16, top = 12, x0 = 34, wire = (q) => top + q * gap;
      const box = (x, label, from, to) => `<rect x="${x}" y="${wire(from) - 7}" width="44" height="${wire(to) - wire(from) + 14}" fill="var(--sheet)" stroke="var(--ink)"/><text x="${x + 22}" y="${(wire(from) + wire(to)) / 2 + 4}" font-size="10" text-anchor="middle" fill="var(--ink)">${label}</text>`;
      let out = '';
      for (let q = 0; q < n; q++) out += `<text x="0" y="${wire(q) + 3}" font-size="10" fill="var(--muted)">${trade(q === n - 1 && L.n > 4 ? L.n - 1 : q)}</text><line x1="${x0 - 6}" x2="${w - 8}" y1="${wire(q)}" y2="${wire(q)}" stroke="var(--ink)"/>`;
      if (L.n > 4) out += `<text x="${x0 - 22}" y="${wire(n - 1) - 4}" font-size="10" fill="var(--muted)">⋮</text>`;
      const span = (w - x0 - 40) / 6;
      out += box(x0, 'H', 0, n - 1) + box(x0 + span, 'cost', 0, n - 1) + box(x0 + 2 * span, 'mix', 0, n - 1) + box(x0 + 3 * span, 'cost', 0, n - 1) + box(x0 + 4 * span, 'mix', 0, n - 1);
      out += `<text x="${x0 + 5 * span + 10}" y="${wire(n - 1) / 2 + top / 2 + 4}" font-size="10" fill="var(--muted)">measure</text>`;
      s.innerHTML = out;
    },
    // 5. What this run showed, against guessing
    judge({ $, S, done }) {
      const L = ledgerOf(S.model), o = done() ? S.run.outputs : null;
      if (!o) { $('judge-note').textContent = 'Run it, and this says what the run showed.'; return; }
      const shots = o.per_strength.length * (S.run.value || 32), guess = 1 - (1 - 1 / L.N) ** shots;
      $('judge-note').innerHTML = `${o.found_best ? `The archive held the best batch, <b>${o.exact_best.bits}</b>,` : `The archive missed the best batch (${o.exact_best.bits}),`} and ${pct(o.feasible_share)} of the ${shots} samples settle, against ${pct(o.feasible_by_chance)} of all batches. ` +
        `The samples’ scores sat ${Math.round(100 * o.beats_guessing)}% of the way from a random batch’s toward the lowest. But ${shots} random guesses among ${L.N} batches would include the best one ${guess > 0.995 ? 'almost surely' : `${pct(guess)} of the time`}: at this size, finding it proves nothing.`;
    },
  },

  // The Backend tab: one sampler job of five circuits, and how many samples settle at each strength
  backendRows: ({ S }, hw) => [['Execution', hw ? 'Classical training, one Sampler job, a classical ledger check' : 'Classical training, then sampling, then a classical ledger check'],
    ['Circuits', `5 × ${S.model.trades.length} qubits · 2 QAOA layers · one per strength`]],
  lanes: ({ S }, { hw, machine, prepDone, jobDone, running }) => ({
    title: hw ? `Fig. 5 — One job on ${machine}: five circuits` : 'Fig. 5 — Execution: five circuits',
    html: `<div class="lane"><span>train</span><div class="track"><i class="sample${prepDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>` +
      `<div class="lane"><span>sample</span><div class="track">${T.STRENGTHS.map(() => `<i class="${jobDone ? 'done' : running ? 'now' : ''}"></i>`).join('')}</div><span class="num">${hw ? (jobDone ? '1/1 job' : '0/1 job') : `${5 * ((S.run && S.run.value) || S.value)} shots`}</span></div>` +
      `<div class="lane"><span>check</span><div class="track"><i class="sample${jobDone ? ' done' : ''}"></i></div><span class="num">classical</span></div>`,
  }),
  noise({ $, S, done, say }) {
    const s = $('noise');
    if (!s.clientWidth) return;
    const o = done() ? S.run.outputs : null;
    if (!o) { say(s, 'Run it to compare'); $('noise-key').textContent = ''; $('noise-note').textContent = ''; return; }
    const w = s.clientWidth, h = s.clientHeight, pad = { l: 40, r: 10, t: 10, b: 22 }, k = o.per_strength.length;
    const col = (w - pad.l - pad.r) / k, Y = (v) => h - pad.b - v * (h - pad.t - pad.b);
    let out = `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--ink)"/>`;
    [0, 0.5, 1].forEach((v) => { out += `<text x="${pad.l - 6}" y="${Y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${pct(v)}</text>`; });
    o.per_strength.forEach((p, i) => {
      const x = pad.l + col * i + col / 2, bw = Math.min(22, col * 0.3);
      out += `<rect x="${x - bw - 1}" y="${Y(p.ideal_feasible)}" width="${bw}" height="${Y(0) - Y(p.ideal_feasible)}" fill="var(--accent)" opacity="0.4"/>`;
      out += `<rect x="${x + 1}" y="${Y(p.feasible)}" width="${bw}" height="${Y(0) - Y(p.feasible)}" fill="var(--accent)"/>`;
      out += `<text x="${x}" y="${h - 6}" font-size="10" text-anchor="middle" fill="var(--muted)">${p.strength}</text>`;
    });
    out += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${Y(o.feasible_by_chance)}" y2="${Y(o.feasible_by_chance)}" stroke="var(--ink)" stroke-dasharray="4 3"/>`;
    out += `<text x="${pad.l + 4}" y="${pad.t + 8}" font-size="9" fill="var(--muted)">share of samples that settle</text><text x="${w - pad.r}" y="${h - 6}" font-size="9" text-anchor="end" fill="var(--muted)">strength →</text>`;
    s.innerHTML = out;
    $('noise-key').textContent = 'pale: trained circuit · solid: sampled · dashed: chance';
    $('noise-note').textContent = S.run.kind === 'hardware' && S.run.source === 'live'
      ? 'On hardware, noise mixes the circuit’s distribution toward an even one, so the solid bars fall toward the dashed line of chance.'
      : 'On the simulator the samples follow the trained circuit, up to the shots’ spread. The weakest strength settles least: it favours the most valuable batches, overdrafts and all.';
  },
});

// Fig. 3: a batch's closing balances, each account's cash and shares against zero, each resource on its own scale
function balances({ $ }, L, k) {
  const s = $('balances');
  if (!s || !s.clientWidth) return;
  const w = s.clientWidth, h = s.clientHeight, pad = { l: 10, r: 10, t: 14, b: 18 }, c = L.closing[k];
  const span = [0, 1].map((r) => Math.max(1, ...c.map((row) => Math.abs(row[r])), ...L.accounts.map((a) => a[r])));
  const zero = pad.t + (h - pad.t - pad.b) / 2, half = (h - pad.t - pad.b) / 2;
  const col = (w - pad.l - pad.r) / L.A;
  let out = `<line x1="${pad.l}" x2="${w - pad.r}" y1="${zero}" y2="${zero}" stroke="var(--ink)"/>`;
  c.forEach((row, a) => {
    const x0 = pad.l + col * a;
    out += `<text x="${x0 + col / 2}" y="${h - 4}" font-size="10" text-anchor="middle" fill="var(--ink)" font-weight="600">${NAMES[a]}</text>`;
    row.forEach((v, r) => {
      const bw = Math.min(28, col * 0.3), x = x0 + col / 2 + (r ? 2 : -bw - 2), y = v >= 0 ? zero - (v / span[r]) * half : zero;
      const bh = Math.max(1, (Math.abs(v) / span[r]) * half), neg = v < -1e-9;
      out += `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" fill="${neg ? 'var(--accent)' : 'var(--ink)'}" opacity="${r ? 0.55 : 1}"/>`;
      out += `<text x="${x + bw / 2}" y="${v >= 0 ? y - 3 : y + bh + 10}" font-size="9" text-anchor="middle" fill="${neg ? 'var(--accent)' : 'var(--muted)'}">${r ? `${units(v)} sh` : money(v)}</text>`;
    });
  });
  s.innerHTML = out;
}
document.getElementById('trade-switch').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-t]');
  if (!b || !engine) return;
  picked = current(engine) ^ (1 << +b.dataset.t);
  engine.refresh();
});

// The sandbox: one QAOA layer on the notebook's four trades, at strength 1. Index k holds the bits of k, trade i on
// bit i. The cost layer turns each batch's phase by γ × its score / κ (κ the Ising operator's largest term; the
// score's constant is a global phase); the mixer is exp(−iβX) on every qubit.
const NB = T.ledger([[40, 0], [10, 1], [0, 1]], [[0, 1, 40, 1, 8], [1, 2, 30, 1, 7], [2, 0, 20, 1, 6], [0, 2, 70, 1, 20]]);
const NB_SCORE = T.scores(NB, 1), NB_KAPPA = T.ising(NB, 1).kappa, NB_BEST = T.best(NB, Array.from({ length: 16 }, (_, k) => k));
function layer(gamma, beta, stage) {
  const amps = Array.from({ length: 16 }, () => ({ re: 0.25, im: 0 }));
  if (stage === 'start') return { amps };
  amps.forEach((a, k) => { const t = -gamma * NB_SCORE[k] / NB_KAPPA; a.re = 0.25 * Math.cos(t); a.im = 0.25 * Math.sin(t); });
  if (stage === 'cost') return { amps };
  const c = Math.cos(beta), s = Math.sin(beta);
  for (let q = 0; q < 4; q++) for (let k = 0; k < 16; k++) {
    if (k & (1 << q)) continue;
    const j = k | (1 << q), a = amps[k], b = amps[j], r0 = a.re, i0 = a.im, r1 = b.re, i1 = b.im;
    a.re = c * r0 + s * i1; a.im = c * i0 - s * r1; b.re = c * r1 + s * i0; b.im = c * i1 - s * r0;
  }
  return { amps };
}
const average = (st) => st.amps.reduce((t, a, k) => t + (a.re * a.re + a.im * a.im) * NB_SCORE[k], 0);
let bestAngles = null;
const SANDBOX = {
  id: 'sandbox', title: 'One layer, the notebook’s four trades',
  intro: `The notebook’s ledger at strength 1: 16 batches, each with its score; the lowest is 1110, the best batch that settles. Start every batch equally likely, then turn each one’s phase by its score (the cost layer, γ), then let the phases interfere (the mixer, β).`,
  stages: [{ key: 'start', label: 'Start' }, { key: 'cost', label: '+ cost layer' }, { key: 'mix', label: '+ mixer' }], stage: 'mix',
  sliders: [{ key: 'gamma', label: 'γ', min: 0, max: 3.14, step: 0.01, value: 0.6, title: 'How far the cost layer turns each phase' },
    { key: 'beta', label: 'β', min: -1.57, max: 1.57, step: 0.01, value: -0.4, title: 'How far the mixer turns each qubit' }],
  state: (v, stage) => layer(v.gamma, v.beta, stage),
  columns: () => Array.from({ length: 16 }, (_, k) => ({ index: k, top: T.bits(k, 4), sub: `Q ${T.bits(k, 4).split('').reverse().join('')}`, sub2: NB.feasible[k] ? 'settles' : '', accent: k === NB_BEST })),
  says: (v, stage, st) => {
    const avg = average(st), uniform = NB_SCORE.reduce((a, b) => a + b, 0) / 16, settle = st.amps.reduce((t, a, k) => t + (NB.feasible[k] ? a.re * a.re + a.im * a.im : 0), 0);
    const likeliest = st.amps.reduce((b, a, k) => (a.re * a.re + a.im * a.im > st.amps[b].re ** 2 + st.amps[b].im ** 2 + 1e-9 ? k : b), 0);
    const line = `Average score <b>${avg.toFixed(3)}</b> · a random batch averages ${uniform.toFixed(3)} · the lowest, 1110, scores ${NB_SCORE[NB_BEST].toFixed(3)} · <b>${pct(settle)}</b> of the probability is on batches that settle (25% at the start).`;
    return `${line}<br>${stage === 'start' ? 'Every batch equally likely: 1/16 each, all with the same phase.'
      : stage === 'cost' ? 'Each phase has turned by its score, yet every probability is still 1/16: a phase alone changes nothing you can measure.'
        : avg < uniform - 1e-3 ? `The mixer makes the phases interfere: probability has moved toward low scores, and ${T.bits(likeliest, 4)} is now likeliest. One layer cannot put it all on 1110; the workload uses two.`
          : 'At these angles the interference has not moved probability toward low scores. Try others, or the best ones.'}`;
  },
  best: () => {
    if (!bestAngles) {
      bestAngles = { avg: Infinity };
      for (let g = 0; g <= 314; g += 2) for (let b = -157; b <= 157; b += 2) {
        const avg = average(layer(g / 100, b / 100, 'mix'));
        if (avg < bestAngles.avg - 1e-12) bestAngles = { avg, gamma: g / 100, beta: b / 100 };
      }
    }
    return { gamma: bestAngles.gamma, beta: bestAngles.beta };
  },
  note: 'This page writes a batch trade 1 first. Qiskit writes qubit 0 on the right, so its bitstring (Q) is the batch read backwards: the page’s 1110 is Qiskit’s 0111.',
};
document.getElementById('sandbox-open').addEventListener('click', () => openSandbox(SANDBOX));

// A card for a tapped batch: its trades, whether it settles, what beats it, and who proposed it
function batchCard(k) {
  const { S, done } = engine, L = ledgerOf(S.model), b = T.batch(L, k), o = done() ? S.run.outputs : null;
  const trades = b.bits.split('').map((v, i) => (v === '1' ? trade(i) : null)).filter(Boolean);
  const better = Array.from({ length: L.N }, (_, j) => j).filter((j) => L.feasible[j] && L.priority[j] > L.priority[k]);
  const best = T.best(L, Array.from({ length: L.N }, (_, j) => j));
  const proposed = o ? o.archive.find((a) => a.bits === b.bits) : null;
  showCard(`batch:${k}`, `Batch ${b.bits}`, [
    ['trades', trades.length ? trades.join(', ') : 'none'],
    ['priority', `${b.priority} points`],
    ['settles?', b.feasible ? 'yes: every account ends at zero or more' : `no: ${b.short.map(([a, r]) => `${NAMES[a]} ends short of ${r}`).join(', ')}`],
    ['beaten by', b.feasible ? (better.length ? `${better.length} settling batch${better.length > 1 ? 'es' : ''} of higher priority; the best is ${T.bits(best, L.n)} (${L.priority[best]})` : 'nothing: it is the best that settles')
      : `any settling batch is worth more than an overdraft; the best is ${T.bits(best, L.n)} (${L.priority[best]})`],
    ...(o ? [['proposed', proposed ? `at strength${proposed.strengths.length > 1 ? 's' : ''} ${proposed.strengths.map((w) => T.STRENGTHS[w]).join(', ')}` : 'not by this run']] : []),
  ], 'The Ledger part traces it account by account.', (() => {
    const tile = document.querySelector(`[data-batch="${k}"] rect`), fig = document.getElementById('plane').getBoundingClientRect();
    return tile && tile.getBoundingClientRect().x - fig.x > fig.width / 2 ? 'left' : 'right';
  })());
}

// Fig. 3: Q at the chosen strength, a cell per pair of trades, the diagonal the trades' own terms
function drawQ($, L) {
  document.querySelectorAll('#q-strength [data-q]').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.q === qStrength)));
  $('qubo-h').textContent = `Fig. 4 — Q at strength ${qStrength}`;
  const { q, offset } = T.qubo(L, qStrength), n = L.n, s = $('qubo');
  const top = Math.max(...q.flat().map(Math.abs), 1e-9);
  const lowest = (() => { const sc = T.scores(L, qStrength); let k = 0; for (let j = 1; j < L.N; j++) if (sc[j] < sc[k]) k = j; return k; })();
  $('qubo-note').innerHTML = `Accent: negative (a trade or pair the score rewards); ink: positive (one it discourages). c = ${offset.toFixed(3)}. At this strength the lowest score is <b>${T.bits(lowest, n)}</b>, which ${L.feasible[lowest] ? 'settles' : 'does not settle'}.`;
  if (!s.clientWidth) return;
  const w = s.clientWidth, pad = 26, cell = Math.min(40, (w - pad - 8) / n), size = pad + cell * n + 4;
  s.parentElement.style.height = `${size}px`;         // the figure's box: its svg fills it
  let out = '';
  for (let i = 0; i < n; i++) {
    out += `<text x="${pad + cell * (i + 0.5)}" y="14" font-size="10" text-anchor="middle" fill="var(--muted)">T${i + 1}</text>`;
    out += `<text x="${pad - 4}" y="${pad + cell * (i + 0.5) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">T${i + 1}</text>`;
    for (let j = 0; j < n; j++) {
      const v = q[i][j], a = Math.min(1, Math.abs(v) / top);
      out += `<rect x="${pad + cell * j}" y="${pad + cell * i}" width="${cell - 1}" height="${cell - 1}" fill="${v < 0 ? 'var(--accent)' : 'var(--ink)'}" fill-opacity="${(0.08 + 0.7 * a).toFixed(2)}"${i === j ? ' stroke="var(--ink)" stroke-width="1.2"' : ''}/>`;
      if (cell >= 30) out += `<text x="${pad + cell * (j + 0.5)}" y="${pad + cell * (i + 0.5) + 3}" font-size="9" text-anchor="middle" fill="${a > 0.55 ? 'var(--sheet)' : 'var(--ink)'}">${Math.abs(v) < 0.005 ? '0' : v.toFixed(2)}</text>`;
    }
  }
  s.innerHTML = out;
}
document.querySelectorAll('#q-strength [data-q]').forEach((b) => b.addEventListener('click', () => {
  qStrength = +b.dataset.q;
  if (engine) engine.refresh();
}));

// Tapping a tile traces its batch; in edit mode, tapping a number picks it for − and +
document.getElementById('plane').addEventListener('click', (ev) => {
  const cell = ev.target.closest('[data-cell]'), tile = ev.target.closest('[data-batch]');
  if (cell) {
    const [table, row, col] = cell.dataset.cell.split(':');
    sel = { table, row: +row, col };
    if (engine) { engine.refresh(); syncCell(engine.S.model, engine.$); }
  } else if (tile) {
    picked = +tile.dataset.batch;
    if (engine) { engine.refresh(); batchCard(picked); }
  }
});
