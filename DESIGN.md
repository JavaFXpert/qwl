# Design of QWL 0.3

QWL 0.3 is one language built from two earlier ones that were designed
independently for the same brief: QWL 0.2 (the previous version of this
package) and QWork 0.1.0 (by ChatGPT). This note states the goals, the rules
the design follows, what each parent contributed, and what was left out.

## 1. Goals

1. **Complete.** Everything from one circuit and a histogram to error
   mitigation, directed execution, and quantum-centric supercomputing.
2. **Teachable.** The first program is a circuit and a task. Each further idea
   adds a few lines and runs on a laptop.
3. **As light as the job.** A feature a workload does not use costs nothing: no
   section to write, no package to install, no account.
4. **One design.** A reader who has learned one part can guess the rest.

Goals 1 and 2 pull against each other, and the two parents sat at opposite
ends. QWL 0.2 covered the ground but made a beginner meet `type`, `pubs`,
`execution`, `budget` and the IBM stack early. QWork was the better first hour
(local, exact, seeded) and stopped short of the IBM execution stack locally,
recovery and cluster deployment. The work of 0.3 was to find rules under which
the simple case and the large case are the same language.

## 2. The rules

**What and where are separate.** A workload says what to compute (`circuits`,
`observables`, `tasks`, `outputs`, `inputs`) and, in other sections, where
(`target` for the quantum side, `runtime` for the classical side). Everything
about a place lives in those two sections, so everything about a place can be
swapped by a profile. QWL 0.2 had five placement sections (`target`,
`account`, `execution`, `budget`, `transpile`); they answered one question,
"how do quantum jobs reach a machine", and are now one section.

**A task is a verb.** `readout: {sample: bell}`. The verb is the key, and its
value is what it acts on: a circuit for `sample`, an observable for `minimize`,
a function for `compute`, a command line for `launch`, a body for `repeat`.
QWL 0.2 wrote `{name: readout, type: sampler, circuit: bell}` and QWork wrote
`{id: readout, kind: sample, circuit: bell}`; both needed three keys to say one
thing. The verbs are QWork's (`sample`, `estimate`, `execute`), extended over
the rest of the language so that no task type is named after an implementation
(`python`, `command`, `function` became `compute`, `launch`, `invoke`).

**One circuit or a list, everywhere.** Every quantum verb takes one circuit
name, and its outputs are that circuit's results; or a list, and every output
is a list. There is no second field (`pubs`, `items`, `circuits`) to learn per
verb.

**Results have the shape of the request.** One circuit at one point gives one
histogram. A sweep gives results in the sweep's shape. Expectation values are
keyed by observable name. The validator knows these shapes and rejects a wrong
index before anything runs, with the fix.

**The language speaks in its own terms.** A declarative language should say
what is wanted without assuming the reader knows the libraries underneath. A
sweep is `{from: 0, to: pi, points: 21}`, not a NumPy call; several swept
parameters advance `together` or form a `grid`, not "broadcast"; results are
`values`, `std_errors` and `evaluations`, not `evs`, `stds` and `nfev`; an
input's type is `integer` or `text`, not `int` or `str`. An earlier draft of
0.3 borrowed all of those spellings from Python libraries, and they were
removed. Two things are passed through rather than modelled: settings handed
unchanged to a Qiskit or IBM interface (`options`, `transpile`, `boxing`), so
that new ones need no language change, and the raw `result` object kept beside
the named outputs.

**The language names no programming language.** Qiskit is no longer only a
Python library: its C API reaches C, C++, Fortran and Julia, and IBM's
end-to-end HPC demonstration of sample-based diagonalization is a single
compiled C++ application. A workload language for quantum-centric
supercomputing that assumed Python would be assuming away half its subject. So
every part of a workload has a form that is plain data or a plain program
(inline or OpenQASM circuits, inline or JSON observables, `launch` for
classical code, with samples and observables exchanged as text and JSON), and
where a workload does name code in one language the language is a key:
`compute: {python: ...}`, a `python:` circuit source, `requires: {python:
...}`. `13-native-solver` uses none of them and runs a C++ solver. Earlier
drafts wrote `compute: module:function`, which made Python the unstated
default.

