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
* `server/` is the page's server (FastAPI, no Qiskit). It serves the page and runs cases through the QWL service
  (`service/`). It is the portfolio-selection demo's server, copied and adapted; the passphrase code is the same in
  all the demos (a test checks it).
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

The page never names the workload language or where its service runs (a test checks this); Qiskit, QAOA and IBM
Quantum are named. It claims no quantum advantage: with 256 holdings, random guessing finds the exact best too, and
the page says so.

## Teaching

The page carries notebook 3's teaching the way the portfolio-selection and finance-landscape pages carry theirs
(HANDOFF.md, "How a page asks 'Check your understanding'" and what follows it), each kind with its own browser test
(`server/tests/test_teaching.py`):

* **Every control says what it does:** a tooltip on each control (the case, Simulate, the replay, the machine, the
  circuit chooser, the seeds, the shots), and on each of the editor's buttons, whose rows already say what each rule
  means.
* **The model, in symbols,** in the Score part beside the score, its penalty and the QUBO matrix (Fig. 2): the
  encoding k = a₀ + 2a₁, the notebook's expansion of one asset's variance, 19(a₀ + 2a₁)² = 19a₀ + 76a₁ + 76a₀a₁,
  the cross term 2 × 1 × 2 × 26 = 104 between STDY's one-unit switch and GROW's two-unit one, and the QUBO form,
  score + λ·(units − 4)² = xᵀQx + c, with M = $57 and V = 2952.
* **A tapped holding says how it compares:** its card (below Fig. 1, as on the other pages) now says whether an
  allowed holding beats it on both net profit and risk, and by how much; Fig. 1 rings that holding and shades the
  corner of everything that would beat it. A holding on the allowed front says so.
* **What a setting means is drawn, while its part is open.** With the Score part open, Fig. 1 draws the chosen
  circuit's line of equal score through its lowest-scoring holding on the budget (◆), as the portfolio-selection page
  draws its weight's; choose another circuit and it turns. With the Rules part open, it draws the front of the
  allowed holdings, and boxes those that filtering the old budget-only front would miss: on the Sector cap case the
  notebook's eight points against six, (0,2,1,1) and (0,2,0,2).
* **The notebook's capstone, live** (its 3.9), in the Rules part: "Predict first", then a stepper for the cap on STDY
  and GROW together, the page's real rule, and the case before against now: the cap, the allowed holdings, the best
  allowed and the best the run proposed, with the explanation behind a toggle. On the Sector cap case, 2 units to 1
  gives 20 → 11 allowed and the best $24 → $20, (0,1,3,0); the same proposals are graded again, with no new run.
* **A pair calculator on the QUBO matrix:** tap a cell of Fig. 2 and a line works it out as the notebook works the
  76a₀a₁ and 104 terms: the variance's part, (1 − w)·uᵢuⱼ·σ/V (the pair's 2·uᵢ·uⱼ·σ squared dollars, split over two
  entries), and the penalty's, λ·uᵢuⱼ; on the diagonal the profit's, the variance's and the penalty's λ(u² − 8u).
  With fees, the rest is shown as the fees' part. Fig. 4 already works out a tapped holding's year, fees and cash
  included.
* **The notebook's checks, and one worked out from the page, on every part:** notebook 3's 16 "Check your
  understanding" questions in its words, each in the part that teaches its idea (Holdings: 3.1, 3.2 and decoding;
  Score: 3.3, holding size, one pair in the QUBO, the penalty's scale; Rules: 3.4 to 3.6, the fixed fee, re-evaluate
  or retrain, the risk model, and the capstone's 3.9; Compare: 3.7 and 3.8), and on each of the six parts a check
  worked out from the case on the page. Each gives the question, "Think it through first, then look", and the answer
  behind a toggle, as HANDOFF.md asks of every demo.
* **A sandbox on STDY's two switches,** opened from the Circuit part: the notebook's smallest example, a₀ and a₁
  holding k = a₀ + 2a₁ units of one asset. Stages (start, + cost layer, + mixer), sliders for γ, β, the risk
  weight w and the penalty λ, a probability bar and an amplitude dial for each of the four states, and Qiskit's
  bit order beside the page's. It says which k scores lowest and how the mixer moves probability toward it: at
  w = 0 the penalty pulls to three; with λ = 0 the variance wants none; even the weak 0.01 pulls to two.
* **Review and glossary**, from the header: notebook 3's closing "Review across the course", its four questions in
  its words with the answer behind a toggle, and a Glossary tab of the course glossary's terms that this page uses
  (16 of its 21), as the finance-landscape pages give theirs.
* **Audit this run**, at the end of the Compare part: the course's seven evidence questions (problem and data,
  assumptions, execution, comparator, metric, total computation, remaining uncertainty) answered for the case and the
  run on show, the distinction to keep for optimization, and the course's Check 1.7, as on the finance-landscape
  pages. Change a rule and it answers for the new rule, from the same proposals.

## With its server

The server holds a planner key of the service, in its own environment; the page never sees it.

* **Anyone** can simulate a case. The server checks it before the service sees it (four assets, each asset's profit
  $0 to $15, its responses to the two factors -10 to 10, its own risk $0.50 to $10, at least one profit above $0; a
  sector cap of 0 to 6 units; a cap of 1 to 4 assets held; fees of 0 to 20% and $0 to $10, only when rebalancing;
  either risk model, a confidence of 90, 95 or 99%, a CVaR limit of $0 to $100; 1 to 8 scenarios whose probabilities
  add up to 1; 256, 512 or 1024 shots per circuit), and allows 20 simulations per visitor's address every 10 minutes
  (`PORTFOLIO_ALLOCATION_DEMO_SIMULATIONS`). The page follows the run, then replays it method by method.
