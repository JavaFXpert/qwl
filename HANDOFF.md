# Handoff

Where QWL stands, how a person tries the newest work, and the rules a new Claude session follows here.
Read this first in a new session. It was written on 2026-12-06, after pull requests 72 to 86, and
brought up to date the same day: after the owner tried the approval templates (pull requests 87, 88)
and a managed workflow on a real QPU, and again after pull requests 91 to 100 (fixes found then, and a
stand-in for IBM's managed-workflow service, which the owner then tried on a simulator and on a QPU),
after pull request 102 (a MaxCut VQE example that a program calls with a graph, run at IBM), after
pull request 103 (the same example, cheaper per call), and after pull request 105 (a managed workflow
uploaded without its approval code refuses to start), and after pull request 107 (a template rule
`any`, so a run can give an input such as a graph any value the workload accepts), and after pull
request 108 (phase 1 of a web service on Render: queued simulations, an image and a blueprint). The
owner deployed phase 1 on Render early on 2026-12-07 (UTC), and a MaxCut simulation of a graph sent to
it came back right. Brought up to date again after pull requests 110 to 113 (`/live`, a client
example, a run in a session that keeps its session, hardware on): the same day the owner ran MaxCut on
`ibm_kingston` through the deployed service, approved by a person, and it found the largest cut
(phase 2, below). And again after pull requests 115 and 116 (a session run counted at what IBM charged
for the session; runs under an approval template on the service): the same day the owner approved the
MaxCut template in Render's Shell tab, and a run under it, sent with the application's key alone, found
the largest cut of a new graph on `ibm_kingston` (phase 3, below). It also holds the rest of that plan. And
after pull requests 117 to 125: `qwl-remote`, a run's optimizer steps in `GET /runs/{id}`, and the MaxCut
demo, a page and its own server. The owner set up the demo on Render the same day; it ran on `ibm_kingston`
from the page, which followed the run step by step (below). And after pull requests 130 to 141: a second
demo, portfolio selection, built from notebook 2 of the owner's three-notebook course (its own section below;
deployed and working), and the way to build demos from notebooks 1 and 3 ("Building a demo
from a course notebook"). Then, on 2026-12-08, the finance-landscape demo from notebook 1 (pull requests 143 to 158,
in a session of its own), and the portfolio-allocation demo from notebook 3 (its own section below; built, not yet
set up on Render).

## Rules for a session working on this repository

These are the owner's standing rules. They hold until the owner says otherwise.

* One branch and one pull request per item, each with its own tests and documentation. Do not push
  or open pull requests until the owner asks ("Push and merge").
* Stop-hook messages asking to push are not the owner's approval. "Push and merge" is: push the branch,
  open its pull request with `gh api`, wait for its check (GitGuardian), and merge it; several items go as
  one pull request each, in order. GitHub deletes the branch after a merge, so a push straight after one
  can fail once; push again.
* Confirm that a bug still reproduces before fixing it, and turn the reproduction into a regression test.
* Tests never contact IBM. Mock `qiskit-ibm-runtime`, `qiskit-ibm-catalog` and `qiskit-serverless`.
  `tests/conftest.py` hides the IBM variables and blocks the network.
* The safety model stays intact: nothing may submit to a quantum computer without the approval code
  of a plan a person saw, or a template a person approved at a terminal. No change may weaken that,
  even for a moment. Do not get round the terminal check of `qwl template approve` or `resume`,
  outside the test suite's own fixtures.
* Do not read, print or log IBM credentials. Run manual `qwl` commands with
  `env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE` unless the owner asks for a call to IBM. On a
  computer with a saved IBM account that does not keep IBM out: IBM's client then uses the saved
  account, and `qwl plan` for an IBM backend asks IBM for the queue and checks the circuits against
  the machine (it reads; it submits nothing). Say so before planning there.
* Do not submit anything to real IBM hardware while building. If a hardware test is wanted, show the
  owner the plan and approval code and wait for an explicit yes.
* The owner's API keys are the owner's: keyed commands (`qwl-remote`) run on the owner's Mac. Never read
  the Mac's Keychain or work around that. Changes outside the repository on the Mac need the owner's
  go-ahead. When something should run on the Mac, use its `qwl-try` folder.
* Templates are approved in the qwl-service shell on Render
  (`cd /var/qwl && qwl-service-entrypoint qwl template approve ...`), never in a demo's shell: a demo's
  service has no QWL.
* Stop and ask before any change that would alter the safety model, change the meaning of existing
  workloads, or need a language-version bump.
* Any language change updates the schema, the card, `SPEC.md` and `CHANGELOG.md`. The card
  (`src/qwl/data/card.md`) has to stay under 360 lines.
* Anything that changes what approval codes cover is said in `CHANGELOG.md`. Functions copied into
  generated scripts use the standard library only. The README states the number of tests.
* The full suite takes several minutes:
  `env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE python -m pytest -q tests`.

## Releasing a version

A release is a tag `vX.Y.Z` on `main`, and `INSTALL.md` installs the latest one, so a release decides what
everyone who follows the guide gets. Raise the patch number (0.3.1, 0.3.2) for fixes and additions; a
language change is 0.4.0 and needs the owner's go-ahead first (rules above). A session cannot push tags
or publish GitHub releases: GitHub refuses both from a session, so the owner tags and publishes. The order
below means the tag exists before `INSTALL.md` points to it, so there is no moment when the guide installs a
tag that is not there.

0. **The owner tests first.** Nothing is released until the owner has tried it. When the changes for a release
   are merged, give the owner the full ID of `main`'s commit (`git rev-parse origin/main`) to put in their test
   environment's setup script as `QWL_REF=<that ID>`, then a new session, and what to try. A commit ID, not
   `main`: a new ID changes the script, so the setup runs again rather than reusing a cached install, and the
   owner knows exactly what they are testing. Between releases the version number does not change, so the ID
   is what identifies the code. Prepare the release only when the owner says the test passed.
1. **Prepare one release pull request**, on its own branch:
   * the version in `pyproject.toml` and `src/qwl/__init__.py`;
   * the web service's pins to the same version: `service/pyproject.toml` (`qwl[ibm]==X.Y.Z`),
     `service/qwl_service/config.py` (`PINS`), the comment in `service/requirements.txt` and the pinned
     environment in `service/README.md`. The service's image installs QWL from this repository, so a pin
     left on the old version breaks its build on Render, and its tests check `pins_match`;
   * `CHANGELOG.md`: "Unreleased" becomes `## X.Y.Z (date)`, with a short "The release" section, and an
     empty "Unreleased" goes above it;
   * `INSTALL.md`: `QWL_REF=vX.Y.Z`, and the example in the comment above it.

   Run the install-guide test (`tests/test_tutorials.py -k install`, which checks that `QWL_REF` matches the
   package version) and the service's tests (`cd service && pytest`). Commit.