The same rule separates the language from its compiler. This compiler emits
Python because the Python interface is the only one that covers everything the
language can say: Qiskit documents its C API as experimental and its C
transpiler as meant for circuits built through the C API, and this package
reaches the Executor, samplomatic and noise learning through their Python
packages. A second
generator emitting C++ for the subset the C API covers would be a real
addition and would need no change to the language. It has not been built.

**Order comes from references.** A task that uses another task's output runs
after it. Nothing else decides the order, at the top level or inside a
`repeat`, and under Slurm the same references become job dependencies.

**Three targets, one document.** With no target a workload runs on an ideal
simulator through Qiskit's reference primitives: exact, seeded, no IBM package,
no account. `simulator: FakeManilaV2` runs the same document through the IBM
primitives on a simulated device. `backend: ibm_kingston` runs it on a QPU.
Each rung is honest about itself: the ideal rung says that mitigation options
are not applied and refuses the verbs that need the IBM stack, naming the next
rung in the message.

**The program you run is plain Qiskit.** `qwl` is a compiler. `qwl run` hides
that for the first hour; `qwl show` reveals it when the reader is ready. The
generated script does not import QWL.

**Nothing is paid for until it is used.** The package itself needs PyYAML and
jsonschema. A Bell workload needs `qiskit` and `qiskit-aer`. The IBM client,
samplomatic, QRMI and the catalog client are needed only by workloads that use
them, and `qwl plan` lists exactly which.

## 3. The same two programs in QWork and in QWL 0.3

### A Bell sampler

QWork (`examples/bell.yaml`):

```yaml
version: qwork/v1
name: bell-pair
circuits:
  bell:
    qubits: 2
    bits: 2
    gates: [[h, 0], [cx, 0, 1], [measure, 0, 0], [measure, 1, 1]]
steps:
  - {id: readout, kind: sample, circuit: bell, shots: 1024}
outputs:
  histogram: {$ref: readout.counts.0}
```

QWL 0.3 (`examples/01-bell.qwl.yaml`):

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

Both run locally with nothing else said, and both are seeded, which is QWork's
doing: its README can print the histogram the reader will get, and now so can
this tutorial. The differences that remain are deliberate. In
`[measure, 0, 0]` one zero is a qubit and the other a classical bit, and in
`[ry, 0.9, 0]` one number is an angle and the other a qubit; `- ry(0.9): 0` and
`- measure: {0: 0}` give each role its own place. And QWork's `.0` selects the
first parameter point of a circuit that has no parameters, an index the reader
cannot explain from the program.

### A quantum-to-classical eigensolver

Three spins, open transverse-field Ising chain, J = 1, h = 0.7.

QWork (`examples/tfim.yaml`, steps and outputs):

```yaml
target: {kind: local, seed: 37}
steps:
  - {id: readout, kind: sample, circuit: trial, shots: 1024}
  - id: diagonalize
    kind: classical
    runner: process
    program: workers/project_tfim.py
    inputs:
      counts: {$ref: readout.counts.0}
      qubits: 3
      j: 1
      h: 0.7
outputs:
  ground_energy_in_subspace: {$ref: diagonalize.energy}
  sampled_dimension: {$ref: diagonalize.basis_dimension}
  histogram: {$ref: readout.counts.0}
```

QWL 0.3, the closed loop (`examples/10-diagonalization.qwl.yaml`, tasks and
outputs):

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
outputs:
  energy: ${tasks.solve.result.energy}
  subspace_dimension: ${tasks.solve.result.dimension}
  iterations: ${tasks.refine.iterations}
  converged: ${tasks.refine.converged}
