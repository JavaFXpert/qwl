"""The pages' teaching, in a browser (Chromium, through Node's Playwright), served by the demo server without the
service (the pages replay their recorded runs): what each figure, control and part teaches, one test for each kind
of teaching, as on the portfolio-selection page. Skipped where Node or Playwright is not installed."""

import pytest

from test_page import node, node_playwright, serve  # noqa: F401  (serve is a fixture)

pytestmark = pytest.mark.skipif(not node_playwright(), reason="needs Node.js and its Playwright")
PAGES = ("decide", "price", "risk", "learn")


# ------------------------------------------------------------------------- every figure and control says what it is
EXPLAINS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  for (const page of ['decide', 'price', 'risk', 'learn']) {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click('#simulate');
    await pg.waitForFunction(() => document.getElementById('step-out').textContent.trim() !== ''
      || /Test log loss/.test(document.getElementById('hint').textContent), null, { timeout: 30000 });
    await pg.click('#tab-backend'); await pg.waitForTimeout(300);
    // every control a visitor can use, in the tools, the header and the Backend tab: what it does
    const untitled = await pg.$$eval('#tools-view button, #tools-view select, #scrub button, #scrub input, #open-edit, #open-fits, #look, #setting',
      (els) => els.filter((e) => e.offsetParent !== null && !e.title).map((e) => e.id || e.outerHTML.slice(0, 60)));
    const fig = await pg.$eval('#plane', (s) => s.textContent);
    const noise = await pg.$eval('#noise', (s) => s.textContent);
    await pg.click('#tab-algorithm');
    let editing = '';
    if (await pg.isVisible('#open-edit')) { await pg.click('#open-edit'); await pg.waitForTimeout(300); editing = (await pg.textContent('#hint')).trim();
      const knobs = await pg.$$eval('#tools-edit [data-knob]', (els) => els.filter((e) => !e.getAttribute('aria-label') && !e.textContent.trim()).length);
      out[page + ':blank-knobs'] = knobs; }
    out[page] = { untitled, fig, noise, editing };
    await pg.close();
  }
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_every_figure_axis_and_control_says_what_it_means(serve):
    found = node(EXPLAINS, serve().replace("price.html", ""))
    for page in PAGES:
        assert found[page]["untitled"] == [], (page, found[page]["untitled"])           # each control has a title
    assert "feature x₁ high" in found["learn"]["fig"] and "feature x₂ high" in found["learn"]["fig"]    # Learn's axes
    assert "highest priority first" in found["decide"]["fig"]
    assert "share of samples that settle" in found["decide"]["noise"] and "strength" in found["decide"]["noise"]
    editors = {"price": ("Strike:", "Up and Down:", "Rate:"), "risk": ("Default:", "LGD:", "ρ:", "Severe:"),
               "decide": ("buyer pays the cash", "Priority is points")}
    for page, words in editors.items():                                     # each editor says what its numbers mean
        assert all(w in found[page]["editing"] for w in words), (page, found[page]["editing"])
        assert found[page + ":blank-knobs"] == 0
    assert found["learn"]["editing"] == ""                                  # Learn has no editor


