"""The page's teaching features in a browser (Chromium, through Node's Playwright), served by the demo server with
no service: the page replays the notebook's ten assets, recorded. Skipped where Node or Playwright is not installed."""

import json
import pathlib
import re
import subprocess

import numpy as np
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
  await p.waitForFunction(() => { const s = document.getElementById('step'); return s.value === s.max; });
  const text = async (sel) => (await p.textContent(sel)).replace(/\s+/g, ' ').trim();
  await new (async () => {}).constructor('p', 'out', 'text', steps)(p, out, text);
  out.errors = errors; console.log(JSON.stringify(out)); await b.close();
})();
"""

pytestmark = pytest.mark.skipif(not node_playwright(), reason="needs Node.js and its Playwright")


def look(url, steps) -> dict:
    """Open the page at the end of its replay, run ``steps`` (the body of an async function of the page ``p``, a
    dict ``out`` to fill and ``text(selector)``), and return ``out``; the page must raise no error."""
    done = subprocess.run(["node", "-e", SCRIPT, url, steps], capture_output=True, text=True, timeout=120,
                          cwd=pathlib.Path(__file__).parent)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found.pop("errors") == []
    return found


def test_a_tapped_portfolio_says_what_it_is_and_what_beats_it(serve):
    """Tapping a dot in Fig. 1 opens a card on that portfolio, and Fig. 6 follows it; closing the card goes back."""
    found = look(serve(), """
      await p.click('.subtabs button[data-part="choice"]');                         // where Fig. 6 is
      const box = await (await p.$('#plane')).boundingBox();
      await p.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.5);      // the middle of the cloud
      out.card = await text('#pick'); out.hint = await p.isVisible('#hint'); out.tail = await text('#tail-title');
      out.rings = await p.$$eval('#plane text', (t) => t.map((x) => x.textContent).filter((s) => s === 'tapped' || s === 'beats it'));
      await p.click('#pick [data-act=close]');
      out.closed = { card: await p.isVisible('#pick'), hint: await p.isVisible('#hint'), tail: await text('#tail-title') };
    """)
    assert re.search(r"\b[01]{10}\b", found["card"]) and "1 buys a lot" in found["card"]
    assert re.search(r"Profit \$[\d.]+ a year, risk \$[\d.]+; its worst 5% of years lose .*: (passes|fails) the rule",
                     found["card"])
    assert "Beaten on both by" in found["card"] and sorted(found["rings"]) == ["beats it", "tapped"]
    assert not found["hint"] and "tapped portfolio" in found["tail"]
    assert found["closed"] == {"card": False, "hint": True, "tail": found["closed"]["tail"]}
    assert "chosen portfolio" in found["closed"]["tail"]


def test_the_score_part_draws_each_weights_line_of_equal_score(serve):
    """With the Score part open, Fig. 1 draws the lowest score at the chosen weight on its line of equal score, and
    says how many front portfolios some weight's line touches; stepping the weight moves it; other parts do not."""
    found = look(serve(), """
      const lowest = async () => (await p.$$eval('#plane text', (t) => t.map((x) => x.textContent))).filter((s) => s.startsWith('lowest score'));
      out.model = await lowest();
      await p.click('.subtabs button[data-part="score"]'); out.first = await lowest();
      for (let i = 0; i < 2; i++) await p.click('#w-next');
      out.next = await lowest(); out.note = await text('#score-note');
      out.dotted = await p.$$eval('#plane polyline', (l) => l.filter((x) => x.getAttribute('stroke-dasharray') === '1 4').length);
    """)
    assert found["model"] == [] and found["first"] == ["lowest score, w = 0.500"]
    assert found["next"] == ["lowest score, w = 0.750"] and found["dotted"] == 1
    assert "Only 13 of the 54 front portfolios" in found["note"]       # the notebook's ten assets