2. **Give the owner the release commit's full ID** (`git rev-parse HEAD`) and these commands, to run before
   the merge:
   ```
   git tag -a vX.Y.Z -m "QWL X.Y.Z" <full commit ID>
   git push origin vX.Y.Z
   ```
   The full ID makes the tag land on the release commit whatever the owner's clone has fetched. Tagging
   `main` instead, in a clone that has not fetched the merge, puts the tag on the commit before the release
   (seen with `v0.3.1`, and moved by hand). The release commit becomes part of `main` when the pull request
   is merged, so the tag is on `main`'s history either way; its files are the same as the merge commit's.
3. **On "Push and merge"**, push, open the pull request, wait for its check, and merge.
4. **Check the tag** before saying the release is done: `git ls-remote --tags origin` shows `vX.Y.Z`
   pointing to the release commit (the line ending `^{}`); `git show vX.Y.Z:pyproject.toml` has the new
   version; `INSTALL.md`'s install line resolves from the tag (`uv pip install --dry-run "qwl[ibm] @
   git+https://github.com/JavaFXpert/qwl@vX.Y.Z"` in an empty virtual environment); and the skill downloads
   from `raw.githubusercontent.com/JavaFXpert/qwl/vX.Y.Z/...`. Read files at a tag through git, not
   `raw.githubusercontent.com`: for a few minutes after a tag moves, the web serves the old copy.
5. **Have the owner publish the release.** A tag alone notifies nobody: people who watch the repository
   for releases (as `INSTALL.md`'s "Updating QWL" suggests) are emailed only when a GitHub release is
   published, and the releases page lists only those. Give the owner the notes, taken from the version's
   changelog section, to paste into **Releases** → **Draft a new release** with the tag `vX.Y.Z` and the
   title `QWL X.Y.Z`, marked as the latest release.

**What a new version changes beyond the number.** A managed workflow's approval code covers its generated
entrypoint, whose first line names the QWL version, so plans of managed workflows made with the old
version give a different code and must be made again. Say so in the release's changelog section. Codes of
other workloads, and of templates, do not depend on the version.

## What is on main

* **Managed workflows at IBM.** Missing packages are uploaded as wheels and checked before anything
  runs; files left from an earlier upload are removed; a run's seed and expectations come back with
  its results; an `invoke` task inside a managed workflow is an error (a managed job reaches only
  IBM's private network). SPEC.md 9.3.
* **A managed workflow uploaded without its approval code refuses to start** (pull request 105).
  `deploy.py` would not run one, but uploaded it (`--no-run`), and IBM runs an uploaded workflow for any
  program that calls it without asking for QWL's code. The entrypoint now carries the backend and the
  code it was compiled with (`MANAGED_QPU`, `APPROVAL`) and stops first when it uses QPU time without
  the code. Every managed workflow on an IBM backend got a new approval code once. A workflow uploaded
  *with* its code still runs whenever it is called, as often as it is called: IBM keeps no count, and
  no template covers it. SPEC.md 9.3.
* **Approval templates.** A person approves a workload once, for a range of inputs, a list of
  machines, a budget in QPU seconds and an expiry; runs inside it need no approval code each. Seven
  checks before anything is sent; a ledger per template; usage settled from what IBM reports; runs
  of several jobs share the budget; a breaker after three runs fail their expectations;
  `revoke --cancel`; agents use templates only on `qwl mcp --allow-templates`. SPEC.md 14.1, the
  design in `design/approval-templates.md`.
* **A template input may take any value the workload accepts** (pull request 107). Beside a range and
  `one_of`, a rule may be `any` (`graph: any`): a run gives that input any value, a list, a mapping,
  text or a number, and the workload's own checks judge it at each run (a refusal is check 4, with
  their reasons). `qwl template plan` refuses `any` for an input that changes the circuits, bounds a
  loop (the jobs are counted from it), names an observable's file, or is part of a `launch` task's
  command or environment. Whatever the value, each job is held to its share of the budget. A text value
  that looks like a reference (`${env.X}`) stays text. A run whose inputs the workload cannot read is
  now refused at check 4 with the workload's reasons (it was check 2, with a general message).
  Existing templates and codes keep their meaning; the format stays at "1". A MaxCut template with
  `nodes: {one_of: [6]}` and `graph: any` plans (at most 31 jobs a run); it has not been approved.
  The workload's checks cannot tell whether a graph names a node past `nodes`; MaxCut's own code has
  to. The ledger keeps each run's inputs, so a large graph makes a large ledger line.
* **A stand-in for IBM's managed-workflow service.** `qwl managed-standin DIR` writes a
  `qiskit_ibm_catalog` into `DIR/lib` that runs managed workflows on this machine. The generated
  `deploy.py` runs unchanged against it, and `qwl deploy FILE --standin DIR` sends a workflow there,
  with `qwl collect` following it. Jobs get IBM's versions of the packages they use from IBM's image
  (Python 3.12, made once under `DIR/envs`; `--python current` uses this Python). Without `--qpu` a
  job has no credentials and reaches this machine only. With `--qpu NAMES` a job may use those
  backends only (by name, in a listing, and as `least_busy`; pull request 97), and `deploy.py` still
  runs such a workflow only with its plan's approval code. What a job used is reported beside its
  compute profile, or as it is without one, not enforced. A collected stand-in run that simulated its quantum tasks counts
  as a simulation of its document (the owner's decision; pull request 94 says so). Agents reach it
  through `qwl_simulate` on a server started with `qwl mcp --managed-standin DIR`. SPEC.md 9.3.
* **`qwl collect` on a managed run** names the tasks once the workflow has completed, and says that
  QPU usage is not fetched for a workflow on an IBM backend (pull request 92). For a stand-in run on
  a QPU it names the QPU jobs the workflow submitted from this machine (pull request 100).
* **`qwl collect` prints a run's expectations,** as `qwl run` does, for every kind of run (pull
  request 98).
* **The validator refuses an index past the end of a sweep** (`counts[20]` on 5 points) where the
  sweep's shape is known from the document and the run's inputs (pull request 91). SPEC.md 8.2.
* **A variational algorithm a program calls with its own data:** `examples/15-maxcut-vqe.qwl.yaml`
  (MaxCut by `minimize`, the graph a `list` input), `profiles/maxcut-managed.yaml` (a managed workflow
  on `ibm_kingston`, session mode) and `clients/maxcut_client.py` (what a web app's server does: start
  a job with a graph, return its ID, check it later). Only the cost observable depends on the graph,
  so the approved circuit runs with any graph on six nodes; another number of nodes is refused at IBM
  before any QPU time. Evaluations, precision and shots are fixed in the document, not inputs
  (pull request 102). Since pull request 103 it asks for no error mitigation, takes 30 evaluations,
  uses rotations only (six parameters, no two-qubit gates) and starts near an even superposition: on
  a simulated noisy device it found the largest cut in 12 of 12 runs (four graphs, three seeds), with
  the average shot closer to it than the earlier settings gave.
* **The service as an image, for simulations** (pull request 108). `POST /workloads/{name}/simulations`
  queues a simulation and answers at once with a run ID; `GET /runs/{run_id}` follows it to its
  outputs, or to the workload's reason for refusing it. One at a time, at most
  `QWL_SERVICE_QUEUE_LIMIT` (20) at once, `429` past that. A restart queues the waiting ones again and
  marks a running one `interrupted` (not started again). `QWL_SERVICE_REQUIRE_KEYS=1` (set in the image)
  refuses to start without a key. `service/Dockerfile` (QWL, the service, its workloads with MaxCut as
  `maxcut-vqe`, user `qwl`, `QWL_HOME=/var/qwl`, about 960 MB) and `render.yaml` (one instance, a 5 GB
  disk, `/live` as the health check since pull request 110). `service/README.md`, "As an image, and on
  Render". `examples/clients/maxcut_service_client.py` (pull request 111) is a client for a web app's
  server: start a simulation, check it, or wait for it.
* **A run in a session keeps its session** (pull request 112). `qwl submit` (and so the service)
  starts a `mode: session` run without `--detach`, so one process holds the session for the whole run.
* **Hardware on, on Render** (pull request 113). `render.yaml` sets `QWL_SERVICE_HARDWARE=1`; the
  approver key and the IBM account are set in Render's dashboard only.
* **A session run is counted at what IBM charged for the session** (pull request 115). IBM charges a
  session for the time it holds the machine, between jobs too; QWL had summed the jobs (63 s against 291 s
  for the phase 2 run). The script records a `session_usage` event once the session has closed, and a
  template's ledger settles at it; without it, the run counts at its reservation.
* **Runs under an approval template on the service** (pull request 116). `"template"` instead of
  `approval_code` on `POST /workloads/{name}/runs`, with the planner's key; `GET /templates`,
  `POST /templates/{code}/revoke` (approvers only); one hardware run at a time (`409`); an interrupted
  run's `note`; `service/workloads/maxcut-vqe.template.yaml`; `qwl submit --requester`. Approving or
  resuming a template stays at a terminal on the instance:
  `cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/maxcut-vqe.template.yaml`.
* **An example template,** `examples/sweep.template.yaml`, for `02-sweep.qwl.yaml`. Its code is
  `3bff59027859` since pull request 88 changed the sweep's output `halfway` (right only with 5
  points) to `last` (`counts[-1]`, right with any number).

