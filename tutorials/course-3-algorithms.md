# Learning quantum computing with your Bot

## Part 3: Algorithms and accuracy

Parts [1](course-1-foundations.md) and [2](course-2-real-machines.md) built
states and measured them. This part makes circuits do something: act on their
own measurements, repair an error, find an answer, and test a claim about
nature. It ends with the practical question every real run raises: how to get
closer to the right number on a machine that makes mistakes.

10. [Measure, then act](#lesson-10-measure-then-act)
11. [Catching an error](#lesson-11-catching-an-error)
12. [Searching with interference](#lesson-12-searching-with-interference)
13. [Bell's test](#lesson-13-bells-test)
14. [Closer to the truth](#lesson-14-closer-to-the-truth)

Every experiment you are asked to run here uses the ideal simulator or the
simulated device, and spends nothing. Those numbers were produced by running the documents shown,
with seed 7. Where a result from a real machine is on record, the lesson
quotes it with its machine and date.

---

## Lesson 10: Measure, then act

### The idea

Until now a measurement has been the end of a circuit. It does not have to be.
A circuit can measure a qubit part-way through and use the answer to decide
what to do next, all within one shot.

The classic use is **teleportation**: moving a qubit's state onto another
qubit without sending the qubit itself. You cannot do this the obvious way.
Lesson 5 showed that measuring a qubit gives one bit and destroys the rest of
its state, so the state cannot be read out and rebuilt elsewhere. The way that
works uses an entangled pair as a channel:

1. Put a *message* qubit in some state. Here, one that gives 1 in three shots
   out of four.
2. Make a Bell pair. One half stays with the sender, the other goes to the
   receiver.
3. The sender measures the message qubit together with their half of the pair.
   This gives two ordinary bits, each a coin toss.
4. The receiver applies an X gate if the second bit is 1, and a Z gate if the
   first is 1.
5. The receiver's qubit is now in the message's state.

### Ask your Bot

```
Build a teleportation circuit on three qubits and run it 1000 times on the simulator.
Qubit 0 is the message: an RY gate at an angle of 2*pi/3. Qubits 1 and 2 are a Bell pair.
Then a CX from qubit 0 to qubit 1, an H on qubit 0, and measure qubits 0 and 1 into bits
0 and 1. If bit 1 is 1 apply X to qubit 2; if bit 0 is 1 apply Z to qubit 2. Finally
measure qubit 2 into bit 2. Show me the document and the histogram.
```

### What comes back

```yaml
qwl: "0.3"
name: teleport
circuits:
  teleport:
    qubits: 3
    clbits: 3
    ops:
      - ry(2*pi/3): 0
      - h: 1
      - cx: [1, 2]
      - cx: [0, 1]
      - h: 0
      - measure: {0: 0, 1: 1}
      - if: "c[1] == 1"
        then:
          - x: 2
      - if: "c[0] == 1"
        then:
          - z: 2
      - measure: {2: 2}
tasks:
  send:
    sample: teleport
    shots: 1000
outputs:
  answers: ${tasks.send.counts}
```

| Answer | Count | | Answer | Count |
|---|---|---|---|---|
| `000` | 72 | | `100` | 155 |
| `001` | 70 | | `101` | 183 |
| `010` | 65 | | `110` | 207 |
| `011` | 56 | | `111` | 192 |

### Reading it

**The document** has two new things. `measure: {0: 0, 1: 1}` in the middle of
the list measures qubits 0 and 1 into bits 0 and 1 and carries on. And `if`
makes the gates under `then` happen only when a measured bit has the value
named. `c` is the name of the circuit's bits.

**The answers** have three characters, read right to left as always. The two
on the right are the sender's bits. The one on the left is the receiver's
qubit.

**Did the state arrive?** Add up the right-hand column, the answers that start
with `1`: 155 + 183 + 207 + 192 = 737. The receiver's qubit gave 1 in 73.7% of
shots, against the 75% the message was set to. The state arrived.

**The sender's bits are pure chance.** Each of the four pairs turned up about
a quarter of the time (227, 253, 272 and 248 shots). They say nothing about
the message, and yet the receiver needs them.

| Target | Receiver's qubit gave 1 |
|---|---|
| The message as set | 75% |
| Ideal simulator, 1000 shots | 73.7% |
| Simulated device, FakeManilaV2, 1000 shots | 68.0% |
| `ibm_kingston`, 1000 shots, a circuit of the same design | 69.4% |

On the real machine the share was about the same whichever pair of bits the
sender got, between 66% and 72% in each of the four cases. The machine was
acting on its own measurements within a shot, in millionths of a second.

### Try changing

```
Run it again without the two "if" steps.
```

The receiver's qubit now gives 1 in about half the shots (486 of 1000 here): a
coin toss, with no trace of the message. This is why teleportation sends
nothing faster than light. Until the two bits arrive by ordinary means and the
corrections are made, the receiver holds noise.

> **The maths (optional).** An RY gate at 2π/3 gives 1 with probability
> sin²(π/3) = 0.75. The message qubit ends the circuit measured and holding
> nothing of its state: teleportation moves a state, it never copies one. That
> a quantum state cannot be copied is a theorem of its own, called no-cloning.

---

## Lesson 11: Catching an error

### The idea

Lesson 9 showed errors piling up. The long-term answer is **error
correction**: store information so that an error can be found and undone while
the computation carries on.

The ordinary trick for protecting a bit is to keep three copies and take a
vote. For qubits there is a catch: to take a vote you would have to look at
the copies, and lesson 5 showed that looking destroys what a qubit holds.

The way round is to ask a different question. Do not ask the qubits what they
are. Ask whether neighbours *agree*, which is lesson 6's ZZ question. Two such
checks on three qubits locate a single flipped qubit without revealing the
value the three are storing.

### Ask your Bot

```
Build a three-qubit bit-flip code on the simulator, 1000 shots, with registers named data
(3 qubits) and check (2 qubits), and bits named syndrome (2) and final (3).
Encode a 1: X on data[0], then CX from data[0] to data[1] and to data[2].
Add an error: X on data[1].
Check: CX from data[0] and from data[1] onto check[0]; CX from data[1] and from data[2]
onto check[1]. Measure the two check qubits into syndrome.
Correct: if syndrome is 1 apply X to data[0]; if 3, to data[1]; if 2, to data[2].
Measure data into final. Show me the document and both sets of counts.
```

### What comes back

```yaml
qwl: "0.3"
name: repair
circuits:
  code:
    qubits: {data: 3, check: 2}
    clbits: {syndrome: 2, final: 3}
    ops:
      - x: "data[0]"
      - cx: ["data[0]", "data[1]"]
      - cx: ["data[0]", "data[2]"]
      - barrier
      - x: "data[1]"
      - barrier
      - cx: ["data[0]", "check[0]"]
      - cx: ["data[1]", "check[0]"]
      - cx: ["data[1]", "check[1]"]
      - cx: ["data[2]", "check[1]"]
      - measure: {"check[0]": "syndrome[0]", "check[1]": "syndrome[1]"}
      - if: "syndrome == 1"
        then:
          - x: "data[0]"
      - if: "syndrome == 3"
        then:
          - x: "data[1]"
      - if: "syndrome == 2"
        then:
          - x: "data[2]"
      - measure: {data: final}
tasks:
  protect:
    sample: code
    shots: 1000
outputs:
  syndrome: ${tasks.protect.registers.syndrome}
  final: ${tasks.protect.registers.final}
```

| Bits | Result |
|---|---|
| `syndrome` | `11` in all 1000 shots |
| `final` | `111` in all 1000 shots |

### Reading it

**The document** gives names to groups of qubits and bits. `qubits: {data: 3,
check: 2}` makes two **registers**, and a qubit is then written `"data[1]"`.
The `barrier` lines do nothing to the qubits; they mark off the stages. A
condition can compare a whole register with a number: `syndrome == 3` means
both of its bits are 1.

**The four stages:**

1. *Encode.* A 1 becomes `111`.
2. *Error.* The middle qubit is flipped, on purpose: the data is now `101`.
3. *Check.* Each check qubit ends up 1 if the two data qubits it compares
   disagree. `check[0]` compares the first two, `check[1]` the last two.
4. *Correct.* The pattern of the two checks, called the **syndrome**, says
   which qubit to flip back.

**The result.** The syndrome was `11` every time: both checks saw a
disagreement, which only the middle qubit can cause. The correction flipped it
back, and the data came out as `111` in every shot. The error was found and
undone, and at no point did the circuit measure what the data qubits held
until the end.

| Error on | Check 1 | Check 0 | `syndrome` | Fix |
|---|---|---|---|---|
| nothing | agree | agree | `00` | none |
| `data[0]` | agree | differ | `01` | flip `data[0]` |
| `data[1]` | differ | differ | `11` | flip `data[1]` |
| `data[2]` | differ | agree | `10` | flip `data[2]` |

### Try changing

```
Move the error to data[0], then to data[2], then leave it out. Run each.
```

The syndrome reads `01`, then `10`, then `00`, as in the table, and the final
answer is `111` every time.

Now the honest limits. This code survives one flipped qubit. Two flips fool
it: the vote goes the wrong way. It does nothing about the other kind of
error a qubit can suffer, which disturbs the X question instead of the Z one.
Codes that handle both, on real machines, with errors striking during the
checks themselves, need many more qubits per protected qubit. Building them is
the main engineering road to large quantum computers, and this three-qubit
circuit is its first step.

---

## Lesson 12: Searching with interference

### The idea

Suppose one of four boxes holds a prize and you may open them one at a time.
On average you will open two or three before you find it. A quantum computer
can find it with a single look. The method is **Grover's algorithm**, and it
is lesson 1's interference put to work.

It has three moves.

1. **Spread out.** H gates put the qubits into every answer at once, all
   equally likely.
2. **Mark.** One operation flips the sign of the wanted answer's amplitude.
   This changes nothing you could measure: the odds are still equal. It is a
   hidden label.
3. **Reflect.** A second operation turns that hidden difference in sign into a
   difference in size. Paths to the wanted answer reinforce each other; paths
   to the rest cancel.

### Ask your Bot

```
Run Grover's search on two qubits for the answer 11, 1000 shots on the simulator.
H on both qubits; a CZ between them to mark 11; then the reflection: H on both, X on both,
CZ, X on both, H on both. Measure both. Show me the document, the drawing and the
histogram.
```

### What comes back

```yaml
qwl: "0.3"
name: search
circuits:
  grover:
    qubits: 2
    ops:
      - h: [0, 1]
      - cz: [0, 1]
      - h: [0, 1]
      - x: [0, 1]
      - cz: [0, 1]
      - x: [0, 1]
      - h: [0, 1]
      - measure_all
tasks:
  find:
    sample: grover
    shots: 1000
outputs:
  histogram: ${tasks.find.counts}
```

```
        ┌───┐   ┌───┐┌───┐   ┌───┐┌───┐ ░ ┌─┐
   q_0: ┤ H ├─■─┤ H ├┤ X ├─■─┤ X ├┤ H ├─░─┤M├───
        ├───┤ │ ├───┤├───┤ │ ├───┤├───┤ ░ └╥┘┌─┐
   q_1: ┤ H ├─■─┤ H ├┤ X ├─■─┤ X ├┤ H ├─░──╫─┤M├
        └───┘   └───┘└───┘   └───┘└───┘ ░  ║ └╥┘
meas: 2/═══════════════════════════════════╩══╩═
                                           0  1
```

| Answer | Count |
|---|---|
| `11` | 1000 |

### Reading it

**The drawing** shows the three moves from left to right. The first column of
H gates spreads out. The first CZ, drawn as two joined dots, marks: a CZ flips
the sign exactly when both qubits are 1, so it labels `11`. Everything after
it is the reflection.

**The result.** Every shot gave `11`. After the first column, a measurement
would have given each of the four answers a quarter of the time. One round of
mark-and-reflect moved all of that onto the right one.

Notice what the circuit was not told. The reflection is the same whatever
answer is marked. Only the marking step knows the answer, and in a real
problem that step is a calculation that *recognises* a right answer without
knowing in advance what it is.

### More boxes

With three qubits there are eight boxes, and one round is not quite enough.

```
Do the same on three qubits for the answer 111, using CCZ where the two-qubit version used
CZ. Make three circuits: one with one round of mark-and-reflect, one with two rounds, one
with three. 1000 shots each on the simulator. How many shots gave 111 in each?
```

| Rounds | Shots that gave `111`, of 1000 |
|---|---|
| 1 | 762 |
| 2 | 948 |
| 3 | 311 |

![The number of shots, of 1000, that found the marked answer after one, two and three rounds of Grover's search on three qubits: 762, 948 and 311.](images/search-rounds.svg)

Two rounds find it 95 times in 100. A third round makes things *worse*. Each
round turns the state a fixed amount towards the answer, and too many rounds
turn it past. Knowing when to stop is part of the algorithm.

For a list of N items the right number of rounds is about √N, against the N/2
looks an ordinary search needs. For a million items that is about 800 rounds
in place of 500,000 looks. That is the promise. The caution is lesson 9: 800
rounds is a very long circuit, far beyond what today's machines can run
before errors swamp the answer.

### Try changing

```
In the two-qubit search, put an X gate on qubit 0 just before and just after the first CZ.
```

The search now finds `10` in every shot. The two X gates changed which answer
the marking step labels, and nothing else in the circuit had to change.

---

## Lesson 13: Bell's test

### The idea

Lesson 6 ended with a doubt. An entangled pair agrees about Z and about X, and
ordinary gloves cannot. But imagine cleverer gloves: each qubit carrying a
ready answer to *every* question it might be asked, fixed when the pair was
made. Could such gloves copy a Bell pair?

In 1964 John Bell found an experiment that tells the two apart. The trick is
to ask questions in between.

Call the two qubits Alice's and Bob's. Alice asks her qubit Z or X. Bob asks
his one of two questions *halfway between* Z and X: call them "plus" and
"minus". That gives four pairings. For each, score +1 when their answers agree
and −1 when they differ, as in lesson 6, and average. Then add three of the
averages and subtract the fourth:

**S = (Z, plus) + (Z, minus) + (X, plus) − (X, minus)**

Here is why gloves cannot beat 2. If every qubit carries ready answers, then
for one pair Alice's two answers are fixed numbers, each +1 or −1, and so are
Bob's. Bob's two either agree with each other or differ. If they agree, the
last two terms cancel and the first two give +2 or −2. If they differ, the
first two cancel and the last two give +2 or −2. Every pair scores exactly 2
or −2, so no mixture of pairs can average more than 2.

### Ask your Bot

```
Make a Bell pair without measurements. Estimate four observables on the simulator, each
with two terms of weight 0.7071:
  z_with_plus:  ZZ and XZ
  z_with_minus: ZZ and minus XZ
  x_with_plus:  ZX and XX
  x_with_minus: ZX and minus XX
Show me the document and the four values.
```

### What comes back

```yaml
qwl: "0.3"
name: bell-test
circuits:
  bell:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
observables:
  z_with_plus: {paulis: {ZZ: 0.7071067811865476, XZ: 0.7071067811865476}}
  z_with_minus: {paulis: {ZZ: 0.7071067811865476, XZ: -0.7071067811865476}}
  x_with_plus: {paulis: {ZX: 0.7071067811865476, XX: 0.7071067811865476}}
  x_with_minus: {paulis: {ZX: 0.7071067811865476, XX: -0.7071067811865476}}
tasks:
  test:
    estimate: bell
    observables: [z_with_plus, z_with_minus, x_with_plus, x_with_minus]
    precision: 0.02
outputs:
  values: ${tasks.test.values}
```

| Pairing | Ideal simulator | Simulated device | `ibm_kingston`, 2 December 2026 |
|---|---|---|---|
| (Z, plus) | 0.707 | 0.710 | 0.702 ± 0.014 |
| (Z, minus) | 0.707 | 0.704 | 0.708 ± 0.014 |
| (X, plus) | 0.707 | 0.722 | 0.690 ± 0.014 |
| (X, minus) | −0.707 | −0.693 | −0.718 ± 0.014 |
| **S** | **2.828** | **2.830** | **2.817 ± 0.03** |
| The most any ready answers can give | 2 | 2 | 2 |

### Reading it

**The document.** An observable can be a sum of terms, each with a weight.
The letters are read right to left: the right-hand letter is Alice's question,
on qubit 0, and the left-hand one is Bob's, on qubit 1. So `ZZ` and `XZ` with
equal weights means "Alice asks Z; Bob asks the question halfway between Z and
X".

**The result.** Three of the pairings agree 0.707 of the way to perfectly, and
the fourth *dis*agrees by the same amount. S comes to 2.83, well past 2. No
set of ready answers, however cleverly prepared, gives more than 2. So the
qubits were not carrying ready answers.

That is Bell's theorem, and it closes the question lesson 6 left open. The
agreement in an entangled pair is not something the two qubits were each given
in advance. It exists only in the pair.

**On a real machine.** A simulator shows what quantum theory *predicts*.
Whether nature agrees is a matter for experiment, so this document was also
run on `ibm_kingston`, a real quantum computer, on 2 December 2026. IBM's dry
run priced it at 6 seconds. The result is the last column: S = 2.817, give or
take about 0.03. That is far outside anything the limit of 2 could produce by
chance. Two superconducting circuits on a chip gave correlations that no
ready answers can.

Two cautions, in the spirit of lesson 9. The values include `estimate`'s
correction for readout error, which lesson 14 explains. And this is not a
strict test of nature. In a strict one the two qubits are far apart and
their questions are chosen at the last instant, so that no signal could pass
between them; here they sit a fraction of a millimetre apart on one chip.
What this run shows is that a real machine produces the correlations quantum
theory predicts. The strict experiments, on entangled particles far apart,
have found S above 2 again and again since the 1970s, with every known
loophole closed by 2015. The 2022 Nobel Prize in Physics was given for that
work.

### Try changing

```
Run the same four estimates on the pair from lesson 6 that is always 00: two qubits with
no gates at all.
```

You should get 0.707 for the first two, 0 for the others, and S = 1.41: inside
the limit, as ready answers must be.

> **The maths (optional).** The halfway questions are (Z + X)/√2 and
> (Z − X)/√2, and 1/√2 is the 0.7071 in the document. Adding the four pairings
> gives S = √2 × (⟨ZZ⟩ + ⟨XX⟩), which is lesson 6's sum again, scaled. For a
> Bell pair that is 2√2, about 2.83, and no quantum state does better.

---

## Lesson 14: Closer to the truth

### The idea

A real machine gives slightly wrong answers, and lesson 7 showed that more
shots do not fix that. Error correction, lesson 11, is the eventual cure and
needs machines larger than today's. In the meantime there is **error
mitigation**: measure how the machine goes wrong, and correct the *averages*
for it.

Three techniques cover most of it.

* **Readout correction.** Lesson 7 measured how often a 0 is read as a 1. Once
  that is known for each qubit, its effect on an average can be undone.
* **Twirling.** Random extra gates that cancel out on paper are added to each
  run. They turn lopsided errors into even ones, which are easier to correct
  and to predict.
* **Extrapolating to zero noise.** Run the circuit as it is, then again with
  the noise deliberately made two and three times worse, and follow the trend
  back to where the noise would be nothing.

You do not carry these out yourself. You ask for them with `options`.

### Ask your Bot

```
On FakeManilaV2, estimate ZZI, IZZ and XXX for a three-qubit GHZ state twice, to a
precision of 0.02: once with resilience_level 0, and once with resilience_level 1 and
twirling of gates and measurements. Show me the document and both sets of values.
```

### What comes back

```yaml
qwl: "0.3"
name: mitigate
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
  plain:
    estimate: ghz
    observables: [zzi, izz, xxx]
    precision: 0.02
    options:
      resilience_level: 0
  mitigated:
    estimate: ghz
    observables: [zzi, izz, xxx]
    precision: 0.02
    options:
      resilience_level: 1
      twirling: {enable_gates: true, enable_measure: true}
outputs:
  plain: ${tasks.plain.values}
  mitigated: ${tasks.mitigated.values}
  mitigated_errors: ${tasks.mitigated.std_errors}
```

| Observable | True value | No mitigation | Mitigated |
|---|---|---|---|
| ⟨ZZI⟩ | 1 | 0.792 | 0.995 ± 0.015 |
| ⟨IZZ⟩ | 1 | 0.927 | 1.003 ± 0.007 |
| ⟨XXX⟩ | 1 | 0.710 | 0.942 ± 0.019 |

![Three observables of a GHZ state on the simulated device, without and with mitigation. Without it the values are 0.79, 0.93 and 0.71. With it they are 0.99, 1.00 and 0.94, close to the true value of 1.](images/mitigation.svg)

### Reading it

**The document** has two tasks on the same circuit, differing only in their
`options`. These are IBM's own settings, passed through as written.
`resilience_level: 0` switches all correction off. Level 1 corrects for
readout, and is what `estimate` uses when you say nothing, which is why lesson
9's values looked better than its counts.

**The result.** Without mitigation the three averages are 0.79, 0.93 and 0.71
where the truth is 1. With it they are 0.99, 1.00 and 0.94. Most of what the
noise took has been recovered, from the same imperfect machine.

**What it costs, and what it cannot do.**

* It costs machine time. The machine runs extra circuits to learn its own
  errors, and more again for each technique added.
* It corrects averages only. No single shot is repaired; a histogram from
  `sample` is as noisy as before. That is the line between mitigation and the
  error *correction* of lesson 11.
* It is an estimate of an estimate. The ± is part of the answer, and a
  mitigated value can land above 1, like the 1.003 here, without anything
  being wrong.

On a real machine, on record: the same three observables, estimated on
`ibm_kingston` on 2 December 2026 with readout correction, came to 1.013,
0.982 and 0.984, each within its standard error or two of the true value of 1.

### Try changing

```
Run the estimate once more with resilience_level 2.
```

Level 2 adds the extrapolation to zero noise. On the simulated device the
three values came to 1.002, 1.006 and 0.971: the stubborn one, ⟨XXX⟩, moved
from 0.942 to 0.971. It takes noticeably longer to run, which on a real
machine is time you pay for.

---

## What comes next

[Part 4](course-4-solving-problems.md) turns from circuits to problems: letting
a classical computer tune a circuit, loops in which quantum and classical
steps take turns, the energy of a chain of magnets worked out on a real
machine, and what changes when the classical side needs a supercomputer.
