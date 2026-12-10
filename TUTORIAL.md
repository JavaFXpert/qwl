# Learning QWL

This tutorial builds up the language one idea at a time. Every step is a file
in `examples/` that runs on your laptop, and every output shown here is what
that file printed. Later steps add a simulated device, then show what changes
for an IBM QPU and for a supercomputer.

Install the smallest set that runs:

```
pip install ".[ideal]"        # from a clone of the repository: the compiler, Qiskit and the Aer simulator
```

## 1. A circuit and a task

```
qwl new hello
qwl run hello.qwl.yaml
```

`qwl new` writes a complete workload. It has the same shape as
`examples/01-bell.qwl.yaml`:

```yaml
qwl: "0.3"
name: bell

target:
  seed: 37                 # the simulated run repeats exactly; remove for fresh randomness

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

```
$ qwl run examples/01-bell.qwl.yaml
histogram
  00  ████████████████████████████████  533  (52.1%)
  11  █████████████████████████████     491  (47.9%)
```

Four things to notice.

* **`circuits`** names circuits. An op is `gate: qubits`.
* **`tasks`** names things to do. A task has one **verb**; here `sample`, and
  the verb's value is the circuit it acts on.
* **`outputs`** says which values are the answer. `${tasks.readout.counts}` is a
  **reference**: it selects the `counts` output of the task `readout`.
* There is no `backend`. With nothing said, a workload runs on an ideal
  simulator and needs no account.

Three commands help you look at a workload without running it:

```
$ qwl draw examples/01-bell.qwl.yaml
bell
        ┌───┐      ░ ┌─┐
   q_0: ┤ H ├──■───░─┤M├───
        └───┘┌─┴─┐ ░ └╥┘┌─┐
   q_1: ─────┤ X ├─░──╫─┤M├
             └───┘ ░  ║ └╥┘
meas: 2/══════════════╩══╩═
                      0  1

$ qwl plan examples/01-bell.qwl.yaml
workload   bell  (qwl 0.3)
target     ideal simulator - exact, no account (name a backend or a device simulator to go further)
mode       job
runtime    client

tasks, in execution order:
  readout   sample       sim    needs: -

packages:  numpy, qiskit>=2.3, qiskit-aer
artifacts: workload.py, workload.json, requirements.txt
```

`qwl show` prints the Qiskit code the workload becomes. QWL is a compiler: what
runs is an ordinary Qiskit script, and reading it is a good way to learn the
Qiskit behind each line of YAML.

```
$ qwl show examples/01-bell.qwl.yaml
...
def _build_bell():
    qc = qiskit.QuantumCircuit(qiskit.QuantumRegister(2, 'q'), name='bell')
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc
...
def task_readout(S, mode, _loop=None):
    ...
    sampler = BackendSamplerV2(backend=mode, options={'seed_simulator': _sim_seed('readout', _loop)})
    job = sampler.run(pubs, shots=1024)
    result = job.result()
```

## 2. Parameters and sweeps

`examples/02-sweep.qwl.yaml` rotates one qubit by five angles.

```yaml
inputs:
  points: 5

circuits:
  rotate:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
      - measure_all

tasks:
  scan:
    sample: rotate
    bind:
      theta: {from: 0, to: pi, points: "${inputs.points}"}
    shots: 1000

outputs:
  histograms: ${tasks.scan.counts}
  last: ${tasks.scan.counts[-1]}
```

* A circuit declares its **parameters**; a gate uses them in parentheses.
* A task **binds** them. Binding several values is a **sweep**, written as a
  list (`theta: [0, pi/2, pi]`) or as a range, as here: five evenly spaced
  angles from 0 to π, both ends included. Numbers may be written with `pi`.
* Results take the shape of the sweep: five angles give five histograms, in
  order. `counts[2]` is the third, and `counts[-1]` the last, however many
  points there are.
* **`inputs`** are values you can change from outside:

```
$ qwl run examples/02-sweep.qwl.yaml --set points=3
histograms
  [0]
    0  ████████████████████████████████  1000  (100.0%)
  [1]
    0  ████████████████████████████████  512  (51.2%)
    1  ██████████████████████████████    488  (48.8%)
  [2]
    1  ████████████████████████████████  1000  (100.0%)
last
  1  ████████████████████████████████  1000  (100.0%)
```

The validator knows result shapes. Ask for `counts[0]` of a circuit that runs
at a single point and it tells you that `counts` is already the histogram.

When two parameters are swept, they advance together, point by point, and must
have the same number of points. To run every combination instead, add
`sweep: grid` beside `bind`; the results are then nested, one level per
parameter, in the order you wrote them.

```yaml
    bind:
      a: [0, pi/2, pi]
      b: {from: 0, to: 1, points: 5}
    sweep: grid                # 3 x 5 = 15 points
