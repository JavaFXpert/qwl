# Portfolio selection demo

A web page that shows portfolio selection under a risk limit, by QAMOO (Ruiz, Ghosh and Woerner,
arXiv:2609.13790v2), as the course notebook teaches it. You edit a menu of fictional assets, press Simulate, and watch
QAOA propose portfolios at nine preferences between profit and risk. The archive's front forms, and the risk rule (a
Gaussian CVaR limit) is a line across every portfolio: move it, and the choice is made again from the same proposals,
with no new run.

* `web/` is the page: plain JavaScript modules, SVG and CSS, with no build step.
  * `js/model.js` holds the mathematics, line for line the workload's own module
    (`examples/lib/portfolio_selection.py`): the model, the score, the exact distribution of the circuit, the
    training (a grid of the two linear-ramp slopes, then a local search), and the choice. A test holds the two to
    the same numbers.
  * `js/app.js` draws the page, and talks to its server when it has one.
  * `css/looks.css` holds three looks (Drafting sheet, Instrument, Datasheet), copied unchanged from the MaxCut demo;
    the footer's Look menu switches between them.
* `web/data/recorded.json` holds runs of `examples/16-portfolio-selection.qwl.yaml` on the ideal simulator, one for each
  preset menu: the outputs the page replays, and how long each run took. `tools/record.py` makes it; it runs locally
  and contacts nothing. The page opens on the notebook's ten assets.

## What the page shows

* **Fig. 1, Portfolios:** every portfolio of the menu, faintly, by risk (standard deviation) and expected profit: the
  answer key, used only to grade. Each preference's proposals land in turn, in a shade from variance-minded to
  profit-minded, and the archive's front is drawn through them. The rule `CVaR <= limit` is the line
  `profit = kappa * sd - limit`; what falls below it fails. At the end the exact front and the best possible portfolio
  are shown beside the choice.
* **Edit menu** (with Cancel and Done): each asset is a disc on the plane of the two shared factors (the economy across,
  rates up), its size its own risk. Drag to move it, tap it for its profit and own risk, tap space to add one: 4 to 10
  assets.
* **Algorithm**, in six parts: the model and its covariance, the score as a matrix at a chosen preference, the circuit
  and its angles, the training landscape (computed in the browser) with the circuit's likeliest portfolios, the
  archive with its front, the exact front and the classical weighted-sum winners, and the choice graded against every
  portfolio and against random guessing with the same number of shots.
* **Backend:** what ran and where, the shots per preference (16 to 128), one job of nine circuits, and the noise chart:
  for each preference the trained circuit's average score before noise, the band the shots alone allow, the run's own
  sampled average and best sample, and a random portfolio's average.

Without a server, a menu with no recorded run is computed in the browser: the same training and circuits, simulated
exactly, with the samples drawn there. The page says so. "Run on IBM Quantum" (after the mock sign-in) replays the
same numbers at a hardware job's pace, with example budget figures.

The page never names the workload language or where its service runs (a test checks this); Qiskit, QAOA and IBM
Quantum are named. Its citation of the paper keeps to what the paper reports, and claims no quantum advantage.

**On your own machine:** any static server will do: `cd apps/portfolio-selection-demo/web && python3 -m http.server 8765`.

## Tests

`tests/test_portfolio_selection_demo.py` (the repository's suite): the presets are the recorder's, every recording
agrees with the workload's mathematics, `model.js` trains and chooses exactly as the workload's module does, the page
names neither the workload language nor the host, and its looks are the MaxCut demo's.
