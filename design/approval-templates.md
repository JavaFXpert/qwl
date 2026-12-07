# Approval templates: a design for review

Status: proposal. Nothing here is implemented. It is written against `main` after the changes of
the addendum's items A to D, and it ends with the decisions I need from you before any code.

## The problem

A run on a quantum computer needs the approval code of a plan a person saw. The code covers the
document, its inputs, the built circuits and the files the workload names, so any change of input
is a new plan and a new approval. That is right for a person running an experiment. It does not
fit a web service that runs one fixed workload with inputs its users supply: every request would
need a person.

The aim is to let a person approve a workload **once**, for a stated range of inputs, a stated
set of machines and a stated QPU budget, and to have every run under that approval checked and
recorded. The rule that must survive: nothing reaches a quantum computer unless a person approved
it, either run by run (as today) or by approving a template that this run falls inside.

## What a template is

A template is a small file beside the workload. It is policy, not part of the experiment, so it
is not a section of the workload document and the language version does not change.

```yaml
qwl_template: "1"
name: rabi-service
workload: rabi.qwl.yaml            # relative to this file
profiles: [profiles/ibm.yaml]      # optional, applied as -f would

inputs:                            # an input not listed here is fixed at the workload's own value
  shots:  {type: integer, min: 100, max: 4000}
  theta:  {type: number, min: 0, max: 3.141592653589793}
  basis:  {one_of: [x, z]}
  rounds: {type: integer, min: 1, max: 4}

backends: [ibm_kingston, ibm_fez]  # the only machines a run may name

budget:
  per_run_seconds: 20              # QPU seconds one run may use
  per_day_seconds: 600             # QPU seconds all runs of a UTC day may use together
  per_day_runs: 200                # optional

expires: 2027-03-31                # required: an approval that never ends is not offered
```

## What approving a template covers

Item 1's guarantee has to hold for every run: the circuits that run are circuits the approver's
plan built, and the run is sent those, not new ones. With a range of inputs that needs one more
idea, because some inputs change a circuit and some do not.

**Inputs are of two kinds, and QWL can tell which.**

* A **run input** reaches only values that travel beside the circuits: a `bind` value, `shots`,
  `precision`, an argument of a `compute` task. The circuits are the same for every value. Such
  an input may be given a range.
* A **structural input** is referenced inside the `circuits` section: a number of qubits, the
  count of a `for`, an angle written into an op, an argument of a `python:` circuit source. Each
  value gives a different circuit. Such an input must have a finite list of values: `one_of`, or
  an integer range.

The split is decided from the document: an input is structural if any reference to it appears
under `circuits`. (A circuit cannot receive an input any other way; the validator already refuses
task results inside circuits.) An input in an observable's coefficient counts as a run input: it
changes what is estimated, within the approved range, and not which circuit runs.

A run input may also be given the rule `any`: every value the workload itself accepts. This is for
inputs whose shape is the point of the call, such as the graph a MaxCut workload is asked about or
the data a `compute` task works on, which no list or range could describe. It is safe for the same
reason a range is: the value never reaches a circuit, so the approved circuits still run, and the
budget is held by each job's `max_execution_time` whatever the value. Three uses are kept out of it,
because the template could no longer say what a run does: a loop's bound (the jobs of a run are
counted from it before the run starts), an observable's `file`, and a `launch` task's command or
environment (what a run reads or starts has to be what the template code covers). At each run the
value is checked by the workload's own rules (its declared type, the validator), and a refusal
gives their reasons.

**Approval builds every circuit that could run.** `qwl template plan` takes every combination of
the structural inputs' values, builds the circuits for each (in the building process of item 1,
twice for circuits Python code builds), and records the hash of each circuit's canonical form.
The number of combinations is capped (I propose 64); a template over the cap is refused, with
the count. For each allowed backend that can be reached, every combination's circuits are checked
against the machine's `Target`, as a plan does today; an unsupported construct on any allowed
machine means no code.

**The template's code** is twelve characters, as an approval code is, and covers:

* the workload as written, with its profiles, **without** the values of the templated inputs and
  without the backend;
* the template itself: input rules, backends, budget, expiry;
* the circuit hashes of every structural combination;
* the files the workload names, as an approval code does.

The built circuits of every combination are saved with the template. A run is handed the saved
circuits of its combination, after the same two checks item 1 makes on a saved plan (the saved
file is the one the record describes, and the record is the one the code covers). A run never
builds its own.

## Approving, listing, revoking, expiring

```
qwl template plan  rabi.template.yaml             show what would be approved, and its code
qwl template approve rabi.template.yaml --approve CODE     register it (a yes at a terminal also does)
qwl template list                                  every template: state, expiry, budget and usage
qwl template show CODE                             one template, with its runs
qwl template revoke CODE                           stop it now
```

The template plan is what the person reads. It shows the workload's plan, each input's rule and
which kind it is, the number of structural combinations with the largest circuit among them
(qubits, two-qubit gates, depth, as compiled where a machine was reached), the machines, the
budget and how it will be enforced on this account (below), and the expiry date.

Templates live under QWL's home, `templates/<code>/`: the template as approved, the saved
circuits per combination, and a ledger. A template is `active`, `revoked` or `expired`.
Revocation is immediate and is not undone; approving the same file again registers it afresh.
Registering a template is a command-line act. No MCP tool approves, changes or revokes one.

## A run under a template

```
qwl submit rabi.qwl.yaml --template CODE --backend ibm_kingston --set theta=1.2 --set shots=500
qwl_submit(path=..., inputs={...}, backend="ibm_kingston", template="CODE")
```

Either an approval code or a template is given, never neither. These checks are made in this
order, all of them before anything is sent to IBM, and each refusal says which one failed:

1. The template exists, is active, and has not expired.
2. The workload, its profiles and its files are the ones the template covers.
3. The backend is on the template's list. (`least_busy` is not accepted: the run names a machine.)
   Since 2026-12-07 a template may say `backends: any` instead of a list: any machine the
   account can use, still named by each run (SPEC.md 14.1).
4. Every input is either untouched or satisfies its rule, in type and in range.
5. The saved circuits of this run's structural combination are loaded and verified.
6. The run fits the per-run budget (next section).
7. The day's budget can take the run. The run's worst case is **reserved** in the ledger under a
   lock, so that concurrent requests cannot overshoot together.

Then the run starts as an approved run does today. Its record carries the template's code, the
inputs, the backend, the result of each check and the seconds reserved. When the run is
collected, the reservation is replaced by the usage IBM reports; until IBM reports it, the
reservation counts as used. `qwl collect` on a run that has further jobs to submit re-checks
that the template is still active before it submits the next one.

Every run is therefore auditable from two places: its own record, and the template's ledger,
which holds one line per decision (reserved, refused and why, settled with actual usage).

## Enforcing the budget

This is the part with the least certainty, so I state what can be relied on.

* **Per run, where IBM offers the instance dry runs** (item C reports this): the run is first
  priced by an IBM dry run, which uses no QPU time. If the price is over `per_run_seconds`, it
  is refused. The reservation is the price.
* **Per run, where there are no dry runs**: IBM's own limit is the only hard stop.
  `max_execution_time` is set on every job so that the jobs of a run cannot exceed the per-run
  budget together, and the reservation is that cap. IBM has described a minimum for that
  option (300 seconds, as I recall; the installed client does not state one, so this has to be
  confirmed against the service). If there is one, then on such an account a per-run
  budget below the minimum times the number of jobs **cannot be enforced**, and the template
  plan refuses it and says so.
* **Loops.** A `minimize` or a `repeat` submits a number of jobs that is bounded only by
  `max_iterations`. The worst case is that bound times the per-job figure. A template whose
  worst case exceeds the per-run budget is refused at plan time.