```

## 3. Expectation values

`examples/03-estimate.qwl.yaml` adds `observables` and the `estimate` verb.

```yaml
observables:
  zz_chain:
    num_qubits: 4
    sparse: [[ZZ, [0, 1], 1.0], [ZZ, [1, 2], 1.0], [ZZ, [2, 3], 1.0]]
  x_field:
    paulis: {XIII: 1.0, IXII: 1.0, IIXI: 1.0, IIIX: 1.0}

tasks:
  energy:
    estimate: ansatz
    observables: [zz_chain, x_field]
    bind:
      theta: {from: 0, to: pi, points: "${inputs.points}"}
      phi: [0.4, 0.8]
    precision: 0.02
    options:
      resilience_level: 1
      ...

outputs:
  zz_chain: ${tasks.energy.values.zz_chain}
```

Results are keyed by observable name: `values.zz_chain` is a list with one
value per sweep point, and `std_errors.zz_chain` holds their standard errors.

```
$ qwl run examples/03-estimate.qwl.yaml
note: target: the ideal simulator is noiseless and returns exact expectation values, so
'options' and 'precision' are not applied; they take effect on a device simulator or a backend
zz_chain: [2.54506, 1.578, 0.279352, -1.14203, -2.54506]
x_field: [-1.51399e-17, 2.31893, 3.84212, 2.31893, 2.29688e-16]
x_field_error: [0, 0, 0, 0, 0]
```

The note matters. On the ideal simulator expectation values are **exact**:
there is no noise to mitigate, so the error-mitigation `options` have nothing
to do. They stay in the file because the file is about to move.

## 4. A simulated device

The same file, on a simulated five-qubit IBM device with its noise model:

```
$ qwl run examples/03-estimate.qwl.yaml --simulator FakeManilaV2
zz_chain: [2.55501, 1.50367, 0.527217, -1.18146, -2.43783]
x_field: [-0.103581, 2.44779, 3.80706, 2.3624, 0.0774945]
x_field_error: [0.339479, 0.0417494, 0.0486132, 0.045708, 0.20557]
```

Now the values carry device noise and sampling error (yours will differ: the
run chose its own seed, which it prints, and `--seed` with that number repeats
it), and the `options` are applied: the script uses the IBM
`Estimator` with twirling and zero-noise extrapolation, exactly as it will on
hardware. `qwl show ... --simulator FakeManilaV2` shows the difference in the
generated code.

There are three kinds of target, and one document runs on all of them:

| | Written as | What you get |
|---|---|---|
| Ideal simulator | nothing | Exact results, no IBM packages, no account. For learning and for checking logic. |
| Device simulator | `--simulator FakeManilaV2` (or `aer`) | The IBM primitives, a device's layout and noise. For checking options and mitigation. Needs `pip install ".[ibm]"`. |
| IBM backend | `--backend ibm_kingston` | A QPU. Needs a saved IBM Quantum account. |

A choice you want to keep goes in a **profile**, a small file merged on top of
the workload (`examples/profiles/device.yaml`):

```yaml
target:
  simulator: FakeManilaV2
  seed: 7
```

```
qwl run examples/03-estimate.qwl.yaml -f examples/profiles/device.yaml
```

## 5. Feedback inside a circuit

`examples/04-feedforward.qwl.yaml` teleports a qubit. The corrections depend on
measurements made earlier in the same shot:

```yaml
      - measure: {"msg[0]": "bell[0]", "link[0]": "bell[1]"}
      - if: "bell[1] == 1"
        then:
          - x: "link[1]"
```

It also shows named registers, a circuit written in OpenQASM 3, and a task that
samples a **list** of circuits. With a list, every output is a list with one
entry per circuit:

```yaml
tasks:
  run:
    sample:
      - circuit: teleport
        bind: {alpha: [0, pi/2, pi]}
      - ghz
    shots: 2000

outputs:
  teleported: ${tasks.run.registers[0].out}
  ghz: ${tasks.run.counts[1]}
```

`examples/09-active-correction.qwl.yaml` goes further: a three-qubit repetition
code with syndrome measurement, correction and reset inside a `for` loop.

## 6. An optimizer in the loop

`examples/05-vqe.qwl.yaml` finds a ground-state energy.

```yaml
tasks:
  search:
    minimize: hamiltonian
    circuit: ansatz
    initial: {random: {seed: 3}}
    optimizer: {method: COBYLA, max_iterations: 200}

  confirm:
    estimate: ansatz
    observables: hamiltonian
    bind: {t: "${tasks.search.parameters}"}
