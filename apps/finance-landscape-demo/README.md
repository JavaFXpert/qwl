# Finance landscape demo

Web pages for unit 1 of the course, *Where Quantum Computing Fits in Finance*: one page per example the unit works
through. There are four. The first is a decision:

* **Decide** (`decide.html`): the unit's settlement (its section 1.2). Three accounts, four trades, and which of them
  can settle together: every batch is checked against the ledger, QAOA proposes batches under a penalty at five
  strengths, and the ledger check chooses. Edit the accounts and the trades.

Two are by amplitude estimation (Suzuki et al., arXiv:1904.10246), each compared
with the exact sum, classical Monte Carlo and ordinary sampling of a quantum circuit:

* **Price** (`price.html`): the unit's option (its section 1.3). Pick or edit the option, press Simulate, and watch each
  amplified circuit's counts narrow down the price.
* **Risk** (`risk.html`): the unit's two loans (its section 1.4). Move their dependence and watch the chance of a
  severe loss change while the expected loss stays put; estimate either.

The fourth is a fair comparison of features for a classifier:

* **Learn** (`learn.html`): the unit's quantum features (its section 1.5). A two-qubit circuit's five expectation
  values become an observation's features, and a logistic regression on them is compared with one on the original
  features, one on a quadratic map, and a constant, on the same rows, with the test rows used once.

A row of links under the title moves between the pages. Each page carries its section's checks from the notebook
("Check your understanding": 1.2 on Decide; the payoff check and 1.3 on Price; 1.4 on Risk; the leakage check and
1.5 on Learn), a question, "Think it through first, then look", and its explanation behind a toggle, in the part
that teaches it (HANDOFF.md says how every demo shows its checks). "Where this fits", in
each page's header, opens the notebook's section 1.1 for that page: the three kinds of task (this page's marked) and
the quantum step proposed for each, the course's two questions (which step would the quantum computer perform, and how
would we know whether it helped?), the six-step workflow with the page's own steps, and Check 1.1. Two more tabs there
hold the unit's closing material (its section 1.8): the self-check (four questions, one use case in three sentences,
one number to try on the Price page, and the two checks of section 1.6 on sequence models, which has no page) and a
glossary of the course's terms these pages use. Each Judge part
ends with "Audit this run", the notebook's section 1.7: its seven evidence questions (problem and data, assumptions,
execution, comparator, metric, total computation, remaining uncertainty) answered for the page and the run on show,
the unit's distinction for the page's kind of task, and Check 1.7.

* `web/` holds the pages: plain JavaScript modules, SVG and CSS, with no build step. `server/` is their server.
  `index.html` sends a visitor to the Decide page, the unit's first example.
  * `js/model.js` holds the mathematics, line for line the workload's own module
    (`examples/lib/amplitude_estimation.py`): the model and its checks, the circuits' angles (the multiplexed
    rotations included), the circuits themselves with a small exact simulator, the likelihood, the Wilson interval
    and the estimate. A test holds the two to the same numbers, and the simulator to Qiskit's statevector. It also
    turns a page's model into the workload's inputs: an option into the risk-neutral weights, the payoffs, the bound
    and the discount; the loans into the four joint outcomes' probabilities and what each counts.
  * `js/page.js` is what every page shares: the run (recorded, computed here or on the server), the presenter, the
    machines and the budget, the setting a run is made with (shots, or a precision), edit mode, and the Backend tab's
    frame. A page gives it its model, how the run is computed and drawn, its own parts and its words.
  * `js/estimation.js` is what the two estimation pages add to it: Fig. 1, the amplification and estimate parts, and
    their Backend tab. `js/price.js` and `js/risk.js` are the two pages' own pieces.
  * `js/learning.js` holds the Learn page's mathematics, line for line the workload's own module
    (`examples/lib/quantum_features.py`): the scaling and the angles, the exact features, the quadratic map, the
    logistic regression (by Newton's method, as scikit-learn's), the choice of C on validation rows and the scores. A
    test holds the two to the same numbers. `js/learn.js` is the page's own pieces.
  * `js/settlement.js` holds the Decide page's mathematics, line for line the workload's own module
    (`examples/lib/trade_settlement.py`): the ledger check of every batch, the penalised score, the circuit's exact
    distribution, the training at each strength and the choice. A test holds the two to the same numbers.
    `js/decide.js` is the page's own pieces.
  * `js/fits.js` is "Where this fits", with the self-check and the glossary, shared by the pages; each page gives its
    task and its six steps. `js/audit.js`
    is "Audit this run"; each page gives six answers, and how the run was executed comes from the run.
  * `css/looks.css` holds three looks (Drafting sheet, Bench instrument, Technical datasheet), copied unchanged from
    the MaxCut demo; the footer's Look menu switches between them.
