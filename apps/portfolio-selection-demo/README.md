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
* `server/` is the page's server (FastAPI, no Qiskit). It serves the page and runs menus through the QWL service
  (`service/`). It is the MaxCut demo's server, copied and adapted; the passphrase code is the same in both (a test
  checks it).
* `web/data/recorded.json` holds runs of `examples/16-portfolio-selection.qwl.yaml` on the ideal simulator, one for each
  preset menu: the outputs the page replays, and how long each run took. `tools/record.py` makes it; it runs locally
  and contacts nothing. The page opens on the notebook's ten assets.

## What the page shows

* **Fig. 1, Portfolios:** every portfolio of the menu, faintly, by risk (standard deviation) and expected profit: the
  answer key, used only to grade. Each preference's proposals land in turn, in a shade from variance-minded to
  profit-minded, and the archive's front is drawn through them. The rule `CVaR <= limit` is the line
  `profit = kappa * sd - limit`; what falls below it fails. At the end the exact front and the best possible portfolio
  are shown beside the choice. **Tap any dot** for that portfolio: its row of switches and holdings, its profit, risk
  and loss in its worst years against the rule, and whether another portfolio beats it on both profit and risk (that
  one is ringed, and the corner of everything that would beat it shaded). Fig. 6 then follows the tapped portfolio.
  With the Score part open, Fig. 1 also draws the chosen preference's **line of equal score** through its lowest-score
  portfolio (◆): every portfolio lies on or below it. The front portfolios some weight's line touches are hollow
  diamonds; the rest sit in dents no line reaches, so a weighted score never picks them, though sampling can.
* **Pair calculator**, in the Model part: tap two assets in the table and a line works out the pair's variance,
  each asset's own plus twice their covariance, and its risk against each asset alone; the pair's cells are outlined
  in Fig. 2.
* **Edit menu** (with Cancel and Done): each asset is a disc on the plane of the two shared factors: across, how its
  profit rises or falls with the economy; up, with interest rates (the axes say so at both ends). Assets out the same
  way from the centre rise and fall together; opposite ways, one offsets the other. Its size is its own risk, and the
  number inside its expected profit a year. Tap an asset and lines show what it moves with (thick for much shared
  risk, dashed where it offsets), and a box gives its profit and own risk, each with what it means. Drag to move it,
  tap space to add one: 4 to 10 assets. The Model part's table and covariance follow as you drag.
* **Algorithm**, in six parts: the model and its covariance, the score as a matrix at a chosen preference, the circuit
  and its angles, the training landscape (computed in the browser) with the circuit's likeliest portfolios, the
  archive with its front, the exact front and the classical weighted-sum winners, and the choice: the rule's controls,
  the chosen portfolio's year as the model spreads it (a bell curve with its worst years shaded, VaR where they begin,
  CVaR their average, against the limit), each figure of the choice with what it means, graded against every portfolio
  and against random guessing with the same number of shots.
* **One layer on two assets**, from the Circuit part: the course notebook's two assets at w = 0.5, with sliders for γ
  and β. Run the circuit to the start, the cost layer or the mixer and watch the four probabilities and amplitudes:
  the cost layer turns phases but leaves every probability at 25%; the mixer moves probability toward low scores.
  Each portfolio is written A first, with Qiskit's bitstring (qubit 0 on the right) beside it.
* **Every control has a tooltip** saying what it does, as on the finance-landscape pages.
* **Glossary**, from the header: the course glossary's terms that this page uses (16 of its 21), in the notebooks'
  words, as the finance-landscape pages give theirs.
* **Audit this run**, at the end of the Choice part: the course's seven evidence questions answered for the menu,
  the rule and the run on show, the distinction to keep for optimization, and the course's Check 1.7, as on the
  finance-landscape pages. A stricter rule is answered at once.
* **Check**, at the end of each Algorithm part: a question after the course notebook's "Check your understanding",
  beside what it asks about, with an answer you reveal, worked out from the menu on the page (a pair's variance; what a weight changes; what a phase alone
  does; why shots spread around the average; quantum shots against market uncertainty; what a stricter rule does).
* **Backend:** what ran and where, the shots per preference (16 to 128), one job of nine circuits, and the noise chart:
  for each preference the trained circuit's average score before noise, the band the shots alone allow, the run's own
  sampled average and best sample, and a random portfolio's average.

Without a server, a menu with no recorded run is computed in the browser: the same training and circuits, simulated
exactly, with the samples drawn there. The page says so. "Run on IBM Quantum" (after the mock sign-in) replays the
same numbers at a hardware job's pace, with example budget figures.

The page never names the workload language or where its service runs (a test checks this); Qiskit, QAOA and IBM
Quantum are named. Its citation of the paper keeps to what the paper reports, and claims no quantum advantage.

## With its server

The server holds a planner key of the service, in its own environment; the page never sees it.

* **Anyone** can simulate a menu of 4 to 10 assets. The server checks the menu before the service sees it (each
  asset's profit $0 to $15, its responses to the two factors -10 to 10, its own risk $0.50 to $10, at least one profit
  above $0; 16, 32, 64 or 128 shots per preference; a confidence of 90, 95 or 99%; a CVaR limit of $0 to $100), and
  allows 20 simulations per visitor's address every 10 minutes (`PORTFOLIO_SELECTION_DEMO_SIMULATIONS`). The page
  follows the run, then replays it preference by preference.
