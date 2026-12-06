# QWL 0.3 language card

QWL describes a quantum workload as one YAML document. This card is everything
needed to write correct workloads for common requests. Write the document, check
it with `qwl validate` (or the `qwl_validate` tool), and fix what it reports: its
messages say where the problem is and what to write instead.

## Skeleton

```yaml
qwl: "0.3"            # required, with the quotes
name: my-workload     # required: lowercase letters, digits, - and _
inputs: {shots: 1024} # optional: values that can be changed per run
target: {}            # optional: where quantum tasks run (see Targets); leave it out for the ideal simulator
circuits: {...}       # name -> circuit
observables: {...}    # name -> observable   (only for estimate / minimize)
tasks: {...}          # name -> task; each task has exactly ONE verb
outputs: {...}        # name -> reference to the values that are the answer
expect: [...]         # what a correct result looks like: checked after every run, each reported passed or failed
```

Names of circuits, observables, tasks and inputs are lowercase identifiers
(`a-z`, digits, `_`; starting with a letter). Unknown keys are errors.
Always write `expect`: it is how the outputs are checked against the request. One comparison per entry:
`expect: [{value: "${tasks.readout.counts}", only_keys: ["00", "11"], tolerance: 0.05}, {value: "${tasks.e.values.zz}", above: 0.9}]`
(`below`, `at_most`, `above`, `at_least`, `equals`; either side may be a reference; optional `name`, `note`).

An input may be written as a constant expression (`angle: pi/3`, `n: 2**10`):
QWL turns it into that number, here and in `--set angle=pi/6`.

## Circuits

```yaml
circuits:
  mycircuit:
    qubits: 3                      # or named registers: {data: 3, anc: 1}
    clbits: 2                      # optional; or {syn: 2, out: 1}. measure_all needs none
    parameters: [theta, {vector: phi, length: 2}]     # only if the circuit has free parameters; a gate must use each one
    ops:
      - h: 0                       # gate: qubit
      - h: [0, 1, 2]               # a one-qubit gate on several qubits
      - cx: [0, 1]                 # two-qubit gate: [control, target]
      - rz(theta): 0               # gate parameters in parentheses
      - rx(phi[0] / 2): 1          # expressions: numbers, pi, + - * / **, declared parameters
      - ry(phi[1] + pi/4): 2
      - barrier
      - measure: {0: 0, 1: 1}      # qubit -> classical bit
      - reset: 0
      - if: "c[0] == 1"            # feed-forward on a measured bit or register (register c by default)
        then:
          - x: 2
      - for: 3                     # repeat the body 3 times (simulators only: IBM machines refuse loops)
        do:
          - h: 0
      - measure_all                # measure every qubit into a new register `meas`
```

Gates: `h x y z s sdg t tdg sx id` · `rx ry rz p` (1 parameter) · `u` (3) ·
`cx cy cz ch swap iswap ecr` · `crx cry crz cp rxx ryy rzz rzx` (1 parameter) ·
`ccx ccz cswap`.

With named registers, a bit is written `"data[0]"`, and a whole register `data`.
A circuit can instead be OpenQASM 3 text: `mycircuit: {qasm3: "OPENQASM 3.0; ..."}`.

A sampled circuit must measure. A circuit used with `estimate` or `minimize`
normally has no measurements.
Validation builds every circuit. One that `python:` code builds differently each time is an
error on hardware: save its fitted parameters to a file. A hardware plan says what the machine cannot run.

## Observables

```yaml
observables:
  zz: {paulis: {ZZ: 1.0}}                          # dense labels, one letter per qubit, leftmost = highest qubit
  energy: {paulis: {ZZI: -1.0, IZZ: -1.0, XII: -0.5, IXI: -0.5, IIX: -0.5}}
  chain:                                           # sparse form: [label, [qubits], coefficient]
    num_qubits: 4
    sparse: [[ZZ, [0, 1], 1.0], [ZZ, [1, 2], 1.0], [X, [3], 0.5]]
```

An observable must act on as many qubits as the circuit has.

## Tasks: one verb each

| Verb | Write | Outputs (use as `${tasks.<name>.<output>}`) |
|---|---|---|
| `sample` | `sample: <circuit>`, `shots: N` | `counts` (histogram), `registers.<reg>` |
| `estimate` | `estimate: <circuit>`, `observables: [a, b]` | `values.<observable>`, `std_errors.<observable>` |
| `minimize` | `minimize: <observable>`, `circuit: <ansatz>`, `initial: {random: {seed: 1}}` | `parameters`, `value`, `evaluations` |
| `repeat` | `repeat: {<inner tasks>}`, `max_iterations: N`, `state`, `update`, `until` | `iterations`, `state`, `converged` |
| `compute` | `compute: {python: "module:function"}`, `args: {...}` | `result` |
| `launch` | `launch: [program, arg, ...]`, `files`, `capture: json` | `result` |

