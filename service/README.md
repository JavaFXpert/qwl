# QWL service (prototype)

A small HTTP service that runs registered QWL workloads on request. A simulation runs at once, or is queued
and followed by its run ID. A run on an IBM quantum computer needs a plan that a named person approved, and
each approval allows one run.
The service never blocks a request on IBM's queue. It submits the run, answers with a `run_id`, and a background collector
fetches the result.

QWL does the work. The service calls the `qwl` command line with `--json` for every request and reads
the answer. That costs about 1.5 s per call, mostly importing Qiskit. All calls go through
`qwl_service/engine.py`, so a warm in-process engine can replace it later without touching the API.

## Run it locally

From the root of this repository:

```bash
python -m venv .venv && . .venv/bin/activate
```

```bash
pip install -r service/requirements.txt -e ".[ibm]" -e "./service[test]"
```

```bash
QWL_HOME=$PWD/.qwl-service QWL_SERVICE_WORKLOADS=$PWD/service/workloads python -m qwl_service
```

It listens on `127.0.0.1:8000`. Try it:

```bash
curl -s -X POST localhost:8000/workloads/bell-demo-direct/simulate -H 'content-type: application/json' -d '{"inputs": {"shots": 2000}}'
```

Hardware is off unless `QWL_SERVICE_HARDWARE=1` is set. While it is off, the service contacts nobody,
and no IBM account is needed.

Tests (about 25 s; ideal and fake-backend simulators only, nothing reaches IBM):

```bash
cd service && python -m pytest -q
```

Run them with the virtual environment active: workloads that start `python` find it on `PATH`.

## Configuration

All settings are environment variables. None of them is a secret: the key variables hold hashes, not keys.