```

```
$ qwl run examples/05-vqe.qwl.yaml
energy: -1.28062
parameters: [-1.77575, -0.647577, 2.80946, 0.263108]
evaluations: 157
```

`confirm` uses a result of `search`, so it runs after it. **Tasks run in the
order their references imply**; you never write the order down.

## 7. Feedback between jobs

When a classical step must look at a result before the next job is chosen, use
`repeat`. `examples/06-feedback-search.qwl.yaml` bisects for the angle at which
⟨Z⟩ = 0.25:

```yaml
tasks:
  search:
    repeat:
      measure:
        estimate: probe
        observables: z
        bind: {theta: "${loop.state.angle}"}
      narrow:
        compute: {python: "lib.search:bisect"}      # your own Python function
        args:
          low: ${loop.state.low}
          high: ${loop.state.high}
          angle: ${loop.state.angle}
          observed: ${tasks.measure.values.z}
          target: ${inputs.target_z}
    max_iterations: 30
    state: {low: 0.0, high: 3.14159265, angle: 1.57079633}
    update:
      low: ${tasks.narrow.result.low}
      high: ${tasks.narrow.result.high}
      angle: ${tasks.narrow.result.next_angle}
    until: {value: "${tasks.narrow.result.error}", below: "${inputs.tolerance}"}
```

```
$ qwl run examples/06-feedback-search.qwl.yaml
angle: 1.31769
expectation: 0.250413
iterations: 11
converged: true
```

* `compute` calls a function of yours with keyword arguments; its return value
  is the task's `result`. The function is named under its language, `python`.
  (Classical code in another language runs as a program; section 11.)
* `state` is what one iteration hands to the next; `update` sets it.
* `until` stops the loop. It can be a reference to something true or false, a
  comparison as here, or `{change_in: ..., below: ...}`.

Keep the two kinds of feedback apart. An `if` in a circuit acts within one
shot, in microseconds, on the control electronics. A `repeat` acts between
jobs: a whole job finishes, classical code runs, and the next job is built.

## 8. Controlling execution exactly

The `sample` and `estimate` verbs make choices for you. `execute` makes none:
it drives IBM's Executor primitive, which runs the program you describe.
`examples/07-directed-execution.qwl.yaml` asks for a twirled circuit and draws
32 randomizations of it:

```yaml
target:
  simulator: FakeManilaV2          # execute needs the IBM execution stack

circuits:
  ghz:
    ...
    boxing: {enable_gates: true, enable_measures: true, twirling_group: pauli}

tasks:
  run:
    execute:
      - circuit: ghz
        randomizations: 32
      - plain
    shots: 64
```

`examples/08-noise-learning.qwl.yaml` adds `learn_noise`, which measures the
noise of each layer, and passes the learned noise to `execute` to run the same
circuit at half and at double noise. These are the building blocks of
custom error mitigation.

## 9. A quantum-classical workflow

`examples/10-diagonalization.qwl.yaml` is a complete hybrid algorithm:
sample-based diagonalization of an Ising chain. The quantum computer proposes
basis states; a classical solver diagonalizes the Hamiltonian in the subspace
they span; the loop stops when the energy stops moving.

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

```
$ qwl run examples/10-diagonalization.qwl.yaml
energy: -2.78659
subspace_dimension: 8
iterations: 3
converged: true
```

(−2.7865868506743725, the exact ground energy of this three-site chain.) The
circuit and the Hamiltonian come from your own Python (`lib/ising.py`); the
solver receives the samples as a live Qiskit `BitArray`.

## 10. From the laptop to a QPU and a supercomputer

Nothing in the workload changes. A profile carries everything about the place:
`examples/profiles/ibm-hpc.yaml`.

```yaml
target:
  backend: ibm_kingston

inputs:
  sites: 24
  shots: 20000

runtime:
  type: slurm
  coupling: tight                 # one allocation holds the CPUs and the QPU
  qpu_access: qrmi                # reach the QPU through the site's QRMI
  qpu: [ibm_kingston]
  partition: hybrid
  venv: $HOME/.venvs/qwl
  state_dir: /scratch/$USER/qwl/diagonalization
  resources: {walltime: 4h}

tasks:
  refine:
    repeat:
      solve:
        resources: {cpus: 48, memory: 180G}