Less common: `execute` (IBM Executor; needs `shots`), `learn_noise`, `calibrate`,
`invoke` (IBM Functions catalog; not inside a managed workflow). See SPEC.md before using them.

Tasks run in the order their references imply, so never write an order.

### Giving values to circuit parameters

```yaml
bind:                                     # (alternatives shown; one line per parameter in a real task)
  theta: 0.5                              # one value
  theta: [0, pi/2, pi]                    # a sweep: a list
  theta: {from: 0, to: pi, points: 9}     # a sweep: evenly spaced, both ends included
  theta: {from: 0, to: 1, step: 0.25}     # a sweep by step
  phi: [0.4, 0.8]                         # ONE value for a length-2 vector (not a sweep)
```

Every parameter of the circuit must be bound. Two swept parameters need the same
number of points (they advance together); add `sweep: grid` beside `bind` for
every combination.

**Result shapes.** No sweep: `counts` is one histogram, `values.zz` one number.
One sweep: a list, one entry per point (`counts[2]`, `values.zz[2]`). Grid: nested
lists. Do not index a result that is not a list.

### Loops between jobs: `repeat`

Use `repeat` when classical code must see one job's result before the next job
is chosen. (Decisions inside one shot are `if` ops in the circuit instead.)

* `repeat:` holds the inner tasks, written like `tasks`. They run once per iteration.
* `state:` values carried between iterations, with their starting values.
  Read them with `${loop.state.<name>}`; `${loop.index}` counts from 0.
* `update:` the new state after each iteration, from that iteration's results.
* `until:` when to stop: a reference that is true, or
  `{value: <ref>, below: 0.001}` (also `at_most`, `above`, `at_least`, `equals`),
  or `{change_in: <ref>, below: 1e-6}`. `max_iterations` is always required.
* After the loop, `${tasks.<inner>...}` gives the last iteration's results, and the
  loop itself has `iterations`, `state` and `converged`.

A `compute` step calls a Python function you write: save it in a `.py` file
beside the workload file, and give the tools the workload by `path`, not as text.

## References

`${inputs.shots}` · `${tasks.readout.counts}` · `${tasks.energy.values.zz}` ·
`${tasks.scan.counts[2]}` · `${loop.index}` and `${loop.state.x}` (inside `repeat`).

Inside `{...}` or `[...]` a reference MUST be quoted: `bind: {theta: "${inputs.angle}"}`.

## Targets

```yaml
# no target at all: the ideal simulator, exact, no account (use this first)
target: {seed: 7}                         # the same, with the seed fixed in the document: only when that is asked for
target: {simulator: FakeManilaV2}         # simulated 5-qubit IBM device with noise
target: {backend: ibm_kingston}           # a real IBM quantum computer
target: {backend: least_busy, mode: batch}
```

Do not write a backend into the document unless asked: the same document is
moved to a simulator or a backend from outside (`--simulator`, `--backend`, or
the `simulator` / `backend` tool arguments). `mode` is `job` (default), `batch`
(independent jobs queue together) or `session` (use for `minimize` and `repeat`).
Error-mitigation `options` on `sample`/`estimate` are spelled as in
qiskit-ibm-runtime and have no effect on the ideal simulator.
A simulator run with no seed chooses one and returns it (`seed`). Give it back (`seed` to `qwl_simulate`,
`--seed N` to `qwl run`) to repeat that run exactly. `qwl_collect` lists every run with its seed and outputs.

Never put an API key or token in a workload.

`runtime` says where the classical side runs. Leave it out unless the person asks for Slurm
or supercomputer jobs. Then: `runtime: {type: slurm, coupling: loose, resources: {cpus: 4,
memory: 8G, walltime: 10m}}`. `coupling: loose` is one job per task, chained in the order the
tasks need; `tight` (the default) is one job for the whole workload. `needs: [other_task]` on
a task makes it wait for a task whose outputs it does not use. `qwl_simulate` runs the jobs,
with QWL's stand-in where the machine has no Slurm, and returns them under `slurm`.

## Worked examples

**"Make a Bell pair and measure it 1000 times."**