# ------------------------------------------------------------------------- the model each algorithm works on
MODEL = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const open = async (page, part) => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(300);
    return pg;
  };
  let pg = await open('decide', 'penalty');
  out.decide = {};
  for (const q of ['0.25', '1']) {
    await pg.click(`#q-strength [data-q="${q}"]`); await pg.waitForTimeout(200);
    out.decide[q] = { heading: await pg.textContent('#qubo-h'), note: await pg.textContent('#qubo-note'),
                      cells: await pg.$$eval('#qubo rect', (r) => r.length), formula: await pg.textContent('#part-penalty .model-box') };
  }
  await pg.close();
  for (const page of ['price', 'risk']) { pg = await open(page, 'circuit'); out[page] = await pg.textContent('#model-box'); await pg.close(); }
  pg = await open('learn', 'features'); out.learnModel = await pg.textContent('#part-features .model-box');
  await pg.click('#simulate'); await pg.waitForFunction(() => /Test log loss/.test(document.getElementById('hint').textContent), null, { timeout: 30000 });
  await pg.click('.subtabs [data-part="results"]'); await pg.waitForTimeout(300);
  out.weights = await pg.$$eval('#weight-rows span', (s) => s.map((x) => x.textContent));
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_each_page_names_and_shows_the_model_its_algorithm_works_on(serve):
    found = node(MODEL, serve().replace("price.html", ""))
    weak, usual = found["decide"]["0.25"], found["decide"]["1"]
    assert "score(x) = xᵀ Q x + c" in usual["formula"] and weak["cells"] == usual["cells"] == 16     # Q is 4 × 4
    assert weak["heading"].endswith("strength 0.25") and "lowest score is 1111, which does not settle" in weak["note"]
    assert "lowest score is 1110, which settles" in usual["note"]                   # the notebook's best, from strength 1
    assert "a = Σᵢ pᵢ · payoffᵢ / bound = 0.3750 = sin²θ" in found["price"] and "$14.29 exactly" in found["price"]
    assert "0.0820 = sin²θ" in found["risk"] and "8.20% exactly" in found["risk"]
    assert "L(θ) = Πₖ" in found["price"] and "sin²((2k + 1)θ)" in found["risk"]
    assert "φ(x) = (⟨IZ⟩, ⟨ZI⟩, ⟨IX⟩, ⟨XI⟩, ⟨ZZ⟩)" in found["learnModel"] and "p(label 1) = σ(w · z + w₀)" in found["learnModel"]
    rows = found["weights"][3:]                                             # after the three headings
    assert [rows[i] for i in (0, 4, 8)] == ["original", "quadratic", "quantum"]   # each fit's intercept and weights


