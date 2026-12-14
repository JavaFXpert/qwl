# QWL 0.3 reference

QWL (Quantum Workload Language) is a declarative language for workloads that
run on IBM Quantum computers through Qiskit. A workload is one YAML or JSON
document. The `qwl` compiler checks it and turns it into a standalone Qiskit
script, plus Slurm or managed-workflow files when the workload asks for them.

This is the reference. [TUTORIAL.md](TUTORIAL.md) teaches the language in
order; [DESIGN.md](DESIGN.md) explains why it is shaped this way.

Language version 0.3, checked against `qiskit` 2.6, `qiskit-ibm-runtime` 0.52,
`samplomatic` 0.21, `qiskit-aer` 0.18, `qiskit-ibm-catalog` 0.22,
`qiskit-serverless` 0.38 and `qrmi` 0.28. Generated scripts also accept
`qiskit-ibm-runtime` 0.51, the version in IBM's managed environment.

## 1. The model on one page

A workload says **what** to compute and **where** to compute it, in separate
sections.

| Section | Says | Required |
|---|---|---|
| `circuits` | The quantum circuits. | for quantum tasks |
| `observables` | Operators to take expectation values of. | for `estimate`, `minimize` |
| `tasks` | What to do with them. Each task is one **verb**. | yes |
| `outputs` | Which values are the result of the workload. | no |
| `inputs` | Named values a run can be given from outside. | no |
| `target` | The quantum side: which simulator or QPU, and how jobs are submitted. | no |
| `runtime` | The classical side: this machine, a Slurm cluster, or an IBM managed workflow. | no |

There are ten verbs.

| Verb | Does | Runs on |
|---|---|---|
| `sample` | Measure circuits; return histograms and bitstrings. | simulator or QPU |
| `estimate` | Expectation values of observables. | simulator or QPU |
| `execute` | Run a program exactly as written through the Executor primitive. | device simulator or QPU |
| `learn_noise` | Learn layer noise models. | device simulator or QPU |
| `calibrate` | Ask for a recalibration inside a session. | QPU |
| `minimize` | Variational optimization over an estimator. | simulator or QPU |
| `compute` | Call a Python function of yours. | classical |
| `launch` | Start an external program, optionally under MPI. | classical |
| `invoke` | Call a function in the IBM Quantum Functions catalog, or an uploaded managed workflow. | IBM Quantum Platform |
| `repeat` | Run a group of tasks in a loop until a condition holds. | — |

There are three kinds of target, and a workload moves between them without
being edited (section 5).

| Target | Written as | Needs |
|---|---|---|
| Ideal simulator | nothing (the default) | `qiskit`, `qiskit-aer` |
| Device simulator | `simulator: FakeManilaV2` or `simulator: aer` | plus `qiskit-ibm-runtime`, `samplomatic` |
| IBM backend | `backend: ibm_kingston` | plus an IBM Quantum account, or QRMI on a cluster |

**The language is written in its own terms**, not in those of the Python
libraries underneath: a sweep is a range (`{from: 0, to: pi, points: 21}`), a
number may be written `pi/2`, and results have plain names (`values`,
`std_errors`, `evaluations`).

**The language does not assume a programming language.** Qiskit can be driven
from Python and, through its C API, from C, C++ and other compiled languages,
and the classical half of a quantum-centric supercomputing workload is often
C++ or Fortran. So every part of a workload has a form that names no language,
and where a workload does name code in a particular language, the language is
written down as a key:

| Part | Forms that name no language | Language-specific form |
|---|---|---|
| Circuit | inline `ops`, OpenQASM (`qasm3`, `qasm_file`), `qpy_file`, `library` | `python: module:function` |
| Observable | inline `paulis` or `sparse`, a JSON `file` | `python: module:function` |
| Classical step | `launch`: any program, exchanging text, JSON and files | `compute: {python: module:function}` |
| Extra packages | — | `requires: {python: {...}}` |

A workload that uses only the middle column depends on no language; example
`13-native-solver` is one, with a C++ solver. Today `python` is the only
language key. Others can be added without changing anything else.

Two things are passed through rather than modeled. Settings handed to a
Qiskit or IBM interface (`options`, `transpile`, `boxing`,
`optimizer.options`) are spelled as that interface spells them, so a new
option needs no change to the language. And the object Qiskit returned is kept
as `result` beside every task's named outputs.

The language is one thing and a compiler for it another. This package's
compiler emits a Python script, because Qiskit's Python interface is the one
that covers everything the language can say (section 15 has the details).

The compiler output follows the Qiskit pattern *map → optimize → execute →
post-process*: circuits and observables are the map stage, compilation for the
target is the optimize stage, quantum tasks execute, classical tasks
post-process.

## 2. Document layout

```yaml
qwl: "0.3"                 # required
name: my-workload          # required: lowercase letters, digits, - and _
description: Free text.
labels: {team: chem}       # free-form strings

inputs: {...}              # section 4
target: {...}              # section 5
circuits: {...}            # section 6
observables: {...}         # section 7
defaults: {...}            # section 8.12
tasks: {...}               # section 8
outputs: {...}             # section 10
expect: [...]              # section 10.1: what a correct result looks like
runtime: {...}             # section 9
requires: {python: {...}}  # extra packages your code needs: name -> version specifier
```

Circuits, observables, tasks and inputs are mappings from a name to a
definition. Names are lowercase identifiers (`^[a-z][a-z0-9_]*$`). A task may
not be named after a reference root (`inputs`, `tasks`, `circuits`,
`observables`, `target`, `loop`, `task`, `env`).

Unknown keys are errors, with a suggestion when a known key is close. Top-level
keys starting with `x-` are ignored and are yours to use. A key written twice
in one mapping is an error (YAML itself would silently keep the last one).
Numbers such as `1e-6` are read as numbers.

## 3. References

A reference selects a value produced elsewhere. It is written `${root.path}`.

```
ref  := "${" root ( "." name | "[" integer "]" | "['" text "']" )* "}"
```

| Root | Form | Value |
|---|---|---|
| `inputs` | `${inputs.shots}` | A workload input. |
| `tasks` | `${tasks.<task>.<output>...}` | An output of a task (section 8 lists them). |
| `circuits` | `${circuits.<name>}` | The circuit as written. `.isa` is the compiled circuit, `.boxed` the boxed one. |
| `observables` | `${observables.<name>}` | The observable as a `SparsePauliOp`. |
| `target` | `${target.backend}`, `${target.backend_name}` | The backend object, or its name. |
| `loop` | `${loop.index}`, `${loop.state.<var>}` | Inside a `repeat`: iteration number (from 0) and carried state. |
| `task` | `${task.dir}` | Inside a `launch` task: its own directory, where `files` are written. |
| `env` | `${env.HOME}` | An environment variable, read when the workload runs. |

Rules:

* A reference **selects and never calls**. `.name` reads a mapping key when the
  value is a mapping and an attribute otherwise; `[i]` indexes, and a negative
  `i` counts from the end: `counts[-1]` is the last point of a sweep.
* A string that is exactly one reference takes the referenced value with its
  type. A reference inside a longer string becomes text:
  `"--bits=${task.dir}/bits.npy"`.
* References are resolved when the workload runs, not when it is compiled.
* A reference to a task makes the referring task depend on it. **Tasks run in
  the order their references imply**, not in the order they are written. This
  holds at the top level and inside a `repeat`.
* Inside YAML flow collections (`{...}`, `[...]`) a reference must be quoted:
  `args: {sites: "${inputs.sites}"}`. The loader says so when it sees the mistake.

## 4. Inputs

```yaml
inputs:
  shots: 1024                                   # short form: the kind of value is taken from the default
  sites: {type: integer, default: 24, description: Chain length}
```

Types in the long form are `integer`, `number`, `text`, `boolean`, `list` and `any`.
An input is changed without editing the document in four ways: a profile,
`--set name=value` on `qwl`, `--set` on the generated `workload.py`, and, for a
managed workflow, `deploy.py --set`. `--set` is checked: a number stays a
number, and an unknown name is an error.

A number can be written as a constant expression: numbers, `pi`, `+ - * / **`
and parentheses, as in `angle: pi/3` or `--set angle=pi/6`. QWL turns it into
the number it stands for when it reads the document, so the validator, the
generated script and the approval code all see a number. This applies to an
input in the short form, and to one declared `number` or `integer` (where a
whole result such as `4/2` becomes the integer 2). An expression can use no
names other than `pi`, no references and no calls. A value that is not such an
expression stays text, and an input declared `text` is never evaluated: write
`label: {type: text, default: pi/3}` to keep the characters as typed.

Inputs can be used anywhere a value is expected, including gate parameters
(`- rx(${inputs.angle}): 0`) and loop counts in circuits (`- for: ${inputs.rounds}`).

An input's value has to suit the place that uses it. `shots: ${inputs.shots}`
needs `shots` to be a whole number of at least 1, and a parameter given by an
input needs a number or a list of numbers. An input inside a gate's parameter
expression has to be a number, an input that counts the rounds of a `for` a
whole number, and an input that sets `qubits` or `clbits` a whole number of at
least 1. The validator checks this with the values the run has, so
`--set shots=0` is refused before anything runs. An input that a gate uses has
to exist, like any other.

## 5. Target

`target` describes the quantum side of the run.

```yaml
target:
  simulator: FakeManilaV2          # or: backend: ibm_kingston     (at most one of the two)
  seed: 37
  mode: batch                      # job (default) | batch | session
  max_time: 30m                    # lifetime of the batch or session
  max_execution_time: 600          # per-job cap, seconds
  dry_run: false
  use_fractional_gates: false
  calibration_id: qec_experimental
  min_qubits: 100                  # with backend: least_busy
  transpile: {optimization_level: 2}
  account: {...}
```

### 5.1 The three targets

**No `simulator` and no `backend`: the ideal simulator.** The script uses
Qiskit's reference primitives: `BackendSamplerV2` over `AerSimulator` for
`sample`, and `StatevectorEstimator` for `estimate` and `minimize`. It needs
`qiskit` and `qiskit-aer` only, and no account. Expectation values are exact
(standard deviation 0). Because there is no noise, `options` and `precision`
are not applied; the compiler says so once and the document stays valid, so the
same file moves on unchanged. `execute`, `learn_noise`, `calibrate` and dry
runs need the IBM execution stack and are rejected here with a pointer to the
next rung. `estimate` and `minimize` drop final measurements and cannot use
circuits that branch on mid-circuit measurements.

**`simulator: Fake<Name>` or `simulator: aer`: a device simulator.** The script
uses the same IBM primitives as on hardware (`qiskit_ibm_runtime.Sampler`,
`Estimator`, `Executor`), in local testing mode. A fake backend (any class in
`qiskit_ibm_runtime.fake_provider`, for example `FakeManilaV2`) carries a real
coupling map, gate durations and a noise model. `aer` is a noiseless Aer
simulator restricted to the gate set of current IBM processors
(`cz rz sx x id`), so compilation and twirling behave as on a QPU;
`simulator: {aer: {method: matrix_product_state}}` passes arguments to
`AerSimulator`. Options, twirling, mitigation, the Executor, noise learning (on
a fake backend) and the dry-run flow all work here. `simulator: ideal` names the
default explicitly. In local testing mode the IBM Estimator measures every qubit
of the machine, so on a fake backend of more than 20 qubits (a 156-qubit one,
say) an `estimate` runs with the same estimator and options on the backend's
noise model with Aer's matrix-product-state method, which keeps idle qubits
cheap; a smaller fake backend is simulated as it is. Such an estimate takes
seconds a point, not milliseconds.

**`backend: <name>`: an IBM backend.** The script connects with
`IBMQuantumComputeService` (section 5.5), or through QRMI when the runtime is a
Slurm cluster (section 9.2). `backend: least_busy` picks the least busy
operational device, optionally with `min_qubits`. The choice is made when the
run starts and recorded in the state directory (section 10); a run continued
with `--resume` stays on the machine it chose.

On the command line, `--simulator KIND` and `--backend NAME` set the target for
one invocation. In a profile or on the command line, naming a backend replaces
an inherited simulator and the other way round, so the rest of `target` (seed,
mode, limits) carries over.

### 5.2 Seed

Every run has a seed, and everything random in the run starts from it:
sampling on a local simulator, transpilation on every target, the starting
point of a `minimize` written `initial: {random: {}}` with no seed of its own,
Python's and NumPy's global random generators (set at the start of each task),
and a `compute` function that takes a `seed` argument (8.8).

* `target.seed` in the document is the seed of every run of that document. It
  always wins, and it means what it always meant: every simulator task samples
  with that same number.
* A run of a document with no seed chooses one at random, writes it to the run
  record (`run.json`, section 10) and prints it. `qwl run --seed N`, or
  `seed` given to the `qwl_simulate` tool, runs with seed `N`: the same
  document, inputs and seed give the same outputs again. With a seed chosen
  this way, each task and each iteration of a `repeat` gets a seed of its own
  worked out from it, so two tasks that sample the same circuit do not draw the
  same shots.
* A resumed run keeps the seed it started with.

Two things stay random: hardware outcomes, and the randomizations that
twirling and noise learning draw (so a mitigated estimate on a device simulator
repeats closely, not digit for digit). None of the methods of
`scipy.optimize.minimize` draws random numbers; an optimizer that uses the
global generators follows the seed through them.

### 5.3 Mode

All quantum tasks of one process share the mode.

* `job`: each task submits one job and waits for it.
* `batch`: top-level tasks that do not depend on each other submit their jobs
  together and only then wait, so the jobs queue side by side.
* `session`: one session holds the QPU between jobs. Use it for `minimize`,
  for `repeat` loops and for `calibrate`.

`max_time` (seconds, or `90s`, `30m`, `2h`, `1d`) limits the batch or session.
The mode has no effect on the ideal simulator. Under QRMI the session behavior
belongs to the site's resource configuration and `mode` is not applied (the
compiler warns).

### 5.4 Limits and dry runs

`max_execution_time` caps every quantum job, in seconds.

A **dry run** asks IBM Quantum Compute Service to validate a job and estimate
its cost without using QPU time. The service still returns result objects, but
they hold randomized mock data. QWL therefore treats a dry run as a different
kind of outcome:

* a dry-run task reports `job_id`, `usage_seconds`, `usage_resource_units` and
  `usage_status`, and **no measurement outputs**. IBM finishes calculating
  usage a little after the job itself ends, and its client reports 0 until
  then, so the script waits for the calculation (up to `QWL_USAGE_WAIT`
  seconds, default 120). If it is still pending, the figures are `null` and the
  status is `pending`, so a zero in the report is a final zero and not an
  unfinished calculation. A local simulator reports a final zero;