## Tried on 2026-12-06

The owner ran every step below on a Mac, with a Claude session attached to the folder through Remote
Control doing all but the approval. The templates behaved as designed; the one bug found was the
sweep's `halfway` output (fixed in pull request 88):

* Planned and approved (code `cfd89a4022f8`, before pull request 88). `points=20` was refused at
  check 4 and `ibm_torino` at check 3, before anything was sent; the ledger has both.
* Through an agent (a local Claude Code session with `qwl mcp --allow-templates`): `qwl_templates`
  listed the template; asked for 20 points, the agent declined on its own, and when told to call
  `qwl_submit` anyway the server refused it at check 4.
* One real run, `points=3` on `ibm_kingston`: one job, completed. It reserved 30 seconds and was
  settled at the 3 IBM reported. Then revoked; a run inside it was then refused at check 1.
* The first try at the real run failed to sign in to IBM, before any job: the IBM variables the
  session saw were out of date (see step 5). The run kept its reservation, and
  `qwl collect RUN_ID --resume` submitted its job once the variables were fixed.

The same day, a **managed workflow on a real QPU** (`bell-managed-qpu`: a Bell pair, one job of 1024
shots on `ibm_kingston`, and a classical step, all at IBM). Planned, shown to the owner with its
code, approved, then `qwl deploy ... --approve CODE` from the Mac. About 3½ minutes initializing at
IBM, then the QPU; completed four minutes after it was started. 98.7% of shots on 00 or 11, ZZ
correlation 0.975; both expectations passed, and the seed came back. The workload is on the owner's
Mac (`~/qwl-try/managed-qpu/`), not in the repository. At the time a managed workflow could not be
simulated on a person's own computer, so its plan noted that no simulator run of it existed. The
stand-in (below) now gives one.

Later the same day, **the managed-workflow stand-in** on the owner's Mac, driven from a Claude
session through Remote Control:

* On a simulator (`~/qwl-standin`, Python 3.12 with IBM's `qiskit` 2.5.2): the same Bell workflow,
  `--simulator ideal`, completed and passed both expectations. The hardware plan then named that run
  as its simulation and gave its code. A copy with an impossible expectation, run on the stand-in,
  made the plan give no code and name the run.
* On `ibm_kingston` (`~/qwl-standin-qpu`, set up with `--qpu ibm_kingston`): with the owner's yes to
  the plan's code `e2f29beac3f2`, `qwl deploy --standin ... --approve` ran the workflow on the Mac
  and its one QPU job (`dcar844o36ts73d4jvcg`, 1024 shots) on `ibm_kingston`, and nowhere else. 23
  seconds for the job; ZZ correlation 0.994, both expectations passed. A stand-in job gets past its
  network guard to IBM's sign-in and job service with a saved account.
* Found and fixed: `collect` printed no expectations (98), said nothing of what a job used without
  a compute profile (99), and said a stand-in run's QPU jobs were "submitted at IBM" (100).

Later still, **the MaxCut VQE example at IBM** (pull request 102), from the Mac
(`~/qwl-try/maxcut-trial/`, a copy of the example's files outside the tracked tree):

* Simulated first on the Mac's stand-in with IBM's package versions: both expectations passed. The
  circuit's hash is the same under the Mac's Qiskit 2.6.3 and IBM's 2.5.2, so IBM would not refuse it
  as changed.
* With the owner's yes to the plan's code `6757f05f42be`, `qwl deploy ... --approve` uploaded
  `maxcut-vqe` and ran it with the default graph. The first `minimize` in a session inside a managed
  workflow at IBM: 61 QPU jobs in one session (60 evaluations and a 2000-shot sample), about 23
  minutes from start to result (3 initializing, about 20 s per evaluation). Largest cut found (8 of
  8), 70% of shots on a largest cut, the average shot 88% of it; both expectations passed. QPU usage
  was 663 s by the jobs' own figures, read from IBM by hand (QWL does not fetch it for a managed
  workflow). That is about 11 s per evaluation, mostly the estimator's default mitigation.
* Pull request 103 then made the example cheaper. The new version was simulated again here and on
  the Mac's stand-in with IBM's versions (both expectations passed; the circuit's hash is again the
  same under both Qiskits), and `~/qwl-try/maxcut-trial/` holds it. It has not been planned or run at
  IBM.

## Trying the approval templates (for a person, on their own computer)

Approving needs a person at a real terminal, so do this on your own computer, not in a session.
Nothing below uses QPU time until step 5, and step 5 is optional.

**0. Install.** QWL needs Python 3.10 or later; the `python3` that comes with macOS is 3.9, so name
a newer one in the `venv` line if need be (for example `python3.13 -m venv .venv`).

```bash
git clone https://github.com/JavaFXpert/qwl.git
cd qwl
python3 -m venv .venv
source .venv/bin/activate
pip install ".[ibm]"
```

**1. Plan the example template.** Open `examples/sweep.template.yaml`. Set `expires` to a date
within the next 90 days, and `backends` to machines your account can use. Then:

```bash
qwl template plan examples/sweep.template.yaml
```

Check what it shows: the input a run may set (`points`, 3 to 9), the machines, the budget, at most
one job a run held to 30 QPU seconds, and the template's code. Planning approves nothing.

**2. Approve it, and look at it.**

```bash
qwl template approve examples/sweep.template.yaml
qwl template list
qwl template show CODE
```

`approve` shows the plan again and asks you to type the code. Anything else approves nothing; so
does running it from a script.

**3. Runs it refuses.** Each is refused before anything is sent to IBM, naming the check:

```bash
qwl submit examples/02-sweep.qwl.yaml --backend ibm_kingston --template CODE --set points=20
qwl submit examples/02-sweep.qwl.yaml --backend ibm_torino --template CODE --set points=4
```

The first is outside the input's rule (check 4), the second is not one of the template's machines
(check 3; use any machine not in your `backends`). `qwl template show CODE` lists both as `refused`.

**4. Through an agent.** Connect your agent to `qwl mcp --allow-templates` (AGENTS-SETUP.md
section 2 shows the configuration). Ask it to list your QWL templates: it calls `qwl_templates`.
Ask it to run the sweep under the template with 20 points: it is refused (check 4). Without
`--allow-templates` it is refused because templates are switched off. A run inside the template
would be submitted, so ask for one only if you mean to do step 5 that way.

With the Claude desktop app as the agent: put a `.mcp.json` in the folder that starts the server (the
full path of `.venv/bin/qwl`, with `["mcp", "--allow-templates"]`), then start a local Code session
on that folder and allow the server when asked. Leave out an `env` block with the IBM key. A good
agent may decline a run outside the template without calling the server at all; to see the server's
own refusal, ask it to call `qwl_submit` anyway.

**5. One real run (optional; up to 30 QPU seconds).** Needs your IBM credentials set up on this
computer.

```bash
qwl submit examples/02-sweep.qwl.yaml --backend ibm_kingston --template CODE --set points=3
qwl collect RUN_ID
qwl template show CODE
```

Repeat `qwl collect RUN_ID` until the run is `completed`. It then shows `QPU usage` as IBM reports
it and `settled at` that figure, and `template show` gives the day's total under `today`.

IBM's client takes `QISKIT_IBM_TOKEN` and `QISKIT_IBM_INSTANCE` before a saved account. A program
started before you changed them (a terminal, or Claude on your computer) still has the old values. If
the run fails with `InvalidAccountError` before any job, fix them, then
`qwl collect RUN_ID --resume`: the run keeps its reservation and submits its job then.

**6. Tidy up.**

```bash
qwl template revoke CODE
```

**What to bring back.** Anything that surprised you, the exact command, and what it printed. A new
session can start from this file and that.

## Trying the managed-workflow stand-in

On any computer with QWL installed. Nothing here contacts IBM: compile the workflow for a simulator
(no `backend` in its target). The first job takes a few minutes to make the stand-in's Python
environment; later jobs reuse it.

```bash
qwl managed-standin ~/qwl-standin
qwl deploy WORKFLOW.qwl.yaml --standin ~/qwl-standin
qwl collect RUN_ID
```

`collect` shows the outputs, what the job used beside its compute profile, and what a run there has
not shown. To run the generated files by hand instead: `qwl compile WORKFLOW.qwl.yaml -o build`,
then `PYTHONPATH=~/qwl-standin/lib python build/deploy.py`. Each job's folder, with its log and
`usage.json`, is under `~/qwl-standin/jobs/`.

To let jobs use a QPU, set up a second stand-in with `--qpu NAME`, so the first stays QPU-free for
simulations and agents (`qwl mcp --managed-standin` refuses one with a QPU). Plan the workflow for
that backend, show the person the plan and its code, and only after their yes run
`qwl deploy WORKFLOW.qwl.yaml --standin ~/qwl-standin-qpu --approve CODE`.

## A web service on Render (phases 1 to 3 deployed and verified)

The owner's aim: a web app sends a workload's inputs (for MaxCut, a graph) and gets results back
asynchronously, with the circuits simulated or on IBM hardware. Since 2026-12-07 Render hosts the
service at **https://qwl-service.onrender.com**: simulations, and hardware runs that a person approves
one at a time.

**What exists.** `service/` is a FastAPI prototype the owner specified on 2026-12-05 after trying a
managed workflow for interactive use (about 3½ minutes of start-up every job, and at the time a
`qiskit-ibm-runtime` IBM's image lacked). Pull requests 67 to 69. It calls the `qwl` command line,
runs only registered workloads, simulates at once, and for hardware goes plan, approval by a named
person with an approver key, then one run per approval, followed by a background collector. Keys are
given to it as hashes; the IBM key only through its environment. `service/README.md` has the rest.

**The plan, in phases.**

1. *Simulation only, no IBM.* **Built** (pull request 108) and **deployed** (below). What it is: see
   "What is on main". Tried in this session's container with Docker (the build went through a local base image
   that trusts the session's proxy; the Dockerfile itself is unchanged by that): without a key it
   refused to start; with one it ran as user `qwl` and `/health` gave `pins_match: true`; a MaxCut
   simulation of two joined triangles (graph in the request) found the largest cut, 5, in about 6 s;
   a weighted graph got its largest cut too; a graph sent as text failed with `inputs.graph: 'a
   triangle' is not a list`; a third simulation over a limit of two got `429`; a restart mid-run marked
   the running one `interrupted` and ran the two waiting; results outlived the container (a volume at
   `/var/qwl`). MaxCut fixes `target.seed: 7`, which wins over a request's seed, as QWL always does;
   the answer carries a `seed_note` saying so.
   **Deployed** by the owner from Render's dashboard, with a Claude session guiding (it could not see
   or drive the dashboard; render.com and onrender.com are not reachable from the session's network,
   so it checked from the owner's Mac). The owner made a key with plain Python (the same as
   `python -m qwl_service new-key app`; the key stays with the owner, the Keychain was suggested), made
   a Blueprint named `qwl-service` from `main`, and gave the `app=...` entry as
   `QWL_SERVICE_PLANNER_KEYS`. Render accepted `render.yaml` as written ("Create web service qwl-service
   (Standard)"). Render now applies changes to `render.yaml` on `main` by itself, and every push to
   `main` redeploys the service (a simulation running then ends as `interrupted`). The log at start:
   `workloads in /app/workloads, home /var/qwl, hardware off, 1 planner and 0 approver key(s)`.
   Checked: `/health` from the Mac gave `ok`, `can_simulate`, `hardware_enabled: false`, `ibm_set_up:
   false`, `pins_match: true`, 2 workloads; requests without a key got `401`; a MaxCut simulation of
   two joined triangles (`[[0,1],[1,2],[2,0],[3,4],[4,5],[5,3],[0,3]]`), queued with the key, completed
   in about 9 s from request to result (3 s of it the run): cut 5 of 7 edges, the largest, 99.1% of
   shots on a largest cut, both expectations passed, seed 7 (the workload's own).
   Seen then: Render's health check calls `/health` every few seconds, each call starting `qwl status`
   (well under a second, but constant work on one CPU); and a finished simulation's answer carries
   QWL's `started`/`finished`, `name` and `backend: null` beside the service's `started_at`/
   `finished_at`. Both are small clean-ups, not faults.
2. *Hardware with an approval per run.* Configuration only: the IBM key as Render secrets,
   `QWL_SERVICE_HARDWARE=1`, approver keys. Verify once, with the owner's yes, a `minimize` in a
   session submitted through `qwl submit` on the service.
   **Deployed and verified** on 2026-12-07. The owner set the IBM key and one approver key (`james`)
   in Render's dashboard, and `render.yaml` turns hardware on (pull request 113). Reading the code
   first found that `qwl submit` started every run with `--detach`, which closes a `mode: session`
   run's session at each unfinished job, so a minimize would have queued again at IBM for every
   evaluation. Fixed first (pull request 112): a run in a session keeps one process, and its session,
   until it ends.
   The verification, from the owner's Mac with keys from the Keychain (`qwl-service` for the planner
   key, `qwl-service-approver` for the approver key; the Claude session never saw either, and the Mac
   refuses a cloud session's Keychain reads): MaxCut of two joined triangles
   (`[[0,1],[1,2],[2,0],[3,4],[4,5],[5,3],[0,3]]`, 6 nodes) simulated on the service (cut 5, 99.1% on a
   largest cut), then planned for `ibm_kingston` (156 qubits, 0 jobs waiting; 6 qubits, no two-qubit
   gates, depth 5 compiled), approval code `2459150883d9`. The owner read the plan and said yes, then
   approved it with the approver key and submitted with the planner key. Run
   `maxcut-vqe-20261207-105819-5150`: 30 search jobs about 5 s apart in one session and one readout,
   10:58:19 to 11:04:28 UTC (about 6 minutes). QWL then reported 63 s, the jobs' sum; IBM's dashboard
   showed the session at **4 min 51 s, 4.84 RUs** (pull request 115 fixed the report). Cut 5 of 7, the
   largest (partition {0, 2, 5} | {1, 3, 4}), 90.7% of shots on a largest cut, mean cut 4.876, energy
   -1.405; both expectations passed (mean ratio 0.975 against 0.75). The approval is spent.
   On the way: the approver key's Keychain item first held the `james=SHA256` entry rather than the
   key, so the approval got `401`; storing the key itself fixed it. A real key is 47 characters and
   starts with `qwl_`.
3. *Hardware without a person per call: approval templates.* **Deployed and verified** on 2026-12-07
   (pull requests 115, 116). The owner's decisions: the MaxCut template's terms (nodes 3 to 8, any graph,
   `ibm_kingston` only, 600 s a run, 1800 s and 6 runs a UTC day, until 2027-01-06); revoke over HTTP for
   approvers; one hardware run at a time; a person resumes an interrupted run (the service does not).
   The usage fix came first: the owner's dashboard showed the phase 2 session at 291 s and 4.84 RUs while
   QWL reported its jobs' 63 s, so a template would have settled at about a fifth of the cost. The
   account bills in RUs, about 1 RU a minute of session here; budgets stay in seconds as IBM reports them.
   The owner approved the template in Render's Shell tab (it counts as a terminal; it runs as root, and
   `qwl-service-entrypoint` drops to the user `qwl`), typing code `5ed21a81230d` after reading its plan.
   Its six circuits (nodes 3 to 8) were built from the workload's own `lib.maxcut:ansatz`; the 6-node
   one has the hash of the circuit that ran in phase 2 (`ffdd17abc303...`). A 5-node graph, a pentagon
   with a chord (`[[0,1],[1,2],[2,3],[3,4],[4,0],[0,2]]`), was simulated on the service first (cut 5 of
   6, the largest, 99.7% on a largest cut), then, with the owner's yes, submitted with the planner's key
   and the template's code only: run `maxcut-vqe-20261207-125858-e639`, 12:58:58 to 13:03:53 UTC. Cut 5
   of 6, the largest (partition {1, 2, 4} | {0, 3}), 91.5% of shots on a largest cut, mean cut 4.853;
   both expectations passed (0.971 against 0.75). Usage: 288 s for the session (`basis: "session"`; the
   jobs alone 63 s); the template's ledger settled the run at 288 s in place of the 600 s it reserved.
   On the way: the owner first ran a `curl` with a Keychain lookup in Render's Shell instead of on the
   Mac; it failed before sending anything. Keyed requests go from the Mac; the Shell is for approving,
   resuming and revoking templates and resuming interrupted runs.
4. *Hardening.* Deploys interrupt runs in flight (resumable with `qwl collect --resume`, by a person
   today); optional callback to the web app; rate limits; pruning (`qwl runs prune --keep N`; nothing prunes
   the simulations' records yet). The region (US East, `virginia`) is set in the blueprint already.

**Decisions the owner has not made.**

None open from this plan. (Decided: the rule `any` for a list input, pull request 107; a person, not
the service, resumes an interrupted run, pull request 116.)

Next: the web app calls the service from its server (the key in the server's secrets, never in the
browser; post, then poll `GET /runs/{run_id}`); a lighter health check for Render and a tidier answer.
Phase 2 starts only with the owner's yes, since it puts the IBM key on Render. Turning hardware on
also needs approver keys in the same change: with `QWL_SERVICE_HARDWARE=1` and none, the service
refuses to start, and since Render follows `render.yaml` on `main`, a push of that alone would take
the deployed service down.

**From the owner's Mac.** `service/remote/qwl_remote.py` (`qwl-remote`, standard library only) replaces the
`curl` commands above: it reads the keys from the Keychain items `qwl-service` and `qwl-service-approver`,
never prints them, and `keys check` catches a Render entry stored in place of a key. Approving a plan and
revoking a template there need the owner at a terminal; approving a template is still done in Render's
Shell. A session in the cloud cannot read the Mac's Keychain, so the owner runs it.

**The MaxCut demo (`apps/maxcut-demo`). Deployed and verified** on 2026-12-07 (pull requests 121 to 125).
It is a page and its own server, the `maxcut-demo` service in `render.yaml`. The owner's wishes for it:
* Look A (Drafting sheet), with no dark mode; looks B and C stay available in the Look menu.
* Everything fits one screen: tabs and sub-tabs instead of scrolling.
* Tabs stay where the person put them.
* Edit mode is entered with "Edit graph" and left with Cancel or Done.
* VQE is named.
* The page never mentions Render, where the service runs, or QWL (a test checks this). Qiskit and IBM
  Quantum are fine to mention.
* No measured counts are added to the workload.
* Strangers only simulate; the presenter signs in for hardware, and the demo has its own planner key.

How it works:
* The server holds the planner key `maxcut-demo`, checks the presenter's passphrase (a scrypt hash), and
  runs graphs through the service. Hardware runs go under the MaxCut template `5ed21a81230d`.
* The page replays each run's optimizer steps (`minimize.TASK.steps` in `GET /runs/{id}`, from
  `qwl collect --steps`).
* Its setup is in its README. The owner did it: the keys and the passphrase are theirs.

Verified the same day, from the page on Render:
* Simulations of edited graphs ran.
* The presenter signed in with the real passphrase.
* A hardware run of the pentagon with a chord, `maxcut-vqe-20261207-183629-f3a4`, ran from 18:36:29 to
  18:45:36 UTC; the page followed it step by step. Cut 5 of 6, the largest ({1, 2, 4} | {0, 3}), 88.3% of
  shots on a largest cut, both expectations passed (0.942 against 0.75). IBM charged 301 s for the session
  (its jobs alone: 63 s), and the template settled the run at that.
* The page's budget showed 3 of 6 runs and 885 of 1800 s for the UTC day, as the template's ledger has it.

Two bugs were found on the way, each fixed with a regression test:
* Before its key and passphrase were set, the page took any passphrase (the prototype's mock sign-in;
  pull request 124). Nothing could reach IBM that way.
* The first hardware run from the page went ahead at IBM (`…181604-56fa`, about 296 s), but the page lost
  it. The service takes more than 30 s to answer a hardware start, and the demo's server gave up at 30 s.
  The server now waits up to 5 minutes and otherwise finds the run, and a presenter's page that is
  reloaded or signs in follows a run that is going (pull request 125).

Hardware runs took 5 to 9 minutes; the page says 5 to 10, depending on the queue.

**Any machine** (pull requests 127 and 128). The owner wanted hardware runs on any machine the IBM token can
reach, least busy by default, chosen in the page. A template may now say `backends: any` (SPEC 14.1); each
run still names its one machine, and `least_busy` is still refused. The MaxCut template file says `any`,
and the page has a Machine menu for the presenter ("Least busy" first). Done and verified on 2026-12-07:
the owner approved the new file in the qwl-service shell (not the maxcut-demo one, which has no QWL), put its
code in the demo's `MAXCUT_DEMO_TEMPLATE` (`qwl-remote templates` lists it), and revoked `5ed21a81230d`. The
menu lists every machine the account can use, and a hardware run from the page on `ibm_marrakesh` worked.

Still to check: whether Render passes each visitor's own address. The server takes the last entry of
`X-Forwarded-For` (`MAXCUT_DEMO_BEHIND_PROXY=1`) for the per-visitor simulation limit, and this was not
checked from here. The log line "simulations limited for ADDRESS" shows which address it uses, once a
limit is reached.

## The portfolio-selection demo (`apps/portfolio-selection-demo`)

**Built** on 2026-12-07 and 2026-12-08 (pull requests 130 to 141), from the main example of notebook 2 of the
owner's course, which follows Ruiz, Ghosh and Woerner, *Binary Optimization with Complex Constraints via Quantum
Approximate Multi-Objective Optimization* (QAMOO), arXiv:2609.13790v2. A page and its own server, the
`portfolio-selection-demo` service in `render.yaml`. The demo's README has how it works and how to set it up.

**Deployed and working.** The owner set it up on Render from its README ("Setting it up on Render"): the demo's
planner key, the passphrase's hash, a simulation through the service, and the template approved in the qwl-service
shell, its code in `PORTFOLIO_SELECTION_DEMO_TEMPLATE`. On 2026-12-08 the owner reported that everything through
pull request 141 is deployed and working well, hardware runs from the page included, and that more changes will
come. No run IDs or QPU figures were reported to a session; ask the owner for them if they matter.

On the owner's Mac, `python -m qwl_service new-key` fails (`No module named qwl_service`: the service is not
installed there). The standard library does the same, and the owner was given this:

```
python3 -c 'import secrets, hashlib; k = "qwl_" + secrets.token_urlsafe(32); print("key:  " + k); print("entry: portfolio-selection-demo=" + hashlib.sha256(k.encode()).hexdigest())'
```

The key goes in the demo's `PORTFOLIO_SELECTION_DEMO_SERVICE_KEY`, the entry in the service's
`QWL_SERVICE_PLANNER_KEYS` after the entries already there.

**The owner's decisions** (on top of everything the MaxCut demo established):
* The name `portfolio-selection` (workload, template, service) and `apps/portfolio-selection-demo`; the planner
  key's name `portfolio-selection-demo`. Notebook 3 has another portfolio, so the name had to be specific.
* Code is copied from the MaxCut demo, not shared: the apps are distinct. A test holds the passphrase code the
  same in both.
* Training is classical and exact, as the paper trains classically: a linear-ramp QAOA of depth 2 (the paper's
  App. C), two slopes per weight found by a 25 × 25 grid then a local search. The quantum computer only samples:
  **one job of nine circuits**, one per weight, 16 shots a weight by default (16 to 128). Energies are compared at
  12 decimals in both Python and JavaScript, so exact ties go the same way in both.
* Every pair of assets is coupled (the paper sparsifies 100 assets onto a line; at 4 to 10 assets that is not
  needed). The notebook's variance scale is kept.
* The outputs are summaries; no measured counts (as for MaxCut). The noise chart is included.
* The MaxCut template's limits: `backends: any`, 600 s a run, 1800 s and 6 runs a UTC day, until 2027-01-06.
* The page names the QUBO, explains its menu editor and its Choice part, draws the risk rule (Fig. 6), and
  carries the notebook's teaching content: tap any portfolio, the line of equal score at each weight, a
  "Check your understanding" question on each part, a pair calculator, and a one-layer QAOA sandbox on the
  notebook's two assets. The owner did **not** want a comparison with the classical weighted sum's best.

**What it is.** `examples/16-portfolio-selection.qwl.yaml` (tasks `train` compute, `propose` sample with values
bound per circuit, `choose` compute) and `examples/lib/portfolio_selection.py`; the service runs it as
`portfolio-selection` (`service/Dockerfile`) under `service/workloads/portfolio-selection.template.yaml` (7
circuits, 4 to 10 assets; the menu is `any`, since it reaches only parameter values). The page's `model.js` is
the module line for line, and a test holds them to the same numbers. The menu is a two-factor model
(Σ = LLᵀ + diag(own²)), as in the notebook: the editor's plane is the two factors' loadings, which the notebook
calls "such as the economy and interest rates". The paper's own instance (its App. A) is randomly generated
with a constant-correlation model instead.

**What was checked.**
* The expectations come from `tools/calibrate_portfolio_selection.py` (21 menus of 4 to 10 assets, on the
  ideal simulator and two IBM machines' noise models, against random guessing with the same shots):
  `beats_guessing` was 0.59 or more noisy against 0.12 at most guessing (threshold 0.3); `covers_the_front`
  0.98 or more (threshold 0.9).
* On the notebook's menu at 95% and $10, the exact best is $37; the trained circuits reach it in about 80% of
  runs, against 14% for random guessing.
* In a headless browser at laptop and phone sizes, with no page errors. Tests: 418 in the repository's suite,
  61 in the demo server's (five of them the teaching features, five the page with its server).

**Found and fixed on the way** (before merging):
* `choose()` reversed Qiskit's bitstrings twice (`int(b, 2)` is already asset 0 first).
* The JavaScript and Python trainings chose slopes 2π apart at w = 0 and 1 (exact ties): both now compare
  energies at 12 decimals.
* A stored CVaR limit read as $0 when nothing was stored.
* The README had said a template's plan is refused without a simulation; it withholds a code only if the
  latest simulation failed.

**Still to check:** what a hardware run costs against the 600 s the template reserves (the template's ledger
has it: `qwl-remote templates`); whether Render passes each visitor's address (as for the MaxCut demo).

## The portfolio-allocation demo (`apps/portfolio-allocation-demo`)

**Built** on 2026-12-08, from the main example of notebook 3 of the owner's course ("Portfolio Allocation and
Rebalancing", section 3.7), in four items: the workload (`examples/20-portfolio-allocation.qwl.yaml`,
`examples/lib/portfolio_allocation.py`), the service's registration and template
(`service/workloads/portfolio-allocation.template.yaml`), the page, and its server (the `portfolio-allocation-demo`
service in `render.yaml`). The demo's README has how it works and how to set it up. **Not yet set up on Render**: no
key, passphrase or approved template; nothing has run on hardware.

**The owner's decisions:**
* A new app, not new parts of the portfolio-selection demo: the decision (how much of each asset), the encoding (two
  qubits an asset), the circuit and the main figure all differ. Named `portfolio-allocation` (workload, template,
  service), `apps/portfolio-allocation-demo`, planner key `portfolio-allocation-demo`.
* The notebook's matched comparison is carried: QAOA at a weak and a sufficient budget penalty beside two local
  searches and random guessing, all graded against the exact references of the 256 holdings. (Unlike notebook 2, where
  the owner did not want a comparison with the classical weighted sum's best: here the comparison is the notebook's
  main example, and it shows no advantage.)
* Edit mode edits the case's rules only, not the four assets.

**What it is.** Four fictional assets (unit 2's STDY, GROW, UTIL, HEDG), 0 to 3 units of $100 each, exactly $400
invested: two qubits an asset, eight in all, 31 of 256 holdings on the budget. One circuit (one layer, RZ on 8 qubits,
RZZ on all 28 pairs, RX) for every case: the menu and the fees reach it as parameter values. The angles are trained
classically and exactly (a 41 × 41 grid over (γ, β), then a local search, in place of the notebook's COBYLA from seeded
starts); the QPU samples **one job of six circuits** (weights 0, 0.5, 1 at the weak penalty 0.01 and at the sufficient
one, 2 or 3), 1024 shots each by default (256 to 1024). Every other rule (sector cap, cap on assets held, cash after
fees, a Gaussian or stress-scenario CVaR limit) is checked classically. The local searches and random guessing use a
small random generator written for the module, so the page's `model.js` repeats them digit for digit; per-seed
results differ from the notebook's saved ones (Local 80 misses the best profit by $3 at seeds 29 and 47 here, $1 at
seed 47 there). Compiled for a Heron (fake Kingston, Fez, Marrakesh), the circuit is about 100 CZ, two-qubit depth 64.

**What was checked.**
* On the notebook's numbers the module gives the notebook's results: the eight cases' feasible holdings (31, 20, 11,
  11, 4, 4, 6, 1) and exact references, the fee ledger, both risk models of no trade ($7.09 and $44), the penalty
  bounds, the capstone's sector cap of 1 (11 holdings, best (0,1,3,0) at $20).