# ------------------------------------------------------------------------- tap an item in Fig. 1 for its card
CARDS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const ran = async (page) => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click('#simulate');
    await pg.waitForFunction(() => /Every strength|All four methods/.test(document.getElementById('step-out').textContent)
      || /Test log loss/.test(document.getElementById('hint').textContent), null, { timeout: 30000 });
    await pg.waitForTimeout(300);
    return pg;
  };
  const card = (pg) => pg.evaluate(() => { const c = document.getElementById('card'); return c && !c.hidden ? c.textContent.replace(/\s+/g, ' ') : null; });
  let pg = await ran('decide');
  await pg.click('[data-batch="15"]'); out.decide = await card(pg);                       // 1111
  await pg.keyboard.press('Escape');                                                      // a card may cover other tiles
  await pg.click('[data-batch="7"]'); out.decide1110 = await card(pg);                    // bits 1110 are index 7
  await pg.click('.card-close'); out.decideClosed = await card(pg);
  await pg.close();
  for (const page of ['price', 'risk']) {
    pg = await ran(page);
    await pg.click('[data-method="monte_carlo"] rect'); out[page] = await card(pg);
    out[page + 'Place'] = await pg.evaluate(() => ({ inFigure: !!document.querySelector('#plane-fig #card'), hint: document.getElementById('hint').hidden,
      afterHint: document.getElementById('hint').nextElementSibling.id }));
    out[page + 'Ring'] = await pg.$$eval('#plane circle[r="10"]', (c) => c.length);
    await pg.click('[data-method="monte_carlo"] rect'); out[page + 'Again'] = await card(pg);     // the same tap closes it
    await pg.$eval('[data-method="exact"] line', (l) => l.dispatchEvent(new MouseEvent('click', { bubbles: true })));  // a line: no width to aim at
    out[page + 'Exact'] = await card(pg);
    await pg.close();
  }
  pg = await ran('learn');
  const at = await pg.$eval('#plane circle[r="5"]', (c) => { const r = c.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
  await pg.mouse.click(at[0], at[1]); await pg.waitForTimeout(200);
  out.learn = await card(pg); out.ring = await pg.$$eval('#plane circle[r="11"]', (c) => c.length);
  await pg.keyboard.press('Escape'); await pg.waitForTimeout(200);
  out.learnClosed = await card(pg); out.ringAfter = await pg.$$eval('#plane circle[r="11"]', (c) => c.length);
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_tapping_an_item_in_fig_1_opens_a_card_saying_what_it_is_and_how_it_compares(serve):
    found = node(CARDS, serve().replace("price.html", ""))
    assert "Batch 1111" in found["decide"] and "no: A ends short of cash" in found["decide"]
    assert "the best is 1110 (21)" in found["decide"] and "proposed" in found["decide"]
    assert "Batch 1110" in found["decide1110"] and "nothing: it is the best that settles" in found["decide1110"]
    assert found["decideClosed"] is None
    for page in ("price", "risk"):
        assert found[page].startswith("Monte Carlo") and "random draws on a classical computer" in found[page]
        assert "95%" in found[page] and "estimates so far." in found[page]
        assert found[page + "Again"] is None and "The exact answer" in found[page + "Exact"]
        assert found[page + "Place"] == {"inFigure": False, "hint": True, "afterHint": "card"}   # below Fig. 1, for the hint
        assert found[page + "Ring"] == 1                                    # the method tapped, ringed
    assert "x₁ = 1.23, x₂ = −0.75" in found["learn"] and "test: scored once" in found["learn"]
    assert "originalp = " in found["learn"] and found["ring"] == 1                 # textContent: no space between cells
    assert found["learnClosed"] is None and found["ringAfter"] == 0        # closing the card unmarks the point


# ------------------------------------------------------------------------- what a setting means, drawn
SETTINGS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const open = async (page) => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    return pg;
  };
  let pg = await open('price');
  out.bandElsewhere = await pg.$$eval('[data-band]', (g) => g.length);               // the Contract part is open
  await pg.click('.subtabs [data-part="estimate"]'); await pg.waitForTimeout(200);
  await pg.click('#tab-backend');
  for (const shots of ['64', '1024']) {
    await pg.selectOption('#setting', shots); await pg.waitForTimeout(200);
    out['price' + shots] = { text: await pg.$eval('[data-band] text', (t) => t.textContent), width: await pg.$eval('[data-band] rect', (r) => +r.getAttribute('width')) };
  }
  await pg.close();
  pg = await open('decide');
  await pg.click('#simulate');
  out.decide = {};
  for (const [frame, strength] of [[0, '0.25'], [1, '0.5'], [2, '1']]) {
    await pg.waitForFunction((s) => document.getElementById('step-out').textContent.startsWith(`Strength ${s} `), strength, { timeout: 30000 });
    out.decide[strength] = await pg.$$eval('[data-lowest]', (t) => t.map((x) => +x.getAttribute('data-lowest')));
  }
  await pg.waitForFunction(() => /Every strength/.test(document.getElementById('step-out').textContent), null, { timeout: 30000 });
  out.decideEnd = await pg.$$eval('[data-lowest]', (t) => t.length);
  await pg.close();
  pg = await open('learn');
  await pg.click('#tab-backend'); await pg.selectOption('#setting', '0.1'); await pg.waitForTimeout(200);
  out.learn = { bars: await pg.$eval('#prec', (s) => s.textContent), note: await pg.textContent('#prec-note') };
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_what_each_setting_means_is_drawn(serve):
    found = node(SETTINGS, serve().replace("price.html", ""))
    few, many = found["price64"], found["price1024"]
    assert few["text"] == "± $2.26: ordinary sampling at 256 shots" and many["text"].endswith("at 4,096 shots")
    assert found["bandElsewhere"] == 0                                      # drawn only while the Estimate part is open
    assert many["width"] < few["width"]                                     # more shots, a narrower band (±$2.26 to ±$0.56)
    # the lowest score at each strength, as the replay reaches it: 1111, then 0011, then the notebook's 1110
    assert found["decide"] == {"0.25": [15], "0.5": [12], "1": [7]} and found["decideEnd"] == 0
    assert "± 0.100" in found["learn"]["bars"] and "about ±0.1: about 100 shots a basis" in found["learn"]["note"]


# ------------------------------------------------------------------------- the key picture, live with a control
LIVE = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const open = async (page, part) => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(300);
    return pg;
  };
  const slide = (pg, id, v) => pg.$eval(id, (r, v) => { r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })); }, v);
  let pg = await open('decide', 'ledger');
  const bars = () => pg.$$eval('#balances rect', (r) => r.map((x) => x.getAttribute('fill')));
  out.decide = { before: await bars() };
  await pg.click('#trade-switch [data-t="3"]'); await pg.waitForTimeout(200);                // T4 in: 1111
  out.decide.after = await bars(); out.decide.labels = await pg.$eval('#balances', (s) => s.textContent);
  await pg.close();
  pg = await open('price', 'contract');
  for (const k of ['90', '120']) { await slide(pg, '#try-strike', k); await pg.waitForTimeout(150);
    out['price' + k] = { said: await pg.textContent('#try-strike-out'), fig: await pg.$eval('#payoff', (s) => s.textContent), rows: await pg.textContent('#scen-rows') }; }
  out.priceModel = await pg.textContent('#p-meta');
  await pg.close();
  pg = await open('risk', 'dependence');
  for (const r of ['0', '1']) { await slide(pg, '#try-rho', r); await pg.waitForTimeout(150); out['risk' + r] = await pg.textContent('#dep-note'); }
  await pg.close();
  pg = await open('learn', 'fair');
  out.tune = await pg.$$eval('#tune circle[r="6"]', (c) => c.length);
  await pg.selectOption('#preset', 'circles'); await pg.waitForTimeout(400);
  out.tuneCircles = await pg.$eval('#tune', (s) => s.innerHTML.length);
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_the_notebooks_key_picture_moves_with_the_pages_controls(serve):
    found = node(LIVE, serve().replace("price.html", ""))
    d = found["decide"]                                     # 1110 settles; switching T4 in leaves A's cash below zero
    assert "var(--accent)" not in d["before"] and "var(--accent)" in d["after"] and "−$50" in d["labels"]
    assert found["price90"]["said"].startswith("$90: worth") and "K $90" in found["price90"]["fig"]
    assert found["price120"]["said"] == "$120: worth $4.76 today" and "up $130 → $10" in found["price120"]["fig"]
    assert "strike $100" in found["priceModel"].lower()                     # the model itself is untouched
    assert "1.00% independent, 1.00% at ρ = 0" in found["risk0"]            # the tail: 1% with no dependence
    assert "10.00% at ρ = 1" in found["risk1"] and "$10.00 independent, $10.00 at ρ = 1" in found["risk1"]   # the expected loss stays
    assert found["tune"] == 3 and found["tuneCircles"] > 0                  # each representation's chosen C