```yaml
qwl: "0.3"
name: bell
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
    shots: 1000
outputs:
  histogram: ${tasks.readout.counts}
```

**"Rotate a qubit by angles from 0 to pi in 9 steps and show the probability of 1."**

```yaml
qwl: "0.3"
name: rabi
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
      theta: {from: 0, to: pi, points: 9}
    shots: 2000
outputs:
  histograms: ${tasks.scan.counts}
```

**"What are <ZZ> and <XX> of a Bell state?"**

```yaml
qwl: "0.3"
name: bell-correlations
circuits:
  bell:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
observables:
  zz: {paulis: {ZZ: 1.0}}
  xx: {paulis: {XX: 1.0}}
tasks:
  correlations:
    estimate: bell
    observables: [zz, xx]
outputs:
  zz: ${tasks.correlations.values.zz}
  xx: ${tasks.correlations.values.xx}
```

**"Teleport a qubit prepared with ry(1.2) and check the result."**

```yaml
qwl: "0.3"
name: teleport
circuits:
  teleport:
    qubits: 3
    clbits: {bell: 2, out: 1}
    ops:
      - ry(1.2): 0
      - h: 1
      - cx: [1, 2]
      - cx: [0, 1]
      - h: 0
      - measure: {0: "bell[0]", 1: "bell[1]"}
      - if: "bell[1] == 1"
        then:
          - x: 2
      - if: "bell[0] == 1"
        then:
          - z: 2
      - measure: {2: "out[0]"}
tasks:
  run:
    sample: teleport
    shots: 4000
outputs:
  received: ${tasks.run.registers.out}
```

**"Find the ground-state energy of H = ZZ + 0.4 XI + 0.4 IX with a variational circuit."**

```yaml
qwl: "0.3"
name: vqe
target:
  mode: session
circuits:
  ansatz:
    qubits: 2
    parameters: [{vector: t, length: 4}]
    ops:
      - ry(t[0]): 0
      - ry(t[1]): 1
      - cx: [0, 1]
      - ry(t[2]): 0
      - ry(t[3]): 1
observables:
  hamiltonian: {paulis: {ZZ: 1.0, XI: 0.4, IX: 0.4}}
tasks:
  search:
    minimize: hamiltonian
    circuit: ansatz
    initial: {random: {seed: 3}}
    optimizer: {method: COBYLA, max_iterations: 200}
outputs:
  energy: ${tasks.search.value}
  parameters: ${tasks.search.parameters}
```

**"Find the ry angle at which <Z> = 0.25, by bisection."** (A loop between jobs.
Save the function as `steps.py` beside the workload and pass the workload by `path`.)

```yaml
qwl: "0.3"
name: bisect-angle
circuits:
  probe:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
tasks:
  search:
    repeat:
      measure:
        estimate: probe
        observables: z
        bind: {theta: "${loop.state.mid}"}
      narrow:
        compute: {python: "steps:narrow"}
        args:
          low: ${loop.state.low}
          high: ${loop.state.high}
          mid: ${loop.state.mid}
          z: ${tasks.measure.values.z}
    max_iterations: 30
    state: {low: 0.0, high: 3.14159265, mid: 1.57079633}
    update:
      low: ${tasks.narrow.result.low}
      high: ${tasks.narrow.result.high}
      mid: ${tasks.narrow.result.mid}
    until: {value: "${tasks.narrow.result.error}", below: 0.001}
outputs:
  angle: ${tasks.search.state.mid}
  iterations: ${tasks.search.iterations}
  converged: ${tasks.search.converged}
```

```python
# steps.py
def narrow(low, high, mid, z, target=0.25):
    if z > target:          # <Z> = cos(theta) falls as theta grows: the angle is too small
        low = mid
    else:
        high = mid
    return {"low": low, "high": high, "mid": (low + high) / 2, "error": abs(z - target)}
```

## Common mistakes

* Unquoted reference inside braces: write `{theta: "${inputs.a}"}`.
* Indexing a single result: `counts[0]` when there is no sweep. Use `counts`.
* Forgetting `bind` for a circuit with parameters, or binding a name the circuit lacks.
* Measurements in a circuit used with `estimate` together with `if`: not allowed on the ideal simulator.
* Uppercase or hyphenated names for circuits and tasks: use `my_circuit`.
* Arithmetic inside a reference (`${loop.state.x + 1}`): do it in a `compute` function, or in a gate
  expression with a circuit parameter bound to `${loop.index}`.
* Dense Pauli labels of the wrong length: one letter per qubit.