* **Sessions and batches** are charged for time held. A template for `mode: session` or
  `mode: batch` needs `target.max_time`, and that figure is its reservation. (Built: such a run
  settles at what IBM charged for its sessions, not at its jobs' sum, which on `ibm_kingston` was
  63 s against 291 s for the session.)
* **Per day**: reservations and settled usage of the UTC day, summed in the ledger. A run that
  would take the sum over `per_day_seconds` is refused. Because unsettled runs count at their
  reservation, the day's total can be overstated for a while, never understated.

The generated script has to report each job's actual usage for the ledger to settle. Today it
reads usage only for dry runs; it would also record it, once, when a real job's result is
fetched.

## What a template does not do

* It does not stop someone with a terminal and the IBM key from running a generated script.
  Nothing in QWL does; that is as it is today.
* It does not authenticate the service's users. A service may pass a `requester` text with each
  run, which is recorded and not verified.
* It does not cover managed workflows or Slurm in this proposal. A template is for runs that
  `qwl submit` starts from here.
* It does not make cost exact. IBM reports usage after the fact; the design errs towards
  refusing.

## How it stays safe

* **One gate, two keys.** The function that starts a hardware run takes either the circuits an
  approval code vouches for or the circuits a template vouches for. There is no third path, and
  a template can only narrow what its approver saw: fixed document, listed machines, bounded
  inputs, enumerated circuits.
* **Off unless turned on.** `qwl mcp --allow-submit` does not enable templates. A second switch,
  `--allow-templates`, does. Without it `qwl_submit` refuses a `template` argument.
* **A template ends.** `expires` is required, revocation is immediate, and a workload or file
  that changes after approval no longer matches.
* **Failing expectations.** A template plan is refused, as a hardware plan is, if the latest
  simulation of the workload failed its `expect` section. I also propose a breaker: after three
  consecutive runs under a template fail their expectations, the template suspends itself until
  a person runs `qwl template resume CODE`. This stops a broken workload from spending the day's
  budget unattended.

## Order of implementation

Six pull requests, each usable on its own and none weakening the gate:

1. The template file, its schema and `qwl template plan`: classification of inputs, building
   every combination, the code. Nothing can be submitted with it yet.
2. The store: `approve`, `list`, `show`, `revoke`, expiry.
3. `qwl submit --template` for workloads with one job per run: checks 1 to 5 and 7, with IBM's
   `max_execution_time` as the per-run stop, and the ledger with reservations.
4. Usage: the generated script records each job's usage, `qwl collect` settles the ledger, and
   the per-run check uses an IBM dry run where the account has them.
5. The MCP side: `--allow-templates`, the `template` argument of `qwl_submit`, and a read-only
   `qwl_templates` tool that lists templates with their remaining budget.
6. Loops, sessions and batches under a template, and the expectations breaker.

## Decisions I need from you

1. **Separate file or part of the workload?** I propose a separate file, so the workload stays
   an experiment and the language version stays `0.3`.
2. **The unit of the budget.** I propose QPU seconds as IBM reports usage. IBM also reports
   resource units; say if those are what you are billed in.
3. **Accounts without dry runs.** Refuse a per-run budget that IBM's minimum
   `max_execution_time` cannot enforce, as proposed, or allow it with a warning?
4. **The cap on structural combinations.** 64 is a guess at where a person can still read the
   plan. A service with a wide choice of circuit sizes may want more.
5. **Who may register a template.** As proposed, anyone who can run `qwl template approve` with
   the code, which is the same trust as `qwl submit --approve`. The stricter choice is a typed
   yes at a terminal only, which rules out scripts and agents with a shell.
6. **Revocation and runs in flight.** As proposed, a revoked template submits nothing more, and
   results of jobs already at IBM can still be collected. The alternative also cancels those
   jobs.
7. **Expiry.** Required, with no upper limit, as proposed? Or a longest allowed life?
8. **The day.** UTC, as proposed, or the account's local day?
9. **The expectations breaker.** In or out, and after how many failures?
10. **`least_busy`.** Left out, as proposed, or allowed as "the least busy of the listed
    machines"?