* `web/data/decide.json` holds runs of `examples/19-trade-settlement.qwl.yaml` on the ideal simulator at 32 shots a
  strength: the notebook's ledger, the same with A starting at $70 (T4 can then settle, and the best batch becomes
  T3 and T4), six trades, and eight between four accounts.
* `web/data/price.json` and `web/data/risk.json` hold runs of `examples/17-amplitude-estimation.qwl.yaml` on the
  ideal simulator, one for each preset: the notebook's call at a strike of $100, and at $110, $120 and $90; the
  notebook's loans at a dependence of 0, 0.8 and 1, and their expected loss at 0.8. `web/data/learn.json` holds runs
  of `examples/18-quantum-features.qwl.yaml` on the ideal simulator, one for each of its datasets (the notebook's two
  moons, two circles and a checkerboard), with the observations for the page to draw. `tools/record.py` makes them
  (`python apps/finance-landscape-demo/tools/record.py apps/finance-landscape-demo/web/data [decide|price|risk|learn]`); it
  runs locally and contacts nothing.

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
estimation and IBM Quantum are named. It claims no quantum advantage: with two scenarios the exact sum is trivial,
the Learn page's circuit is easy to simulate, and with a few trades random guessing finds the best batch too.

## The Risk page

* **Fig. 1** is the Price page's, for the chance of a loss above the threshold (in percent) or the expected loss.
* **Edit loans** (with Cancel and Done): the four joint outcomes (neither, loan 1 only, loan 2 only, both) as bars, at
  this dependence and, dashed, at none, with the severe ones in the accent and the expected loss and the chance of a
  severe loss above them. Steppers change the chance of default (1 to 30%, the same for both), each loss given default
  (10 to 100%, on $100), the dependence ρ (0 to 1) and the threshold ($0 to $190); a switch picks what to estimate.
* **Algorithm**, in six parts, after the notebook's section 1.4: the loans and their expected loss; defaults together,
  the notebook's mixture of ordinary and shared-fate years with its four-outcome table and chart (the expected loss
  stays, the tail moves: 1% to 8.2% at ρ = 0.8); the loans in a circuit, on three qubits, drawn with its multiplexed
  rotations; amplification (a rare event, 1% from A alone, read in about 61 shots in 100 after four steps); the four
  methods, with what a rare event does to ordinary sampling's interval; and what it shows and doesn't, with Dri and
  colleagues' work on noisy hardware.
* **Backend:** as the Price page's, with four circuits on three qubits.

## Teaching, as on the portfolio-selection page

The pages carry the course notebook's teaching the way the portfolio-selection page does (its pull requests 134 to
141), all eight kinds on all four pages but two: Learn draws its precision in the Backend tab, where it acts, and Risk
links to Price's sandbox. Each kind has its own browser test (`server/tests/test_teaching.py`):

