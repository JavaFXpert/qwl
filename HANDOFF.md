# Handoff

Where QWL stands, how a person tries the newest work, and the rules a new Claude session follows here.
Read this first in a new session. It was written on 2026-12-06, after pull requests 72 to 86.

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
  `env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE` unless the owner asks for a call to IBM.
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

## Trying the approval templates (for a person, on their own computer)

Approving needs a person at a real terminal, so do this on your own computer, not in a session.
Nothing below uses QPU time until step 5, and step 5 is optional.

**0. Install.**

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

**5. One real run (optional; up to 30 QPU seconds).** Needs your IBM credentials set up on this
computer.

```bash
qwl submit examples/02-sweep.qwl.yaml --backend ibm_kingston --template CODE --set points=3
qwl collect RUN_ID
qwl template show CODE
```

Repeat `qwl collect RUN_ID` until the run is `completed`. It then shows `QPU usage` as IBM reports
it and `settled at` that figure, and `template show` gives the day's total under `today`.

**6. Tidy up.**

```bash
qwl template revoke CODE
```

**What to bring back.** Anything that surprised you, the exact command, and what it printed. A new
session can start from this file and that.

## Still open

* **Dry-run price check.** Pricing each template run with an IBM dry run before it is submitted, and
  refusing one priced over the per-run budget. Optional; not built.
* **Closing a session or batch on `revoke --cancel`.** It matches the installed
  `qiskit-ibm-runtime` (0.52.1) and is tested with stand-ins, not against IBM. A failure is reported
  and the jobs are still cancelled.
* **A local stand-in for managed workflows.** Proposed, not built: run a workflow's entrypoint here
  as IBM's job would, as the Slurm stand-in does for Slurm.
* **At IBM:** the trial workflow `qwl-trial-catalog-access` is still listed (its files were
  removed; IBM's client cannot delete a workflow). Delete it in the IBM Quantum console.
