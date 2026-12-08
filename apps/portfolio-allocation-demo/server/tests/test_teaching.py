"""The page's teaching in a browser (Chromium, through Node's Playwright), served by the demo server with no service:
the page replays the notebook's cases, recorded. One test for each kind of teaching, as on the portfolio-selection
and finance-landscape pages (HANDOFF.md says how every demo teaches). Skipped where Node or Playwright is missing."""

import json
import pathlib
import subprocess

import pytest

from test_page import node_playwright, serve  # noqa: F401  (serve is a fixture)

SCRIPT = r"""
const { chromium } = require('playwright');
(async () => {
  const [url, steps] = [process.argv[1], process.argv[2]];
  const b = await chromium.launch(), errors = [], out = {};
  const p = await b.newPage({ viewport: { width: 1366, height: 820 }, reducedMotion: 'reduce' });
  p.on('pageerror', (e) => errors.push(e.message));
  await p.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await p.goto(url); await p.waitForFunction(() => document.getElementById('preset').options.length > 1);
  const text = async (sel) => (await p.textContent(sel)).replace(/\s+/g, ' ').trim();
  const ran = async () => { await p.click('#simulate');
    await p.waitForFunction(() => { const s = document.getElementById('step'); return s.value === s.max && !document.getElementById('simulate').disabled; }, null, { timeout: 60000 }); };
  await new (async () => {}).constructor('p', 'out', 'text', 'ran', steps)(p, out, text, ran);
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""

pytestmark = pytest.mark.skipif(not node_playwright(), reason="needs Node.js and its Playwright")


def look(url, steps) -> dict:
    """Open the page, run ``steps`` (the body of an async function of the page ``p``, a dict ``out`` to fill,
    ``text(selector)`` and ``ran()``, which simulates and waits for the replay's end), and return ``out``; the page
    must raise no error."""
    done = subprocess.run(["node", "-e", SCRIPT, url, steps], capture_output=True, text=True, timeout=180,
                          cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found.pop("errors") == []
    return found


def test_every_control_says_what_it_does(serve):
    """Each control a visitor uses, in the tools, the replay, the editor, the circuit chooser, the comparison's seeds
    and the Backend tab, has a tooltip saying what it does."""
    found = look(serve(), """
      const untitled = (sel) => p.$$eval(sel, (els) => els.filter((e) => e.offsetParent !== null && !e.title).map((e) => e.id || e.outerHTML.slice(0, 70)));
      await ran();
      out.tools = await untitled('#tools-view button, #tools-view select, #scrub button, #scrub input, #open-edit, #look');
      await p.click('.subtabs [data-part="score"]'); out.circuits = await untitled('#cpick button');
      await p.click('.subtabs [data-part="comparison"]'); out.seeds = await untitled('#seed button');
      await p.click('#tab-backend'); out.backend = await untitled('#shots');
      await p.click('#tab-algorithm'); await p.click('#open-edit');
      out.editor = await untitled('#editor button, #tools-edit button');
      out.sample = await p.$eval('#editor [data-set="risk_model"]', (b) => b.title);
    """)
    assert found["tools"] == [] and found["circuits"] == [] and found["seeds"] == [] and found["backend"] == []
    assert found["editor"] == [] and found["sample"] == "How the worst years are worked out: Gaussian"


def test_the_score_part_names_the_model_with_the_notebooks_expansion(serve):
    """The encoding k = a₀ + 2a₁, the notebook's expansion of STDY's variance (19a₀ + 76a₁ + 76a₀a₁), the cross term
    104 and the QUBO form, with numbers that are the page's own model's."""
    found = look(serve(), """
      await p.click('.subtabs [data-part="score"]');
      out.box = await text('#part-score .model-box');
      out.model = await p.evaluate(async () => {
        const M = await import('./js/model.js'), m = M.model(M.MENU), [mScale, vScale] = M.scales(m.mu, m.sigma);
        return { own: m.sigma[0][0], cross: m.sigma[0][1], mScale, vScale };
      });
    """)
    own, cross = found["model"]["own"], found["model"]["cross"]
    box = found["box"]
    assert "k = a₀ + 2a₁" in box and "xᵀQx + c" in box
    assert f"{own}(a₀ + 2a₁)² = {own}a₀ + {4 * own}a₁ + {4 * own}a₀a₁" in box          # 19, 76, 76
    assert f"2 × 1 × 2 × {cross} = {4 * cross}a₀b₁" in box                              # 104
    assert f"M = ${found['model']['mScale']} and V = {found['model']['vScale']}" in box   # $57 and 2952
