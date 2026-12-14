# Design of QWL 0.3

This document explains how QWL is designed and why: what it is for, the rules
the language follows, how the compiler and the tools around it are built, what
guards a run that costs money, how the design is checked, and where it stops.
It describes the current version, 0.3.

It is one of five documents. [TUTORIAL.md](TUTORIAL.md) teaches the language
in order. [SPEC.md](SPEC.md) is the reference: every key, every output, every
rule the validator applies. [AGENTS-SETUP.md](AGENTS-SETUP.md) is about using
QWL from an AI agent. [tools/bench/README.md](tools/bench/README.md) is about
the workload bench. This one gives the reasons, and refers to the others for
the details.

| Section | Subject |
|---|---|
| 1 | What QWL is for, and what it is not |
| 2 | Goals |
| 3 | The rules the design follows |
| 4 | The language |
| 5 | The compiler and the script it writes |
| 6 | From a laptop to an IBM QPU plus HPC |
| 7 | Spending QPU time |
| 8 | A language an agent can write |
| 9 | The workload bench |
| 10 | How the design is verified |
| 11 | Limits |
| 12 | Alternatives that were not taken |
| 13 | Versioning and extension |

## 1. What QWL is for

A quantum workload has three parts: circuits, what to do with them, and where
that happens. In a Qiskit script the three are woven together. Moving the
script from a simulator to a QPU, or its classical half from a laptop to a
cluster, means editing code, and nothing can say before the run whether the
edited script is still right.

QWL writes the three parts down separately, as data. A workload is one YAML or
JSON document. `qwl` checks it and compiles it to a standalone Qiskit script,
with Slurm or managed-workflow files when the classical side runs elsewhere.

It serves three kinds of user with the same document:

* **Someone learning.** The first workload is a circuit and a task. It runs on
  a laptop with no account and, with a seed, gives the same numbers every
  time.
* **Someone moving to real machines.** The same file runs on a simulated IBM
  device and on an IBM QPU, alone or as the quantum half of a job on a Slurm
  cluster, and a run that is interrupted can go on.
* **An AI agent working for a person.** The agent writes the document, the
  validator tells it what is wrong, a simulator shows what it does, and the
  person approves a plan before QPU time is used.

What QWL is not:

* **Not a way around Qiskit.** The script it writes is ordinary Qiskit, and
  settings that belong to Qiskit or to IBM's services are passed through with
  their own names.
* **Not vendor-neutral.** It targets IBM Quantum computers through Qiskit.
* **Not a general IBM Quantum client.** The tools cover what a workload needs:
  choosing a machine, pricing, running, collecting.
* **Not an interpreter.** Nothing of QWL runs beside the workload (section 5).
* **Not a sandbox.** A workload can name code to run. Treat one as code
  (section 11).

## 2. Goals

1. **Complete.** Everything from one circuit and a histogram to error
   mitigation, directed execution, and quantum-centric supercomputing.
2. **Teachable.** The first program is a circuit and a task. Each further idea
   adds a few lines and runs on a laptop.
3. **As light as the job.** A feature a workload does not use costs nothing: no
   section to write, no package to install, no account.
4. **One design.** A reader who has learned one part can guess the rest.
5. **Checked before it runs.** Whatever can be known about a workload without
   running it is checked, and each finding says where and what to write.
6. **Safe to hand to an agent.** A run that uses QPU time is a separate step
   that a person approves, and a workload never holds a credential.

Goals 1 and 2 pull against each other. A language that covers the IBM
execution stack tends to make a beginner meet it on the first page, and a
language that is pleasant for the first hour tends to stop before hardware,
recovery and clusters. The rules of the next section are what let the simple
case and the large case be the same language.

## 3. The rules

**What and where are separate.** A workload says what to compute (`circuits`,
`observables`, `tasks`, `outputs`, `inputs`) and, in other sections, where
(`target` for the quantum side, `runtime` for the classical side). Everything
about a place lives in those two sections, so everything about a place can be
swapped by a profile. Each of the two answers one question. `target` answers
"how do quantum jobs reach a machine": the machine, the account, the mode, the
limits and the compilation defaults are in it together.

**A task is a verb.** `readout: {sample: bell}`. The verb is the key, and its
value is what it acts on: a circuit for `sample`, an observable for
`minimize`, a function for `compute`, a command line for `launch`, a body for
`repeat`. One key says what the task does. No verb is named after an
implementation: the classical verbs are `compute`, `launch` and `invoke`, not
"python", "command" and "function".

**One circuit or a list, everywhere.** Every quantum verb takes one circuit
name, and its outputs are that circuit's results; or a list, and every output
is a list. There is no second field to learn per verb.

**Results have the shape of the request.** One circuit at one point gives one
histogram. A sweep gives results in the sweep's shape. Expectation values are
keyed by observable name. The validator knows these shapes and rejects a wrong
index before anything runs, with the fix.

**The language speaks in its own terms.** A declarative language should say
what is wanted without assuming the reader knows the libraries underneath. A
sweep is `{from: 0, to: pi, points: 21}`, not a NumPy call; several swept
parameters advance `together` or form a `grid`, not "broadcast"; results are
`values`, `std_errors` and `evaluations`, not `evs`, `stds` and `nfev`; an
input's type is `integer` or `text`, not `int` or `str`. Two things are passed
through rather than modeled: settings handed unchanged to a Qiskit or IBM
interface (`options`, `transpile`, `boxing`, `optimizer.options`), so that new
ones need no language change, and the raw `result` object kept beside the
named outputs.

**The language names no programming language.** Qiskit is not only a Python
library: its C API reaches C, C++, Fortran and Julia, and the classical half
of a quantum-centric supercomputing workload is often a compiled program. A
workload language for that field that assumed Python would be assuming away
half its subject. So every part of a workload has a form that is plain data or
a plain program (inline or OpenQASM circuits, inline or JSON observables,
`launch` for classical code, with samples and observables exchanged as text
and JSON), and where a workload does name code in one language the language is
a key: `compute: {python: ...}`, a `python:` circuit source, `requires:
{python: ...}`. Example `13-native-solver` uses none of them and runs a C++
solver.

The same rule separates the language from its compiler. This compiler emits
Python because the Python interface is the only one that covers everything the
language can say (section 12).