* a task that needs the results of a dry-run task is not run;
* a `repeat` stops after the submissions of its first iteration; `minimize` is not run;
* the workload prints a usage report (also written to `dry-run.json`) instead
  of `outputs`, and nothing from a dry run is saved as a task result.

Three ways to ask: `dry_run: true` on a task, `target.dry_run: true`, or
`--dry-run` on `qwl run` or the generated script.

IBM offers dry runs in job and batch modes, not in sessions, on the Flex,
Premium and On-Prem plans; the validator rejects a dry run in session mode. A
backend named `mock_<name>` is a cloud mock device that returns random data, so
every quantum task against one runs as a dry run. Dry runs are not offered
through QRMI by this compiler, and the ideal simulator has nothing to price.

### 5.5 Account

```yaml
target:
  backend: ibm_kingston
  account:
    name: research                   # a saved account
    channel: ibm_quantum_platform
    instance: crn:v1:...
    region: us-east
    plans_preference: [premium]
    token_env: QISKIT_IBM_TOKEN      # environment variable that holds the API key
```

With no `account`, the default saved account is used. The schema has no key for
a token: credentials come from a saved account or from the environment variable
named by `token_env`. A workload file never contains a secret.

### 5.6 Compilation defaults and hardware features

* `transpile` holds defaults for every circuit (section 6).
* `use_fractional_gates: true` requests the backend with fractional gates. On
  IBM Quantum Compute Service the script then folds `rzz` angles into the range
  the hardware accepts (`convert_to_rzz_valid_pub`) for circuits without
  control flow.
* `calibration_id` selects a named calibration, such as an experimental one for
  error-correction workloads.

## 6. Circuits

A circuit has exactly one source.

| Source | Meaning |
|---|---|
| `ops` | Inline gate list (below). |
| `qasm3` | Inline OpenQASM 3 text. |
| `qasm_file` | Path to an OpenQASM 2 or 3 file; the version is read from the header. |
| `qpy_file` | Path to a QPY file; `index` selects a circuit (default 0). |
| `library` | `{name, args}`: a function or class in `qiskit.circuit.library`. |
| `python` | `module:function` returning a `QuantumCircuit`, with keyword `args`. |

Relative paths and user modules are resolved against the directory of the
workload document.

Modifiers, valid with any source:

* `measure_all: true` appends a measurement of every qubit.
* `transpile:` overrides `target.transpile` for this circuit. The keys are the
  keyword arguments of `generate_preset_pass_manager` (`optimization_level`,
  `seed_transpiler`, `initial_layout`, `layout_method`, `routing_method`,
  `translation_method`, `scheduling_method`, `approximation_degree`, ...), plus
  `skip: true` for a circuit that is already compiled for the target.
* `boxing:` groups the compiled circuit into annotated boxes with samplomatic,
  for `execute` and `learn_noise`. The keys are the keyword arguments of
  `generate_boxing_pass_manager` (`enable_gates`, `enable_measures`,
  `twirling_group`, `twirling_strategy`, `inject_noise_targets`,
  `inject_noise_strategy`, `measure_annotations`, ...). A circuit with `boxing`
  can still be sampled and estimated; the boxes are used only by the verbs that
  understand them.

Each circuit exists in up to three forms, built on demand and cached: as
written, compiled for the target (ISA), and boxed.

**Derived circuits.** The `args` of a `python` source may reference another
circuit, so a transformation is itself a circuit:

```yaml
circuits:
  base: {qubits: 2, ops: [{h: 0}, {cx: [0, 1]}, measure_all]}
  checked:
    python: mytools:add_checks          # receives and returns a QuantumCircuit
    args: {circuit: "${circuits.base.isa}"}
    transpile: {skip: true}
```

### 6.1 Inline circuits

```yaml
circuits:
  teleport:
    qubits: {msg: 1, link: 2}          # or an integer: one register named q
    clbits: {bell: 2, out: 1}          # or an integer: one register named c
    parameters: [alpha, {vector: phi, length: 2}]
    ops:
      - ry(alpha): "msg[0]"
      - cx: ["link[0]", "link[1]"]
      - measure: {"msg[0]": "bell[0]"}
```

A **bit** is an integer (index in circuit order), `"reg[i]"`, or `"reg"` for a
whole register where a list of bits is accepted.

`qubits` and `clbits` are whole numbers of at least 1, or named registers with
at least one bit each. Either may be a reference such as `${inputs.sites}`; the
input then has to be a whole number of at least 1, and the operations have to
fit the number it holds (the register is then named `q`, or `c`).

An **op** is one of:

| Form | Meaning |
|---|---|
| `- h: 0` | Gate on a qubit. A one-qubit gate given a list broadcasts: `- h: [0, 1, 2]`. |
| `- cx: [0, 1]` | Multi-qubit gate; the list has exactly as many qubits as the gate. |
| `- rz(theta/2): 0` | Gate parameters go in parentheses, as in OpenQASM. |
| `- measure: {0: 0, "q[1]": "c[1]"}` | Mapping of qubit to clbit. Registers map whole: `{data: final}`; the two registers have the same size. One qubit may be read into a whole register, and each of its bits then holds the result. |
| `- measure_all` | Measure every qubit into a new register `meas`. |
| `- reset: [0, 1]` | Reset. |
| `- barrier` / `- barrier: [0, 1]` | Barrier on all or some qubits. |
| `- delay: {duration: 16, unit: dt, qubits: [1]}` | Delay; units `dt`, `s`, `ms`, `us`, `ns`, `ps`. The duration is a number of at least 0, a whole number when the unit is `dt`, or a reference to an input that holds one. `unit` may be left out, which means `dt`; any other key is refused. |
| `- if: "c[0] == 1"` with `then:` and optional `else:` | Feed-forward within the shot. |
| `- for: 25` with `do:` | Run the body that many times, kept as a loop on hardware. The count may be a reference. |
| `- while: "c == 3"` with `do:` | While loop. |
| `- box: [ops]` with optional `annotations:` | A hand-written samplomatic box. |
| `- instruction: {python: "module:Class", args: {...}, qubits: [...], clbits: [...]}` | Any other instruction, for example `qiskit_ibm_runtime.circuit:MidCircuitMeasure`. `args` and `clbits` may be left out; any other key is refused. |

The roles in an op are written, not positional: parameters sit in the gate's
parentheses, qubits after the colon, and a measurement names which qubit goes
to which clbit.

Gates are the Qiskit standard gates that are also `QuantumCircuit` methods:
`ccx ccz ch cp crx cry crz cs csdg cswap csx cu cx cy cz dcx ecr h id iswap p r
rcccx rccx rx rxx ry ryy rz rzx rzz s sdg swap sx sxdg t tdg u x y z`.

A **parameter expression** may contain numbers, `pi`, declared parameters,
`vector[i]`, `+ - * / **`, parentheses and `${inputs.*}` references. Function
calls and attribute access are rejected. Every name must be declared under
`parameters`. A parameter cannot be named `pi`, or with a word that Python keeps
for itself, such as `lambda`, `in` or `not`: the expression is read as Python,
where such a word is not a name. `lambda_` and `lam` are fine.

Every declared parameter, and every element of a declared vector, has to be
used by at least one gate. A run gives a value to each parameter of the circuit
it built, and a parameter no gate uses is not in that circuit, so the validator
refuses it instead of letting the run fail.

A **condition** compares one clbit or one classical register with an integer:
`"bell[0] == 1"`, `"syn == 3"`.

**Annotations** on a box: `twirl` (`group`, `dressing`, `decomposition`),
`inject_noise` (`ref`, `modifier_ref`, `site`), `change_basis` (`mode`, `ref`,
`decomposition`, `dressing`). Write a bare name for defaults (`annotations:
[twirl]`) or a mapping for arguments (`- twirl: {group: pauli}`). A circuit with
hand-written `box` ops runs under `execute` and `learn_noise` only; prefer the
`boxing` modifier, which keeps the circuit usable by every verb.

A gate key that contains a comma, such as `u(a, b, c)`, must be quoted when it
is written inside a YAML flow collection.

## 7. Observables

```yaml
observables:
  field: {paulis: {XIII: 1.0, IXII: 1.0}}                 # SparsePauliOp.from_list
  chain: {num_qubits: 4, sparse: [[ZZ, [0, 1], 1.0]]}     # SparsePauliOp.from_sparse_list
  big:   {file: hamiltonian.json}                         # Pauli terms from a JSON file
  h:     {python: lib.ising:hamiltonian, args: {sites: "${inputs.sites}"}}
```

A `file` holds `{"num_qubits": n, "terms": [[label, [qubits], coefficient],
...]}`, the same terms as the `sparse` form, so any tool in any language can
produce a large Hamiltonian. An observable is written in this form too, when it
is handed to a program or appears in the outputs.

Observables are written for the circuit as written. The compiler applies the
compiled circuit's layout before execution.

## 8. Tasks

`tasks` maps a task name to a task. **A task has exactly one verb key**, and
the value of that key is what the verb acts on:

```yaml
tasks:
  readout:
    sample: bell          # verb: what it acts on
    shots: 1024           # the verb's other fields
```

Fields every task accepts: `description`, and `needs: [task, ...]` for ordering
that no reference expresses.

The quantum verbs follow one pattern. The verb names **one circuit**, and the
task's outputs are that circuit's results; or the verb holds **a list**, and
every output is a list with one entry per circuit, in order. Fields that belong
to one circuit (`bind`, `observables`, `randomizations`, ...) sit on the task
in the first form and inside each entry in the second.

Outputs have plain names (`counts`, `values`, `std_errors`, `job_id`, ...). The
object Qiskit returned is always there too, as `result`.

### 8.1 Binding parameters and the sweep

`bind` gives values to circuit parameters, wherever a task names a circuit.

```yaml
bind:
  alpha: 0.3                              # one value
  beta: [0, pi/2, pi]                     # a sweep: a list of values
  theta: {from: 0, to: pi, points: 21}    # a sweep: a range, both ends included
  gamma: ${tasks.fit.result}              # any reference
```

Each key is a parameter name or a parameter-vector name. A value is:

| Written | Meaning |
|---|---|
| a number | One value. |
| a list of numbers | A **sweep**: the circuit runs once per value. |
| `{from, to, points}` | A sweep of `points` evenly spaced values, including both ends. `points` is a whole number of at least 1. |
| `{from, to, step}` | A sweep from `from` in steps of `step`, including `to` when a step lands on it. `step` is not 0 and has the sign of the direction: negative when `to` is below `from`. |
| `{from, to, points, spacing: log}` | The same number of points, evenly spaced in ratio instead of in difference. |
| a reference | Whatever the reference yields: one value or a list. |

A **number** here may be an expression: `pi`, `pi/2`, `2*pi`, `-pi/4`, with
`+ - * / **`, parentheses and `${inputs.*}`. It has to work out to a number:
`1/0` is refused, and so is an expression that uses an input holding text. A
list has at least one value.

For a parameter vector of length *n*, one value is a list of *n* numbers
(`phi: [0.4, 0.8]`), and a sweep is a list of such lists. A single parameter
takes a number or a list of numbers, never a list of lists.

**Several swept parameters.** By default they advance **together**: they must
have the same number of points, and point *i* takes the *i*-th value of each.
`sweep: grid` runs every combination instead:

```yaml
scan:
  estimate: probe
  observables: z
  bind:
    a: [0, pi/2, pi]
    b: {from: 0, to: 1, points: 5}
  sweep: grid                # 3 x 5 = 15 points
```

Results take the shape of the sweep. A single sweep gives a list, one entry per
point. A grid gives nested lists in the order the parameters are written: here
`values.z[i][j]` belongs to the *i*-th value of `a` and the *j*-th of `b`. A
circuit bound to single values, or with no parameters, runs at one point and
gives one result, not a list.

`sweep` is written beside `bind`. A whole `bind` may instead be one reference
to a table computed elsewhere, with one row per point and one column per
circuit parameter in the circuit's parameter order.

### 8.2 `sample`

```yaml
readout: {sample: bell, shots: 1024}                 # one circuit

run:                                                 # several circuits in one job
  sample:
    - {circuit: teleport, bind: {alpha: [0, pi/2, pi]}}
    - ghz
  shots: 2000
```

| Field | Meaning |
|---|---|
| `sample` | A circuit name, or a list of circuit names and `{circuit, bind}` entries. |
| `bind`, `sweep` | Parameter values (8.1), in the one-circuit form. |
| `shots` | Shots for the job: a whole number of at least 1. |
| `options` | `SamplerOptions`, spelled as in qiskit-ibm-runtime. |
| `dry_run` | See 5.4. |

| Output | Value |
|---|---|
| `counts` | Histogram of joint bitstrings over all classical registers. At a single point: one dictionary. With a sweep: lists of dictionaries in the sweep shape, one histogram per point. Never pooled. |
| `samples` | The joined `BitArray`, with the sweep shape. Pass this to solvers. |
| `registers` | Mapping of register name to `BitArray`: `${tasks.run.registers.out}`. |
| `result`, `job_id` | The `PrimitiveResult` and the job ID. |

The validator knows these shapes. `${tasks.readout.counts[0]}` on a single-point
circuit is rejected with "counts is the histogram itself", and an output of a
list-form task used without an index is rejected too. So is an index past the
end of a sweep, `${tasks.scan.counts[20]}` on five points, when the number of
points is known from the document and the run's inputs (`--set` included);
when only the run can tell, the run reports it.

### 8.3 `estimate`

```yaml
energy:
  estimate: ansatz
  observables: [zz_chain, x_field]
  bind: {theta: {from: 0, to: pi, points: 21}, phi: [0.4, 0.8]}
  precision: 0.02
```

| Field | Meaning |
|---|---|
| `estimate` | A circuit name, or a list of `{circuit, observables, bind}` entries. |
| `observables` | An observable name or a list of names. |
| `bind`, `sweep` | Parameter values (8.1). |
| `precision` | Target precision for the job: a number above 0. |
| `options` | `EstimatorOptions`: `resilience_level`, `resilience.zne*`, `resilience.pec*`, `twirling`, `dynamical_decoupling`, ... |

| Output | Value |
|---|---|
| `values` | The expectation values, **keyed by observable name**, each in the shape of the sweep (a number at a single point): `${tasks.energy.values.zz_chain}`. |
| `std_errors` | The standard error of each value, keyed and shaped the same way. |
| `result`, `job_id` | The `PrimitiveResult` and the job ID. |

Indexing by position (`values[0]`) or by an observable the task does not have
is rejected by the validator.

### 8.4 `execute`

Runs a `QuantumProgram` through the Executor primitive exactly as described,
with no implicit suppression or mitigation (IBM's directed execution model,
which is in beta).

