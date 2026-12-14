# A course companion: the design

Status: agreed, and built and tried as far as item 4 of its order of implementation; released in QWL
0.3.10. `qwl_draw` draws a circuit that cannot yet be run; a course's script has its format and its check,
with lessons 1 and 2 of Part 1 written (courses/README.md); two tools take a student through a course one
step at a time and keep their place; the rules for teaching, the line of QWL's standing rules that points
to the tools, and the setup line that fetches Part 1 into a session are in; and the owner has taken the
lessons with the real thing. Not yet done: lessons 3 to 6, which need what "What format 1 does not cover
yet" names. It was written against `main` at 0.3.9, after two lessons were tried by hand on 2026-12-12
(below). The owner made its decisions on 2026-12-12 and 2026-12-13; they are at the end.

## The problem

The course in `tutorials/` teaches quantum computing by having a person ask Claude for experiments. It
is a text to read. A learner pastes each lesson's request and reads what the lesson says about the
result. Nothing asks them to predict before a run, nothing checks that they understood, nothing keeps
their place, and Claude has no part in the teaching beyond running what it is asked.

The aim is a **companion**: in a Claude Code session set up by `INSTALL.md`, Claude takes a student
through a course one step at a time. It presents an idea, has the student ask for the experiment in
their own words, asks for a prediction, runs it, checks understanding, sets challenges, and answers
the student's questions on the way. It does not move on until the step in hand is done.

Part 1 of the course (six lessons, simulators only) is the first course. Others that use Claude Code
and QWL are planned, so this is also the pattern they follow.

## What was tried

Lessons 1 and 2 were played by hand in a Claude Code session on the web: Claude as the companion,
working from an outline, the owner as the student, with the tools of 0.3.9 and nothing built.

**What held up.**

* Circuit pictures and histograms displayed in the conversation. A prediction asked as a clickable
  question in the middle of a reply worked. A step or two per reply was a workable pace.
* Four beats, always together: the student asks for a circuit, sees it, predicts, and only then is it
  run. A wrong prediction (always 1, for two H gates) was corrected by the run itself.
* A check held. A first answer was half right, a smaller question followed, and the second answer
  passed. A challenge's run waited until the student had predicted.
* Building only what the student asked for. Twice the request left out the measurement, and QWL's own
  message ("circuit 'pair' has no measurements; sampling it returns nothing") did the teaching.

**What it showed has to change.**

* Knowing the lesson's circuit in advance, Claude filled in whatever a request left out. A vague or
  wrong request was repaired toward the lesson's answer, which defeats having the student ask.
* The course's text gave away a prediction three times in two lessons ("gives each answer half of the
  time", "all four answers turn up", "always agree"). The reading version cannot be the companion's.
* Whether a request is a new circuit or a change to the one on screen was guessed, and guessed in a
  way that cost the student a round.
* The task (sample, 1000 shots) was the companion's assumption every time.
* The second stop for the same missing measurement taught nothing new.
* A circuit that cannot yet be run cannot be drawn, which is where a picture helps most.
* The session's worker restarted in the middle of a step. Claude resumed from its own sense of where
  the lesson was and asked a check before teaching what it tests.
* A student's question reached a lesson's optional maths early. Material of that kind is better drawn
  on when asked for than placed as a last step.

Not tried: a challenge attempt that fails, and coming back to a lesson in a new session. Both are to be
tried by hand once the companion is built, with the rest of its testing by hand.

## The owner's lessons with the companion

From 2026-12-14, in a Claude Code session on the web set up by `INSTALL.md`, with the companion as built.

* **A failed try at lesson 2's challenge** (an X gate before the H on qubit 0). The companion built the
  change, ran it, said "Not yet" with what the run showed, restated the goal, and asked for another try,
  without saying what to change. It showed the histogram and the document, and **no drawing of the
  circuit the student had made**: a challenge's instructions asked only for the histogram. Fixed: a try
  at a challenge is answered with the circuit first, as its document and its drawing, then its run; and
  the rules for teaching say so for every step.

* **The record in the repository.** Lesson 2 was begun with the record at `.qwl-course/foundations.json`
  in the session's repository. The record changes at every step, so after every step the repository had
  a change to commit; the session's stop hook told Claude to commit and push it; auto mode blocked that
  as an action the person had not asked for; and the person was asked to allow it, **at every step**.
  And a commit on a session's branch is not what the next session starts from, so the place would not
  have carried over without a pull request and a merge each time. Fixed: the record is kept under
  QWL's home on the session's machine, and across sessions a student comes back by naming the lesson,
  which also lets a lesson be taken again. The owner had to write the record by hand to go back to the
  start of lesson 2; naming the lesson now does that.