def test_each_part_asks_a_question_and_answers_it_from_the_menu(serve):
    """Each Algorithm part ends with a check: a question whose answer stays hidden until asked for, and is worked out
    from the menu on the page. It sits in the part, beside what it asks about, as on the finance-landscape pages."""
    found = look(serve(), """
      for (const part of ['model', 'score', 'circuit', 'training', 'archive', 'choice']) {
        await p.click(`.subtabs button[data-part="${part}"]`);
        const c = `#check-${part}`;
        const before = await p.isVisible(`${c} details .note`);
        await p.click(`${c} summary`);
        out[part] = { q: await text(`${c} > p:nth-of-type(2)`), before, a: await text(`${c} details .note`),
                      think: await text(`${c} > p:nth-of-type(3)`), dialog: await p.$$eval('dialog#check', (d) => d.length) };
      }
    """)
    assert all(not f["before"] and f["q"].endswith("?") and f["a"] for f in found.values())     # hidden until asked
    assert all(f["think"] == "Think it through first, then look." and f["dialog"] == 0 for f in found.values())   # inline
    assert "1,024 portfolios still comes up one time in 1,024" in found["circuit"]["a"]
    assert "twice their covariance" in found["model"]["a"]
    assert re.search(r"\$[\d.]+ at 5%, .* at 1%", found["choice"]["a"])


def test_two_assets_tapped_in_the_model_part_are_worked_out_as_a_pair(serve):
    """Tapping two assets in the Model part's table works out their pair's variance and risk, and outlines the
    pair's cells in Fig. 2; another preset clears the pair."""
    found = look(serve(), """
      await p.click('.subtabs button[data-part="model"]');
      await p.click('#menu-rows [data-asset="1"]'); await p.click('#menu-rows [data-asset="4"]');     // GROW, HEDG
      out.note = await text('#pair-note');
      out.cells = await p.$$eval('#cov rect', (r) => r.filter((x) => x.getAttribute('fill') === 'none').length);
      await p.selectOption('#preset', { index: 1 });
      out.after = await text('#pair-note');
    """)
    assert found["note"].startswith("GROW + HEDG: variance 93 + 26 + 2 × (−30) = 59, so risk $7.68 for $10 of profit")
    assert "Less risk than one of them alone" in found["note"]
    assert found["cells"] == 2 and found["after"] == "Tap two assets to see what holding both does to the risk."


def _two_assets(gamma, beta, stage):
    """The sandbox's circuit, by matrices: the course notebook's two assets at w = 0.5, index bit 0 for A."""
    score = np.array([0.50, 0.35, 0.55, 0.30])
    psi = np.full(4, 0.5, complex)
    if stage != "start":
        psi = psi * np.exp(-1j * gamma * (score - 0.425) / 0.10)            # exp(-i gamma H / kappa)
    if stage == "mix":
        rx = np.array([[np.cos(beta), -1j * np.sin(beta)], [-1j * np.sin(beta), np.cos(beta)]])
        psi = np.kron(rx, rx) @ psi
    p = np.abs(psi) ** 2
    return p, p @ score


def test_the_two_asset_sandbox_shows_what_each_layer_does(serve):
    """The Circuit part's sandbox: after the cost layer alone every probability is 25%; the mixer moves probability
    toward low scores, as the matrices say; the best angles are one layer's lowest average; A's bit is written
    first, and last in Qiskit's order."""
    found = look(serve(), """
      const read = async () => ({ avg: await text('#sb-avg'), gamma: Number(await p.inputValue('#sb-gamma')),
        beta: Number(await p.inputValue('#sb-beta')),
        bars: await p.$$eval('#sb-bars text', (t) => t.map((x) => x.textContent).filter((s) => s.endsWith('%'))),
        labels: await p.$$eval('#sb-bars text', (t) => t.map((x) => x.textContent).filter((s) => / · |^Qiskit/.test(s))) });
      await p.click('.subtabs button[data-part="circuit"]'); await p.click('#sandbox-open');
      out.mix = await read();
      await p.click('#sb-stage [data-stage=cost]'); await p.fill('#sb-gamma', '1.2');
      out.cost = await read(); out.says = await text('#sb-says');
      await p.click('#sb-best'); out.best = await read();
    """)
    assert found["cost"]["bars"] == ["25.0%"] * 4 and "still 25%" in found["says"]
    assert found["cost"]["avg"].startswith("Average score 0.425")
    for stage in ("mix", "best"):
        got = found[stage]
        p, avg = _two_assets(got["gamma"], got["beta"], "mix")
        assert got["bars"] == [f"{100 * p[k]:.1f}%" for k in (0, 2, 1, 3)]        # logical order: 00, 01, 10, 11
        assert got["avg"].startswith(f"Average score {avg:.3f}")
    grid = [_two_assets(g, b, "mix")[1] for g in np.arange(0, 3.145, 0.01) for b in np.arange(-1.57, 1.575, 0.01)]
    assert found["best"]["avg"].startswith(f"Average score {min(grid):.3f}") and abs(min(grid) - 0.3316) < 1e-3
    assert found["best"]["labels"] == ["00 · none", "Qiskit 00", "01 · B", "Qiskit 10", "10 · A", "Qiskit 01",
                                       "11 · A + B", "Qiskit 11"]