**Order comes from references.** A task that uses another task's output runs
after it. Nothing else decides the order, at the top level or inside a
`repeat`, and under Slurm the same references become job dependencies.

**Three targets, one document.** With no target a workload runs on an ideal
simulator through Qiskit's reference primitives: exact, seeded, no IBM
package, no account. `simulator: FakeManilaV2` runs the same document through
the IBM primitives on a simulated device. `backend: ibm_kingston` runs it on a
QPU. Each rung is honest about itself: the ideal rung says that mitigation
options are not applied and refuses the verbs that need the IBM stack, naming
the next rung in the message.

**The program you run is plain Qiskit.** `qwl` is a compiler. `qwl run` hides
that for the first hour; `qwl show` reveals it when the reader is ready. The
generated script does not import QWL.

**Nothing is paid for until it is used.** The package itself needs PyYAML and
jsonschema. A Bell workload needs `qiskit` and `qiskit-aer`. The IBM client,
samplomatic, QRMI and the catalog client are needed only by workloads that use
them, and `qwl plan` lists exactly which.

**What validates is what runs.** The check of a circuit and the code written
for it come from one traversal, option names are checked against a list taken
from the primitives themselves, and the page that edits a workload applies the
validator's rules (section 9). A second description of the language that could
drift from the first is avoided wherever one can be generated from the other.

**Spending is a step of its own.** Validating, drawing, simulating and
planning are free and contact nobody. A run on a QPU is tied to a plan that
was shown, by a code that changes when the workload does (section 7).

**A workload never holds a secret.** The schema has no key for a token.
Credentials come from a saved account or from an environment variable that the
workload names.

## 4. The language

SPEC.md defines every construct. This section says what each part is for and
why it has its form.

### 4.1 A document

```yaml
qwl: "0.3"
name: bell
target:
  seed: 37
circuits:
  bell:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
      - measure_all
tasks:
  readout:
    sample: bell
    shots: 1024
outputs:
  histogram: ${tasks.readout.counts}
```

| Section | Says | Side |
|---|---|---|
| `circuits` | The quantum circuits | what |
| `observables` | Operators to take expectation values of | what |
| `tasks` | What to do with them; each task is one verb | what |
| `outputs` | Which values are the result | what |
| `inputs` | Named values a run can be given from outside | what |
| `target` | The quantum side: simulator or QPU, and how jobs are submitted | where |
| `runtime` | The classical side: this machine, Slurm, or a managed workflow | where |

Circuits, observables, tasks and inputs are mappings from a name to a
definition. Because they are mappings, a profile changes one field of one task
by naming it, with no special rule for lists.

The loader is strict where YAML is lax. An unknown key is an error, with a
suggestion when a known key is close. A key written twice in one mapping is an
error; YAML would keep the last one without a word. A number such as `1e-6`
is read as a number. Top-level keys that start with `x-` are the user's.

### 4.2 Circuits

A circuit has one source. Four of them name no programming language: inline
`ops`, OpenQASM (`qasm3`, `qasm_file`), a `qpy_file`, and Qiskit's circuit
`library`. The fifth, `python: module:function`, names one.

Inline `ops` are the form the rest of the system understands, so they carry
most of the design.

* **Roles are written, not positional.** `- rz(theta/2): 0` puts the angle in
  the gate's parentheses, as OpenQASM does, and the qubit after the colon.
  `- measure: {0: 0}` says which qubit goes to which classical bit. In a list
  such as `[ry, 0.9, 0]` one number is an angle and the other a qubit, and
  only the reader's memory says which.
* **The gates are Qiskit's.** Each name is both a standard gate and a
  `QuantumCircuit` method, so an op becomes one call. The table of gates
  (name, number of parameters, number of qubits) is static, so that validation
  works where Qiskit is not installed.
* **Sizes are a number or named registers.** `qubits: 3`, or
  `qubits: {data: 3, anc: 2}`, and bits are then written `data[0]`. A size may
  come from an input (`qubits: ${inputs.n}`), and the operations are then
  checked against the number the input holds.
* **Parameters are declared.** A circuit lists its parameters, single ones and
  vectors, and angles are expressions over them (`theta/2`, `pi/4`). A
  declared parameter that no gate uses is an error, as is an undeclared name
  in an angle.
* **Feedback within a shot is written in the circuit**: mid-circuit `measure`,
  `if` with `then` and `else`, `reset`, `for`, `while`. Feedback between jobs
  is a task (4.6). The two are different things on the hardware and stay
  different in the language.
* **Boxes** come from a circuit's `boxing` settings or are written by hand as
  `box` ops, for twirling and noise injection with samplomatic.
* **The way out is explicit.** `instruction: {python: ...}` places any other
  instruction, and an OpenQASM 3 or `python` source covers what `ops` do not
  express, such as classical expressions in a circuit.

Circuits from the other sources are not inspected. Checks that need a
circuit's parameters or width apply to `ops` circuits only.

### 4.3 Observables

Inline as dense `paulis` (label to coefficient) or `sparse` terms, from a JSON
`file`, or from `python`. The JSON form is also what QWL writes when it hands
an observable to an external program, so a Hamiltonian can come from any tool
and go to any solver.

### 4.4 The ten verbs

| Verb | Does | Runs on |
|---|---|---|
| `sample` | Measure circuits; histograms and bitstrings | simulator or QPU |
| `estimate` | Expectation values of observables | simulator or QPU |
| `execute` | Run a program exactly as written, through the Executor | device simulator or QPU |
| `learn_noise` | Learn layer noise models | device simulator or QPU |
| `calibrate` | Ask for a recalibration inside a session | QPU |
| `minimize` | Variational optimization over an estimator | simulator or QPU |
| `compute` | Call a function of the user's | classical |
| `launch` | Start an external program, optionally under MPI | classical |
| `invoke` | Call a catalog function or an uploaded managed workflow | IBM Quantum Platform |
| `repeat` | Run a group of tasks in a loop until a condition holds | — |

The first six are the quantum verbs. `sample`, `estimate` and `execute` are
IBM's three primitives, the Sampler, the Estimator and the Executor;
`learn_noise` is noise learning; `minimize` is an optimizer loop over the
Estimator. `execute` exists beside `sample` because directed
execution is a different contract: the program runs as written, with twirling
and noise injection the workload controls, where the Sampler and Estimator
apply their own.