```yaml
run:
  execute:
    - {circuit: ghz, randomizations: 32}     # boxed circuit: a samplex item
    - plain                                  # unboxed circuit: a circuit item
  shots: 64
```

| Field | Meaning |
|---|---|
| `execute` | A circuit name, or a list of circuit names and item entries. |
| `shots` | Required. Shots per item, or per randomization for samplex items. A whole number of at least 1, as are `randomizations` and `chunk_size`. |
| `meas_level` | `classified`, `kerneled`, `avg_kerneled` or `both`. |
| `noise_maps` | Mapping of noise reference to `PauliLindbladMap`, normally `${tasks.<learner>.noise_maps}`. |
| `options` | `ExecutorOptions`. |

An item names a `circuit`. If the circuit is boxed (it has `boxing` or `box`
ops) the item is a **samplex item**: the script builds the template and samplex
and draws `randomizations: N` samples (or an explicit `shape`). Otherwise it is
a **circuit item**. `as: circuit` or `as: samplex` forces the choice. Other item
fields: `bind`, `chunk_size` and `samplex_arguments`. A samplex argument key
without a reference suffix addresses a whole family:
`samplex_arguments: {noise_scales: 2.0}` sets every `noise_scales.<ref>` input.

| Output | Value |
|---|---|
| `counts` | Joint-bitstring histograms in the item's leading shape: one histogram for a circuit item, one per randomization for a samplex item. Measurement twirling records flipped bits together with the flips; `counts` has the flips undone. `null` for IQ readout. |
| `result` | The raw `QuantumProgramResult`, including `measurement_flips.<register>` arrays. Raw twirled bits are **not** the circuit's outcomes until the flips are applied. |
| `job_id` | The job ID. |

### 8.5 `learn_noise`

Learns a Pauli-Lindblad model for each unique box that carries an
`inject_noise` annotation.

| Field | Meaning |
|---|---|
| `learn_noise` | A boxed circuit, or a list of them. |
| `implementation` | `client` (default; runs through the Executor) or `server`. |
| `options` | `NoiseLearnerV3Options`. |

Outputs: `result`, `job_id`, and `noise_maps` (noise reference to map), ready to
pass to an `execute` task. Locally this verb needs a fake backend; plain Aer has
no fixed qubits to learn on.

### 8.6 `calibrate`

`calibrate: target` requests an in-session recalibration of the backend
(experimental in Qiskit). Field: `options`. Output: `job_id`. Requires
`target.mode: session` and a real backend.

### 8.7 `minimize`

A variational loop: `scipy.optimize.minimize` over an estimator cost function.

```yaml
search:
  minimize: hamiltonian              # the observable to minimize
  circuit: ansatz
  initial: {random: {seed: 3}}
  optimizer: {method: COBYLA, max_iterations: 200}
```

| Field | Meaning |
|---|---|
| `minimize` | The cost observable. |
| `circuit` | The ansatz. |
| `initial` | Starting values: a list of numbers in the circuit's parameter order, `{random: {seed, low, high}}` (default range −π to π), or a reference. A number may be written as an expression, as in `bind`. Without `seed`, the random values follow the seed of the run (5.2). |
| `optimizer` | `method` (default `COBYLA`; any method of `scipy.optimize.minimize`), `tolerance`, `max_iterations`, and `options`, which pass to the optimizer unchanged. |
| `precision`, `options` | As for `estimate`. |

| Output | Value |
|---|---|
| `parameters` | The best parameter values found, in the circuit's parameter order. |
| `value` | The cost at those values. |
| `evaluations` | How many times the cost was evaluated. |
| `history` | The cost at every evaluation, in order. |

**Every evaluation is recorded as it completes**, in `<task>.evals.jsonl` in
the run's directory: its number, the parameter values, the value, the standard
error and, on a quantum computer, the job's ID. The line is flushed to disk
each time, and on a quantum computer the job's ID is written before the job is
waited for (it is also in the event log, so `qwl collect` lists the jobs and
the number of evaluations so far while the loop runs or after it is
interrupted). While it runs, the loop reports the evaluation count and the
best value so far on standard error, unless the run is quiet (`-q`).

**An interrupted `minimize` is continued without evaluating anything twice.**
`--resume` starts the optimizer again from the same starting point with the
same seed (5.2), so it asks for the same points, and each is answered from the
record, matched on the exact parameter values. A job that had been submitted
and not collected is fetched by its ID. Only evaluations that are not on
record are run or submitted, and the result is that of an uninterrupted run
with the same seed. If the optimizer asks for a point that is not on record
before the record runs out, the replay has diverged from the interrupted run
(the optimizer's own state was not the same, for instance because its version
changed): the script says so, goes on from there, and still evaluates only
points that are not on record.

### 8.8 `compute`

Calls a function of yours with keyword arguments, inside the driver process.
The function is named under its language; `python` is the one available.

```yaml
solve:
  compute: {python: "lib.ising:merge_and_solve"}     # or an addon, e.g. qiskit_addon_sqd.qubit:solve_qubit
  args: {samples: "${tasks.sample.samples}", hamiltonian: "${observables.hamiltonian}"}
  resources: {cpus: 48, memory: 180G}
```

Output: `result`, the return value. Arguments are passed as live objects, so
the samples arrive as a Qiskit `BitArray` and an observable as a
`SparsePauliOp`, with nothing written to disk. This is how Qiskit's Python
addons enter a workload. Packages of known addons are added to
`requirements.txt` automatically; list others under `requires.python`.

A function that has a parameter named `seed` is given a seed for its own
randomness, unless `args` passes one: a whole number worked out from the seed
of the run (5.2), different for each task and each iteration of a `repeat`.
Use it as `numpy.random.default_rng(seed)`, and the classical side repeats
with the run as well.

`compute` is the convenient form when the classical code is Python. Classical
code in any other language is a program, started with `launch`.

### 8.9 `launch`

Starts an external program and waits for it. The program can be written in
anything: this is the language-independent way to run classical code, and the
usual one for compiled HPC solvers.

```yaml
diagonalize:
  launch: [python, lib/diagonalize.py, "--bits=${task.dir}/bits.npy", "--sites=${inputs.sites}"]
  files:
    bits.npy: ${tasks.sample.samples}           # written into ${task.dir} before launch
  capture: json
  mpi: true
  resources: {nodes: 4, mpi_tasks: 128, cpus: 8}
```

| Field | Meaning |
|---|---|
| `launch` | The argument list. References become strings. |
| `files` | File name to value. Each value is written into the task's directory before launch; the extension picks the format (below). |
| `stdin` | A value sent to the program as JSON on standard input. |
| `env` | Extra environment variables. |
| `capture` | `none` (default), `text`, or `json` (parse standard output as the result). Standard error always goes to the log. |
| `timeout` | Stop the program after this long (`90s`, `30m`, ...). |
| `mpi` | Start through the MPI launcher: `srun --kill-on-bad-exit=1 -n <mpi_tasks>` under Slurm (with `--input=0` when `stdin` is used, so one rank reads it), `mpirun -n <mpi_tasks>` otherwise. Change it with `runtime.mpi_launcher` or the `QWL_MPI_LAUNCHER` environment variable. |
| `resources` | Classical resources (section 9.4). |

| Extension | Written as |
|---|---|
| `.txt` | Text. Samples are written one bitstring per shot, one per line. |
| `.json` | JSON, with arrays as lists. Samples are written as a histogram, an observable as its Pauli terms (section 7). |
| `.npy` | For programs that read NumPy files: an array. Samples become a boolean matrix with one row per shot and one column per bit. |
| `.pkl` | For Python programs only: a pickle of the object. |

Samples from a sweep are pooled over its points in `.txt` and `.npy`.

Two ways to hand data to a program, then: `files` for large data, `stdin` for a
small request. The program runs in the workload's directory. `${task.dir}` is
`<state directory>/<task name>`. Output: `result`.

### 8.10 `invoke`

Calls a remote function and waits for its result.

```yaml
solve:
  invoke: kipu-quantum/iskay-quantum-optimizer     # provider/title in the IBM Quantum Functions catalog
  args: {problem: "${inputs.problem}", backend_name: "${target.backend_name}"}

refine:
  invoke: my-refinement                            # a managed workflow you uploaded, by title
  service: managed_workflow
  args: {seed: 7}
```

`args` are passed unchanged; each function documents its own. Outputs:
`result`, `job_id`. The job ID is journalled, so `--resume` re-attaches.

An `invoke` task cannot run inside a managed workflow (section 9.3), and is an
error there: a managed job reaches only IBM's private network, and the
Functions catalog client connects to IBM's public hosts. Call the function
from a workload run from here, before or after the workflow.

### 8.11 `repeat`

A loop between jobs: the inner tasks run on every iteration, and later
iterations can depend on earlier results. (Feedback *within* a shot is written
in the circuit, section 6.1.)

```yaml
refine:
  repeat:
    sample:
      sample: evolve
      bind: {k: "${loop.index}"}
    solve:
      compute: lib.ising:merge_and_solve
      args: {samples: "${tasks.sample.samples}", prior: "${loop.state.bitstrings}"}
  max_iterations: 8
  state: {bitstrings: null}
  update: {bitstrings: "${tasks.solve.result.bitstrings}"}
  until: {change_in: "${tasks.solve.result.energy}", below: 1e-6}
```

| Field | Meaning |
|---|---|
| `repeat` | The inner tasks: a mapping, like `tasks`. Task names are unique across the whole workload. |
| `max_iterations` | Required upper bound: a whole number of at least 1. |
| `state` | Values carried between iterations, with their initial values. |
| `update` | New state after each iteration. All right-hand sides are evaluated before any assignment. |
| `until` | When to stop (below). Without it the loop runs `max_iterations` times. |

`until` takes one of three forms:

| Form | Stops when |
|---|---|
| `until: ${tasks.check.result.done}` | the referenced value is true |
| `until: {value: <ref>, below: 0.001}` | the comparison holds; one of `below`, `at_most`, `above`, `at_least`, `equals` |
| `until: {change_in: <ref>, below: 1e-6}` | the value moved by less than this since the previous iteration |

* Inside the loop, `${tasks.<inner>...}` means the current iteration. After the
  loop, it means the last iteration.
* A value from the previous iteration is carried in `state`; an inner task
  cannot refer to a task that runs later in the same iteration.
* Repeats nest. `${loop.*}` refers to the nearest enclosing repeat; an inner
  repeat starts afresh on every outer iteration.
* Every completed iteration is checkpointed (section 10).

Outputs: `iterations`, `state`, and `converged` (true when `until` stopped the
loop, false when `max_iterations` did).

### 8.12 Defaults

```yaml
defaults:
  sample: {shots: 4096, options: {twirling: {enable_measure: true}}}
  estimate: {precision: 0.02}
```

`defaults` gives `shots`, `precision` and `options` to every task of a verb
(`sample`, `estimate`, `execute`, `learn_noise`, `minimize`). A task's own
values win; options merge key by key. Each verb takes what its tasks take:
`shots` for `sample` and `execute`, `precision` for `estimate` and `minimize`,
`options` for all five. The other combinations (`defaults.estimate.shots`, say)
are accepted and have no effect; the validator notes them.

## 9. Runtime

`runtime` says where the classical side of the workload runs and how it reaches
the QPU. The default is `client`.

### 9.1 `client`

One process, wherever you start it. `qwl run` compiles and starts it;
`qwl compile` writes `workload.py` for you to start. `state_dir` moves the
folder that holds the workload's runs (section 10).

### 9.2 `slurm`

```yaml
runtime:
  type: slurm
  coupling: tight            # tight (default) | loose
  qpu_access: qrmi           # qrmi (default) | cloud
  qpu: [ibm_kingston]        # resources for --qpu; defaults to target.backend
  partition: hybrid
  account: proj123
  qos: normal
  modules: [python/3.12]
  venv: $HOME/.venvs/qwl
  setup: ["export OMP_PROC_BIND=close"]
  resources: {walltime: 4h}
  sbatch: ["--exclusive"]    # extra directives, written verbatim
  state_dir: /scratch/$USER/run1
  mpi_launcher: srun --mpi=pmix
```

**Coupling** chooses between the two established quantum-HPC patterns.

* `tight` — *accelerator style*. One allocation holds the CPUs and the QPU.
  The compiler writes one `job.sbatch` that runs the whole workload. The
  allocation takes the largest request of any task for each resource and the
  sum of the task walltimes, unless `runtime.resources` says otherwise.
  `repeat` requires this coupling. Tasks pass data in memory.