# ------------------------------------------------------------------------- the notebook's hand calculations
CALC = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const open = async (page, part) => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(300);
    return pg;
  };
  let pg = await open('decide', 'ledger');
  out.decideStart = await pg.textContent('#net-h');
  await pg.click('#trade-switch [data-t="2"]'); await pg.waitForTimeout(150);          // T3 out: 1100
  out.decide1100 = { head: await pg.textContent('#net-h'), note: await pg.textContent('#net-note') };
  await pg.close();
  pg = await open('price', 'price');
  out.priceStart = await pg.textContent('#c-out');
  await pg.fill('#c-strike', '110'); await pg.waitForTimeout(150); out.price110 = await pg.textContent('#c-out');
  await pg.fill('#c-down', '110'); await pg.waitForTimeout(150); out.priceBad = await pg.textContent('#c-out');
  await pg.close();
  pg = await open('risk', 'dependence');
  out.riskStart = await pg.textContent('#c-mix');
  await pg.fill('#c-rho', '0'); await pg.waitForTimeout(150); out.risk0 = await pg.textContent('#c-mix');
  await pg.close();
  pg = await open('learn', 'observe');
  out.learn1 = await pg.textContent('#c-err');
  await pg.selectOption('#c-y', '0'); await pg.waitForTimeout(150); out.learn0 = await pg.textContent('#c-err');
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_the_notebooks_hand_calculations_are_calculators_on_the_page(serve):
    found = node(CALC, serve().replace("price.html", ""))
    assert found["decideStart"].startswith("Batch 1110") and found["decide1100"]["head"].startswith("Batch 1100")
    assert "T1, T2: 15 points" in found["decide1100"]["note"] and "settles" in found["decide1100"]["note"]
    assert "$14.29" in found["priceStart"] and "= 0.500" in found["priceStart"]              # the notebook's call
    assert "$10.00 on the date" in found["price110"] and "0.2500" in found["price110"] and "$9.52" in found["price110"]
    assert "free money" in found["priceBad"].lower() or "no free" in found["priceBad"].lower()
    assert "88.20%" in found["riskStart"] and "8.20%" in found["riskStart"] and "add to 100.00%" in found["riskStart"]
    assert "81.00%" in found["risk0"] and "loan 1 defaults: 10.00%" in found["risk0"]          # the notebook's table at ρ = 0
    assert "(0.8 − 1)² = 0.0400" in found["learn1"] and "(0.8 − 0)² = 0.6400" in found["learn0"]