The classical verbs differ in what they hand over. `compute` passes live
objects to a function in the same process. `launch` starts any program and
exchanges files, standard input and JSON on standard output, so the program
can be in any language and can run under MPI. `invoke` calls something that
runs at IBM.

`defaults` gives `shots`, `precision` and `options` to every task of a verb,
so that a workload with ten `estimate` tasks states its options once. A task's
own values win.

### 4.5 Binding and sweeps

`bind` gives values to a circuit's parameters. A value is a number, a list, or
a range (`{from: 0, to: pi, points: 21}`); numbers may be written with `pi`.
When several parameters are swept, `sweep: together` advances them in step and
`sweep: grid` forms every combination. The result has the sweep's shape: a
list for one swept parameter, a list of lists for a grid of two.

### 4.6 Feedback between jobs: `repeat`

From `examples/10-diagonalization.qwl.yaml`:

```yaml
tasks:
  refine:
    repeat:
      sample:
        sample: evolve
        bind: {k: "${loop.index}"}
        shots: ${inputs.shots}
      solve:
        compute: {python: "lib.ising:merge_and_solve"}
        args:
          samples: ${tasks.sample.samples}
          hamiltonian: ${observables.hamiltonian}
          prior: ${loop.state.bitstrings}
    max_iterations: 8
    state: {bitstrings: null}
    update:
      bitstrings: ${tasks.solve.result.bitstrings}
    until: {change_in: "${tasks.solve.result.energy}", below: "${inputs.tol}"}
```

The body is a mapping of tasks, ordered by their references as top-level tasks
are. Four decisions shape it:

* **An upper bound is required.** `max_iterations` has no default, so a loop
  that uses QPU time always states its worst case.
* **State is explicit.** A value from the previous iteration is carried in
  `state` and replaced by `update`, whose right-hand sides are all evaluated
  before any is assigned. An inner task cannot refer to one that runs later in
  the same iteration.
* **Stopping is the language's job.** `until` is a reference to a true value,
  a comparison (`{value: ..., below: ...}`), or `{change_in: ..., below: ...}`
  for "it has settled". The solver need not compute its own convergence flag,
  and the loop reports `converged`.
* **Repeats nest**, and every completed iteration is checkpointed (5.5).

### 4.7 References

```
ref := "${" root ( "." name | "[" integer "]" | "['" text "']" )* "}"
```

with roots `inputs`, `tasks`, `circuits`, `observables`, `target`, `loop`,
`task` and `env`.

* **A reference selects and never calls.** There is no expression language in
  it, so a reference cannot do work, and the validator can follow every one.
* **Whole or inside text.** A string that is exactly one reference takes the
  value with its type. Inside a longer string it becomes text, which is what a
  file path or a command argument needs: `"--bits=${task.dir}/bits.npy"`.
* **Resolved when the workload runs**, not when it is compiled, so one
  compiled script serves every value of its inputs.
* **A reference to a task is a dependency.** That is the whole ordering rule.

The price of `${...}` is one YAML habit: inside a flow collection (`{...}`,
`[...]`) a reference must be quoted. The loader recognizes the mistake and
says so.

### 4.8 Inputs and profiles

`inputs` are the values a run may be given from outside (`--set name=value`),
each with a default and, where wanted, a declared type. A number may be
written as a constant expression (`pi/3`). An input's value has to suit every
place that uses it, and the validator checks that with the values the run
has, so `--set shots=0` is refused before anything runs. Inputs are the only
thing about a run that changes without the document changing.

A profile is a partial document merged on top of a workload (`-f profile`).
Mappings merge key by key; any other value replaces the base value; `null`
removes a key; and under `target`, naming a `backend` removes an inherited
`simulator` and the other way round, so a profile says what it wants and not
what to delete. The intended split is that the workload file describes the
experiment and runs on the ideal simulator as it stands, and profiles hold
everything about where it runs: backend, runtime, partitions, problem size,
per-task resources, hardware-only options. `--backend` and `--simulator` are
one-line profiles.

### 4.9 Target: the quantum side

| Target | Written as | Uses | Needs |
|---|---|---|---|
| Ideal simulator | nothing | Qiskit's reference primitives: Aer for samples, exact statevector estimates | `qiskit`, `qiskit-aer` |
| Device simulator | `simulator: FakeManilaV2`, or `aer` | The IBM primitives in local testing mode | plus `qiskit-ibm-runtime`, `samplomatic` |
| IBM backend | `backend: ibm_kingston`, or `least_busy` | The IBM primitives on a QPU, or QRMI on a cluster | plus an account |

The ideal simulator is the default because it is the lightest to install and
gives a first-time reader clean numbers. It accepts `options` and `precision`,
applies nothing, and says so once. Rejecting them would mean that a document
has to lose its options to run locally, which is two documents; the rule is
that one file moves unchanged. What it cannot do at all (`execute`,
`learn_noise`, `calibrate`, dry runs) it refuses, naming the device simulator.

The device simulator exists so that twirling, mitigation settings, the
Executor and noise learning can be rehearsed before QPU time is spent. A fake
backend carries a real coupling map, gate durations and a noise model.

Other parts of `target`:

* **`seed`** seeds transpilation everywhere and sampling on a local simulator,
  so that a tutorial can print the histogram the reader will get. A run of a
  document without one chooses a seed, records it and prints it, so any
  simulator run can be repeated with `--seed`.
* **`mode`** is `job`, `batch` or `session`, shared by all quantum tasks of a
  process. In batch mode, independent tasks submit before any waits.
* **A dry run is a different kind of outcome.** IBM validates and prices the
  job and returns mock data. So a dry-run task reports its usage and no
  measurement outputs, tasks that need its results are not run, and the
  workload prints a usage report instead of `outputs`. Nothing from a dry run
  can be mistaken for a result.
* **`account`** names a saved account or the environment variable that holds
  the key.

### 4.10 Runtime: the classical side

* **`client`** (the default): one process, wherever it is started.
* **`slurm`**: the compiler writes job files. `coupling: tight` is the
  accelerator style, one allocation that holds the CPUs and the QPU and runs
  the whole workload, with data passed in memory. `coupling: loose` is the
  workflow style, one job per top-level task, chained by dependencies, with
  data passed through the state directory. The QPU is reached through the
  site's QRMI (`qpu_access: qrmi`) or through IBM's cloud client.