* **The presenter** signs in with a passphrase and can also run the case on IBM hardware. The run goes under the
  portfolio-allocation approval template that a person approved at a terminal on the service
  (`service/workloads/portfolio-allocation.template.yaml`). The service and QWL check the template, its machines,
  its inputs and its budget before anything reaches IBM; the server adds no way round them. A run is one job: the six
  trained circuits, sampled together.
* **The machine.** Beside "Run on IBM Quantum", the presenter's Machine menu offers "Least busy" (the default) and
  each machine the template allows that is taking jobs now, with its queue: the machines IBM says will run a job now,
  with room for 8 qubits, least busy first (`GET /api/machines`, from the service's `GET /backends`, asked again after
  a minute). "Least busy" becomes a machine when the run starts, and the run names it: the service never sees
  `least_busy`. A machine that stops taking jobs is refused before anything is sent.
* The service answers a hardware run only once it has been submitted; the server waits up to 5 minutes, and if the
  answer still does not come, finds the run among the service's runs. A presenter's page that is reloaded, or signs
  in, while the demo's hardware run is going follows that run with its case.
* The passphrase is kept only as a salted scrypt hash. Five wrong tries from one address (or 30 in all) wait 15
  minutes. Signing in sets a signed cookie for 12 hours: HTTP-only, HTTPS-only, `SameSite=Strict`. A new passphrase
  signs the presenter out.
* A page follows only the runs its server started, by a signed token. It is shown the run's status, outputs, job IDs
  and QPU time; never keys, codes, names, paths or the service's own messages.

| Setting | What it is |
|---|---|
| `PORTFOLIO_ALLOCATION_DEMO_SERVICE_URL` | The service, such as `https://qwl-service.onrender.com` |
| `PORTFOLIO_ALLOCATION_DEMO_SERVICE_KEY` | A planner key of the service, for this demo alone (secret) |
| `PORTFOLIO_ALLOCATION_DEMO_PRESENTER` | The passphrase's hash, from `python -m portfolio_allocation_demo passphrase` (secret) |
| `PORTFOLIO_ALLOCATION_DEMO_TEMPLATE` | The code of the portfolio-allocation template approved on the service |
| `PORTFOLIO_ALLOCATION_DEMO_SECRET` | Signs the cookie and the run tokens. Without it, a restart signs the presenter out |
| `PORTFOLIO_ALLOCATION_DEMO_BEHIND_PROXY` | `1` on a host's proxy: a visitor's address is the last one in `X-Forwarded-For` |
| `PORTFOLIO_ALLOCATION_DEMO_SECURE_COOKIES` | Default `1`. `0` only to sign in over plain HTTP on your own machine |

Without the service's address and key, the page replays the recorded runs; without the passphrase or the template,
it offers no hardware runs. A page whose server answers signs the presenter in only through it.

**Setting it up on Render** (`render.yaml` has it as the `portfolio-allocation-demo` service). On your Mac:

1. A planner key for the demo. With the standard library (the service need not be installed):

   ```
   python3 -c 'import secrets, hashlib; k = "qwl_" + secrets.token_urlsafe(32); print("key:  " + k); print("entry: portfolio-allocation-demo=" + hashlib.sha256(k.encode()).hexdigest())'
   ```

   Add the `portfolio-allocation-demo=...` entry to the service's `QWL_SERVICE_PLANNER_KEYS`, after the entries
   already there, and the key itself to the demo's `PORTFOLIO_ALLOCATION_DEMO_SERVICE_KEY`. The demo's own key name is
   how its server finds its own runs among the service's.
2. The presenter's passphrase: `cd apps/portfolio-allocation-demo/server && python3 -m portfolio_allocation_demo
   passphrase` (at a terminal; it prints only the hash). Put the hash in `PORTFOLIO_ALLOCATION_DEMO_PRESENTER`.
3. Simulate the workload once through the service with no inputs (`qwl-remote simulate portfolio-allocation`), so
   the template's plan can say a simulation passed its expectations. Then, in the qwl-service shell, approve the
   template: `cd /var/qwl && qwl-service-entrypoint qwl template approve
   /app/workloads/portfolio-allocation.template.yaml`. Put its code in `PORTFOLIO_ALLOCATION_DEMO_TEMPLATE`.

After the first deploy, check the visitor-address setting as for the other demos: its log line "simulations limited
for ADDRESS" should show a visitor's address, not the host's.

**On your own machine:**

```
pip install -r apps/portfolio-allocation-demo/server/requirements.txt
cd apps/portfolio-allocation-demo/server && PORTFOLIO_ALLOCATION_DEMO_SECURE_COOKIES=0 python -m portfolio_allocation_demo
```

With no settings it serves the page with the recorded runs (http://127.0.0.1:8000). To look at the page alone, any
static server will do: `cd apps/portfolio-allocation-demo/web && python3 -m http.server 8765`.

## Tests

* `tests/test_portfolio_allocation_demo.py` (the repository's suite): the presets are the recorder's and the
  notebook's eight cases, every recording is what the workload's module gives from its own proposals, `model.js`
  trains, compares and grades exactly as the module does (a changed rule graded again included), its random numbers
  and constants are the module's, the page names neither the workload language nor the host, and its looks are the
  MaxCut demo's.
* `cd apps/portfolio-allocation-demo/server && pytest` (71 tests): what the server passes on and keeps back, the
  cases it refuses, who may run on hardware, the passphrase, the limits, the choice of machine, a run slow to start
  found and not lost, the blueprint entry, the passphrase code the same as the MaxCut demo's, a real simulation
  through the real service over HTTP, and the page in a browser (sign-in, a hardware run followed after sign-in with
  its case, the choice of machine, a visitor's simulation of the notebook's stress case), where Node's Playwright is
  installed. Nothing reaches IBM or the deployed service.
