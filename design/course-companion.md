# A course companion: the design

Status (2026-12-15, QWL 0.3.11): built as designed here, released as **experimental**, and under
reconsideration. All six lessons of Part 1 are written and the two tools teach them. The owner took the
lessons with the real thing on 2026-12-14 and 2026-12-15, and the testing did not go well: "The owner's
lessons with the companion", below, has each finding in the owner's words and what was done about it. The
last section, "Where this stands", says what is known, what is not, and what is being considered in its
place. The owner made the design's decisions on 2026-12-12, 2026-12-13 and 2026-12-14; they are near the
end.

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

**"The circuit on screen" was not on the screen** (2026-12-15, the owner taking lesson 3 with the real
thing). A step that starts from an earlier circuit said "the circuit on screen", in the lesson's words and
in the engine's. The circuit was the last one shown, some way up the conversation, and for some steps one
from an earlier lesson; the owner: "They may have to scroll back a little bit to see it, so it's a little
misleading." Fixed: a step that starts from a circuit shows it again, as its document and its drawing,
before the goal is told, and the lessons say "the circuit shown above".

**A right prediction was never called right** (2026-12-15, the owner taking lesson 4). The reply to a right
prediction showed the curve and said what it showed, and did not say that the prediction was right. The
owner: there should be clear, positive word when a student gets it right, and it should be clear when they
did not. Two things had caused it. The rules for teaching said of a prediction "do not correct it", which
was meant for before the run and was read as for after it too; and the engine's "say so" stood in the
middle of a long instruction, after the pictures. Fixed: whatever of the student's is judged, a prediction,
a choice, a typed answer or a try at a challenge, the reply opens with the verdict, in bold, on a line of
its own, before any picture. The engine writes that sentence where it knows the verdict (`open_with`), and
the rules say it for every step.

**A circuit was shown as its document alone** (2026-12-15, the owner taking lesson 5). At a step that
starts from an earlier circuit, the companion showed that circuit as its YAML and no drawing. The owner:
"that's pretty hard for the reader to visualize. Anytime we're asking the user to refer to a circuit, we
should give them a drawing of the circuit, not only the YAML." Fixed, as a rule with no exception: a
circuit is never shown as its document alone. The step that starts from a circuit asks for the drawing
first and the document under it, and the one place the engine had said to leave a drawing out, a try at a
challenge that changes the task alone, now asks for it too.

**"Your table" had scrolled off the page** (2026-12-15, the owner taking lesson 5). A check and its hints
leaned on "your table of averages" from three steps earlier, and the owner had to ask to be shown it: "We
need to make sure that we're referring to things that they can see, whether we recreate it or reference it
better." It is the fault of "the circuit on screen" again, for a result. Fixed in the format: a step can
name the earlier experiment it leans on (`recall`), and the engine gives that run with the step, to be
shown again before the question: the student's own run, or a fresh one where the session has none, which
the record then keeps so that the same one is shown each time. Five steps of lessons 3 to 6 name one. The
rules for teaching say it in general: point only at what the student can see.

**Lesson 6 was really hard to follow** (2026-12-15, the owner taking lesson 6). At a step that began "Lesson
5 gives a way to find out", the owner: "This is really hard to follow. First of all, it references lesson
5 ... that lesson may not be anywhere on the screen or even have been done by the user today. Also, the
content of this particular blurb is extremely hard to follow ... it needs to improve a lot." Lessons 5 and
6 had been written straight from the reading course's prose and never played by hand; lessons 3 and 4,
which were, drew no such word. Four faults were in that one step: a fact cited from another lesson and not
shown; shorthand the author had coined ("a glove pair of the 11 kind, asked X"); an argument with its
middle left out; and a circuit of four parts to be composed from scratch.

**Lesson 6, played by hand** (2026-12-15). A new outline was played with the owner as the student: the
ordinary pair in place of the gloves, the needed fact run as a thirty-second experiment, and every request
one change to a circuit shown on the spot.

* The three requests each took one sentence, and a wrong prediction at the Bell pair was the lesson
  working.