* **`managed_workflow`**: the compiler writes an entrypoint and a deploy
  script for IBM's managed-workflow service, which then schedules the compute.

`resources` on a `compute` or `launch` task (CPUs, memory, GPUs, nodes, MPI
tasks, walltime) are requests to a scheduler. The client runtime ignores them,
with a note, so the same task description serves a laptop and a cluster.

## 5. The compiler

### 5.1 Stages

```
workload.qwl.yaml   profiles (-f)   --set   --backend / --simulator
        \               |             |            /
         +---------- loader ----------+-----------+     the effective document
                        |
                 schema (shape)                         keys, types, one source, one verb
                        |
                validate (meaning)                      references, shapes, capabilities, placement
                        |
                    Analysis  ------------+-------------------+
                        |                 |                   |
                     codegen           targets              report
                   workload.py     job.sbatch, submit.sh   --json, plan,
                                   entrypoint, plan.txt    approval code
```

| Module | Job |
|---|---|
| `loader` | Read YAML or JSON, refuse duplicate keys, merge profiles, apply input overrides, build the internal model |
| `schema` | The JSON Schema of a document as its author writes it; also published as `schema/qwl-0.3.schema.json` for editors |
| `refs` | The grammar of references and of angle expressions, and their lowering to Python |
| `gates` | The static table of gates |
| `circuits` | Check inline `ops` and lower them to `QuantumCircuit` calls |
| `validate` | Everything that needs more than shape: references, result shapes, parameters, options, target and placement rules |
| `codegen` | Lower the analyzed workload to one Python script |
| `targets` | The files around the script: Slurm jobs, the managed-workflow bundle, requirements, the plan |
| `report` | Machine-readable accounts of a workload, and the approval code |
| `build` | Build every circuit in a process of its own, write each in a canonical form for the approval code, and save them for the run a plan approves |
| `preflight` | Checks of the classical side (packages, functions, arguments, programs); copied into the generated script |
| `runs` | One directory per run, and which run `--resume` continues; copied into the generated script |
| `pretty` | Terminal rendering of outputs: histograms as bars |
| `agent`, `mcp_server` | What an agent can do with a workload, and the server that offers it (section 8) |
| `ibm` | Read-only questions to IBM, run in a process of their own |
| `slurm_run`, `standin` | Running a Slurm workload from one command, and a stand-in for Slurm (5.7) |
| `cli` | The commands |

### 5.2 Validation

Two passes. The first is the schema: keys, types, required fields, one source
per circuit and observable, one verb per task. The second runs only when the
first is clean, and checks meaning:

* every reference resolves, to an output that the verb publishes, indexed the
  way that output is shaped;
* gates exist and have the right number of angles and qubits; bits and
  registers are in range, also when an input sets the size; a register is
  measured into a register of the same size; every declared parameter is used;
* `bind` covers exactly the circuit's parameters; ranges are well formed;
  parameters swept together have the same number of points;
* a sampled circuit has measurements; an observable has the circuit's width;
* option names and enumerated values exist in the primitive;
* the target can do what the tasks ask, and the runtime can place them.

Three choices are worth stating.

**One traversal checks a circuit and writes its code.** `circuits` walks the
`ops` once and produces both the list of problems and the Python lines, so the
validator cannot accept something the generator writes differently.

**Options are checked against a snapshot.** `src/qwl/data/options.json`
records, for the installed version of `qiskit-ibm-runtime`, every option of
every primitive with its type, choices, limits and default.
`tools/snapshot_options.py` regenerates it. A new option therefore validates
after a regeneration, with no change to the language, and validation works
where the IBM client is not installed. Where it is installed, its own option
models check types and ranges as well.

**Every finding is written to be repaired from.** It names a place and, where
there is one, the fix: "unknown gate 'cnot'. Did you mean 'cx'?". `--json`
returns the findings as data, each with `where` and `message`. This serves a
person at a terminal and an agent equally (section 8).

Validation makes a workload stricter than Qiskit would at the points where
Qiskit fails late or unclearly. A register measured into one of another size,
for example, is refused with both sizes named; Qiskit reports a "register size
error" that names neither. SPEC.md section 13 lists the checks, and the few
that are known to be missing.

### 5.3 The generated script

`workload.py` follows Qiskit's pattern of map, optimize, execute and
post-process: circuits and observables are built, compiled for the target, the
quantum tasks run, the classical tasks follow. It has one function per task
and one driver that orders them. It imports Qiskit packages and nothing of
QWL.

That last property is the reason QWL is a compiler. On a cluster or in a
managed workflow, the thing that runs has to exist as a file on someone else's
machine. A plain Qiskit script can be read, reviewed, pinned to package
versions and run where QWL is not installed. It is also the teaching device:
`qwl show` prints the Qiskit that a workload becomes.

One generator serves the three kinds of target. The differences are confined
to where the backend comes from and which primitive classes are imported:
Qiskit's reference primitives for the ideal simulator, the IBM primitives for
a device simulator or a QPU, QRMI's for a QPU reached from a cluster.

Circuits are built, compiled and boxed on first use and cached for the
process. If any task to run is a quantum task, the batch or session is opened
once and shared.

### 5.4 Before anything is submitted

The script checks that the program of every `launch` task and the MPI launcher
it needs can be found, and that the installed IBM client is recent enough. A
missing solver stops the run before QPU time is spent, not after.

### 5.5 State and recovery

A hybrid workload waits on a queue, runs for hours and is interrupted. The
design assumes that, and keeps enough on disk to go on without paying twice.

Every run has a state directory of its own, `.qwl/<name>/runs/<run id>`, and
`.qwl/<name>/latest` points at the newest. It holds:

| File | Written | For |
|---|---|---|
| `<task>.pkl` | when a top-level task finishes | `--task`, `--resume`, and other Slurm jobs |
| `<task>.job.json` | after a job is submitted, before waiting | fetching the job again by its ID |
| `<repeat>.loop.pkl` | after each iteration | continuing a loop |
| `<task>.evals.jsonl` | as each evaluation of a `minimize` completes | answering the optimizer from the record when a run is continued |
| `backend.json` | on connecting to an IBM backend | staying on the machine `least_busy` chose |
| `fingerprint` | at start | never continuing a run of another version of the workload or of other inputs |
| `run.json` | at start and at the end | the run record: ID, times, status, target, inputs, seed |
| `events.jsonl` | as things happen | a timestamped record of the run |
| `outputs.json`, `dry-run.json` | at the end | the result, or the usage report |