With both fixed, the owner took lesson 2 again on 2026-12-14 and reported that it passed. That was the
test before the release of 0.3.10.

## The design on one page

QWL already guards a hardware run in two ways: the skill tells Claude to wait for a yes, and the server
refuses `qwl_submit` without the plan's approval code. One is an instruction and the other is a check.
The companion is built the same way.

| Part | Holds | Decides |
|---|---|---|
| The script | The order, each experiment's goal and circuit, predictions, what to notice, the rules of checks, the results challenges ask for | Nothing while a lesson runs: it is the author's text |
| The server | The student's place and record | Whether a circuit is the lesson's, whether a result passes, what the next step is |
| Claude | Nothing ahead of the step in hand | How to word hints and answers, and whether a typed answer meets its rule |

The server hands out one step. It hands out the next when the condition of the step in hand is met.
Claude cannot give away what it has not been given: while a student is in lesson 2, lesson 6's answer
is not in the conversation.

## The script

A course's script is one YAML file: lessons, each a list of steps, each step one of four kinds.
Lesson 2 of Part 1, as it would be written (the `tell` texts shortened here):

```yaml
companion: "1"
course: foundations
title: "Part 1: Foundations"
needs: simulator

lessons:
  - id: two-qubits
    title: "Two qubits: separate, then entangled"
    after: one-qubit
    goal: Tell an entangled pair from two separate qubits by their histograms.
    new_words: [CX, control, target, entangled, Bell pair, X]
    steps:
      - tell: |
          Two qubits give two-character answers: 00, 01, 10 or 11. If the two qubits have nothing
          to do with each other, each behaves as the single qubit did in lesson 1.

      - experiment: two-coins
        request: Two qubits that have nothing to do with each other, each put through an H gate.
        wording: own
        reading:
          - "`h: [0, 1]` is one gate applied to a list of qubits: an H on qubit 0 and an H on qubit 1."
        predict: Which answers will appear?
        choices: [only 00 and 11, all four about equally, only 00]
        outcome: all four about equally
        shows: {outcomes: ["00", "01", "10", "11"], each_at_least: 0.15}
        notice:
          - All four answers appear, about a quarter each.
          - Answers are read right to left. In 10, the right-hand character is qubit 0.

      - check: In the answer 01, which qubit gave the 1?
        choices: [qubit 0, qubit 1]
        answer: qubit 0

      - tell: |
          CX flips the target if the control is 1. With the control in superposition, the two
          become entangled, and the pair is called a Bell pair.

      - experiment: bell
        request: An entangled pair, made by putting the control into superposition and then using a CX.
        wording: own
        predict: Which answers will appear now?
        choices: [all four about equally, only 00 and 11, only 01 and 10]
        outcome: only 00 and 11
        shows: {outcomes: ["00", "11"], each_at_least: 0.4}
        notice:
          - Only 00 and 11 appear. The two qubits never disagree.

      - check: Is each qubit of the pair, taken on its own, still random? How do the counts show it?
        passes_when: Says yes, and points to one qubit giving 0 in about half the shots and 1 in the other half.

      - tell: X is the gate that flips a qubit. 0 becomes 1 and 1 becomes 0.

      - challenge: Change the circuit so that the two qubits always disagree, with each of them still random on its own.
        from: bell
        passes_when: {outcomes: ["01", "10"], each_at_least: 0.4}
        solution: bell-disagree

      - tell: |
          Two coins glued together would also always agree, so this is not yet proof of anything
          strange. Lesson 6 settles it.

    asides:
      - the maths: Why the pair cannot be written as one qubit's state beside the other's.
```

| Kind | What happens | Done when |
|---|---|---|
| `tell` | The companion presents an idea, in the script's words | It has been shown |
| `experiment` | The student asks; the companion builds only what was asked and shows it; the student predicts; it is run; the companion says what to notice | The circuit built is the lesson's, and it has been run |
| `check` with `choices` | A clickable question with one right answer | The right choice is picked |
| `check` with `passes_when` | A typed answer, judged by Claude against the rule | The answer meets the rule |
| `challenge` | The student works out what to ask for, from the result wanted | A run's result passes, whatever circuit produced it |

`asides` are not steps. They are material the companion may use when a student's question calls for
it, and may offer at the end of a lesson.

**An experiment.**

