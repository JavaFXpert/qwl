# MaxCut demo

A web page that shows MaxCut solved by VQE. You draw a graph, press Simulate, and watch the cut form as the
optimizer works. The Algorithm view explains energy, circuit, search, readout and answer; the Backend view
shows the session and its jobs.

* `web/` is the page: plain JavaScript modules, SVG and CSS, with no build step.
  * `js/model.js` holds the mathematics. The circuit is one RY per qubit, so its state is a product state
    and every picture is exact.
  * `js/app.js` draws the page, and talks to its server when it has one.
  * `css/looks.css` holds three looks (Drafting sheet, Instrument, Datasheet) as design tokens; the footer's
    Look menu switches between them.
* `web/data/recorded.json` holds runs of `examples/15-maxcut-vqe.qwl.yaml` on the ideal simulator, one for
  each preset graph: every optimizer step, the outputs and the task timings. `tools/record.py` makes it;
  it runs locally and contacts nothing. The page opens on one of them.
* `server/` is the page's server (FastAPI, no Qiskit). It serves the page and runs graphs through the QWL
  service (`service/`).

## With its server

The server holds a planner key of the service, in its own environment; the page never sees it.

* **Anyone** can simulate a graph of 3 to 8 nodes. The server checks the graph's shape before the service
  sees it, and allows 20 simulations per visitor's address every 10 minutes (`MAXCUT_DEMO_SIMULATIONS`).
  The page follows the run, then replays its 30 steps.
* **The presenter** signs in with a passphrase and can also run the graph on IBM hardware. The run goes
  under the MaxCut approval template that a person approved at a terminal on the service
  (`service/workloads/maxcut-vqe.template.yaml`). The service and QWL check the template, its machines, its
  inputs and its budget before anything reaches IBM; the server adds no way round them.
* **The machine.** Beside "Run on IBM Quantum", the presenter's Machine menu offers "Least busy" (the
  default) and each machine the template allows that is taking jobs now, with its queue: the machines IBM
  says will run a job now, with room for 8 qubits, least busy first (`GET /api/machines`, from the
  service's `GET /backends`, asked again after a minute). "Least busy" becomes a machine when the run
  starts, and the run names it: the service never sees `least_busy`. The menu remembers the choice; a
  machine that stops taking jobs is refused before anything is sent. The Backend tab says which machine
  the next run would use, and which one a run is on. The page shows each
  step as its job comes back, the job IDs, the QPU time charged, and what is left of the day's budget.
  The service answers a hardware run only once it is going, which can take a minute; the server waits up to
  5 minutes, and if the answer still does not come, finds the run among the service's runs. A presenter's
  page that is reloaded, or signs in, while the demo's hardware run is going follows that run with its graph.
* The passphrase is kept only as a salted scrypt hash. Five wrong tries from one address (or 30 in all)
  wait 15 minutes. Signing in sets a signed cookie for 12 hours: HTTP-only, HTTPS-only, `SameSite=Strict`.
  A new passphrase signs the presenter out.
* A page follows only the runs its server started, by a signed token. It is shown the run's status,
  steps, outputs, job IDs and QPU time; never keys, codes, names, paths or the service's own messages.

| Setting | What it is |
|---|---|
| `MAXCUT_DEMO_SERVICE_URL` | The service, such as `https://qwl-service.onrender.com` |
| `MAXCUT_DEMO_SERVICE_KEY` | A planner key of the service, for the demo alone (secret) |
| `MAXCUT_DEMO_PRESENTER` | The passphrase's hash, from `python -m maxcut_demo passphrase` (secret) |
| `MAXCUT_DEMO_TEMPLATE` | The code of the MaxCut template approved on the service |
| `MAXCUT_DEMO_SECRET` | Signs the cookie and the run tokens. Without it, a restart signs the presenter out |
| `MAXCUT_DEMO_BEHIND_PROXY` | `1` on a host's proxy: a visitor's address is the last one in `X-Forwarded-For` |
| `MAXCUT_DEMO_SECURE_COOKIES` | Default `1`. `0` only to sign in over plain HTTP on your own machine |

Without the service's address and key, the page replays the recorded runs; without the passphrase or the
template, it offers no hardware runs. A page whose server answers signs the presenter in only through it: the
mock sign-in, which takes any passphrase, is only for a copy of the page with no server.

**Setting it up on Render** (`render.yaml` has it as the `maxcut-demo` service). On your Mac:

1. A planner key for the demo: `python -m qwl_service new-key maxcut-demo`. Add
   the `maxcut-demo=...` entry it prints to the service's `QWL_SERVICE_PLANNER_KEYS`, and the key itself to
   the demo's `MAXCUT_DEMO_SERVICE_KEY`.
2. The presenter's passphrase: `cd apps/maxcut-demo/server && python3 -m maxcut_demo passphrase` (at a
   terminal; it prints only the hash). Put the hash in `MAXCUT_DEMO_PRESENTER`.
3. The template's code (the one approved on the service) in `MAXCUT_DEMO_TEMPLATE`. With `backends: any`
   (the MaxCut template's since 2026-12-07), every machine the account can use is in the Machine menu; with
   a list, only those.

After the first deploy, check the visitor-address setting. Its log line "simulations limited for ADDRESS"
should show a visitor's address, not the host's. If it shows the host's, every visitor shares one limit.

**On your own machine:**

```
pip install -r apps/maxcut-demo/server/requirements.txt
cd apps/maxcut-demo/server && MAXCUT_DEMO_SECURE_COOKIES=0 python -m maxcut_demo      # http://127.0.0.1:8000
```

With no settings it serves the page with the recorded runs. To look at the page alone, any static server
will do: `cd apps/maxcut-demo/web && python3 -m http.server 8765`. Without a server, a graph that is not a
preset is solved in the browser by a simple pattern search, the page says it is a stand-in and not COBYLA,
and the presenter's sign-in is a mock.

## Tests

* `tests/test_maxcut_demo.py` (the repository's suite): the recordings agree with `model.js`, and the page
  names neither the workload language nor where the service runs.
* `cd apps/maxcut-demo/server && pytest` (47 tests): what the server passes on and keeps back, who may run on
  hardware, the passphrase, the limits, the choice of machine, the blueprint entry, a real simulation through the real service over
  HTTP, and the page's sign-in in a browser (where Node's Playwright is installed). Nothing reaches IBM or the
  deployed service.