* **Every figure, axis and control says what it means.** Each control has a tooltip saying what it does (the
  presets, Simulate, the replay, the shots or precision, the machine, edit mode, the Look menu); each editor's hint
  says what each of its numbers means; the axes say what they measure (Learn's two features, low to high; Fig. 4's
  chance of reading 1; Decide's share of samples that settle against strength), and Decide's batches say they run
  highest priority first.
* **The model each algorithm works on is named and shown.** Decide: the QUBO, score(x) = xᵀ Q x + c, and Fig. 3, Q
  itself at a strength picked from the five, with the lowest-scoring batch at that strength and whether it settles.
  Price and Risk: a = Σ pᵢ · payoffᵢ / bound = sin²θ with this model's numbers, the chance of reading 1 after k
  steps, and the likelihood the estimate maximises. Learn: the feature map (the angles, the circuit's state and its
  five expectation values) and the classifier, p = σ(w · z + w₀); after a run, each representation's fitted weights.
* **Tap an item in Fig. 1 for a card** saying what it is and how it compares (`js/card.js`; × or Escape closes it,
  and it sits below Fig. 1 in place of the hint, so it covers nothing it speaks of, as on the portfolio-selection page). Decide: a batch, its trades and priority, whether it settles or who ends
  short, how many settling batches beat it and the best, and which strengths proposed it. Price and Risk: a method's
  estimate, its error, its 95% interval and the work it took, and where it ranks among the estimates so far; or the
  exact answer, the key that grades them. Learn: the observation nearest the tap, its features, label and set, and
  each classifier's prediction and squared error there, ringed until the card closes.
* **What a setting means is drawn.** Decide: as the replay reaches each strength of the penalty, ◆ marks that
  strength's lowest-scoring batch, the one its circuit favours (1111 at 0.25, 0011 at 0.5, the notebook's 1110 from
  1). Price and Risk: a band around the exact answer shows how far ordinary sampling's 95% interval reaches at the
  shots chosen, drawn while the Estimate part is open (as the portfolio-selection page draws its line of equal score
  with its Score part), before any run; more shots, a narrower band. Learn: its precision does nothing on the simulator, so
  it is drawn where it acts, in the Backend tab (Fig. 7): the precision set for each feature, against the run's own
  feature error.
* **The notebook's key picture moves with a control.** Decide: Fig. 3 in the Ledger part, each account's closing cash
  and shares against zero for the batch traced, below zero in the accent. Price: "Try a strike", $90 to $120, moves
  the payoff (Fig. 2), the scenarios and the price, leaving the model as it is. Risk: "Try a dependence" moves the
  four outcomes (Fig. 2) and the note: the tail rises from 1% to 10% while the expected loss stays $10. Learn: Fig. 3
  in the Fair test part, each representation's validation log loss at C of 0.1, 1 and 10, the C it keeps filled, for
  the dataset chosen.