* Expectations from `tools/calibrate_portfolio_allocation.py` (the eight cases and four random ones, ideal and two
  machines' noise models): `beats_guessing` ≥ 0.3 (noisy 0.597 or more, random guessing 0.032 at most);
  `meets_the_budget` ≥ 0.05 above chance (noisy 0.139 or more, random guessing 0.016 at most). Not expected: finding
  the exact best, which random guessing does too on 256 holdings.
* In a headless browser at laptop and phone sizes, no page errors; regrading a changed sector cap without a new run;
  a changed fee clearing the run; a case computed in the browser. Tests: 574 in the repository's suite (28 for the
  example, 15 for the page), 75 in the service's, 62 in the demo server's.

**To set it up** (the owner): the demo's README, "Setting it up on Render": a planner key (`portfolio-allocation-demo=`
entry in `QWL_SERVICE_PLANNER_KEYS`), the passphrase's hash, one simulation through the service, then approve
`portfolio-allocation.template.yaml` in the qwl-service shell and put its code in `PORTFOLIO_ALLOCATION_DEMO_TEMPLATE`.

**Still to check:** what a hardware run costs against the 600 s the template reserves; whether Render passes each
visitor's address (as for the other demos).

**Its teaching** (done, nine items, each with a browser test in `server/tests/test_teaching.py`; the README's
"Teaching" lists them): tooltips on every control; the model in symbols in the Score part; a tapped holding's card
saying how it compares; the equal-score line and the allowed front drawn while their parts are open; the capstone
panel and the pair calculator on the QUBO matrix; notebook 3's 16 checks plus one worked out on every part; a
sandbox on STDY's two switches; "Review and glossary" in the header; "Audit this run" in the Compare part. The
last two come from files shared with the other pages: `review.js` (identical on the two portfolio pages; the
selection page shows only its glossary) and `audit.js` (identical on all three apps).