```

```
$ qwl compile examples/10-diagonalization.qwl.yaml -f examples/profiles/ibm-hpc.yaml -o build
build/job.sbatch
build/plan.txt
build/requirements.txt
build/workload.json
build/workload.py
$ sbatch build/job.sbatch          # on the cluster
```

`job.sbatch` asks Slurm for 48 CPUs, 180 GB and the QPU (`#SBATCH
--qpu=ibm_kingston`), and `workload.py` now reaches the QPU through QRMI.

| | Laptop | IBM QPU + HPC (`ibm-hpc.yaml`) |
|---|---|---|
| Quantum jobs go to | the ideal simulator | `ibm_kingston`, through QRMI |
| Who schedules the QPU | nobody | Slurm grants the QPU with the allocation; IBM's service queues each job |
| Who schedules the solver | your shell | Slurm (48 CPUs in the same allocation) |
| How samples reach the solver | a Python object in one process | the same: one process inside the allocation |
| What survives a crash | the run's own folder under `.qwl/` | the run's own folder on `/scratch`; `sbatch job.sbatch --resume` continues |

No cluster at hand? `qwl slurm-standin ~/slurm` writes an `sbatch` and an
`srun` that run these files on your own machine; put `~/slurm/bin` first on
`PATH` and the `sbatch` line above works as written. It is a way to check the
generated files, with a simulator or a QPU behind them, before a cluster's
queue is involved ([SPEC.md section 9.2](SPEC.md#92-slurm)).

Two other shapes for the same science:

* **One Slurm job per task.** `examples/11-diagonalization-pipeline.qwl.yaml`
  with `profiles/ibm-hpc-pipeline.yaml` samples once and starts an external MPI
  solver with `launch`. The compiler writes one `.sbatch` per task and a
  `submit.sh` that chains them; only the sampling job requests the QPU. The
  samples travel as a file (`files: {bits.npy: ...}`) on the shared file system.
  A solver in another language can take them as text instead: a `.txt` file
  holds one bitstring per line.
* **No cluster of your own.** `profiles/ibm-managed.yaml` turns the workload
  into an IBM managed workflow: `qwl compile` writes the entrypoint and a
  `deploy.py` that uploads and runs it on IBM-managed compute.

## 11. A workload without Python

Nothing in the language requires your side of a workload to be Python. Every
part has a form that names no language: circuits inline or in OpenQASM,
observables inline or in a JSON file, and classical steps as programs started
with `launch`. `examples/13-native-solver.qwl.yaml` is written that way. Its
circuit and Hamiltonian are inline, and its solver is 100 lines of C++:

```yaml
tasks:
  sample:
    sample: evolve
    bind:
      k: [0, 1, 2, 3]
      j: ${inputs.j}
      h: ${inputs.h}
    shots: ${inputs.shots}

  solve:
    launch:
      - native/tfim_solver
      - --bits=${task.dir}/bits.txt
      - --j=${inputs.j}
      - --h=${inputs.h}
    files:
      bits.txt: ${tasks.sample.samples}      # one bitstring per shot, one per line
      hamiltonian.json: ${observables.hamiltonian}    # observables travel as JSON too
    capture: json
    timeout: 10m
```

```
$ c++ -O2 -std=c++17 -o examples/native/tfim_solver examples/native/tfim_solver.cpp
$ qwl run examples/13-native-solver.qwl.yaml
energy: -2.78659
dimension: 8
solver: c++
```

The samples reach the solver as a text file, one bitstring per line, and its
answer comes back as the JSON it prints. Run the workload before building the
solver and QWL stops before doing anything: `program 'native/tfim_solver' was
not found`.

Where a workload does use code in a particular language, the language is
written down: `compute: {python: ...}`, a `python:` circuit source,
`requires: {python: ...}`. That is the whole of the language's dependence on
Python. The script `qwl` generates is Python too, but that is this compiler's
choice of output and not part of the language.

## 12. Before you spend QPU time

```
qwl validate wl.yaml --backend ibm_kingston     # every rule, no network
qwl plan     wl.yaml --backend ibm_kingston     # what will run where
qwl run      wl.yaml --backend ibm_kingston --dry-run
```

A dry run asks IBM's service to validate and price each quantum job without
running it; QWL prints the estimated usage and runs nothing that would need the
(mock) results. The real run, `qwl run wl.yaml --backend ibm_kingston`, shows
the plan and asks before it submits. In a script, where nobody can answer, pass
the approval code that `qwl plan` prints: `--approve CODE`. If a real run is interrupted, `qwl run ... --resume` keeps
finished tasks and loop iterations and re-attaches to jobs that were already
submitted instead of paying for them again.

A queue can be hours long. Add `--detach` and the command submits the job,
prints its ID and returns; the same command with `--resume --detach` collects
the result whenever you come back.

## Where next

* [tutorials/](tutorials/README.md): the same subject from the other side, for
  people who would rather ask an AI agent than type commands: a course in
  quantum computing that starts from one qubit, after [INSTALL.md](INSTALL.md)
  sets QWL up for Claude Code on the web.
* `examples/12-catalog-function.qwl.yaml`: calling a pre-built function from
  the IBM Quantum Functions catalog with `invoke`.
* [SPEC.md](SPEC.md): every field, output and rule.
* [DESIGN.md](DESIGN.md): why the language looks the way it does.