* **The notebook's hand calculations are calculators.** Decide: switches build any batch, and its ledger is worked
  out, opening + net change = closing. Price: any down, up, rate and strike, worked to a price step by step (the
  weight, the payoffs, their average, the ancilla's probability, the discount). Risk: the four outcomes from a PD and a
  ρ, each formula evaluated, with the check that each loan still defaults at its PD. Learn: a prediction p and a
  label y, scored by squared error and log loss.
* **A check on every Algorithm part, worked out from the page.** After the notebook's own, each of the 22 parts asks a
  question whose answer, hidden until asked for, is computed from the model on the page: does the trade that settles
  only in company settle alone, and who ends short; how many batches two more trades make; whether the weakest
  penalty's favourite settles; what the option pays halfway, the weight with no growth, a doubled bound, the chance
  after 3 steps, the uses of A, the shots that halve an interval; loan 1's expected loss, both defaulting at ρ = 1,
  the outcomes the ancilla reads 1 for, the 1s to expect; a constant's log loss, the circuit's angle, the C chosen,
  the quantum map against the quadratic one, and what one test row is worth. Change the model and the answers follow.
* **A sandbox of the quantum step, on the notebook's smallest example** (`js/sandbox.js`, copied from the
  portfolio-selection page's two-asset sandbox and made general), each state's probability as a bar and its amplitude
  as a dial, written in the page's order with Qiskit's bitstring (qubit 0 on the right) beside it. Decide, from the
  Propose part: one QAOA layer on the notebook's four trades at strength 1, with γ and β, stepped from the start
  through the cost layer (every probability still 1/16) to the mixer, with the share on batches that settle and the
  best angles; on a phone its 16 batches take two rows. Price, from the Amplify part: one step of amplification on
  the notebook's option, piece by piece (A, flip the 1s, A⁻¹, flip all but 00, A), after up to three whole steps; the
  chance of reading 1 lands on sin²((2k + 1)θ). Risk's Amplify part links to it (`price.html#sandbox` opens it).
  Learn, from the Features part: the feature circuit gate by gate on one observation, the five expectation values at
  each gate, the last the exact features.

## The Decide page

* **Fig. 1:** every batch as a tile, highest priority first: its trades (1 in, 0 out), its priority, whether it settles
  (faint and dashed if not) and a star on the best. After a run, the batches proposed are shaded, strength by
  strength as the replay goes, and the choice is outlined. Tap a tile to trace it in the Ledger part.
* **Edit ledger** (with Cancel and Done): the accounts and the trades as two tables. Tap a number, then change it
  with − and +: an account's cash ($0 to $200, in tens) and shares (0 to 5); a trade's buyer and seller (stepping
  through the accounts), cash ($0 to $200), shares (0 to 3) and priority (1 to 20). Trades and accounts can be added
  and removed: 3 to 8 trades, 2 to 4 accounts.
* **Algorithm**, in five parts, after the notebook's section 1.2: the ledger, the rules and one batch traced account
  by account (opening + net change = closing); what checking every batch shows (the notebook's three lessons,
  worked out for the ledger shown: a trade that never settles, one that settles only in company, more is not always
  better) and why listing every batch stops working, with the note on simultaneous and step-by-step settlement; the
  score and its penalty (the lowest-scoring batch at each strength, and whether it settles); QAOA proposes, the ledger
  decides (the circuit, and the share of samples that settle at each strength against chance); and what it shows and
  doesn't, with random guessing's chance of finding the best batch, the notebook's Check 1.2, and the research.
* **Backend:** the shots a strength (16, 32, 64 or 128), one sampler job of five circuits, and the share of samples
  that settle at each strength, sampled against the trained circuit and chance.

## The Learn page

* **Fig. 1:** the observations of the dataset, drawn as the sets they belong to (training dots, validation squares,
  test rings), on a grid shaded by what the chosen classifier predicts. A switch above it picks the original, the
  quadratic or the quantum features; the line under it gives each one's test log loss and the constant's.
* **No edit mode yet:** a visitor picks one of the workload's three datasets. The page needs its observations, which
  the workload holds.
* **Algorithm**, in five parts, after the notebook's section 1.5: features, a label and a prediction (with a bond
  request that fills or not as the picture, the squared error worked through, and data leakage); another
  representation (the circuit, drawn, and one observation's five features); a fair test (the same rows, C chosen on
  validation, scalers fitted on training rows alone, the test rows used once); the results (each representation's
  C, test log loss, Brier score and accuracy against the constant); and what it shows and doesn't. An optional note
  in the second part explains the kernel terms the research uses (fidelity and projected quantum kernels).
* **Backend:** the precision of each expectation value on hardware (±0.05 or ±0.1), one job of the circuit at every
  observation, and a chart of the test log loss of the measured quantum features against exact ones. On the
  simulator the features are exact, whatever the precision; a precision with no recorded run is computed in the
  browser.

## With its server

`server/` is the pages' server (FastAPI, no Qiskit). It serves the pages and runs their models through the QWL
service (`service/`). It is the portfolio-selection demo's server, copied and adapted to several pages: the
passphrase code is the same as the other demos' (a test checks it). It holds a planner key of the service, in its own
environment; the pages never see it.

* **Each page** has its own requests under `api/PAGE/` (`server/finance_landscape_demo/pages.py` lists the pages: the
  workload each runs, the qubits a machine needs for it, its request and its bounds). A page sends its own model, not
  the workload's inputs: the Price page sends its option and the shots, and the server checks them and works out the
  workload's inputs (the risk-neutral weights, the payoffs, the bound and the discount) as the page's `model.js` and
  the recorder do; the Risk page sends its loans, and the server works out the four joint outcomes. Tests hold the
  three to the same numbers. Price and Risk share the workload and its template; each page follows only its own runs.
  The Learn page sends a dataset and the precision, which the server passes on as they are. The Decide page sends
  its ledger, and the server sends it on with the number of trades.