The rules that follow from it:

* **The job ID is recorded before the wait.** A run that dies while its job is
  queued can fetch that job instead of submitting another.
* **`--resume`** skips finished tasks, continues a `repeat` after its last
  completed iteration at any nesting depth, and re-attaches to a recorded job.
* **`--detach`** submits and stops. IBM's queue can hold a job for hours, and
  not every machine keeps a process alive that long. A later
  `--resume --detach` fetches the job, and carries on to the end or to the
  next job it would wait for. No job is submitted twice.
* **A job stays at IBM when its script stops.** QRMI's job handle would stop a
  job when the process lets go of it; the generated script turns that off, so
  that the cluster path can stop and go on as the cloud path can.
* **One directory per run, found again by a fingerprint.** An earlier design
  kept one directory per workload, which could resume but let each run
  replace the last one's results, and refused a run of an edited document. Now
  every run has its own directory and record, nothing is replaced, and
  `--resume` finds the run to continue by the fingerprint of the document and
  its inputs, or is given the run's ID.
* **Writes are atomic**, and the outputs are strict JSON: a NaN is written as
  `null`, with a note.

The pickles are a private format between runs of the same generated script. A
state directory from an untrusted source should not be loaded.

`qwl compile` and `qwl run` also write `workload.json`, the effective document
after profiles and `--set`, and `plan.txt`, so a build records what it was
built from.

`qwl submit` and `qwl collect` wrap the same mechanism for one-off runs:
`submit` gives each run a folder and an ID and returns at once, and `collect`
asks IBM about the job, fetches a finished result, and submits the workload's
next job if it has one.

### 5.6 Deployment files

For `runtime: slurm` the compiler writes `job.sbatch` (tight coupling) or one
`<task>.sbatch` per task with a `submit.sh` that chains them (loose coupling).
The allocation of a tight job takes the largest request of any task for each
resource and the sum of their walltimes. Only jobs that contain a quantum task
request the QPU. For `runtime: managed_workflow` it writes an entrypoint, the
files to upload and a `deploy.py`. Section 6 shows a full example.

### 5.7 The Slurm stand-in

`qwl slurm-standin DIR` writes `sbatch`, `srun`, `squeue`, `sacct` and
`scancel` that run the generated job files on one machine, as Slurm and the
QRMI plugin would: directives, output files, dependencies, time limits, and
the variables QRMI reads. Nothing in a workload, a profile or a generated file
says which one it meets. So the cluster path can be tried, by a person or an
agent, without a cluster, and the switch to a real one is which `sbatch` is on
`PATH`. `qwl run` on a Slurm workload uses the real `sbatch` where there is
one and the stand-in where there is not. It is not Slurm, and says so.

### 5.8 Installing as much as the job needs

| Install | Adds | Enough for |
|---|---|---|
| `pip install .` | PyYAML, jsonschema | `validate`, `plan`, `compile` |
| `.[ideal]` | Qiskit, Aer | the ideal simulator |
| `.[ibm]` | the IBM primitives, samplomatic, noise learning, the catalog client | device simulators and IBM backends |
| `.[hpc]` | QRMI | a QPU reached from a Slurm cluster |

The compiler imports none of the extras. A machine that only builds job files
for a cluster needs the first line.

## 6. From a laptop to an IBM QPU plus HPC

Nothing in the workload changes. For the closed loop of
`examples/10-diagonalization.qwl.yaml` (sample, diagonalize in the sampled
subspace, feed the bitstrings back, stop when the energy settles), the whole
difference is `examples/profiles/ibm-hpc.yaml`:

```yaml
target:
  backend: ibm_kingston

inputs:
  sites: 24
  shots: 20000

runtime:
  type: slurm
  coupling: tight
  qpu_access: qrmi
  qpu: [ibm_kingston]
  partition: hybrid
  venv: $HOME/.venvs/qwl
  state_dir: /scratch/$USER/qwl/diagonalization
  resources:
    walltime: 4h

tasks:
  refine:
    repeat:
      solve:
        resources: {cpus: 48, memory: 180G}
```

`qwl compile ... -f profiles/ibm-hpc.yaml` then writes `workload.py`,
`requirements.txt`, `plan.txt`, `workload.json` and:

```bash
#!/bin/bash
#SBATCH --job-name=diagonalization
#SBATCH --output=diagonalization-%j.out
#SBATCH --partition=hybrid
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=48
#SBATCH --mem=180G
#SBATCH --time=04:00:00
#SBATCH --qpu=ibm_kingston

set -euo pipefail
source $HOME/.venvs/qwl/bin/activate
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")}"

python workload.py "$@"
```

The generated script differs from the laptop build in three places: the
backend comes from `QRMIService().resource('ibm_kingston')` instead of a
simulator, `Sampler` is QRMI's `ExecutorSampler` instead of Qiskit's reference
sampler, and each job's ID is recorded in the state directory when it is
submitted.

**Who schedules what, and how the samples reach the solver.**

| Stage | Laptop | `ibm-hpc.yaml` (one allocation) | `ibm-hpc-pipeline.yaml` (one job per task) |
|---|---|---|---|
| Start | Your shell | Slurm grants one allocation: 48 cores plus the QPU resource named by `--qpu` | `submit.sh` submits three jobs chained with `--dependency=afterok`; Slurm starts each when its predecessor succeeds |
| Order of tasks | The driver (`workload.py`), from the references | The same driver, inside the allocation | Slurm, from the dependencies the compiler derived from the same references |
| Quantum sampling | The simulator, in the driver process | The driver submits through QRMI; IBM's service queues and runs the job on the QPU; the driver waits | The same, in the `sample` job, the only one that requests the QPU |
| Classical solve | A function call in the driver | A function call in the driver, on the allocation's 48 cores | `srun -n 128` starts the solver across four nodes in its own job |
| How samples get there | A `BitArray` passed as an argument | A `BitArray` passed as an argument; no file is involved | The `sample` job saves its result in the state directory on the shared file system; the solver job writes `bits.npy` from it and passes the path on the command line; the solver prints JSON, which becomes the task result |
| If interrupted | `qwl run --resume` | `sbatch job.sbatch --resume` continues after the last finished iteration | Resubmit the failed job; finished jobs' results are in the state directory |

