# QWL — a declarative workload language for Qiskit on IBM Quantum

Describe a quantum workload in one YAML file: the circuits, what to do with
them, and where to run. QWL checks the file and turns it into a plain Qiskit
script, and into Slurm or IBM managed-workflow files when the classical side
runs on a cluster or in IBM's cloud.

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
    shots: 1024

outputs:
  histogram: ${tasks.readout.counts}
```

```
$ qwl run bell.qwl.yaml
histogram
  00  ████████████████████████████████  533  (52.1%)
  11  █████████████████████████████     491  (47.9%)
```

(Counts vary from run to run. Each run prints the seed it chose, and `--seed N`
repeats it; `target: {seed: 37}` in the file gives exactly these every time.)

The same file runs in three places, unchanged:

```
qwl run bell.qwl.yaml                               # ideal simulator: no account, exact
qwl run bell.qwl.yaml --simulator FakeManilaV2      # simulated IBM device, with its noise
qwl run bell.qwl.yaml --backend ibm_kingston        # an IBM QPU
```

The last one uses QPU time, so it shows the plan and asks before submitting.

## Install

**With Claude Code on the web**, follow [INSTALL.md](INSTALL.md): one cloud environment gives
every session the QWL tools, the skill and your IBM account.

**On your own computer**: Python 3.10 or newer. Straight from GitHub:

```
pip install "qwl[ideal] @ git+https://github.com/JavaFXpert/qwl"
```

Or from a clone of this repository, pick one:

```
pip install ".[ideal]"     # compiler + Qiskit + Aer: everything in the first half of the tutorial
pip install ".[ibm]"       # adds the IBM primitives, samplomatic, noise learning, the Functions catalog
pip install ".[hpc]"       # adds QRMI, for Slurm clusters with a quantum resource
pip install .              # the compiler alone (validate, plan, compile); it needs only PyYAML and jsonschema
```

Then:

```
qwl new hello                  # writes hello.qwl.yaml
qwl run hello.qwl.yaml
```

## What a workload can say

| You want to | Write | Example |
|---|---|---|
| Sample a circuit | `sample` | `01-bell`, `02-sweep` |
| Estimate observables, with error mitigation options | `estimate` | `03-estimate` |
| Branch on measurements inside a circuit | `if`, `for`, `while`, `reset` ops | `04-feedforward`, `09-active-correction` |
| Run a variational algorithm | `minimize` | `05-vqe` |
| Loop between quantum jobs and classical code | `repeat` | `06-feedback-search` |
| Control twirling and execution exactly (Executor, samplomatic) | `execute` | `07-directed-execution` |
| Learn and inject noise | `learn_noise` | `08-noise-learning` |
| Call your Python, or a Qiskit addon | `compute` | `10-diagonalization` |
| Start an external or MPI program | `launch` | `11-diagonalization-pipeline` |
| Keep your side free of Python, with a solver in C++ or any language | `launch`, inline circuits | `13-native-solver` |
| Call an IBM Quantum Functions catalog function | `invoke` | `12-catalog-function` |
| Say what a correct result looks like, and have every run check it | `expect` | `14-expectations` |
| Run the classical side on Slurm with a QPU (QRMI) | `runtime: {type: slurm}` | `profiles/ibm-hpc.yaml` |
| Run it as an IBM managed workflow | `runtime: {type: managed_workflow}` | `profiles/ibm-managed.yaml` |
| Deploy a variational algorithm once and call it from a program (a web app), with a new graph each time | `minimize`, a `list` input, a managed workflow | `15-maxcut-vqe`, `profiles/maxcut-managed.yaml`, `clients/maxcut_client.py` |
| Train classically, sample several circuits in one job, then apply a rule no QUBO holds (QAMOO portfolio selection under a CVaR limit) | `compute`, a `sample` sweep bound from computed values | `16-portfolio-selection` |
| Estimate an average by amplitude estimation (an option's price, a severe-loss probability), several circuits in one job, graded against the exact sum | `compute`, a list-form `sample`, values bound per circuit | `17-amplitude-estimation` |
| Use expectation values as features for a classical classifier, in a fair comparison with classical features (one estimator job over every observation) | `compute`, `estimate` with a computed bind table | `18-quantum-features` |
| Choose which trades settle together: QAOA proposes batches under a penalty at five strengths, and the ledger check decides | `compute`, a `sample` sweep bound from computed values | `19-trade-settlement` |
| Allocate units of $100 under a budget penalty, check business rules, fees, cash and risk classically, and compare QAOA with two local searches and random guessing against the exact best | `compute`, a `sample` sweep bound from computed values | `20-portfolio-allocation` |

## Use it from an AI agent

QWL is also the step between a request in English and a run on a quantum
computer. `qwl mcp` serves fifteen tools over the Model Context Protocol, so an
agent such as Claude can write a workload, have it checked, simulate
it, show you the plan, and submit to a QPU only after you approve.

```
qwl mcp                    # define, validate, draw, simulate, plan
qwl mcp --allow-submit     # also submit to IBM QPUs, after your approval
qwl mcp --allow-templates  # also submit runs under templates you approved
```

The server needs nothing beyond this package. Submission is off unless you turn
it on, and a submission must carry the code of the plan that was shown.
[INSTALL.md](INSTALL.md) sets it up for Claude Code on the web, and
[AGENTS-SETUP.md](AGENTS-SETUP.md) for your own computer and other agents;
`skill/quantum-workload/SKILL.md` is the procedure the agent follows, and
`qwl card` prints the short language reference it learns from. A diagram of
the package's modules, the skill and the workload bench around a Claude Code
session is in [DESIGN.md](DESIGN.md#81-the-parts-with-claude-code).

## Commands

```
qwl new NAME                 write a starter workload
qwl validate FILE            check everything that can be checked without running
qwl plan FILE                what runs where, in what order
qwl draw FILE [CIRCUIT]      draw the circuits
qwl show FILE                the Qiskit code this workload becomes
qwl run FILE                 run on this machine      (--resume, --dry-run, --task, --json); a workload
                             for Slurm runs as its jobs, through Slurm or the stand-in
