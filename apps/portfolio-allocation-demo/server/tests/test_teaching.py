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


def test_a_tapped_holding_says_how_it_compares(serve):
    """The card says whether an allowed holding beats the tapped one on both net profit and risk, and by how much;
    Fig. 1 rings that holding and shades the corner of everything that would beat it. A holding on the allowed front
    says so."""
    found = look(serve(), """
      await ran();
      const dots = await p.$$eval('#plane circle', (cs) => cs.filter((c) => c.getAttribute('fill') === 'var(--ink)' && +c.getAttribute('r') >= 3)
        .map((c) => { const b = c.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }));
      out.dots = dots.length;
      for (const [x, y] of dots) {
        await p.mouse.click(x, y); await p.waitForTimeout(80);
        const said = (await p.isVisible('#pick')) ? await text('#pick') : '';
        if (said.includes('Beaten on both') && !out.beaten) {
          out.beaten = said; out.ring = await p.$$eval('#plane [data-beater]', (c) => c.length); out.corner = await p.$$eval('#plane [data-corner]', (c) => c.length);
        }
        if (said.includes('On the allowed front') && !out.front) out.front = said;
        if (out.beaten && out.front) break;
        if (await p.isVisible('#pick')) await p.click('#pick [data-act="close"]');
      }
    """)
    assert found["dots"] > 5
    assert ("more net profit" in found["beaten"] or "less risk" in found["beaten"]) and "$0 more" not in found["beaten"] and found["ring"] == 1 and found["corner"] == 1
    assert "no allowed holding beats it on both net profit and risk" in found["front"]


def test_what_each_setting_means_is_drawn_while_its_part_is_open(serve):
    """With the Score part open, Fig. 1 draws the chosen circuit's line of equal score through its lowest-scoring
    holding on the budget, which is the model's own lowest; with the Rules part open, the allowed front, and on the
    Sector cap case the notebook's eight points against six, the two missed ones boxed. Neither is drawn elsewhere."""
    found = look(serve(), """
      await p.click('.subtabs [data-part="holdings"]'); out.elsewhere = await p.$$eval('[data-equal], [data-front]', (g) => g.length);
      await p.click('.subtabs [data-part="score"]');
      while (!(await p.$eval('#c-prev', (b) => b.disabled))) await p.click('#c-prev');
      out.lowest = [];
      for (let c = 0; c < 6; c++) {
        out.lowest.push(await p.$eval('[data-equal]', (g) => +g.dataset.equal));
        if (c < 5) await p.click('#c-next');
      }
      out.model = await p.evaluate(async () => {
        const M = await import('./js/model.js'), m = M.model(M.MENU), r = M.rules({}), on = M.every(M.MENU, {}).map((x) => x.units === 4);
        return [0, 0.5, 1, 0, 0.5, 1].map((w) => { const s = M.scores(m.mu, m.sigma, r, w, 0); let k = -1;
          s.forEach((v, i) => { if (on[i] && (k < 0 || v < s[k] - 1e-12)) k = i; }); return k; });
      });
      await p.selectOption('#preset', 'sector'); await p.click('.subtabs [data-part="rules"]'); await p.waitForTimeout(200);
      out.front = await p.$eval('[data-front]', (g) => +g.dataset.front);
      out.missed = await p.$$eval('[data-missed] + text', (t) => t.map((x) => x.textContent).sort());
      out.note = await text('#front-note');
    """)
    assert found["elsewhere"] == 0
    assert found["lowest"] == found["model"]                                  # each circuit's weight, the model's lowest
    assert found["front"] == 8 and found["missed"] == ["0202", "0211"]        # the notebook's eight against six
    assert "keeps only 6" in found["note"]