A third profile, `ibm-managed.yaml`, moves the classical side to IBM's managed
workflow service instead: IBM schedules the compute profile, the driver runs
there, and data stays in memory as in the single-allocation case.

## 7. Spending QPU time

Everything up to a plan is free and contacts nobody, or only reads. A run on a
QPU costs money and cannot be undone. The design keeps the two apart.

**A plan has a code.** For an IBM backend, `qwl plan` ends with an approval
code: twelve characters derived from what would run: the effective document
(the workload with its profiles, inputs and target), every circuit as it is
built, and the contents of the files the workload names. Change any of them
and the code changes. The plan saves the built circuits, and the approved run
is given those circuits; it does not build its own.

**A hardware run needs that plan.** At a terminal, `qwl run` on an IBM backend
prints the plan and asks for a yes. Anywhere else, a script or an agent's
shell, it needs `--approve CODE` and refuses if the workload, inputs or
backend have changed since the plan. The agent tool `qwl_submit` makes the
same check. Simulators and dry runs need neither.

**A dry run prices before a run spends.** IBM compiles the job for the machine
and estimates its usage without QPU time. It also catches what simulators
accept and the machine refuses.

**What the code does and does not show.** It stops a changed workload from
being submitted under an old approval. It cannot prove that a person read the
plan, and it does not stop someone from running the generated script directly.
So it is one of four layers when an agent is involved, and AGENTS-SETUP.md
describes all four: submission is off unless the person who starts the server
turns it on; the plan binds the submission; the skill tells the agent to wait
for an explicit yes, once for each run; and the agent platform's own approval
rule on the submitting tool is the one enforced outside the model.

**Credentials.** A workload names an account or an environment variable, never
a key. `qwl status` reports whether credentials are present and well formed
without printing them. The skill forbids an agent to read them, even to
diagnose a problem.

## 8. A language an agent can write

A declarative workload is a good thing for a language model to produce. It is
short, it has one way to say each thing, and it can be checked completely
before anything runs, which free-form Qiskit code cannot. So QWL doubles as
the step between a request in English and a run on hardware.

The design decisions that follow from treating the model as a writer of the
language:

* **Errors are written to be repaired from** (5.2). The plain names of
  section 3 pay off here too: a model guesses `values` and `from`/`to`/`points`
  more reliably than library spellings.
* **The model learns from a short card.** The reference is too long to hand to
  an agent. `qwl card` is a few hundred lines of rules, worked requests and
  common mistakes, and every example on it is validated and run by the tests.
* **The operations are plain functions.** `agent` holds what an agent can do
  with a workload, as functions from plain data to plain data. The MCP server,
  the command line and Python all call the same ones.
* **Fifteen tools, one of which can spend.** `qwl_card`, `qwl_status`,
  `qwl_validate`, `qwl_draw`, `qwl_code`, `qwl_plot`, `qwl_simulate`,
  `qwl_plan`, `qwl_backends`, `qwl_dry_run`, `qwl_submit`, `qwl_templates`,
  `qwl_collect`, `qwl_course` and `qwl_course_step`. Only `qwl_submit` uses QPU
  time, and section 7 says what it needs.
* **Nothing waits on the queue.** `qwl_submit` returns a run ID and the IBM
  job ID at once, and `qwl_collect` asks later. An agent's turn does not have
  to outlast IBM's queue.
* **The tools cover what a workload needs, and stop there.** That includes one
  read-only question about the world, `qwl_backends` (which machines the
  account can use and how busy each is), because choosing a target is part of
  planning and because an agent told to keep all IBM contact inside the tools
  must find the answer there. It does not include being a general IBM Quantum
  client. The language's own form of the same need is `backend: least_busy`.
* **The procedure is a file.** `skill/quantum-workload/SKILL.md` is the order
  of work (learn the card, write, validate, simulate, show, plan, dry run,
  wait for a yes, submit, collect) and the rules. It is a plain document, so
  any agent that can read instructions can follow it.

The server is small, has no dependency beyond the package, and is not specific
to one vendor's agent: it speaks the Model Context Protocol over standard
input and output. An agent that has a terminal and no MCP client, such as
Claude in a cloud session, uses the command line, which makes the same checks.

### 8.1 The parts, with Claude Code

How the package, the skill and the bench sit around a Claude Code session in
the cloud, which is the arrangement that has been used most. Solid arrows are
what happens in a request; dashed arrows are what is set up beforehand or
happens only sometimes.

```mermaid
flowchart TB
  you(["You, in the Claude app"])

  env["Cloud environment:<br/>what every session starts with<br/>setup script: installs qwl, saves the skill<br/>variables: the IBM key<br/>network: the four IBM hosts"]

  subgraph session["Claude Code session: a Linux machine with a shell"]
    claude["Claude"]
    skill["skill/quantum-workload/SKILL.md<br/>the order of work, and the rules"]
    workload["workload.qwl.yaml<br/>and profiles"]

    subgraph pkg["The qwl package"]
      cli["cli<br/>the qwl commands"]
      mcp["mcp_server<br/>the same operations as fifteen tools"]
      agent["agent<br/>validate, draw, code, plot, simulate, plan,<br/>dry run, submit, collect, status"]
      card["data/card.md<br/>the language card"]
      loader["loader<br/>document, profiles, inputs"]
      schema["schema<br/>shape"]
      validate["validate<br/>meaning<br/>with refs, gates, circuits"]
      codegen["codegen<br/>the Qiskit script"]
      targets["targets<br/>job files, the plan"]
      report["report<br/>JSON, the approval code"]
      ibmq["ibm<br/>read-only questions,<br/>in a process of its own"]
    end

    script["workload.py<br/>imports Qiskit, nothing of QWL"]
    runs[("Run records<br/>run ID, IBM job ID")]
  end

  subgraph bench["Workload bench: a Claude artifact"]
    page["tools/bench/index.html<br/>the circuit drawn, controls, YAML"]
    store[("workloads and edits<br/>one entry per workload")]
  end

  sims["Simulators<br/>ideal, fake backends, Aer"]
  ibm["IBM Quantum<br/>the account, the QPUs"]
  others(["Other agents<br/>with an MCP client"])

  you -- "asks in English, reads the plan,<br/>says yes to each hardware run" --> claude
  you -- "sees a workload,<br/>changes it, Send" --> page

  env -.-> session

  claude -- "follows" --> skill
  claude -- "qwl card" --> card
  claude -- "writes" --> workload
  claude -- "runs commands" --> cli
  others -.-> mcp

  cli --> agent
  mcp --> agent
  cli --> loader
  agent --> loader
  workload --> loader
  loader --> schema --> validate
  validate --> codegen
  validate --> targets
  validate --> report
  codegen --> script
  agent --> runs
  agent --> ibmq

  script -- "simulate, run" --> sims
  script -- "dry run, and submit with<br/>the plan's approval code" --> ibm
  ibmq -- "which backends, how busy" --> ibm

  page <--> store
  claude -- "stores each version,<br/>applies each edit" --> store
  page -. "Send wakes the session" .-> claude
  schema -. "catalog.js builds the page's<br/>fields, options and gates" .-> page
```