* **Anyone** can simulate. For the Price page the server checks the option before the service sees it (a down price
  of $40 to $195, an up price of $45 to $200, a strike of $50 to $200, a rate of 0 to 10%, and no free money: down <
  $100 × (1 + rate) < up; 64, 128, 256, 512 or 1024 shots per circuit), and for the Risk page the loans (a chance of
  default of 1% to 30%, each loss given default 10% to 100%, a dependence of 0 to 1, a threshold of $0 to $190, and
  the chance of a severe loss or the expected loss), for the Learn page a dataset (moons, circles or xor) and a
  precision of 0.05 or 0.1, and for the Decide page the ledger (2 to 4 accounts of $0 to $200 and 0 to 5 shares; 3 to
  8 trades between two different accounts, $0 to $200 and 0 to 3 shares, not both 0, priority 1 to 20, in whole
  numbers; 16, 32, 64 or 128 shots a strength). It allows 20 simulations per visitor's
  address every 10 minutes, all pages together (`FINANCE_LANDSCAPE_DEMO_SIMULATIONS`). The page follows the run, then
  replays it power by power.
* **The presenter** signs in with a passphrase and can also run on IBM hardware. A run goes under the approval
  template of the page's workload, which a person approved at a terminal on the service (for the Price and Risk pages,
  `service/workloads/amplitude-estimation.template.yaml`; for the Learn page,
  `service/workloads/quantum-features.template.yaml`; for the Decide page,
  `service/workloads/trade-settlement.template.yaml`). The service and QWL check the template, its machines, its
  inputs and its budget before anything reaches IBM; the server adds no way round them. A run is one job.
* **The machine.** Beside "Run on IBM Quantum", the presenter's Machine menu offers "Least busy" (the default) and each
  machine the template allows that is taking jobs now, with its queue: the machines IBM says will run a job now, with
  room for the page's qubits (two for Price and Learn, three for Risk, eight for Decide), least busy first (`GET /api/PAGE/machines`, from the service's `GET /backends`, asked
  again after a minute). "Least busy" becomes a machine when the run starts, and the run names it: the service never
  sees `least_busy`. A machine that stops taking jobs is refused before anything is sent.
* The service answers a hardware run only once it has been submitted; the server waits up to 5 minutes, and if the
  answer still does not come, finds the run among the service's runs. A presenter's page that is reloaded, or signs
  in, while the page's hardware run is going follows that run with its model. The server keeps the models of its
  runs in memory; after a restart a run of one of the presets still gives its model (from `data/PAGE.json`), and a
  run of an edited model is not followed by the page.
* The passphrase is kept only as a salted scrypt hash. Five wrong tries from one address (or 30 in all) wait 15
  minutes. Signing in sets a signed cookie for 12 hours: HTTP-only, HTTPS-only, `SameSite=Strict`. A new passphrase
  signs the presenter out.
* A page follows only the runs its server started for it, by a signed token that names the page. It is shown the run's
  status, outputs, job IDs and QPU time; never keys, codes, names, paths or the service's own messages.

