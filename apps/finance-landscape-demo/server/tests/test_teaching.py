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