def test_every_control_says_what_it_does(serve):
    """As on the finance-landscape pages: each control a visitor uses, in the tools, the rule, the replay, the editor,
    the Score part and the sandbox, has a tooltip saying what it does."""
    found = look(serve(), """
      const untitled = (sel) => p.$$eval(sel, (els) => els.filter((e) => !e.title).map((e) => e.id || e.outerHTML.slice(0, 60)));
      out.tools = await untitled('#tools-view button, #tools-view select, #scrub button, #scrub input, #rule button, #open-edit, #look');
      await p.click('#open-edit'); await p.waitForTimeout(200);
      out.edit = await untitled('#tools-edit button');
      await p.click('#cancel-edit');
      await p.click('.subtabs button[data-part="score"]'); out.score = await untitled('#w-prev, #w-next');
      await p.click('.subtabs button[data-part="circuit"]'); await p.click('#sandbox-open'); await p.waitForTimeout(200);
      out.sandbox = await untitled('#sandbox [data-stage], #sandbox input, #sb-best');
      out.open = await p.$eval('#sandbox-open', (b) => b.title);
    """)
    assert found["tools"] == [] and found["edit"] == [] and found["score"] == [] and found["sandbox"] == []


def test_the_glossary_gives_the_courses_terms_this_page_uses(serve):
    """The header's Glossary opens a dialog of the course glossary's terms that this page uses, in the notebooks'
    words, and closes again."""
    found = look(serve(), """
      out.title = await p.$eval('#open-review', (b) => b.title);
      await p.click('#open-review'); out.open = await p.$eval('#review', (d) => d.open);
      out.tabs = await p.$$eval('#review [role="tab"]', (els) => els.length);
      out.terms = await p.$$eval('#review dt', (els) => els.map((e) => e.textContent));
      out.ising = await text('#review dl');
      await p.click('#close-review'); out.closed = await p.$eval('#review', (d) => !d.open);
    """)
    assert found["title"] and found["open"] and found["closed"]
    assert found["tabs"] == 0                                                    # the glossary alone, no tabs
    assert len(found["terms"]) == 16 and "Ising operator" in found["terms"] and "VaR (value at risk)" in found["terms"]
    assert "Penalty (λ)" not in found["terms"]                                   # this page has no penalty
    assert "Pauli Z signs (+1 for bit 0, −1 for bit 1)" in found["ising"]


def test_the_choice_part_audits_the_run_on_show(serve):
    """The Choice part ends with "Audit this run": the course's seven evidence questions answered for the menu, the
    rule and the run on show, the distinction for optimization, and Check 1.7 behind a toggle. A stricter rule is
    answered at once."""
    found = look(serve(), """
      await p.click('.subtabs button[data-part="choice"]');
      out.heads = await p.$$eval('#audit .head', (els) => els.map((e) => e.textContent));
      out.audit = await text('#audit');
      out.shut = await p.$eval('#audit details', (d) => !d.open);
      out.limit = await text('.limit-out');
      await p.click('.limit-less'); out.stricter = await text('#audit'); out.limit2 = await text('.limit-out');
    """)
    assert found["heads"] == ["Problem and data", "Assumptions", "Execution", "Comparator", "Metric",
                              "Total computation", "Remaining uncertainty"]
    a = found["audit"]
    assert "portfolios. Small enough to check every one." in a and "recorded: no noise." in a
    assert f"with a limit of {found['limit']}" in a and "Chosen: $" in a and "of the exact front’s" in a
    assert "For optimization: Separate the quality and feasibility of a candidate" in a and found["shut"]
    assert found["limit2"] != found["limit"] and f"with a limit of {found['limit2']}" in found["stricter"]
