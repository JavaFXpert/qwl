# Learning quantum computing with your Bot

## Part 4: Solving problems

The first three parts built circuits by hand: you said which gates, and the
Bot ran them. Useful quantum computing mostly does not work that way. A
classical computer and a quantum computer take turns, each doing what it is
good at. This part builds up to that, and ends with a real problem solved on a
real machine.

15. [Letting a computer turn the dials](#lesson-15-letting-a-computer-turn-the-dials)
16. [Taking turns](#lesson-16-taking-turns)
17. [A real problem: a chain of magnets](#lesson-17-a-real-problem-a-chain-of-magnets)
18. [When the classical side needs a supercomputer](#lesson-18-when-the-classical-side-needs-a-supercomputer)

Every experiment here runs on a simulator and spends nothing. Lessons 16 to 18
use files from the QWL repository, so the Bot works in a copy of it, from its
terminal. Simulator numbers were produced by running the documents and
commands shown. The results from a real machine in lessons 17 and 18 are from
a run on record.

---

## Lesson 15: Letting a computer turn the dials

### The idea

Lesson 3 had one dial, and you turned it. A circuit can have many, and for
most problems nobody knows the right settings in advance. So a classical
computer searches for them:

1. Pick settings for the dials.
2. Run the circuit and work out a **score**.
3. Adjust the settings to improve the score.
4. Repeat until the score stops improving.

This is a **variational algorithm**. The score is usually an **energy**: an
observable, in the sense of lesson 4, whose lowest possible value is the
answer wanted. Finding the lowest energy of a system is the form that many
problems in chemistry and materials take, which is why this pattern matters.

### Ask your Bot

```
On the simulator, find the lowest energy of the observable ZZ + 0.4 XI + 0.4 IX on two
qubits. Use a circuit with four RY gates and one CX: RY on each qubit, a CX from 0 to 1,
then RY on each qubit again, with four free angles. Minimize with the COBYLA method from a
random start with seed 3. Show me the document, the energy found and the number of
evaluations.
```

### What comes back

```yaml
qwl: "0.3"
name: tune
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
  energy: {paulis: {ZZ: 1.0, XI: 0.4, IX: 0.4}}
tasks:
  search:
    minimize: energy
    circuit: ansatz
    initial: {random: {seed: 3}}
    optimizer:
      method: COBYLA
      max_iterations: 200
outputs:
  energy: ${tasks.search.value}
  settings: ${tasks.search.parameters}
  evaluations: ${tasks.search.evaluations}
```

| | |
|---|---|
| Energy found | −1.2806248446 |
| Lowest possible | −1.2806248475 |
| Evaluations | 157 |
| Settings found | −1.776, −0.648, 2.809, 0.263 |

### Reading it

**The document.** `parameters: [{vector: t, length: 4}]` declares four dials
at once, used as `t[0]` to `t[3]`. The observable has three terms with
weights: a ZZ term, as in lesson 6, and an X term on each qubit. Think of two
small magnets that want to point opposite ways, each also pushed sideways. The
new verb is `minimize`: it names the score, the circuit, where to start and
how to search.

**The result.** After 157 tries the energy was −1.2806248446. The true minimum
for this observable can be worked out exactly, and it is −1.2806248475. The
search found it to eight decimal places.

**What an evaluation is.** Each of the 157 was a full run of the circuit to
estimate the energy at one setting of the dials. On a simulator that is
instant. On a real machine each one is a job that queues and is paid for.
This is why the usual practice, and the one your Bot will suggest, is to do
the search on a simulator and then run the tuned circuit once on the real
machine.

The circuit with its dials is called an **ansatz**, a German word for an
educated first guess. Its choice matters: the search can only find what the
circuit is able to express.

### Try changing

```
Do it again with both X terms at weight 1.0 instead of 0.4.
```

The energy found is −2.23607, in 68 evaluations. The exact answer is −√5,
about −2.23607. A stronger sideways push changes the answer and the path to
it, and the same four dials still reach it.

> **The maths (optional).** For ZZ + g (XI + IX) the lowest energy is
> −√(1 + 4g²). At g = 0.4 that is −√1.64, and at g = 1 it is −√5. Real
> problems have no such formula, which is the reason to search.

---

## Lesson 16: Taking turns

### The idea

In lesson 15 the classical side was built in. This lesson opens it up. You
write the classical step yourself, and the workload says how the two sides
take turns: run a circuit, hand the result to your code, let the code decide
what the next circuit should be, and go round again.

Compare lesson 10. There a decision was made *inside* a shot, in millionths
of a second, by the machine itself. Here a whole job finishes, ordinary code
looks at the result for as long as it likes, and a new job is sent.

The task is a guessing game. Lesson 4 found that ⟨Z⟩ is 0.5 at an angle of
π/3. At what angle is it 0.25? Guess the middle of a range, measure, and keep
the half of the range the answer must be in.

### Ask your Bot

This needs a file of code beside the document, so the Bot works from a copy of
the QWL repository.

```
In your terminal, clone https://github.com/JavaFXpert/qwl into ~/qwl-course, make a Python
virtual environment there, and install it with: pip install ".[ideal]" qiskit-addon-sqd
Then go to its examples folder and run:
  qwl run 06-feedback-search.qwl.yaml
Show me the output, and show me the files 06-feedback-search.qwl.yaml and lib/search.py.
This uses the simulator only.
```

### What comes back

The heart of the document:

```yaml
tasks:
  search:
    repeat:
      measure:
        estimate: probe
        observables: z
        bind: {theta: "${loop.state.angle}"}
      narrow:
        compute: {python: "lib.search:bisect"}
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

And the classical step, which is the only code in this course that is not QWL:

```python
def bisect(low, high, angle, observed, target):
    if observed > target:
        low = angle
    else:
        high = angle
    return {"low": low, "high": high, "next_angle": (low + high) / 2, "angle": angle,
            "error": abs(observed - target), "exact": math.acos(target)}
```

| Round | Angle tried | ⟨Z⟩ measured | So the angle is |
|---|---|---|---|
| 1 | 1.5708 | 0.0000 | too large |
| 2 | 0.7854 | 0.7071 | too small |
| 3 | 1.1781 | 0.3827 | too small |
| 4 | 1.3744 | 0.1951 | too large |
| 5 | 1.2763 | 0.2903 | too small |
| ... | | | |
| 11 | 1.3177 | 0.2504 | close enough |

The run stops after 11 rounds at an angle of 1.31769. The exact answer is
1.31812.

### Reading it

**`repeat`** holds the tasks that run once per round: `measure`, a quantum
task, and `narrow`, a classical one.

**`compute`** calls a function you wrote: `lib.search:bisect` is the function
`bisect` in the file `lib/search.py`. Read the function as a recipe. If the
measured value is above the target, the angle was too small, so raise the
bottom of the range; otherwise lower the top. Then try the middle.

**`state`** is what is carried from one round to the next, with its starting
values: the range, and the angle to try. **`update`** says how each round's
results become the next round's state. **`until`** says when to stop, and
`max_iterations` is the limit in case it never does.

**Order is never written down.** `narrow` uses the result of `measure`, so it
runs after it. Everywhere in QWL, a task that needs another's result waits for
it, and that is the only rule.

A loop is also safe to interrupt. Each finished round is saved, and a run that
stops part-way can be resumed from the last complete round instead of from
the start.

### Try changing

```
Run it again with: qwl run 06-feedback-search.qwl.yaml --set target_z=0.5
```

It stops after 10 rounds at 1.04617. The exact answer is π/3, about 1.04720,
the angle from lesson 4. `--set` changes one of the document's `inputs`
without editing the file.

---

## Lesson 17: A real problem: a chain of magnets

### The idea

Here is a problem physicists care about. Take a row of tiny magnets. Each
wants to line up with its neighbours, and a field applied from the side tries
to turn them all. What is the lowest energy the row can have?

It is lesson 15's observable, grown: a ZZ term for each pair of neighbours and
an X term for each magnet. And it is hard for an ordinary computer for a plain
reason. With n magnets there are 2ⁿ arrangements to account for: 8 for three
magnets, 65,536 for sixteen, and a thousand million million for fifty.

The method in this lesson does not ask the quantum computer for the energy. It
asks for something quantum computers are naturally good at: *which
arrangements matter*.

1. A circuit lets the row evolve for a short time and is measured. Each shot
   is one arrangement, and the important ones turn up most.
2. A classical computer solves the problem exactly, but only among the
   arrangements that turned up. That is a small job.
3. Go round again, letting the circuit run a little longer, adding new
   arrangements to the collection. Stop when the energy no longer improves.

The quantum computer proposes and the classical one disposes. The method has
a useful property: its answer can never be lower than the true energy, and it
can only get closer as arrangements are added. It is called sample-based
diagonalization.

### Ask your Bot

In the copy of the repository from lesson 16:

```
In ~/qwl-course/examples, with the virtual environment active, run these on the simulator
and show me both outputs:
  qwl run 10-diagonalization.qwl.yaml
  qwl run 10-diagonalization.qwl.yaml --set sites=16 --set tol=0.001
```

### What comes back

| Magnets | Arrangements possible | Arrangements used | Rounds | Energy found | Exact energy |
|---|---|---|---|---|---|
| 3 | 8 | 8 | 3 | −2.786587 | −2.786587 |
| 16 | 65,536 | 5,837 | 7 | −17.203570 | −17.294729 |

### Reading it

**Three magnets** is a warm-up. All eight arrangements were found, so the
classical step solved the whole problem and the answer is exact. Nothing
quantum was needed, and it would be dishonest to pretend otherwise.

**Sixteen magnets** is different. The method used 5,837 arrangements out of
65,536, under a tenth, and came within 0.53% of the exact energy. The exact
figure is known because this particular chain has a formula; the method did
not use it.

Now the question to ask of any quantum result: **was the quantum computer
doing anything?** The test is to replace its samples with random arrangements,
the same number of them, and run the classical step on those.

| 16 magnets, 2000 shots per round | Energy | Short of exact |
|---|---|---|
| Exact | −17.2947 | |
| Random arrangements, same number | −15.13 | 12.5% |
| Ideal simulator | −17.2036 | 0.53% |
| Simulated `ibm_kingston`, with its noise | −17.1862 | 0.63% |
| The real `ibm_kingston`, 2 December 2026 | −17.2114 | 0.48% |

![The energy found for the chain of 16 magnets by each method, on one scale. Random arrangements give minus 15.13. The simulated device, the ideal simulator and the real machine give minus 17.19, minus 17.20 and minus 17.21, all close to the exact value of minus 17.29.](images/chain-16.svg)

Random arrangements fall 12.5% short. The quantum samples fall half a percent
short. So the samples carried the result. At three magnets, and at twelve,
random arrangements do just as well, because there are few enough that chance
finds them all. Sixteen is the first size where the difference shows.

**The real machine.** The last row is a run on record: a Grok Bot ran this
loop on `ibm_kingston` on 2 December 2026. Seven rounds, one quantum job each,
priced beforehand by IBM at 3 seconds a job. It used 6,579 arrangements and
found −17.2114.

That is slightly *better* than the ideal simulator, and the reason is worth
having. The machine's errors scatter some shots onto arrangements the perfect
circuit would not have produced. More arrangements can only lower the energy,
so here a little noise helped. It stayed above the exact value, as it must.

**A sense of proportion.** Sixteen magnets can be solved exactly on a laptop
in a second. Nothing here beat a classical computer. What the run shows is the
method working end to end, on real hardware, at a size where the quantum
computer's contribution can be told apart from chance. Researchers apply the
same method to systems of many more qubits, where the classical step alone
needs a supercomputer. That is the next lesson.

### Try changing

```
Run the 16-magnet case again with --set shots=500.
```

Fewer shots per round means fewer arrangements collected and an energy further
from exact: 1,960 arrangements and −17.0414, which is 1.5% short. How good the answer is depends on how well the samples cover the
arrangements that matter.

---

## Lesson 18: When the classical side needs a supercomputer

### The idea

In lesson 17 the classical step took a few seconds. For a system of fifty or
more qubits it can take a supercomputer hours. A supercomputer is shared, and
nobody runs things on it directly. You hand a **job file** to a scheduler,
most often one called Slurm, saying what you need: how many processors, how
much memory, for how long. The scheduler runs it when its turn comes.

A quantum computer can be attached to such a machine as one more resource to
ask for. IBM's interface for that is called QRMI, and with it a job requests a
quantum computer in one line, beside its processors and memory.

For a workload, moving there changes nothing in the document. The circuits,
tasks and loop stay as they are. A separate small file, a **profile**, says
*where*:

```yaml
target:
  backend: ibm_kingston

runtime:
  type: slurm
  coupling: tight
  qpu_access: qrmi
  state_dir: state
  resources:
    walltime: 30m
```

From the workload and the profile, QWL writes the job file:

```bash
#!/bin/bash
#SBATCH --job-name=diagonalization
#SBATCH --output=diagonalization-%j.out
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --time=00:30:00
#SBATCH --qpu=ibm_kingston

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")}"
export QWL_STATE_DIR=state

python workload.py "$@"
```

The lines that begin `#SBATCH` are the requests to the scheduler. The one that
ends `--qpu=ibm_kingston` asks for the quantum computer.

### Ask your Bot

You almost certainly have no supercomputer to hand, and neither does your Bot.
QWL includes a stand-in: small programs with the scheduler's command names
that run job files on an ordinary computer. It lets you see the job files
work. This experiment uses the simulator.

```
In ~/qwl-course/examples, with the virtual environment active, run these and show me the
output of each:
  qwl slurm-standin ~/slurm-course
  export PATH=~/slurm-course/bin:$PATH
  printf 'runtime: {type: slurm, coupling: loose, state_dir: state}\n' > /tmp/cluster.yaml
  qwl compile 11-diagonalization-pipeline.qwl.yaml -f /tmp/cluster.yaml --simulator ideal -o build-sim
  ln -s "$PWD/lib" build-sim/lib
  SBATCH_WAIT=1 build-sim/submit.sh
  sacct
  cat build-sim/state/outputs.json
This uses the simulator only. Do not add a --qpu option to anything.
```

### What comes back

```
sample: job 1
diagonalize: job 2
summary: job 3
```

```
JobID    JobName                  State      ExitCode
1        diagonalization-pipeline COMPLETED  0:0
2        diagonalization-pipeline COMPLETED  0:0
3        diagonalization-pipeline COMPLETED  0:0
```

and an energy of −2.7865868506743725, the exact value for three magnets.

### Reading it

This example is lesson 17's method split into three separate jobs: one that
samples, one that solves, one that summarises. With `coupling: loose` in the
profile, QWL wrote a job file for each and a script, `submit.sh`, that hands
them to the scheduler in a chain: the second starts only when the first has
succeeded, the third after the second. The results travel between them as
files.

On a real cluster only the first job would ask for the quantum computer, and
the second could be given a hundred processors. Each task gets the machine it
needs, and the workload document knows nothing about any of it.

**On a real machine.** The 16-magnet run in lesson 17 was done exactly this
way: compiled with the profile above, submitted with the stand-in's `sbatch`,
reaching `ibm_kingston` through the real QRMI library. Each of the seven
quantum jobs was submitted by one process and collected by a later one, so
nothing sat waiting on IBM's queue, and none was submitted twice.

**What has not been done.** These job files have not been run on a real Slurm
cluster. The stand-in checks that they do what they should; it does not
schedule, share or limit anything, as a real one does.

**A warning.** A job file that asks for `--qpu` spends machine time when it is
run, and no plan or approval code stands in front of it, here or on a
cluster. The stand-in hands a quantum computer to a job only if you have named
that machine to it. The [quick start](quickstart-grok-bot.md) describes the
rule that stops a Bot's terminal from doing so unasked.

---

## Where to go from here

You have gone from one qubit to a physics problem run on a real quantum
computer. Along the way:

* **States and questions.** Superposition, entanglement, and that what you
  learn depends on what you ask (lessons 1 to 6).
* **Real machines.** Noise, queues, cost, and how sure a number is (7 to 9).
* **Algorithms.** Circuits that act on their own measurements, repair errors
  and search, and how to get closer to the truth (10 to 14).
* **Problems.** Quantum and classical computers taking turns, up to a
  supercomputer (15 to 18).

Some directions from here:

* **Ask your own questions.** The Bot takes requests in ordinary words. Change
  a circuit and predict the result before you run it; being wrong is the
  fastest way to learn this subject.
* **Read the documents.** By now you can. [TUTORIAL.md](../TUTORIAL.md) teaches
  the language itself, for writing workloads by hand.
* **Look at the examples.** The `examples` folder has thirteen, including ones
  this course did not reach.
* **Check what you are told.** For any quantum result, ask what lesson 17
  asked: would chance have done as well, and how do we know?