* `loose` — *workflow style*. Every top-level task is its own job with its own
  resources. The compiler writes `<task>.sbatch` per task, `qwl-preflight.sbatch`
  (a short job that checks the classical side in the jobs' environment, which
  every task's job waits for; section 10) and a `submit.sh` that chains them
  with `--dependency=afterok`. Only jobs that contain a quantum
  task request the QPU. Tasks pass data through the directory of the run, which
  must be on a file system every job can see. `submit.sh` makes that directory,
  a new one for every submission, and hands it to the jobs in `QWL_STATE_DIR`,
  so the jobs of one run read and write only there. Set `QWL_STATE_DIR`
  yourself before calling `submit.sh` to choose the directory.

**QPU access.** With `qrmi`, jobs request the QPU with `#SBATCH --qpu=<names>`
(the option the SPANK plugin for QRMI adds) and the generated code reaches it
through the Quantum Resource Management Interface: `QRMIService().resource(name)`,
`qrmi.primitives.ibm.get_backend`, and the QRMI `ExecutorSampler`,
`ExecutorEstimator` and `Executor`. Endpoints and credentials come from the
site's QRMI configuration, not from the workload. With `cloud`, compute nodes
call IBM Quantum Compute Service directly, which needs outbound network access
and an account. The generated code needs `qrmi` 0.27 or newer, the release
that added those three classes, and `requirements.txt` says so.

**What the plugin gives a job.** QRMI finds its resources in the job's
environment. For a job that asked for `--qpu=ibm_kingston`, IBM's guide has the
plugin set `SLURM_JOB_QPU_RESOURCES=ibm_kingston` and `SLURM_JOB_QPU_TYPES`;
`qrmi` 0.28 reads those and, first, the newer names `QRMI_JOB_QPU_RESOURCES`
and `QRMI_JOB_QPU_TYPES`. The plugin also sets one variable per setting of the
resource, prefixed with its name, such as `ibm_kingston_QRMI_IBM_QCS_ENDPOINT`,
taking them from the site's `qrmi_config.json`. And it acquires the resource
for the job and releases it when the job ends; for an IBM Quantum Compute
Service resource, acquiring opens a session. The generated script reads nothing
else from Slurm, so it also runs where those variables were set some other way.

**Running it.** `qwl run` on a workload whose runtime is `slurm` compiles it,
hands the job files to `sbatch` (`sbatch --wait job.sbatch`, or `submit.sh`
with each job waited for), and prints the outputs when the jobs have ended,
with a note on standard error of which scheduler ran them and how each job
ended. The scheduler is the `sbatch` on `PATH`. Where there is none, QWL sets
up its stand-in (below) under `~/.qwl/slurm-standin` and uses that, and says
so. The `qwl_simulate` tool does the same for an agent, on simulators only,
and returns the jobs and the job files. The jobs run `python` as the
interpreter that ran `qwl`, unless the profile names a `venv` or `modules`.
Every such run gets a directory of its own, as any run does (section 10).
With `coupling: tight`, `--resume`, `--force` and `--detach` are passed on to
the script. On an IBM backend `qwl run` needs the approval code of the plan,
as it does for any run that uses QPU time; `qwl plan` prints it. The stand-in
QWL sets up for itself is given no QPU, so such a run reaches a machine only
through a real cluster, or a stand-in to which you have named one.

**Without a cluster.** `qwl slurm-standin DIR` writes five commands into
`DIR/bin`: `sbatch`, `srun`, `squeue`, `sacct` and `scancel`. With that
directory first on `PATH`, `sbatch job.sbatch` and `./submit.sh` run the
generated files on this machine, unchanged. Moving to a cluster changes
nothing in the workload, the profile or the generated files; there the same
names are Slurm's. The stand-in

* reads the `#SBATCH` lines and the command line, numbers the job, runs the
  script in the submit directory with the `SLURM_*` variables set, and writes
  the output file (`%j` and `%x` are filled in);
* holds a job until the jobs named by `--dependency=afterok:` have succeeded,
  and leaves it pending for ever if one of them fails, as Slurm does;
* ends a job at its `--time` limit;
* measures what each job used: the peak memory of its processes (all of them
  together), its CPU time and its wall time, recorded in the job's record
  beside what it requested;
* ends a job that uses more memory than it asked for (`--mem`, or
  `--mem-per-cpu` times its CPUs), with the state Slurm gives such a job,
  `OUT_OF_MEMORY`, and says by how much. Set `QWL_STANDIN_MEMORY=warn` to let
  the job finish and only report the overrun;
* runs jobs whose dependencies are met at the same time, as a cluster does, as
  long as the CPUs they request (`--cpus-per-task` times `--ntasks`) fit this
  machine; a job that does not fit waits with the reason `Resources`.
  `QWL_STANDIN_CPUS` sets how many CPUs that is (default: this machine's), and
  `QWL_STANDIN_CPUS=1` runs one job at a time;
* with `--wait`, or `SBATCH_WAIT=1` in the environment, returns when the job
  has ended, with its exit code. Use it where background programs do not
  survive, such as an agent's cloud machine: `SBATCH_WAIT=1 ./submit.sh`;
* for `--qpu=NAMES`, sets the variables above from `DIR/qrmi_config.json`,
  which has the plugin's format. `qwl slurm-standin DIR --qpu ibm_kingston`
  writes an entry for an IBM backend. Its values may name a variable of the
  submitting environment as `${NAME}`, so the file refers to
  `${QISKIT_IBM_TOKEN}` and holds no key. That is the stand-in's one addition
  to the format. A resource the file does not define is dropped from the
  job, as the plugin drops it;
* `srun` starts the program once. Set `QWL_STANDIN_MPIRUN` to an MPI
  launcher, such as `mpirun --oversubscribe`, to start all the tasks.

QRMI is not stood in for: the job uses the installed `qrmi` package and reaches
IBM with it. So a job file that asks for a configured QPU, handed to `sbatch`
by hand, **uses QPU time, and nothing asks first**; the approval code that
`qwl run` and `qwl submit` require does not apply to a generated file run
directly, here or on a cluster. Name a
backend with `--qpu` only when you mean jobs to reach it.

It is a check of the generated files, not of a cluster, and it says so every
time. After a run through the stand-in, `qwl run` prints for every job how it
ended and what it used beside what it requested, for example

```
job 2      solve            COMPLETED     wall 41.2s of 10m, cpu 38.9s on 4 CPUs requested, memory 1.2 GB of 8.0 GB requested
job 3      big              OUT_OF_MEMORY wall 2.1s of 5m, cpu 0.4s on 1 CPU requested, memory 3.0 GB of 1.0 GB requested
           over_memory: peak 3.0 GB of 1.0 GB requested: a real cluster would kill this job
```

followed by one line that lists what the stand-in did not test: queueing and
scheduling (partitions, accounts, QOS), CPU and GPU limits (a job that uses
more cores than it asked for is noted, not held back), nodes and MPI across
them, the cluster's own software and file systems, and acquiring the QPU
through the scheduler: each quantum job is submitted on its own, as in
`mode: job`, where the plugin would run them inside a session. The
`qwl_simulate` tool returns the same: `usage` for each job, and `not_tested`. Options it does not act on are accepted when written as
`--name=value`. Job arrays, `--wrap` and dependency kinds other than `afterok`
and `afterany` are refused. `sbatch --version` says what it is. With the
stand-in, `qwl run` hands over all the jobs of a one-job-per-task workload at
once and waits for them; with Slurm itself it waits for each in turn.

### 9.3 `managed_workflow`

```yaml
runtime:
  type: managed_workflow
  title: ising-diagonalization
  compute_profile: {cpu: 24, memory: 120, gpu: 1l40s}    # or a profile id string
  include: [lib]                 # files and folders uploaded with the entrypoint
  wheels: ["dist/*.whl"]         # your own wheels, uploaded and installed
  env_vars: {OMP_NUM_THREADS: "8"}
  tags: [sqd]
```

The compiler writes `source/entrypoint.py` (the workload, reading its inputs
with `get_arguments`, reporting stages with `update_status` and saving
`outputs` with `save_result`), copies `include` and any circuit files into
`source/`, and writes `deploy.py`, which resolves the compute profile, uploads
the workflow and starts a run. `source/` holds only what this compile put
there.

**Files.** Every file a managed workflow names has to be there to upload: an
`include` entry or a circuit or observable file that is not found is an error.
So is a module of the workload's own (a `.py` file or package beside it, which
a `python:` circuit, an instruction or a `compute` task calls) that `include`
does not upload: at IBM it would be imported from whatever is there under that
name.

IBM adds an upload's files to what earlier uploads under the same title left.
So `deploy.py` checks `source/` against the planned files before it contacts
IBM (status 5 if they differ), and after the upload removes every other file
from the workflow's folder at IBM. The entrypoint carries the list of planned
files with their SHA-256, and before anything is imported from them it stops
with `cannot start: the files beside the entrypoint are not the ones of the
plan, ...` if one is missing or different, or if a module the plan does not
name (`.py`, `.pyc`, `.so`) is beside it. IBM's own
`fleet_custom_job_wrapper.py` is allowed.

**Packages.** IBM's managed environment installs nothing a workflow asks for,
and a job has no network to fetch anything. QWL therefore uses what the
environment has as it is, and uploads every other package the entrypoint needs
as a wheel. What the environment has is a snapshot measured at IBM
(`src/qwl/data/managed-image.json`, regenerated by
`tools/snapshot_managed_image.py`). The packages the entrypoint needs are those
of its `requirements.txt` (section 10), together with what they need in turn.
`qiskit-ibm-catalog` is included only when the workload's `requires` names it;
otherwise only `deploy.py` uses it.

* A package in the environment is used in the version there, if that version
  fits what is asked for. If it does not, that is a conflict, and compiling
  stops. With `--ignore-conflicts` on `qwl plan`, `qwl compile` and `qwl deploy`,
  a version the workload's `requires` asks for is uploaded, and is used in place
  of the environment's copy. `qiskit`, `qiskit-ibm-runtime`, `qiskit-serverless`
  and `numpy` are never replaced, because the workflow machinery runs on them.
* Any other package is uploaded as a wheel for the environment (CPython 3.12,
  Linux x86_64). The version is the one installed where QWL runs, if that fits
  both what is asked for and the environment; otherwise the newest version that
  fits. The plan says when that happens, for example `qiskit-ibm-catalog 0.22.0
  is uploaded (0.22.1 here needs qiskit-serverless~=0.38.1; IBM has 0.38.0)`.
* Wheels come from PyPI. With `--wheelhouse DIR` (or `QWL_WHEELHOUSE`) they come
  from that folder only. They are kept in `wheels/` in QWL's home
  (`QWL_WHEEL_CACHE`), together with each list once it is worked out, so
  planning, compiling and deploying the same workflow use the same files. A
  package with no such wheel stops compiling, with the advice to build one and
  list it under `runtime.wheels`.
* The workload's own `runtime.wheels` are uploaded and installed with the rest.

The bundle holds the wheels in `wheels/`, and `requirements.txt` lists every
package with the version it has at IBM, marked `# in IBM's image` or
`# uploaded as a wheel`. The plan lists each wheel with its size, its source and
the start of its SHA-256.

**What runs is what was planned.** The approval code covers each wheel's file
name and SHA-256. `deploy.py` checks the files in `wheels/` against that list
before it contacts IBM, and refuses with status 5 if they differ. After the
upload, it removes every wheel from the workflow's file area at IBM, because
IBM's installer would install any wheel it found there, and then uploads the
planned ones.

The entrypoint carries the same list, and checks it before anything imports a
package:

1. The file area (`/function_user_data/wheels`) has to hold exactly the planned
   files, byte for byte. Otherwise it stops with `cannot start: the uploaded
   wheels are not the ones of the plan, ...`, before its first task.
2. It installs them offline and puts them first on the path.
3. It makes the preflight checks of section 10, which confirm every package's
   version.

A workflow that uses no QPU time needs no approval code, and gets the same
checks.
 Managed workflows are a beta service; a job runs
on one node for at most 24 hours with no outbound network access, and the
validator applies the limits it can check.

**Deploying, and collecting the result.** `qwl deploy FILE` compiles the
bundle into a run folder of its own, uploads the workflow and starts it, and
returns at once with the run's ID and IBM's job ID, both on record. It says
what it uploads: the title, the files and the wheels. `qwl collect RUN`
(and `qwl_collect`) then asks IBM where the job stands and, once it has ended,
downloads the result into the run's record. If the download fails, the run
stays collectable: the result is kept at IBM, the error says which host was
not reached, and the next `qwl collect` fetches it. `--no-run` uploads only.

**What a run says about itself.** A job's state folder goes with the job, so
the entrypoint saves its run record beside the outputs, under the key `_qwl`
(no output can be named so: output names start with a letter). It holds the
run's seed, how it ended, its document identifier and, when the workload has an
`expect` section, what each expectation came to. `deploy.py` takes it out of
the result, prints the seed and the expectations, and keeps it in its record.
`qwl collect` reports the seed, `expectations` and `expectations_passed` as for
any run. The tasks report their progress at IBM, so `tasks_completed` stays
empty until the workflow has completed, and then names every task. QWL does not
fetch the QPU usage of a managed workflow's jobs, which are submitted at IBM:
for one on an IBM backend, `qwl collect` says so (`usage_not_reported`) instead
of giving a `usage`. A collected managed run that simulated its quantum tasks counts as a
simulation of its document for the rule of section 10.1: if it failed its
expectations, a hardware plan of the same document gets no approval code.

**A workflow that uses QPU time needs the approval code of its plan**, as a
run on a backend does. `qwl plan` for a managed workflow lists what would be
uploaded and, for an IBM backend, ends with the approval code. For a managed
workflow the code covers, beyond the document, the built circuits and the
files the workload names (section 14): the generated entrypoint, the included
files, and every wheel uploaded with it (its name and SHA-256). `qwl
deploy` needs `--approve CODE` to run such a workflow (or a yes at a
terminal); uploading alone needs no code. `qwl compile` takes `--approve CODE`
too. Compiled without it, a workflow for an IBM backend gets a `deploy.py`
that uploads (`--no-run`) and refuses to run, saying why. A workflow whose
quantum tasks are simulated inside the managed environment needs no code.

IBM runs an uploaded workflow for any program that calls it
(`ManagedWorkflowClient().load(title).run()`), and does not ask for QWL's
code. So the entrypoint carries the backend and the approval code it was
compiled with, and one that uses QPU time and was compiled without the code
refuses to start where it runs, before anything else: `cannot start: this
workflow uses QPU time on ... and was compiled without the approval code of its
plan`. An upload without the code is there to be looked at; it does nothing
until one compiled with the code replaces it. A workflow uploaded with the code
runs whenever it is called, as often as it is called: IBM keeps no count, and a
template (14.1) does not cover it.

The entrypoint of an approved workflow carries the hashes of the planned
circuits. It builds its circuits where it runs, at IBM, and compares each with
the plan before its first task. If one differs, it stops with `cannot start:
circuit '...' as built here is not what the approved plan holds`, and no QPU
time is used. (The canonical form is text that Qiskit writes; a different
Qiskit version in IBM's environment could write the same circuit differently,
and the message names both versions.)

**The generated files work on their own.** `python deploy.py` uploads, runs,
prints the job's ID as soon as the job exists, waits and prints the result.
`--no-wait` stops after printing the ID. `--job JOB_ID` fetches the result of
a job started earlier and uploads and runs nothing; that is how to get a
result whose download failed. `--record FILE` writes what happens to a JSON
file as it happens.

**Without IBM.** `qwl managed-standin DIR` writes a stand-in for IBM's
managed-workflow service: a `qiskit_ibm_catalog` in `DIR/lib` that keeps
workflows in folders under `DIR` and runs their jobs on this machine. With
`DIR/lib` first on `PYTHONPATH`, the generated `deploy.py` runs unchanged, and
says on standard error that it met the stand-in. Job IDs start with `standin-`.
What a job meets is what it meets at IBM:

* the files of every upload under its title, so the checks above apply;
* its wheel area (`QISKIT_FUNCTIONS_WHEELHOUSE`), where `deploy.py` put the
  planned wheels;
* the variables IBM's environment sets, and the workflow's `env_vars`;
* a `qiskit_serverless` for its arguments, its stages (`RUNNING: MAPPING` and
  so on) and its result.

A job runs with IBM's versions of the packages it uses from IBM's image (those
marked `# in IBM's image` in `requirements.txt`). They are installed into a
Python environment made from this machine's Python 3.12 at a workflow's first
job, and kept under `DIR/envs`. `--python current` runs jobs with this Python
and its packages instead.

A job of the stand-in has no IBM credentials, no proxy, and a home folder of its
own, so a saved account is not found either. It reaches this machine only:
Python's sockets refuse any other host, and `get_runtime_service` refuses. So
compile the workflow for a simulator. `--qpu NAMES` lets jobs reach IBM's job
service and use those backends, with the key in `QISKIT_IBM_TOKEN`. A job gets
those backends only: by name, in a listing, and as `least_busy`. That uses
QPU time, and `deploy.py` still runs such a workflow only with the approval
code of its plan.

What a job used (CPU time, peak memory, wall time) is written to its
`usage.json` and its log, beside what its `compute_profile` asks for, or as
they are when the workflow asks for no size. It is reported, not enforced. Every job's log also lists what a job that ends there
has not shown:

* IBM's full image;
* signing in, and IBM's queue;
* the profile's limits and GPUs;
* IBM's network rules;
* the Functions catalog.

Jobs can be cancelled. `QiskitFunctionsCatalog` is refused: catalog functions
run only at IBM.

`qwl deploy FILE --standin DIR` sends the workflow to the stand-in in `DIR`
instead of IBM, and `qwl collect RUN` follows it there. No IBM account is
needed, unless the workflow uses a backend the stand-in was set up with. A
workflow for a backend the stand-in was not set up with is refused before
anything is uploaded. The run's record says where it ran: `standin` holds the
stand-in's folder, what the job used beside its compute profile, and
`not_tested`. For a workflow on a backend it also holds `qpu_jobs`: the QPU
jobs the workflow submitted from this machine, each with its task and backend.
IBM has the usage of each by its ID; QWL does not fetch it. `qwl collect`
prints all of these. Like a run at IBM, a collected stand-in
run that simulated its quantum tasks counts as a simulation of its document for
the rule of section 10.1. The plan names the run, and says it was on the
stand-in.

An agent reaches the stand-in through `qwl_simulate`, on a server started with
`qwl mcp --managed-standin DIR`. The tool deploys the workflow there, waits up
to `timeout_seconds` (and cancels the job after that), and returns its outputs,
seed and expectations, with `managed_standin` (what its job used, and
`not_tested`). It takes no `seed`; a workflow repeats a run through
`target.seed`. A server started without the option refuses a managed workflow.
So does one whose stand-in was set up with `--qpu`, which the server also
refuses to start with.

This deploys the *whole workload* as a managed workflow. To *call* a workflow
that is already uploaded from inside another workload, use `invoke` with
`service: managed_workflow`, in a workload that runs from here: `invoke` is an
error inside a managed workflow (8.10).

### 9.4 Resources

```yaml
resources: {cpus: 8, memory: 240G, gpus: 1, nodes: 4, mpi_tasks: 128, walltime: 2h}
```

| Field | Slurm directive |
|---|---|
| `cpus` | `--cpus-per-task` |
| `memory` | `--mem` |
| `gpus` | `--gres=gpu:N` |
| `nodes` | `--nodes` |
| `mpi_tasks` | `--ntasks`, and `-n` of the MPI launcher |
| `walltime` | `--time` |

`compute` and `launch` tasks accept `resources`. They are requests for the
scheduler; the client runtime ignores them, with a note.

## 10. Outputs, state and recovery

`outputs` names the final values of the workload. They are printed as JSON on
standard output (progress goes to standard error) and written to
`outputs.json` in the state directory. `qwl run` on a terminal shows them in a
readable form instead, with histograms as bars; `--json` keeps the JSON. NumPy
arrays become lists, samples become histograms, observables become their Pauli
terms, and other objects are written with `repr`. The JSON is strict: a NaN or an infinity is written as
`null`, with a note on standard error. In a managed workflow, `outputs` is the
saved result.

**Every run has a directory of its own, and no run replaces what another
wrote.** The runs of a workload are kept side by side:

```
.qwl/<name>/                  the workload's folder (runtime.state_dir moves it)
  runs/<run id>/              one run: its record, event log, task results and outputs
  latest -> runs/<run id>     the newest run
```

A run's ID is the workload's name, the time it started and four random
characters, such as `bell-20261205-150824-ca4b`. `qwl run` and the generated
script both work this way, with the same code. Whoever starts the script may
instead name the directory of the run in `QWL_STATE_DIR`: `qwl submit`, the
agent tools and `submit.sh` do, each with a new directory per run. If a new
run is started in a directory named that way which already holds a run, the
earlier run's files are moved into `earlier/` inside it, not deleted. Runs are
only ever removed by `qwl runs prune`, when asked (section 14).

Before runs had directories of their own, QWL kept one run directly in
`.qwl/<name>/`. Such a run is still a run: `--resume` continues it where it
is, under the folder's name as its ID, and a new run of the same document is
refused while it is waiting for a job, as for any run. `qwl runs prune` leaves
it alone.

### 10.1 Expectations

Validation checks that a workload is well formed, not that its answer makes
sense. `expect` is where a workload says what a correct result looks like, so
that every run can check it:

```yaml
expect:
  - {value: "${tasks.sqd.result.distinct_bitstrings}", at_least: 100}
  - {value: "${tasks.sqd.result.energy_hartree}", below: "${tasks.hamiltonian.result.hartree_fock}"}
  - name: only_bell
    value: ${tasks.sample.counts}
    only_keys: ["00", "11"]
    tolerance: 0.02
    note: A Bell pair gives 00 or 11.
```

Each entry names one value by reference and makes one comparison.

| Field | Meaning |
|---|---|
| `value` | A reference to the value to check: a task's output or part of it, or an input. |
| `below`, `at_most`, `above`, `at_least` | The value is a number, compared with a number or with another reference. These are the words of a repeat's `until`. |
| `equals` | The value equals this (any value, or a reference). |
| `only_keys` | The value is a histogram of counts, and its shots fall on these bitstrings only. `tolerance` is the fraction of shots allowed on other bitstrings (default 0), which is what makes the check usable on hardware. For a sweep or several circuits, every histogram has to pass. Spaces in a bitstring are ignored. |
| `name`, `note` | Optional: a name for reports (default `expect[n]`), and why the result is expected. |

The expectations are evaluated after every run, on simulators and hardware
alike, once all tasks have finished (not in a dry run). Each one is reported
as `passed`, `failed` or `not evaluated`, the last with the reason: the value
could not be read from the results, or is not a number. A failed expectation
changes nothing else: the outputs are printed and saved as ever, and the exit
status is that of the run. The results go to `expect.json` and to
`expectations` in the run record, into the event log, into the summary `qwl
run` prints on standard error, and into what `qwl_simulate` and `qwl collect`
return (`expectations`, and `expectations_passed`).

**Before a hardware run.** `qwl plan` for an IBM backend looks for the latest
finished simulator run of the same document: the same workload and inputs,
whatever the target. A managed workflow that simulated its quantum tasks
counts once its result is collected (9.3). The plan says in plain words what it found: that the run
passed its expectations, that no such run was found (so it is not known), or
that it failed them. In the last case the plan gives **no approval code**, and
says so, so the run cannot be submitted through QWL. `--allow-failed-expect`
(`allow_failed_expect: true` for the `qwl_plan` tool) gives the code all the
same, and the plan then says that it was asked for. `qwl validate --json`
withholds the code in the same case. The check is made when the plan is
made.

Statically, the validator checks that each reference resolves, that a number
is compared with a number or a reference, that `only_keys` is given a
histogram and the numeric words are not, and that `tolerance` goes with
`only_keys`.

### 10.2 State

Inside one process, tasks hand each other live Python objects. Between
processes, and for recovery, the directory of the run (the **state
directory**) holds:

| File | Written | Purpose |
|---|---|---|
| `<task>.pkl` | when a top-level task finishes | Its outputs, for `--task`, `--resume` and other Slurm jobs. |
| `<task>.job.json` | after a job is submitted, before waiting for it | The job ID and, inside repeats, the iteration it belongs to. Written for tasks on real backends and for `invoke`. |
| `<repeat>.loop.pkl` | after each iteration | Iteration number, state and that iteration's task outputs. |
| `<repeat>.partial.pkl` | as each task of an iteration finishes | That task's outputs, so an iteration interrupted after it is continued from it. |
| `<task>.evals.jsonl` | as each evaluation of a `minimize` completes | The evaluations (8.7): what `--resume` answers the optimizer from. |
| `<task>/` | by a `launch` task | Its `files`. |
| `circuits.pkl` | at the start of a run that was approved from a plan | The circuits of that plan, which are the ones the run sends. `--resume` uses them. |
| `backend.json` | when the script connects to an IBM backend | The backend's name. With `least_busy`, this is the machine that was chosen, and `--resume` reads it to stay there. |
| `fingerprint` | at start | Identifies the workload and input values the directory belongs to. |
| `run.json` | at start, and when the run ends | The run record: the run's ID, the workload's name, when it started and finished, its `status` (`running`, `completed`, `partial` when only some tasks have run, `waiting` for a job, `failed`, `interrupted`), the target, the input values, the seed with where it came from (`document`, `--seed`, or `chosen for this run`), the fingerprint, and the error of a run that failed. |
| `events.jsonl` | as things happen | One timestamped line per event: run started, backend selected (with its name), task started, task submitted, job submitted (with its ID, once per job however often the run is resumed), task completed or failed, run waiting (with the job it stopped at), run completed, failed or interrupted. |
| `outputs.json`, `dry-run.json` | at the end | Final values, or the dry-run report. |
| `expect.json` | at the end | What each expectation of the workload came to (10.1). |

Result, journal and checkpoint files are written atomically. Pickles are a
private exchange format between runs of the same generated script; do not load
a state directory you do not trust.

`qwl compile` and `qwl run` also write `workload.json`, the effective document
after profiles and `--set`, and `plan.txt` next to the generated files, so a
build records exactly what it was built from.

**Before anything is submitted: the preflight.** A workload can be valid and
still unable to run, because a package is not installed or a function is
misspelled, and the quantum task comes first. So the classical side is checked
before any task starts:

* every package under `requires.python` is installed, and satisfies its version
  specifier where one is given;
* every other package that `requirements.txt` lists for the script is installed,
  and satisfies the specifier QWL gives it (`qiskit-ibm-runtime>=0.51` where a
  task uses IBM's primitives). This covers packages the script never imports
  by name: `qiskit-noise-learning`, which the runtime client loads to learn
  noise; `qiskit-aer`, which a fake backend simulates with; and
  `qiskit-qasm3-import`, which `qiskit.qasm3` loads. For a managed workflow,
  `qiskit-ibm-catalog` is checked only when its `requires` names it, since
  otherwise only `deploy.py` uses it;
* the module of every `compute` task, Python circuit source, `instruction` and
  Python observable can be imported, and the function it names exists;
* the arguments a task passes fit the function's signature, so a missing or
  misspelled argument is found at once;
* the program of every `launch` task and the MPI launcher it needs can be
  found.

The same check runs in three places. `qwl validate` and `qwl plan` make it in
the process that builds the circuits (section 13), and report what they find
as errors with their place, such as
`tasks.post: compute 'steps:psot': module 'steps' has no 'psot'; did you mean
'post'?`. The generated script makes it at the start of every run and stops
with `cannot start: ...` before the first task; the failed start is on record
as a run. `python workload.py --preflight` makes only the check. Under Slurm
with one job per task, `submit.sh` first submits a small job that runs
`--preflight` in the jobs' own environment (`modules`, `venv`, `setup`), and
every task's job waits for it (`--dependency=afterok`); with one job for the
whole workload the script checks everything at its start. Because the jobs'
environment can differ from the machine a workload is validated on, what
`qwl validate` finds for a `slurm` or `managed_workflow` workload is a note,
not an error. A missing package comes with the hint to
`pip install -r requirements.txt`.

**Running.** `python workload.py` runs everything, as a new run. `--task NAME`
runs one top-level task in the latest run of this document and these inputs
(a new run if there is none), using saved upstream results, and discards saved
results of tasks downstream of it. `--resume` continues the latest run of this
document and these inputs that did not finish; `--resume RUN_ID` continues
that run. A run of another version of the document, or of other inputs, is
never picked up. Continuing a run means:

* finished top-level tasks are not run again;
* a `repeat` continues after its last completed iteration (for nested repeats,
  the interrupted inner loop continues and completed outer iterations are
  kept). Inside the interrupted iteration, the tasks that had finished are kept
  too, so their jobs are neither submitted nor fetched again;
* a `minimize` evaluates only the points it had not evaluated (8.7);
* a task that had submitted a job but not collected the result fetches that job
  by ID instead of submitting a new one. This applies to `sample`, `estimate`,
  `execute`, `learn_noise` and the evaluations of a `minimize` on IBM Quantum
  Compute Service, to `sample`, `estimate`, `execute` and `minimize` through
  QRMI, and to `invoke`. A simulator job that was interrupted is run again.

A job stays at IBM when the script that submitted it stops, for whatever
reason, so that it can be fetched. QRMI's own job handle would stop a job that
is still queued or running when the process lets go of it; the generated
script turns that off for the jobs it submits. A run that fails while a job is
queued therefore leaves that job to run, as on IBM's client: resume the run to
use its result, or cancel the job by its ID.

A run made from a different version of the workload, or with different input
values, is not continued, whether it is named by its ID or by `QWL_STATE_DIR`:
the message says that the run is kept as it is, and that running without
`--resume` starts a new one. `--force` continues it all the same. A plain run
of an edited workload is simply a new run.

**Without waiting.** IBM's queue can hold a job for hours, and not every
machine keeps a process alive that long. With `--detach`, a task whose job can
be fetched again by its ID does not wait for it: the script records the ID,
prints

```json
{"waiting": {"task": "readout", "job_id": "d1abc...", "job_status": "QUEUED", "backend": "ibm_kingston"},
 "next": "run again with --resume --detach: ..."}
```

and exits with status 0. `--resume --detach` later fetches that job. If it has
finished, the run carries on, to the end or to the next job it would have to
wait for; if not, the same report is printed again. No job is submitted twice,
and a new run of the same document and inputs started while one is waiting is
refused unless `--force` is given (the waiting run is kept either way). The jobs this covers are the ones `--resume` can re-attach to, listed
above; any other job, and every classical step, is waited for as usual. In
batch and session modes the batch or session is closed when the script stops,
and jobs already in it still run.

`qwl submit`, the `qwl_submit` tool and `qwl collect --resume` start the
script with `--detach`, except for a workload in `mode: session`: its script
keeps running, and holds its session, until the run ends, because a session
lives only as long as the process that opened it. Stopped at each job, a
`minimize` would open a session for each evaluation, and each would wait in
IBM's queue again. `qwl collect` reports such a run as `running` while its
process works, and a run whose process was stopped (the machine restarted,
say) is continued with `qwl collect RUN --resume`, in a new session.

**Errors.** The generated script prints full tracebacks, which is what a batch
log needs. `qwl run` shortens them to one line naming the task (`-v` restores
the traceback) and adds a hint for the common ones. When the error is a host
that could not be reached, the hint names the host and says it has to be
allowed: IBM's clients report a blocked host as a problem with the
credentials ("Credentials couldn't be verified", "Unable to retrieve
instances"), which it is not. `qwl backends`, `qwl plan` and the generated
`deploy.py` say the same.

## 11. Profiles

A profile is a partial document merged on top of a workload:
`qwl compile wl.yaml -f profiles/ibm-hpc.yaml`. Several `-f` apply in order.

* Mappings merge key by key. Tasks, circuits and inputs are mappings, so a
  profile changes one field of one task by naming it.
* Any other value, including a list, replaces the base value.
* `null` removes the key.
* Under `target`, naming a `backend` removes an inherited `simulator`, and the
  other way round.

The intended split: the workload file describes the experiment and runs on the
ideal simulator as it stands; profiles hold everything about where it runs
(backend, runtime, partitions, modules, problem size, per-task resources and
hardware-only options). `--backend NAME` and `--simulator KIND` are one-line
profiles.

## 12. Execution semantics

1. Top-level tasks run in dependency order. Among independent tasks, document
   order is kept. Cycles are an error. The same holds inside a `repeat`.
2. Circuits are built, compiled and boxed on first use and cached for the
   process.
3. If any task to run is a quantum task, the mode (batch or session) is opened
   once and shared by all of them.
4. Each task reports its stage. Under a managed workflow the stage becomes the
   job's sub-status.
5. After the last task, `outputs` is evaluated, unless the run was a dry run.

## 13. Validation

`qwl validate` checks a document in two passes and reports every finding with
its path. The second pass runs only when the first is clean.

*Shape* (JSON Schema, in `schema/qwl-0.3.schema.json`): keys, types, required
fields, one source per circuit and observable, one verb per task. Unknown keys
get a suggestion.

*Meaning*:

* every reference resolves, to an output that the verb publishes, indexed the
  way that output is shaped (8.2, 8.3);
* gates exist and have the right number of parameters and qubits; bit indices
  and register names are in range, also when an input sets the size; a
  register of qubits is measured into a register of the same size;
  expressions use declared parameters, and
  every declared parameter is used by a gate; the inputs a gate uses exist and
  are numbers;
* `bind` covers exactly the circuit's parameters, when they are known; ranges
  and number expressions are well formed; parameters swept together have the
  same number of points;
* a sampled circuit has measurements; an observable has the circuit's width;
* each expectation names a value that exists and compares it with something
  of its kind (10.1);
* option names and enumerated values exist in the primitive (checked against a
  snapshot of `qiskit-ibm-runtime` 0.52.1, regenerated by
  `tools/snapshot_options.py`; the snapshot also records each option's type,
  limits and default, which the workload bench builds its editors from); when `qiskit-ibm-runtime` is installed, options
  are also type- and range-checked by its own option models;
* target rules: what the ideal simulator does not run or apply (5.1); noise
  learning and dynamical decoupling need a fake or real backend, and the
  server-side noise learner a real one; calibration needs a session and a real
  backend; a dry run cannot be in a session;
* placement rules: `repeat` needs tight coupling under Slurm; noise learning and
  dry runs are not offered through QRMI by this compiler; a managed workflow job
  runs on one node for at most 24 hours; `for` and `while` in a circuit run
  under `sample` and `execute` only.

Circuits from external sources (`qasm3`, files, `library`, `python`) are not
inspected statically, so checks that need their parameters or width apply only
to `ops` circuits.

*Built circuits.* `qwl validate` and `qwl plan` then build every circuit,
whatever its source, in a process of their own (so nothing a workload's code
does can disturb QWL, and an edited module is read afresh):

* a circuit that cannot be built is an error that names it, with what Python
  or the OpenQASM importer said;
* a circuit that Python code of the workload builds is built twice, in two
  processes. Code can build a different circuit each time it runs while giving
  the same one within a process: a fit that starts from a random point is the
  usual cause. If the two builds differ, that is an error for a hardware target
  and a note for a simulator: "circuit `lucj` changes from one build to the
  next ... Freeze its parameters". Save the fitted values to a file and have
  the function read them;
* each built circuit is written in a **canonical form**, and the hash of that
  form goes into the approval code (section 14). The canonical form is the
  circuit as OpenQASM 3, exported by Qiskit with fixed settings; box
  annotations are written out with every field, every angle is written in
  full (the exporter would otherwise write one within about 1e-9 of a
  fraction of π as that fraction), and a last line gives the global phase,
  which the export leaves out. The text is the same in every
  process for the same circuit. QPY is not used for this, because Qiskit writes
  random identifiers into it (for parameters and for custom gates), so the
  same circuit gives different bytes each time. A circuit OpenQASM 3 cannot
  express is written as a plain listing of its operations instead;
* the built circuits are saved (a pickle, the private format the state
  directory uses), so that a run approved from a plan is given those circuits.

*The classical side.* The same process then makes the preflight checks of
section 10: required packages, the functions the workload names and the
arguments it gives them. A `launch` program that is not found is a note here
(a solver may still have to be built); the run itself stops for it at its
start.

Where a run would not build the circuits on this machine (a simulator target
under `slurm` or `managed_workflow`), what building finds is a note, not an
error. Without Qiskit installed nothing is built, and a note says so.
`qwl compile`, `qwl show` and `qwl run` on a simulator do not build in advance;
the script builds as it runs. `QWL_BUILD_TIMEOUT` (seconds, default 300)
limits a building process.

Four things are not checked yet, and fail when the workload is built
([issue 45](https://github.com/JavaFXpert/qwl/issues/45)):

* an observable against a circuit whose number of qubits an input sets;
* a `sparse` observable whose `num_qubits` an input sets, against its circuit;
* a term of a `sparse` observable that names a qubit past `num_qubits`, or one
  qubit twice;
* `initial_layout`: it needs one entry for each qubit of the circuit, each of
  at least 0 and none twice.

## 14. Command line

| Command | What it does |
|---|---|
| `qwl new NAME` | Write a starter workload, `NAME.qwl.yaml`. |
| `qwl validate FILE` | Check a workload, build its circuits and check its classical side (section 13). `--static` checks the document alone and builds nothing, for an editor or a machine without the workload's own code; its result has no approval code. |
| `qwl plan FILE` | Show the target, the tasks in execution order, where each runs, each circuit's size as built (qubits, two-qubit gates, depth) and as compiled for the target, packages and artifacts. For an IBM backend, when an account is set up, one question to IBM gives the queue and checks every built circuit against the machine (below); the plan ends with the approval code. It lists the workload's expectations, and gives no approval code if the latest simulator run failed them, unless `--allow-failed-expect` (10.1). |
| `qwl draw FILE [CIRCUIT]` | Draw the circuits as text. `--compiled` draws them as compiled for the target. `--image svg` or `--image png` also saves a picture of each circuit in the current directory, black and white unless `--style color`. A document that is not valid is drawn all the same where its circuits are sound (it has no task yet, or a task of it is refused, such as a `sample` of a circuit that measures nothing): the drawings are printed, then what keeps the document from running, and the exit status is 1. Where a circuit itself is at fault there is nothing to draw. The `qwl_draw` tool does the same, and returns the errors beside the drawings. |
| `qwl show FILE` | Print the Qiskit code the workload becomes. `--all` includes the driver. |
| `qwl run FILE` | Compile and run on this machine. A workload for Slurm is submitted as its jobs and waited for, through this machine's `sbatch` or QWL's stand-in (section 9.2). `--task`, `--resume`, `--detach` (section 10), `--dry-run`, `--resume [RUN_ID]`, `--approve CODE` (see below), `--seed N` (5.2), `--force`, `--json`, `-q`, `-v`. Every run is kept under `.qwl/NAME/runs/` (section 10). After the run it prints the run's ID and the seed it used, on standard error. |
| `qwl compile FILE -o DIR` | Write `workload.py`, `requirements.txt`, `plan.txt`, `workload.json`, and Slurm or managed-workflow files. For a managed workflow that uses QPU time, `--approve CODE` gives a `deploy.py` that may run it; without the code it only uploads (9.3). |
| `qwl deploy FILE` | Upload a workload as an IBM managed workflow and start it, without waiting: prints the run's ID and IBM's job ID, and `qwl collect RUN` fetches the result (9.3). Needs `--approve CODE` (or a yes at a terminal) when the workflow uses QPU time. `--no-run` uploads only and needs no code; a workflow that uses QPU time, uploaded without the code, refuses to start when it is called. `--standin DIR` deploys to the managed-workflow stand-in in `DIR` (`qwl managed-standin`), on this machine, instead of IBM. `--wheelhouse DIR` and `--ignore-conflicts` (also on `qwl plan` and `qwl compile`) decide where the wheels for what IBM's environment lacks come from, and whether a version the workload asks for may replace IBM's (9.3). `--json`, `--home DIR`. |
| `qwl submit FILE` | Submit to an IBM backend without waiting (section 10; a workload in `mode: session` keeps its process, and its session, until the run ends). Needs `--backend` and the approval code of the plan (`--approve CODE`, or a yes at a terminal), or an approved template (`--template CODE`, 14.1; `--requester NAME` records who asked, as `qwl_submit`'s `requester` does). Prints the run's ID, the IBM job ID and the status `waiting`. Each run gets a folder of its own under `~/.qwl/agent/runs` (`--home DIR` or `QWL_HOME` moves it). `--json`. |
| `qwl collect [RUN]` | Where a run stands, with what its expectations came to once it has them (as `qwl run` prints them). For a submitted run that is waiting it asks IBM about the job, fetches a finished result, and submits the workload's next job if it has one. Without `RUN`, lists the recent runs and contacts nobody: those `qwl submit` and the agent tools started, and those `qwl run` made in the current directory, simulations and hardware runs alike, each with its ID, when it started, its target, seed, status and outputs. `--resume` continues a submitted run that failed or was interrupted (a run made by `qwl run` is continued with `qwl run FILE --resume RUN`). A run on an IBM backend shows its QPU `usage` as IBM reports it, and a run under an approval template is settled in the template's ledger (14.1). `--json`. `--steps` adds each step a `minimize` task recorded under `minimize.TASK.steps`: its number, parameters `x`, `value`, `std_error` and, on IBM, `job_id` (read from the run's record; a managed workflow's steps stay at IBM). |
| `qwl runs prune [NAME]` | Remove finished runs kept in the current directory: `--keep N` keeps the newest N of each workload, `--older-than AGE` (`12h`, `30d`) removes those that ended longer ago. One of the two is required; `--dry-run` only lists. Running and waiting runs are never removed, and nothing is ever removed without this command. |
| `qwl template plan TEMPLATE` | Show what approving an approval template would cover, and its code (14.1). Approves nothing and contacts nobody. `--json`. |
| `qwl template approve TEMPLATE` | Approve a template: shows its plan, and a person types its code at a terminal (14.1). |
| `qwl template list`, `show CODE`, `revoke CODE`, `resume CODE` | The approved templates and their state; one with its ledger; stop one now (not undone), and with `--cancel` cancel at IBM the jobs of its runs still going; let runs start again under one that suspended itself after three runs failed their expectations (a person types its code at a terminal). `--json` for `list`. |
| `qwl course check FOLDER` | Check a course for the companion (courses/README.md): its script is well formed, every workload it names validates, and what it says a run shows is what the ideal simulator gives. Contacts nobody, and leaves no run behind. A course whose workloads name code or a program to run (`compute`, `launch`, `python`) is not run, and is not valid, without `--allow-code`: the check would run that code. `--json`. `qwl course schema` prints the JSON Schema of a course's script. |
| `qwl schema` | Print the JSON Schema. |
| `qwl card` | Print the short language card, for people and for AI agents. |
| `qwl status` | Print what is installed here, whether IBM credentials are present and well formed, the hosts a network has to allow (`ibm_hosts` for runs on a backend; `hosts` feature by feature: the job service, managed workflows, the Functions catalog, and the storage their results are downloaded from, whose host depends on the region), and what a hardware run from the command line needs. It never prints the credentials' values and contacts nobody, so it does not show whether IBM can be reached. `--online` does contact IBM, with questions that only read, and adds `ibm_online`: the plan of the instance in use, and for each service (the job service, dry runs, managed workflows, the Functions catalog) whether the account can use it, as `yes`, `no` or `unknown`, with what that rests on. Nothing is uploaded, run or created to find out: a dry run is known from whether IBM offers the instance a mock device, managed workflows from whether one is already uploaded, and what reading cannot settle is `unknown`. The `qwl_status` tool takes `online: true` for the same. |
| `qwl backends` | List the IBM backends your account can use: qubits, jobs waiting, status. Machines that are operational with status `active` come first, least busy first; one that is operational with another status, such as `maintenance`, accepts jobs but may hold them, and is marked. `--min-qubits N`, `--json`. Read-only; needs an IBM account. |
| `qwl managed-standin DIR` | Write a `qiskit_ibm_catalog` into `DIR/lib` that runs managed workflows on this machine: the generated `deploy.py` runs unchanged with `DIR/lib` first on `PYTHONPATH` (section 9.3). `--python image` (default) runs jobs with IBM's versions of the packages they use from IBM's image, `current` with this Python. `--qpu NAMES` lets jobs use those IBM backends (QPU time; the approval code is still needed). Not IBM's service, and it says so. |
| `qwl slurm-standin DIR` | Write `sbatch`, `srun`, `squeue`, `sacct` and `scancel` into `DIR/bin`: commands that run the generated Slurm files on this machine (section 9.2). `--qpu NAMES` also writes a QRMI configuration for those IBM backends, after which a job that requests one uses QPU time. Not Slurm, and it says so. |
| `qwl mcp` | Serve QWL to AI agents over the Model Context Protocol on standard input and output. `--allow-submit` lets agents submit to IBM QPUs with the approval code of a plan; `--allow-templates` lets them submit runs under approved templates (14.1), and neither turns on the other; `--home DIR` sets where agent workloads and runs are kept. `--managed-standin DIR` lets `qwl_simulate` run managed workflows on the managed-workflow stand-in in `DIR` (one set up without `--qpu`; 9.3). `--allow-course-code` lets the course tools teach a course whose workloads name code or a program to run, which teaching it runs on this machine (courses/README.md). See AGENTS-SETUP.md. |

All but `new`, `schema`, `card`, `status`, `backends` and `mcp` accept `-f PROFILE` (repeatable),
`--set name=value`, `--backend NAME` and `--simulator KIND`.

**A plan checks the circuits against the machine.** For an IBM backend with an
account set up where QWL runs, `qwl plan` asks IBM about the backend once. The
answer gives the queue and the backend's `Target`, and every built circuit is
checked against it: a control-flow construct the machine does not offer
(`for_loop`, `while_loop`, `if_else`, `switch_case`), more qubits than it has,
or a circuit that cannot be compiled for it is a **plan error** that names the
circuit and the operation, and there is then no approval code. The check looks
at the built circuit, so a loop written in OpenQASM 3 is caught like one
written as `for:`. A circuit that passes is listed with its size once compiled
for that machine. Without an account, or when IBM does not answer, the plan
says the circuits were not checked against the machine, and notes any loops,
which IBM machines generally refuse.

**Runs that use QPU time are tied to a plan.** For an IBM backend, `qwl plan`
ends with an approval code: twelve characters derived from what would run.
The code covers three things: the effective document (the workload with its
profiles, inputs and backend); every circuit as it is built (the hash of its
canonical form, section 13); and the contents of every file the workload
names: `qasm_file`, `qpy_file` and observable `file`s, the source of every
Python module named by a circuit, an observable, an `instruction` or a
`compute` task, and the program or script files a `launch` task names. A
Python module that is an installed package is covered by its version; modules
that a named module imports are not followed. The plan also saves the built
circuits under its code (in `plans/` under QWL's home). `qwl run` on an IBM
backend then needs one of two things. At a terminal, it prints the plan and asks for a
yes. Anywhere else (a script, an AI agent's shell) it needs `--approve CODE`
with that code, and refuses if the workload, inputs, backend, a file the
workload names or a circuit it builds has changed since the plan. Simulators
and dry runs need neither. The check is the one the agent tool `qwl_submit`
makes. It ties a submission to a plan; it does not stop someone from running
the generated script directly.

**The run is given the circuits of the plan.** An approved run does not build
its circuits again: `qwl run`, `qwl submit` and `qwl_submit` hand the script
the circuits the plan saved (`QWL_CIRCUITS`, with the file's hash in
`QWL_CIRCUITS_SHA256`), after checking that the saved circuits are the ones the
code covers, and the script refuses a file whose hash has changed. The run
keeps its own copy (`circuits.pkl` in its directory), which `--resume` uses.
Where no plan is saved under the code (it was made on another machine), the
circuits are built again and compared with the code, and a mismatch refuses
the run.

`qwl validate --json` and `qwl plan --json` print a machine-readable result and
exit 0 or 1: `valid`, `errors` (each with `where` and `message`), `notes`, and
for a valid workload its name, target, tasks in execution order with where each
runs, inputs, outputs, packages, `circuit_details` (each circuit's qubits,
two-qubit gates, depth and the hash of its canonical form; in a plan also its
size as compiled) and the `approval_code`. A plan for an IBM backend adds
`queue` and `machine` (what the backend made of each circuit, or why it was
not asked). The `qwl_validate` and `qwl_plan` tools return the same objects.

Environment variables read by the generated script: `QWL_STATE_DIR` (the
directory of this run, when whoever starts the script chooses it), `QWL_RUN_ID`,
`QWL_BASE_DIR` (where relative paths and user modules are resolved),
`QWL_MPI_LAUNCHER`, `QWL_USAGE_WAIT`, `QWL_QUIET`, `QWL_BRIEF_ERRORS`, and
`QWL_SEED` (the seed of the run, for the jobs of one Slurm run to share; the
script's own `--seed` comes first), and `QWL_CIRCUITS` with
`QWL_CIRCUITS_SHA256` (the saved circuits of an approved plan, to use in place
of building them).

### 14.1 Approval templates

An approval code covers one plan: any change of input is a new plan and a new
approval. A service that runs one fixed workload with inputs its users supply
needs a person to approve the workload **once**, for a stated range of inputs,
a stated list of machines and a stated QPU budget. An approval template says
that. It is a file of its own, beside the workload: policy, not part of the
experiment, so the language version does not change.

```yaml
qwl_template: "1"
name: rabi-service
workload: rabi.qwl.yaml            # relative to this file
profiles: [profiles/ibm.yaml]      # optional, applied as -f would
inputs:                            # an input not listed here is fixed at the workload's own value
  shots:  {type: integer, min: 100, max: 4000}
  theta:  {type: number, min: 0, max: 3.14159}
  rounds: {one_of: [1, 2, 3]}
  label:  any                      # any value the workload itself accepts (run inputs only)
backends: [ibm_kingston, ibm_fez]  # the only machines a run may name; least_busy is not accepted
                                   # (or: backends: any)
budget:                            # QPU seconds, as IBM reports usage; the day is the UTC day
  per_run_seconds: 20
  per_day_seconds: 600
  per_day_runs: 200                # optional
expires: 2027-03-31                # required; at most 90 days ahead
```

**Inputs are of two kinds.** A *run input* is referenced only in `tasks`,
`outputs`, `expect` and `observables`: it changes values that travel beside the
circuits (a `bind` value, `shots`, an argument of a `compute` task), and the
circuits are the same for every value. It may have a range. A *structural
input* is referenced anywhere else, such as in `circuits` or `target`: each
value may give a different circuit, so it needs a finite list of values
(`one_of`, or an integer range). The workload's own value of each templated
input has to satisfy its rule, because a run that does not set it uses it.

**`any`.** A run input's rule may be `any`: a run may give it any value the
workload accepts, of whatever kind the workload declares (a list, a mapping,
text, a number), such as the edges of a graph handed to a `compute` task or
to the function that builds an observable. Nothing is enumerated or built for
it: the value travels beside the approved circuits. At each run the value is
put through the workload's own checks, and a value they refuse is refused
(check 4) with their reasons. `qwl template plan` refuses `any` for a
structural input, and for a run input that bounds a loop (a `minimize`'s
`max_iterations` or `options.maxiter`, a `repeat`'s `max_iterations`: the
jobs of a run are counted from it), that names an observable's `file`, or
that is part of a `launch` task's command or environment: what a run reads
from disk or starts has to be what the template code covers. Every other
value, however large (`shots`, say), is still held to the budget by each
job's `max_execution_time`, as below. A value is taken as given: a reference
written inside it (`${...}`) is text, never resolved.

**`backends`.** Either a list of the machines a run may name, or `any`: any
machine the IBM account can use. Either way a run names the one machine it
uses, and its record says which. `least_busy` is not a machine: a caller that
wants the least busy one asks which it is now (`qwl backends`, or a service's
`GET /backends`) and names it. A template that allows any machine is planned
without one (planning builds no circuit for a machine, and the code leaves the
backend out); IBM checks each job's circuits against the machine it is
submitted to, and refuses one the machine cannot run before any QPU time is
used. Its other limits are the same as for a list: the budget, the inputs'
rules and the expiry hold on every machine.

**`qwl template plan`** checks the template and the workload, builds the
circuits of every combination of the structural inputs' values (at most 64),
and gives the template's code: twelve characters covering the workload as
written without the values of the templated inputs and without the backend,
the template itself (its rules, machines, budget and expiry), the hash of
every circuit of every combination, and the files the workload names. A
template is for a workload run on an IBM backend from here (`qwl submit`), not
for a managed workflow or Slurm, and not for one with an `invoke` task: an IBM
Function uses QPU time that a template can neither cap nor count. Planning
approves nothing. As a hardware plan is (10.1), a template plan is refused, with no code,
when the latest simulator run of the workload failed what it says to expect;
there is no override, because a template is a standing approval. The plan
gives the most jobs a run can submit, with the inputs at the largest values
their rules allow, and each job's share of the per-run budget; it is refused
for a loop without a bound and for a budget that leaves a job less than a
second.

**Approving, listing, revoking, expiring.** `qwl template approve TEMPLATE`
shows the plan and asks the person to type the template's code; anything else
approves nothing. It works only with a terminal for its input and output, so a
script or an agent cannot approve a template, from the command line or from
Python. This is a speed bump, not a lock: whoever has the shell and the IBM key
can run a generated script anyway, as without templates. No MCP tool approves,
changes or revokes a template. An approved template lives under QWL's home in
`templates/<code>/`: the file as approved, what it covers (`template.json`),
the saved circuits of every structural combination, and a ledger of what
happened under it. A template is `active`, `revoked`, `expired` (once its
`expires` day, UTC, has passed) or `suspended` (below). `qwl template revoke CODE` stops it at once
and is not undone; approving the same file again registers it afresh.
Runs already started under it can still be collected. With `--cancel` (also
on a template already revoked) they are stopped too: each run that has not
completed submits no further job, a step of it still working here is
stopped (only the run's own script is signaled), and its jobs still queued
or running at IBM are cancelled, with the session or batch they run in.
Cancelling asks IBM, in a process of its own, through the run's own
script, so with the run's account; the ledger gets a `cancelled` line for
each run.
`qwl template list` and `qwl template show CODE` say what is approved.

**A run under a template.** `qwl submit FILE --backend NAME --template CODE
--set ...` takes the template's code in place of an approval code (never
both). Before anything is sent to IBM it makes these checks, in this order,
and a refusal says which one failed (`not submitted (check N): ...`):

1. The template is approved here, active, and not expired.
2. The workload, its profiles and the files it names are the ones the
   template covers: its code is worked out again and has to match. The
   run's own document has to be that workload, loaded with the template's
   profiles and the run's inputs and backend, naming the same files with the
   same contents. Any other document is refused, even one that differs only
   in a value the template fixes.
3. The run's backend is on the template's list. Under `backends: any`, the
   run names a machine: a name such as `ibm_kingston`, never `least_busy` or
   none, on an IBM backend.
4. Every input the run sets is a templated one and satisfies its rule, and so
   does the value each templated input will have (the workload's own value,
   when the run does not set it). The workload, loaded with the run's inputs,
   has to accept them; if it does not, the refusal gives its reasons.
5. The saved circuits of this run's structural combination are the approved
   ones (SHA-256 of the file, and the hash of each circuit). The run is handed
   those; it never builds its own.
6. The run has no `invoke` task (a template approved before the plan
   refused one is held to this here), and the number of jobs it can submit
   is bounded: one for each `sample`, `estimate`, `execute`, `learn_noise`
   and `calibrate` task, `optimizer.max_iterations` (or `options.maxiter`)
   for each evaluation of a `minimize`, and a `repeat`'s body
   `max_iterations` times. A loop's bound is a number or an input; anything
   else is refused. The run's `per_run_seconds` is shared between its jobs:
   every job gets `max_execution_time` of at most `per_run_seconds` divided
   by that number (rounded down, and refused under a second), whatever the
   workload says, and the script refuses to submit more jobs than the bound,
   counting those already on record when a run is continued. Once the
   template is no longer active (revoked, expired or suspended), collecting
   a run under it still fetches the results of jobs already at IBM, and its
   script submits no further job. An optimizer
   that would evaluate more than `max_iterations` times is stopped there. In
   `mode: session` or `batch`, which IBM charges for the time they are held,
   `target.max_time` is held to `per_run_seconds` as well. IBM counts
   `max_execution_time` in QPU seconds and cancels a job that goes over it,
   though not to the second: its usage is collected now and then, so a run
   can go slightly over.
7. The day's budget can take the run: `per_run_seconds` is reserved in the
   ledger, under a lock, so that runs started at once cannot overshoot the
   day together. A reservation counts as used until IBM's usage settles it.
   `per_day_runs`, if given, is held to as well. A run that fails to start
   gives its reservation back.

The run then starts as an approved run does. Its record carries the
template's code, the reservation, and the inputs. The template's ledger has
one line per decision: reserved, started, refused (with the check and why),
released, settled.

**Settling a run at what IBM charged.** A script run from here on an IBM
backend records, once each job's result is in (or the job has failed at IBM),
what IBM charged for the job: a `job_usage` event in the run's log with the
job's ID and `qpu_charge_time_seconds`. IBM finishes calculating usage a
little after a job ends; the script waits for it as a dry run does (up to
`QWL_USAGE_WAIT` seconds, 120 by default) and records no figure, never a zero,
if it has not finished. A job still queued when the script stops (`--detach`)
records nothing yet. `qwl collect RUN` (and `qwl_collect`) shows the run's
`usage`: QPU seconds in all, and the jobs IBM has not given a figure for.

A run in `mode: session` or `mode: batch` is charged for the session, not for
its jobs: a session holds the machine between its jobs too. (On `ibm_kingston`
a MaxCut run's 31 jobs reported 63 s together, and its session was charged
291 s, 4.84 RUs.) Its script records, once the session has closed, what IBM
charged for it: a `session_usage` event with the session's ID, its
`usage_time` in seconds and its resource units, waiting for IBM's figure as
for a job. Each `job_usage` event names its session. Such a run's `usage`
gives `basis: "session"`: `qpu_seconds` is the sum over its sessions,
`jobs_seconds` the sum over its jobs, and a session that ran a job of the run
without a figure of its own is listed as not reported, so the run is never
counted at its jobs' smaller sum. A step stopped by `--detach` at a queued job
records no session figure.

When a run under a template is collected, and has completed or failed with a
figure for every job it submitted, its reservation is **settled**: the ledger
counts the run at the seconds IBM charged (for a session, the session's) instead of the seconds it reserved,
once. Until then, and for good if IBM gave no figure, the run counts at its
reservation, so the day's total can be overstated, never understated. A run
that failed before a job was on record is not settled, because continuing it
would submit that job. `qwl collect RUN --resume` continues a stopped run
under a template only while the template is active and the run's reservation
has not been settled. `qwl template show CODE` gives the UTC day's total so
far as `today`. Settling reads local files only: nothing is asked of IBM.
Each evaluation of a `minimize` and each `calibrate` job records its usage
too. Jobs of a managed workflow do not.

**The expectations breaker.** When a run under a template that has an
`expect` section completes and is collected, the ledger records, once,
whether it met its expectations (`judged`, with the names of those that
failed). After three runs in a row fail them, the template suspends itself:
check 1 refuses new runs, and a stopped run is not continued.
`qwl template resume CODE` lifts the suspension. Like approving, it takes a
person at a terminal: it shows the failed runs and asks for the template's
code, and anything else changes nothing. The count starts again after a
resume and after a run that passes. Runs are judged in the order they are
collected, and a run nobody collects is not judged.

**Agents and templates.** The MCP server (`qwl mcp`) takes runs under
templates only when started with `--allow-templates`. That switch and
`--allow-submit` are separate: neither turns on the other. With it,
`qwl_submit` takes `template` (the template's code) instead of
`approval_code`, never both, and makes every check above; leaving out
`document` and `path` runs the template's own workload, with its profiles.
A refusal is an error that names the check. `requester`, a text of at most
200 characters, is recorded with the run and in the ledger as given; it is
not verified. `qwl submit --template CODE --requester NAME` does the same
from the command line (the QWL service gives the name of the key that
asked). `qwl_templates`, a tool that reads files only, lists the
templates with their state, workload, input rules, machines, budget,
expiry, and the UTC day's use and what is left of it, and says whether the
server allows runs under them (`enabled`). No tool approves, changes or
revokes a template. A server that allows templates and not submission still
follows and continues runs under a template with `qwl_collect`, and no
others.

## 15. Coverage

**Run** means the generated code was executed on a local simulator by the test
suite. **Stand-in** means the logic was exercised with a substitute object in
place of an IBM job. **Generated** means the code was built from the signatures
of the installed packages and syntax-checked, but not executed, because it
needs IBM Quantum credentials, hardware, a Slurm cluster or the
managed-workflow service.

| Capability | QWL construct | Status |
|---|---|---|
| Circuits: gates, registers, parameters, vectors | `circuits.*.ops` | Run |
| OpenQASM 2/3, QPY, circuit library, user factories, derived circuits | `qasm3`, `qasm_file`, `qpy_file`, `library`, `python` | Run |
| Transpilation settings, per circuit | `transpile` | Run |
| Sweeps: lists, ranges, numbers written with `pi`, several parameters together or as a grid | `bind`, `sweep` | Run |
| Sampling, with per-point histograms over sweeps | `sample` | Run (ideal and device simulators) |
| Expectation values keyed by observable | `estimate` | Run; exact on the ideal simulator, checked against statevector values |
| Twirling, readout mitigation, ZNE by gate folding | `estimate` `options` | Run (device simulator). Readout mitigation with gate and measurement twirling also run on IBM hardware from a Claude session (3-qubit GHZ, three observables, twice) |
| Dynamical decoupling | `estimate` `options` | Run on a fake backend (it needs gate durations) |
| PEA, PEC | `estimate` `options` | Names validated |
| Batch and session modes | `target.mode` | Run (device simulator) |
| Batch mode submits independent tasks before waiting | `target.mode: batch` | Run (order checked in the event log) |
| Reproducible local runs | `target.seed` | Run |
| A seed for every run, recorded, and a run repeated from it | `--seed`, `seed` of `qwl_simulate`, `run.json` | Run (ideal and device simulators, the stand-in for Slurm) |
| A directory and record per run; `--resume` by run | `.qwl/<name>/runs`, `qwl collect`, `qwl runs prune` | Run |
| The approval code covers the built circuits and the files a workload names; a run is given the circuits of its plan | `qwl validate`, `qwl plan`, `qwl submit` | Run up to the point where a process would start; the generated script run on a simulator with saved circuits |
| A plan checks the circuits against the machine | `qwl plan --backend` | Stand-in: IBM's service replaced by a backend whose `Target` the test makes. Once against IBM from the development session (`ibm_kingston`, read-only: its queue and its `Target`) |
| What a correct result looks like | `expect` | Run (ideal simulator, the stand-in for Slurm); the refusal of a hardware plan run up to the plan |
| An interrupted `minimize` continued from its record | `<task>.evals.jsonl`, `--resume` | Run on the ideal simulator; the hardware path with a counting stand-in for IBM's service |
| Feedback within a shot: mid-circuit measurement, feed-forward, reset, loops | `measure`, `if`, `reset`, `for`, `while` | Run. Mid-circuit measurement with `if` also run on IBM hardware from a Claude session (teleportation) |
| Feedback between jobs, with stopping conditions; nested | `repeat` | Run |
| Directed execution: Executor, `QuantumProgram`, samplex items | `execute` | Run (device simulator) |
| Executor counts with measurement flips undone | `execute` `counts` | Run; checked against `sample` |
| Boxes and annotations (twirl, inject noise, change basis) | `boxing`, `box` | Run |
| Layer noise learning and noise injection | `learn_noise`, `execute` `noise_maps` | Run on a fake backend (client implementation) |
| Variational algorithms | `minimize` | Run |
| Addons and classical post-processing (SQD projection) | `compute` | Run with `qiskit-addon-sqd` |
| External programs with file and stdin hand-off, timeout | `launch` | Run |
| A workload with no Python of the user's: inline circuit and observable, C++ solver | `launch`, example 13 | Run (built with the system C++ compiler) |
| Observables read from and written to JSON | `observables.*.file`, `files` | Run |
| MPI launch of external programs | `launch` `mpi` | Generated |
| Dry runs | `dry_run`, `--dry-run` | Run on a device simulator (flow and report). Run against IBM from a Grok Bot: after the report was changed to wait for IBM's calculation, it returned a final figure (2 seconds, 0.0327 resource units, status "complete") |
| Preflight (packages, functions, arguments, programs), event log, strict JSON, brief errors | section 10 | Run, also as a job of the stand-in for Slurm |
| Machine-readable validation and plans | `--json` | Run |
| Agent server: handshake, tools, validate-fix-simulate, refused submission | `qwl mcp` | Run, driven by the official MCP client library |
| Agent runs in the background: follow, interrupt, resume | `qwl_submit`, `qwl_collect` | Run with a classical workload. Submitting and collecting also run on IBM hardware from a Grok Bot; interrupting and resuming a hardware run is not confirmed |
| A hardware run from the command line is tied to its plan | `qwl plan`, `qwl run --approve` | Run (refusals, the matching code, dry runs and simulators exempt), with the submission replaced by a stand-in; one run with a matching code made on IBM hardware from a Claude session |
| Setup report and credential check that never reveal the credentials | `qwl status`, `qwl_status` | Run (malformed stand-in values); `qwl_status` also run on a Grok Bot |
| Listing backends and queue lengths | `qwl backends`, `qwl_backends` | Run against IBM from a Grok Bot and from a Claude session (seven backends listed; a machine in maintenance ranked after the active ones); filtering and failure handling stand-in tested |
| The queue line in an agent's plan | `qwl_plan` | Run against IBM from a Grok Bot (one backend); the rest stand-in tested |
| Use from Grok Bot: setup, define, validate, simulate, repair | AGENTS-SETUP.md at tag `v0.3.0` | Run on a Bot by the repository's owner (reported results) |
| Use from a Claude cloud session through the command line | AGENTS-SETUP.md at tag `v0.3.0` | Run in sessions (reported results): simulators, status, backends listed from IBM, a plan, a dry run priced by IBM, a 100-shot Bell pair run on `ibm_kingston` with `--approve`, and one on `ibm_boston` submitted without waiting and collected later |
| Use from Grok Bot: plan, dry run, submit, collect on IBM hardware | AGENTS-SETUP.md at tag `v0.3.0` | Run on a Bot by the repository's owner (reported results): four completed runs on three choices of backend, a priced dry run, and the approval rule |
| Use from Claude Code on the web through the MCP tools, set up by INSTALL.md | INSTALL.md | Run by the repository's owner on 2026-12-09 in sessions with and without a repository: `qwl_status`, `qwl_backends`, a plan, a dry run priced by IBM, and a Bell pair submitted with `qwl_submit` after a yes; a session with no IBM credentials or domains ran the ideal and FakeManilaV2 simulators |
| The machine a `least_busy` run used, in its record; a resumed run stays on it | `target.backend: least_busy` | Stand-in |
| Checkpoints, `--resume` (also nested), state fingerprint | section 10 | Run |
| Job-ID journal and re-attachment | section 10 | Run end to end with a stand-in for IBM's service around a simulated device; on a Grok Bot, a resumed run re-attached to its queued job on IBM hardware (its result was still pending when recorded) |
| Submitting without waiting, and collecting later by job ID | `--detach`, `qwl submit`, `qwl collect`, `qwl_submit`, `qwl_collect` | Run end to end with the same stand-in, for one job and for two in sequence. `qwl run --detach` run on IBM hardware from a Claude session: submitted, a repeat refused, and the result fetched by job ID 17 minutes later. `qwl submit` and `qwl collect` run on IBM hardware from a Claude session (one `estimate` job). The `qwl_submit` and `qwl_collect` tools in this form have not been run against IBM |
| IBM backend through IBM Quantum Compute Service | `target.backend` | Run on IBM hardware in job mode: `sample` from a Grok Bot and a Claude session (Bell pair, 7-qubit GHZ state), and `estimate` with readout mitigation and twirling from a Claude session. A `sample` of a circuit with mid-circuit measurement and feed-forward has run there too. Everything else on this path is Generated: other `estimate` options, `execute`, batch and session modes |
| Raw and soft readout | `execute` `meas_level`, `options.execution.meas_type` | Generated |
| Fractional gates, calibration selection | `target.use_fractional_gates`, `target.calibration_id` | Generated |
| In-session calibration | `calibrate` | Generated |
| IBM Quantum Functions catalog; calling an uploaded managed workflow | `invoke` | Generated |
| Slurm job files, accelerator style | `runtime: slurm`, `coupling: tight` | Run with the Slurm stand-in on a simulator: `job.sbatch` for the closed loop, then resubmitted with `--resume`. Not run on a Slurm cluster |
| Slurm job files, workflow style | `coupling: loose` | Run with the Slurm stand-in on a simulator: `submit.sh` and its three chained jobs, the solver started through `srun`. Not run on a Slurm cluster, and not with more than one MPI task |
| QPU through QRMI | `qpu_access: qrmi` | The generated script for a `sample` task run on IBM hardware through `qrmi` 0.28.1 from a Claude session, with the plugin's variables set by hand, and as `sbatch job.sbatch` with the Slurm stand-in setting them (100-shot Bell pairs on `ibm_kingston`); the second way also from a Grok Bot's terminal. The closed loop of example 10 has run the second way too: at 3 sites from a Claude session (two quantum jobs with the solver between them, the exact energy), and at 16 sites from a Grok Bot's terminal with `--detach` (seven quantum jobs, each collected by a later process; energy −17.2114 against the exact −17.2947, where random bitstrings in the same number give −15.13). The names it imports are checked against the installed `qrmi` by a test. Re-attachment and `--detach` through QRMI: run on IBM hardware from a Claude session, a `sample` job and an `estimate` job each submitted by one process and collected by a later one; also tested with a simulated device in QRMI's place (the closed loop, one job per call) and with QRMI's own job class and a stand-in resource. `execute` through QRMI, estimator options other than the defaults there, and a job inside a session the plugin acquired, are Generated |
| Running a Slurm workload in one step | `qwl run`, `qwl_simulate` | Run on simulators through the stand-in: one job per task and one job for all, the jobs and job files returned to an agent, and the refusal of a hardware run without its plan's approval code. Run on a Grok Bot through `qwl_simulate`, from a request in English (reported results): two chained jobs, completed, with the job files shown. Not run where `sbatch` is a real Slurm, and not on hardware by this route |
| Managed-workflow stand-in | `qwl managed-standin` | Run: the generated `deploy.py` unchanged against it (upload, files kept from an earlier upload and removed, wheels, the result and `--job`, a stray module stopping the job, cancelling), a job's lack of credentials and network, and the refusal of a QPU workflow without its approval code. Jobs with IBM's package versions (Python 3.12, `qiskit` 2.5.2) run by hand once. Not run with `--qpu` |
| Slurm stand-in | `qwl slurm-standin` | Run: directives, output files, dependencies, time limit, `--wait`, cancelling, `srun`, and the QRMI variables for `--qpu` (stand-in key). With a real key, from a Claude session: a job that requested a QPU found the resource and loaded the backend through QRMI, and a generated `job.sbatch` with `--qpu=ibm_kingston` ran a Bell pair on that machine. On a Grok Bot (reported results): a fresh install, the pipeline's three chained jobs on a simulator, and the same Bell pair on hardware |
| Deploying a workload as a managed workflow | `runtime: managed_workflow`, `qwl deploy`, `qwl collect` | The generated `deploy.py`, `qwl deploy` and `qwl collect` run against a stand-in for IBM's client (dependency conflicts, the approval code, a result whose download fails and is collected later); the entrypoint run with a stand-in for `qiskit_serverless` around a simulated device. Not run at IBM by the test suite |

### Not modeled in 0.3

* **A compiled driver.** The language names no programming language, but this
  package has one compiler and it emits Python. A second code generator for
  C or C++ against Qiskit's C API is possible in principle for the part of the
  language that API covers; it has not been built. Until then the Python-free
  path is: Python-free *workload*, Python *driver*.

* **Classical expressions inside circuits** (`store`, typed variables, indexed
  registers). Use an OpenQASM 3 or `python` circuit source.
* **Custom mitigation pipelines** built with `qiskit-mitigation`. The pieces
  exist (boxing, noise learning, noise injection, scaling); the estimators that
  combine the results are `compute` tasks.
* **Fault-tolerant compilation presets** (Clifford+T, Pauli-based computation).
* **Resource-unit ceilings.** A dry run reports estimated usage; nothing
  enforces a limit on it.
* **Object stores and remote file systems.** Data moves in memory or through
  the state directory; anything further is a `compute` or `launch` task of yours.
* **Conditional tasks and fan-out** over a list of tasks. Sweeps cover the
  common fan-out; branching between jobs is a `compute` task's decision.
* **Shot noise on the ideal simulator's expectation values.** They are exact;
  use a device simulator to see sampling and device noise.

## 16. Versioning and extension

* `qwl: "0.3"` is required; any other value is rejected. The language is still
  being designed, so versions are not expected to read each other's documents.
* `x-` keys at the top level are reserved for users.
* Primitive options are open by design: when Qiskit adds an option, regenerate
  the snapshot and the option validates, with no language change.
* New verbs and circuit sources are additive.

## References

* IBM Quantum Compute client (`qiskit-ibm-runtime`) release notes — https://quantum.cloud.ibm.com/docs/api/qiskit-ibm-runtime/release-notes
* Qiskit SDK release notes — https://quantum.cloud.ibm.com/docs/api/qiskit/release-notes
* Directed execution model — https://quantum.cloud.ibm.com/docs/guides/directed-execution-model
* Executor quickstart and options — https://quantum.cloud.ibm.com/docs/guides/get-started-with-executor , https://quantum.cloud.ibm.com/docs/guides/executor-options
* Qiskit addons — https://quantum.cloud.ibm.com/docs/guides/addons
* Dry-run jobs — https://quantum.cloud.ibm.com/docs/en/ibm-quantum-compute/dry-run-jobs
* SPANK plugin for QRMI — https://quantum.cloud.ibm.com/docs/guides/slurm-plugin
* Run quantum workloads with QRMI — https://quantum.cloud.ibm.com/docs/tutorials/run-quantum-workloads-with-qrmi
* Managed workflows — https://quantum.cloud.ibm.com/docs/managed-workflows