def test_the_capstone_and_the_pair_calculator(serve):
    """The capstone (the notebook's 3.9): on the Sector cap case, lowering the cap from 2 units to 1 leaves 11 allowed
    holdings of 20, the best (0,1,3,0) at $20, and the same proposals graded again with no new run. The pair
    calculator: a tapped cell of Q is worked out as the notebook works its terms, and adds up to the cell."""
    found = look(serve(), """
      await p.selectOption('#preset', 'sector'); await ran();
      await p.click('.subtabs [data-part="rules"]'); await p.waitForTimeout(150);
      out.cap = await text('#cap-out');
      await p.click('#cap-less'); await p.waitForTimeout(200);
      out.after = await p.$$eval('#cap-rows span', (s) => s.map((x) => x.textContent));
      out.why = await p.$eval('#cap-why', (e) => e.textContent);
      out.stillRun = await p.evaluate(() => !document.getElementById('simulate').disabled && document.getElementById('step-out').textContent);
      await p.selectOption('#preset', 'base'); await p.waitForTimeout(200);
      await p.click('.subtabs [data-part="score"]');
      while (!(await p.$eval('#c-prev', (b) => b.disabled))) await p.click('#c-prev');
      await p.click('#c-next');                                                          // w = 0.5, the weak penalty
      await p.click('#qmap [data-q="0,3"]'); out.cross = await text('#q-note');
      await p.click('#qmap [data-q="0,1"]'); out.own = await text('#q-note');
      await p.click('#qmap [data-q="1,1"]'); out.diag = await text('#q-note');
    """)
    rows = dict(zip(found["after"][3::3], zip(found["after"][4::3], found["after"][5::3])))
    assert found["cap"] == "2 units" and rows["STDY + GROW at most"] == ("2 units", "1 unit")
    assert rows["allowed holdings"] == ("20", "11") and rows["the best allowed (exact)"][1] == "0130, $20"
    assert "only removes holdings: 20 → 11" in found["why"] and "never rise" in found["why"]
    assert "2 × 1 × 2 × 26" in found["cross"] and "104" in found["cross"] and "as shown" in found["cross"]   # the notebook's
    assert "2 × 1 × 2 × 19" in found["own"] and "76" in found["own"]                    # one asset's two lots
    assert "STDY’s 2-unit switch" in found["diag"] and "as shown" in found["diag"]


def test_each_part_carries_the_notebooks_checks_and_one_worked_out_from_the_page(serve):
    """HANDOFF.md's convention: the notebook's own checks in its words, each in the part that teaches its idea, and a
    check on every part worked out from the case on the page; each with the question, "Think it through first, then
    look", and the answer behind a toggle, in the part, not in a dialog."""
    found = look(serve(), """
      out.parts = {};
      for (const part of ['holdings', 'score', 'circuit', 'training', 'rules', 'comparison']) {
        await p.click(`.subtabs [data-part="${part}"]`); await p.waitForTimeout(120);
        out.parts[part] = await p.$$eval(`#part-${part} .check`, (cs) => cs.filter((c) => !c.closest('#audit')).map((c) => ({ label: c.querySelector('.label').textContent,
          think: !!c.querySelector(':scope > .think'), hidden: !c.querySelector('details').open, inDialog: !!c.closest('dialog') })));
        await p.click(`#check-${part} summary`);
        (out.answers = out.answers || {})[part] = await text(`#check-${part} details .note`);
      }
    """)
    # notebook 3's own (the Compare part's audit adds the course's Check 1.7, tested with the audit)
    own = {"holdings": 3, "score": 4, "circuit": 0, "training": 0, "rules": 7, "comparison": 2}
    for part, listed in found["parts"].items():
        assert sum(c["label"].startswith("Check your understanding") for c in listed) == own[part], part
        assert sum(c["label"] == "Check · worked out from this page" for c in listed) == 1, part
        assert all(c["think"] and c["hidden"] and not c["inDialog"] for c in listed), part
    assert sum(own.values()) == 16                                           # every check in notebook 3
    answers = found["answers"]
    assert "meets the $400 budget" in answers["holdings"] and "28" in answers["circuit"] and "1681" in answers["training"]
    assert "of 31" in answers["rules"] and "99.999" in answers["comparison"] and "Together" in answers["score"]


def test_a_sandbox_steps_one_layer_on_stdys_two_switches(serve):
    """The notebook's smallest example: STDY's two switches, k = a₀ + 2a₁ units. The cost layer alone leaves every
    state at a quarter; the mixer moves probability toward the lowest score (three units, under a sufficient
    penalty); each state is written a₀a₁ with Qiskit's reversed label beside it."""
    found = look(serve(), """
      await p.click('.subtabs [data-part="circuit"]'); await p.click('#sandbox-open'); await p.waitForTimeout(200);
      const bars = async () => (await p.$$eval('#sandbox [data-basis] rect', (r) => r.map((x) => +x.getAttribute('height')))).map((v) => v.toFixed(6));
      await p.click('#sandbox [data-stage="start"]'); out.start = await bars();
      await p.click('#sandbox [data-stage="cost"]'); out.cost = await bars();
      await p.click('#sandbox [data-best]'); await p.waitForTimeout(100); out.best = await text('#sandbox .sb-says');
      out.one = await p.$eval('#sandbox [data-basis="1"]', (g) => g.textContent);
      const set = (k, v) => p.$eval(`#sandbox [data-slider="${k}"]`, (r, v) => { r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })); }, v);
      await set('w', '0'); await set('lam', '2'); out.w0 = await text('#sandbox .sb-says');
      await set('lam', '0'); out.none = await text('#sandbox .sb-says');
      await set('lam', '0.01'); out.weak = await text('#sandbox .sb-says');
    """)
    assert len(set(found["start"])) == 1 and found["start"] == found["cost"]       # a phase alone moves nothing
    assert "Lowest score: k = 3" in found["best"] and "the most one asset can hold" in found["best"]
    assert "a₀a₁ 10" in found["one"] and "Qiskit 01" in found["one"]                # one unit, reversed by Qiskit
    assert "Lowest score: k = 3" in found["w0"]                                  # at w = 0 the penalty pulls to three
    assert "Lowest score: k = 0" in found["none"]                                # with no penalty, variance wants none
    assert "Lowest score: k = 2" in found["weak"]                                # even the weak 0.01 pulls to two


