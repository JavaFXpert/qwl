# Finance landscape demo

Web pages for unit 1 of the course, *Where Quantum Computing Fits in Finance*: one page per example the unit works
through. So far there is one page, **Price**: the unit's option (its section 1.3), priced exactly, by classical Monte
Carlo, by ordinary sampling of a quantum circuit, and by amplitude estimation (Suzuki et al., arXiv:1904.10246). You
pick or edit the option, press Simulate, and watch each amplified circuit's counts narrow down the price.

* `web/` holds the pages: plain JavaScript modules, SVG and CSS, with no build step. `index.html` sends a visitor to
  the Price page, `price.html`.
  * `js/model.js` holds the mathematics, line for line the workload's own module
    (`examples/lib/amplitude_estimation.py`): the model and its checks, the circuits' angles (the multiplexed
    rotations included), the circuits themselves with a small exact simulator, the likelihood, the Wilson interval
    and the estimate. A test holds the two to the same numbers, and the simulator to Qiskit's statevector. It also
    turns an option into the workload's inputs: the risk-neutral weights, the payoffs, the bound and the discount.
  * `js/price.js` draws the Price page, and talks to its server when it has one.
  * `css/looks.css` holds three looks (Drafting sheet, Bench instrument, Technical datasheet), copied unchanged from
    the MaxCut demo; the footer's Look menu switches between them.
* `web/data/price.json` holds runs of `examples/17-amplitude-estimation.qwl.yaml` on the ideal simulator, one for each
  preset: the notebook's call at a strike of $100, and at $110, $120 and $90. `tools/record.py` makes it; it runs
  locally and contacts nothing.

Code is copied from the portfolio-selection demo, not shared with it: the apps are distinct.

## The Price page

* **Fig. 1, what the counts say about the price.** The likelihood of every price today, given the counts of the
  circuits so far: A alone first, then after 1, 2 and 4 steps of amplification, each narrowing the curve (the one
  before is dashed behind it). The axis covers where A alone leaves the price plausible. Under it, each method's
  estimate: amplitude estimation (the curve's highest point), and at the end ordinary sampling and Monte Carlo with
  their 95% intervals. The exact price is a dashed line: it grades the estimates, never makes them.
* **Edit model** (with Cancel and Done): the asset today ($100), its two prices on the date, money in the bank, the
  strike, and what the option pays in each scenario. Steppers change the strike, the two prices and the rate; the
  weights follow, as the ones that price the asset itself correctly, and a model that would offer free money is
  refused with the reason.
* **Algorithm**, in six parts, after the notebook's section 1.3: the contract and its payoff (and why the payoff is
  applied before averaging); the exact price, step by step, with discounting and risk-neutral weights; the payoff as
  the ancilla's probability, with the circuit A drawn (the notebook's one controlled rotation per scenario, written
  as a multiplexed rotation); amplification, `sin²((2k + 1)θ)`, against the run's frequencies; the four methods and
  the work each counted; and what it shows and doesn't, with the research behind it.
* **Backend:** what ran and where, the shots per circuit (64 to 1024; seven circuit points in one job), and the noise
  chart: for each power the ancilla's noise-free probability, the band the shots alone allow, and the run's own
  frequency.

Without a server, a model with no recorded run is computed in the browser: the same circuits, simulated exactly,
with the shots drawn there. The page says so. "Run on IBM Quantum" (after the mock sign-in) replays the same numbers
at a hardware job's pace, with example budget figures.

The page never names the workload language or where its service runs (a test checks this); Qiskit, amplitude
estimation and IBM Quantum are named. It claims no quantum advantage: with two scenarios the exact sum is trivial.

## With its server

Not built yet. The page already speaks to one as the portfolio-selection demo's page does, under `api/price/`: it
posts the workload's inputs (`scenario_qubits`, `probabilities`, `payoffs`, `bound`, `discount`, `shots`) with the
option they came from, and follows the run.

To look at the page alone, any static server will do: `cd apps/finance-landscape-demo/web && python3 -m http.server
8765`, then open http://127.0.0.1:8765/.

## Tests

`tests/test_finance_landscape_demo.py` (the repository's suite): the presets are the recorder's, every recording
agrees with the workload's mathematics, `model.js` turns an option into the recorder's inputs and works out the
angles, circuits, likelihood and estimate exactly as the workload's module does, the pages name neither the workload
language nor the host, and their looks are the MaxCut demo's.