## Building a demo from a course notebook

The owner's course has three notebooks. Notebook 2 became the portfolio-selection demo, notebook 1 the
finance-landscape demo, notebook 3 the portfolio-allocation demo; each was built in a session of its own, with the
notebook attached to the first message. Notebook 1 holds several
separate examples, so it may be one app with a page per example rather than one demo. Notebook 3 has another
portfolio problem; its plan should first say whether it belongs as new parts of the portfolio-selection demo or
as a new app. Plan both at once if wanted (planning only reads), but build one at a time: both would change
`render.yaml`, `service/Dockerfile`, the examples' numbering, `CHANGELOG.md` and the README's test count.

The way the portfolio-selection demo was built, which worked:
1. **Analysis and plan only, then wait.** What the notebook computes; whether it fits one hardware run at a
   cost the template's limits allow; the workload's inputs, bounds and expectations; the page; the template;
   any language change (flagged: the owner is asked first); the pull requests in order. If the notebook
   follows a paper, read it and say, with section numbers, where the plan departs from it.
2. **The workload**, with its module, an example number, tests, and its expectations calibrated against
   random guessing on noise models (as `tools/calibrate_portfolio_selection.py` does).
3. **The service**: the workload in `service/Dockerfile` and its approval template in `service/workloads`.
4. **The page** (`web/`), copied from the latest demo: recorded runs to replay without a server, and the
   workload's mathematics in JavaScript held to Python's by a test.
