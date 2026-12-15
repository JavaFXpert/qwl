# Courses for the companion

A course is a folder that the QWL companion takes a student through, one step at a time, in a Claude Code
session. [design/course-companion.md](../design/course-companion.md) has the design and its reasons. This
page describes a course's folder and the format of its script.

**Where the companion stands (QWL 0.3.11): experimental.** All six lessons of Part 1 are written and the
tools teach them, and the owner's lessons with it in December 2026 did not go well. Three things are
known. Claude, which speaks the lesson, has summed up or left out parts of it (a verdict, a paragraph, a
drawing); the tools now give each reply as a list of parts in order, and whether that holds has not been
seen in a session. Lessons 5 and 6 were rewritten after those lessons and have not been taken by a
student since. And a conversation scrolls, so what a step leans on has to be shown again each time. A
different way of presenting a lesson, as a page beside the conversation, is being considered; the
[design](../design/course-companion.md) has the findings.

**What is built today:** the format, the check of a course (`qwl course check`), the two tools that take a
student through a course one step at a time and keep their place, `qwl_course` and `qwl_course_step`
([AGENTS-SETUP.md](../AGENTS-SETUP.md#the-tools)), the rules for teaching that go with them, and the line
of [INSTALL.md](../INSTALL.md)'s setup script that fetches Part 1 into a session.

**The format is format 2**, which is format 1 with more in it: a rule for a run whose result is a number or
a sweep, several rules for one step, hints a student can ask for, and an earlier run shown beside a new
one. The check of a course reads all of it, and the two tools teach with all of it.

**To write a course**, read [writing-a-course.md](writing-a-course.md): what to put in each kind of step, and
the rules that playing Part 1's lessons with a student taught.

## Taking a course

In a Claude Code session set up by INSTALL.md, say `Start the Foundations course`. Claude takes you through
it one step at a time. In a later session, say where you are: `Continue the Foundations course from
lesson 2`.

**Where a session finds courses, and keeps a student's place.** The tools look in the folders `QWL_COURSES`
names, or else in `courses/` where the QWL server runs and in `~/.qwl/courses`, which is where the setup
script puts Part 1. It fetches the course from this repository's main branch, apart from the QWL version
the session installs, so a lesson can be corrected without a release of QWL.

**A student's place** is kept step by step for as long as the session lasts, on the session's machine, under
QWL's own folder (`course-records/`; `QWL_COURSE_RECORDS` names another folder). It is not in the student's
repository: it changes at every step, and a file there would leave a change to commit after every step. In
another session a student comes back by lesson, in plain words: "Continue the Foundations course from
lesson 2" begins lesson 2. The same words go back to a lesson or take one again. What does not carry
over between sessions is the place inside a lesson, and the slips a student has met.

**How Claude knows what to do.** Each answer of the two tools says what to do at that step. The rules that
hold for every step are one file, `src/qwl/data/teaching.md`, which the tools give with a course's first
step and whenever a student comes back. QWL's rules for working with the person say to use the tools when
a person asks for a course. Nothing else is installed for a course.

| Course | Folder | Lessons |
|---|---|---|
| Part 1: Foundations | [foundations/](foundations/course.yaml) | All six: one qubit; two qubits; a dial; from a histogram to one number; a second question to ask a qubit; is it really entangled? |

The reading version of the same lessons is [tutorials/](../tutorials/README.md). The companion's words are
written for it. The two share the workloads that the reading course prints, and a test holds them to that;
where the reading course puts two or three circuits in one document, the companion has a step for each.

## A course's folder

```
foundations/
  course.yaml            the script
  workloads/             one QWL document for each circuit the script names: coin.qwl.yaml, bell.qwl.yaml, ...
```

A workload is a complete QWL document, with its task. It names no machine: Part 1 runs on simulators. The
student is responsible for the circuit, measurement included; the task, with its number of shots, is the
lesson's.

A workload is not only circuits. It can have classical steps (`compute`, `launch`) and circuits that Python
builds, as the later lessons of the reading course do. Code a workload names lives in the course's folder,
beside its workloads: a course is fetched on its own, so it cannot point at files of this repository. Part 1's
workloads name no code. What the format does for a workload with code stops at checking it; see "What format 1
does not cover yet" in the design.

## Checking a course

```
qwl course check courses/foundations
```

It contacts nobody and leaves nothing behind. It checks that:

* the script is well formed, and every workload it names is there and validates;
* an experiment that starts from another circuit does not build the same circuit;
* each experiment's run, on the ideal simulator, shows what the script says it shows, which is what makes
  the expected prediction the right one;
* an experiment's `beside` names an experiment that comes before it;
* each clickable check's answer is one of its choices;
* each challenge's solution passes, and the circuit the challenge starts from does not.

It notes a workload that no step names, and a rule about a share of the shots whose window chance alone can
miss ("What a run shows", below). It also notes two things in a script's words that a student trips on:
a step whose words name another lesson while the step shows nothing of it, and more than 130 words said
before one step. `--json` gives the result as data. `qwl course schema` prints the
script's JSON Schema, which is also in [schema/companion-2.schema.json](../schema/companion-2.schema.json).

**A course with code is checked only when told to.** Checking a course runs its workloads, so a workload that
names code or a program to run (`compute`, `launch`, or anything under `python`) would run that code on your
machine. The check reads the workloads first, and where one names code it runs nothing and says so. Read the
code, then check with `--allow-code`. A workload that calls a service at IBM (`invoke`) is refused either way:
a course runs on this machine only.

## The script

`course.yaml` is one YAML document.

| Key | Meaning |
|---|---|
| `companion` | The format the script is written in: `"2"`. A QWL given a newer format than it reads says so and stops. A script written in format 1 is one of format 2 once this line says `"2"`; format 1 itself is no longer read. |
| `course` | The course's name, in lowercase letters, digits, `-` and `_`. |
| `title` | Its title, as the student sees it. |
| `needs` | What it runs on. Format 2: `simulator`. |
| `lessons` | The lessons, in order. |

A lesson:

| Key | Meaning |
|---|---|
| `id`, `title` | Its name and its title. |
| `after` | The lesson that comes before it. |
| `goal` | What the student can do when the lesson is done. |
| `new_words` | The words the lesson introduces. |
| `steps` | Its steps, in order. Each is one of the four kinds below. |
| `asides` | Material to draw on when a student's question calls for it, each under a name. Not steps. |

### `tell`

```yaml
- tell: |
    **X** is the gate that flips a qubit: 0 becomes 1 and 1 becomes 0.
```

An idea, in the words the student is shown (Markdown). Done when it has been shown. Write it so that it
does not answer a prediction that follows.

### `experiment`

```yaml
- experiment: bell
  request: An entangled pair, made by putting the control into superposition and then using a CX.
  wording: own
  reading:
    - "`cx: [0, 1]` is one gate on two qubits, written control first, then target."
  predict: The circuit will be run 1000 times. Which answers will appear now?
  choices: [all four about equally, only 00 and 11, only 01 and 10]
  outcome: only 00 and 11
  shows: {outcomes: ["00", "11"], each_at_least: 0.4}
  notice:
    - Only `00` and `11` appear. The two qubits never disagree.
```

The student asks for a circuit; the companion builds only what was asked and shows it; the student
predicts; it is run; the companion says what to notice. Done when the circuit built is the lesson's, and it
has been run.

| Key | Meaning |
|---|---|
| `experiment` | The workload the experiment builds: `workloads/NAME.qwl.yaml`. |
| `request` | The goal the student is told, in concepts. Leave out what the student should think of: neither request of lesson 2 mentions measuring. |
| `wording` | `own`: the student words the request. `given`: they send `send` as written, which suits the first experiment of a course. |
| `send` | With `wording: given`, the request to send. |
| `from` | The workload the experiment starts from: the request is then a change to that circuit, and everything else in it is kept. The companion shows that circuit again with the step, as its drawing and its document. Without `from` the circuit is new and the request has to say everything. |
| `reading` | Said when the document and the drawing are shown, before the run. |
| `predict`, `choices` | The question asked before the run, and two to four answers to choose from. Any answer moves on. |
| `outcome` | The choice the simulator gives. |
| `shows` | What the run shows, which makes `outcome` the right choice (below). The check of a course runs the workload and holds the script to this. |
| `notice` | Said after the run. |
| `hints` | Smaller steps for a student who asks for a hint (below). |
| `recall` | The circuits and results this step leans on, shown with it (below). |
| `beside` | An earlier experiment whose run is given again with this one's, so that the two can be compared: lesson 4's exact averages beside the averages worked out from lesson 3's counts. |

### `check`

```yaml
- check: In the answer 01, which qubit gave the 1?
  choices: [qubit 0, qubit 1]
  answer: qubit 0

- check: Is each qubit of the pair, taken on its own, still random? How do the counts show it?
  passes_when: Says yes, and points to one qubit giving 0 in about half of the shots and 1 in the other half.
```

A question with a right answer, of one of two kinds. With `choices` and `answer` it is a clickable
question, and no judgement is needed. With `passes_when` the student types an answer, and Claude judges it
against the rule, which says what a passing answer has to contain. How strict the check is depends on how
the rule is written. Done when the answer is right. A check can carry `hints` and `recall` (below). After a wrong
click the companion does not show the same choices again at once: it asks a smaller question, for the
student to answer in their own words.

### `challenge`

```yaml
- challenge: Change the circuit so that the two qubits always disagree, with each of them still random on its own.
  from: bell
  passes_when: {outcomes: ["01", "10"], each_at_least: 0.4}
  solution: bell-disagree
```

A result to reach. The student works out what to ask for, and any circuit whose run passes will do. Done
when a run passes. Where the rule is about a number, the student is told what passes with the goal ("55% to
65%"), and each try is answered with the number the run gave beside it. A rule about counts is not told.

| Key | Meaning |
|---|---|
| `challenge` | The result to reach, as the student is told it. Say all of it: "always disagree" alone is met by a circuit with no superposition in it. |
| `from` | The workload whose circuit the student starts from. The companion shows it again with the challenge. |
| `passes_when` | What a run has to show (below). |
| `solution` | A workload that passes, for the check of a course. |
| `hints` | Smaller steps for a student who asks for a hint (below). |
| `recall` | The circuits and results this step leans on, shown with it (below). |

What a student needs to know and cannot work out, such as a gate they have not met, goes in a `tell`
before the challenge.

### What a run shows

`shows` and `passes_when` (of a challenge) say what a run shows. There are two rules, one for counts and
one for a number.

**Counts.**

| Key | Meaning |
|---|---|
| `outcomes` | The outcomes that appear: these and no others. |
| `each_at_least` | The share of the shots each of them has at least, such as `0.4`. |
| `of` | The output that holds the counts, where the workload has several. |

So `{outcomes: ["0"]}` is "0 every time", and `{outcomes: ["0", "1"], each_at_least: 0.4}` is "about half
each". The rule is the course's own, not a workload's `expect`: an expectation cannot say that an outcome
has to appear, or compare one count.

**A number, or a sweep of numbers.**

| Key | Meaning |
|---|---|
| `near` | The number the output is near. For a sweep, a list of numbers, one for each value swept. |
| `within` | How far from it still passes. |
| `share_of` | For an output that is counts, or a sweep's list of counts: the outcome whose share of the shots is the number. |
| `of` | The output that holds the number, where the workload has several. |

```yaml
passes_when: {of: z, near: 0.5, within: 0.02}                     # an average of 0.48 to 0.52

passes_when: {share_of: "1", near: 0.6, within: 0.05}             # 1 in 55% to 65% of the shots

shows: {share_of: "1", near: [0, 0.15, 0.5, 0.85, 1], within: 0.06}    # a sweep of counts: the curve of 1s
```

**Several rules.** A step can give a list of rules, and then all of them hold:

```yaml
shows:
  - {of: zz, near: 1, within: 0.001}
  - {of: xx, near: 1, within: 0.001}
```

**A window and chance.** A share of the shots is a matter of chance. A share p from n shots strays from its
true value by about √(p(1−p)/n): 0.016 for 60% of 1000 shots. Give such a rule a `within` of at least three
times that, or the lesson's own answer fails now and then; the check of a course notes a rule that does
not. For a challenge, choose the number so that the results a student already has miss the window
clearly. A result from `estimate` on the ideal simulator is exact, and its window can be narrow.

### Hints

```yaml
- challenge: Find the angle at which the Z average is 0.5.
  from: average
  hints:
    - An average of 0.5 is 1 in a quarter of the shots. Where is a quarter on your curve from lesson 3?
    - A quarter lies between two of your points: the angles π/4 and 3π/8.
  passes_when: {of: z, near: 0.5, within: 0.02}
  solution: average-half
```

An experiment, a check and a challenge can each carry `hints`: a short list, each a smaller step than the
last, for a student who asks for one. For an experiment the last hint can be the request itself. For a
challenge no hint is the change to make.

A step the student words themselves, and a challenge, say that a hint can be asked for. The hints are
handed out one at a time, and asking is not a try. Where a step has none left, or none written, the
companion gives a smaller step of its own, which is never the request, the answer or the change to make.

### What a step leans on, shown with it

```yaml
- check: >-
    The ordinary pair is used for 1000 shots, with a toss choosing the circuit each time. What do the
    1000 answers show?
  recall: [bell, pair-zeros, pair-ones]
  choices: ["only 00 and 11, about half each", "all four answers, about a quarter each", "only 00"]
  answer: only 00 and 11, about half each
```

A step names with `recall` the circuits and results it leans on: one workload, or a list. The companion
shows each of them before the question or the goal, as the drawing of its circuit and then its result
(the histogram, the curve with its table, or the numbers), with a line that says which it is.

* **An earlier experiment** is shown as the student's own run of it, where this session has it, and as a
  fresh run of the same workload where it does not.
* **Any other workload of the course** is run for the step: a circuit the lesson wants the student to
  look at without having built it.

By the time a step asks about "your table" or "the Bell pair", that table or circuit is a long way up the
conversation, or in another lesson. A tell before the step says "shown below", and the step's own words
say "shown above"; never point at what the student would have to scroll to find. `recall` goes on an
experiment, a check or a challenge.

### What the student asks for

In an experiment whose workload **samples**, the student asks for the circuit, measurement included, and
the engine compares circuits: the same gates on the same qubits pass, however they are written.

In an experiment whose workload **estimates**, the student asks for the question as well: the observables
the task estimates. They are compared as what they are (Z on qubit 0), not by their names. A measurement
left at the end of the circuit is set aside, since QWL estimates such a circuit all the same; the student
is told theirs is right and shown the lesson's form.

The values of a sweep and the number of shots are never the student's to ask for. They are the lesson's,
and arrive with its document.

**Angles.** An angle left open is the same angle whatever the student called it. A fixed angle where the
lesson's is open, or the other way round, is told to the companion in those words, and a fixed angle is
compared by its value, so `pi/2` and `2*pi/4` are one angle.
