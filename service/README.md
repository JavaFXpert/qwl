# QWL service (prototype)

A small HTTP service that runs registered QWL workloads on request. Simulations run at once. A run on an
IBM quantum computer needs a plan that a named person approved, and each approval allows one run.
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
| `QWL_SERVICE_QWL` | this Python, `-m qwl.cli` | The `qwl` command to run |
| `QWL_SERVICE_HOST`, `QWL_SERVICE_PORT` | `127.0.0.1`, `8000` | Where `python -m qwl_service` listens |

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
every endpoint but `/health` needs one (`401` without).

## API

| Endpoint | What it does |
|---|---|
| `GET /health` | `qwl status`: whether it can simulate, whether an IBM account is set up (described in words, never shown), installed versions against the pins |
| `GET /workloads` | The registered workloads, with their inputs |
| `POST /workloads/{name}/validate` | `{"inputs": {...}}` → `qwl validate --json` |
| `POST /workloads/{name}/simulate` | `{"inputs": {...}, "simulator": "ideal" \| "aer" \| "FakeManilaV2", "seed": N}` → outputs, and each expectation's result |
| `POST /workloads/{name}/plan` | `{"inputs": {...}, "backend": "ibm_chicago"}` → the plan, with its `approval_code`, where its approval stands, and `queue_advice` when the machine has jobs waiting *(hardware)* |
| `GET /plans`, `GET /plans/{code}` | The plans and their approvals; one plan in full, for the approver to review *(hardware)* |
| `POST /plans/{code}/approve` | Approve a plan, for one run: approvers only *(hardware)* |
| `POST /workloads/{name}/runs` | `{"inputs": {...}, "backend": "...", "approval_code": "..."}` → `202`, `{"run_id", "status": "waiting", "jobs": [...]}`, for an approved plan *(hardware)* |
| `GET /runs` | The hardware runs this service submitted |
| `GET /runs/{run_id}` | Status, IBM job IDs, and the outputs and expectation results once finished |
| `GET /backends` | The machines the account can use, least busy first *(hardware)* |

Request bodies accept only the fields above. A workload, YAML or code in a request is refused (`422`).
The service runs only the files in `QWL_SERVICE_WORKLOADS`. It finds a workload by listing that
directory, never by turning a request into a path, and it does not serve a link that points outside.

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
person can, with `qwl collect RUN_ID --resume --home $QWL_HOME`.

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
* **The pinned environment**: qwl 0.3.0, qiskit 2.6.3, qiskit-aer 0.18.4, qiskit-ibm-runtime 0.52.1
  (`requirements.txt`). `GET /health` reports `pins_match` and any difference.
* **Keys.** At least one approver key, one per person, and a planner key per application. A client given
  both a planner's and an approver's key can do both steps alone, so approver keys go to people only.
  The service has no TLS of its own: put it behind a proxy that terminates HTTPS, so keys never travel
  in the clear.
* **Disk.** Every simulation leaves a record under `QWL_HOME/.qwl`. Prune them from `QWL_HOME` with
  `qwl runs --keep N`.

## Prototype limits

* Each request starts `qwl` (about 1.5 s; a simulation takes two calls, about 2 to 3 s).
* Simulations run one at a time.