* The first check was missed. The ordinary pair had been introduced as "a machine" in two sentences.
* The last check asked whether "a circuit you have never seen" that gives only 00 and 11 is entangled. The
  owner answered yes, and then asked how a circuit could give only 00 and 11 without being entangled
  "unless the circuit was run twice". The owner was right: one circuit of gates alone cannot. The
  ordinary pair is two circuits and a toss, which the lesson had not shown, and the question
  contradicted itself. Fixed: the two circuits are shown and run at the start, and the last checks are
  about a box that hands over results.

**A cold read of lessons 5 and 6** (2026-12-15). Before the owner's time was spent again, each lesson was
read by a fresh agent given only what a student is shown, in order, after the lessons before it. Each
came back with a dozen findings. Those acted on:

* Lesson 5 opened with its most abstract material: X as a name with no meaning, a table of calculated
  averages, a squaring exercise and a named principle. It now opens with X as something a circuit does.
* The fact lesson 5's last check rests on, that a measurement leaves the qubit as the answer it gave, was
  never run or said before it was asked for. It is now an experiment: the qubit measured twice.
* The X question shares its letter with the X gate, and nothing said so.
* Lesson 5's title, "Two questions you cannot both settle", answered its own prediction, and the workload
  named `disturbed` answered another.
* The revised lesson 6 called one circuit "the ordinary pair" a step after saying an ordinary pair is two
  circuits. The student now adds the H gates to the tails circuit, shown again, and lesson 2's two-coins
  run stands for the heads circuit.
* "Run" meant a thousand shots in lessons 1 to 5 and one shot in lesson 6, which is where "run twice" came
  from. A single go is a shot throughout.
* "A definite qubit" in lesson 6 contradicted lesson 1, which calls a superposition a definite state. It
  is "simply 0 or simply 1".
* A sentence that a single circuit giving only 00 and 11 is entangled was false as written: a measurement
  in the middle makes an ordinary pair in one circuit. It now says a circuit of gates alone, measured
  only at its end.
* Several conclusions went further than what had been run. The lesson now says what was seen, and says
  when the rest is taken on trust.

**What came of it for the format and the check.** `recall` takes a list, and any workload of the course:
a circuit the student has not built is drawn and run for the step. The check of a course notes a step
whose words name another lesson while the step shows nothing of it, and more than 130 words said before
one step. The guide to writing a course has four more rules, and a cold read before a student takes a
lesson.

**The fix for the verdict was half a fix, and a paragraph of the lesson was dropped** (2026-12-15, the owner
taking lesson 2 again with the fixes). A typed answer that was right was not called right, and the reply
said "Next comes a short lesson on the X gate" and never gave it: the paragraph that introduces the gate
the next challenge needs. The owner: "I wasn't told whether my answer was correct or not. I thought you
fixed that." The engine had written the opening sentence for a prediction, a click and a try, and for a
typed answer had only told Claude to open with a yes. Both faults have one cause: an instruction in prose
gets summed up. Fixed: every answer of the tools carries its reply as a list of parts in order (`reply`):
the verdict, the step's result and what the lesson says of it, the paragraphs that lead to the next step,
what is shown, and the question. The lesson's own words are in the list, to be said and not announced. The
engine writes the opening sentence for a typed answer too.

## Lessons 3 and 4, tried by hand

On 2026-12-14, after the release of 0.3.10, lessons 3 and 4 were played by hand as lessons 1 and 2 had been:
Claude as the companion, working from an outline, the owner as the student, with the tools of 0.3.10. They
are the two lessons with new shapes: a sweep, whose result is a curve, and an `estimate`, where what the
student asks for is a question and not only a circuit. Lesson 4 was played twice, the second time with the
changes its first playing called for.

**What held up.**

* The lesson supplying the sweep. The student asked for an open angle; the nine angles and the shots
  arrived with the lesson's document, as the shots of lessons 1 and 2 do. Nothing had to be guessed.
* A curve. The point of lesson 3 is a shape. A picture of the share of 1s against the angle, with a table
  that has a column for the step from one angle to the next, carried it.