def test_the_review_across_the_course_and_the_glossary(serve):
    """The header's "Review and glossary" opens on notebook 3's closing "Review across the course", its four
    questions in its words, each with the answer behind a toggle; the other tab gives the course glossary's terms
    this page uses."""
    found = look(serve(), """
      await p.click('#open-review'); out.open = await p.$eval('#review', (d) => d.open);
      out.tabs = await p.$$eval('#review [role="tab"]', (els) => els.map((e) => e.textContent));
      out.questions = await p.$$eval('#review .fits-body[data-pane="review"] .check', (els) => els.length);
      out.shut = await p.$$eval('#review .fits-body[data-pane="review"] details', (els) => els.every((d) => !d.open));
      out.review = await text('#review .fits-body[data-pane="review"]');
      out.termsHidden = await p.$eval('#review .fits-body[data-pane="terms"]', (b) => b.hidden);
      await p.click('#review [role="tab"][data-pane="terms"]');
      out.reviewHidden = await p.$eval('#review .fits-body[data-pane="review"]', (b) => b.hidden);
      out.terms = await p.$$eval('#review dt', (els) => els.map((e) => e.textContent));
      await p.click('#close-review'); out.closed = await p.$eval('#review', (d) => !d.open);
      await p.click('#open-review'); out.again = await p.$eval('#review .fits-body[data-pane="review"]', (b) => !b.hidden);
    """)
    assert found["open"] and found["closed"] and found["again"]                 # it opens on the review each time
    assert found["tabs"] == ["Review across the course", "Glossary"]
    assert found["questions"] == 4 and found["shut"] and found["termsHidden"] and found["reviewHidden"]
    assert "Which is optimization, which are estimation, and which is learning?" in found["review"]
    assert "exactly $400 in final holdings" in found["review"]
    assert "Is that evidence of a quantum benefit?" in found["review"]
    assert len(found["terms"]) == 16 and "Penalty (λ)" in found["terms"] and "Feasible" in found["terms"]


def test_the_compare_part_audits_the_run_on_show(serve):
    """The Compare part ends with "Audit this run": the course's seven evidence questions answered for the case and
    the run on show, the distinction for optimization, and Check 1.7 behind a toggle. A tighter cap is answered at
    once, from the same proposals."""
    found = look(serve(), """
      await p.selectOption('#preset', 'sector'); await ran();
      await p.click('.subtabs [data-part="comparison"]');
      out.heads = await p.$$eval('#audit .head', (els) => els.map((e) => e.textContent));
      out.audit = await text('#audit');
      out.shut = await p.$eval('#audit details', (d) => !d.open);
      await p.click('.subtabs [data-part="rules"]'); await p.click('#cap-less');
      await p.click('.subtabs [data-part="comparison"]'); out.tighter = await text('#audit');
    """)
    assert found["heads"] == ["Problem and data", "Assumptions", "Execution", "Comparator", "Metric",
                              "Total computation", "Remaining uncertainty"]
    a = found["audit"]
    assert "256 holdings, 20 of them allowed under Sector cap" in a and "STDY + GROW at most 2" in a
    assert "Ideal simulation on Qiskit’s simulator, recorded: no noise." in a
    assert "Every method reached both exact references." in a and "6144 shots" in a
    assert "For optimization: Separate the quality and feasibility of a candidate" in a
    assert "What work disappears if only the quantum device’s execution is timed?" in a and found["shut"]
    assert "11 of them allowed" in found["tighter"] and "STDY + GROW at most 1" in found["tighter"]