Read it as one request:

1. **Before the session.** The environment's setup script installs the package
   and saves the skill, so a new session has both. The IBM key is a variable
   of the environment. The skill forbids Claude to read it; `qwl status` says
   whether it is there.
2. **Writing.** Claude follows the skill, learns the language from
   `qwl card`, and writes a workload file.
3. **Checking, for nothing.** `qwl validate`, `qwl draw` and `qwl run` on a
   simulator go through the loader, the schema and the validator to one
   generated script, which imports Qiskit and nothing of QWL.
4. **Planning.** `qwl plan` shows what would run and ends with an approval
   code. `qwl backends` asks IBM which machines the account can use; the `ibm`
   module asks, in a process of its own, and only reads.
5. **Spending.** After your yes, `qwl submit --approve CODE` sends the job,
   records the run ID and the IBM job ID, and stops. `qwl collect` fetches the
   result later. Nothing waits on IBM's queue.
6. **The bench, beside all of this.** Claude stores each version of a workload
   for the page. What you change there comes back as an edit: Send wakes the
   session, and Claude applies it to the file, validates and simulates it, and
   stores the new version. The page runs nothing, and an edit is never
   approval.

An agent with an MCP client reaches the same operations through `mcp_server`
instead of the command line. Not drawn: the Slurm side (`slurm_run`,
`standin`, and the job files `targets` writes), which section 6 covers, and
`pretty`, which draws histograms in the terminal.

## 9. The workload bench

The bench is a page where a person sees a workload (its circuit drawn, its
tasks, target, observables and YAML) and changes it with controls instead of
editing YAML. It lives in `tools/bench/` and runs as a Claude artifact. Beside
it, `preview.js` draws one workload as a single picture, with no artifact
needed.

Its design follows from one constraint and one promise.

**The constraint: the page never runs anything.** It changes values in a
draft. Validation by QWL, simulation and every run happen elsewhere, through
the agent. An edit sent from the page is a change to a file. It is never
approval for a hardware run, which still takes the plan, the code and the
person's yes.

**The promise: whatever the page lets you send validates, and whatever
validates, the page lets you send.** The page therefore carries the
validator's rules, and three mechanisms keep the two from drifting:

* **A generated catalog.** The page does not list QWL's fields, the
  primitives' options or the gates by hand. `catalog.js` builds them into the
  page from the schema, the options snapshot and the table of gates, and
  `catalog.js --check` fails when the page is behind.
* **A comparison in the test.** Thousands of single edits and target variants
  are given both to the page's checks and to `qwl validate` from `src/`, and
  the two must agree on every one, in both directions.
* **A change that would leave a problem is not made.** For an edit to a
  circuit's gates, the page works out the workload as it would be, runs its
  checks, and refuses the change when a problem appears that was not there
  before, with that problem as the reason. A problem that was already there
  does not block other changes.

Other decisions:

* **Every workload reads back unchanged.** A workload shown and not edited
  gives the same document, with its keys in the order of the file.
* **A bad value is refused where it is typed**, with what to type instead.
* **Parameters follow the gates.** The validator refuses a parameter that no
  gate uses. So removing the last gate that uses one removes the parameter and
  the values tasks give it, and typing a new name in an angle offers to make
  it a parameter, with a value in every task that runs the circuit.
* **The YAML shows whose word each key is.** A key that is a word of QWL is
  bold, a name the workload gives is underlined, and a key that belongs to
  Qiskit or to a function is plain. The page takes this from the schema
  through the catalog, and the test respells every key and asks `qwl validate`
  whether it mattered. The marks are not part of the text that is copied,
  compared or sent.
* **Two collections of stored data.** `workloads/<name>` is what the agent
  last wrote, with a version that counts up. `edits/<name>` is what the person
  sent, with the version it was based on and a status: `pending`, then
  `applied` or `rejected`. The store returns mappings with their keys sorted,
  and in a workload the order of named registers and of grid-sweep parameters
  matters, so the workload is also stored as one piece of JSON text.
* **The round trip goes through the agent.** Send saves the edit and wakes the
  conversation that made the bench. The agent writes the edit to the workload
  file, validates and simulates it, stores the new version and marks the edit.
  The skill carries these steps, so any session with the skill can do them.
* **One file, usable on a phone.** The page is a single HTML file. Nothing
  scrolls sideways at phone width, every control is labeled and at least
  44 px tall, and it works in light and dark.

What the page does not edit is listed in its README. The largest piece is what
is inside an `if`, a loop or a box, which is shown and moves as a whole.

## 10. How the design is verified

A design that says "checked before it runs" has to say how it is itself
checked, and what has not been.

**Three levels of evidence.** SPEC.md section 15 gives every capability one
of them, and is the place to look for a particular construct.

* **Run**: the generated code was executed on a local simulator by the test
  suite.
* **Stand-in**: the logic was exercised with a substitute in place of an IBM
  job, IBM's service or Slurm.
* **Generated**: the code was built from the signatures of the installed
  packages and syntax-checked, and not executed, because it needs credentials,
  hardware, a cluster or a service.