| Variable | Default | Meaning |
|---|---|---|
| `QWL_SERVICE_WORKLOADS` | `./workloads` | The directory of registered workloads: each `NAME.qwl.yaml` in it, with the Python modules its `compute` steps name beside it |
| `QWL_HOME` | `~/.qwl/service` | Where QWL keeps run records, saved plans and simulations. Put it on persistent storage |
| `QWL_SERVICE_HARDWARE` | off | `1` allows plans, `/backends`, submissions and collection. Off: none of these contacts IBM. On, it needs at least one approver key |
| `QWL_SERVICE_PLANNER_KEYS` | none | API keys of planners: `NAME=SHA256,...` (see [Keys and roles](#keys-and-roles)) |
| `QWL_SERVICE_APPROVER_KEYS` | none | API keys of approvers, the people who approve plans, in the same form |
| `QWL_SERVICE_APPROVAL_HOURS` | `24` | How long an approval stays good for its one run |
| `QWL_SERVICE_COLLECT_INTERVAL` | `25` | Seconds between two passes of the collector |
| `QWL_SERVICE_SETTLE` | `30` | Seconds `qwl submit` and `qwl collect` wait for the step they start; a step still running after that is reported as `running` and collected later |
| `QWL_SERVICE_SIMULATE_TIMEOUT` | `300` | Seconds a simulation may take |
| `QWL_SERVICE_QUEUE_LIMIT` | `20` | Queued simulations (counting the one running) the service holds at once; one more is refused with `429` |
| `QWL_SERVICE_REQUIRE_KEYS` | off | `1`: refuse to start without at least one key, so that a service on a public address is never open. The image sets it |
| `QWL_SERVICE_QWL` | this Python, `-m qwl.cli` | The `qwl` command to run |
| `QWL_SERVICE_HOST`, `QWL_SERVICE_PORT` | `127.0.0.1`, `8000` | Where `python -m qwl_service` listens. With no `QWL_SERVICE_PORT`, the port is `PORT`, as a host such as Render sets it |

The IBM account comes from `QISKIT_IBM_TOKEN` and `QISKIT_IBM_INSTANCE` in the service's environment.
Nothing else reads it: requests cannot carry credentials, and simulations run without the variables.
Any text that comes back from `qwl` is scrubbed of their values before the service keeps, logs or
returns it.

## Keys and roles

Two kinds of API key, sent as `Authorization: Bearer KEY`:

* A **planner** (an application or an agent) may validate, simulate, ask for plans, submit approved plans
  and follow runs.
* An **approver** is a person. An approver may do all of that, and only an approver may approve a plan.

Each key belongs to a name, and the service records who planned, approved and submitted each run. Make a
key with:

```bash
python -m qwl_service new-key alice
```

It prints the key, once, and the entry for the service, `alice=<SHA-256 of the key>`. Give the key to
alice, and put the entry in `QWL_SERVICE_APPROVER_KEYS` (or `QWL_SERVICE_PLANNER_KEYS`), with entries
separated by commas. The service is given only hashes, so its environment holds no usable key.

With no keys at all, the service is open, and it refuses to start with hardware on. Once there are keys,
every endpoint but `/health` and `/live` needs one (`401` without).

## API

| Endpoint | What it does |
|---|---|
| `GET /health` | `qwl status`: whether it can simulate, whether an IBM account is set up (described in words, never shown), installed versions against the pins |
| `GET /whoami` | The name and role of the key that asked, for a person checking their keys |
| `GET /live` | For a host's frequent health check: `200` while the service answers and its simulation queue runs, `503` if the queue has stopped. Starts no `qwl` process |
| `GET /workloads` | The registered workloads, with their inputs |
| `POST /workloads/{name}/validate` | `{"inputs": {...}}` → `qwl validate --json` |
| `POST /workloads/{name}/simulate` | `{"inputs": {...}, "simulator": "ideal" \| "aer" \| "FakeManilaV2", "seed": N}` → outputs, and each expectation's result, once the simulation has run |
| `POST /workloads/{name}/simulations` | The same body → `202`, `{"run_id": "sim-...", "status": "queued", "ahead": N}` at once; the simulation runs in turn, and `GET /runs/{run_id}` gives its result (below) |
| `POST /workloads/{name}/plan` | `{"inputs": {...}, "backend": "ibm_chicago"}` → the plan, with its `approval_code`, where its approval stands, and `queue_advice` when the machine has jobs waiting *(hardware)* |
| `GET /plans`, `GET /plans/{code}` | The plans and their approvals; one plan in full, for the approver to review *(hardware)* |
| `POST /plans/{code}/approve` | Approve a plan, for one run: approvers only *(hardware)* |
| `POST /workloads/{name}/runs` | `{"inputs": {...}, "backend": "...", "approval_code": "..."}` → `202`, `{"run_id", "status": "waiting", "jobs": [...]}`, for an approved plan; or `"template": "..."` instead of `approval_code`, for a run under an approved template. One hardware run at a time: `409` while another is going *(hardware)* |
| `GET /templates`, `GET /templates/{code}` | The templates a person approved: state, expiry, machines, input rules, budget and the UTC day's use so far *(hardware)* |
| `POST /templates/{code}/revoke` | Stop a template now, approvers only; `{"cancel": true}` also cancels its runs' jobs still at IBM *(hardware)* |
| `GET /runs` | The hardware runs this service submitted, and the simulations it queued (`"kind": "simulation"`) |
| `GET /runs/{run_id}` | Status, IBM job IDs, and the outputs and expectation results once finished. A workload that minimizes shows each optimizer step so far under `minimize.TASK.steps` (`x`, `value`, `std_error`, and on IBM `job_id`), so a page can replay the search; `GET /runs` leaves the steps out |
| `GET /backends` | The machines the account can use, least busy first *(hardware)* |

Request bodies accept only the fields above. A workload, YAML or code in a request is refused (`422`).
The service runs only the files in `QWL_SERVICE_WORKLOADS`. It finds a workload by listing that
directory, never by turning a request into a path, and it does not serve a link that points outside.

### A queued simulation

For a client that should not hold a request open while a workload runs, such as a web app behind a proxy
with a timeout. `POST /workloads/maxcut-vqe/simulations` with `{"inputs": {"graph": [[0, 1], [1, 2],
[2, 0]]}}` answers at once with a `run_id`. `GET /runs/{run_id}` then says `queued` (with `ahead`, the
simulations to run before it), `running`, and in the end `completed` (with `outputs`, `expectations` and
`seed`), `failed` (with `error`: what QWL or the workload said, such as an input of the wrong kind) or
`interrupted`. Simulations run one at a time, in the order they came. Their records are kept under
`QWL_HOME`, so a result can still be fetched after a restart. A restart (or a deploy) queues again the
simulations that were waiting; one that was running is marked `interrupted`, with an `error` that says to
ask again, and is not started again. A workload that fixes its seed (`target.seed`) uses it whatever the
request asks, as QWL always does; the answer then has a `seed_note` saying so.

### From a web app

Call the service from the web app's **server**, with the key in the server's secrets (an environment
variable of its host), never from the browser: whoever holds the key can run simulations here, and the
service sets no CORS headers for a page to call it. The pattern is the one above: post, keep the
`run_id`, and look again (from the server, or from the page through the server) until the run has
finished. On `429`, wait as `Retry-After` says and ask again; on `interrupted`, ask again.

`examples/clients/maxcut_service_client.py` does this in Python, with the standard library only:
`start(graph)` returns a run ID, `check(run_id)` how the run stands, and `solve(graph)` both, waiting.
On hardware, under a template a person approved ("Under a template", below):
`start_on_hardware(graph, template)` returns a run ID (`nodes` is the graph's own unless given),
`check(run_id)` follows it, `solve_on_hardware(graph, template)` waits for it (about 5 minutes), and
`budget(template)` says what is left of the UTC day. `service/tests/test_client.py` runs it against the
service served over HTTP. The same in JavaScript, for a Node server (18 or later):

```js
const headers = {Authorization: `Bearer ${process.env.QWL_KEY}`, "Content-Type": "application/json"};
const url = process.env.QWL_URL;                       // https://qwl-service.onrender.com

async function start(graph) {                          // -> the run ID, at once
  const r = await fetch(`${url}/workloads/maxcut-vqe/simulations`,
                        {method: "POST", headers, body: JSON.stringify({inputs: {graph}})});
  if (!r.ok) throw new Error(`${r.status}: ${(await r.json()).detail}`);   // 429: wait Retry-After, ask again
  return (await r.json()).run_id;
}

async function check(runId) {                          // status: queued, running, completed, failed, interrupted
  const r = await fetch(`${url}/runs/${runId}`, {headers});
  if (!r.ok) throw new Error(`${r.status}: ${(await r.json()).detail}`);
  return r.json();                                     // completed: .outputs.cut, .outputs.partition, ...
}

async function startOnHardware(graph, template) {      // -> the run ID; follow it with check(), every 15 s or so
  const nodes = 1 + Math.max(...graph.flatMap(([i, j]) => [i, j]));
  const r = await fetch(`${url}/workloads/maxcut-vqe/runs`, {method: "POST", headers,
    body: JSON.stringify({backend: "ibm_kingston", template, inputs: {nodes, graph}})});
  const said = await r.json();
  if (r.status === 409 && r.headers.get("Retry-After"))  // another hardware run is going: try again later
    throw Object.assign(new Error(said.detail), {retryAfter: Number(r.headers.get("Retry-After"))});
  if (!r.ok) throw new Error(`${r.status}: ${said.detail ?? said.error}`);   // 403: the template refused it
  return said.run_id;
}
```

A hardware run is not a simulation: it uses QPU time from the template's daily budget, takes minutes,
and is not asked for again on `interrupted` (a person continues it; its `note` says how). Answer the
user's request with the run ID and look again from the server, rather than holding the request open. On
`409` with `Retry-After`, another hardware run is going: say so, or try later. On `403`, the template
refused the run, and the reason (the budget or run count for the day, the template's state, or inputs
outside it) does not change by waiting: offer a simulation instead.

### A hardware run

1. `POST /workloads/bell-demo-direct/simulate`: a plan reports whether the latest simulation of the
   same document and inputs met the workload's `expect:` section. QWL gives no code after a failed one.
2. `POST /workloads/bell-demo-direct/plan` with the backend and inputs (a planner's key, or an
   approver's).
3. A person with an approver key reads the plan (`GET /plans/CODE`; `plan` is its text) and, if they
   agree, approves it: `POST /plans/CODE/approve`.
4. `POST /workloads/bell-demo-direct/runs` with the same inputs, the same backend and the plan's
   `approval_code`.

The service never makes or guesses a code. A run without one is refused before anything else happens.
It is refused too if the plan was not approved, if the approval is older than
`QWL_SERVICE_APPROVAL_HOURS`, or if the request is not for the workload, backend and inputs that were
approved. **An approval allows one run.** The approval is marked as being used before QWL is asked to
submit. A second submission is refused, even one sent at the same moment. If the submission's outcome
is not known (a timeout, a crash), the approval stays spent. If QWL refuses before submitting, or the
backend check fails, the approval stays good. To run the same plan again, ask for the plan again: that
starts a new approval, which a person approves again. The earlier ones are kept under `history`.

Right before submitting, the service asks IBM about the planned machine again, and only that machine
(as `qwl plan` does, with `python -m qwl.ibm backends --name NAME`; about 6 s, against about 10 s to
list every machine). It refuses a machine the account cannot use, or one that is not operational. QWL then checks the code against the plan it saved under
`QWL_HOME/plans`. It refuses a code that does not cover exactly this document, these inputs, this
backend and the circuits as built. `least_busy` is not accepted as a backend, because a plan approves one
machine.

### Under a template

A plan approves one run. For a web app that calls a workload on hardware with inputs its users supply, a
person approves a **template** instead, once: a file beside the workload that names the inputs a run may
set and their rules, the machines, a QPU budget per run and per UTC day, and an expiry date
(`design/approval-templates.md`, SPEC 14.1). `maxcut-vqe.template.yaml` is the MaxCut one: `nodes` 3 to 8
(each value its own circuit, all six built and approved with it), `graph` any value the workload accepts
(it reaches only the cost and the scoring), any machine the account can use, 600 s a run (a run's session is held to
10 minutes), 1800 s and 6 runs a UTC day, until 2027-01-06. `portfolio-selection.template.yaml` is the
portfolio-selection one: `assets` 4 to 10 (seven circuits, all built and approved with it), `menu` any value the
workload accepts (it reaches only the classical training, the circuit's parameter values and the scoring),
`shots` 16 to 128 per weight, `confidence` 0.9, 0.95 or 0.99, `cvar_limit` 0 to 100, any machine, and the same
budget. A run of it is one sampler job, expected to use seconds of QPU time.
`amplitude-estimation.template.yaml` is the amplitude-estimation one: `scenario_qubits` 1 or 2 (each its own four
circuits, all built and approved with it), `probabilities` and `payoffs` any value the workload accepts (they reach
only the circuits' parameter values and the classical estimate), `bound` 0.01 to 10000, `discount` 1 to 1.5, `shots`
64 to 1024 per circuit, any machine, 300 s a run, and 1800 s and 6 runs a UTC day. A run of it is one sampler job of
at most 7168 shots on 2 or 3 qubits.
`quantum-features.template.yaml` is the quantum-features one: `dataset` moons, circles or xor (each 240 observations;
it reaches only the circuit's parameter values and the classical fit), `precision` 0.05 or 0.1, any machine, 600 s a
run, and 1800 s and 6 runs a UTC day. A run of it is one estimator job: the two-qubit circuit at 240 observations.
`trade-settlement.template.yaml` is the trade-settlement one: `trade_count` 3 to 8 (the number of qubits: each its
own circuit, all six built and checked at approval), any `accounts` and `trades` (they reach only the classical
training, the circuit's parameter values and the ledger check), `shots` 16 to 128 per strength of the penalty, any
machine, 300 s a run, and 1800 s and 6 runs a UTC day. A run of it is one sampler job of 5 circuits, at most 640
shots.
`portfolio-allocation.template.yaml` is the portfolio-allocation one: one circuit of eight qubits for every case;
any `menu`, `rebalance`, `limit_risk` and `scenarios` (the workload checks them; like every other input they reach
only the classical training, the circuit's parameter values and the checks after the job), `sector_cap` 0 to 6,
`held_cap` 0 to 4, `fee_rate` 0 to 0.2, `fixed_fee` 0 to 10, `risk_model` gaussian or scenario, `confidence` 0.9,
0.95 or 0.99, `cvar_limit` 0 to 100, `shots` 256 to 1024 per circuit, any machine, 600 s a run, and 1800 s and 6 runs
a UTC day. A run of it is one sampler job of 6 circuits, at most 6144 shots.

The machines are a list, or `backends: any`: any machine the IBM account can use. Either way a run names
the one it uses in `"backend"`; `least_busy` is refused. For the least busy one, ask `GET /backends` (least
busy first) and name it.

**Approving it takes a person at a terminal on the service's instance.** No endpoint approves a template,
and none can: QWL refuses to approve one unless its input and output are a terminal, and the person
types the code after reading the template's plan. In a shell on the instance (on Render: the service's
**Shell** tab):

```bash
cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/maxcut-vqe.template.yaml
```

The portfolio-selection, amplitude-estimation, quantum-features, trade-settlement and portfolio-allocation templates
are approved the same way, with `portfolio-selection.template.yaml`, `amplitude-estimation.template.yaml`,
`quantum-features.template.yaml`, `trade-settlement.template.yaml` and `portfolio-allocation.template.yaml`. Simulate each one's workload through
the service first, with no inputs in the request (the plan looks for a simulation of the
workload as written): the plan then says it passed the workload's expectations. It gives no code if the latest
such simulation failed them, and says so when there is none.

`qwl-service-entrypoint` runs the command as the service's own user, `qwl`, keeping the terminal and the
environment, so the template's ledger is the service's to write. Running from `/var/qwl` lets the plan
find the service's simulations. The approval is kept under `QWL_HOME/templates` and outlives deploys. A
change to the template file, the workload or its module gives a new code, and runs under the old one are
refused until a person approves the new file. A template suspended by its breaker (three runs in a row
failed their expectations) is resumed the same way: `qwl template resume CODE`.

**A run under it** is `POST /workloads/maxcut-vqe/runs` with `{"template": "CODE", "backend":
"ibm_kingston", "inputs": {"nodes": 6, "graph": [...]}}`, with the planner's key. Before anything reaches
IBM, QWL checks that the template is active and covers this workload as it is now, this machine and these
inputs; hands the run the circuits approved with it; and reserves the run's budget in the template's
ledger, refusing a run the day cannot take. A refusal is `403`, and says which check failed. The ledger
records every decision, with the key's name as the requester. Once the run is collected, its reservation
is replaced by what IBM charged (for a session, the session's time, not only its jobs'). The run's
`template` gives the code, the seconds reserved and, once known, settled.

**Stopping it.** `POST /templates/CODE/revoke` with an approver's key stops it at once, from anywhere: it
only takes permission away. `{"cancel": true}` also cancels the jobs of its runs still at IBM. Revoking is
not undone; approve the file again for a new registration.

### Queues

When the planned machine has jobs waiting, or is not ready, the plan carries `queue_advice`. It gives
the queue, a note, and up to four ready machines with enough qubits and fewer jobs waiting. IBM reports
a job as running while it waits at the machine. In one trial, a Bell job on ibm_chicago with 3 jobs
waiting was "running" for 5 minutes, of which 1.2 s was on the QPU. The service asks for the list of
machines while the plan is being made, so the advice adds little time. A plan approves one machine: to
use another, ask for a plan for it.

The collector calls `qwl collect` for each unfinished run every `QWL_SERVICE_COLLECT_INTERVAL` seconds,
and `GET /runs/{run_id}` looks again if the last look is more than 5 seconds old. A run ends as
`completed`, `failed` or `interrupted`. The service does not resume an interrupted run on its own: a
person can, with `qwl collect RUN_ID --resume --home $QWL_HOME` (on Render, from the Shell tab, after
`qwl-service-entrypoint` as above); an interrupted run's answer has a `note` saying so.

**One hardware run at a time.** A submission, with an approval code or a template, is refused with `409`
(and `Retry-After: 60`) while a run the service submitted has not finished; an approval stays good when
this refuses. A run in a session holds its machine for minutes, and the web app tries again later. An
interrupted run does not hold the next one back.

## From your own computer: `qwl-remote`

`service/remote/qwl_remote.py` does what the `curl` commands above do, with your keys read from the macOS
Keychain, so no key is typed, pasted into a command or printed. It is one file in Python's standard
library: copy it anywhere and run it with the Mac's own `python3` (3.9 or later).

```bash
python3 service/remote/qwl_remote.py keys check
```

It looks for the planner key in the Keychain item `qwl-service` and the approver key in
`qwl-service-approver` (`QWL_PLANNER_KEYCHAIN` and `QWL_APPROVER_KEYCHAIN` name others). Where there is
no Keychain, `QWL_PLANNER_KEY` and `QWL_APPROVER_KEY` give them. The service is `QWL_URL`, or
`https://qwl-service.onrender.com`.

| Command | What it does |
|---|---|
| `health` | Whether the service is up, hardware is on and IBM is set up (no key) |
| `keys check` | Whether each key is there and is a key rather than its Render entry, what the service accepts it as (`GET /whoami`), and the entry to compare with Render's |
| `keys store planner\|approver` | Stores a key you have, typed twice and not shown |
| `keys new planner\|approver NAME` | Makes a key, stores it, and prints only its entry for Render (`--replace` to replace one already stored) |
| `workloads` | The workloads and their inputs |
| `simulate WORKLOAD --set NAME=VALUE ...` | Simulates and prints the outputs and expectations (`--simulator`, `--seed`) |
| `plan WORKLOAD --backend B --set ...` | The plan of a hardware run and its approval code (no QPU time) |
| `approve CODE` | Shows the plan to an approver, who types its code to approve it for one run |
| `submit WORKLOAD --backend B --code CODE` or `--template CODE` | Submits a hardware run; shows a template's budget first, and asks for a typed `yes` (`--yes` not to) |
| `runs`, `show RUN`, `follow RUN` | The runs; one run; one run until it ends (a look every 15 s) |
| `templates` | The approved templates with what is left of today's budget, or the command that approves one |
| `revoke CODE [--cancel]` | Stops a template; the approver types its code |

`qwl-remote --help`, and `qwl-remote COMMAND --help`, give every option with examples. `--json` before the command prints the service's answer as it is. Inputs are `--set NAME=VALUE`, where a
VALUE that reads as JSON is taken as JSON, or `--inputs '{...}'`.

The tool adds rules of its own and loosens none of the service's. `approve`, `revoke` and `submit`
(without `--yes`) refuse without a person at a terminal, before anything is sent. Approving a template
is not done here at all: that takes a terminal on the service's own instance, and `templates` shows the
command. `service/tests/test_remote.py` runs the tool against the service with IBM and the Keychain
stood in.

## On a long-lived host

* **Environment.** `QISKIT_IBM_TOKEN`, and `QISKIT_IBM_INSTANCE`, set as secrets of the host or
  container, never in files the service serves. Then `QWL_SERVICE_HARDWARE=1` if it is to submit.
* **Persistent volume** for `QWL_HOME`. Run IDs, saved plans (which approval codes refer to) and the
  service's run records live there, so they survive restarts. The collector picks up unfinished runs
  when the service starts again.
* **One process.** Run one worker (`python -m qwl_service`, or
  `uvicorn --factory qwl_service.app:create_app --workers 1`). A second service on the same `QWL_HOME`
  refuses to start.
* **Outbound HTTPS** to `quantum.cloud.ibm.com`, `iam.cloud.ibm.com`,
  `api.global-search-tagging.cloud.ibm.com` and `globalcatalog.cloud.ibm.com`. `GET /health` lists them
  as `ibm_hosts`.
* **The pinned environment**: qwl 0.3.10, qiskit 2.6.3, qiskit-aer 0.18.4, qiskit-ibm-runtime 0.52.1
  (`requirements.txt`). `GET /health` reports `pins_match` and any difference.
* **Keys.** At least one approver key, one per person, and a planner key per application. A client given
  both a planner's and an approver's key can do both steps alone, so approver keys go to people only.
  The service has no TLS of its own: put it behind a proxy that terminates HTTPS, so keys never travel
  in the clear.
* **Disk.** Every simulation leaves a record under `QWL_HOME/.qwl`. Prune them from `QWL_HOME` with
  `qwl runs prune --keep N`.

## As an image, and on Render

`service/Dockerfile` makes one image: QWL from this repository with the versions in `requirements.txt`,
the service, and the workloads it may run, baked in under `/app/workloads` (the service's own, and
`maxcut-vqe`, the MaxCut example of `examples/15-maxcut-vqe.qwl.yaml`, `portfolio-selection`, the example of
`examples/16-portfolio-selection.qwl.yaml`, `amplitude-estimation`, the example of
`examples/17-amplitude-estimation.qwl.yaml`, `quantum-features`, the example of `examples/18-quantum-features.qwl.yaml`
with its data, `trade-settlement`, the example of `examples/19-trade-settlement.qwl.yaml`, and `portfolio-allocation`,
the example of `examples/20-portfolio-allocation.qwl.yaml`, each with its module). It keeps
`QWL_HOME` at `/var/qwl`, listens on `0.0.0.0` at `PORT`, and runs as the unprivileged user `qwl`. It sets
`QWL_SERVICE_REQUIRE_KEYS=1`, so it starts only with a key. Build it from the root of the repository:

```bash
docker build -f service/Dockerfile -t qwl-service .
```

```bash
docker run --rm -p 8000:8000 -e PORT=8000 -e QWL_SERVICE_PLANNER_KEYS=app=SHA256 -v qwl-home:/var/qwl qwl-service
```

`render.yaml`, at the root of the repository, is a Render blueprint for it: one web service from that
Dockerfile, one instance with a persistent disk at `/var/qwl`, `/live` as the health check, and
hardware on (phase 2 of the plan in `HANDOFF.md`). Secrets are set in Render's dashboard, never in the
file. To deploy it:

1. Make a planner key for the web app's server, and an approver key for each person who approves runs:
   `python -m qwl_service new-key app`, `python -m qwl_service new-key NAME`. Each prints a key, to keep,
   and a `NAME=SHA256` entry, for Render.
2. In Render's dashboard, set `QWL_SERVICE_PLANNER_KEYS` and `QWL_SERVICE_APPROVER_KEYS` to the entries,
   and `QISKIT_IBM_TOKEN` and `QISKIT_IBM_INSTANCE` as secrets. **Set the approver key before the
   blueprint turns hardware on**: with hardware on and no approver key, the service refuses to start. Its
   log says at start how many planner and approver keys it has.
3. Make a new Blueprint from this repository (or let it sync from `main`). Once it is live, `GET /health`
   without a key: `ibm_set_up` should be `true`.
4. For a hardware run, follow "A hardware run" above: simulate, ask for a plan with the planner key, read
   it, approve it with the approver key, then submit with the planner key and the plan's `approval_code`.
   `GET /runs/{run_id}` follows it.
5. For hardware runs without a person per call, approve the MaxCut, portfolio-selection, amplitude-estimation,
   quantum-features, trade-settlement or portfolio-allocation template in the Shell tab, as "Under a template" says. The web app then submits with `"template"` and the planner key.

The blueprint was written without Render's current documentation at hand: check the plan (`standard`,
2 GB), the region (`virginia`) and the disk's size against Render's own pages before deploying. A
service with a disk runs as one instance, and a deploy stops it before starting the new one. A
simulation running at that moment ends as `interrupted`. A hardware run in a session (`maxcut-vqe` is
one) loses its script, and so its session: the jobs already sent finish at IBM, and a person continues
the run with `qwl collect RUN_ID --resume --home /var/qwl` from Render's shell. Avoid deploying while
one runs.

## Prototype limits

* Each request starts `qwl` (about 1.5 s; a simulation takes two calls, about 2 to 3 s).
* Simulations run one at a time, queued or not.
* Nothing prunes the records of simulations under `QWL_HOME` yet, and there is no rate limit beyond the
  queue's: a web app's server, holding the key, is the only caller meant.
