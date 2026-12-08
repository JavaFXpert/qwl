# Portfolio allocation demo

A web page that shows portfolio allocation under business rules, fees and a risk limit, as unit 3 of the course
notebooks teaches it ("Portfolio Allocation and Rebalancing", its section 3.7). Four fictional assets each take 0 to 3
units of $100, and a holding invests exactly $400. QAOA proposes holdings; classical code checks every rule; and the
proposals are compared with two local searches and random guessing, all graded against the exact best of all 256
holdings. Pick one of the notebook's eight cases, press Simulate, and watch each method's proposals land on the same
plane of holdings. Change a rule that is only checked after the run (a cap, the risk limit) and the same proposals
are graded again, with no new run.

* `web/` is the page: plain JavaScript modules, SVG and CSS, with no build step.
  * `js/model.js` holds the mathematics, line for line the workload's own module
    (`examples/lib/portfolio_allocation.py`): the holdings and their rules, the score and its budget penalty, the
    exact distribution of the circuit, the training (a grid of (γ, β), then a local search), the two local searches
    and random guessing with the module's own random numbers, and the grading. A test holds the two to the same
    numbers, the classical methods' digit for digit.
  * `js/app.js` draws the page, and talks to its server when it has one.
  * `css/looks.css` holds three looks (Drafting sheet, Instrument, Datasheet), copied unchanged from the MaxCut demo;
    the footer's Look menu switches between them.
* `web/data/recorded.json` holds runs of `examples/20-portfolio-allocation.qwl.yaml` on the ideal simulator, one for
  each of the notebook's eight cases: the outputs the page replays, and how long each run took. `tools/record.py`
  makes it; it runs locally and contacts nothing. The page opens on Base budget.

## What the page shows

* **Fig. 1, Holdings:** all 256 holdings by risk (standard deviation) and expected net profit: specks break the
  budget, rings meet it but break another rule of the case, filled dots are allowed by every rule. With a Gaussian
  risk limit the rule `CVaR <= limit` is the line `profit = kappa * sd - limit`. Each method's proposals land in
  turn (QAOA at the weak penalty, QAOA at the sufficient one, Local 80, Local grid 237, Uniform 3072; the classical
  ones at the seed chosen in the Compare part), then the exact references: the lowest score (◆) and the most net
  profit (○). **Tap any dot** for that holding: its counts, its eight switches and Qiskit's bitstring, its net
  profit, risk and CVaR, the rules it breaks, and which methods proposed it.
* **Edit case** (with Cancel and Done): where the holding starts ($400 cash, or one unit of each and $25 cash), the
  fees (a rate on traded dollars and a fixed fee per changed asset), a cap on STDY and GROW together, a cap on the
  assets held, the risk model (Gaussian or the notebook's four stress scenarios), the worst years CVaR averages, and
  a risk limit or none. The starting point and the fees are in the circuit's score: Done then needs a new run. The
  rest is checked after the run: Done grades the same proposals again, as the notebook's capstone does.
* **Algorithm**, in six parts: how much of each asset (the two switches an asset, 31 holdings of 256 on the budget),
  the score and its budget penalty (the QUBO matrix of a chosen circuit, and why λ = 2, or 3 with high fees, is
  enough), the circuit (eight qubits, all 28 pairs coupled, one layer), the training landscape (computed in the
  browser) with the circuit's likeliest holdings, every rule and what it leaves of the 31 with one holding's year
  (its ledger, and its worst years under both risk models, scenario by scenario), and the comparison: the exact
  references, a board of the five methods (runs that found an allowed holding, the worst score and profit gaps, the
  share of proposals allowed, the holdings visited, and the work of each kind), how fast random coverage falls with
  more assets, and a qualified conclusion.
* **Backend:** what ran and where, the shots per circuit (256 to 1024), one job of six circuits, and the noise chart:
  for each circuit the share of samples that meet the budget, against the trained circuit's own share before noise
  and chance (31 in 256).

Without a server, a case with no recorded run is computed in the browser: the same training and circuits, simulated
exactly, with the samples drawn there, and the same classical rivals. The page says so. "Run on IBM Quantum" (after
the mock sign-in) replays the same numbers at a hardware job's pace, with example budget figures.

No server yet: the page replays the recorded runs, and computes a changed case in the browser. To look at it, any
static server will do: `cd apps/portfolio-allocation-demo/web && python3 -m http.server 8765`.

The page never names the workload language or where its service runs (a test checks this); Qiskit, QAOA and IBM
Quantum are named. It claims no quantum advantage: with 256 holdings, random guessing finds the exact best too, and
the page says so.

## Tests

* `tests/test_portfolio_allocation_demo.py` (the repository's suite): the presets are the recorder's and the
  notebook's eight cases, every recording is what the workload's module gives from its own proposals, `model.js`
  trains, compares and grades exactly as the module does (a changed rule graded again included), its random numbers
  and constants are the module's, the page names neither the workload language nor the host, and its looks are the
  MaxCut demo's.