# ------------------------------------------------------------------------- a check on every part, worked out from the page
CHECKS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  for (const page of ['decide', 'price', 'risk', 'learn']) {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    await pg.click('#simulate');
    await pg.waitForFunction(() => /Every strength|All four methods/.test(document.getElementById('step-out').textContent)
      || /Test log loss/.test(document.getElementById('hint').textContent), null, { timeout: 30000 });
    out[page] = {};
    for (const part of await pg.$$eval('.subtabs [data-part]', (t) => t.map((x) => x.dataset.part))) {
      await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(150);
      const c = `#check-${part}`;
      const hidden = await pg.$eval(c, (e) => !e.querySelector('details').open && !e.querySelector('details .note').checkVisibility());
      await pg.click(`${c} summary`); await pg.waitForTimeout(100);
      out[page][part] = { hidden, q: await pg.$eval(`${c} > p:nth-of-type(2)`, (p) => p.textContent), a: await pg.$eval(`${c} details .note`, (p) => p.textContent) };
    }
    await pg.close();
  }
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_every_algorithm_part_has_a_check_worked_out_from_the_page_its_answer_hidden(serve):
    found = node(CHECKS, serve().replace("price.html", ""))
    parts = {"decide": 5, "price": 6, "risk": 6, "learn": 5}
    for page, n in parts.items():
        assert len(found[page]) == n and all(c["hidden"] and c["q"] and c["a"] for c in found[page].values()), page
    d, p, r, lr = found["decide"], found["price"], found["risk"], found["learn"]
    assert "0010" in d["ledger"]["q"] and "C ends at −$20" in d["ledger"]["a"]          # T3 alone, the notebook's lesson
    assert "64 batches" in d["batches"]["a"] and "384 checks" in d["batches"]["a"]
    assert d["penalty"]["a"].startswith("No. 1111 scores lowest") and "At most 16" in d["propose"]["a"]
    assert "$5.00" in p["contract"]["a"] and "0.400" in p["price"]["a"] and "0.1875" in p["circuit"]["a"]
    assert "4,608" in p["estimate"]["a"]                                    # the recorded run's uses of A and its inverse
    assert "4,096" in p["judge"]["a"] or "16,384" in p["judge"]["a"]
    assert "$4.00" in r["loans"]["a"] and "10%" in r["dependence"]["a"] and "both" in r["circuit"]["a"]
    assert "0.6931" not in lr["observe"]["a"] and "C = " in lr["fair"]["a"] and "2.1" in lr["judge"]["a"]
    assert "quadratic" in lr["results"]["q"] and lr["results"]["a"].startswith("0.429 − 0.362")