qwl submit FILE              submit to an IBM backend without waiting   (--backend, --approve)
qwl collect [RUN]            where a submitted run stands; its result once the job is done
qwl compile FILE -o DIR      write the script and the deployment files
qwl card                     the short language card
qwl course check DIR         check a course for the companion against the simulator
qwl status                   what is installed and set up here, with no secrets shown
qwl backends                 the IBM backends your account can use, least busy first
qwl slurm-standin DIR        sbatch and srun for this machine: run the Slurm job files without a cluster
qwl managed-standin DIR      a managed-workflow service on this machine: run deploy.py without IBM
qwl mcp                      serve QWL to AI agents (Model Context Protocol)
```

`validate` and `plan` take `--json` for machine-readable results.

Everywhere: `-f PROFILE` merges a profile, `--set name=value` sets an input,
`--backend` and `--simulator` choose the target.

## How it is put together

* The language is small: seven main sections and ten verbs. A workload says *what*
  (`circuits`, `observables`, `tasks`, `outputs`, `inputs`) separately from
  *where* (`target` for the quantum side, `runtime` for the classical side).
* Moving a workload is a matter of a profile, never of editing it. The
  diagonalization example runs on a laptop as written and on an IBM QPU with a
  Slurm cluster with `-f profiles/ibm-hpc.yaml`.
* The language names no programming language. Circuits, observables and
  classical steps all have forms that are plain data or plain programs, and
  where a workload does call Python the word `python` is written as a key.
* `qwl` is a compiler. The script it generates is Python (the one Qiskit
  interface that covers the whole language today); it imports Qiskit and
  nothing of QWL, so it can be read, audited, and run where QWL is not installed.
* Runs are recoverable: job IDs are recorded before waiting, loop iterations
  are checkpointed, and `--resume` continues without resubmitting.
* Nothing has to wait on IBM's queue: `--detach` submits and stops, and the
  result is collected later by job ID.
* A workload file never holds a credential.

## What has been exercised

The test suite (630 tests) runs every local path on simulators: all examples
except the catalog call, the ideal and device targets, sweeps, feed-forward,
the Executor, noise learning, `repeat` (including nested and resumed), file and
stdin hand-off to external programs, and the dry-run flow. The files generated
for a Slurm cluster are run too, unchanged, by a stand-in for `sbatch` and
`srun` (`qwl slurm-standin`), and the `deploy.py` of a managed workflow by a
stand-in for IBM's service (`qwl managed-standin`). The agent server is
driven by the official MCP client library: handshake, tool listing, a
validate-fix-simulate exchange, refused submissions, and background runs that
are interrupted and resumed.

On a Grok Bot, the repository's owner has run the simulator side end to end:
setup, eight requests in English answered correctly (three of them composed
without a matching example, one a loop between jobs), a broken document
repaired from the validator's messages, and a refusal to submit to hardware
without approval. The same Bot has used IBM hardware through the tools: backends
and queues listed, a dry run priced by IBM, and four sampling workloads (a Bell
pair and a 7-qubit GHZ state) submitted after approval and collected later.
A Claude cloud session has done the same through the command line: Bell pairs,
expectation values with readout mitigation and twirling, and a teleportation
circuit with mid-circuit measurement and feed-forward, submitted without
waiting and collected later. Since then, Claude Code on the web has run the
same path through the tools, set up by [INSTALL.md](INSTALL.md): a Bell pair
planned, priced and submitted after a yes.
[AGENTS-SETUP.md at tag `v0.3.0`](https://github.com/JavaFXpert/qwl/blob/v0.3.0/AGENTS-SETUP.md)
lists what was tried before that.

That is two verbs, `sample` and `estimate`, in one execution mode. The rest of
the IBM path (`execute`, other mitigation options, batch and session modes) has
not been run on hardware. The cluster path has been run with a stand-in
in Slurm's place: the script generated for QRMI has sampled a Bell pair on IBM
hardware through the real QRMI library, started by the generated `job.sbatch`.
The closed loop of the diagonalization example has run that way on hardware
too, and the chained-job pipeline on a simulator. That was from a Claude
session; a Grok Bot has repeated the install, the pipeline and the Bell pair,
and has run the loop at 16 sites, where the samples matter: within half a
percent of the exact energy, against 12% short for random bitstrings. Nothing has been run on a Slurm cluster, with more
than one MPI task, or against the Functions catalog or the managed-workflow
service. Those paths are generated from the installed packages' interfaces and
syntax-checked; job re-attachment is tested with stand-in jobs.
[SPEC.md section 15](SPEC.md#15-coverage) lists every capability with its
status.

## Documents

* [INSTALL.md](INSTALL.md) — the installation guide for Claude Code on the web.
* [tutorials/](tutorials/README.md) — a course that teaches quantum computing by asking Claude for experiments,
  in eighteen lessons.
* [courses/](courses/README.md) — the same course as a companion will teach it, one step at a time: the format of
  a course's script, how a course is checked, and the two tools that take a student through it and keep their
  place. In a session set up by INSTALL.md, say "Start the Foundations course". All six lessons of Part 1 are
  written ([the design](design/course-companion.md)), and [courses/writing-a-course.md](courses/writing-a-course.md)
  says how to write a lesson. The companion is experimental: [courses/](courses/README.md) says where it
  stands.
* [TUTORIAL.md](TUTORIAL.md) — learn the language step by step.
* [SPEC.md](SPEC.md) — the reference.
* [DESIGN.md](DESIGN.md) — the design: its rules, how the compiler and the tools are built, and the reasons.
* [AGENTS-SETUP.md](AGENTS-SETUP.md) — QWL on your own computer and from other agents: the server, the tools, and
  what protects you.
* [service/](service/README.md) — a prototype HTTP service that runs registered workloads on request: simulators at
  once or queued, IBM machines only with a plan a named person approved, for one run, or under an approval
  template a person approved once at a terminal, within its budget. An image
  (`service/Dockerfile`) and a Render blueprint (`render.yaml`) deploy it, with hardware runs behind a person's approval. It has tests of its own (`cd service && pytest`).
* [apps/maxcut-demo/](apps/maxcut-demo/README.md) — a web page that shows MaxCut solved by VQE: edit a graph,
  watch the cut form, and see the algorithm and the jobs behind it. Its server runs graphs through the
  service: anyone simulates, and a presenter signed in with a passphrase runs on IBM hardware under the
  approved template. Without the server, the page replays recorded runs. Its server has tests of its own
  (`cd apps/maxcut-demo/server && pytest`).
* [apps/portfolio-selection-demo/](apps/portfolio-selection-demo/README.md) — a web page that shows portfolio
  selection under a risk limit by QAMOO: edit a menu of fictional assets, watch QAOA propose portfolios at nine
  preferences, and move the risk rule to choose again from the same proposals. Its server runs menus through the
  service: anyone simulates, and a presenter signed in with a passphrase runs on IBM hardware under the approved
  template. Without the server, the page replays recorded runs and computes a changed menu in the browser. Its server
  has tests of its own (`cd apps/portfolio-selection-demo/server && pytest`).
* [apps/portfolio-allocation-demo/](apps/portfolio-allocation-demo/README.md) — a web page for unit 3 of the course
  notebooks: four fictional assets held in units of $100 under business rules, fees and a risk limit. QAOA, two local
  searches and random guessing propose holdings, each graded against the exact best of all 256; change a rule that is
  checked after the run and the same proposals are graded again. Its server runs cases through the service: anyone
  simulates, and a presenter signed in with a passphrase runs on IBM hardware under the approved template. Without
  the server, the page replays recorded runs and computes a changed case in the browser. Its server has tests of its
  own (`cd apps/portfolio-allocation-demo/server && pytest`).
* [apps/finance-landscape-demo/](apps/finance-landscape-demo/README.md) — web pages for unit 1 of the course
  notebooks, one per example: Decide (which trades settle together: QAOA proposes batches, the ledger check
  chooses), Price (an option) and Risk (the chance of a severe loss on two loans whose
  defaults depend on each other), each estimated exactly, by Monte Carlo, by ordinary sampling and by amplitude
  estimation, with each amplified circuit's counts narrowing the answer; and Learn, a fair comparison of a
  classifier on quantum features with the original features, a quadratic map and a constant. Its server runs the pages' models
  through the service: anyone simulates, and a presenter signed in with a passphrase runs on IBM hardware under the
  approved template of the page's workload. Without the server, the page replays recorded runs and computes a changed
  model in the browser. Its server has tests of its own (`cd apps/finance-landscape-demo/server && pytest`).
* [presentations/concepts-over-syntax/](presentations/concepts-over-syntax/README.md) — an eleven-slide talk for
  developers, "Concepts over syntax: learning Qiskit with an AI coding agent and QWL": a Bell pair in one file,
  MaxCut by VQE in one session on ibm_kingston, the six places a workload runs, the MaxCut demo with a diagram of
  how it runs, and the language on one slide. Open its `preview.html` in a browser to read the slides.
* `schema/qwl-0.3.schema.json` — JSON Schema, for editor completion and validation.

```
pip install ".[ibm,test]" qiskit-addon-sqd && pytest tests      # run the tests
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