* **The presenter** signs in with a passphrase and can also run the menu on IBM hardware. The run goes under the
  portfolio-selection approval template that a person approved at a terminal on the service
  (`service/workloads/portfolio-selection.template.yaml`). The service and QWL check the template, its machines, its
  inputs and its budget before anything reaches IBM; the server adds no way round them. A run is one job: the nine
  trained circuits, sampled together.
* **The machine.** Beside "Run on IBM Quantum", the presenter's Machine menu offers "Least busy" (the default) and each
  machine the template allows that is taking jobs now, with its queue: the machines IBM says will run a job now, with
  room for 10 qubits, least busy first (`GET /api/machines`, from the service's `GET /backends`, asked again after a
  minute). "Least busy" becomes a machine when the run starts, and the run names it: the service never sees
  `least_busy`. A machine that stops taking jobs is refused before anything is sent.
* The service answers a hardware run only once it has been submitted; the server waits up to 5 minutes, and if the
  answer still does not come, finds the run among the service's runs. A presenter's page that is reloaded, or signs
  in, while the demo's hardware run is going follows that run with its menu.
* The passphrase is kept only as a salted scrypt hash. Five wrong tries from one address (or 30 in all) wait 15
  minutes. Signing in sets a signed cookie for 12 hours: HTTP-only, HTTPS-only, `SameSite=Strict`. A new passphrase
  signs the presenter out.
* A page follows only the runs its server started, by a signed token. It is shown the run's status, outputs, job IDs
  and QPU time; never keys, codes, names, paths or the service's own messages.

| Setting | What it is |
|---|---|
| `PORTFOLIO_SELECTION_DEMO_SERVICE_URL` | The service, such as `https://qwl-service.onrender.com` |
| `PORTFOLIO_SELECTION_DEMO_SERVICE_KEY` | A planner key of the service, for this demo alone (secret) |
| `PORTFOLIO_SELECTION_DEMO_PRESENTER` | The passphrase's hash, from `python -m portfolio_selection_demo passphrase` (secret) |
| `PORTFOLIO_SELECTION_DEMO_TEMPLATE` | The code of the portfolio-selection template approved on the service |
| `PORTFOLIO_SELECTION_DEMO_SECRET` | Signs the cookie and the run tokens. Without it, a restart signs the presenter out |
| `PORTFOLIO_SELECTION_DEMO_BEHIND_PROXY` | `1` on a host's proxy: a visitor's address is the last one in `X-Forwarded-For` |
| `PORTFOLIO_SELECTION_DEMO_SECURE_COOKIES` | Default `1`. `0` only to sign in over plain HTTP on your own machine |

Without the service's address and key, the page replays the recorded runs; without the passphrase or the template,
it offers no hardware runs. A page whose server answers signs the presenter in only through it.

**Setting it up on Render** (`render.yaml` has it as the `portfolio-selection-demo` service). On your Mac:

1. A planner key for the demo: `python -m qwl_service new-key portfolio-selection-demo`. Add the
   `portfolio-selection-demo=...` entry it prints to the service's `QWL_SERVICE_PLANNER_KEYS`, after the entries
   already there, and the key itself to the demo's `PORTFOLIO_SELECTION_DEMO_SERVICE_KEY`. The demo's own key name is
   how its server finds its own runs among the service's.
2. The presenter's passphrase: `cd apps/portfolio-selection-demo/server && python3 -m portfolio_selection_demo
   passphrase` (at a terminal; it prints only the hash). Put the hash in `PORTFOLIO_SELECTION_DEMO_PRESENTER`.
3. Simulate the workload once through the service with no inputs (`qwl-remote simulate portfolio-selection`), so the
   template's plan can say a simulation passed its expectations. Then, in the qwl-service shell, approve the template:
   `cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/portfolio-selection.template.yaml`. Put
   its code in `PORTFOLIO_SELECTION_DEMO_TEMPLATE`.

After the first deploy, check the visitor-address setting as for the MaxCut demo: its log line "simulations limited
for ADDRESS" should show a visitor's address, not the host's.

**On your own machine:**

```
pip install -r apps/portfolio-selection-demo/server/requirements.txt
cd apps/portfolio-selection-demo/server && PORTFOLIO_SELECTION_DEMO_SECURE_COOKIES=0 python -m portfolio_selection_demo
```

With no settings it serves the page with the recorded runs (http://127.0.0.1:8000). To look at the page alone, any
static server will do: `cd apps/portfolio-selection-demo/web && python3 -m http.server 8765`.

## Tests

* `tests/test_portfolio_selection_demo.py` (the repository's suite): the presets are the recorder's, every recording
  agrees with the workload's mathematics, `model.js` trains and chooses exactly as the workload's module does, the
  page names neither the workload language nor the host, and its looks are the MaxCut demo's.
* `cd apps/portfolio-selection-demo/server && pytest` (64 tests): what the server passes on and keeps back, the menus
  it refuses, who may run on hardware, the passphrase, the limits, the choice of machine, a run slow to start found
  and not lost, the blueprint entry, the passphrase code the same as the MaxCut demo's, a real simulation through the
  real service over HTTP, and the page in a browser (sign-in, a hardware run followed after sign-in, the choice of
  machine, a visitor's simulation; a tapped portfolio, the line of equal score, each part’s check, the pair
  calculator, the two-asset sandbox), where Node's Playwright is installed. Nothing reaches IBM or the deployed
  service.
