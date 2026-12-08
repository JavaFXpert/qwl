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
    assert many["width"] < few["width"]                                     # more shots, a narrower band (±$2.26 to ±$0.56)
    # the lowest score at each strength, as the replay reaches it: 1111, then 0011, then the notebook's 1110
    assert found["decide"] == {"0.25": [15], "0.5": [12], "1": [7]} and found["decideEnd"] == 0
    assert "± 0.100" in found["learn"]["bars"] and "about ±0.1: about 100 shots a basis" in found["learn"]["note"]