**The test suite** (`pytest tests`) has these parts:

| File | Covers |
|---|---|
| `test_qwl.py` | The language and the compiler: every example except the catalog call, both simulator targets, sweeps, feed-forward, the Executor, noise learning, `repeat` with each kind of `until`, nested and resumed, the fingerprint, the preflight, hand-off to external programs, and the validator's rules with documents that break them |
| `test_agent.py` | The agent operations and the server, driven by the official MCP client library; runs that are followed, interrupted and resumed; the approval code; and that the skill, the setup guide and the server name the same tools |
| `test_standin.py` | The Slurm stand-in, and the generated Slurm files run unchanged through it |
| `test_tutorials.py` | Every workload printed in a tutorial is valid and gives what the text says it gives |
| `test_approval.py` | What the approval code covers, circuits that change between builds, the plan's check against a machine's `Target` (made in the test), and that an approved run is given the circuits of its plan |
| `test_preflight.py` | Missing packages, misspelled functions and arguments that do not fit are found before any task runs, also as a Slurm job |
| `test_expect.py` | `expect`: its static checks, its evaluation after a run, and the hardware plan that is refused when the simulation failed |
| `test_resume.py` | An interrupted `minimize` and an interrupted iteration of a `repeat` are continued without evaluating, or paying, twice |

The tests never reach IBM: `conftest.py` hides the machine's IBM key and sends
any network attempt to a port nobody listens on.

**Stand-ins where the real thing cannot be in a test.** A script built for an
IBM backend is run whole against a stand-in for IBM's service around a
simulated device: it submits, stops without waiting and collects the same job
later. The Slurm files run through the stand-in of 5.7.

**The bench has its own test.** `tools/bench/test/run.js` drives the page in
Chromium with a stand-in for the artifact runtime: reading back, every editor,
Send, phone layout, and the comparison with `qwl validate` of section 9.
`mutants.js` then breaks the page on purpose, several hundred ways, one at a
time, and each break has to be caught by the check written for it. A check
that cannot fail is not counted as a check.

**On IBM hardware.** `sample` and `estimate` have run in job mode, including
an estimate with readout mitigation and twirling, a circuit with mid-circuit
measurement and feed-forward, submission without waiting with collection
later, and the QRMI path with the stand-in in Slurm's place, up to the closed
loop of the diagonalization example. Agents have written valid workloads from
the card, repaired broken ones from the validator's messages, and waited for
approval before a hardware run.

**Not verified.** `execute` and the other mitigation options on hardware;
batch and session modes on hardware; anything on a real Slurm cluster or with
more than one MPI task; the Functions catalog; the managed-workflow service.
These paths are generated and syntax-checked.

## 11. Limits

**A workload is code.** A document can name any importable function and any
command (`compute`, `launch`, `python:` sources). That is what lets a solver
receive a `BitArray` or call an addon directly, and it means a workload from
an untrusted source should be read before it is run. An agent that can write
workloads can run code on its machine, as any agent with a terminal can.

**The approval code guards the tools, not the machine.** Someone, or an agent,
with a terminal and the IBM key can run the generated script directly
(section 7). A managed workflow's `deploy.py` is a generated file too: compiled
without the plan's code it refuses to run a workflow that uses QPU time, which
stops an accident, not somebody who edits the file.

**The validator does not see everything.** Circuits from OpenQASM, files, the
library and Python are not inspected. A few checks on observables and on
`initial_layout` are known to be missing; SPEC.md section 13 names them.

**Not modeled** (SPEC.md section 15 has the full list):

* a compiled driver: the workload can be free of Python, the driver cannot;
* classical expressions inside inline circuits;
* custom mitigation pipelines as a construct; the pieces exist and the
  estimators that combine them are `compute` tasks;
* fault-tolerant compilation presets;
* ceilings on resource units: a dry run reports usage and nothing enforces a
  limit;
* object stores and remote file systems;
* conditional tasks and fan-out over a list of tasks;
* shot noise on the ideal simulator's expectation values, which are exact.

## 12. Alternatives that were not taken

**An interpreter.** A program that reads the workload and carries it out is a
smaller implementation than a compiler. It was not chosen because of where
workloads end up: on a cluster or in a managed service, where a plain script
is easier to review, pin and run than an interpreter and its dependencies, and
because the generated script is how the language teaches Qiskit.

**Positional gates**, such as `[cx, 0, 1]` and `[measure, 0, 0]`. They are
compact and easy to generate. They were not chosen because the roles of the
numbers are not on the page (4.2).

**References as JSON objects**, such as `{$ref: readout.counts.0}`. They
survive YAML flow collections without quotes. They cannot sit inside a string
such as a file path or a command argument, and `.0` would mean both "index 0"
and "a key named 0".

**Results that are always lists.** If every result is indexed by parameter
point, the simplest workload has to write `counts[0]` for a circuit with no
parameters, an index the reader cannot explain from the program. Results take
the shape of the request instead (section 3).

**Rejecting `options` on the ideal simulator.** Honest, and it would make one
workload into two (4.9).

**A sandbox for classical code**, where a worker is a file inside the
workload's directory and sees only JSON. Safer, and it rules out handing live
objects to a function or calling an addon directly. QWL keeps `launch` with
files and JSON for programs, allows `compute` with live objects, and says
plainly that a workload is code.

**A second generator, for C or C++.** The language names no programming
language, so a generator that emits C++ against Qiskit's C API would need no
change to the language. It has not been built. Qiskit documents its C API as
experimental and its C transpiler as meant for circuits built through that
API, and the Executor, samplomatic and noise learning are reached through
their Python packages, so such a generator would cover a part of the language.

## 13. Versioning and extension

* `qwl: "0.3"` is required and any other value is rejected. The language is
  still being designed, so versions are not expected to read each other's
  documents.
* `x-` keys at the top level belong to the user.
* **Options are open by design.** When Qiskit adds an option, regenerating the
  snapshot makes it validate, and rebuilding the catalog brings it to the
  bench.
* **New verbs and circuit sources are additive.** A verb is a key under a
  task; a source is a key under a circuit.
* **New languages are additive.** `python` is the only language key today.
  Another would be a second key beside it, in the three places a language is
  named.
* **A second generator needs no change to the language** (section 12).
