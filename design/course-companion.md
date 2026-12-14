# A course companion: the design

Status: agreed, and being built in its order of implementation. Items 1 and 2 are built: `qwl_draw` draws
a circuit that cannot yet be run, and a course's script has its format and its check, with lessons 1 and 2
of Part 1 written (courses/README.md). Nothing teaches from a course yet. It is written against `main` at
0.3.9, after two lessons were tried by hand on 2026-12-12 (below). The owner made its decisions on
2026-12-12 and 2026-12-13; they are at the end.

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

**Two tools**, both free and neither contacting IBM.

* `qwl_course`: the courses in reach, where the student is in each, and the step in hand with what to
  do about it. Read-only.
* `qwl_course_step`: reports what happened in the step in hand (the document Claude built from the
  student's request, a run's ID, the choice picked, or that a typed answer met its rule) and returns
  the verdict and, when the step is done, the next step.

The server would then have fifteen tools. The places that state the number (README.md, AGENTS-SETUP.md,
DESIGN.md, INSTALL.md) change with it.

**What Claude is given, and when.**

| Step | Given with the step | Withheld until |
|---|---|---|
| `tell` | The text | |
| `experiment` | The goal, the wording rule, what it starts from | The lesson's circuit: never given. Claude reports what it built and is told same, equivalent, or different and how. `predict` and `choices` come once the circuit is the lesson's; `notice` after the run |
| `check`, clickable | The question and the choices | The answer: the server judges the choice |
| `check`, typed | The question and the rule, marked as not to be told to the student | |
| `challenge` | The goal and what it starts from | `passes_when` and `solution`: the server judges the run |

**Is it the lesson's circuit?** Three answers.

* *Identical*: the circuit's canonical form has the fingerprint of the lesson's. `qwl_validate`
  already reports this (`circuit_details`, `sha256`); approval codes are built on it.
* *Equivalent*: written differently, measuring the same qubits and preparing the same ideal state.
  Two `h` lines where the lesson has one `h` on a list pass this way, and the student is shown the
  lesson's form. This is worked out for small circuits without measurement or branching before their
  end, as the state pictures of `qwl_plot` are; where it cannot be worked out, only identical passes.
* *Different*: with what differs, in words Claude can use: the lesson's circuit measures both qubits
  and this one measures none; this one has a gate the lesson's has not.

**Slips.** A difference of a known kind (no measurement, control and target the other way round, a
qubit too many or too few) is a slip, and the record keeps which slips a student has met. The first
time, the companion teaches it: it builds what was asked, shows what QWL says, and asks. After that,
the verdict says the student has met it before, and the companion gives it one line and offers to fix
it.

**Place and progress.** One record per student and course: the lesson and step in hand, and for each
step done, the tries, the prediction given and the slips met. It is a file in the student's
repository, so it survives the session's machine, which is temporary. The server writes it; committing
it is the student's and Claude's, as for any file of theirs. Coming back, in a new session or after a
restart, `qwl_course` reads it and gives the step in hand. The record is an honest learner's place,
not a lock: a student can edit it, as they can ask Claude anything directly.

**`qwl_draw` draws a circuit that cannot yet be run** (built). It used to refuse a document that does
not validate, so a circuit that a `sample` task is refused for, having no measurement, had no picture,
and neither had a document with no task yet. It now draws the circuits of such a document where they
are sound, and says beside the drawing that the document is not valid and why. This is a change to a
tool, not to the language, and it is useful outside a course.

**The teaching instructions.** Most arrive with the step, in `next`, as a plan's and a waiting run's
do: this is the text, show it; ask this, wait; do not run before the prediction. The few rules that
hold for every step come with the first step of a session, from one file in the package, so that
nothing is added to the setup script of `INSTALL.md` and a session that takes no course carries none
of it:

* one step at a time, and only when the tool gives it;
* build only what the student asked for, and report it;
* one question to the student at a time, then wait;
* a hint is a smaller step, never the answer;
* answer the student's own question in full, then restate the open step;
* say what is a simulator's result, as always.

**What each step uses of today's tools.**

| Step | Uses |
|---|---|
| `experiment` | `qwl_validate` and `qwl_draw` for the circuit, the clickable question for the prediction, `qwl_simulate` and `qwl_plot` for the run |
| `check` | The clickable question, or the conversation |
| `challenge` | `qwl_validate`, `qwl_draw`, `qwl_simulate`, `qwl_plot`; the server evaluates the expectations |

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
3. The two tools, the record, the comparison of circuits and the slips.
4. The teaching instructions, and the owner's first lessons with the real thing.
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

## Decided

By the owner, on 2026-12-12 and 2026-12-13.

**The scope.**

* Part 1 first: six lessons, simulators only, on Claude Code on the web.
* The companion's words are written for it. `tutorials/` is not changed.

**The student's side.**

* The student has to ask for the measurement. A slip is taught in full once.
* Progress is a file in the student's repository: `.qwl-course/foundations.json` for Part 1. The
  companion offers to commit it at the end of each lesson.

**The engine.**

* It lives in this repository, in the package.
* The tools are `qwl_course` and `qwl_course_step`. The script is `course.yaml`, and its format is
  `companion: "1"`.
* The general teaching rules come with the first step of a session, from the package. No second skill
  is installed, and the setup script of `INSTALL.md` gains nothing for them.
* "Equivalent" reaches circuits of up to 8 qubits with no measurement or branching before their end.
  Beyond that, only identical passes.
* `qwl_draw` draws a circuit that cannot yet be run.

**Courses.**

* A course is a folder the engine is pointed at. Part 1's is `courses/foundations/` in this
  repository, and stays here until a second course starts.
* A course reaches a session by a line in the setup script that fetches its folder from the default
  branch of its repository, apart from `QWL_REF`, so that a course changes without a release of QWL.

**Testing by hand.**

* The two untried cases, a challenge that fails and coming back in a new session, are tried once the
  companion is built, with the rest of its testing by hand, not before.