* A challenge judged on a number. A first try ($5\pi/8$) fell short and a second ($2\pi/3$) passed.
* A wrong prediction, twice, and differently each time. The run corrected it both times.
* Asking for an estimate with the measurement still in the circuit. QWL accepts that and gives the same
  values. Taking it as right, and showing the lesson's form without the measurement, cost the student
  nothing.

**What it showed has to change.**

* **A request of a kind the student has never sent cannot be asked for in the abstract.** The first
  `estimate` was set as "the average answer to the Z question, asked for directly instead of counted", in
  the student's own words, straight after six new terms. The owner: "These were kind of hard, especially
  this prompt. It needed more hints and handholding." Played again with the request given to send as
  written, it went through.
* **A student who does not know how to start has only guessing.** A hint came after three failed tries
  and not before.
* **A check that runs backwards is harder than it looks.** "The average is 0.5: in what share of the shots
  does the qubit give 0?" took three tries. Asked forwards ("750 zeros and 250 ones: what is the
  average?") it took one, and gave the challenge the same bridge.
* **Asking the same clickable question again got the same click.** After the second miss, a smaller
  question answered in the student's own words did what the repeat had not.
* **A choice shown with an explanation under it gives the answer away.** The companion wrote, under the
  right choice of a check, the sum that leads to it.
* **"About three quarters" is not a rule a student can see.** The first try gave 67.9% and was told "not
  yet". The owner: better to give the tolerance that is accepted, so that a result is plainly inside it
  or not. Lesson 4's challenge said "anything between 0.48 and 0.52 passes", and its verdict needed no
  argument.
* **A try near the edge of the window passes or fails by luck.** At $5\pi/8$ the true share is 69.1%.
  Judged as 71% to 79%, about one run in ten of that try would have passed; judged as 70% to 80%, one in
  four.
* **The angle's name is the companion's choice.** The student did not name the open angle. The engine
  today calls a circuit different when its angle is named otherwise than the lesson's.
* **A challenge can change the task and leave the circuit alone** (one angle in place of nine). There is
  then no new drawing to show.
* **A new word is best met beside the thing it names.** "Observable" belongs with the document's
  `observables` section, not two paragraphs before it.
* **The student's own earlier run made the best comparison**: the exact averages beside the averages
  worked out from their lesson 3 counts. A student who comes back in a new session has no such run.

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

## Lessons 3 to 6

Designed with the owner on 2026-12-14, from the reading course's lessons and the trial above. Of it, the
picture of a curve, format 2, the engine's part and the lessons are built; the owner has yet to take them. The four step kinds stay as they are. What is added is a rule for numbers, a comparison that
follows the task, hints a student can ask for, a picture of a curve, and rules for writing a lesson.

### The lessons

Each is some fifteen minutes. `given` and `own` are the wording of an experiment's request.

**Lesson 3, "A dial, not a switch"** (RY, angle, parameter, sweep).

| Step | What happens |
|---|---|
| tell | RY takes an angle: 0 leaves the qubit at 0, and $\pi$ takes it to 1. |
| experiment `quarter-turn`, own | RY at $\pi/2$, measured. Predict: always 0, always 1, or about half each. |
| tell | A circuit can have a blank, a parameter; a task can fill it with a list of values, a sweep. |
| experiment `dial`, from `quarter-turn`, given | The angle left open; the lesson supplies nine angles from 0 to $\pi$. Predict the shape of the climb: equal steps; slow, fast, slow; fast, slow, fast; or sudden jumps. |
| challenge, from `quarter-turn` | An angle at which the qubit gives 1 in about 60% of the shots; 55% to 65% passes. The student reads it from between two points of their own curve. |

**Lesson 4, "From a histogram to one number"** (expectation value, Z, estimate, observable).

