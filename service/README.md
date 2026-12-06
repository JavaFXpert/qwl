# QWL service (prototype)

A small HTTP service that runs registered QWL workloads on request. Simulations run at once. A run on an
IBM quantum computer needs the approval code of a plan that a person reviewed, and the service never
blocks a request on IBM's queue. It submits the run, answers with a `run_id`, and a background collector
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

Tests (about 15 s; ideal and fake-backend simulators only, nothing reaches IBM):

```bash
cd service && python -m pytest -q
```

Run them with the virtual environment active: workloads that start `python` find it on `PATH`.

## Configuration

All settings are environment variables. None of them is a secret.

| Variable | Default | Meaning |
|---|---|---|
| `QWL_SERVICE_WORKLOADS` | `./workloads` | The directory of registered workloads: each `NAME.qwl.yaml` in it, with the Python modules its `compute` steps name beside it |
| `QWL_HOME` | `~/.qwl/service` | Where QWL keeps run records, saved plans and simulations. Put it on persistent storage |
| `QWL_SERVICE_HARDWARE` | off | `1` allows plans, `/backends`, submissions and collection. Off: none of these contacts IBM |
| `QWL_SERVICE_COLLECT_INTERVAL` | `25` | Seconds between two passes of the collector |
| `QWL_SERVICE_SETTLE` | `30` | Seconds `qwl submit` and `qwl collect` wait for the step they start; a step still running after that is reported as `running` and collected later |
| `QWL_SERVICE_SIMULATE_TIMEOUT` | `300` | Seconds a simulation may take |
| `QWL_SERVICE_QWL` | this Python, `-m qwl.cli` | The `qwl` command to run |
| `QWL_SERVICE_HOST`, `QWL_SERVICE_PORT` | `127.0.0.1`, `8000` | Where `python -m qwl_service` listens |

The IBM account comes from `QISKIT_IBM_TOKEN` and `QISKIT_IBM_INSTANCE` in the service's environment.
Nothing else reads it: requests cannot carry credentials, and simulations run without the variables.
Any text that comes back from `qwl` is scrubbed of their values before the service keeps, logs or
returns it.

## API

| Endpoint | What it does |
|---|---|
| `GET /health` | `qwl status`: whether it can simulate, whether an IBM account is set up (described in words, never shown), installed versions against the pins |
| `GET /workloads` | The registered workloads, with their inputs |
| `POST /workloads/{name}/validate` | `{"inputs": {...}}` → `qwl validate --json` |
| `POST /workloads/{name}/simulate` | `{"inputs": {...}, "simulator": "ideal" \| "aer" \| "FakeManilaV2", "seed": N}` → outputs, and each expectation's result |
| `POST /workloads/{name}/plan` | `{"inputs": {...}, "backend": "ibm_chicago"}` → the plan, with its `approval_code` *(hardware)* |
| `POST /workloads/{name}/runs` | `{"inputs": {...}, "backend": "...", "approval_code": "..."}` → `202`, `{"run_id", "status": "waiting", "jobs": [...]}` *(hardware)* |
| `GET /runs` | The hardware runs this service submitted |
| `GET /runs/{run_id}` | Status, IBM job IDs, and the outputs and expectation results once finished |
| `GET /backends` | The machines the account can use, least busy first *(hardware)* |

Request bodies accept only the fields above. A workload, YAML or code in a request is refused (`422`).
The service runs only the files in `QWL_SERVICE_WORKLOADS`. It finds a workload by listing that
directory, never by turning a request into a path, and it does not serve a link that points outside.

### A hardware run

1. `POST /workloads/bell-demo-direct/simulate`: a plan reports whether the latest simulation of the
   same document and inputs met the workload's `expect:` section. QWL gives no code after a failed one.
2. `POST /workloads/bell-demo-direct/plan` with the backend and inputs. A person reads the plan (`plan`
   is its text) and decides.
3. Only after they approve: `POST /workloads/bell-demo-direct/runs` with the same inputs, the same
   backend and the plan's `approval_code`.

The service never makes or guesses a code. A run without one is refused before anything else happens.
Right before submitting, the service lists the backends again and refuses a machine the account cannot
use, or one that is not operational. QWL then checks the code against the plan it saved under
`QWL_HOME/plans`. It refuses a code that does not cover exactly this document, these inputs, this
backend and the circuits as built. `least_busy` is not accepted as a backend, because a plan approves one
machine.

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
* **Access control in front of it.** The service has no authentication of its own. Anyone who can reach
  it can ask for a plan, and the plan carries the code that submits it. Keep it on a private network or
  behind an authenticating proxy, especially with hardware on.
* **Disk.** Every simulation leaves a record under `QWL_HOME/.qwl`. Prune them from `QWL_HOME` with
  `qwl runs --keep N`.

## Prototype limits

* Each request starts `qwl` (about 1.5 s; a simulation takes two calls, about 2 to 3 s).
* Simulations run one at a time.
