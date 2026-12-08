# Finance landscape demo

Web pages for unit 1 of the course, *Where Quantum Computing Fits in Finance*: one page per example the unit works
through. So far there is one page, **Price**: the unit's option (its section 1.3), priced exactly, by classical Monte
Carlo, by ordinary sampling of a quantum circuit, and by amplitude estimation (Suzuki et al., arXiv:1904.10246). You
pick or edit the option, press Simulate, and watch each amplified circuit's counts narrow down the price.

* `web/` holds the pages: plain JavaScript modules, SVG and CSS, with no build step. `server/` is their server. `index.html` sends a visitor to
  the Price page, `price.html`.
  * `js/model.js` holds the mathematics, line for line the workload's own module
    (`examples/lib/amplitude_estimation.py`): the model and its checks, the circuits' angles (the multiplexed
    rotations included), the circuits themselves with a small exact simulator, the likelihood, the Wilson interval
    and the estimate. A test holds the two to the same numbers, and the simulator to Qiskit's statevector. It also
    turns an option into the workload's inputs: the risk-neutral weights, the payoffs, the bound and the discount.
  * `js/price.js` draws the Price page, and talks to its server when it has one (below).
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

`server/` is the pages' server (FastAPI, no Qiskit). It serves the pages and runs their models through the QWL
service (`service/`). It is the portfolio-selection demo's server, copied and adapted to several pages: the
passphrase code is the same as the other demos' (a test checks it). It holds a planner key of the service, in its own
environment; the pages never see it.

* **Each page** has its own requests under `api/PAGE/` (`server/finance_landscape_demo/pages.py` lists the pages: the
  workload each runs, the qubits a machine needs for it, its request and its bounds). A page sends its own model, not
  the workload's inputs: the Price page sends its option and the shots, and the server checks them and works out the
  workload's inputs (the risk-neutral weights, the payoffs, the bound and the discount) as the page's `model.js` and
  the recorder do. A test holds the three to the same numbers.
* **Anyone** can simulate. For the Price page the server checks the option before the service sees it (a down price
  of $40 to $195, an up price of $45 to $200, a strike of $50 to $200, a rate of 0 to 10%, and no free money: down <
  $100 × (1 + rate) < up; 64, 128, 256, 512 or 1024 shots per circuit), and allows 20 simulations per visitor's
  address every 10 minutes, all pages together (`FINANCE_LANDSCAPE_DEMO_SIMULATIONS`). The page follows the run, then
  replays it power by power.
* **The presenter** signs in with a passphrase and can also run on IBM hardware. A run goes under the approval
  template of the page's workload, which a person approved at a terminal on the service (for the Price page,
  `service/workloads/amplitude-estimation.template.yaml`). The service and QWL check the template, its machines, its
  inputs and its budget before anything reaches IBM; the server adds no way round them. A run is one job.
* **The machine.** Beside "Run on IBM Quantum", the presenter's Machine menu offers "Least busy" (the default) and each
  machine the template allows that is taking jobs now, with its queue: the machines IBM says will run a job now, with
  room for the page's qubits, least busy first (`GET /api/PAGE/machines`, from the service's `GET /backends`, asked
  again after a minute). "Least busy" becomes a machine when the run starts, and the run names it: the service never
  sees `least_busy`. A machine that stops taking jobs is refused before anything is sent.
* The service answers a hardware run only once it has been submitted; the server waits up to 5 minutes, and if the
  answer still does not come, finds the run among the service's runs. A presenter's page that is reloaded, or signs
  in, while the page's hardware run is going follows that run with its option. The server keeps the options of its
  runs in memory; after a restart a run of one of the presets still gives its option (from `data/price.json`), and a
  run of an edited option is not followed by the page.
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
| `FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE` | The code of the amplitude-estimation template approved on the service (the Price page's) |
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
  agrees with the workload's mathematics, `model.js`, the recorder and the server turn an option into the same inputs,
  `model.js` works out the angles, circuits, likelihood and estimate exactly as the workload's module does, the pages
  name neither the workload language nor the host, and their looks are the MaxCut demo's.
* `cd apps/finance-landscape-demo/server && pytest` (57 tests): what the server passes on and keeps back, the requests
  it refuses, who may run on hardware, the passphrase, the limits, the choice of machine, a run slow to start found and
  not lost, a reloaded page given its run's option, the blueprint entry, the passphrase code the same as the MaxCut
  demo's, a real simulation through the real service over HTTP, and the Price page in a browser with its server
  (sign-in, a hardware run followed after sign-in, the choice of machine, a visitor's edited option simulated), where
  Node's Playwright is installed. Nothing reaches IBM or the deployed service.