| Step | What happens |
|---|---|
| tell | Score each 0 as +1 and each 1 as −1, and average; one worked example. |
| check, clickable | 880 zeros and 120 ones: what is the average? |
| tell | The average is the expectation value of Z; QWL can be asked to estimate it. |
| experiment `average`, from `dial`, given | "Estimate the expectation value of Z for the dial, at the same nine angles." `observables` is explained beside the document. Predict the average at 0, $\pi/2$ and $\pi$. The exact values are shown beside the averages worked out from the student's own lesson 3 counts. |
| check, clickable | 750 zeros and 250 ones: what is the average? |
| challenge, from `average` | The angle at which the average is 0.5; 0.48 to 0.52 passes. The challenge names what to use (the check just answered, and the curve of lesson 3) and the form of the request. |

**Lesson 5, "A second question to ask a qubit"** (Z question, X question, uncertainty principle). Reworked
after the owner's lessons and a cold read; its first outline is in this document's history.

| Step | What happens |
|---|---|
| tell | Z is the question every measurement has asked. X is a second one, asked by an H gate just before the measurement. |
| experiment `ask-x`, from `quarter-turn`, own | The qubit at $\pi/2$, which is a coin toss asked Z, is asked X. Predict what it gives. |
| check, clickable | Lesson 1's first circuit, shown again, asks X of a qubit that is simply 0. What does it answer? |
| tell | Two states, each sure of one question and a coin toss on the other. Is any state sure of both? |
| experiment `two-questions`, from `average`, own | Both averages at the nine angles. Predict whether any angle is sure of both. The principle is named in one sentence. |
| tell | A measurement does not have to come last, and each writes into a bit of its own. |
| experiment `measure-twice`, from `quarter-turn`, own | The qubit measured twice in a row. Predict the second answer: it repeats the first. |
| experiment `z-then-x`, from `measure-twice`, own | An H between the two measurements. Predict the X answer now. |
| check, typed | Why did asking Z first leave the qubit a coin toss on X? The two runs it rests on are shown again. |

**Lesson 6, "Is it really entangled?"** (ordinary pair). Reworked after the owner's lessons, a trial by
hand and a cold read.

| Step | What happens |
|---|---|
| tell | The Bell pair of lesson 2, shown again. An ordinary pair: two circuits, one leaving both qubits at 0 and one flipping both to 1, and a toss that picks one for each shot. |
| check, clickable | What do 1000 shots of the ordinary pair show? All three circuits are shown with it. |
| tell | The same histogram. A circuit of gates alone that gives it is entangled; two circuits and a toss are not; results alone cannot say which. The plan: add the same gates to both. |
| experiment `one-flipped`, from `coin`, own | A qubit that is simply 1, through an H gate. Predict: a coin toss, as for one that is simply 0. |
| experiment `ones-then-h`, from `pair-ones`, own | The tails circuit with an H gate on each qubit. Predict: all four answers. Lesson 2's two-coins run, the heads circuit with the same gates, is shown beside it. |
| experiment `bell-x`, from `bell`, own | The Bell pair with the same two H gates. Predict: still only 00 and 11, shown beside the ordinary pair's run. |
| tell | What that means: the qubits of a Bell pair are not each simply 0 or 1, nor each in a superposition of its own. |
| check, clickable | A box measured directly gives only 00 and 11. Is its pair entangled? |
| check, typed | Which gates would you add to the box, and what would each kind of pair then give? |
| tell | What Part 2 does with this. |

The second half of lesson 6's first outline, the same test as two numbers (the scores ZZ and XX, and
a challenge), is taken out. It is a second idea with notation of its own, and is kept as an aside until
it is designed as a lesson.

The reading course's "Check yourself" questions are checks in the lessons, and its optional sections are
asides.

**One circuit to a step.** The reading course samples two or three circuits in one document in lessons 5
and 6. Here each is a step of its own, so a step's document still has one circuit. A task that samples a
list of circuits is not taught by the companion. Three workloads of lessons 3 to 6 are the reading course's
own (`dial`, `average`, `two-questions`).

### What a run shows: numbers

`shows` and a challenge's `passes_when` gain a second rule, for a number or a list of numbers.

```yaml
shows: {of: z, near: [1, 0.924, 0.707, 0.383, 0, -0.383, -0.707, -0.924, -1], within: 0.001}

passes_when: {share_of: "1", near: 0.6, within: 0.05}

shows:
  - {of: z, near: [1, 0.924, 0.707, 0.383, 0, -0.383, -0.707, -0.924, -1], within: 0.001}
  - {of: x, near: [0, 0.383, 0.707, 0.924, 1, 0.924, 0.707, 0.383, 0], within: 0.001}
```