# ------------------------------------------------------------------------- a sandbox of the quantum step
SANDBOX = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  const open = async (page, part, hash = '') => {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html' + hash); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    if (part) { await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(200); await pg.click('#sandbox-open'); }
    await pg.waitForTimeout(300);
    return pg;
  };
  const bars = (pg) => pg.$$eval('#sandbox [data-basis] rect', (r) => r.map((x) => +x.getAttribute('height')));
  const says = (pg) => pg.textContent('#sandbox .sb-says');
  const slide = (pg, key, v) => pg.$eval(`[data-slider="${key}"]`, (r, v) => { r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })); }, v);
  let pg = await open('decide', 'propose');
  await pg.click('[data-stage="start"]'); out.dStart = await bars(pg);
  await pg.click('[data-stage="cost"]'); out.dCost = await bars(pg);
  await pg.click('[data-best]'); out.dBest = await says(pg);
  out.dLabels = await pg.$eval('#sandbox [data-basis="7"]', (g) => g.textContent);              // 1110
  await pg.close();
  pg = await open('price', null, '#sandbox');
  out.pOpen = await pg.evaluate(() => document.getElementById('sandbox').open);
  out.p = [];
  for (const k of ['0', '1', '2', '3']) { await slide(pg, 'before', k); await pg.click('[data-stage="again"]'); out.p.push(await says(pg)); }
  await slide(pg, 'before', '0'); await pg.click('[data-stage="flip"]'); out.pFlip = await says(pg);
  await pg.close();
  pg = await open('risk', null); out.riskLink = await pg.getAttribute('#sandbox-link', 'href'); await pg.close();
  pg = await open('learn', 'features');
  await slide(pg, 'x1', '0.8'); await slide(pg, 'x2', '-0.5'); await pg.click('[data-stage="ry0b"]');
  out.lSays = await says(pg);
  out.lExact = await pg.evaluate(async () => {
    const L = await import('./js/learning.js'), a = (Math.PI / 2) * Math.tanh(0.8), b = (Math.PI / 2) * Math.tanh(-0.5);
    return L.exactFeatures([a, b, a * b]).map((x) => x.toFixed(3));
  });
  const rounded = async () => (await bars(pg)).map((v) => v.toFixed(6));
  await pg.click('[data-stage="rz"]'); const afterRz = await rounded(); await pg.click('[data-stage="cx"]'); out.lRzMovesNothing = JSON.stringify(afterRz) === JSON.stringify(await rounded());
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_a_sandbox_steps_the_quantum_step_through_its_layers_on_the_smallest_example(serve):
    import math

    found = node(SANDBOX, serve().replace("price.html", ""))
    start, cost = [round(v, 6) for v in found["dStart"]], [round(v, 6) for v in found["dCost"]]
    assert len(set(start)) == 1 and start == cost                           # 1/16 each; a phase alone moves nothing
    assert "0.093" in found["dBest"] and "settle" in found["dBest"] and "Q 0111" in found["dLabels"]   # Qiskit's order
    theta = math.asin(math.sqrt(0.375))
    for k, said in enumerate(found["p"]):                                    # after k + 1 steps: sin²((2k + 3)θ)
        assert f"{math.sin((2 * k + 3) * theta) ** 2:.3f}" in said, (k, said)
    assert found["pOpen"] and "0.375" in found["pFlip"]                      # flipping signs leaves the probability
    assert found["riskLink"] == "price.html#sandbox"
    assert all(v in found["lSays"] for v in found["lExact"])                 # the last gate gives the exact features
    assert found["lRzMovesNothing"]                                          # RZ turns phases only


# ------------------------------------------------------------------------- every check asks the reader to think first
THINK = r"""
const { chromium } = require('playwright');
(async () => {
  const [base] = process.argv.slice(1);
  const b = await chromium.launch(); const errors = []; const out = {};
  for (const page of ['decide', 'price', 'risk', 'learn']) {
    const pg = await b.newPage({ viewport: { width: 1366, height: 800 } });
    pg.on('pageerror', (e) => errors.push(`${page}: ${e.message}`));
    await pg.goto(base + page + '.html'); await pg.waitForFunction(() => document.getElementById('preset').options.length > 1);
    for (const part of await pg.$$eval('.subtabs [data-part]', (t) => t.map((x) => x.dataset.part))) {
      await pg.click(`.subtabs [data-part="${part}"]`); await pg.waitForTimeout(100);       // the drawn checks appear
    }
    out[page] = await pg.$$eval('.check', (cs) => cs.map((c) => ({
      label: c.querySelector('.label').textContent, think: !!c.querySelector(':scope > .think'),
      before: c.querySelector(':scope > .think') && c.querySelector(':scope > .think').nextElementSibling.tagName,
      dialog: !!c.closest('dialog') })));
    await pg.close();
  }
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_every_check_asks_the_reader_to_think_first_and_sits_in_the_page(serve):
    """HANDOFF.md's convention: a label, the question, "Think it through first, then look", then the answer behind a
    toggle; checks sit in the parts, not in a dialog of their own (the self-check tab of "Where this fits" is one)."""
    found = node(THINK, serve().replace("price.html", ""))
    for page in ("decide", "price", "risk", "learn"):
        checks = found[page]
        assert all(c["think"] and c["before"] == "DETAILS" for c in checks), page
        worked = [c for c in checks if c["label"] == "Check · worked out from this page"]
        assert len(worked) == {"decide": 5, "price": 6, "risk": 6, "learn": 5}[page]      # one on every part
        assert not any(c["dialog"] for c in worked)                       # in the parts, not in a dialog
        assert sum(1 for c in checks if c["label"].startswith("Check your understanding")) >= 3   # the notebook's