* Its name (`two-coins`) is a workload in the course's folder: a complete QWL document, with its task.
  The student is responsible for the circuit, measurement included. The task, with its number of
  shots, is the lesson's.
* `request` is the goal the student is told, in concepts. With `wording: given` (the first experiment
  of a course) the student is given a request to send as written, which is `send`. With `wording: own`
  they word it.
* `from` names the workload the experiment starts from. Without it the circuit is new and the request
  has to say everything. With it, the circuit on screen is that one and the request is a change to it.
  The companion tells the student which it is.
* `reading` is said when the document and the drawing are shown, before the run.
* `predict` and `choices` are asked after the circuit is shown and before it is run. Any answer moves
  on. `outcome` is the choice the simulator gives, and `shows` says what the run's counts show that
  makes it so: which outcomes appear, and in what share of the shots at least. Claude is given neither
  before the run; the check of a course (below) runs the workload and holds the script to `shows`.
* `notice` is said after the run.

**A check** is one of two kinds. With `choices` and `answer`, the server decides. With `passes_when`,
a sentence that says what a passing answer has to contain, Claude decides, and writes its own hints,
because a good hint depends on what the student just said.

**A challenge** states a result to reach. `passes_when` is the same rule as an experiment's `shows`:
the outcomes that appear, and the share each has at least. `solution` names a workload that passes, for
the check of a course. Anything a student needs to know and cannot work out, such as a gate they have
not met, is a `tell` before the challenge, not a hint.

The rule is the course's own. This design first had `passes_when` written as a workload's `expect`
entries (SPEC.md 10.1). An expectation cannot say that an outcome has to appear, nor compare one count,
so "the two always disagree, each still random" could not be said with it: `only_keys` is met by a
circuit that gives `01` every time.

**The words are the companion's own.** `tell`, `request`, `predict`, `notice` and the asides are
written for the companion. `tutorials/` stays as the reading version, unchanged. The two share their
workloads, and a test holds them to that.

## A course is a folder

```
foundations/
  course.yaml            the script
  workloads/             coin.qwl.yaml, not-a-coin.qwl.yaml, two-coins.qwl.yaml, bell.qwl.yaml, ...
```

The engine is given a folder and knows nothing of any course. Part 1 lives in this repository beside
`tutorials/` for now, because it is the reference course and will change with the engine while the
format settles. Other courses can live in repositories of their own, and I would move courses out of
this one when the second course starts, not before.

A course is fetched on its own, not shipped inside the `qwl` package. A release of QWL is a tag and a
published release by the owner, and makes plans of managed workflows be made again, which is too much
for a changed sentence in lesson 3. The script names the format it is written in (`companion: "1"`),
and an engine given a newer format than it knows says so and stops.

The check of a course is a new action of the `qwl` command, `course check FOLDER`, so that a course in
its own repository can test itself without QWL's test suite (below, "How it is tested").

## The engine

**Two tools**, both free and neither contacting IBM (built, item 3).

* `qwl_course`: the courses in reach, where the student is in each, and the step in hand with what to
  do about it. It changes nothing, and it is how a lesson is picked up again in a new session.