| Key | Meaning |
|---|---|
| `near` | The number the output is near, or the list of numbers, one for each value of a sweep. |
| `within` | How far from it still passes. |
| `share_of` | For an output that is counts, or a sweep's list of counts: the outcome whose share of the shots is the number. |
| `of` | The output, as now. |

A step's rule can be a list of rules, and then all of them hold. The rule for counts (`outcomes`,
`each_at_least`) is unchanged.

**A challenge states its window.** For a rule with `near`, the engine gives the window with the challenge
("55% to 65% passes"), the companion says it with the goal, and every verdict says the number the run
gave beside it. Nothing is given away: the goal already names the number. A rule for counts stays
withheld, as now.

**The window and chance.** A share from 1000 shots scatters by about $\sqrt{p(1-p)/\text{shots}}$, which
is 0.016 at 60%. The check of a course warns where a rule's `within` is less than three times that, since
the lesson's own answer would then fail now and then. A goal is chosen so that the points a student
already has miss it clearly: for lesson 3, the two nearest points of the curve are 50% and 69%, and 55% to
65% passes. A result from `estimate` on the ideal simulator is exact, and its window can be narrow.

### Is it the lesson's experiment?

What is compared follows the lesson's task.

* **A `sample`**: the circuit, as now.
* **An `estimate`**: the circuit, with any measurement at its end set aside, and the questions the task
  asks. The questions are compared as what they are (Z on qubit 0), not by their names. The student
  reports the whole document for such a step.
* **Never** the sweep's values or the shots. They are the lesson's.

The engine can then name three more differences: it asks no question yet; it asks Z, and the lesson's
experiment asks Z and X; it counts answers, and the lesson's experiment estimates.

**Open angles.** An open angle is compared by where it is used, not by its name. A fixed angle where the
lesson's is open, or the other way round, is said in those words, where today the verdict is "the lesson's
gates, on other qubits or in another order". Fixed angles are compared by their value.

**A challenge that leaves the circuit alone.** The student's document is shown with its circuit's drawing
all the same, and the companion says that the circuit is the one they started from and that the change is
to the task. This design first asked for the drawing only when the circuit had changed; the owner's lessons
set that aside (below, "A circuit was shown as its document alone").

### Hints a student can ask for

A step can carry `hints`: a short list, each a smaller step than the last.

```yaml
- challenge: Find the angle at which the Z average is 0.5.
  from: average
  hints:
    - An average of 0.5 is 1 in a quarter of the shots. Where is a quarter on your curve from lesson 3?
    - A quarter lies between two of your points: the angles π/4 and 3π/8.
  passes_when: {of: z, near: 0.5, within: 0.02}
  solution: average-half
```

`qwl_course_step` gains `hint`: the student asked for one. The engine hands out the next of the step's
hints and the record keeps how many were taken. Where a step has none left, or none written, the companion
gives a smaller step of its own, as it does now after three tries. For an experiment the last hint can be
the request itself; for a challenge no hint is the change to make. A step worded by the student says that
a hint can be asked for.

### The student's earlier run

An experiment can name an earlier one whose run is given again with its own: `beside: dial`. The engine
gives the outputs of the student's run of that experiment, from the record. Where the record has none (a
student who came back by naming the lesson), it runs that workload afresh and says so. `notice` can then
speak of both, and the companion can show them together.

### A curve

`qwl_plot` gains a kind, `sweep`: a run's numbers against the values that were swept. For an output that
is a list of numbers it draws one line (several outputs, such as Z and X, in one picture); for a list of
counts it draws the share of one outcome. Like a histogram it can be given the series instead of a run, so
that a second series, such as the averages worked out from earlier counts, can be drawn beside the first.
It is useful outside a course, and it is an item of its own.