| Setting | What it is |
|---|---|
| `FINANCE_LANDSCAPE_DEMO_SERVICE_URL` | The service, such as `https://qwl-service.onrender.com` |
| `FINANCE_LANDSCAPE_DEMO_SERVICE_KEY` | A planner key of the service, for this demo alone (secret) |
| `FINANCE_LANDSCAPE_DEMO_PRESENTER` | The passphrase's hash, from `python -m finance_landscape_demo passphrase` (secret) |
| `FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE` | The code of the amplitude-estimation template approved on the service (the Price and Risk pages') |
| `FINANCE_LANDSCAPE_DEMO_FEATURES_TEMPLATE` | The code of the quantum-features template approved on the service (the Learn page's) |
| `FINANCE_LANDSCAPE_DEMO_SETTLEMENT_TEMPLATE` | The code of the trade-settlement template approved on the service (the Decide page's) |
| `FINANCE_LANDSCAPE_DEMO_SECRET` | Signs the cookie and the run tokens. Without it, a restart signs the presenter out |
| `FINANCE_LANDSCAPE_DEMO_BEHIND_PROXY` | `1` on a host's proxy: a visitor's address is the last one in `X-Forwarded-For` |
| `FINANCE_LANDSCAPE_DEMO_SECURE_COOKIES` | Default `1`. `0` only to sign in over plain HTTP on your own machine |

Without the service's address and key, the pages replay the recorded runs; without the passphrase, or a page's
template, they offer no hardware runs. A page whose server answers signs the presenter in only through it.

**Setting it up on Render** (`render.yaml` has it as the `finance-landscape-demo` service; Render creates it from the
blueprint). On your Mac:

1. A planner key for the demo, with the standard library (the service is not installed on the Mac):

   ```
   python3 -c 'import secrets, hashlib; k = "qwl_" + secrets.token_urlsafe(32); print("key:  " + k); print("entry: finance-landscape-demo=" + hashlib.sha256(k.encode()).hexdigest())'
   ```

   Add the `finance-landscape-demo=...` entry to the service's `QWL_SERVICE_PLANNER_KEYS`, after the entries already
   there, and the key itself to the demo's `FINANCE_LANDSCAPE_DEMO_SERVICE_KEY`. The demo's own key name is how its
   server finds its own runs among the service's.
2. The presenter's passphrase: `cd apps/finance-landscape-demo/server && python3 -m finance_landscape_demo passphrase`
   (at a terminal; it prints only the hash). Put the hash in `FINANCE_LANDSCAPE_DEMO_PRESENTER`.
3. Simulate the workload once through the service with no inputs (`qwl-remote simulate amplitude-estimation`), so the
   template's plan can say a simulation passed its expectations. Then, in the qwl-service shell, approve the template:
   `cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/amplitude-estimation.template.yaml`. Put
   its code in `FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE`.
4. The same for the Learn page's workload: `qwl-remote simulate quantum-features`, then in the qwl-service shell
   `cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/quantum-features.template.yaml`. Put its
   code in `FINANCE_LANDSCAPE_DEMO_FEATURES_TEMPLATE`. Without it, the Learn page offers no hardware runs; the other
   pages are not affected.
5. The same for the Decide page's workload: `qwl-remote simulate trade-settlement`, then in the qwl-service shell
   `cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/trade-settlement.template.yaml`. Put its
   code in `FINANCE_LANDSCAPE_DEMO_SETTLEMENT_TEMPLATE`.

After the first deploy, check the visitor-address setting as for the other demos: the log line "simulations limited
for ADDRESS" should show a visitor's address, not the host's.

**On your own machine:**

```
pip install -r apps/finance-landscape-demo/server/requirements.txt
cd apps/finance-landscape-demo/server && FINANCE_LANDSCAPE_DEMO_SECURE_COOKIES=0 python -m finance_landscape_demo
```

With no settings it serves the pages with the recorded runs (http://127.0.0.1:8000). To look at a page alone, any
static server will do: `cd apps/finance-landscape-demo/web && python3 -m http.server 8765`, then open
http://127.0.0.1:8765/.

## Tests

* `tests/test_finance_landscape_demo.py` (the repository's suite): the presets are the recorder's, every recording
  agrees with the workload's mathematics, `model.js`, the recorder and the server turn an option, and the loans, into
  the same inputs,
  `model.js` works out the angles, circuits, likelihood and estimate exactly as the workload's module does, the Learn
  recordings are the workload's fit of the exact features, `learning.js` makes the whole comparison as the workload's
  module does (from exact features and from noisy ones), the Decide recordings agree with the workload's check of
  their archives, `settlement.js` scores, trains and chooses as the workload's module does, the recorder and the
  server turn a ledger into the same inputs, each page carries its checks with the answers hidden says where it fits and audits its run, the glossary's terms are the pages' own, the tuning figure's losses are the recorded fits' own, the pages name
  neither the workload language nor the host,
  and their looks are the MaxCut demo's.
* `cd apps/finance-landscape-demo/server && pytest` (103 tests): what the server passes on and keeps back, the requests
  it refuses, who may run on hardware, the passphrase, the limits, the choice of machine, a run slow to start found
  and not lost, a reloaded page given its run's option, the blueprint entry, the passphrase code the same as the
  MaxCut demo's, each page following only its own hardware run, a machine with too few qubits for the Risk page, the
  Learn and Decide pages' own templates, the Decide page's bounds, real simulations of the four pages through the
  real service over HTTP, and the pages in
  a browser with their server (sign-in, a hardware run followed after sign-in, the choice of machine, a visitor's
  edited option and edited loans simulated, a dataset compared at another precision, an edited ledger settled),
  where Node's Playwright is installed. Nothing reaches IBM or the deployed service.