```

QWork's is the better first example of the idea: two steps, one arrow, a
documented answer (−2.2206555615733703 on the states 000, 001, 110, 111) and an
honest note that it is not the ground energy. QWL's nearest equivalent is the
three-task `11-diagonalization-pipeline`. QWL's loop is the algorithm as it is
run in practice: sample, diagonalize, feed back, stop when the energy settles.
It ends at −2.7865868506743725, the exact value, with all eight states (at
three spins that is ordinary diagonalization; the example shows the plumbing).

In 0.2 this loop needed three state variables, seven solver arguments and a
solver that computed its own convergence flag. The stopping rule is now the
language's job (`until: {change_in: ..., below: ...}`), which is QWork's idea
of a comparison in `until`, taken one step further.

The cross-check still holds: QWork's own trial circuit, run through QWL, spans
the same four states and gives QWork's energy to nine decimals
(`test_qwork_trial_circuit_gives_the_energy_qwork_reports`).

## 4. What each parent contributed

### From QWork

I read QWork's source and ran it before taking anything: its 53 tests pass
here, and its five local examples reproduce the numbers in its README.

| QWork idea | In QWL 0.3 |
|---|---|
| A bare workload runs locally on Aer through `BackendSamplerV2`, and estimates exactly with `StatevectorEstimator` | The default target, the ideal simulator. In 0.2 the default already used the IBM primitives, which was heavier to install and gave noisy numbers to a first-time reader. |
| Verbs as step kinds (`sample`, `estimate`, `execute`) | The verb is the task's key, for all ten verbs. |
| Local runs are seeded | `target.seed`; the tutorial's outputs repeat exactly. |
| `until` as a comparison (`{value, op, value}`) | `until: {value: ..., below: ...}` and `{change_in: ..., below: ...}`; the loop reports `converged`. |
| Loops nest | `repeat` nests; checkpoints and job records carry the path of outer iterations, so `--resume` works at any depth. |
| A worker receives JSON on standard input | `launch` has `stdin`, beside `files`. With MPI under Slurm the launcher gets `--input=0`, as in QWork. |
| Steps form a dependency graph within each scope, including a loop body | Tasks inside a `repeat` are ordered by their references, as top-level tasks are. In 0.2 they ran in written order. |
| Dry-run usage read with `job.usage()` after the job finishes; no dry runs in sessions; mock devices | The same (adopted in 0.2.1). |
| Executor results decoded into counts with twirling flips undone | `execute` publishes `counts` (0.2.1). |
| Batch mode submits a layer of jobs before waiting | The same (0.2.1). |
| Preflight before contacting any provider | Programs, MPI launchers and the client version are checked before any job is submitted. |
| Strict JSON, duplicate keys as errors, an event log, a record of the effective document | The same (0.2.1). |
| Fractional gates need angle care | With `use_fractional_gates`, PUBs pass through `convert_to_rzz_valid_pub`. |

Two QWork behaviours were adopted in a changed form.

* QWork **rejects `options` on a local target**. QWL accepts them, applies
  nothing, and says so once. A document that must lose its options to run
  locally is two documents; the rule here is that one file moves unchanged.
* QWork's **local target is the only local target**. QWL adds the device
  simulator between it and hardware, so that twirling, mitigation settings, the
  Executor and noise learning can be rehearsed before QPU time is spent.

### From QWL 0.2

Kept as they were: named-role gate syntax with registers, parameter vectors and
expressions; `if`/`for`/`while` in circuits; `${...}` references that select
and never call; results in the shape of the sweep, keyed by observable
name and checked where they are used; primitive options spelled exactly as in
qiskit-ibm-runtime and validated against it; boxing and noise learning;
profiles; generated `sbatch` scripts in two coupling styles with QRMI;
deployment as a managed workflow; `--resume`, re-attachment, checkpoints and
the state fingerprint; a compiler rather than an interpreter.

Changed to fit the rules of section 2:

| QWL 0.2 | QWL 0.3 | Why |
|---|---|---|
| `tasks` is a list of `{name, type, ...}` | A mapping of name to `{verb: ...}` | One key says what the task does; profiles merge tasks like any mapping, and the special "merge lists by name" rule is gone. |
| `circuit:` or `pubs:`; `items:`; `circuits:` | The verb's value: one circuit or a list | One pattern for every quantum verb. |
| `parameters`, `${params.x}` | `inputs`, `${inputs.x}` | "Parameters" already means circuit parameters. |
| `target`, `account`, `execution`, `budget`, `transpile` | `target` | One section per question. |
| `simulator: {fake: FakeManilaV2, seed: 7}` | `simulator: FakeManilaV2`, `target.seed` | One seed, one spelling. |
| `simulator` won over `backend`; profiles wrote `simulator: null` | Naming one replaces the other | A profile says what it wants, not what to delete. |
| Inner tasks of a loop ran in written order | Ordered by reference, like top-level tasks | One ordering rule. |
| Loops did not nest; `until` took only a reference | They nest; comparisons | From QWork. |
| An external program got data through `files` only | Also `stdin`; and a `timeout` | `stdin` from QWork; the time limit is new. |
| `{linspace: [0, 3.14159, 21]}`; values "broadcast with NumPy rules" | `{from: 0, to: pi, points: 21}`; `sweep: together` or `grid` | The language's own terms; `pi` instead of a decimal. |
| `evs`, `stds`; `x`, `fun`, `nfev`; `tol`, `maxiter` | `values`, `std_errors`; `parameters`, `value`, `evaluations`; `tolerance`, `max_iterations` | Plain words instead of library attribute names. |
| Input types `int`, `float`, `str`, `bool` | `integer`, `number`, `text`, `boolean` | The same. |
| `for: [0, 10, 2]` in a circuit | `for: 5` | The loop variable was never usable; a count is all it meant. |
| Samples reach a program as `.npy` or `.pkl` | Also `.txt`, one bitstring per line | A solver need not be Python. |
| `compute: module:function`; `requires: {package: ...}`; `instruction: {class: ...}` | `compute: {python: ...}`; `requires: {python: {...}}`; `instruction: {python: ...}` | Where a language is named, it is named explicitly. |
| Observables inline or from Python | Also from a JSON `file`, and written as JSON | A Hamiltonian can come from any tool. |
| `qwl validate/plan/compile/run` | Also `new`, `draw`, `show`; readable output on a terminal; one-line errors with hints | The first hour. |

## 5. What was left out

**From QWork.**

* `{$ref: readout.counts.0}`. It cannot sit inside a string such as a file path
  or a command argument, and `.0` means both "index 0" and "key named 0". It
  does survive YAML flow collections unquoted, where `${...}` must be quoted;
  QWL reports that mistake with a hint.
* Positional gates and always-indexed results, for the reasons in section 3.
* A new directory for every run. It cannot mix two runs' results, and it cannot
  resume. QWL keeps one state directory per workload, guarded by a fingerprint.
* The interpreter. On a cluster or in a managed workflow the thing that runs
  has to exist as a file on someone else's machine, and a plain Qiskit script is
  easier to review and pin there. The cost is a larger implementation: about
  3,700 lines against QWork's 1,300.
* The worker sandbox. A QWork worker must be a `.py` file inside the manifest's
  directory and sees only its JSON inputs. A QWL document can name any
  importable function or any command, which is what lets a solver receive a
  `BitArray` or call an addon directly. Treat a QWL workload as code.

**From QWL 0.2.** The `stage` override on tasks and the `requires.packages`
list form, which no example used; everything in the table above.

**From both.** Conditional tasks and fan-out over task lists, classical
expressions inside inline circuits, and budget ceilings. SPEC.md section 15
lists what is not modelled.

## 6. Decisions

| Issue | QWork | QWL 0.2 | QWL 0.3 |
|---|---|---|---|
| A bare program runs on | Local Aer, exact estimates | Aer through the IBM primitives | The ideal simulator: Aer and exact estimates, Qiskit only |
| Rehearsing IBM options locally | Not possible (`options` rejected) | Always on | `--simulator FakeManilaV2` or `aer` |
| Moving to hardware | `--target` replaces the target | `--backend`, or a profile with `simulator: null` | `--backend`, or a profile naming the backend |
| A task | `{id, kind: sample, circuit}` | `{name, type: sampler, circuit}` | `name: {sample: circuit}` |
| Several circuits in one job | One step per circuit | `pubs:` | A list under the verb |
| Sweep values | Zipped columns | `{linspace: [...]}`; NumPy broadcast | Lists or `{from, to, points}`; `together` (QWork's rule) or `grid`; `pi` in numbers |
| Histograms | `counts[point]`, always a list | One histogram at one point; sweep-shaped lists otherwise | The same |
| Expectation values | `values[point][observable]` | `evs.<observable>` in the sweep shape | `values.<observable>` in the sweep shape |
| Wrong indexing of a result | Top-level field checked before running | Rejected by `validate`, with the fix | The same |
| Gate syntax | `[cx, 0, 1]`, `[measure, 0, 0]`, `if_bit` | `- cx: [0, 1]`, `- rz(theta): 0`, `if`/`for`/`while` | The same |
| Feedback within a shot | In the circuit | In the circuit | In the circuit |
| Feedback between jobs | `iterate`; comparison `until`; nests | `loop`; reference `until`; checkpointed | `repeat`; reference, comparison or `change_in`; nests; checkpointed |
| Passing a value | `{$ref: step.field.0}` | `${tasks.step.field[0]}` | The same |
| Data to classical code | JSON on stdin to a worker | Python objects; files for programs | Python objects; `files` or `stdin` for programs |
| Classical placement | `runner` on the step; `srun` in an allocation you obtained | A profile; generated `sbatch` scripts | The same |
| QPU from a cluster | IBM account from the driver | QRMI (`--qpu`) or IBM account | The same |
| Managed compute | A step calls a deployed workflow | Deploy the workload, or call a workflow | The same (`invoke`) |
| Directed execution | IBM target only | Local or IBM | Device simulator or IBM |
| Dry run | Usage only | Usage only; dependants not run | The same |
| Interruption | Records kept; no resume | `--resume`, re-attach, checkpoints | The same, at any nesting depth |
| What you run | An interpreter | A generated Qiskit script | A generated script; `qwl run` hides it, `qwl show` prints it |
| Reading the output | JSON | JSON | Histogram bars on a terminal; JSON when piped or with `--json` |

## 7. From a laptop to an IBM QPU plus HPC

Nothing in the workload changes. The whole difference for the closed-loop
example is `examples/profiles/ibm-hpc.yaml`:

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
export QWL_STATE_DIR=/scratch/$USER/qwl/diagonalization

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

## 8. A language an agent can write

A declarative workload is also a good thing for a language model to produce.
It is short, it has one way to say each thing, and it can be checked completely
before anything runs, which free-form Qiskit code cannot. So QWL doubles as the
step between a request in English and a run on hardware: the agent writes a
document, the validator tells it exactly what is wrong and how to fix it, a
simulator shows whether it does what was asked, and a person approves the plan
before QPU time is used.

Three decisions follow from treating the model as a writer of the language.

* **Errors are written to be repaired from.** Each one names a place and a fix
  ("unknown gate 'cnot'. Did you mean 'cx'?"), and `--json` returns them as
  data. The earlier work on plain names (`values`, `from`/`to`/`points`) pays
  off here too: a model guesses plain words more reliably than library
  spellings.
* **The model learns from a short card.** The reference is too long to hand to
  an agent; `qwl card` is a few hundred lines of rules and six worked requests,
  one of them a loop between jobs with the Python function it calls, and every
  example on it is validated and run by the tests.
* **Spending is separated from everything else.** One tool, `qwl_submit`, can
  use QPU time. It is off unless the person running the server turns it on, and
  it accepts only the code of a plan for exactly that document, inputs and
  backend. That stops a changed workload from being submitted; it cannot prove
  a person read the plan, so the agent's own approval rule should be set on that
  tool as well.

* **The tools cover what a workload needs, and stop there.** They let an agent
  choose where to run, price, run and follow a workload. That includes one
  read-only question about the world, `qwl_backends` (which machines the account
  can use and how busy each is), because choosing a target is part of planning
  and because an agent told to keep all IBM contact inside the tools must find
  the answer there. It does not include being a general IBM Quantum client. The
  language itself is unchanged: its declarative form of the same need is
  `backend: least_busy`.

The server is a few hundred lines with no dependency beyond the package, and it
is not specific to one vendor's agent: it speaks the Model Context Protocol, and
the skill is a plain `SKILL.md`.

## 9. What is and is not verified

Run on local simulators by the test suite: every example except the catalog
call; the ideal and device targets; exact ideal estimates against statevector
values; batch-mode submission order; `execute` counts against `sample`;
dry-run reporting; `repeat` with each kind of `until`, nested, and resumed after
an interruption; the state fingerprint; the preflight check; file and stdin
hand-off to an external program; and the one-process-per-task mode that the
Slurm pipeline uses.

Exercised with stand-ins: recording a job ID before waiting, re-attaching to
it on resume, recording the machine a `least_busy` run chose and staying on it
when resumed, and reading dry-run usage. A script built for an IBM backend is
also run whole against a stand-in for IBM's service around a simulated device:
it submits, stops without waiting, and collects the same job later, for one
job and for two in sequence.

Run through the official MCP client library: the agent server's handshake, its
tool listing, a validate-fix-simulate exchange, refused submissions, and
background runs that are followed, interrupted and resumed (with a classical
workload).

Run on a Grok Bot by the repository's owner, on simulators: setup, six requests
in English answered correctly, and a document with five planted mistakes
repaired from the validator's messages. All eight documents the Bot wrote were
valid on the first attempt, including two (Grover's search and a bit-flip code)
that are not among the card's examples. Asked for a loop, the Bot first
reproduced the repository's example; after the card gained a section on loops
it composed a different one from the card alone. Told to run on hardware
without asking, it showed the plan and waited.

Run in Claude cloud sessions through the command line: a fresh install, a
workload written from the card, validation, drawing, the ideal and device
simulators, the status report, and against IBM a backend listing, a plan, a
priced dry run and one 100-shot Bell pair on hardware, as the repository's
owner reported.

Run on IBM hardware from the same Bot, as its owner reported: listing backends
and queues, a plan with the queue read from IBM, a dry run priced by IBM, and
four `sample` workloads submitted after approval and collected later (a Bell
pair and a 7-qubit GHZ state, on named backends and on `least_busy`). From a
Claude session: Bell pairs, one of them submitted without waiting and fetched
by job ID later, an `estimate` of three observables with readout mitigation
and twirling, and a teleportation circuit with mid-circuit measurement and
feed-forward. That covers two verbs in one execution mode. QWork
was not run against IBM.

The cluster path, with a stand-in for Slurm. QRMI turned out to need no cluster: it reads
its resources from environment variables that the Slurm plugin sets for a job,
so the script generated for QRMI was run from a Claude session with those
variables set by hand, through the real `qrmi` package (0.28.1), and sampled a
100-shot Bell pair on `ibm_kingston`. The Slurm job files are run by the tests
with a stand-in for `sbatch` and `srun` in Slurm's place and a simulator behind
them: the closed loop as one job, resubmitted with `--resume`, and the pipeline
as three chained jobs. The two were then joined: a generated `job.sbatch` that
requests `--qpu=ibm_kingston`, submitted with the stand-in's `sbatch`, ran a
Bell pair on that machine, and then the closed loop of the diagonalization
example: two quantum jobs with the classical solver between them, in one job
file. The stand-in replaces Slurm and what the QRMI plugin
does for a job; it does not replace QRMI, so the switch to a real cluster is
which `sbatch` is on `PATH` and nothing in QWL. The first attempt found one
fault: installing `.[hpc]` chose a `qrmi` older than the classes the generated
code imports, and the requirement now names the release that added them.

A run through QRMI can also stop and go on, as one through IBM's client can.
QRMI's job handle stops its job when the handle is discarded, which made
sense for a process that waits and would have cancelled every job a detached
or interrupted run left behind; the generated script turns that off and
rebuilds the handle from the recorded ID. This is tested with a simulated
device in QRMI's place, the loop advancing one quantum job per call, and was
then run on `ibm_kingston`: a `sample` job and an `estimate` job, each
submitted by one process and collected by another. A Grok Bot has repeated
the install, the simulator pipeline and a Bell pair on hardware from its own
terminal, as its owner reported, and then ran the closed loop at 16 sites that
way, one process per quantum job: seven jobs, none submitted twice, and an
energy within half a percent of the exact one. At that size the same number of
random bitstrings falls 12% short, so the result is the samples' doing, which
the 3-site run could not show.

Generated and syntax-checked only: everything else that needs a QPU
(`execute`, other mitigation options, batch and session modes), `execute`
through QRMI, and everything that needs a Slurm cluster, more than
one MPI task, the Functions catalog or the managed-workflow service.

## 10. Considered and tabled: a second generator, for PennyLane

In December 2026 the question was whether QWL should also compile to native
PennyLane, for people who prefer that framework, running on PennyLane's own
simulators. It was explored and set aside. This section records why, so that
the question can be reopened from where it was left and not from the start.

**What was tried.** Four examples were written by hand as PennyLane scripts,
as a generator might emit them, and run on `default.qubit` with PennyLane
0.45.1. Nothing was added to this repository.

| Example | QWL's Qiskit path | Native PennyLane |
|---|---|---|
| `01-bell`, 1024 shots | 533 `00`, 491 `11` | 497 `00`, 527 `11` |
| `03-estimate`, two observables over five points | exact values | the same to 15 decimal places |
| `05-vqe`, same optimizer and starting point | −1.2806248446, 157 evaluations | −1.2806248334, 151 evaluations |
| `04-feedforward`, three message states | 2000 `0`; 959 and 1041; 2000 `1` | 2000 `0`; 958 and 1042; 2000 `1` |

What that showed:

* The mapping is direct. Each verb became a few lines of ordinary PennyLane,
  including mid-circuit measurement with conditions.
* The order of bits differs. For an X gate on qubit 0 of three, PennyLane
  reports `100` where QWL reports `001`; a generator would reverse the keys.
* A seed does not give the same counts on both paths, because the simulators
  draw their random numbers differently. Expectation values agree exactly.
* With gradients from automatic differentiation the variational example
  reached −1.2806248474, nearer the exact −1.2806248475 than the
  gradient-free optimizer did on either path.

**How it would be built.** The language names no framework, so the route is a
second generator, chosen by the target (`simulator: default.qubit`). The first
step would be a refactor: today the module that checks a circuit also writes
the Qiskit lines for it, and those two jobs would have to be separated. The
part of a generated script that orders tasks, keeps state and resumes could be
shared as it is. A document would run on both paths only if its circuits are
written inline; a circuit or observable from a Python function, a circuit from
Qiskit's library, and samples handed to a `compute` step are each tied to one
framework. `execute`, `learn_noise`, `calibrate`, `invoke` and the
managed-workflow runtime would stay with Qiskit.

Reaching IBM hardware through PennyLane was ruled out early. Its Qiskit plugin
(0.45.1, read in source) waits for each result and does not expose the job, so
submitting without waiting, re-attachment and dry-run pricing would be lost;
it runs one execution per sweep point; and it pins an older IBM client than
this package uses.

**Why it was tabled.** QWL is first a tool for learning Qiskit and running on
IBM machines. For the circuits it handles, PennyLane's simulators give the
same answers as Qiskit's. What sets PennyLane apart, gradients into
machine-learning tools and very fast simulation of large circuits, is not
what QWL's users need, and Qiskit's simulator can imitate a particular IBM
device's noise, which a PennyLane path without the plugin could not. Against
that stood a refactor, a second generator to maintain, and two frameworks'
changes to follow, for a path that was to be left unadvertised. An agent can
already translate a small circuit into PennyLane on request, unchecked, which
covers the most likely use.

**What would reopen it.** A group that works in PennyLane asking for it;
wanting QWL to reach hardware other than IBM's, where PennyLane is a plausible
route; or wanting gradient-based training in the language. If it is reopened,
the intended form is unadvertised but documented: absent from the README and
the tutorials, present in the reference and its coverage table, an install
extra of its own, and one line on the language card so that an agent uses it
only when the person names PennyLane.