Built (item 5), as designed and with this besides. The values swept are read from the run's own workload,
where its task binds one range or one list, and are written as multiples of pi where they are. Where they
cannot be read (two parameters swept together, a range only known when the workload runs), the points are
numbered and the result says why; `x` gives them. For counts, `outcome` names the outcome whose share is
drawn, `1` where there is one bit. A sweep on a grid is not drawn. QWL's rules for working with the person
say to show any sweep this way, in a course or out of one.

A sweep's result is shown as that picture and a table. The table of a sweep of counts has a column for the
step from each value to the next.

### Rules for teaching, added

To `src/qwl/data/teaching.md`:

* a choice is shown as the script has it, with no explanation under it;
* after a wrong click, the follow-up is a smaller question answered in the student's own words, and the
  choice they then name is the one reported;
* a number that is judged is said with the window it had to fall in;
* a sweep is shown as its curve and its table;
* a circuit is never shown as its document alone (first written as "the drawing of a student's circuit is
  shown when the circuit changed", and widened after the owner's lessons).

### Rules for writing a lesson

For the guide "Writing a course", and followed by lessons 3 to 6. Lessons 1 and 2 are brought into line
with them.

* **The first request of a new kind is given.** A request that needs words the student has never put in a
  request (a parameter, an estimate) is `wording: given`. The next of its kind is a small change to one
  they have sent, and is theirs to word.
* **A goal names what to ask for.** It leaves out only the one thing the student is meant to think of,
  such as the measurement in lesson 2.
* **One new word at a time, beside what it names.** A rule comes with one worked example.
* **A check runs forwards before one runs backwards.**
* **A challenge says what to use**: the result or the picture the answer can be read from, and the form of
  the request where that is new.
* **A number has a window**, chosen as "The window and chance" says.

### Format 2

The additions make a new format, `companion: "2"`. It is format 1 with more in it: a script of format 1
becomes one of format 2 by changing that line.

**One script, and one format.** A course's folder has one script, `course.yaml`, and the engine reads
format 2 only. Part 1's script moves to format 2 when the format is built. A session that installs QWL
0.3.10 fetches the course from the main branch and is then told that a newer QWL is needed for it; it does
not go on teaching lessons 1 and 2. The owner, on 2026-12-14: there are no users of the system yet, and
0.3.10 does not have to be supported. Keeping a script for each format in the folder was considered, and
is not needed.

## Order of implementation

Each is a branch and a pull request of its own, with its tests and documents. All are additions, so
they are patch releases.

1. `qwl_draw` draws a circuit that cannot yet be run. **Built.**
2. The script format, its schema and `course check`, with lessons 1 and 2 of Part 1 written in it.
   **Built.**
3. The two tools, the record, the comparison of circuits and the slips. **Built.**
4. The teaching instructions, and the owner's first lessons with the real thing. **Built, and the
   lessons taken** ("The owner's lessons with the companion").
5. `qwl_plot` draws a sweep ("A curve"). **Built.**
6. Format 2: the rule for numbers, a list of rules, `hints` and `beside`, with the schema, the check of a
   course (which warns of a window that chance can miss) and `courses/README.md`. Part 1's script moves to
   format 2, with its lessons as they are. **Built.**
7. The engine: the comparison that follows the task, open angles, a challenge's window, hints on request
   and the earlier run, with the tool's new `hint`. **Built.**
8. The script of all six lessons in format 2, their workloads, the rules for teaching that are added, and
   the guide "Writing a course". **Built.** Then the owner takes lessons 3 to 6 with the real thing, before
   a release. **Begun on 2026-12-15**: the owner's findings are in "The owner's lessons with the
   companion"; lessons 5 and 6 were rewritten after them and are to be taken again.

Items 5 to 7 leave lessons 1 and 2 as they are taught today. Item 8 is where a student first sees a
change. From item 6, a session needs the QWL of the main branch, or the release that follows, to take the
course.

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
  lesson 3 is a sweep, and lesson 4 goes from a histogram to one number. *Designed, as format 2: "Lessons
  3 to 6", above.* The other three here are still open.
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
* **A rule is checked in its own terms** (item 6). A rule that is not well formed is told as what it is
  (a rule about counts, or about a number, or a list of them), not as a step that fits no schema. A rule
  cannot be about counts and about a number at once: two rules go in a list. `beside` has to name an
  experiment that comes earlier in the course. `hints` can be carried by a check as well.
* **The engine says how to show each kind of result** (item 7): counts as a histogram, a sweep as a curve
  with its table, a number as itself. Until then every run was shown as a histogram.
* **A window is told for one number only** (item 7). A challenge whose rule is about a sweep, or about
  counts, is not told what passes; the rule's number is in the goal only when it is one number.
* **A hint asked for at a prediction is declined** (item 7): any answer moves on, and the run is the answer.
* **A wrong click is followed by a smaller question in the student's words** (item 7), as an instruction of
  the step, before the rules for teaching say it in general (item 8).
* **An estimate step can change the question and leave the circuit alone** (item 8). The check of a course
  refused an experiment whose circuit is the one it starts from. Lesson 5's first experiment is that: the
  dial's circuit, asked X as well as Z. The check now passes it where the questions differ.
* **Lesson 4's exact averages are not drawn beside the student's counts by the engine** (item 8). The engine
  gives the earlier run, and the lesson's `notice` says what to work out from it; the companion does the
  sum and draws the crosses.
* **Lesson 6 has two typed checks and four experiments** (item 8), one more of each than its outline: the
  glove pair is asked X before the Bell pair is, so that the Bell pair's result has something to differ
  from.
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

**Lessons 3 to 6**, by the owner on 2026-12-14.

* The student asks for the circuit always, and in an `estimate` step for the question as well. The sweep's
  values and the shots are the lesson's.
* One circuit to a step. The reading course's documents with several circuits are split.
* A picture of a curve is added to `qwl_plot`, as an item of its own, before the lessons.
* Lesson 6's challenge is the pair whose ZZ score is −1. The circuit with an X before the H is an aside.
* Lessons 3 and 4 were tried by hand before anything was built ("Lessons 3 and 4, tried by hand").
* A challenge on a number states the window that passes.
* The first request of a new kind is given, a goal names what to ask for, a student can ask for a hint,
  and a check runs forwards before backwards: the changes with which lesson 4 was played a second time.
* One script in a course's folder, in format 2. QWL 0.3.10 is not supported once the format is built:
  there are no users yet ("Format 2").

## Where this stands

Written on 2026-12-15, at the release of QWL 0.3.11.

**What worked.** The engine keeps a student's place, hands out one step at a time and holds a step until
it is done. It judges circuits, choices and runs, and gives nothing ahead of the step in hand. The check of
a course holds a script to the simulator. None of the owner's findings was about these.

**What did not.** The findings fall into three kinds.

* **The lessons.** Four of the six were written without being played first, and two had to be rewritten
  after a student took them. That is a fault of how they were written, and "Writing a course" has what was
  learned.
* **Claude speaks the lesson, and does not always speak all of it.** A right prediction was not called
  right; a circuit was shown as its document alone; a paragraph the next step needed was announced and
  never said. Each was answered with a firmer instruction, and the last with a list of the reply's parts
  in order. The owner met the fault again after the first of those fixes. Whether the list holds has not
  been seen in a session.
* **A conversation scrolls.** A circuit or a table a step leans on is out of sight by the time it is
  needed, so the engine now has it shown again each time, which makes each reply longer.

**Not known.** Whether Claude follows a reply's parts in order; how lessons 5 and 6 read to a student as
rewritten; how long a lesson takes with everything shown again.

**What is being considered.** The second and third kinds have one root: the lesson is re-voiced by a model
into a conversation. A lesson shown as a page beside the conversation would say its words exactly, keep
the circuit in view, and answer a click at once, with Claude there to build circuits from requests, give
hints and answer questions. The same script and engine could drive it. The owner also raised the standards
for packaged courses (SCORM, and its successors xAPI, cmi5 and LTI): those are for launching a course from
a learning management system and reporting progress to it, which is a separate question from how a lesson
is presented, and would matter if the courses are to be taken and tracked there. Nothing is decided,
including who the students are and where they will take a course.
