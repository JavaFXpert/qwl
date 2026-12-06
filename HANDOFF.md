# Handoff

Where QWL stands, how a person tries the newest work, and the rules a new Claude session follows here.
Read this first in a new session. It was written on 2026-12-06, after pull requests 72 to 86, and
brought up to date the same day: after the owner tried the approval templates (pull requests 87, 88)
and a managed workflow on a real QPU, and again after pull requests 91 to 94 (two fixes found then,
and a stand-in for IBM's managed-workflow service).

## Rules for a session working on this repository

These are the owner's standing rules. They hold until the owner says otherwise.

* One branch and one pull request per item, each with its own tests and documentation. Do not push
  or open pull requests until the owner asks ("Push and merge").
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
* Stop and ask before any change that would alter the safety model, change the meaning of existing
  workloads, or need a language-version bump.
* Any language change updates the schema, the card, `SPEC.md` and `CHANGELOG.md`. The card
  (`src/qwl/data/card.md`) has to stay under 360 lines.
* Anything that changes what approval codes cover is said in `CHANGELOG.md`. Functions copied into
  generated scripts use the standard library only. The README states the number of tests.
* The full suite takes several minutes:
  `env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE python -m pytest -q tests`.

## What is on main

* **Managed workflows at IBM.** Missing packages are uploaded as wheels and checked before anything
  runs; files left from an earlier upload are removed; a run's seed and expectations come back with
  its results; an `invoke` task inside a managed workflow is an error (a managed job reaches only
  IBM's private network). SPEC.md 9.3.
* **Approval templates.** A person approves a workload once, for a range of inputs, a list of
  machines, a budget in QPU seconds and an expiry; runs inside it need no approval code each. Seven
  checks before anything is sent; a ledger per template; usage settled from what IBM reports; runs
  of several jobs share the budget; a breaker after three runs fail their expectations;
  `revoke --cancel`; agents use templates only on `qwl mcp --allow-templates`. SPEC.md 14.1, the
  design in `design/approval-templates.md`.
* **A stand-in for IBM's managed-workflow service.** `qwl managed-standin DIR` writes a
  `qiskit_ibm_catalog` into `DIR/lib` that runs managed workflows on this machine. The generated
  `deploy.py` runs unchanged against it, and `qwl deploy FILE --standin DIR` sends a workflow there,
  with `qwl collect` following it. Jobs get IBM's versions of the packages they use from IBM's image
  (Python 3.12, made once under `DIR/envs`; `--python current` uses this Python). Without `--qpu` a
  job has no credentials and reaches this machine only. What a job used is reported beside its
  compute profile, not enforced. A collected stand-in run that simulated its quantum tasks counts
  as a simulation of its document (the owner's decision; pull request 94 says so). SPEC.md 9.3.
* **`qwl collect` on a managed run** names the tasks once the workflow has completed, and says that
  QPU usage is not fetched for a workflow on an IBM backend (pull request 92).
* **The validator refuses an index past the end of a sweep** (`counts[20]` on 5 points) where the
  sweep's shape is known from the document and the run's inputs (pull request 91). SPEC.md 8.2.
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

## Still open

* **Dry-run price check.** Pricing each template run with an IBM dry run before it is submitted, and
  refusing one priced over the per-run budget. Optional; not built.
* **Closing a session or batch on `revoke --cancel`.** It matches the installed
  `qiskit-ibm-runtime` (0.52.1) and is tested with stand-ins, not against IBM. A failure is reported
  and the jobs are still cancelled.
* **The managed-workflow stand-in with `--qpu`** has not been run: a stand-in job on a real backend
  (it would use QPU time, so only with the owner's yes to a plan and its code).
* **Agents cannot reach the stand-in.** The MCP tools have no way to deploy to it; only
  `qwl deploy --standin` does. A server option (for example `qwl mcp --managed-standin DIR`) would
  let an agent try a managed workflow here first.
* **The ledger's `started` time came about 90 seconds after the run began** (15:55:48 against
  15:54:18 on 2026-12-06). It is written when the submission returns; why that took so long was
  not looked into.
* **At IBM:** the trial workflows `qwl-trial-catalog-access` and `qwl-trial-bell-qpu` are still
  there. The files of both were removed, so they can do nothing and cost nothing. IBM's client
  (`qiskit_serverless`, `qiskit_ibm_catalog`) can remove a workflow's files, but has no call that
  deletes a workflow, and it may not be shown in the IBM Quantum console. Leave them, or ask IBM's
  serverless (Qiskit Functions) team to remove them.
