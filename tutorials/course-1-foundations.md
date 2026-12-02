# Learning quantum computing with your Bot

## Part 1: Foundations

This course teaches quantum computing by doing it. In each lesson you ask your
Bot for a small experiment in ordinary words, it builds and runs the circuit,
and you learn to read what comes back. No mathematics is assumed. Where a
formula helps, it sits in a box marked *the maths*, and you can skip every one
of them.

Part 1 runs entirely on a simulator, so it needs no IBM account and spends
nothing. It covers six ideas that everything later is built from:

1. [One qubit, measured](#lesson-1-one-qubit-measured)
2. [Two qubits: separate, then entangled](#lesson-2-two-qubits-separate-then-entangled)
3. [A dial, not a switch](#lesson-3-a-dial-not-a-switch)
4. [From a histogram to one number](#lesson-4-from-a-histogram-to-one-number)
5. [Two questions you cannot both settle](#lesson-5-two-questions-you-cannot-both-settle)
6. [Is it really entangled?](#lesson-6-is-it-really-entangled)

**Before you start**, do Part A of the [quick start](quickstart-grok-bot.md),
so that your Bot has QWL.

### How a lesson works

Every lesson has the same parts.

* **The idea**, in plain words.
* **Ask your Bot**: a request to paste. Change the wording if you like; the Bot
  understands ordinary English.
* **What comes back**: the QWL document the Bot wrote, a drawing of the
  circuit, and the result.
* **Reading it**: what the result is telling you.
* **Try changing**: one small change to make yourself, and what to expect.

### About the documents and the numbers

The Bot writes each circuit as a **QWL document**, a few lines of text. You
never have to write one, but it pays to read them: later, when a run costs
something, the document is what you approve. Each lesson shows the document to
expect and points out one new thing in it.

Your Bot may name things differently or lay the document out another way. That
is fine if the result agrees with the lesson. If it does not, paste the
lesson's document and say "run this QWL document on the simulator".

The results printed here are real: each document was run on QWL's ideal
simulator, which has no noise. Measurements are random, so your counts will
differ a little from these every time you run. To get the same counts twice,
ask the Bot to "add a seed"; the numbers here used seed 7.

---

## Lesson 1: One qubit, measured

### The idea

An ordinary bit is 0 or 1. A **qubit** also gives 0 or 1 whenever you look at
it, and looking is called **measuring**. What is new is what a qubit can be
doing before you look.

Every qubit starts as 0. A **gate** is an operation that changes it. The gate
called **H** puts a 0 into an equal **superposition**: a state that is not 0
and not 1, and that gives each answer half of the time when measured.

One measurement tells you almost nothing, because it is a single 0 or 1. So a
circuit is run many times. Each run is a **shot**, and the tally of the answers
is a **histogram**.

### Ask your Bot

```
Put one qubit through an H gate and measure it. Run it 1000 times on the simulator.
Show me the QWL document, a drawing of the circuit, and the histogram.
```

### What comes back

```yaml
qwl: "0.3"
name: coin
circuits:
  coin:
    qubits: 1
    ops:
      - h: 0
      - measure_all
tasks:
  toss:
    sample: coin
    shots: 1000
outputs:
  histogram: ${tasks.toss.counts}
```

```
        ┌───┐ ░ ┌─┐
     q: ┤ H ├─░─┤M├
        └───┘ ░ └╥┘
meas: 1/═════════╩═
                 0
```

| Answer | Count |
|---|---|
| `0` | 514 |
| `1` | 486 |

### Reading it

**The document** has three parts you will see every time. `circuits` says what
to build: one qubit, an H gate on qubit number 0, then a measurement. `tasks`
says what to do with it: `sample` means "run it and count the answers", here
for 1000 shots. `outputs` says which result is the answer you asked for.

**The drawing** reads left to right, like music. The line is the qubit, the
box is the gate, and `M` is the measurement.

**The histogram** is close to half and half, and not exactly. That is how
chance behaves: toss a fair coin 1000 times and you will rarely get exactly
500 heads. More shots give a steadier fraction.

So far this looks like a coin. The next step shows that it is not one.

### Try changing

Ask for two H gates in a row:

```
Do the same with two H gates in a row before the measurement.
```

```yaml
qwl: "0.3"
name: not-a-coin
circuits:
  twice:
    qubits: 1
    ops:
      - h: 0
      - h: 0
      - measure_all
tasks:
  toss:
    sample: twice
    shots: 1000
outputs:
  histogram: ${tasks.toss.counts}
```

| Answer | Count |
|---|---|
| `0` | 1000 |

Every shot gives 0. Toss a coin, then toss it again, and it is still random.
The qubit did something a coin cannot: the second H undid the first. Before it
is measured, a superposition is not a hidden 0 or a hidden 1 waiting to be
found. It is a definite state of its own, and gates act on that state. The two
routes to the answer 1 cancelled each other, which is called **interference**,
and it is the effect quantum algorithms are built from.

> **The maths (optional).** A qubit's state is a pair of numbers called
> amplitudes, one for 0 and one for 1. The chance of each answer is the square
> of its amplitude. H turns (1, 0) into (0.707, 0.707): squares of one half
> each. A second H turns that into (1, 0) again, because the two contributions
> to the amplitude for 1 are +0.5 and −0.5. Amplitudes can be negative;
> probabilities cannot. That is the whole difference from a coin.

---

## Lesson 2: Two qubits: separate, then entangled

### The idea

Two qubits give two-character answers: `00`, `01`, `10` or `11`. If the two
qubits have nothing to do with each other, each behaves as in lesson 1 and all
four answers turn up.

A two-qubit gate makes one qubit's behaviour depend on the other's. The most
used is **CX** (also called CNOT): it flips the second qubit, the *target*, if
the first, the *control*, is 1. Feed it a control that is in superposition and
the result is something with no everyday counterpart: two qubits that are each
random, and that always agree. They are **entangled**.

### Ask your Bot

First, two qubits that are left alone:

```
Put an H gate on each of two qubits and measure both, 1000 shots on the simulator.
Show me the document, the drawing and the histogram.
```

```yaml
qwl: "0.3"
name: two-coins
circuits:
  coins:
    qubits: 2
    ops:
      - h: [0, 1]
      - measure_all
tasks:
  toss:
    sample: coins
    shots: 1000
outputs:
  histogram: ${tasks.toss.counts}
```

| Answer | Count |
|---|---|
| `00` | 260 |
| `01` | 267 |
| `10` | 229 |
| `11` | 244 |

Then the entangled pair:

```
Now make a Bell pair instead: an H gate on qubit 0, then a CX from qubit 0 to qubit 1.
Measure both, 1000 shots on the simulator.
```

### What comes back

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

```
        ┌───┐      ░ ┌─┐
   q_0: ┤ H ├──■───░─┤M├───
        └───┘┌─┴─┐ ░ └╥┘┌─┐
   q_1: ─────┤ X ├─░──╫─┤M├
             └───┘ ░  ║ └╥┘
meas: 2/══════════════╩══╩═
                      0  1
```

| Answer | Count |
|---|---|
| `00` | 489 |
| `11` | 511 |

### Reading it

**The document.** `h: [0, 1]` in the first circuit is one gate applied to a
list of qubits. `cx: [0, 1]` in the second is one gate on two qubits, written
control first, then target.

**The drawing.** The dot is the control and the box marked X on the other line
is the target: "flip this one if that one is 1".

**The answers are read right to left.** In `10`, the right-hand character is
qubit 0 and the left-hand one is qubit 1. This order surprises everyone once.

**The histograms.** The separate qubits give all four answers, about a quarter
each. The Bell pair gives only `00` and `11`. Look at either qubit of the pair
alone and it is as random as a coin: about half 0, half 1. Look at both and
they never disagree.

That is not yet proof of anything strange. Two coins glued together would also
always agree. Lesson 6 shows how to tell the difference.

### Try changing

```
Add an X gate on qubit 1 after the CX and run it again.
```

X is the gate that flips a qubit: 0 becomes 1 and 1 becomes 0. You should now
see only `01` and `10`. The qubits still move together; they have been set to
always *disagree*.

> **The maths (optional).** After the H, the pair is in an equal superposition
> of `00` and `01` read right to left: qubit 0 is undecided, qubit 1 is 0. CX
> flips qubit 1 only in the part where qubit 0 is 1, giving an equal
> superposition of `00` and `11`. This state cannot be written as "a state of
> qubit 0" beside "a state of qubit 1". That impossibility is the definition of
> entanglement.

---

## Lesson 3: A dial, not a switch

### The idea

H gave exactly half and half. Other gates take an angle, and the angle sets
the odds anywhere between always-0 and always-1. The gate **RY** is one of
them: an angle of 0 leaves the qubit at 0, an angle of π (half a turn) takes it
to 1, and angles in between give every mixture.

Running the same circuit at a list of angles is called a **sweep**. It turns a
single experiment into a curve.

### Ask your Bot

```
Put one qubit through an RY gate with an angle theta, and measure it. Sweep theta over
9 evenly spaced values from 0 to pi, 1000 shots at each, on the simulator. Show me the
document and, for each angle, the fraction of shots that gave 1.
```

### What comes back

```yaml
qwl: "0.3"
name: dial
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
      - measure_all
tasks:
  scan:
    sample: turn
    bind:
      theta: {from: 0, to: pi, points: 9}
    shots: 1000
outputs:
  histograms: ${tasks.scan.counts}
```

```
        ┌───────────┐ ░ ┌─┐
     q: ┤ Ry(theta) ├─░─┤M├
        └───────────┘ ░ └╥┘
meas: 1/═════════════════╩═
                         0
```

| Angle | Shots that gave 1 | Fraction | Theory |
|---|---|---|---|
| 0 | 0 | 0.000 | 0.000 |
| π/8 | 26 | 0.026 | 0.038 |
| π/4 | 120 | 0.120 | 0.146 |
| 3π/8 | 291 | 0.291 | 0.309 |
| π/2 | 481 | 0.481 | 0.500 |
| 5π/8 | 699 | 0.699 | 0.691 |
| 3π/4 | 843 | 0.843 | 0.854 |
| 7π/8 | 954 | 0.954 | 0.962 |
| π | 1000 | 1.000 | 1.000 |

![The fraction of shots that gave 1, against the angle of the RY gate. Nine measured points follow a smooth S-shaped theory curve from 0 at angle 0 to 1 at angle pi.](images/dial.svg)

### Reading it

**The document** has two new things. `parameters: [theta]` declares that the
circuit has a free value, and `ry(theta)` uses it. The circuit is a recipe with
a blank in it. `bind` then fills the blank: `{from: 0, to: pi, points: 9}` asks
for nine values, both ends included. One document, nine experiments.

**The result** is a list of nine histograms, one per angle. The fraction of 1s
climbs smoothly from none to all, slowly at the ends and fastest in the middle.
It follows the theory column closely but not exactly, and the gap is chance
again: each row is 1000 shots.

A classical switch is on or off. A qubit's gates are dials, and this is the
reason circuits can be tuned, which Part 4 uses to search for the best setting
automatically.

### Try changing

```
Run the same sweep with 100 shots at each angle, then with 10000.
```

The curve keeps its shape. With 100 shots the fractions scatter visibly around
the theory; with 10000 they hug it. Four times the shots halves the scatter,
which is why precision on a real machine costs time.

> **The maths (optional).** RY by an angle θ gives the answer 1 with
> probability sin²(θ/2). At θ = π/2 that is one half, which is why RY(π/2)
> behaves like H in this experiment. The scatter of a measured fraction around
> its true value p is about √(p(1−p)/shots).

---

## Lesson 4: From a histogram to one number

### The idea

A histogram is a full record, but a question often wants one number. A common
one is "how much more often 0 than 1?". Score each 0 as +1 and each 1 as −1 and
take the average over the shots. The result runs from +1 (always 0) through 0
(half and half) to −1 (always 1).

That average is called the **expectation value** of **Z**, written ⟨Z⟩. Z is an
**observable**: a question you put to a qubit that has a numerical answer. In
QWL, counting answers is the verb `sample`; asking for an average directly is
the verb `estimate`.

### Ask your Bot

```
Use the same RY circuit, without the measurement. Estimate the expectation value of Z
for the same 9 angles from 0 to pi, on the simulator. Show me the document and the values.
```

### What comes back

```yaml
qwl: "0.3"
name: average
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
tasks:
  scan:
    estimate: turn
    observables: [z]
    bind:
      theta: {from: 0, to: pi, points: 9}
outputs:
  z: ${tasks.scan.values.z}
```

| Angle | ⟨Z⟩ from `estimate` | ⟨Z⟩ from lesson 3's counts |
|---|---|---|
| 0 | 1.000 | 1.000 |
| π/8 | 0.924 | 0.948 |
| π/4 | 0.707 | 0.760 |
| 3π/8 | 0.383 | 0.418 |
| π/2 | 0.000 | 0.038 |
| 5π/8 | −0.383 | −0.398 |
| 3π/4 | −0.707 | −0.686 |
| 7π/8 | −0.924 | −0.908 |
| π | −1.000 | −1.000 |

### Reading it

**The document** has a new section, `observables`, which names the question:
`z` is the observable Z on the one qubit. The task's verb is now `estimate`,
and the circuit has lost its measurement: with `estimate` you say *what* to
ask, and how to measure it is worked out for you.

**The middle column is exact.** The ideal simulator calculates the average
directly, with no shots and so no chance in it. Your Bot may show long decimals
such as `0.9238795325112867`, or `2.2e-16` where the table says 0; the second
is zero, to the last digit a computer keeps. A real quantum computer cannot do
this. It has to take shots, and its estimates come with a **standard error**
that says how far off they are likely to be. Part 2 meets that.

**The last column** is the same average, worked out by hand from lesson 3. At
π/4 there were 880 zeros and 120 ones, so (880 − 120) / 1000 = 0.760. It
scatters around the exact value, as a finite number of shots must.

### Try changing

```
Estimate the expectation value of Z for the same circuit at an angle of pi/3.
```

You should get 0.5. A third of the way round, the qubit gives 0 in three
quarters of the shots and 1 in a quarter, and 0.75 − 0.25 is one half. You can
now go both ways: from a histogram to an average, and from an average back to
the odds.

> **The maths (optional).** For this circuit ⟨Z⟩ = cos θ. From counts,
> ⟨Z⟩ = (zeros − ones) / shots. Going back, the fraction of zeros is
> (1 + ⟨Z⟩) / 2.

---

## Lesson 5: Two questions you cannot both settle

### The idea

Every measurement so far has put the same question to a qubit: "are you 0 or
1?" That question is Z. It is not the only one a qubit can be asked.

Another is called **X**. Like Z it has two possible answers, and like Z its
average runs from +1 to −1. You have already met the state that is certain
about it. In lesson 1 an H gate turned a definite 0 into the half-and-half
state. That state gives a coin toss to the Z question, and it gives the same
answer every time to the X question. A definite 0 is the other way round: sure
about Z, a coin toss about X.

So here are two questions, and two states that are each sure of one and
clueless about the other. Is there a state that is sure of both? The dial from
lesson 3 passes through every state between the two, so we can look.

### Ask your Bot

```
Use the RY circuit without a measurement. Estimate the expectation values of both Z and X
for 9 angles from 0 to pi, on the simulator. Show me the document and both lists.
```

### What comes back

```yaml
qwl: "0.3"
name: two-questions
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
  x: {paulis: {X: 1.0}}
tasks:
  scan:
    estimate: turn
    observables: [z, x]
    bind:
      theta: {from: 0, to: pi, points: 9}
outputs:
  z: ${tasks.scan.values.z}
  x: ${tasks.scan.values.x}
```

| Angle | ⟨Z⟩ | ⟨X⟩ | ⟨Z⟩² + ⟨X⟩² |
|---|---|---|---|
| 0 | 1.000 | 0.000 | 1 |
| π/8 | 0.924 | 0.383 | 1 |
| π/4 | 0.707 | 0.707 | 1 |
| 3π/8 | 0.383 | 0.924 | 1 |
| π/2 | 0.000 | 1.000 | 1 |
| 5π/8 | −0.383 | 0.924 | 1 |
| 3π/4 | −0.707 | 0.707 | 1 |
| 7π/8 | −0.924 | 0.383 | 1 |
| π | −1.000 | 0.000 | 1 |

![Two charts. Left: the average answers to Z and to X against the angle; Z falls from 1 to minus 1 while X rises from 0 to 1 at a quarter turn and falls back to 0. Right: the same nine states plotted with X across and Z up; they lie on a circle of radius 1.](images/two-questions.svg)

### Reading it

**The document** asks two questions of the same circuit in one task:
`observables: [z, x]`. The result has a list for each.

**The table.** At angle 0 the qubit is sure about Z and has nothing to say
about X. At π/2 it is the reverse. In between it is partly sure of each: at
π/4 both averages are 0.707, which means either question would get its likelier
answer about 85 times in 100. At no angle are both averages 1.

**The last column** says why. Square the two averages and add them, and the
total is always 1. Certainty is a fixed budget, and the dial only moves it
from one question to the other. The right-hand chart shows the same thing as a
picture: the nine states sit on a circle, and no point of a circle is at the
top and at the far right at once.

This is the **uncertainty principle**, and it is worth being exact about what
it does and does not say.

* **It is not about clumsy instruments.** These numbers come from a perfect
  simulator. Nothing was disturbed, blurred or misread. The limit is in the
  states themselves: there is no state of a qubit that answers both questions
  with certainty, so no instrument could find one.
* **It is not about hidden answers.** It is tempting to think the qubit
  "really" has an answer to both and we just cannot see them together. Lesson
  1 already spoke against that: a state that gives a coin toss to Z is not
  secretly 0 or secretly 1, or two H gates could not bring it back to 0 every
  time.
* **It is about pairs of questions.** Z and X are such a pair. In 1927 Werner
  Heisenberg found the first: where a particle is and how fast it is moving.
  The qubit version is the same law in its smallest form, with two answers
  instead of a continuous range.

It matters in practice, too. A circuit has to choose which question to ask at
the end, and a good part of designing an algorithm is arranging for the answer
you want to be the one the final question can read. And the fact that looking
changes things, which the next experiment shows, is what lets two parties
detect an eavesdropper on a quantum link.

### Seeing it in counts

The averages above were calculated. Here is the same fact as measurements.
Asking the X question in practice takes one extra gate: an H just before the
measurement.

```
Set one qubit with an RY gate at an angle of pi/2. Sample it 1000 times as it is. Then
sample it 1000 times with an H gate added just before the measurement. One document, on
the simulator.
```

```yaml
qwl: "0.3"
name: ask-twice
circuits:
  ask_z:
    qubits: 1
    ops:
      - ry(pi/2): 0
      - measure_all
  ask_x:
    qubits: 1
    ops:
      - ry(pi/2): 0
      - h: 0
      - measure_all
tasks:
  ask:
    sample: [ask_z, ask_x]
    shots: 1000
outputs:
  z_answers: ${tasks.ask.counts[0]}
  x_answers: ${tasks.ask.counts[1]}
```

| Question | `0` | `1` |
|---|---|---|
| Z (measure as it is) | 514 | 486 |
| X (an H, then measure) | 1000 | 0 |

One state, prepared the same way two thousand times. Asked Z, it tosses a
coin. Asked X, it gives the same answer every time. The document shows a new
thing as well: a task can sample a list of circuits, and then its result is a
list, read with `counts[0]` and `counts[1]`.

### Try changing

Ask both questions of the *same* qubit, one after the other:

```
Set one qubit with RY at pi/2. Measure it into bit 0. Then apply an H gate and measure it
again into bit 1. 1000 shots on the simulator.
```

```yaml
qwl: "0.3"
name: disturbed
circuits:
  both:
    qubits: 1
    clbits: 2
    ops:
      - ry(pi/2): 0
      - measure: {0: 0}
      - h: 0
      - measure: {0: 1}
tasks:
  ask:
    sample: both
    shots: 1000
outputs:
  answers: ${tasks.ask.counts}
```

```
     ┌─────────┐┌─┐┌───┐┌─┐
  q: ┤ Ry(π/2) ├┤M├┤ H ├┤M├
     └─────────┘└╥┘└───┘└╥┘
c: 2/════════════╩═══════╩═
                 0       1
```

| Answer | Count |
|---|---|
| `00` | 227 |
| `01` | 253 |
| `10` | 272 |
| `11` | 248 |

Read each answer right to left: the right-hand character is the first
measurement, the Z question, and the left-hand one is the second, the X
question. A moment ago this state answered X with `0` every time. Now the X
answer is `0` in about half the shots and `1` in the other half.

Asking Z first is what changed it. The measurement made the qubit give a
definite 0 or 1, and a qubit that is definitely 0 or 1 is, by the table above,
clueless about X. Measuring is not a passive look. It leaves the qubit in a
state that fits the answer it gave, and the certainty about the other question
is gone.

> **The maths (optional).** For this circuit ⟨Z⟩ = cos θ and ⟨X⟩ = sin θ, and
> cos² + sin² = 1. A qubit has a third question of the same kind, Y, and in
> general ⟨X⟩² + ⟨Y⟩² + ⟨Z⟩² can be at most 1. The RY dial keeps ⟨Y⟩ at 0, so
> here the other two share the whole budget.

---

## Lesson 6: Is it really entangled?

### The idea

Lesson 2 left a question open. A Bell pair always gives `00` or `11`. But so
would a much duller pair: one that was simply made as `00` on some runs and as
`11` on others. Think of a pair of gloves posted in two boxes. Open one box,
find the left glove, and you know the other holds the right. Nothing strange
has happened; each box had its glove all along.

Is a Bell pair just gloves? Lesson 5 gives a way to find out. A qubit that is
definitely 0, or definitely 1, is clueless about the X question. So in the
glove pair, each qubit asked X would toss its own coin, and the two coins
would have no reason to agree. If a Bell pair still agrees when both qubits
are asked X, its qubits cannot each have been carrying a definite 0 or 1.

### Ask your Bot

First build the dull pair, to see that the first question cannot tell it from
a Bell pair:

```
Make two circuits on two qubits: one that just measures both qubits, and one that puts an
X gate on each qubit and then measures both. Sample each 500 times on the simulator.
```

```yaml
qwl: "0.3"
name: impostor
circuits:
  zeros:
    qubits: 2
    ops:
      - measure_all
  ones:
    qubits: 2
    ops:
      - x: [0, 1]
      - measure_all
tasks:
  look:
    sample: [zeros, ones]
    shots: 500
outputs:
  zeros: ${tasks.look.counts[0]}
  ones: ${tasks.look.counts[1]}
```

The first gives `00` in all 500 shots and the second `11` in all 500. Pool
them and you have 1000 shots, half `00` and half `11`. The Bell pair in lesson
2 gave 489 and 511. On this question the two cannot be told apart.

Now ask the second question of all three:

```
Three circuits on two qubits, each ending with an H gate on both qubits and then a
measurement of both: a Bell pair; a pair left as 00; and a pair set to 11 with X gates.
Sample each 1000 times on the simulator.
```

### What comes back

```yaml
qwl: "0.3"
name: second-question
circuits:
  bell:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
      - h: [0, 1]
      - measure_all
  zeros:
    qubits: 2
    ops:
      - h: [0, 1]
      - measure_all
  ones:
    qubits: 2
    ops:
      - x: [0, 1]
      - h: [0, 1]
      - measure_all
tasks:
  ask_x:
    sample: [bell, zeros, ones]
    shots: 1000
outputs:
  bell: ${tasks.ask_x.counts[0]}
  zeros: ${tasks.ask_x.counts[1]}
  ones: ${tasks.ask_x.counts[2]}
```

```
        ┌───┐     ┌───┐ ░ ┌─┐
   q_0: ┤ H ├──■──┤ H ├─░─┤M├───
        └───┘┌─┴─┐├───┤ ░ └╥┘┌─┐
   q_1: ─────┤ X ├┤ H ├─░──╫─┤M├
             └───┘└───┘ ░  ║ └╥┘
meas: 2/═══════════════════╩══╩═
                           0  1
```

| Asked X | `00` | `01` | `10` | `11` |
|---|---|---|---|---|
| Bell pair | 489 | 0 | 0 | 511 |
| A pair that is always `00` | 258 | 240 | 254 | 248 |
| A pair that is always `11` | 258 | 264 | 264 | 214 |

![Three bar charts of the answers after an H gate on each qubit. The Bell pair gives only 00 and 11. The pair that is always 00 and the pair that is always 11 each give all four answers about equally.](images/second-question.svg)

### Reading it

**The drawing** is the Bell circuit from lesson 2 with one H added on each
line before the measurement: the X question, asked of both qubits.

**The result.** The Bell pair still gives only `00` and `11`. Its two qubits
agree about X as firmly as they agreed about Z. The glove pairs give all four
answers about equally, whichever of the two they were. Their qubits were each
definitely 0 or definitely 1, so each tossed its own coin, exactly as lesson 5
said it must.

**As numbers.** Score a shot +1 when the two answers agree and −1 when they
differ, and average: the same idea as lesson 4, for a pair. The Z version of
this score is called ⟨ZZ⟩ and the X version ⟨XX⟩.

| | ⟨ZZ⟩: agree when asked Z | ⟨XX⟩: agree when asked X | Sum |
|---|---|---|---|
| Bell pair | 1 | 1 | 2 |
| A pair that is always `00` | 1 | 0.012 | about 1 |
| A pair that is always `11` | 1 | −0.056 | about 1 |

The small numbers in the second column are the scatter of 1000 shots around
zero: for the always-`00` pair, (258 + 248 − 240 − 254) / 1000.

Here is the rule this lesson has been building to. Two qubits that each have a
state of their own can never score more than 1 in total, however their states
were chosen, and even if a shared coin chose them. It is lesson 5's budget
again: a qubit sure about Z has nothing left for X. The Bell pair scores 2. So
its qubits do not each have a state of their own. The pair has a state; the
parts do not. That is what **entangled** means, and this pair of measurements
is how you will check, in Part 2, that a real machine made the state you asked
for.

### Try changing

```
Make a Bell pair without measurements and estimate the expectation values of ZZ and XX
on the simulator.
```

```yaml
qwl: "0.3"
name: agree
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

Both come back as 1, exactly, with no shots and no H gates to add: `estimate`
works out how to ask. Your Bot may print them as `0.9999999999999998`; that is
1 to the last digit a computer keeps. An observable on two qubits is written
with one letter per qubit.

### Going further

Two questions this lesson raises, for when you want them.

<details>
<summary>Where does a glove pair come from in the first place?</summary>

From a third qubit that nobody looks at. Put an H on a spare qubit and copy it
onto each of the other two with CX gates, then ask about those two only:

```yaml
qwl: "0.3"
name: hidden-coin
circuits:
  copies:
    qubits: 3
    ops:
      - h: 2
      - cx: [2, 0]
      - cx: [2, 1]
observables:
  zz: {paulis: {IZZ: 1.0}}
  xx: {paulis: {IXX: 1.0}}
tasks:
  correlations:
    estimate: copies
    observables: [zz, xx]
outputs:
  zz: ${tasks.correlations.values.zz}
  xx: ${tasks.correlations.values.xx}
```

The result is ⟨ZZ⟩ = 1 and ⟨XX⟩ = 0: a glove pair. In `IZZ` the letters are
read right to left like the answers, and `I` means "leave this qubit out of
the question". The twist is that the three qubits together *are* entangled.
Looking at only part of an entangled group is exactly what makes that part
look like ordinary gloves.
</details>

<details>
<summary>Could nature be using gloves of a cleverer kind?</summary>

This lesson showed that the Bell pair is not two qubits with states of their
own. It leaned on lesson 5 to do so: it took for granted that a qubit cannot
carry a ready answer to both Z and X. Someone who doubts that could imagine
gloves that carry a ready answer to *every* question, and such gloves could
agree about Z and about X.

In 1964 John Bell showed that even those cannot copy an entangled pair once
the two qubits are asked questions in between Z and X. The agreement an
entangled pair shows there is stronger than any set of ready answers allows.
Experiments have confirmed it many times, and the 2022 Nobel Prize in Physics
was given for that work. A later part of this course is planned to run the test.
</details>

> **The maths (optional).** The Bell state is (|00⟩ + |11⟩)/√2. It is left
> unchanged when H is applied to both qubits, which is why ⟨XX⟩ = 1. For any
> two qubits that are not entangled, ⟨ZZ⟩ + ⟨XX⟩ is at most 1; a pair that
> beats 1 is entangled. A test of this kind is called an entanglement witness.

---

## Check yourself

Try each before opening the answer.

<details>
<summary>1. A circuit gives <code>0</code> in about 850 of 1000 shots. Is the qubit "mostly 0"?</summary>

It is in a state that gives 0 with a probability of about 0.85. Before it is
measured it is not secretly 0 in most runs and 1 in the rest: lesson 1 showed
that a gate applied before measuring acts on the whole state.
</details>

<details>
<summary>2. In the answer <code>011</code>, what did qubit 0 give?</summary>

1. Answers are read right to left, so qubit 0 is the last character. Qubit 2
gave 0.
</details>

<details>
<summary>3. You want a qubit that gives 1 in a quarter of the shots. Roughly what RY angle?</summary>

About π/3, a third of the way round. From the lesson 3 table, a quarter falls
between π/4 (0.146) and 3π/8 (0.309). Exactly: sin²(θ/2) = 0.25 at θ = π/3,
the angle where lesson 4 found ⟨Z⟩ = 0.5.
</details>

<details>
<summary>4. A histogram shows 600 zeros and 400 ones. What is ⟨Z⟩?</summary>

(600 − 400) / 1000 = 0.2.
</details>

<details>
<summary>5. A qubit gives <code>0</code> in every shot. What will it give if you add an H gate before the measurement?</summary>

A coin toss: about half 0 and half 1. Adding the H asks the X question, and a
qubit that is certain about Z has no certainty left for X.
</details>

<details>
<summary>6. Two qubits give only <code>00</code> and <code>11</code>. Are they entangled?</summary>

You cannot tell from that alone; a glove pair does the same. Ask the X
question too, with an H on each qubit before measuring. If they still agree
every time they are entangled; if all four answers turn up, they are not.
</details>

## What comes next

Part 1 used a perfect simulator. The remaining parts are planned and not yet
written:

* **Part 2, real machines.** Noise on a simulated device, your first run on an
  IBM quantum computer (the plan, the price, the approval, the result), and
  how quality falls as entangled states grow.
* **Part 3, algorithms and accuracy.** Measuring in the middle of a circuit and
  acting on the answer, a search algorithm, and error mitigation.
* **Part 4, solving problems.** Tuning a circuit automatically, loops between
  quantum and classical code, the energy of a chain of magnets from 3 sites to
  16, and what changes when the classical side needs a supercomputer.

Until then, [TUTORIAL.md](../TUTORIAL.md) covers the same ground from the
language's side, and Part B of the [quick start](quickstart-grok-bot.md) takes
you to a real machine.
