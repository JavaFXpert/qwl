# Learning quantum computing with your Bot

## Part 2: Real machines

[Part 1](course-1-foundations.md) used a perfect simulator. Real quantum
computers are not perfect, and learning to work with one is mostly learning to
read results that are a little wrong. This part takes three steps:

7. [A machine that makes mistakes](#lesson-7-a-machine-that-makes-mistakes)
8. [Your first run on a real quantum computer](#lesson-8-your-first-run-on-a-real-quantum-computer)
9. [Bigger is harder](#lesson-9-bigger-is-harder)

Lessons 7 and 9 run on a *simulated device*: a simulation that copies the
errors of a real IBM machine. It is free and needs no account. Lesson 8 runs
on a real machine, which needs Part B of the
[quick start](quickstart-grok-bot.md) and spends about two seconds of machine
time. You can read lesson 8 without running it.

The lessons keep the shape of Part 1. Simulated-device numbers were produced by
running the documents shown, with seed 7. Results from real machines are from
runs on record, and each says which machine and when; yours will differ.

---

## Lesson 7: A machine that makes mistakes

### The idea

A real qubit is a physical thing: in IBM's machines, a tiny superconducting
circuit kept colder than outer space. Three things go wrong with it.

* **Gates are slightly off.** An H gate is a carefully shaped microwave pulse,
  and no pulse is perfect. Two-qubit gates such as CX are the worst offenders.
* **States fade.** A qubit left alone slowly loses its state to its
  surroundings. Everything must finish before that happens.
* **Readout slips.** Measuring is itself an operation that sometimes reports 0
  for a 1, or the reverse.

QWL can run a circuit on a simulation that includes a model of all three, taken
from a real IBM machine. The one used here is called `FakeManilaV2`: a copy of
a five-qubit machine, noise included.

### Ask your Bot

```
Run the Bell pair from lesson 2 on the simulated device FakeManilaV2, 1000 shots.
Show me the document and the histogram.
```

### What comes back

```yaml
qwl: "0.3"
name: noisy-bell
target:
  simulator: FakeManilaV2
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

| Answer | Ideal simulator (lesson 2) | Simulated device |
|---|---|---|
| `00` | 489 | 506 |
| `01` | 0 | 19 |
| `10` | 0 | 13 |
| `11` | 511 | 462 |

### Reading it

**The document** has one new section. `target` says *where* the circuit runs,
and everything else says *what* to run. That separation is the point of it:
the circuit and the task are word for word the ones from lesson 2. Without a
`target` a document runs on the ideal simulator.

**The histogram** now has `01` and `10` in it: 32 shots of 1000 where the two
qubits disagreed, which a Bell pair never does. About 3% of the answers are
wrong. Nothing is broken. This is what a quantum computer's output looks like,
and the skill is in reading through it.

### Seeing one kind of error by itself

Readout error is the easiest to isolate, because it needs no gates at all.

```
On FakeManilaV2, sample two one-qubit circuits 1000 times each: one that only measures,
and one that applies an X gate and then measures.
```

```yaml
qwl: "0.3"
name: idle
target:
  simulator: FakeManilaV2
circuits:
  rest:
    qubits: 1
    ops:
      - measure_all
  flip:
    qubits: 1
    ops:
      - x: 0
      - measure_all
tasks:
  read:
    sample: [rest, flip]
    shots: 1000
outputs:
  rest: ${tasks.read.counts[0]}
  flip: ${tasks.read.counts[1]}
```

| Circuit | Should give | `0` | `1` |
|---|---|---|---|
| Only measure | always `0` | 984 | 16 |
| X, then measure | always `1` | 13 | 987 |

A qubit that was never touched reads as 1 in 16 shots of 1000. On the ideal
simulator both rows are 1000 to nothing. So a share of every wrong answer you
will ever see comes from the last step alone, and lesson 14 shows that this
share can be measured and corrected for.

### Try changing

```
Run the noisy Bell pair again with 10000 shots.
```

| Answer | Count |
|---|---|
| `00` | 4866 |
| `01` | 166 |
| `10` | 153 |
| `11` | 4815 |

The wrong answers are 319 of 10000: still about 3%. In lesson 3, more shots
made the result steadier. They do the same here, and what they steady it
towards is the wrong number. Shots cure scatter. They do not cure error. The
two need different remedies, and telling them apart is half of reading a real
result.

> **The maths (optional).** If the machine gives a wrong answer with
> probability p, then N shots estimate p with a scatter of about √(p(1−p)/N).
> At p = 0.032 and N = 10000 that is under 0.002, so the 3% is measured
> precisely. It is still 3%.

---

## Lesson 8: Your first run on a real quantum computer

### The idea

The document does not change. Only the `target` does: it names a real machine,
called a **backend**, in place of a simulator. Three things are new around it.

* **A queue.** The machine is shared, and jobs wait their turn.
* **A cost.** Time on the machine is metered, in seconds.
* **So, an approval.** Your Bot shows you what it will run and what it will
  cost, and runs it only when you say yes.

### Ask your Bot

```
I want to run the Bell pair on a real IBM quantum computer, with 100 shots. List the
machines I can use, least busy first. Then show me the plan for the least busy one that
is ready, with its approval code, and a dry run with IBM's estimated usage. Then stop and
ask me whether to run it.
```

### What comes back

On 2 December 2026 the Bot answered with this:

![The Bot's reply: a table of seven machines with their qubits and jobs waiting, a plan for a 100-shot Bell pair on ibm_fez with its approval code and IBM's estimate of 2 seconds, and a card asking whether to run it now.](images/bot-plan.png)

After a yes, and one click on the platform's approval card, the job ran on
`ibm_fez`:

![The result as the Bot showed it: a bar for 00 with 50 shots, 11 with 47, 01 with 2 and 10 with 1, and its remark that 97 of the 100 shots came out correlated.](images/bot-result.png)

### Reading it

**The list of machines.** Each has a name, a number of qubits and a count of
jobs waiting. The Bot picks one that is ready and has a short queue. Queues
change by the minute, so a careful Bot looks again just before submitting.

**The plan** is the document restated as what will happen: which machine,
which tasks, and that the task marked `QPU` uses the real machine. Read it the
way you read documents in Part 1. It is the thing you are agreeing to.

**The approval code** ties your yes to this plan. It is worked out from the
document, its inputs, the machine and the circuits as they are built. If any
of them changes, the code no longer matches and the run is refused.

**The dry run** sends the job to IBM to be checked and priced, without running
it. It costs nothing, and it does two jobs: it gives the price, here 2
seconds, and it catches circuits that a simulator accepts and the real
machine would refuse.

**The card** that appears after your yes comes from the Bot's platform, not
from the Bot. It is the one step the Bot cannot take for you.

**The result.** Of 100 shots, 97 were `00` or `11`. Here is the same circuit
on all three kinds of target:

| Target | Shots | Wrong answers |
|---|---|---|
| Ideal simulator | 1000 | 0 |
| Simulated device, FakeManilaV2 | 1000 | 32 (3.2%) |
| `ibm_fez`, a real machine, 2 December 2026 | 100 | 3 (3%) |

With only 100 shots the real figure is rough: lesson 3 says to expect a scatter
of a shot or two either way. Four other 100-shot Bell pairs on `ibm_kingston`
the same day had 0, 0, 1 and 2 wrong answers.

### When the queue is long

A job can wait for hours. Nothing has to sit and wait with it. The Bot submits
the job, keeps its ID, and tells you the run is waiting. Later, in the same
conversation or a new one, ask:

```
Collect my waiting quantum run.
```

The Bot asks IBM about the job by its ID and shows the result once it is
there. A job is never submitted twice.

### Try changing

Ask for the plan again on a different machine from the list, and compare the
two. Planning and pricing are free; only saying yes to a run spends anything.

---

## Lesson 9: Bigger is harder

### The idea

Every gate adds a little error, so a longer circuit on more qubits gives a
worse result. This lesson measures that, and then meets the tool for stating
how sure a measured number is.

The circuit is the Bell pair, grown. A **GHZ state** is the same idea on more
qubits: all of them 0 or all of them 1, each as often as the other. It is made
by adding one CX per extra qubit.

### Ask your Bot

```
On FakeManilaV2, make GHZ states on 2, 3, 4 and 5 qubits: an H gate on qubit 0, then a CX
from each qubit to the next. Measure all the qubits, 1000 shots each, in one document.
Tell me, for each size, how many shots gave all zeros or all ones.
```

### What comes back

```yaml
qwl: "0.3"
name: ghz
target:
  simulator: FakeManilaV2
circuits:
  ghz2:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
      - measure_all
  ghz3:
    qubits: 3
    ops:
      - h: 0
      - cx: [0, 1]
      - cx: [1, 2]
      - measure_all
  ghz4:
    qubits: 4
    ops:
      - h: 0
      - cx: [0, 1]
      - cx: [1, 2]
      - cx: [2, 3]
      - measure_all
  ghz5:
    qubits: 5
    ops:
      - h: 0
      - cx: [0, 1]
      - cx: [1, 2]
      - cx: [2, 3]
      - cx: [3, 4]
      - measure_all
tasks:
  grow:
    sample: [ghz2, ghz3, ghz4, ghz5]
    shots: 1000
outputs:
  two: ${tasks.grow.counts[0]}
  three: ${tasks.grow.counts[1]}
  four: ${tasks.grow.counts[2]}
  five: ${tasks.grow.counts[3]}
```

| Qubits | CX gates | All zeros | All ones | Right, of 1000 |
|---|---|---|---|---|
| 2 | 1 | 506 | 462 | 968 |
| 3 | 2 | 444 | 407 | 851 |
| 4 | 3 | 424 | 414 | 838 |
| 5 | 4 | 411 | 382 | 793 |

![The share of shots that gave all zeros or all ones, against the number of qubits. On the ideal simulator it is 100 percent at every size. On the simulated device it falls from 97 percent at two qubits to 79 percent at five.](images/ghz-growth.svg)

### Reading it

On the ideal simulator every row is 1000. On the simulated device the share of
right answers falls with every qubit added, from 97% to 79%. More qubits mean
more gates, more readouts and more time for states to fade, and the errors
compound.

This is the central fact about today's quantum computers, and the reason the
rest of this course cares so much about short circuits, error mitigation and
error correction. It is also improving fast. `FakeManilaV2` copies an older,
small machine. On current IBM machines, in runs on record from 30 November
2026, Bell pairs came out right in 97% and 98.5% of shots, and a GHZ state on
*seven* qubits in 96% and 97%.

### How sure is a measured number?

Counting "all zeros or all ones" checks one question. Lesson 6 showed that
entanglement needs a second. For three qubits the two checks are the Z
agreements of neighbours, and the X question asked of all three at once. Ask
for them as averages:

```
On FakeManilaV2, make a three-qubit GHZ state without measurements and estimate the
expectation values of ZZI, IZZ and XXX, to a precision of 0.02. Show me the values and
their standard errors.
```

```yaml
qwl: "0.3"
name: ghz-check
target:
  simulator: FakeManilaV2
circuits:
  ghz:
    qubits: 3
    ops:
      - h: 0
      - cx: [0, 1]
      - cx: [1, 2]
observables:
  zzi: {paulis: {ZZI: 1.0}}
  izz: {paulis: {IZZ: 1.0}}
  xxx: {paulis: {XXX: 1.0}}
tasks:
  check:
    estimate: ghz
    observables: [zzi, izz, xxx]
    precision: 0.02
outputs:
  values: ${tasks.check.values}
  errors: ${tasks.check.std_errors}
```

| Observable | Perfect | Simulated device | `ibm_kingston`, 2 December 2026 |
|---|---|---|---|
| ⟨ZZI⟩ | 1 | 0.996 ± 0.013 | 1.013 ± 0.014 |
| ⟨IZZ⟩ | 1 | 0.994 ± 0.005 | 0.982 ± 0.010 |
| ⟨XXX⟩ | 1 | 0.960 ± 0.019 | 0.984 ± 0.013 |

(The run on `ibm_kingston` used the same circuit and observables, at a
precision of 0.05.)

In lesson 4 the ideal simulator calculated averages exactly. A machine with
noise cannot. It takes shots, and reports each average with a **standard
error**: the size of the scatter you would see if you ran it again. Read
"0.960 ± 0.019" as "probably between about 0.94 and 0.98".

Two things follow.

* **A value is only as good as its error.** 1.013 ± 0.014 is not a claim that
  the average exceeds 1, which is impossible. It is a claim that the average
  is 1 to within the measurement.
* **`precision` is how you ask for it.** A smaller number means more shots and
  more machine time. Halving the error costs four times the shots, by the same
  rule as lesson 3.

All three values are close to 1 on both targets, so both made the state they
were asked for. These values are higher than the 85% in the table above
suggests they should be, and that is not a mistake. `estimate` quietly
corrects for readout error unless told not to. Lesson 14 opens that up.

### Try changing

```
Estimate the same three observables with a precision of 0.05, then 0.01.
```

The values barely move. The standard errors grow and shrink with the precision
you ask for.

---

## What comes next

[Part 3](course-3-algorithms.md) puts these machines to work: circuits that
measure and then act on the answer, a code that repairs an error, a search
algorithm, Bell's test, and how to get closer to the true answer on a machine
that makes mistakes.