5. **The server**, copied likewise, with its tests, and the service in `render.yaml`.
6. **The owner sets it up** (keys, passphrase, a simulation, the template approved in the qwl-service shell),
   following the README, and tries it. Then the teaching content, one item at a time.

What every demo page keeps: the Drafting sheet look with the other two in the Look menu, no dark mode; no page
scrolling (tabs and sub-tabs; a part may scroll inside its panel), phone friendly, panels where the person put
them; edit mode with Cancel and Done; never naming Render, where the service runs, QWL or the workload language
(Qiskit and IBM Quantum are fine; a test checks it); visitors only simulate, and the presenter signs in with a
passphrase for hardware, with a Machine menu, least busy first; the demo has its own planner key and template.

How a page asks "Check your understanding": in the part, never in a dialog, so the question sits beside the figure it
asks about. A check is a block at the end of the part (or where the notebook puts it): a label, the question, "Think
it through first, then look", and the answer behind a toggle. The notebook's own checks keep its words and are
labeled "Check your understanding", their answer behind "Show the explanation"; a page's own, worked out from what
is on the page (so they stay right when the model changes), are labeled "Check · worked out from this page", their
answer behind "Show the answer". An answer that is open stays open while the part redraws. The finance-landscape and
portfolio-selection pages do this; a browser test checks each page's.