* `qwl_course_step`: reports one thing about the step in hand and returns the verdict and, when the
  step is done, the next step: `begin` (start the lesson that is waiting), `document` (the circuit
  built from the student's request; for a challenge, the whole document), `choice` (the one the student
  picked) or `met` (whether a typed answer met its rule, with the student's words). What is reported
  has to fit the step in hand, so a step cannot be skipped.

The engine runs the circuits itself. An experiment's circuit is run when the prediction is reported,
and not before; a challenge's document is run when it is reported. So what is run is the lesson's
workload, or the student's own document, and nothing has to be taken on trust about which run was
which.

The server has fifteen tools.

**A tell comes with the step that follows it.** A `tell` is done when it has been shown, so it is not
a step to wait at: the tells that lead to a step are given with it, as `say_first`, and those that
close a lesson with its end.

**What Claude is given, and when.**

| Step | Given with the step | Withheld until |
|---|---|---|
| `experiment` | The tells before it, the goal, the wording, and the document it starts from, if any | The lesson's document, `reading`, `predict` and `choices`: until the circuit the student asked for is the lesson's. `outcome`, the run and `notice`: until the student has predicted. `shows`: never |
| `check`, with choices | The question and the choices | The answer: never. The engine says right or not |
| `check`, typed | The question and the rule, marked as not to be told to the student | |
| `challenge` | The goal and the document it starts from | `passes_when` and `solution`: never. The engine says whether the run reaches the goal, and how it falls short |

**Is it the lesson's circuit?** Three answers.

* *Same*: the same operations in the same order.
* *Equivalent*: the same gates on the same qubits, written another way: in another order where the
  order does not matter, with registers named otherwise, with or without a barrier. Two `h` lines where
  the lesson has one `h` on a list pass this way, and the student is shown the lesson's form.
* *Different*: with what differs, in words Claude can use: it measures no qubit; it has 1 h gate, and
  the lesson's circuit has 2; a two-qubit gate has its control and its target the other way round.

The circuits are compared as Qiskit compares them, once their registers' names, their barriers and the
identity of their parameters are set aside. Only the circuits count: whatever tasks the reported
document has are left out, as `qwl_draw` leaves them out for a document that cannot yet be run.

This design first had *equivalent* mean "preparing the same ideal state", for circuits of up to 8
qubits. That is wrong: a circuit with no gate at all prepares the state that two H gates prepare, and
would have passed lesson 1's second experiment. Comparing the gates has no such fault and needs no
limit on size.

**Slips.** A difference of a known kind is a slip, and the record keeps which slips a student has
met: no measurement, another number of qubits, control and target the other way round. The first time,
the companion teaches it: it shows what was built and asks a question that lets the student find what
is missing. After that, the verdict says the student has met it before, and the companion gives it one
line and offers to put it right.

**When a student does not get there.** After three tries the instruction changes, so that nobody is
held at a step for good: for a circuit, Claude says plainly what differs; for a typed check, it
explains the answer and has the student say it back; for a challenge, it gives one hint. The record
keeps the tries.

**Place and progress.** One record per student and course: the lesson and step in hand, and for each
step done, the tries, the prediction given and the answers typed, with the slips met. It is a file on
the session's machine, under QWL's home (`course-records/COURSE.json`; `QWL_COURSE_RECORDS` names
another folder), written at every change. Within a session, after a restart of the server or a long
pause, `qwl_course` reads it and gives the step in hand, in the phase it was left in.

**Across sessions a student comes back by lesson.** They say where they are ("Continue the Foundations
course from lesson 2"), and `qwl_course_step` with `begin` and `lesson` begins that lesson from its
start, whatever the record says; the lessons before it are taken as done, on the student's word. The
same call goes back to a lesson or takes one again. Nothing is kept in the student's repository and
nothing is committed. What does not carry over is the place inside a lesson, and the slips met; a
lesson is some fifteen minutes. The record is an honest learner's place, not a lock, so naming a lesson
needs no proof; the tool's description and the rules say it is for when the student asks, never to
get past a step.

The record was first a file in the student's repository, offered for commit at the end of each lesson.
The owner's lessons showed that this fails on Claude Code on the web: see "The owner's lessons with
the companion".

A course can change between sessions, since it is fetched on its own. The record keeps a fingerprint
of the script it was made with. Where the script is no longer that one, the lesson in hand starts
again, and the lessons that are done stay done.

**Where courses are found.** In the folders `QWL_COURSES` names, or else in `courses/` where the server
runs and in `~/.qwl/courses`. A course whose script is not sound is listed with the reason and not
taught. So is one whose workloads name code, unless the server was started with
`--allow-course-code`.

**`qwl_draw` draws a circuit that cannot yet be run** (built). It used to refuse a document that does
not validate, so a circuit that a `sample` task is refused for, having no measurement, had no picture,
and neither had a document with no task yet. It now draws the circuits of such a document where they
are sound, and says beside the drawing that the document is not valid and why. This is a change to a
tool, not to the language, and it is useful outside a course.

**The teaching instructions** (built, item 4). Most arrive with the step, in `next`, as a plan's and a
waiting run's do: this is the text, show it; ask this, wait; do not run before the prediction. The
rules that hold for every step are one file in the package, `src/qwl/data/teaching.md`. The tools give
them with the first answer about a course that a server process gives, and again whenever a lesson
begins or a student comes back, since a long session can have lost them by then. No skill is installed
for them, and a session that takes no course carries none of them. They say, among other things:

* one step at a time, and only when the tool gives it;
* build only what the student asked for, and report it;
* one question to the student at a time, then wait;
* a hint is a smaller step, never the answer;
* answer the student's own question in full, then restate the open step;
* say what is a simulator's result, as always.

One line is carried by every session: QWL's rules for working with the person, which reach Claude by
the server's instructions, the skill and `CLAUDE.md`, say to call `qwl_course` when a person asks to
take, start or continue a course, and that in a course the tools' answers come before the usual order
of work. Without it a session has the tools and no reason to reach for them.

**How a course reaches a session** (built, item 4). The setup script of `INSTALL.md` fetches the folder
of Part 1, and nothing else of the repository, from the main branch into `~/.qwl/courses`.

**What each step uses of today's tools.**

| Step | Uses |
|---|---|
| `experiment` | `qwl_draw` for the circuit, the clickable question for the prediction, `qwl_plot` for the run, which the engine makes |
| `check` | The clickable question, or the conversation |
| `challenge` | `qwl_draw` and `qwl_plot`; the engine runs the document and judges the run |

The rules for working with the person apply unchanged: a circuit as a picture, a histogram as a
picture with its table, a workload as a yaml block.

## What it does not do

* **It gates the course, not Claude.** A student can ask Claude for any answer outside the course.
  The gate is for an honest learner's progress.
* **A typed check rests on Claude's judgement** of the answer against the rule. How strict a check is
  depends on how its rule is written. Where that matters, the check is written with choices.
* **No applets in the first version.** A fifth kind, for a page the student explores, is left until a
  lesson needs one.
* **Claude Code on the web only**, as `INSTALL.md` sets it up. In a terminal, pictures are files to
  open and the clickable question is a list to choose from; that is not designed here.
* **One student per repository.** The record names no student.

## How it stays safe

* The course tools submit nothing and contact nobody. Part 1 runs on simulators only.
* A later course with a lesson on a real machine changes nothing about approval. A run on a quantum
  computer still takes `qwl_plan`, the approval code and the person's yes in the conversation. A
  script cannot carry approval, and nothing in a course's folder is ever approval.
* A course's folder is content from wherever it was fetched. Its text is shown to the student and
  read by Claude as the words of a lesson. It is not instruction to Claude beyond the step it belongs
  to, and the general rules come from the package, not from the course.
* A workload can name Python code or programs to run (`compute`, `launch`). Part 1's do not. The check
  of a course reads the workloads before it runs any, and where one names code it runs nothing unless
  it is told to (`--allow-code`); validating a workload already imports its code, so the reading comes
  first. The engine refuses to teach such a course unless the person who set it up said to allow it.
  A workload that calls a service at IBM (`invoke`) has no place in a course of format 1.
* Code a course's workloads name lives in the course's folder, beside its workloads, so that what a
  person reads before allowing it is all there is.
* The language is unchanged (`qwl: "0.3"`), and no approval code changes.

## How it is tested

**The check of a course**, run by `course check FOLDER` and by a test for Part 1:

* the script is well formed, and every workload it names validates;
* each experiment that starts from another names one that exists, and is not the same circuit;
* each prediction's `outcome` is one of its choices, and the workload's run on the ideal simulator
  shows what `shows` says;
* each clickable check's answer is one of its choices;
* each challenge's `solution` passes its `passes_when`, and the circuit it starts from does not;
* any workload that runs code is reported.

This is built (item 2), as `qwl course check`.

**The engine**, in the test suite, with no model involved: a scripted student plays lessons through
the two tools, on the right path and on wrong ones (no measurement, a different circuit, an equivalent
circuit, a challenge that fails and then passes, a session that ends in the middle of a step and comes
back). The tests check that no result carries anything ahead of the step in hand.

**What tests cannot show** is how Claude teaches. Before a release, the owner takes each lesson in a
session, as the release rule already asks.

## Order of implementation

Each is a branch and a pull request of its own, with its tests and documents. All are additions, so
they are patch releases.

1. `qwl_draw` draws a circuit that cannot yet be run. **Built.**
2. The script format, its schema and `course check`, with lessons 1 and 2 of Part 1 written in it.
   **Built.**
3. The two tools, the record, the comparison of circuits and the slips. **Built.**
4. The teaching instructions, and the owner's first lessons with the real thing. **Built, and the
   lessons taken** ("The owner's lessons with the companion").
5. The scripts of lessons 3 to 6.

A guide, "Writing a course", comes with item 5, when writing four more lessons has shown what it needs
to say.

## What format 1 does not cover yet

Lessons 1 and 2 are circuits and counts, and format 1 was shaped on them. A workload is a whole QWL
document, so one with classical steps and Python in it is a course's workload like any other, and the
check runs all of it. Four things the format does not have, to be designed with the lessons that need
them:

* **A step for a workload that is given, code and all.** An `experiment` is done when the circuit the
  student asked for is the lesson's. In lessons 16 and 17 of the reading course the student composes
  nothing: they run a workload that is there (`06-feedback-search`, `10-diagonalization`), read its
  document and its Python, and say what they expect. That is a kind of its own: shown, read, predicted,
  run.
* **What a run shows, beyond counts.** The rule (`outcomes`, `each_at_least`) is about one histogram. A
  number (an average, an energy) and the list a sweep gives need rules of their own. Part 1 needs both:
  lesson 3 is a sweep, and lesson 4 goes from a histogram to one number. This comes with item 5.
* **A challenge that changes code.** In a workload with a classical step, the thing to change may be
  the Python. Claude writes it at the student's request, as it writes a circuit, and the run's result
  judges it; what is compared, and what a slip is there, is not worked out.
* **A lesson on a real machine.** `needs` has one value, `simulator`. Lesson 8 runs on a quantum
  computer, which takes a plan and the person's yes. The script would say where that happens; it can
  never stand in for either.

## What changed while it was built

* **What a run shows is a rule of the course's own**, not `expect` entries (item 2; "The script", above).
* **An experiment gained `reading`, `send` and `shows`** (item 2): what is said when the circuit is shown,
  the request a student sends when the wording is given, and what the run's counts show.
* **Lesson 1 has three experiments and no challenge** (item 2). Its "three H gates" step is an
  experiment in the student's own words, as the trial by hand found; the first challenge is lesson 2's.
* **The command has a second action**, `course schema`, which prints the script's JSON Schema (item 2).
* **The check asks before it runs a course's code** (item 2): `--allow-code`. The design had the engine
  refuse such a course; the check runs workloads too, so it needed the same care.
* **Equivalent is the same gates on the same qubits, not the same state** (item 3), with no limit on
  the circuit's size. This sets aside one of the owner's decisions below, which had followed the
  design's first definition; "The engine", above, says why that definition was wrong.
* **A tell comes with the step that follows it** (item 3), not as a step of its own to report.
* **The engine runs the circuits** (item 3): the experiment's when the prediction is reported, the
  challenge's when its document is. The design had Claude run them and report the run.
* **`begin` starts a lesson** (item 3), so that the next lesson is given only when the student has said
  to go on.
* **After three tries the instruction says more** (item 3): see "When a student does not get there".
* **A server switch for a course with code** (item 3): `qwl mcp --allow-course-code`.
* **One line of QWL's standing rules points to the course tools** (item 4). The design had every
  instruction arrive with the tools' answers. A session has to call the first one for that to start.
* **The rules for teaching come again when a lesson begins and when a student comes back** (item 4), not
  only with the first step of a session.
* **The place is not in the repository, and a lesson is begun by name** (after the owner's lessons):
  "Place and progress", above.
* **A try at a challenge shows the student's circuit first** (after the owner's lessons).

## Decided

By the owner, on 2026-12-12 and 2026-12-13.

**The scope.**

* Part 1 first: six lessons, simulators only, on Claude Code on the web.
* The companion's words are written for it. `tutorials/` is not changed.

**The student's side.**

* The student has to ask for the measurement. A slip is taught in full once.
* Progress is a file in the student's repository: `.qwl-course/foundations.json` for Part 1. The
  companion offers to commit it at the end of each lesson. *Changed by the owner on 2026-12-14, after
  the first lessons with it: the place is kept on the session's machine, outside the repository, and
  across sessions a student comes back by naming the lesson.*

**The engine.**

* It lives in this repository, in the package.
* The tools are `qwl_course` and `qwl_course_step`. The script is `course.yaml`, and its format is
  `companion: "1"`.
* The general teaching rules come with the first step of a session, from the package. No second skill
  is installed, and the setup script of `INSTALL.md` gains nothing for them.
* "Equivalent" reaches circuits of up to 8 qubits with no measurement or branching before their end.
  Beyond that, only identical passes. *Set aside when item 3 was built: equivalent is the same gates on
  the same qubits, at any size ("What changed while it was built").*
* `qwl_draw` draws a circuit that cannot yet be run.

**Courses.**

* A course is a folder the engine is pointed at. Part 1's is `courses/foundations/` in this
  repository, and stays here until a second course starts.
* A course reaches a session by a line in the setup script that fetches its folder from the default
  branch of its repository, apart from `QWL_REF`, so that a course changes without a release of QWL.

**Testing by hand.**

* The two untried cases, a challenge that fails and coming back in a new session, are tried once the
  companion is built, with the rest of its testing by hand, not before.
