# Learning quantum computing with your Bot

## Part 1: Foundations

This course teaches quantum computing by doing it. In each lesson you ask your
Bot for a small experiment in ordinary words, it builds and runs the circuit,
and you learn to read what comes back. No mathematics is assumed. Where a
formula helps, it sits in a box marked *the maths*, and you can skip every one
of them.

Part 1 runs entirely on a simulator, so it needs no IBM account and spends
nothing. It covers five ideas that everything later is built from:

1. [One qubit, measured](#lesson-1-one-qubit-measured)
2. [Two qubits: separate, then entangled](#lesson-2-two-qubits-separate-then-entangled)
3. [A dial, not a switch](#lesson-3-a-dial-not-a-switch)
4. [From a histogram to one number](#lesson-4-from-a-histogram-to-one-number)
5. [Is it really entangled?](#lesson-5-is-it-really-entangled)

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
always agree. Lesson 5 shows how to tell the difference.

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
Estimate the expectation value of X instead of Z, for the same angles.
```

X is a different question about the same qubit. The values run the other way
round: 0 at the two ends and +1 in the middle, at π/2. A state can give a
certain answer to one question and a coin-toss answer to another. At π/2 the
qubit is sure about X and undecided about Z. No setting of the dial makes it
sure about both, and that is the uncertainty principle, seen in two short
experiments.

> **The maths (optional).** For this circuit ⟨Z⟩ = cos θ and ⟨X⟩ = sin θ, so
> their squares always add up to 1. From counts, ⟨Z⟩ = (zeros − ones) / shots.

---

## Lesson 5: Is it really entangled?

### The idea

Lesson 2 left a question open. A Bell pair always agrees, but so would two
coins glued together, or two machines that copy a hidden coin. How can you
tell an entangled pair from an ordinary correlation?

By asking a second question. For two qubits, the observable **ZZ** scores a
shot +1 when the two answers agree and −1 when they differ. **XX** does the
same after asking each qubit the X question from lesson 4. A pair that copies
a hidden coin agrees about Z and has no reason to agree about X. An entangled
pair agrees about both.

### Ask your Bot

First the Bell pair:

```
Make a Bell pair without measurements, and estimate the expectation values of ZZ and XX
on the simulator. Show me the document and the two values.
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

Then the impostor: two qubits that each copy a third, hidden one.

```
Now use three qubits. Put an H gate on qubit 2, then a CX from qubit 2 to qubit 0 and a CX
from qubit 2 to qubit 1. Estimate ZZ and XX on qubits 0 and 1 only, leaving qubit 2 out.
```

### What comes back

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

```
          ┌───┐
q_0: ─────┤ X ├─────
          └─┬─┘┌───┐
q_1: ───────┼──┤ X ├
     ┌───┐  │  └─┬─┘
q_2: ┤ H ├──■────■──
     └───┘
```

| | ⟨ZZ⟩ | ⟨XX⟩ |
|---|---|---|
| Bell pair | 1 | 1 |
| Two copies of a hidden coin | 1 | 0 |

### Reading it

**The document.** An observable is written with one letter per qubit, and like
the answers it is read right to left: in `IZZ` the two Z's are qubits 0 and 1,
and the `I` says "leave qubit 2 out of the question". Your Bot may print the
ones as `0.9999999999999998`; that is 1.

**The result.** On ZZ the two pairs are indistinguishable. Both always agree,
and a histogram of qubits 0 and 1 would show only `00` and `11` for either.
On XX they part. The Bell pair still agrees every time. The copies agree only
half the time, which averages to 0.

So entanglement is not "always agreeing". It is agreeing in more ways than any
shared hidden value could arrange. Checks of this kind, pushed further, are
how experiments have ruled out hidden-coin explanations of nature, and how you
will check in Part 2 that a real machine made the state you asked for.

There is a twist worth noticing. The three qubits together *are* entangled.
The hidden coin was a qubit too, and looking at only part of an entangled
group is exactly what makes that part look merely classical.

### Try changing

```
Go back to the Bell pair with measurements, add an H gate on each qubit just before
measuring, and run 1000 shots.
```

An H before a measurement is how the X question is asked in practice. You
should still see only `00` and `11`: the pair agrees about X too, and this time
you are seeing it in the counts instead of as a calculated average.

> **The maths (optional).** The Bell state is (|00⟩ + |11⟩)/√2, and it is left
> unchanged when H is applied to both qubits, which is why ⟨XX⟩ = 1. Ignoring
> qubit 2 of the three-qubit state leaves an even *mixture* of `00` and `11`
> with no fixed relation between them: ⟨ZZ⟩ = 1 still, but ⟨XX⟩ = 0.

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
between π/4 (0.146) and 3π/8 (0.309). Exactly: sin²(θ/2) = 0.25 at θ = π/3.
</details>

<details>
<summary>4. A histogram shows 600 zeros and 400 ones. What is ⟨Z⟩?</summary>

(600 − 400) / 1000 = 0.2.
</details>

<details>
<summary>5. Two qubits give only <code>00</code> and <code>11</code>. Are they entangled?</summary>

You cannot tell from that alone. Estimate ⟨XX⟩ as well: close to 1 means an
entangled pair, close to 0 means an ordinary correlation.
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