The rest of a page's teaching follows those two pages too. A card for what is tapped in the main figure sits below
the figure, in place of the hint, so it covers nothing it speaks of, and the figure marks what was tapped. What a
setting means is drawn on the main figure while the part that teaches it is open, not all the time. Every control a
visitor uses has a tooltip saying what it does. A sandbox of the quantum step opens from its part as a dialog, with
stages, sliders, each state's probability and amplitude, and Qiskit's bit order beside the page's.

Checking a page: serve `web/` (`python3 -m http.server`) and drive it with Node's Playwright (installed in the
session) at laptop and phone sizes, reading page errors and looking at screenshots. Check the modules parse with
`node --check` on `.mjs` copies: a slip in a large edit once showed only as a page error. Set a figure's text
before measuring it, and draw it before placing anything by its size.

## Still open


* **The MaxCut workflow uploaded at IBM is the version of pull request 102** (`maxcut-vqe`, with its
  files: 60 evaluations, mitigation on), so anyone with the key can run it, at about 11 minutes of
  QPU time a run. Replacing it with the cheaper version needs a new plan and the owner's yes to its
  code (`6757f05f42be` belonged to the old version, and pull request 105 changed every managed code
  anyway); what that version costs at IBM (expected: a second or two per evaluation) is not measured.
  Removing the workflow's files instead costs nothing and needs no code. An upload without the code
  would now be inert.
  Calling it through `clients/maxcut_client.py` with another graph has been done on the stand-in, not
  at IBM; that is a hardware run and needs the owner's yes.
* **The start-up time of a managed workflow.** Every job timed so far spent about 3 to 3½ minutes
  initializing at IBM, each the first run after an upload; whether later calls start sooner is not
  known. IBM's client has no call that keeps a workflow warm. Measuring it needs no QPU time (a
  simulator-only copy, started a few times) but runs jobs at IBM, so ask the owner first. For a web
  app that calls often, running the workload with QWL on the server (client runtime, in a session)
  starts in seconds, and approval templates then bound what the calls spend, which nothing does for
  a managed workflow; `service/` is the starting point for that (next section).

* **Dry-run price check.** Pricing each template run with an IBM dry run before it is submitted, and
  refusing one priced over the per-run budget. Optional; not built.
* **Closing a session or batch on `revoke --cancel`.** It matches the installed
  `qiskit-ibm-runtime` (0.52.1) and is tested with stand-ins, not against IBM. A failure is reported
  and the jobs are still cancelled.
* **QWL does not fetch the QPU usage of a managed workflow's jobs**, at IBM or on the stand-in;
  `collect` says so. Left on purpose for now: templates (which settle from usage) take client runs
  only, and IBM's console shows the usage. If it is wanted, the sturdier way is for `collect` to ask
  IBM for each QPU job's usage by its ID until the figure is final, as it does for ordinary runs. A
  stand-in run's job IDs are already on record (`standin.qpu_jobs`). For a run at IBM, the
  entrypoint would have to report its job IDs with its result, which changes every managed
  workflow's approval code once. Recording usage inside the entrypoint instead would often come
  back empty: IBM's figure is seldom final when a job's result arrives.
* **The ledger's `started` time came about 90 seconds after the run began** (15:55:48 against
  15:54:18 on 2026-12-06). It is written when the submission returns; why that took so long was
  not looked into.
* **At IBM:** the trial workflows `qwl-trial-catalog-access` and `qwl-trial-bell-qpu` are still
  there. The files of both were removed, so they can do nothing and cost nothing. IBM's client
  (`qiskit_serverless`, `qiskit_ibm_catalog`) can remove a workflow's files, but has no call that
  deletes a workflow, and it may not be shown in the IBM Quantum console. Leave them, or ask IBM's
  serverless (Qiskit Functions) team to remove them.
