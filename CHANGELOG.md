# Changelog

Changes to QWL, newest first. The language version (`qwl: "0.3"`) is unchanged by every release
listed here: documents that were valid stay valid. A release is a tag `vX.Y.Z` on `main`, and
`INSTALL.md` installs the latest one.

## Unreleased

Nothing yet.

## 0.3.11 (2026-12-15)

### The release

* Version 0.3.11. `INSTALL.md` installs tag `v0.3.11`, and the web service's pins move to qwl 0.3.11.
* **The course companion is experimental, and this release does not say otherwise.** It has all six
  lessons of Part 1 and what came of the owner taking them, and it is released to leave the repository in
  a consistent state, not because those lessons went well: they did not. Claude has summed up or left out
  parts of a lesson; the last fix for that, a reply given as parts in order, has not been seen in a
  session; and lessons 5 and 6 have not been taken by a student since they were rewritten. A different way
  of presenting a lesson is being considered. `courses/README.md` and the last section of
  `design/course-companion.md` say where it stands.
* **To take the course, a session needs this version.** The course is fetched from the main branch, and its
  script is now in a format that 0.3.10 does not read: a session on 0.3.10 is told that a newer QWL is
  needed.
* The setup script of `INSTALL.md` has no new step since 0.3.10, so changing `QWL_REF` is enough there. A
  script from before 0.3.10 has no step that fetches the course: replace the whole script, as "Updating
  QWL" says. There are no new domains.
* What is new outside the course: `qwl_plot` draws a sweep as a curve.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.10 must be made again. Other codes and templates are unaffected.

### The course companion: lessons 3 to 6 are designed

* `design/course-companion.md` has the design of lessons 3 to 6 of Part 1, after lessons 3 and 4 were tried
  by hand: the four lessons, a rule for what a run shows when it is a number or a sweep, a comparison that
  takes in the question an `estimate` asks, hints a student can ask for, a picture of a curve for
  `qwl_plot`, and rules for writing a lesson. The sections below are that design as it was built. Its
  additions are a new format of a course's script, which QWL 0.3.10 does not read.

### A sweep as a curve

* `qwl_plot` has a new kind, `sweep`: the numbers of a sweep against the values that were swept, as a
  curve. From a finished run it draws every output that is a list of numbers in one picture (the
  expectation values of Z and of X, say), or the one named by `output`; for an output that is a list of
  counts it draws the share of the shots that gave `outcome` (`1` for one bit). The values swept are read
  from the run's own workload, a range or a list, and written as multiples of pi where they are
  (`π/8`, `3π/4`). `series` gives numbers to draw instead of a run, or beside one as crosses, such as
  averages worked out from earlier counts; `x` gives the values swept where the run's cannot be read, and
  without them the points are numbered. The result has the numbers and the values as written, for a table.
  It is QWL's own picture, drawn with matplotlib; the other kinds are Qiskit's. A sweep on a grid is not drawn.
* QWL's rules for working with the person, which the server's instructions, the skill and a session's
  `CLAUDE.md` carry, say to show what a sweep gave as this curve with a table under it. The grouped bars of
  `histogram` for a sweep's counts are unchanged.
* This is item 5 of the course companion's order of work (`design/course-companion.md`), and it is useful
  outside a course. No approval code changes.

### A course's script: format 2

* A course's script is now written in format 2 (`companion: "2"`), which is format 1 with more in it.
  **Format 1 is no longer read:** a script that says `companion: "1"` is refused with the line to change.
  Part 1's script moves to format 2 with its two lessons as they were. A session that installs QWL 0.3.10
  fetches Part 1 from the main branch and is told that a newer QWL is needed for it; there are no users
  yet, and 0.3.10 is not supported for the course.
* **What a run shows can be a number.** `shows` and a challenge's `passes_when` have a second rule, `near`
  with `within`, for an output that is a number, or for a sweep a list of numbers with one `near` for each
  value. With `share_of`, the number is the share of the shots that gave one outcome, for counts or a
  sweep's list of counts. A step can give a list of rules, and then all of them hold. The rule for counts
  is unchanged.
* **`hints`** on an experiment, a check or a challenge: smaller steps for a student who asks for one.
  **`beside`** on an experiment: an earlier experiment whose run is shown again with the new one. The check
  reads both; the two tools use them from the next item on.
* `qwl course check` holds numbers and sweeps to the ideal simulator as it holds counts, and notes a rule
  about a share of the shots whose `within` is under three times what chance alone moves it, since a right
  answer would then fail now and then. A rule that is not well formed is told in its own terms.
* The schema file is `schema/companion-2.schema.json`; `schema/companion-1.schema.json` is gone.
  `courses/README.md` describes the format. This is item 6 of the course companion's order of work.

### The companion's engine: angles, questions, hints and numbers

* **An experiment that estimates.** Where a lesson's workload estimates, the student asks for the question
  as well as the circuit, and `qwl_course_step` compares both: the observables as what they are, whatever
  they are called. A measurement left at the end of the circuit is set aside, since QWL estimates such a
  circuit all the same. The engine can say that a document counts answers where the lesson estimates, that
  it asks no question yet, or that it asks other questions than the lesson's.
* **Angles.** An angle left open is the same angle whatever it is called; before, a circuit whose open angle
  was named otherwise than the lesson's was told as different. A fixed angle where the lesson's is open, the
  other way round, and another value of a fixed angle are each said in words that do not give the lesson's
  angle away. A fixed angle is compared by its value.
* **Hints on request.** `qwl_course_step` has a new input, `hint`: the student asked for one. The engine
  hands out the step's own hints one at a time and keeps count; asking is not a try. With none left, or none
  written, Claude gives a smaller step of its own. A step in the student's own words, and a challenge, say
  that a hint can be asked for.
* **A challenge on a number says what passes.** With the goal the student is told the window ("55% to 65%"),
  and each try is answered with the number the run gave beside it. A try that changes the task alone, such
  as one angle in place of nine, is said to have left the circuit as it was.
* **The earlier run.** An experiment with `beside` is given the run of the earlier experiment it names: the
  student's own, from the record, or a fresh run where this session has none of theirs.
* **How a result is shown follows what it is**: counts as a histogram, a sweep as the curve of `qwl_plot`
  with its table, a number as itself.
* After a wrong click on a check, the same choices are not shown again at once: the student is asked a
  smaller question, to answer in their own words.
* Lessons 1 and 2 are taught as before, except that their own-worded steps now offer a hint. This is item 7
  of the course companion's order of work; the lessons that use it are item 8. No approval code changes.

### Part 1 of the course: all six lessons

* **Lessons 3 to 6 are written** (`courses/foundations/`): "A dial, not a switch" (an angle, a sweep and its
  curve), "From a histogram to one number" (an average, and `estimate`), "A second question to ask a
  qubit" (the X question, the uncertainty principle, and a measurement that changes a qubit) and "Is it
  really entangled?" (an ordinary pair and a Bell pair, told apart by an H gate on each qubit). Fourteen
  workloads come with them; three are the reading course's own.
* **Lessons 1 and 2 gain hints** for every step a student words or works out. Their steps are otherwise as
  they were.
* **The rules for teaching** (`src/qwl/data/teaching.md`) gain what the trial of lessons 3 and 4 showed: a
  choice is shown in the script's words alone; after a wrong click the student is asked a smaller question
  in their own words; a hint asked for comes from the tool; a sweep is shown as a curve with its table; a
  number that is judged is said with what it had to fall in.
* **A guide, `courses/writing-a-course.md`**: what to put in each kind of step, rules for writing a
  lesson, how to choose a number's window, and how to take a lesson by hand before it is released.
* `qwl course check` passes an experiment that estimates and starts from a workload with the same circuit,
  where the questions asked differ: the change a student makes is then to the question.
* This is item 8 of the course companion's order of work. The owner took lessons 3 to 6 with the real thing
  after it; the next section has what that showed.

### What the owner's lessons 3 to 6 showed

* **A step that starts from an earlier circuit shows that circuit again.** Such a step said "the circuit on
  screen", and the circuit was some way up the conversation, or in an earlier lesson. `qwl_course` and
  `qwl_course_step` now tell Claude to show the starting circuit, as its document and its drawing, before
  the goal, and the lessons say "the circuit shown above".
* **A reply opens with the verdict.** A right prediction had been followed by its curve and never called
  right. Whatever of the student's is judged, a prediction, a choice, a typed answer or a try at a challenge,
  the reply now begins with the verdict, in bold, on a line of its own, before any picture or table. The
  tools give the sentence as `open_with` where the engine knows it ("Your prediction was right: ...", "Not
  that one: ...", "That reaches the goal."), and the rules for teaching say it for every step. The rule that
  a prediction is "not corrected" now says what it meant: no hint before the run, and a plain word after it.
* **A circuit is never shown as its document alone.** A step that started from an earlier circuit had shown
  it as YAML with no drawing, which is hard to picture. Whenever a circuit's document is shown, or a student
  is asked to look at a circuit, change it or start from it, its drawing is shown too, and first where the
  step starts from it. That holds for a circuit seen before and for a try that left the circuit as it was.
* **A step shows what it leans on.** A check had pointed at "your table of averages" from three steps
  before, which had scrolled away. A course's script has a new key, `recall`, on an experiment, a check or
  a challenge: the workload, or the list of workloads, whose circuit and run the step leans on. The tools
  give each with the step and tell Claude to show it before the question, as its drawing and its result.
  An earlier experiment's is the student's own run, or a fresh one where the session has none; any other
  workload of the course is run for the step, so a lesson can show a circuit the student has not built.
* **Lessons 5 and 6 are rewritten.** The owner found lesson 6 "really hard to follow": it cited lesson 5
  where it should have shown a fact, spoke in shorthand of the author's, and asked for a circuit of four
  parts from scratch. Lesson 6 was redrafted, played by hand with the owner, and both lessons were then
  read cold by a fresh reader given only what a student is shown. Lesson 5 now opens with the X question
  as something a circuit does, and runs the fact its last check rests on (a qubit measured twice gives the
  same answer twice). Lesson 6 shows its ordinary pair as two circuits and a toss, has the student add
  the same H gates to it and to the Bell pair, and ends with questions about a box that hands over only
  results. Its second half, the scores ZZ and XX, is taken out and kept as an aside.
* **The tools give a reply as parts in order.** With the first fixes in, a typed answer that was right was
  still not called right, and a paragraph of the lesson was announced ("next comes a short lesson on the X
  gate") and never said. Each answer of `qwl_course` and `qwl_course_step` now has `reply`: the parts of
  Claude's reply in order, with the lesson's own words in it, from the verdict to the next question. The
  engine writes the opening sentence for a typed answer as it does for the rest ("Yes, that is right.").
  The rules for teaching say to build the reply from that list and to leave no part out.
* **`qwl course check` notes two things a student trips on**: a step whose words name another lesson while
  the step shows nothing of it, and more than 130 words said before one step. They are notes, not errors.
* **The guide to writing a course has eleven rules**, four of them new: show a fact and do not cite a
  lesson; say it in the words of what the student did, with one word for one thing; one change at a time,
  to a circuit that is shown; and do not conclude more than was run. It also describes a cold read to do
  before a student's time is spent.
* The schema file and `courses/README.md` have the new key and the notes.

## 0.3.10 (2026-12-14)

### The release

* Version 0.3.10. `INSTALL.md` installs tag `v0.3.10`, and the web service's pins move to qwl 0.3.10.
* `INSTALL.md`'s setup script has a new step, which fetches Part 1 of the course for the course companion.
  Changing `QWL_REF` alone does not add it: replace the whole setup script with the one in `INSTALL.md`, as
  "Updating QWL" says. There are no new domains.
* What is new, in a line: say "Start the Foundations course" in a session, and Claude takes you through the
  course one step at a time. The first two lessons are written.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.9 must be made again. Other codes and templates are unaffected.

### A course companion: the design

* A design, `design/course-companion.md`: a companion that takes a student through a course one
  step at a time in a Claude Code session, with the server holding the student's place and judging circuits
  and results. Its decisions are made; the first item of its order of work is the one below.

### A circuit that cannot be run yet can be drawn

* `qwl_draw` and `qwl draw` draw the circuits of a document that is not valid, where the circuits themselves are
  sound: a document with no task yet, or one whose task is refused, such as a `sample` of a circuit that
  measures nothing. Before, such a document had no drawing, only its errors. The tool's result then has
  `valid: false`, the errors, the drawings (and pictures, with `image`), `drawn` saying that the document cannot
  be run yet, and a `next` that says to tell the person so. The command prints the drawings, then what keeps the
  document from running, with exit status 1. Where a circuit is at fault, the answer is the errors, as before.
  A valid document is answered exactly as before.
* The circuits are checked by themselves for this, with the document's inputs, target and requirements. The
  validator and the generated script are unchanged, so no approval code changes.
* `SPEC.md`'s row for `qwl draw` also gains `--image` and `--style`, which it had lacked since 0.3.2 and 0.3.3.
  A test covers the tool, the server and the command (607 tests).

### A course's script, and the check of a course

* A course for the companion is a folder: `course.yaml`, its script, and `workloads/`. The script is lessons made
  of steps of four kinds: `tell`, `experiment` (the student asks for a circuit, sees it, predicts, and it is
  run), `check` (clickable, or typed and judged against a rule) and `challenge` (a result to reach), with
  `asides` to draw on. `courses/README.md` describes the format, and `schema/companion-1.schema.json` is its
  JSON Schema.
* `qwl course check FOLDER` checks a course: the script is well formed, every workload it names validates, an
  experiment that starts from another circuit builds a different one, each experiment's run on the ideal
  simulator shows what the script says it shows, and each challenge's solution passes while the circuit it
  starts from does not. It contacts nobody, and its simulations leave no run behind. `--json` gives the result
  as data, and `qwl course schema` prints the schema.
* A course with code is checked only when told to. A workload can name Python code or a program to run, and
  checking a course runs its workloads. The check reads the workloads first; where one names code it runs
  nothing, not even an import, and says to read the code and check again with `--allow-code`. A workload that
  calls a service at IBM (`invoke`) is refused either way. Part 1's workloads name no code.
* Part 1's first two lessons are written for the companion, in `courses/foundations/`, with their six
  workloads. Four of them are the reading course's own documents, and a test holds them to that; `tutorials/` is
  unchanged.
* What a run shows is said with a rule of the course's own (`outcomes`, `each_at_least`), not with a workload's
  `expect` as the design first said: an expectation cannot say that an outcome has to appear, or compare one
  count. The design is brought up to date.
* This is item 2 of the companion's order of work; the tools that teach from a course are the next section. The
  language is unchanged, and no approval code changes. Eight tests (615 tests).
* The design gains "What format 1 does not cover yet": a step for a workload that is given, code and all; what
  a run shows beyond counts (a number, a sweep), which lessons 3 and 4 already need; a challenge that changes
  code; and lessons on a real machine.

### Two tools that take a student through a course

* `qwl_course` says which courses can be taught here and how far the student is in each, and for one course
  where the student is and the step in hand, with what to do about it. It changes nothing, and it is how a lesson
  is picked up again in a new session.
* `qwl_course_step` takes one thing about the step in hand and answers with the verdict and, once the step is
  done, the next step: `begin` starts the lesson that is waiting; `document` is the circuit built from the
  student's request (for a challenge, the whole document); `choice` is the one the student picked; `met` says
  whether their typed answer met the step's rule. What is reported has to fit the step in hand, so a step cannot
  be skipped.
* Nothing ahead of the step in hand is given. An experiment's goal is; its document, its question and its
  choices come when the circuit the student asked for is the lesson's, and its outcome and what to notice when
  the student has predicted. A check's answer and a challenge's solution are never given. Tests hold this.
* The engine judges what needs no opinion. Whether a circuit is the lesson's: the same, the same gates on the
  same qubits written another way, or different, with what differs in words. Which choice was right. Whether a
  challenge's run reaches its goal. It runs the circuits itself, on the simulator: an experiment's when the
  prediction is reported and not before, a challenge's when its document is reported.
* Slips are taught once. No measurement, another number of qubits, and control and target the other way round
  are noted in the student's record; the first time the agent is told to ask a question that lets the student
  find it, and after that to name it in a line and offer to put it right. After three tries at a step the
  instruction says more, so that nobody is held at a step for good.
* A student's place is a file on the session's machine, under QWL's home (`course-records/COURSE.json`;
  `QWL_COURSE_RECORDS` names another folder), written at every change, so a server that restarts in the middle
  of a step comes back to that step. Where a course's script has changed since, the lesson in hand starts again.
  (It was first a file in the student's repository: see "What the owner's lessons with the companion showed".)
* Courses are found in the folders `QWL_COURSES` names, or else in `courses/` where the server runs and in
  `~/.qwl/courses`. One whose script is not sound is listed with the reason and not taught. So is one whose
  workloads name code or a program to run, unless the server was started with the new `qwl mcp
  --allow-course-code`.
* Both tools are free and contact nobody. The server has fifteen tools (README, AGENTS-SETUP.md, DESIGN.md,
  INSTALL.md's list). `AGENTS-SETUP.md`'s table of tools also gains the row for `qwl_templates`, which it lacked,
  and `DESIGN.md`'s "Ten tools" is brought up to date.
* "Equivalent" is the same gates on the same qubits, not the same ideal state as the design first had it: a
  circuit with no gate at all prepares the state that two H gates prepare. The design is brought up to date,
  with the other things that changed while this was built.
* This is item 3 of the companion's order of work; the rules for teaching and a session's way to fetch a course
  are the next section. The language is unchanged, and no approval code changes. Six tests, in which a scripted
  student takes both lessons through the tools (621 tests).

### Taking the course in a session

* `INSTALL.md`'s setup script has a new step, which fetches Part 1 of the course into `~/.qwl/courses`, where the
  course tools look. Changing `QWL_REF` alone does not add it: replace the whole setup script with the one in
  `INSTALL.md`, as "Updating QWL" says. The step takes the course from the repository's main branch, apart from
  `QWL_REF`, so a lesson can be corrected without a release of QWL, and it fetches the course's folder only. There
  are no new domains.
* To take the course, say "Start the Foundations course" in a session. In a later session, say where you are:
  "Continue the Foundations course from lesson 2". `INSTALL.md`'s "Where next" and `courses/README.md` say so.
* QWL's rules for working with the person (the server instructions, the skill and `CLAUDE.md`) gain one line:
  when a person asks to take, start or continue a course, call `qwl_course` and take it one step at a time as the
  tools say, and in a course build exactly what the student asked for and report it, without validating,
  repairing or running it first.
* The rules that hold for every step of a course are one file, `src/qwl/data/teaching.md`: one step at a time
  and nothing ahead of it; the lesson's own words; build only what was asked; one question at a time; a
  prediction has no wrong answer; a hint is never the answer; a student's own question is answered in full and
  the open step restated; nothing in a course is approval. The tools give them with the first answer about a
  course, and again when a lesson begins or a student comes back. No skill is installed for them.
* This is item 4 of the companion's order of work. One more test, and the install-guide test holds the new step
  (622 tests).

### What the owner's lessons with the companion showed

* A try at a challenge now shows the student the circuit their change made. In lesson 2, a try that did not
  reach the goal was answered with the histogram, the document and the counts, and no drawing of the circuit:
  the challenge's instructions asked only for the histogram. They now say to show the document and its drawing
  first, then the run, whether the try reaches the goal, falls short, or cannot be run. The rules for teaching
  say it for every step: whenever a request of the student's has made or changed a circuit, show them that
  circuit before anything is said about it or its run.
* A student's place is no longer a file in their repository. It changed at every step, so every step left a
  change to commit: the session's stop hook told Claude to commit and push it, auto mode blocked that, and the
  person was asked to allow it, at every step of a lesson. And a commit on one session's branch is not what the
  next session starts from. The place is now kept under QWL's home on the session's machine, for as long as the
  session lasts, and nothing is committed.
* Across sessions a student comes back by lesson. "Continue the Foundations course from lesson 2" begins
  lesson 2: `qwl_course_step` takes `lesson`, a lesson's number or id, with `begin`, and begins that lesson from
  its start, taking the lessons before it as done on the student's word. The same call goes back to a lesson or
  takes one again, which before took writing the record by hand. The place inside a lesson and the slips met do
  not carry over between sessions. The tool's description and the rules for teaching say that naming a lesson
  is for when the student asks, never to get past a step.

## 0.3.9 (2026-12-11)

### The release

* Version 0.3.9. `INSTALL.md` installs tag `v0.3.9`, and the web service's pins move to qwl 0.3.9.
* To update, follow "Updating QWL" in `INSTALL.md`, which now says to replace the whole setup script and to
  compare the allowed domains. This release changes only the script's `QWL_REF` line, and adds no domains.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.8 must be made again. Other codes and templates are unaffected.

### Managed-workflow wheels from the install guide's setup

* A managed workflow that needs a package IBM's environment lacks can be planned from an install made with
  `uv tool install`, as `INSTALL.md`'s is. QWL fetches such wheels with pip, and that install gave it a Python
  without one: `qwl plan`, `qwl compile` and `qwl deploy` refused every such package as having "no wheel for
  IBM's managed environment", with advice to build one. The `ibm` and `hpc` installs now include `pip`, and
  where pip is still missing the refusal says so once, with how to install it. Workflows that need no wheel
  were not affected, and the fix itself changes no approval code. A test checks both (606 tests).

### Updating QWL takes the whole script and the domains

* `INSTALL.md`'s "Updating QWL" says to replace the whole setup script with the guide's and to compare the
  allowed domains with its list, not to change the `QWL_REF` line alone: releases 0.3.4 and 0.3.5 added steps to
  the script, and 0.3.6 and 0.3.8 added domains, which a changed `QWL_REF` does not bring. A test holds the
  section to this.

### The commands the documents show

* `service/README.md` and `HANDOFF.md` wrote `qwl runs --keep N`, which the command line refuses; the command is
  `qwl runs prune --keep N`. A new test checks that every `qwl` command the documents show is one the command
  line has (605 tests).

### The qwl-socratic-tutor skill is removed

* The `qwl-socratic-tutor` skill (`skill/qwl-socratic-tutor/`) is removed. It remains in tags `v0.3.0` to
  `v0.3.8`.

## 0.3.8 (2026-12-11)

### The release

* Version 0.3.8. `INSTALL.md` installs tag `v0.3.8`, and the web service's pins move to qwl 0.3.8.
* `INSTALL.md`'s Step 1 lists two more allowed domains: `github.com` and `quantum-advantage-tracker.github.io`.
  Changing `QWL_REF` does not add them: add them yourself in your environment's **Network access**, under
  **Allowed domains**. Without them QWL still works; Claude cannot read the Quantum Advantage Tracker.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.7 must be made again. Other codes and templates are unaffected.

### What each quantum computer is

* `qwl_backends` gives each machine's processor (family and revision, such as Heron r2), its native two-qubit
  gate, its speed (CLOPS), whether it runs dynamic circuits and since when it has been online, all read from the
  machine's configuration with no further question to IBM. With `details: true` it adds the medians of each
  machine's latest calibration (two-qubit gate error, readout error, T1, T2) and when it was calibrated, which
  takes one more question to IBM per machine.
* A plan's `queue` names the machine's processor, and the rules show it in the plan's table (`ibm_fez (Heron r2)`).
* QWL's rules say to give each machine's processor when listing them, and, when the person asks for details or
  help choosing, to weigh the machines against the workload (two-qubit error, dynamic circuits, qubits, queue),
  recommend one with the reason and leave the choice to the person.

### The Quantum Advantage Tracker

* QWL's rules for working with the person (the server instructions, the skill and `CLAUDE.md`) point Claude to the
  Quantum Advantage Tracker (quantum-advantage-tracker.github.io), the community project started by IBM, when the
  person asks about quantum advantage, utility-scale or frontier experiments, or what is worth trying on a real
  quantum computer. Claude reads the tracker's data from its GitHub repository (a read-only shallow clone), gives
  links to the site's pages, says each entry's status (open, superseded by a classical result, or verified) and
  names it, and chooses entries by what the person is exploring. A tracker model can be tried as a QWL workload
  from its OpenQASM file; a run on a quantum computer needs a plan and approval like any other.
* `INSTALL.md`'s Step 1 lists two more allowed domains, `github.com` (for the clone) and
  `quantum-advantage-tracker.github.io`. Changing `QWL_REF` does not add them: add them in your environment's
  **Network access**.

## 0.3.7 (2026-12-11)

### The release

* Version 0.3.7. `INSTALL.md` installs tag `v0.3.7`, and the web service's pins move to qwl 0.3.7.
* To update, change `QWL_REF` to `v0.3.7` in your setup script; there are no new domains or setup steps.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.6 must be made again. Other codes and templates are unaffected.

### The Qiskit code behind a workload

* A new tool, `qwl_code`, gives the Qiskit code behind a workload, for reading: a short Python listing that builds
  its circuits, runs its sample and estimate tasks with Qiskit's primitives and prints its outputs, with a comment
  naming the part of the YAML each piece comes from. A Bell state is 26 lines. It is not what QWL runs (QWL's
  generated script also records jobs, resumes and checks approval codes), and the tool runs nothing.
  * The circuit code is QWL's own, so the listing builds the same circuits QWL runs; the tests check this for every
    example and course workload it covers, and run each listing.
  * Every listing has the shape of IBM's documentation: a backend (the Aer simulator, a fake device or an IBM
    machine), `generate_preset_pass_manager` to compile, and qiskit-ibm-runtime's `SamplerV2` and `EstimatorV2`;
    only the backend line changes with the target. With `backend`, the listing is for that IBM machine, and says
    that running it uses QPU time and is not covered by QWL's plan and approval. Seeds, which only make a run
    repeat, are left out.
  * Two course lessons' listings (`average`, `two-questions`) are right but do not run today: qiskit-ibm-runtime
    0.52's local Estimator fails when a qubit's only gate is a swept `ry`. The tests check that they fail only that
    way, so they show when it is fixed.
  * It covers workloads whose tasks sample or estimate, with circuits written as ops or OpenQASM: the six such
    examples and 22 of the course's 24 workloads. Anything else is refused with the reason.
* QWL's rules for working with the person (the server instructions, the skill and `CLAUDE.md`) say to call it when
  the person asks to see the Qiskit code, and to show the code in full as a python code block.
* The server has thirteen tools (README, AGENTS-SETUP.md, DESIGN.md, INSTALL.md's list of tools).

## 0.3.6 (2026-12-10)

### The release

* Version 0.3.6. `INSTALL.md` installs tag `v0.3.6`, and the web service's pins move to qwl 0.3.6.
* `INSTALL.md`'s Step 1 lists three more allowed domains: `www.ibm.com`, `www.youtube.com` and `i.ytimg.com`.
  Changing `QWL_REF` does not add them: add them yourself in your environment's **Network access**, under
  **Allowed domains**. Without them QWL still works; Claude cannot read IBM's blog, check YouTube videos or show
  their thumbnails.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.5 must be made again. Other codes and templates are unaffected.

### Qiskit's histogram is the usual way to show counts

* QWL's rules for working with the person (the server instructions, the skill and `CLAUDE.md`) say to show a
  histogram of counts as `qwl_plot`'s picture (`kind: histogram`), displayed, with the table of counts and
  percentages under it. A Mermaid bar chart is now the fallback, where the client cannot show the picture. The
  rules for outcomes that never occurred (0, up to 4 qubits) and for the 16 most frequent (from 6 qubits) apply to
  the table and to a Mermaid chart. The skill's step 5 and `qwl_plot`'s description say the same.
* `qwl_plot`'s histogram is Qiskit's own `plot_histogram`, as Qiskit draws it: the outcomes that occurred, in
  binary order, with their counts on the bars, and no title. Past 32 outcomes it uses Qiskit's `number_to_keep`:
  the 16 most frequent, and the others together as 'rest'; the result then has `kept: 16` and a `note` saying so.
  The result gives `outcomes`, how many occurred.
* A sweep's list of counts (such as `examples/02-sweep.qwl.yaml`'s `histograms`) is drawn as Qiskit draws a list:
  grouped bars, with a legend naming each point (`point 0`, `point 1`, ...). It was refused before.

### The install guide's allowed domains

* `INSTALL.md`'s Step 1 lists three more domains to allow, `www.ibm.com`, `www.youtube.com` and `i.ytimg.com`, so
  that Claude can read IBM's Quantum blog and announcements (asked what is new in Qiskit, for instance), find
  Qiskit's videos and show their thumbnails.
* `INSTALL.md`'s list of tools names `plot`, left out in 0.3.5.
  QWL itself still needs only the first four.
* QWL's rule on learning resources (the server instructions, the skill and `CLAUDE.md`) says where to look for
  videos: IBM Quantum Learning first, then the Qiskit channel on YouTube. For the videos it recommends first (up
  to three), Claude shows one picture of their thumbnails side by side, numbered, with the numbered list of
  linked titles and descriptions right under it. (Thumbnails interleaved with entries did not work: between two
  pictures Claude wrote progress notes, which show no link.)
* `qwl_plot` has a new kind, `videos`: one to three videos, each a title and a YouTube video ID (its thumbnail is
  downloaded from `i.ytimg.com`) or a thumbnail file, drawn side by side and numbered in the order given.
  Before recommending a YouTube video, Claude confirms its title and channel through YouTube's oEmbed address
  (a playlist's videos through its feed), both on `www.youtube.com`, and leaves out what it could not confirm.

## 0.3.5 (2026-12-10)

### The release

* Version 0.3.5. `INSTALL.md` installs tag `v0.3.5`, and the web service's pins move to qwl 0.3.5.
* `INSTALL.md`'s setup script has a new line, which installs Graphviz for machine maps. Changing `QWL_REF` alone
  does not add it: replace the whole setup script with the one in `INSTALL.md`.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.4 must be made again. Other codes and templates are unaffected.

### Qiskit's pictures of states, counts and machines

* A new tool, `qwl_plot`, draws one of Qiskit's pictures as a PNG file under the QWL home (`drawings/`) and
  returns its path in `image`, with a `next` that says to show it displayed, as `qwl_draw` does. Its `kind` is:
  * of the ideal state a workload's circuit prepares, its final measurements left out: `bloch` (Bloch spheres,
    up to 8 qubits), `qsphere` (up to 6), `city`, `hinton` or `paulivec` (up to 4). Beyond these sizes it refuses
    and says what suits a larger circuit. A circuit with parameters that have no values, or one that measures,
    resets or branches before its end, is refused with the reason. With `bloch`, the result names the qubits
    that are entangled, whose spheres show a short arrow or none, and suggests the Q-sphere or the state city.
  * `histogram`: Qiskit's histogram of a finished run's counts (`run_id`, and `output` where the run has several
    outputs with counts) or of `counts` given. The outcomes are in binary order; past 32 outcomes, the 16 most
    frequent and the rest together. A Mermaid chart stays the usual way to show counts.
  * `gate_map` or `error_map` of a machine: an IBM machine, read from IBM by a new read-only question
    (`python -m qwl.ibm map`, in its own process; nothing is submitted), or a fake device from
    qiskit-ibm-runtime, by its name (`fake_manila`) or class (`FakeManilaV2`), offline.
* The `ideal`, `ibm` and `hpc` installs gain `seaborn`, which Qiskit's Q-sphere and error map need.
* Machine maps need the Graphviz programs, a system package that pip cannot install. `INSTALL.md`'s setup script
  has a new line that installs it with `apt-get`; where Graphviz is missing, `qwl_plot` says how to install it.
  Replace the whole setup script with the one in `INSTALL.md` to have it.
* QWL's rules for working with the person (the server instructions, the skill and `CLAUDE.md`) say to call
  `qwl_plot` when the person asks for one of these pictures, and that a Mermaid chart stays the usual histogram.
* `AGENTS-SETUP.md` lists `qwl_plot` among the tools; the server now has twelve tools (README, AGENTS-SETUP.md,
  DESIGN.md).

### American spelling

* QWL's text uses American spelling: color, behavior, optimizer, analyzed, labeled, misspelled and the rest, in the
  tool descriptions and messages, the skills, the documents, the tutorials, the demo pages and the tests.
  "Cancelled" stays, as IBM spells a job's status. Left as they were, so that no approval code or template
  changes: the example library (`examples/lib/`) and the service's `analysis.py`, whose contents approval codes
  cover, and the task name `analyse` in the service's `bell-demo-direct` workload. Comments in the example
  workloads changed, which approval codes do not cover.

## 0.3.4 (2026-12-10)

### The release

* Version 0.3.4. `INSTALL.md` installs tag `v0.3.4`, and the web service's pins move to qwl 0.3.4.
* `INSTALL.md`'s setup script has a new step, which appends QWL's rules for working with the person to
  `~/.claude/CLAUDE.md`. Changing `QWL_REF` alone does not add it: replace the whole setup script with the one in
  `INSTALL.md`.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.3 must be made again. Other codes and templates are unaffected.

### Circuit pictures as PNG, so they show in the conversation

* The server instructions and the skill's step 5 ask `qwl_draw` for `image: png`, not `svg`, and the tool lists
  `png` first. In Claude Code on the web, a PNG sent to be displayed appears in the conversation, while an SVG
  sent the same way appears only as a file card to click. SVG stays available.

### The rules for working with the person reach Claude

* In Claude Code on the web, the server's instructions did not reach Claude (a session asked to quote them had
  none), so the rules on following up, explaining, resources and formatting were not applied. They now live in
  one file, `src/qwl/data/working-with-the-person.md`, which the server reads for its instructions, the skill
  carries as "Working with the person", and `INSTALL.md`'s setup script appends to `~/.claude/CLAUDE.md`, which
  Claude Code reads at the start of every session. A test keeps the server and the skill word for word the same.

### Answers formatted to be quick to read

* The server instructions gain a rule on formatting, with Markdown in the conversation: lead with the answer and
  bold the key number; plain sentences for a simple question; always a small table for a plan before approval;
  always a Mermaid bar chart (`xychart-beta`) with a table of counts for a histogram, bitstrings in natural
  binary order unless the person asks otherwise (zero-count outcomes shown up to 4 qubits; from 6 qubits the 16
  most frequent); otherwise tables for comparisons and short lists for steps and expectations. The skill's step 5
  points to it. Mermaid bar charts were confirmed to render in Claude Code on the web.
* Mathematics is written as LaTeX (`$...$` inline, `$$...$$` for a display): states, expectation values and
  formulas, rather than Unicode approximations. Confirmed to render in Claude Code on the web.
  There, a short inline formula without LaTeX notation (`$XX$`, `$(+1, +1)$`) can be left as text with its dollar
  signs, so the rule says to use `$...$` only for notation that needs LaTeX, and to write plain numbers, signs and
  pairs as ordinary text.

### Checking a waiting run every minute

* A waiting run is checked once a minute, so a finished job is reported about a minute after it ends. The one
  exception: while the job is still queued and more than 20 jobs were waiting on the machine when it was
  planned, every 10 minutes, then every minute once it runs. IBM's client gives no place in the queue or start
  time, so the plan's queue length is the measure. This replaces the backing-off spacing (3, 5, 10, 20 minutes,
  then hourly) in the server instructions and in `qwl_submit`'s and `qwl_collect`'s `next`.
* A plan keeps the queue length it saw with its saved circuits, and the run it approves records it as
  `pending_jobs_at_plan`. The approval code does not cover it.

## 0.3.3 (2026-12-10)

### The release

* Version 0.3.3. `INSTALL.md` installs tag `v0.3.3`, and the web service's pins move to qwl 0.3.3.
* Approval codes: a managed workflow's code covers its generated entrypoint, which names the QWL version, so
  plans of managed workflows made with 0.3.2 must be made again. Other codes and templates are unaffected.

### Circuit pictures shown, not attached

* The server instructions, `qwl_draw`'s description and its `next`, and the skill's step 5 say to show a circuit
  picture displayed (in the conversation or a side panel) rather than as an attachment to open. In a test in
  Claude Code on the web, the picture came as a file card the person had to click.
* Circuit pictures are black and white by default (Qiskit's `bw` style). `qwl_draw` takes `style: color` for
  Qiskit's colored drawing, and `qwl draw --image svg --style color` does the same on the command line.

## 0.3.2 (2026-12-10)

### The release

* Version 0.3.2. `INSTALL.md` installs tag `v0.3.2`, and the web service's pins move to qwl 0.3.2. Its image
  now also installs matplotlib and pylatexenc, with `qwl[ibm]`.
* Approval codes: as with every version, a managed workflow's code covers its generated entrypoint, which names
  the QWL version, so plans of managed workflows made with 0.3.1 must be made again. Other codes and templates
  are unaffected.

### Pictures instead of text drawings

* `qwl_draw` takes `image` (`svg` or `png`): besides the text drawing, it saves a picture of each circuit, drawn
  by Qiskit's matplotlib drawer, under the QWL home (`drawings/`), and returns the paths in `images`, with a
  `next` that says to show the person the file. `qwl draw --image svg` does the same on the command line, in the
  current directory. The `ideal`, `ibm` and `hpc` installs gain `matplotlib` and `pylatexenc` for it; where they
  are missing, the text drawing is returned with `images_unavailable` saying why.
* The server instructions' rule on explaining now asks for one picture: for a circuit, `qwl_draw`'s picture, shown
  as a file where the client can show files; for a flow or a process, a small Mermaid diagram where the client
  renders Mermaid; plain-text drawings only where neither works. The skill's step 5 says the same for circuits.

## 0.3.1 (2026-12-10)

### The release

* Version 0.3.1. `INSTALL.md` installs tag `v0.3.1`, and the web service's pins (`service/pyproject.toml`,
  `qwl_service/config.py`, its README) move to qwl 0.3.1 so its image still builds and `/health` still reports
  `pins_match`.
* Approval codes: a managed workflow's code covers its generated entrypoint, whose first line names the QWL
  version, so a plan of a managed workflow made with 0.3.0 gives a different code now: plan it again. Codes
  of other workloads, and of templates, do not depend on the version.

### Following up on a waiting run, explaining, and pointing to resources

* The MCP server's instructions gain "Working with the person": after `qwl_submit`, check the job once with
  `qwl_collect`, and where the environment can schedule a message back into the conversation, schedule further
  checks without being asked, spaced by how long it has waited (under 5 minutes, check again in 3; under 15, in 5;
  under 30, in 10; under an hour, in 20; after that, hourly), say so and how to cancel, and report the
  result; otherwise say when to ask. Explanations and diagrams start simple, in the conversation. Learning
  resources put IBM Quantum documentation and IBM Quantum Learning first, from the live sites, each link opened
  before it is given.
* The `next` of a waiting run is worded for the call that found it. Just submitted (`qwl_submit`, `qwl deploy`):
  check once now, schedule the next check-back where possible and say how to cancel. Found waiting by
  `qwl_collect`: how many minutes since it was submitted, not to call `qwl_collect` again in that turn, and to
  space the next check-back from how long it has waited. Both say never to resubmit a waiting job. Managed
  workflows, at IBM and on the stand-in, are worded the same way. The skill's step 8 says to follow up on your
  own. Approval, never resubmitting and never reading credentials are unchanged.

### One installation guide: INSTALL.md

* `INSTALL.md` is the one installation guide for Claude Code on the web, tested step by step on 2026-12-09:
  a cloud environment with the four IBM domains, a setup script that installs release `v0.3.0` of QWL and
  its skill and starts the MCP server with `--allow-submit`, the IBM variables, and two prompts that check
  the setup and run a Bell pair. A session with a repository gets the server from an untracked `.mcp.json`
  the script writes; a session without one, from `claude mcp add`. No step of the script can stop a session
  from starting.
* Removed: the Grok Bot quick start and its screenshots, the Claude quick start (its setup is in
  `INSTALL.md`, and its notes on safety and on models are there in short), and `AGENTS-SETUP.md`'s
  sections on Grok Bot and on Claude in the cloud, with their starter prompts and records of what was tried.
  Those records stay in `AGENTS-SETUP.md` at tag `v0.3.0`, which `SPEC.md`'s coverage table now cites.
* `AGENTS-SETUP.md` is now for QWL on your own computer and from other agents. The course asks Claude, not
  a Bot, and starts from `INSTALL.md`; lesson 8 describes its result in words in place of the Bot's
  screenshots. The README, `TUTORIAL.md` and `tutorials/README.md` point to `INSTALL.md`.
* Tests: the quick-start prompt test is replaced by one that checks `INSTALL.md` against the package (the
  domains `qwl status` lists, the release it installs, both ways of starting the server, and its links).
* The next day: Step 4 puts the Bell-state prompt after "When all of the above looks right", and
  "Which model to use" recommends the latest Opus model at Medium or High effort.

## 0.3.0 (2026-12-09)

Everything below, tagged `v0.3.0`.

### The portfolio pages: "Audit this run"

* The allocation page's Compare part and the selection page's Choice part end with "Audit this run", from the same
  file as the finance-landscape pages': the course's seven evidence questions answered for the case (or menu), the
  rule and the run on show, the distinction to keep for optimization, and Check 1.7. A changed rule is answered at
  once. A browser test on each page. The allocation server has 71 tests and the selection server 64. HANDOFF.md's
  allocation section now lists the page's teaching as done.

### The portfolio pages: the course's review and its glossary

* The portfolio-allocation page's header opens "Review and glossary": notebook 3's closing "Review across the
  course" (four questions, each answer behind a toggle) and the course glossary's terms that page uses. The
  portfolio-selection page's header opens its own Glossary. Both come from one shared file and look like the
  finance-landscape pages' "Where this fits". A browser test on each page checks it. The allocation server has 70
  tests and the selection server 63.

### The portfolio-allocation page: a sandbox on STDY's two switches

* From the Circuit part, a dialog steps one layer of the circuit on the notebook's smallest example, STDY's one-unit
  and two-unit switches: stages, sliders for γ, β, w and λ, probability bars and amplitude dials for k = 0 to 3, and
  Qiskit's bit order beside the page's, as the finance-landscape page's sandbox does. It names the lowest-scoring k
  and shows the penalty's pull (λ = 0 at w = 0 wants none; 2 wants three). A browser test checks it. The server has
  69 tests.

### The portfolio-allocation page: the notebook's checks, and one worked out on every part

* Notebook 3's 16 "Check your understanding" questions, in its words, each in the part that teaches its idea, and on
  each of the six parts a check worked out from the case on the page (decode the most profitable allowed holding,
  STDY's pair entry of Q for the chosen circuit, the 28 couplings, the 1681 exact averages, what the rules leave of
  the 31, guessing's chance of the exact best). Each follows HANDOFF.md's convention. A browser test checks every
  part. The server has 68 tests.

### The portfolio-allocation page: the capstone, and a pair calculator

* The notebook's capstone (3.9) is a panel in the Rules part: predict first, then lower or raise the cap on STDY and
  GROW (the page's real rule) and read the case before against now (allowed holdings, the best allowed, the best the
  run proposed), the explanation behind a toggle. On the Sector cap case, 2 units to 1 gives 20 → 11 allowed and
  $24 → $20, as the notebook works out, with no new run.
* Tapping a cell of Fig. 2, the QUBO matrix, works out its coefficient as the notebook works the 76a₀a₁ and 104 terms:
  the variance's part and the penalty's, and on the diagonal the profit's too; with fees, the fees' part. A browser
  test checks both. The server has 67 tests.

### The portfolio-allocation page: settings drawn while their part is open

* With the Score part open, Fig. 1 draws the chosen circuit's line of equal score through its lowest-scoring holding
  on the budget, as the portfolio-selection page does for its weights. With the Rules part open, it draws the front
  of the allowed holdings and boxes those that filtering the old budget-only front would miss (the notebook's eight
  against six on the Sector cap case), with a note saying so. A browser test holds each circuit's lowest to the
  model's own. The server has 66 tests.

### The portfolio-allocation page: a tapped holding says how it compares

* The card for a tapped holding adds what the portfolio-selection page's says: whether an allowed holding beats it
  on both net profit and risk, and by how much (or that it is on the allowed front). Fig. 1 rings that holding and
  shades the corner of everything that would beat it. A browser test taps until it finds both kinds. The server has
  65 tests.

### The portfolio-allocation page: the model, in symbols

* The Score part names the model as notebook 3 expands it: the encoding k = a₀ + 2a₁, one asset's variance
  19(a₀ + 2a₁)² = 19a₀ + 76a₁ + 76a₀a₁, the cross term 104 between STDY's and GROW's switches, and the QUBO form with
  M = $57 and V = 2952, beside the score, its penalty and Fig. 2. A browser test holds the numbers to the page's own
  model. The server has 64 tests.

### The portfolio-allocation page: every control says what it does

* The first of the allocation page's teaching items, as the other two demos carry them: every control has a tooltip,
  the editor's buttons included (the case, Simulate, the replay, the machine, the circuit chooser, the comparison's
  seeds, the shots). Its figures already named their axes, and its editor already said what each rule means.
* `server/tests/test_teaching.py` holds the page's teaching tests, starting with this one. The server has 63 tests.

### The demos teach alike: cards, settings drawn, tooltips

* The finance-landscape pages' card for what is tapped in Fig. 1 now sits below the figure, in place of the hint, as
  the portfolio-selection page's does, instead of over a corner of the figure, where it could cover what it spoke of.
  Price and Risk ring the method tapped.
* Price's and Risk's band (how far ordinary sampling's interval reaches at the shots chosen) is drawn while the
  Estimate part is open, as the portfolio-selection page draws its line of equal score while its Score part is open.
  The engine now redraws Fig. 1 when the part changes, and tells a page which part is open.
* Every control on the portfolio-selection page has a tooltip, as on the finance-landscape pages: the presets,
  Simulate, the machine, the replay, the rule, edit mode, the preferences and the sandbox. Its server has 62 tests.
* HANDOFF.md records these as how every demo teaches. Browser tests check each.

### Checks: one way on every page

* Every check on the finance-landscape pages (the notebook's own, the ones worked out from the page, Check 1.1 and
  the self-check in "Where this fits", Check 1.7 in each audit) now says "Think it through first, then look" before
  its hidden answer, as the portfolio-selection page's do.
* HANDOFF.md records how a demo shows its checks: in the part, never in a dialog; a label, the question, the line
  above and the answer behind a toggle; the notebook's own checks in its words, a page's own worked out from the
  page. A browser test checks the line on the four pages; the finance-landscape server has 103 tests.

### The portfolio-selection page: its checks sit in the parts

* Each Algorithm part's check was a button in the part's heading that opened a dialog. It is now a block at the end
  of the part, beside the figures it asks about, as on the finance-landscape pages: the question, "Think it through
  first, then look", and the answer behind a toggle, still worked out from the menu on the page. An answer that is
  open stays open while the part redraws. The dialog and the heading buttons are gone.
* Its browser test checks each part's block instead of the dialog.

### The finance-landscape demo: sandboxes of the quantum step

* The eighth kind of teaching, which completes the portfolio-selection page's set on all four pages. A sandbox opens
  from a part: Decide's one QAOA layer on the notebook's four trades (γ, β, best angles, the share on batches that
  settle); Price's one step of amplification on the notebook's option, piece by piece, whose chance of reading 1
  lands on sin²((2k + 1)θ) after each whole step; Learn's feature circuit gate by gate on one observation, ending on
  the exact features. Risk links to Price's (`price.html#sandbox`). Each shows every basis state's probability and
  amplitude, in the page's bit order with Qiskit's beside it; on a phone Decide's 16 states take two rows.
* `js/sandbox.js` holds the dialog, copied from the portfolio-selection page's two-asset sandbox and made general.
  A browser test steps all three. The server has 102 tests.

### The finance-landscape demo: a check on every Algorithm part

* The seventh kind of teaching. Each of the 22 Algorithm parts ends with "Check · worked out from this page": a
  question whose answer, hidden until asked for, is computed from the model shown (on Decide's notebook ledger, for
  instance, T3 alone leaves C at −$20; on Price, the amplified circuits use A or its inverse 4,608 times at 256 shots).
  The engine redraws a check only when its answer changes, so an open answer stays open through a replay. A page
  gives its checks in its spec (`checks`).
* A browser test opens every part on the four pages and checks each answer is hidden until asked, then right. The
  server has 101 tests.

### The finance-landscape demo: live key pictures, and calculators

* The fifth and sixth kinds of teaching. Each page's key picture moves with a control: Decide's closing balances
  against zero (a new Fig. 3) follow the batch traced; Price's "Try a strike" ($90 to $120) moves the payoff and the
  price ($4.76 at $120, as the notebook works out); Risk's "Try a dependence" moves the four outcomes, the tail from
  1% to 10% at a constant $10 expected loss; Learn's new Fig. 3 shows each representation's validation log loss at
  each C, the one it keeps filled. The sliders leave the model as it is. Decide's matrix is now Fig. 4.
* Each page's hand calculation is a calculator: Decide's trade switches and net ledger, Price's price from any down,
  up, rate and strike, Risk's mixture from a PD and a ρ, Learn's squared error and log loss of one prediction.
* `learning.js` keeps each fit's validation log loss at each C (`tuning()`); its outputs are unchanged, and a test
  holds the figure to the recorded fits' choices. Two browser tests; the server has 100 tests, and the README states
  575.

### The finance-landscape demo: what each setting means, drawn

* The fourth kind of teaching. Decide's Fig. 1 marks, as the replay reaches each strength, that strength's
  lowest-scoring batch (◆). Price's and Risk's Fig. 1 draw a band around the exact answer: how far ordinary
  sampling's 95% interval reaches at the shots chosen (±$2.26 at 64 shots a circuit, ±$0.56 at 1,024 on the
  notebook's option). Learn's precision acts only on hardware, so its Backend tab gains Fig. 7: the precision set for
  each feature against the run's feature error.
* A browser test checks all three. The server has 98 tests.

### The finance-landscape demo: tap an item in Fig. 1 for a card

* The third kind of teaching. A tap in each page's Fig. 1 opens a card saying what was tapped and how it compares:
  Decide's batches (trades, priority, whether it settles or who ends short, what beats it, which strengths proposed
  it), Price's and Risk's method rows and the exact line (estimate, error, 95% interval, work, rank among the
  estimates so far), and Learn's observations (features, label, set, and each classifier's prediction and squared
  error). `js/card.js` holds the card; it closes on ×, Escape or the same tap, sits away from what was tapped, and
  goes when the run or the model changes.
* A browser test taps an item on each page. The server has 97 tests.

### The finance-landscape demo: each page shows its model

* The second kind of teaching. Decide's Penalty part names the QUBO, score(x) = xᵀ Q x + c, and draws Q (Fig. 3) at
  a strength picked from the five: the diagonal each trade's own terms, the rest its pairs, negative in the accent;
  with the lowest-scoring batch at that strength and whether it settles (1111 at 0.25, 1110 from 1). Price's and
  Risk's circuit part shows the model amplitude estimation works on, with this model's numbers: a = sin²θ, the chance
  of reading 1 after k steps, and the likelihood. Learn shows its feature map and classifier as formulas, and after a
  run each representation's fitted weights.
* A browser test checks all four. The server has 96 tests.

### The finance-landscape demo: every figure and control says what it means

* The first of eight kinds of teaching the portfolio-selection page carries, here for all four pages. Each shared
  control has a tooltip saying what it does, the preset menu and the shots or precision menu in the page's own words.
  Each editor's hint now says what each of its numbers means (Risk's Default, LGD, ρ and Severe; Price's Strike, Up
  and Down, Rate; Decide's buyer, seller and priority). Learn's Fig. 1 has axes (the two features, low to high),
  Fig. 4 on Price and Risk says its curve is the chance the ancilla reads 1, Decide's Fig. 6 labels its axes, and
  Decide's Fig. 1 says its batches run highest priority first (shorter on a phone).
* `server/tests/test_teaching.py` holds the teaching's browser tests; its first checks all four pages' controls,
  axes and editors. The server has 95 tests.
### The portfolio-allocation demo's server

* `apps/portfolio-allocation-demo/server` serves the page and runs cases through the service, as the
  portfolio-selection demo's server runs menus; it is that server, copied and adapted, with the same passphrase code
  (a test checks it against the MaxCut demo's). A page sends a case: the four assets, the sector cap (0 to 6), the
  cap on assets held (1 to 4), the funding, the fees (0 to 20% and $0 to $10, only when rebalancing), the risk model,
  the confidence, the limit, 1 to 8 scenarios whose probabilities add up to 1, and 256, 512 or 1024 shots per circuit.
  Anything else is refused before the service sees it.
* Anyone may simulate, 20 times per address every 10 minutes. Only the presenter may run on hardware, under the
  approved portfolio-allocation template (`PORTFOLIO_ALLOCATION_DEMO_TEMPLATE`), on the machine they choose or the
  least busy one with room for 8 qubits. A hardware run slow to start is found, not lost, and a reloaded page follows
  it with its case.
* `render.yaml` has it as the `portfolio-allocation-demo` service; its key, passphrase and template are set in
  Render's dashboard. Its README says how. 62 tests of its own, among them a real simulation through the real service
  and the page in a browser; the repository's suite is unchanged.

### The portfolio-allocation demo: its page

* `apps/portfolio-allocation-demo/web` is the demo of unit 3 of the course notebooks ("Portfolio Allocation and
  Rebalancing", its section 3.7). Fig. 1 draws all 256 holdings by risk and expected net profit (specks break the
  budget, rings break another rule of the case, filled dots are allowed), with the Gaussian risk limit as a line;
  each method's proposals land in turn (QAOA at each penalty, Local 80, Local grid 237, Uniform 3072, the classical
  ones at a chosen seed), then the exact references. Tap any dot for that holding: its counts, switches and Qiskit
  bitstring, its net profit, risk and CVaR, the rules it breaks and the methods that proposed it.
* The notebook's eight cases are the presets. Edit mode (Cancel, Done) changes the case's rules: the funding and the
  fees change the circuit's score and need a new run; a cap or the risk limit is only checked after the run, and
  Done grades the same proposals again with no new run, as the notebook's capstone does.
* Six parts after the notebook: how much of each asset (two switches an asset, 31 of 256 on the budget), the score
  and its budget penalty (the QUBO matrix of a chosen circuit, and the penalty's bound), the circuit (eight qubits,
  28 couplings, one layer), the training landscape over (γ, β) and the likeliest holdings, every rule and one
  holding's year under both risk models, and the comparison: the exact references, a board of the five methods,
  how fast random coverage falls with more assets, and a qualified conclusion. The Backend tab has the shots per
  circuit (256 to 1024) and a chart of each circuit's samples on the budget, before and after noise, against chance.
* `js/model.js` is the workload's module line for line, in the same order of operations: the page trains, compares
  and grades as the module does, the local searches' and random guessing's results digit for digit (their random
  numbers are the module's). `web/data/recorded.json` holds a run of each case on the ideal simulator
  (`tools/record.py`). Code is copied from the portfolio-selection demo, not shared.
* No server yet: the page replays the recorded runs, and computes a changed case in the browser. 15 new tests; the
  README states 574 tests.

### The service runs the portfolio-allocation example, and has a template for it

* The image registers `portfolio-allocation` (`examples/20-portfolio-allocation.qwl.yaml` with its module).
  `POST /workloads/portfolio-allocation/simulations` simulates it for the case a request sends; a case the module
  refuses ends the simulation as failed, with its reason.
* `service/workloads/portfolio-allocation.template.yaml` is its approval template: one circuit of eight qubits for every
  case, built and checked at approval; any `menu`, `rebalance`, `limit_risk` and `scenarios` (the workload checks
  them), `sector_cap` 0 to 6, `held_cap` 0 to 4, `fee_rate` 0 to 0.2, `fixed_fee` 0 to 10, `risk_model` gaussian or
  scenario, `confidence` 0.9, 0.95 or 0.99, `cvar_limit` 0 to 100 (all of them reach only the classical training, the
  circuit's parameter values and the checks after the job), `shots` 256 to 1024 per circuit, any machine, 600 s a run,
  1800 s and 6 runs a UTC day, until 2027-01-07. A run is one sampler job of six circuits, at most 6144 shots; the
  first approved run measures what it costs.
* Nothing is approved by this change. A person approves the template at a terminal on the service, as for the others.

### A new example: how much of each asset, under rules, fees and a risk limit

* `examples/20-portfolio-allocation.qwl.yaml` and `examples/lib/portfolio_allocation.py` follow the course notebook
  "Portfolio Allocation and Rebalancing" (unit 3 of three), its section 3.7: four fictional assets (unit 2's STDY,
  GROW, UTIL and HEDG) each take 0 to 3 units of $100, and a holding invests exactly $400. Each count is two bits, a
  one-unit and a two-unit switch, so the search uses eight qubits; 31 of the 256 holdings meet the budget.
* The rules of a case are inputs: a cap on STDY and GROW together, a cap on the assets held, rebalancing from one
  unit of each with $25 cash and fees paid from it (a rate on gross traded dollars and a fixed fee per changed
  asset; cash may not go below zero), and a CVaR limit under a Gaussian or a stress-scenario model of the year.
* QAOA (one layer) lowers the notebook's score plus a budget penalty at three weights (0, 0.5, 1) and two strengths
  of it: weak (0.01), and the smallest whole number above the score's range (2, or 3 with high fees), which makes
  every global minimum meet the budget. Only the fees and the budget enter the circuit; every other rule is checked
  classically on every holding proposed. The angles are trained classically and exactly, by a grid over (gamma, beta)
  and a local search where the notebook used COBYLA from seeded starts; the quantum computer only samples: one job,
  six circuits, 1024 shots each by default. The menu and the fees reach the circuit as parameter values, so one
  circuit of 28 couplings runs every case.
* Then the notebook's matched comparison: the two QAOA pools beside a local search of 80 evaluations, a pool of
  three such searches (237) and 3072 random draws, at the notebook's seeds 11, 29 and 47, all graded against the
  exact references (lowest score and highest net profit, ties kept) of all 256 holdings, which never guide a search.
  The classical methods' random numbers come from a small generator written for this module, not NumPy's, so the
  demo page can repeat them exactly; per-seed results differ from the notebook's saved ones (Local 80 misses the best
  profit by $3 at seeds 29 and 47 here, by $1 at seed 47 there). The outputs are summaries: which holdings each
  method proposed, never how often.
* On the notebook's numbers it gives the notebook's results: the eight cases' feasible holdings (31, 20, 11, 11, 4,
  4, 6 and 1) and exact references, the fee ledger, both risk models of no trade ($7.09 against $44), the penalty
  bounds, and the capstone's sector cap of 1. At the sufficient penalty about 29% of samples meet the budget,
  against 31 in 256 by chance (the notebook: 18 to 32%).
* Expectations from `tools/calibrate_portfolio_allocation.py` (the notebook's eight cases and four random ones, the
  ideal simulator and two machines' noise models): `beats_guessing` at least 0.3 (noisy 0.597 or more; random
  guessing 0.032 at most) and `meets_the_budget`, the sufficient pool's share on the budget at least 0.05 above
  chance (noisy 0.139 or more; random guessing 0.016 at most). Not expected: that QAOA finds the exact best, which
  random guessing finds too on 256 holdings.
* A case the module refuses (a sector cap of 9, fees without rebalancing) stops the run before the quantum task.
  29 new tests (28, and the test of every example covers it); the README states 559 tests.

### The finance-landscape demo: kernels, and sequence models in the self-check

* The Learn page's "Another representation" part has an optional note, "Kernels, in the research", from the course
  notebook: a feature map, a kernel, a fidelity quantum kernel and a projected quantum kernel, and that the page fits
  no kernel. Its research note cites work on quantum kernels.
* The self-check gains the notebook's two checks of section 1.6 (sequence models, which has no page): a two-state
  Markov chain (0.09, and 0.16 by either route), and why generating plausible sequences differs from predicting
  prices. Each self-check entry now carries its own label; the test checks all eight.

### The finance-landscape demo: the self-check and the glossary

* The "Where this fits" dialog has two more tabs with the course notebook's closing material (section 1.8). Self-check:
  its four questions, "one use case in three sentences" and "try one number" (a strike of $120, about $4.76, to check
  on the Price page), each with its explanation behind a toggle and a link to the page it revisits. Glossary: the
  course glossary's terms that these pages use (15 of them; those only Units 2 and 3 use, such as CVaR, are left out).
* A test checks the self-check, and that every glossary term is one the pages use. The README states 530 tests.

### The finance-landscape demo: each page audits its run

* Each page's Judge part ends with "Audit this run", the course notebook's section 1.7: its seven evidence questions
  (problem and data, assumptions, execution, comparator, metric, total computation, remaining uncertainty) answered
  for the page and the run on show. How the run was executed comes from the run itself: an ideal simulation (recorded,
  run by the service, or computed in the browser), a prototype replay that used no hardware, or a job on a named
  machine. Then the unit's distinction for the page's kind of task, and Check 1.7.
* `js/audit.js` holds it, shared by the pages; each page's spec gives its six answers. A test checks each page's.
  The README states 529 tests.

### The finance-landscape demo: where each page fits

* "Where this fits", a button in each page's header, opens the course notebook's section 1.1 for that page: the
  three kinds of task (optimization, estimation, learning) with each one's output and the quantum step proposed for
  it, this page's marked and the others linked; the course's two questions of every proposal (which step would the
  quantum computer perform, and how would we know whether it helped?); the notebook's six-step workflow, filled in
  for the page's example; and Check 1.1. On a phone the tasks stack.
* `js/fits.js` holds it, shared by the pages; each page's spec gives its task and its six steps. A test checks each
  page's. The README states 525 tests.

### The finance-landscape demo: the notebook's checks

* Each page carries its section's "Check your understanding" from the course notebook, in the part that teaches it:
  a question, with its explanation behind a toggle. Decide: 1.2 (now laid out the same way). Price: the payoff,
  probability and price check at a strike of $110, and 1.3. Risk: 1.4. Learn: the prediction-error and leakage
  check (whose answer, 0.64, the Observe part no longer gives away) and 1.5.
* A test checks that each page carries its checks, with the answers hidden. The README states 521 tests.

### The finance-landscape demo: its Decide page

* `apps/finance-landscape-demo/web/decide.html`: the course notebook's settlement (unit 1, section 1.2). Fig. 1 shows
  every batch of trades as a tile, highest priority first, whether it settles and the best; after a run, the batches
  QAOA proposed, strength by strength, and the choice. Tap a tile to trace it account by account. Edit mode changes
  the ledger: tap a number and step it, and add or remove trades (3 to 8) and accounts (2 to 4). The Algorithm tab has
  five parts (the ledger and a batch traced; what checking every batch shows, with the notebook's three lessons
  worked out for the ledger shown; the score and its penalty at five strengths; QAOA proposes and the ledger
  decides; what it shows and doesn't, with random guessing's chance of finding the best batch). The Backend tab sets
  the shots a strength (16 to 128) and compares the share of samples that settle with the trained circuit and chance.
* It is the first page: the row of links under each title starts with it, and `index.html` sends a visitor to it.
* `js/settlement.js` is the workload's module (`examples/lib/trade_settlement.py`) line for line, so the page can
  train, sample and choose itself; a test holds it to the module's numbers. `web/data/decide.json` holds a run of
  `examples/19-trade-settlement.qwl.yaml` on the ideal simulator for four ledgers (`tools/record.py ... decide`): the
  notebook's, A starting at $70 (the best batch becomes T3 and T4), six trades, and eight between four accounts.
* The server has the Decide page (`/api/decide/...`): a ledger within the page's bounds and 16, 32, 64 or 128 shots a
  strength, sent on with the number of trades. Its hardware runs go under the trade-settlement template, whose code is
  `FINANCE_LANDSCAPE_DEMO_SETTLEMENT_TEMPLATE` (in `render.yaml`, not synced); without it the Decide page offers no
  hardware runs and the others are unaffected. The server has 94 tests; the README states 517.

### The service runs the trade-settlement example, and has a template for it

* The image registers `trade-settlement` (`examples/19-trade-settlement.qwl.yaml` with its module).
  `POST /workloads/trade-settlement/simulations` simulates it for the ledger a request sends; a ledger the module
  refuses ends the simulation as failed, with its reason.
* `service/workloads/trade-settlement.template.yaml` is its approval template: `trade_count` 3 to 8 (each its own
  circuit, all six built and checked at approval), any `accounts` and `trades` (they reach only the classical
  training, the circuit's parameter values and the ledger check), 16 to 128 shots per strength of the penalty, any
  machine, 300 s a run, 1800 s and 6 runs a UTC day, for 30 days. A run is one sampler job of 5 circuits.

### A new example: which trades settle together

* `examples/19-trade-settlement.qwl.yaml` and `examples/lib/trade_settlement.py` follow the course notebook "Where
  Quantum Computing Fits in Finance", section 1.2: accounts hold cash and shares, each trade moves cash one way and a
  share the other and has a priority, and a batch of trades settles all at once when no account ends short. The best
  batch is the feasible one of highest priority. The notebook checks all 16 batches of its four trades and runs no
  quantum method; here QAOA proposes batches (one qubit per trade, 3 to 8 trades, 2 to 4 accounts) and the ledger
  check decides. With every batch checked, the answer key grades the choice and never makes it.
* The score QAOA lowers is the batch's priority (as a share of all, negated) plus the unbalanced penalization of
  Montañez-Barrera et al. (arXiv:2211.13914), -z + 2 z², on each balance a batch can overdraw, z the balance over the
  span it can take: no slack qubits. Settlement conserves cash and shares, so the paper's linear term, summed over
  every balance with one weight, would be the same for every batch; the penalty is therefore put only on the
  balances some batch can overdraw, each in its own span. The penalty discourages an overdraft and does not forbid it:
  on the notebook's trades the weakest strength ranks 1111 (A short of cash) lowest, and from strength 1 the
  notebook's 1110 (21 points). The circuit runs at five strengths (0.25 to 4), one circuit each in one job; every
  batch proposed goes into one archive.
* As in the portfolio-selection example, the angles of each strength are trained classically and exactly on the
  linear ramp, two layers, and the quantum computer only samples. The outputs are summaries: the choice and the exact
  best with their closing ledgers, every batch proposed with the strengths that proposed it and which balances it
  overdraws, each strength's scores, and the share of samples that settle against the share of all batches.
* One expectation, from `tools/calibrate_trade_settlement.py` (18 ledgers of 3 to 8 trades, the ideal simulator and
  two machines' noise models): `beats_guessing` at least 0.3 (noisy 0.47 or more; random guessing 0.18 at most). Two
  things are not expected, and the file says why: that more samples settle than by chance (on one ledger fewer did,
  on the ideal simulator too), and that the best batch is found (random guessing finds it on 85% of the ledgers).
* 17 new tests, and the test of every example covers it; the README states 510 tests.

### The finance-landscape demo: its Learn page

* `apps/finance-landscape-demo/web/learn.html`: the course notebook's quantum features (unit 1, section 1.5) in a
  fair comparison. Fig. 1 draws a dataset's observations by set (training, validation, test) on a grid shaded by
  what the chosen classifier predicts; a switch picks the original, quadratic or quantum features. The Algorithm tab
  has five parts (features and a label, another representation with the circuit, a fair test, the results, and what
  it shows and doesn't); the Backend tab sets the precision of each expectation value (±0.05 or ±0.1) and compares
  the test log loss of the measured features with exact ones. A visitor picks one of the workload's three datasets;
  the page has no edit mode yet.
* `js/learning.js` is the workload's module (`examples/lib/quantum_features.py`) line for line, so the page can make
  the comparison itself; a test holds it to the module's numbers, from exact and from noisy features.
  `web/data/learn.json` holds a run of `examples/18-quantum-features.qwl.yaml` on the ideal simulator for each
  dataset (`tools/record.py ... learn`); a test holds each to the module's fit of the exact features.
* What the pages share moved from `js/estimation.js` to `js/page.js`, which takes the setting a run is made with
  (shots, or a precision) from the page; `estimation.js` keeps what Price and Risk add. Their Backend tab's setting
  menu is `#setting`.
* The server has the Learn page (`/api/learn/...`): a dataset of moons, circles or xor and a precision of 0.05 or
  0.1, sent on as the workload's inputs. Its hardware runs go under the quantum-features template, whose code is
  `FINANCE_LANDSCAPE_DEMO_FEATURES_TEMPLATE` (in `render.yaml`, not synced); without it the Learn page offers no
  hardware runs and the others are unaffected. A reloaded page gets back its run's precision. The server has 75
  tests; the README states 492.

### An estimate runs on a large fake machine

* `qwl run W --simulator FakeKingston` (or any fake machine of 156 qubits) failed for every workload with an
  `estimate` task, `03-estimate` and `14-expectations` among them: Aer ran out of memory ("a circuit requires more
  memory than max_memory_mb"). qiskit-ibm-runtime's Estimator (0.52, built on the Executor) measures and twirls every
  qubit of the machine in local testing mode, and Aer's default method held all 156 in one statevector; a sampler on
  the same machine measures only the qubits a circuit uses, and was not affected.
* A device simulator now runs an estimate on a fake machine of more than 20 qubits with the same Estimator and the
  same options, on that machine's noise model with Aer's matrix-product-state method (`_wide` in the generated
  script). A smaller fake machine, such as `FakeManilaV2`, is simulated exactly as before, and so is `simulator: aer`.
  The estimator's own options still apply: on FakeKingston its default readout mitigation lifts a Bell pair's ⟨ZZ⟩
  from about 0.91 to about 1.
* It is slow: seconds a point. On FakeKingston `14-expectations` takes about 50 s, `03-estimate` (with zero-noise
  extrapolation) and `18-quantum-features` (240 points) about 5 minutes; the last gives a feature error of 0.062 and a
  log loss of 0.439, as `tools/calibrate_quantum_features.py` found by sampling. A regression test runs
  `14-expectations` on FakeKingston; SPEC 5.1 says so. The README states 485 tests.

### The service runs the quantum-features example, and has a template for it

* The image registers `quantum-features` (`examples/18-quantum-features.qwl.yaml` with its module and its data,
  `feature_data.json`). `POST /workloads/quantum-features/simulations` simulates it for the dataset a request names;
  a dataset it does not have ends the simulation as failed, with the workload's reason.
* `service/workloads/quantum-features.template.yaml` is its approval template: `dataset` moons, circles or xor,
  `precision` 0.05 or 0.1, any machine the account can use, 600 s a run, 1800 s and 6 runs a UTC day, until
  2027-01-07. A run is one estimator job; the first approved run measures what it costs.
* Nothing is approved by this change. A person approves the template at a terminal on the service, as for the others.

### A new example: quantum features in a fair comparison

* `examples/18-quantum-features.qwl.yaml` and `examples/lib/quantum_features.py` follow the course notebook "Where
  Quantum Computing Fits in Finance", section 1.5: a fixed two-qubit circuit turns each observation's two scaled
  features into five expectation values (IZ, ZI, IX, XI, ZZ), and a classical logistic regression predicts its label
  from them. The same classifier and tuning budget (C of 0.1, 1 or 10, chosen on validation rows) also get the original
  features and a classical quadratic map, and a constant probability is the do-nothing baseline. Every scaler is
  fitted on training rows; the test rows are used once. The quantum computer only estimates the expectation values:
  one estimator job, the circuit bound at all 240 observations from a computed table. No label reaches it.
* On the ideal simulator it gives the notebook's numbers exactly: test log loss 0.361 original, 0.362 quadratic,
  0.429 quantum, 0.693 constant. The logistic regression is fitted by Newton's method (scikit-learn is not in the
  service's image); a test holds it to scikit-learn's optimum.
* Datasets: `moons` (the notebook's, with its split), `circles` and `xor`, in `examples/lib/feature_data.json`, made
  once by `tools/make_feature_data.py` with scikit-learn. On circles and xor the quadratic map does as well as the
  quantum features: the notebook's point that the classical comparator has to be beaten, not just the raw features.
* The outputs are summaries: each representation's chosen C and scores and its model's coefficients (to draw its
  boundary), the measured features' distance from the exact ones, and the log loss the exact features would have
  given. Expectations from `tools/calibrate_quantum_features.py`: `features_close` (feature error at most 0.2; noisy
  0.068 at most, a device answering at random 0.418 at least) and `features_informative` (quantum test log loss at
  most 0.6; noisy 0.437 at most, at random 0.650 at least). The noisy features there are measured by sampling each
  observation's compiled circuit on two machines' noise models: QWL's own device simulation of an `estimate` task runs
  out of memory on the 156-qubit fake machines, as it does for `03-estimate` and `14-expectations` (not fixed here).
* Inputs: `dataset` (moons, circles or xor) and `precision`. 15 new tests; the README states 484 tests.

### The finance-landscape demo: its Risk page

* `apps/finance-landscape-demo/web/risk.html` is the unit's two loans (section 1.4): $100 each, the same chance of
  default, a loss given default each, and a dependence ρ that mixes ordinary years with shared-fate ones. The chance
  of a loss above a threshold (1% independent, 8.2% at ρ = 0.8) or the expected loss ($10 at any ρ) is estimated as on
  the Price page, with the same workload and template: the four joint outcomes on two qubits and an ancilla, one job.
* Edit mode shows the four outcomes as bars, at this dependence and at none, with the severe ones marked; steppers
  change the chance of default, each LGD, ρ and the threshold, and a switch picks what to estimate. Six parts follow
  the notebook: the loans, defaults together (its table and chart), the circuit on three qubits, amplification of a
  rare event, the four methods, and what it shows and doesn't. A row of links under the title moves between pages.
* `web/js/estimation.js` now holds what the two pages share (the run, the presenter, Fig. 1, amplification, the
  estimate and the Backend tab); `price.js` and `risk.js` hold each page's own model, editor, units and parts. A page
  sends `{"model": ..., "shots": ...}`; the recordings keep the page's model under `model`.
* `tools/record.py` records both pages (`price.json`, `risk.json`). The server has the Risk page in `pages.py`: its
  bounds, its inputs worked out as `model.js` and the recorder do, and machines with room for three qubits. 71 server
  tests (14 new); the repository's suite gains 7, and the README states 469 tests.

### The finance-landscape demo's server

* `apps/finance-landscape-demo/server` serves the demo's pages and runs their models through the service, as the
  portfolio-selection demo's server runs menus; it is that server, copied and adapted to several pages, with the same
  passphrase code (a test checks it). `pages.py` lists the pages: the workload each runs, the qubits a machine needs,
  its request and its bounds. Each page has its requests under `api/PAGE/`; a run's token names its page.
* A page sends its own model, not the workload's inputs. The Price page sends its option (down $40 to $195, up $45
  to $200, strike $50 to $200, rate 0 to 10%, no free money) and the shots (64 to 1024 per circuit); the server works
  out the risk-neutral weights, payoffs, bound and discount, as the page's `model.js` and the recorder do (a test of
  the repository holds the three together). Anything else is refused before the service sees it.
* Anyone may simulate, 20 times per address every 10 minutes. Only the presenter may run on hardware, under the
  approved template of the page's workload (`FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE` for the Price page), on the
  machine they choose or the least busy. A hardware run slow to start is found, not lost, and a reloaded page follows
  it with its option (kept in memory, or a preset's from the recordings after a restart).
* `render.yaml` has it as the `finance-landscape-demo` service; its key, passphrase and template are set in Render's
  dashboard. Its README says how. 57 tests of its own; the repository's suite gains one (the server's inputs against
  the recorder's), and the README states 462 tests.
* The Price page now sends its option and shots, reads the pages hardware is set up for from the session, and takes a
  reloaded hardware run's option from the server.

### The finance-landscape demo: its Price page

* `apps/finance-landscape-demo` starts the demo of unit 1 of the course notebooks (*Where Quantum Computing Fits in
  Finance*): one app, a page per example. Its first page, `price.html`, is the unit's option (section 1.3), priced
  exactly, by classical Monte Carlo, by ordinary sampling and by amplitude estimation, from runs of
  `examples/17-amplitude-estimation.qwl.yaml`. `index.html` sends a visitor there for now.
* Fig. 1 replays a run power by power: the likelihood of every price given the counts so far, narrowing as A alone
  and then 1, 2 and 4 steps of amplification come in, with each method's estimate and interval under it and the
  exact price as the answer key. Edit mode changes the strike, the two prices and the rate; the risk-neutral weights
  follow, and a model offering free money is refused with the reason.
* Six parts after the notebook: the contract, the exact price step by step, the payoff as the ancilla's probability
  with the circuit drawn, amplification against the run's frequencies, the four methods and the work each counted,
  and what it shows and doesn't. The Backend tab has the shots (64 to 1024 per circuit), the job, and a noise chart.
* `web/js/model.js` is the workload's module in JavaScript, with a small exact simulator of its circuits; a test holds
  it to the module and to Qiskit's statevector. `tools/record.py` records the four presets (strikes $100, $110, $120,
  $90) on the ideal simulator. Code is copied from the portfolio-selection demo, not shared.
* No server yet: the page replays the recorded runs, and computes a changed option in the browser. The README states
  461 tests.

### The service runs the amplitude-estimation example, and has a template for it

* The image registers `amplitude-estimation` (`examples/17-amplitude-estimation.qwl.yaml` with its module), beside
  `maxcut-vqe` and `portfolio-selection`. `POST /workloads/amplitude-estimation/simulations` simulates it with the
  model a request gives; a model the workload cannot take ends the simulation as failed, with the workload's reason.
* `service/workloads/amplitude-estimation.template.yaml` is its approval template: `scenario_qubits` 1 or 2 (each its
  own four circuits, all built when it is approved), `probabilities` and `payoffs` any value the workload accepts
  (they reach only the circuits' parameter values and the classical estimate, never a circuit), `bound` 0.01 to
  10000, `discount` 1 to 1.5, `shots` 64 to 1024 per circuit, any machine the account can use, 300 s a run, 1800 s
  and 6 runs a UTC day, until 2027-01-07. A run is one job of at most 7168 shots.
* Nothing is approved by this change. A person approves the template at a terminal on the service, as for the
  others. The template's code covers the workload, its module and the eight circuits as they are now.

### A new example: an average payoff by amplitude estimation

* `examples/17-amplitude-estimation.qwl.yaml` and `examples/lib/amplitude_estimation.py` follow the course notebook
  "Where Quantum Computing Fits in Finance" (unit 1 of the three): its section 1.3 prices an option by amplitude
  estimation, and its section 1.4 describes the same method for the chance of a severe loss on two loans. A model is
  a few scenarios (two, or four), each with a probability and a payoff; the answer is the average payoff, divided by
  a discount. A circuit A loads the scenarios and sets an ancilla to read 1 with probability payoff / bound; the
  ancilla is measured after 0, 1, 2 and 4 steps of amplification, and a maximum-likelihood fit of all the counts
  gives the estimate (Suzuki et al., arXiv:1904.10246, eqs. 3 to 6 and the start of their exponential schedule,
  section 3.2). Its likelihood has no noise term, as in the paper and the notebook.
* One job: the four circuits, with A alone at four points, so ordinary sampling has as many shots (1,024 by
  default) as the amplified circuits used in all. Classical Monte Carlo with as many draws, and the exact sum, which
  grades the estimates and never makes them, are worked out beside it. The outputs are summaries: the estimates,
  each power's hits and shots on the ancilla, the uses of A and its inverse they took, and their depth. No histogram.
* Every angle is a circuit parameter, so the circuits for one or two scenario qubits are the same for every model.
  Written in as numbers, the compiler would merge each circuit into at most three two-qubit gates, and it would no
  longer apply A again and again; a test holds the compiled circuits to growing with the number of steps.
* Where the notebook rotates the ancilla by one controlled rotation per scenario, between X gates, A uses multiplexed
  rotations (two CNOTs for one control, four for two): the same unitary, a test checks, at about a third of the
  two-qubit gates. With two scenario qubits the notebook's form compiles to 501 two-qubit gates after four steps
  (113 now), and on noise models its amplified counts drifted far enough toward 1/2 for the fit to settle on a wrong
  value of a (an error of 0.41 against 0.054 now). The notebook's depths, 5 for A and 61 after four steps, are 4 and
  52 here.
* The expectation `close_to_exact` (the estimated a within 0.1 of the exact one) comes from
  `tools/calibrate_amplitude_estimation.py`: the notebook's five models and 16 random ones, on the ideal simulator
  (0.004 at most) and the noise models of FakeKingston (0.052) and FakeFez (0.090). A device answering 0 or 1 at
  random gives a near 1/2, so it is refused every time on the notebook's models, but cannot be when a is near 1/2.
  On the noise models the amplified estimate was not always the closer one: ordinary sampling with the same shots
  was within 0.036 everywhere. That is the notebook's point about noise and cost, seen in a run.
* Inputs: `scenario_qubits` (1 or 2), `probabilities`, `payoffs`, `bound`, `discount` and `shots` per circuit. A
  model that cannot be estimated (probabilities that do not add up to 1, a payoff above the bound) stops the run
  before the quantum task. Nothing here registers it with the service or approves anything. The README states 449 tests.

### The portfolio-selection page: one QAOA layer on two assets

* The Circuit part opens a sandbox on the course notebook's two assets at w = 0.5: sliders for γ and β, the circuit
  run to the start, the cost layer or the mixer, the four portfolios' probabilities and amplitudes (length and phase),
  the gates' angles and the average score. After the cost layer alone every probability is still 25%; the mixer moves
  probability toward low scores. "Best angles" finds one layer's lowest average (0.332, against 0.425 for a random
  guess and 0.300 for the best portfolio). Each portfolio is written A first, with Qiskit's bitstring (qubit 0 on the
  right) beside it.

### The portfolio-selection page: a pair calculator

* In the Model part, tap two assets in the table and a line under it works out the pair the way the course notebook
  does: each variance, plus twice their covariance, gives the pair's variance and risk, set against each asset alone,
  and says whether the pair is less risky than one of them alone. The pair's two cells are outlined in Fig. 2. Editing
  the menu, a preset or Undo clears the pair.

### The portfolio-selection page: a check on each part

* Each Algorithm part has a Check button: a question after the course notebook's "Check your understanding", and an
  answer revealed on request, worked out from the menu on the page so it stays right when the menu changes. Model: a
  pair's variance against one asset's (diversification, and why covariance counts twice). Score: what moving the
  weight changes. Circuit: what a phase alone does. Training: why shots spread around the average score. Archive:
  how often a portfolio is proposed is not its chance of profit. Choice: why a stricter rule cannot raise the best
  profit.

### The portfolio-selection page draws what a weight asks for

* With the Score part open, Fig. 1 draws the chosen preference's line of equal score (in this plane, a parabola)
  through its lowest-score portfolio: every portfolio lies on or below it, so it touches the front there. Stepping
  through the nine preferences moves it. The front portfolios that some weight's line touches are hollow diamonds;
  the Score part says how many front portfolios sit in dents no line reaches (41 of 54 on the notebook's menu), which
  a weighted score never picks but sampling can propose (the course notebook's sections 2.7 and 2.13).

### The portfolio-selection page: tap any portfolio

* Any dot in Fig. 1 can be tapped. A card under the figure says what it is: its row of switches (one per asset, 1
  buys a lot) and holdings, its expected profit and risk, its loss in its worst years against the rule, and whether
  it passes. If another portfolio beats it on both profit and risk, the card names the nearest such portfolio on the
  front, which is ringed in Fig. 1, and the corner of everything that would beat it is shaded; otherwise the card says
  it is on the front (the course notebook's sections 2.1, 2.4 and 2.5). Fig. 6 follows the tapped portfolio.

### The portfolio-selection page draws the risk rule: the chosen portfolio's worst years

* The Choice part has the course notebook's picture of CVaR (its section 2.6), for the chosen portfolio: its loss in a
  year as the Gaussian model spreads it, the worst 10, 5 or 1% of years shaded from VaR, where they begin, and CVaR,
  their average, beside the limit. It moves with the rule's controls, and a sentence under it gives the numbers and
  whether the portfolio passes. A portfolio with no risk, or a rule nothing passes, is said in words.
* `model.js` carries the normal quantiles for VaR beside the CVaR multipliers; a test holds both to Python's
  `statistics.NormalDist`. The Backend's figures are now Fig. 7 and 8. The README states 418 tests.
* On a laptop the Choice part now scrolls inside its panel past the chosen portfolio, as the Model part does on a
  phone; the page itself still does not scroll.

### The portfolio-selection page's menu editor says what its directions mean

* The axes say what they are at both ends: an asset's profit rises or falls with the economy (across) and with
  interest rates (up). The hint under the figure explains the picture: assets out the same way from the center rise
  and fall together, the farther out the more; opposite ways, one offsets the other; near the center, little is
  shared; disc size is own risk; the number inside is expected profit a year.
* Tapping an asset draws a line to each other asset, as thick as the risk the two share, dashed where one offsets the
  other. Its box names what each setting means (profit: expected, a year; own risk: swings no other asset shares), and
  sits in the corner of the figure that covers the fewest assets.
* While an asset is dragged, the Model part's table and covariance follow. Nothing changes in what a menu is or how it
  is run.

### The portfolio-selection page's Choice part says what it shows, and how to use it

* Each figure of the choice now carries a line saying what it is: the portfolio to buy, its expected profit (a
  year's, on average), its risk (a year's typical swing), its loss in the worst years (its CVaR, against the
  limit), the best possible under the rule (out of every portfolio) and what the search missed.
* The rule's controls are in the Choice part too, in step with the ones under Fig. 1, so a visitor can make the rule
  stricter and watch the choice move without leaving the tab. Both say it in plain words: the worst 10%, 5% or 1%
  of years lose at most $N (the rule line's label in Fig. 1 too).
* The citation and Theorem II.1 fold into "About the method". Text and layout only.

### The portfolio-selection page names the QUBO

* The Score part says the score is a QUBO, `score = w + xᵀQx` (only single and pair terms: one qubit per asset,
  one coupling per pair), and Fig. 3 is "The QUBO matrix Q". The Circuit part says how Q becomes the cost layer:
  writing each choice as `(1 − Z)/2` gives a field on each qubit and a coupling on each pair (an Ising operator), the
  RZ and RZZ angles. Text only; the parts still fit one screen.

### The portfolio-selection demo's server

* `apps/portfolio-selection-demo/server` serves the page and runs menus through the service, as the MaxCut demo's
  server runs graphs; it is that server, copied and adapted, with the same passphrase code (a test checks it).
* Anyone may simulate a menu. The server refuses a menu outside the page's bounds before the service sees it: 4 to 10
  assets, each with a profit of $0 to $15, responses to the two factors of -10 to 10 and an own risk of $0.50 to $10,
  at least one profit above $0; 16, 32, 64 or 128 shots per preference; a confidence of 90, 95 or 99%; a CVaR limit
  of $0 to $100. Simulations are limited per visitor's address.
* Only the presenter, signed in with a passphrase, may run on IBM hardware, and then only under the
  portfolio-selection template approved at a terminal on the service. The presenter picks the machine (least busy by
  default; machines with room for 10 qubits). A hardware run slow to start is found, not lost, and a reloaded
  presenter's page follows it. The page is shown a run's status, outputs, job IDs and QPU time, nothing else.
* `render.yaml` has it as the `portfolio-selection-demo` service. Its key, passphrase hash and template code are set in
  Render's dashboard; until they are, the page replays its recorded runs. Nothing changes for qwl-service or the
  MaxCut demo.

### The portfolio-selection demo's page

* `apps/portfolio-selection-demo/web` is a page for the portfolio-selection example, in the MaxCut demo's three
  looks (Drafting sheet by default): every portfolio of a menu by risk and profit, each preference's proposals
  landing in turn, the archive's front, and the CVaR rule as a line that chooses again from the same proposals
  when it moves. An editor for the menu (4 to 10 fictional assets) with Cancel and Done; six Algorithm parts
  (model, score, circuit, training, archive, choice), with the classical weighted-sum winners and random guessing
  as comparisons; a Backend view with the shots per preference and a chart of noise against what the shots alone
  explain. It fits one screen, with tabs on a phone.
* Without a server it replays runs recorded on the ideal simulator (`tools/record.py`), and computes a changed
  menu in the browser: `js/model.js` trains and chooses exactly as the workload's module does (a test holds them
  to the same numbers). The page names neither the workload language nor the host. Its server comes next.
* The workload's module breaks exact ties in training by grid order: at depth 2 the slope dbeta has a period of
  2 pi and the grid spans 3 pi, so cells can tie exactly, and the last digit of the arithmetic had decided which
  was kept. Results are unchanged (the tied slopes give the same distribution); at weights 0 and 1 the slopes
  reported can differ by 2 pi. The module changed, so the portfolio-selection template's code changed too; it had
  not been approved.

### The service runs the portfolio-selection example, and has a template for it

* The image registers `portfolio-selection` (`examples/16-portfolio-selection.qwl.yaml` with its module), beside
  `maxcut-vqe`. `POST /workloads/portfolio-selection/simulations` simulates it with the menu a request gives; a
  menu the model cannot take ends the simulation as failed, with the model's reason.
* `service/workloads/portfolio-selection.template.yaml` is its approval template: `assets` 4 to 10 (seven
  circuits, all built when it is approved), `menu` any value the workload accepts (it reaches only the classical
  training, the circuit's parameter values and the scoring, never a circuit), `shots` 16 to 128 per weight,
  `confidence` 0.9, 0.95 or 0.99, `cvar_limit` 0 to 100, any machine the account can use, 600 s a run, 1800 s
  and 6 runs a UTC day, until 2027-01-06. A run is one job.
* Nothing is approved by this change. A person approves the template at a terminal on the service, as for MaxCut.
  The template's code covers the workload, its module and the seven circuits as they are now.

### A new example: portfolio selection under a risk limit, by QAMOO

* `examples/16-portfolio-selection.qwl.yaml` and `examples/lib/portfolio_selection.py` follow the course notebook's
  main example and the paper it is built on (Ruiz, Ghosh and Woerner, arXiv:2609.13790v2): buy one lot of each
  asset or none, propose portfolios by QAOA at nine preferences between profit and variance, pool them, and choose
  the most profitable one whose Gaussian CVaR is within a limit. The answer key, made by listing every portfolio,
  grades the choice and never makes it.
* As in the paper, the QAOA angles are trained classically (here exactly, for up to 12 assets): two linear-ramp
  slopes per weight, by a grid and a local search (its App. C), at depth 2. The quantum computer only samples:
  one job, one circuit per weight. The menu's numbers enter the circuit as parameter values, so the circuit for a
  number of assets is the same for every menu.
* Inputs: `assets`, `menu` (one row per asset: profit, response to two shared factors, own risk), `shots` per
  weight, `confidence` and `cvar_limit`. A menu the model cannot take stops the run before the quantum task.
* The outputs are summaries: the choice and the exact best, the archive and its front, and for each weight the
  trained (noise-free) and sampled average scores and the classical weighted-sum winner. No histogram.
* Two expectations, set from noisy simulations of 21 menus on the noise models of two IBM machines
  (`tools/calibrate_portfolio_selection.py`): the samples beat random guessing (0.3 on a scale where random is 0
  and the best is 1; the noisy runs reached 0.59 or more, random guessing 0.12 at most), and the archive's front
  covers at least 90% of the exact front's hypervolume. With so few portfolios random guessing covers most of the
  front too, so that one is a floor, not a comparison. Neither depends on the risk limit a run asks for.
* No language change. The example has not run on hardware.

### The MaxCut demo: the presenter chooses the machine, least busy by default

* Beside "Run on IBM Quantum", a Machine menu offers "Least busy" and each machine the template allows that
  is taking jobs now, with its queue, least busy first. Only the signed-in presenter sees it.
* "Least busy" becomes a machine when the run starts: the demo's server asks the service's `GET /backends`
  and names the machine in the run. A machine that is not taking jobs, or that the template does not allow,
  is refused before anything is sent. The Backend tab shows the machine.
* `service/workloads/maxcut-vqe.template.yaml` now says `backends: any`. It gives a new template code, to be
  approved at a terminal on the service; the template approved before (`ibm_kingston` alone) keeps working,
  and the menu then offers only that machine.
* `MAXCUT_DEMO_BACKEND` is gone: the machine is chosen in the page.

### An approval template may allow any machine (`backends: any`)

* A template's `backends` may be `any` instead of a list: a run under it may use any machine the IBM account
  can use. This changes what approval codes cover: a template's code covers `any` as it covers a list, so a
  person approving such a template approves every machine the account can use, now and later.
* Each run still names the one machine it uses, and its record, its ledger line and its IBM jobs say which.
  `least_busy` is still refused, under a list or under `any`: a caller wants the least busy machine asks
  which it is now and names it. A run naming no machine is refused too (check 3).
* The budget, the inputs' rules and the expiry hold on every machine, as before. IBM checks each job's
  circuits against its machine and refuses one the machine cannot run before any QPU time is used.
* Nothing changes for templates with a list, or for plans approved one at a time: a plan's approval code
  still names its one machine.

### The MaxCut demo: a hardware run's length, and the record of its first runs

* The page says a hardware run takes 5 to 10 minutes, depending on the queue, rather than about 5. The first
  runs from the page took 5 to 9.
* `HANDOFF.md` records the demo as deployed and verified: its first hardware run from the page, the two
  bugs found on the way, and what is left to check.

### The MaxCut demo no longer loses a hardware run that is slow to start

* On the demo's first hardware run, the service took more than 30 seconds to answer: it builds the circuits,
  checks the machine, opens the session and waits for the first step. The demo's server gave up after 30
  seconds and told the page the service had not answered. The run went ahead at IBM under the template, and
  the page lost it.
* The server now waits up to 5 minutes for a hardware run. If the answer still does not come, it finds the
  run among the service's runs: the demo's unfinished hardware run, by the name of its key.
* `GET /api/hardware-runs/current` gives the presenter's page that run. A page that is reloaded or signed in
  while the run is going follows it, with its graph. A page whose start request failed looks for it too.
* Nothing changes in what may run on hardware, or in the template's checks and budget.

### The MaxCut demo: no mock sign-in on a page that has its server

* On its first deploy, before its key and passphrase were set, the demo's page took any passphrase. Its server
  answered that it was not connected to the service, and the page then fell back to the prototype's mock
  sign-in. That sign-in could start nothing at IBM: the server refuses hardware runs without a real sign-in,
  and the service checks the template.
* Now a page whose server answers signs the presenter in only through that server. With no passphrase set,
  it says so. The mock stays only for a copy of the page with no server, such as the artifact.
* `apps/maxcut-demo/server/tests/test_page.py` drives the page in a browser (Chromium, through Node's
  Playwright) to check this.

### The MaxCut demo's server: real runs, and hardware for the presenter

* `apps/maxcut-demo/server` (FastAPI, no Qiskit) serves the demo page and runs graphs through the service.
  It holds a planner key of its own, which the page never sees.
* Anyone can simulate a graph of 3 to 8 nodes. The server checks the graph's shape first, and allows 20
  simulations per visitor's address every 10 minutes.
* A presenter signed in with a passphrase can also run the graph on IBM hardware. The passphrase is kept as
  a salted scrypt hash, wrong tries are limited, and the cookie is signed, HTTP-only and `SameSite=Strict`.
  The run goes under the MaxCut approval template, which the service and QWL check as for any other
  client. The page shows each step as its job comes back, and the day's budget.
* A page follows only the runs its server started, by a signed token, and is shown no key, code, name, path
  or message of the service.
* `render.yaml` gains the `maxcut-demo` service. Its key, passphrase hash and template code are set in
  Render's dashboard. Without them it replays the recorded runs, as the page alone does.
* Approvals, approval codes and what they cover are unchanged.

### A run's optimizer steps, from `qwl collect --steps` and the service

* `qwl collect RUN --json --steps` adds each step a `minimize` task recorded, in order: its number, the
  parameters, the value, its standard error and, on an IBM backend, the job's ID. A line cut short by an
  interruption, or a job submitted but not yet answered, is not a step. Without `--steps` the answer is as before.
* The service asks for them, so `GET /runs/{run_id}` shows a run's steps as it goes (on a simulator, once it
  has finished). This is how the MaxCut demo page will replay a real run, from a simulator or from IBM
  hardware. `GET /runs` leaves the steps out.
* It only reads what a run already recorded. Approvals, approval codes and what they cover are unchanged.

### A MaxCut demo page (prototype)

* `apps/maxcut-demo/web` is a web page that shows MaxCut solved by VQE. You edit a graph of 3 to 8 nodes and
  its edge weights, press Simulate, and watch the cut form as the optimizer works. An Algorithm view
  explains energy, circuit, search, readout and answer, and a Backend view shows the session and its jobs.
  It fits one screen on a laptop or a phone, and has three looks.
* For now it replays runs of the MaxCut example recorded on the ideal simulator
  (`apps/maxcut-demo/tools/record.py`), and the presenter's sign-in is a mock. It calls nothing, and
  changes nothing in the language, the service or approvals.
* `tests/test_maxcut_demo.py` checks that the recorded steps are the energies the page draws, that every
  answer is a largest cut, and that the page names neither QWL nor the host.

### `qwl-remote`: fuller help, and a plain answer from an older service

* `qwl-remote --help`, and `--help` after each command, now say what every argument is and give worked
  examples (MaxCut on a pentagon with a chord); a test runs every example through the tool's own parser.
* `keys check` against a service without `GET /whoami` (one older than the tool, or one Render is still
  replacing) said `404` for each key and ended "2 key(s) need attention", as if the keys were wrong. It now
  says the service has no `/whoami`, that a deploy may still be going, and that the keys were not checked.

### `qwl-remote`: the service from your own computer, keys from the Keychain

* `service/remote/qwl_remote.py` (Python's standard library only) does what the README's `curl` commands
  did: `health`, `workloads`, `simulate`, `plan`, `approve`, `submit`, `runs`, `show`, `follow`,
  `templates` and `revoke`. It reads the planner and approver keys from the macOS Keychain (or from
  `QWL_PLANNER_KEY` and `QWL_APPROVER_KEY`) and never prints one.
* `keys check` says whether each key is there, whether it is a key or its Render entry (`NAME=SHA256`, the
  mistake that gave the approver `401` on 2026-12-07), and what the service accepts it as. `keys store`
  and `keys new` put a key in the Keychain without showing it; `new` prints only the entry for Render.
* `approve`, `revoke` and `submit` (without `--yes`) need a person at a terminal, who reads the plan or
  template first and types its code (or `yes`); without one, nothing is sent. Approving a template stays
  on the service's own instance. Approval codes and what they cover are unchanged.
* The service gains `GET /whoami`: the name and role of the key that asked.

### The MaxCut client runs a graph on hardware under a template

* `examples/clients/maxcut_service_client.py` gains `start_on_hardware(graph, template)` (the run ID at once;
  `nodes` is the graph's own unless given), `solve_on_hardware(...)` (waits, about 5 minutes a run) and
  `budget(template)` (the state, seconds and runs left in the UTC day), and `--template CODE` on its command
  line. It waits and tries again only on a `409` that carries `Retry-After` (another hardware run is going); a
  `403`, the template's refusal, is raised at once, and an interrupted hardware run is not asked for again.
  The service README's "From a web app" has the same in JavaScript. Tests run it against the service with
  IBM stood in, and against QWL's own template checks.

### The service runs a workload under an approval template (phase 3)

* `POST /workloads/{name}/runs` takes `"template": CODE` instead of `approval_code`: a run under a template a
  person approved at a terminal, with the planner's key and no person per call. QWL makes every template
  check (active, the workload as approved, the machine, the inputs, the approved circuits, the budget) before
  anything reaches IBM, and records the key's name in the template's ledger. `GET /templates` and
  `GET /templates/{code}` list the approved templates with their budget and the day's use;
  `POST /templates/{code}/revoke`, approvers only, stops one at once (`{"cancel": true}` also cancels its
  runs' jobs at IBM). No endpoint approves or resumes a template: that stays at a terminal, on the service's
  instance (`qwl-service-entrypoint qwl template approve FILE`, which runs it as the service's user).
* The service runs one hardware run at a time: a submission while another run has not finished gets `409`
  (`Retry-After: 60`), and an approval stays good. An interrupted hardware run's answer has a `note` on how a
  person continues it; the service does not.
* `service/workloads/maxcut-vqe.template.yaml`: MaxCut on 3 to 8 nodes (six circuits) and any graph, on
  `ibm_kingston`, 600 s a run, 1800 s and 6 runs a UTC day, until 2027-01-06.
* `qwl submit --template CODE --requester NAME` records who asked for the run, as `qwl_submit`'s
  `requester` does. Approval codes, template codes and workloads are unchanged.

### A run in a session is counted at what IBM charged for the session

* A run in `mode: session` or `mode: batch` reported its QPU usage as the sum of its jobs' figures. IBM
  charges a session for the time it holds the machine, between jobs too: on `ibm_kingston` a MaxCut run's
  31 jobs reported 63 s, and its session was charged 291 s (4.84 RUs). An approval template's ledger
  settled such a run at the smaller sum, so a template for a session workload could spend about four
  times its budget. Its script now records, once the session has closed, IBM's figure for the session
  (a `session_usage` event; each `job_usage` event names its session), and the run's `usage` counts
  that, with `basis: "session"` and the jobs' own sum as `jobs_seconds`. A run in a session without the
  session's figure is not settled: it counts at its reservation. Approval codes, template codes and
  workloads are unchanged; the generated script of a client run in a session or batch changes.

### The Render blueprint turns hardware on

* `render.yaml` sets `QWL_SERVICE_HARDWARE=1` (phase 2): the deployed service can plan, submit and
  collect runs on IBM machines. Each run still needs a plan that a person with an approver key read and
  approved, for one run. The approver keys and the IBM account are set in Render's dashboard, not in the
  file, and the service refuses to start with hardware on and no approver key. Approval codes, the
  language and existing workloads are unchanged.

### A submitted run in a session keeps its session until it ends

* `qwl submit` (and `qwl_submit`, and so the service) started every run with `--detach`, which ends the
  script's process at each job not yet finished. A session lives only as long as that process, so a
  `minimize` in `mode: session` opened a new session for every evaluation, and each waited in IBM's queue
  again: 30 evaluations, 30 trips through the queue, where the workload asked for one session. Found
  while preparing hardware runs on the Render service. A workload in `mode: session` is now started, and
  continued with `qwl collect --resume`, without `--detach`: its script holds the session until the run
  ends, as `qwl run` does, and `qwl collect` reports it `running` meanwhile. Other runs are unchanged.
  Approval codes and generated scripts are unchanged. SPEC.md section 10.

### A client for the service, for a web app's server

* `examples/clients/maxcut_service_client.py` calls the service's `maxcut-vqe` workload from a program,
  with Python's standard library only: `start(graph)` queues a simulation and returns its run ID,
  `check(run_id)` says how it stands, `solve(graph)` does both and waits, waiting its turn when the queue
  is full and asking again when a restart interrupted the run. The key comes from `QWL_KEY`, the address
  from `QWL_URL`. `service/README.md` ("From a web app") has the same calls in JavaScript.

### The service: a light health check, and a finished simulation says each thing once

* `GET /live` answers a host's frequent health checks without starting a `qwl` process: `200` while the
  service answers and its simulation queue runs, `503` if the queue has stopped. `render.yaml` uses it in
  place of `/health`, which Render called every few seconds, each call starting `qwl status`. `/health`
  is unchanged, for a person or a monitor.
* A finished simulation's answer no longer repeats QWL's record of the run beside the service's:
  `name`, `backend` (always empty for a simulation), `started`, `finished`, and an empty `jobs` are left
  out; `started_at` and `finished_at` stay.

### The service as an image, with queued simulations, and a Render blueprint (simulations only)

* `POST /workloads/{name}/simulations` queues a simulation and answers at once (`202`) with a run ID;
  `GET /runs/{run_id}` follows it to its outputs and expectations, or to the reasons it failed. For a web
  app whose requests should not wait while a workload runs. Simulations run one at a time, at most
  `QWL_SERVICE_QUEUE_LIMIT` (20) at once; their records survive a restart, which queues the waiting ones
  again and marks a running one interrupted. A workload's own `target.seed` still wins over a request's
  seed, and the answer then says so.
* `QWL_SERVICE_REQUIRE_KEYS=1` makes the service refuse to start without a key. It listens on `PORT` when
  `QWL_SERVICE_PORT` is not set.
* `service/Dockerfile` builds one image with QWL, the service and its workloads (the service's own and the
  MaxCut example as `maxcut-vqe`), running as an unprivileged user, with `QWL_HOME` at `/var/qwl`.
  `render.yaml` deploys it on Render: one instance, a persistent disk for `QWL_HOME`, hardware off and no
  IBM account. Nothing about hardware runs or approvals changes. `service/README.md`.

### A template can let a run input take any value the workload accepts

* A template input's rule may now be `any` (for example `graph: any`): a run may give that input any value
  the workload itself accepts, a list, a mapping, text or a number, in place of a value from a list or a
  range. It is for inputs that only feed the tasks, such as the graph of a MaxCut workload or the data of a
  `compute` task. At each run the value goes through the workload's own checks, and one they refuse is
  refused (check 4) with their reasons; a run whose inputs the workload cannot read is now refused under
  check 4 with those reasons, where it was check 2 with a general message.
* `qwl template plan` refuses `any` for a structural input (it changes the circuits, so each value has to
  be built and approved), and for an input that bounds a loop, names an observable's file, or is part of
  a `launch` task's command or environment.
* What an approved template's code covers is unchanged: the code still covers the template file, rules
  included, so a template with `any` has a code of its own. Existing templates and their codes keep their
  meaning; the template format stays at "1". SPEC.md 14.1.

### A managed workflow uploaded without its approval code does not use a QPU when called

* `qwl deploy --no-run` (and a bundle compiled without `--approve`) uploads a workflow that uses QPU time
  without the approval code of its plan, and its `deploy.py` refuses to run it. But IBM runs an uploaded
  workflow for any program that calls it (`ManagedWorkflowClient().load(title).run()`), and does not ask for
  QWL's code: such a call used QPU time on a workflow no person had approved. The entrypoint now carries
  the backend and the approval code it was compiled with (`MANAGED_QPU`, `APPROVAL`), and one that uses QPU
  time and was compiled without the code stops before anything else, with `cannot start: this workflow
  uses QPU time on ... and was compiled without the approval code of its plan`, and uses no QPU time. The
  managed-workflow stand-in runs the same entrypoint, so the same holds there. SPEC.md 9.3.
* **Approval codes change once** for every managed workflow on an IBM backend: the code covers the
  generated entrypoint, which now holds the check. Plan such a workflow again for its new code. A
  workflow already uploaded with its code is not affected until it is uploaded again. A workflow whose
  quantum tasks are simulated, or a dry run, needs no code, as before. Runs from here (client and Slurm)
  and approval templates keep their codes: those do not cover generated scripts.
* `examples/clients/maxcut_client.py` no longer suggests uploading with `--no-run`.

### The MaxCut example costs less per call

* `examples/15-maxcut-vqe.qwl.yaml` used about 11 s of QPU time per evaluation at IBM (663 s for one
  call, 60 evaluations), most of it the estimator's default error mitigation. It now asks for none
  (`resilience_level: 0`, no measurement twirling), 30 evaluations instead of 60, rotations only
  (`layers: 0`: six parameters, no two-qubit gates), and starts near an even superposition. On a
  simulated noisy device, over four graphs and three starting seeds, this found the largest cut every
  time, and its average shot came closer to it than the earlier settings did (93.7% of it on average,
  87% at worst, against 89% and 73%).
* The example's approval code changes, as the document does. No change to the language, to the
  generated files or to approval codes of other workloads.

### Example: MaxCut by VQE, called from a program with the graph of its choice

* New example `examples/15-maxcut-vqe.qwl.yaml`, with `examples/lib/maxcut.py`: the largest cut of a graph
  by `minimize` over a hardware-efficient ansatz, a sample of the best state, and a `compute` step that
  reads the cuts from it. The graph is a `list` input (edges `[i, j]` or `[i, j, weight]`). Two
  expectations: a largest cut is among the samples, and the average shot cuts at least 75% of it.
* `examples/profiles/maxcut-managed.yaml` makes it a managed workflow on `ibm_kingston`, in session mode,
  so the whole search runs at IBM. `examples/clients/maxcut_client.py` is what a web app's server does
  with it: start a job with a graph and return its ID at once, then report its status and, once it is
  done, its outputs, seed and expectations. It runs unchanged against the managed-workflow stand-in.
* Only the cost observable depends on the graph; the ansatz depends on the number of nodes alone. So the
  approved circuit is the one that runs whatever graph a caller passes, and a caller that passes another
  number of nodes is refused at IBM before the first task, with no QPU time used (tested). What costs QPU
  time (evaluations, precision, shots) is fixed in the document, not an input.
* No change to the language, to the generated files or to approval codes.

### What `qwl collect` says about a stand-in run on a QPU

* After a managed workflow ran on `ibm_kingston` through the stand-in (`--qpu`), `qwl collect` said its
  jobs were "submitted at IBM, not from here", which is wrong there, and did not name them. The run's
  `standin` now holds `qpu_jobs`, each with its task, ID and backend, read from the stand-in job's own
  record, and `usage_not_reported` says that they were submitted from this machine and that IBM has the
  usage of each by its ID. `qwl collect` prints them. SPEC.md 9.3.
* `qwl collect` put "(reported, not enforced)" after every stand-in usage note. It now follows only the
  notes that give figures.
* No change to the language, to the generated files or to approval codes.

### A stand-in job says what it used when its workflow names no compute profile

* A job of the managed-workflow stand-in measured its CPU time and peak memory, but said them only beside
  a compute profile's CPUs and memory. Without one, the only note was that IBM gives a default profile.
  It now says what it used (CPU seconds, wall time, CPUs on average, peak memory) whenever there is no
  size to set it beside. A stand-in set up earlier gets this when `qwl managed-standin DIR` is run again,
  which keeps its workflows, jobs and Python environments. SPEC.md 9.3.
* No change to the language, to the generated files or to approval codes.

### `qwl collect` prints a run's expectations

* `qwl collect RUN` printed a finished run's outputs and not what its expectations came to, which
  `qwl run` prints: a run that failed what its workload said to expect read as a success at a glance.
  It now prints the same summary (`expect  1 passed, 1 failed`, then each that did not pass). It was
  already in `--json` and in what the agent tools return. SPEC.md 14.
* No change to the language, to the generated files or to approval codes.

### The stand-in holds `least_busy` to its backends

* A managed workflow with `target.backend: least_busy`, run by hand (`deploy.py`) on a stand-in set up
  with `--qpu`, asked IBM's service for the least busy machine of the whole account. The stand-in limited
  only a backend asked for by name. It now holds `least_busy` and the backend listing to the backends it
  was set up with as well. (`qwl deploy --standin` already refused such a workflow before upload.) SPEC.md 9.3.
* No change to the language, to the generated files or to approval codes.

### Agents simulate managed workflows on the stand-in

* `qwl mcp --managed-standin DIR` lets `qwl_simulate` run a managed workflow on the managed-workflow
  stand-in in `DIR`, on this machine, as `qwl deploy --standin` does. Without the option,
  `qwl_simulate` refuses a managed workflow, as before.
  * The result has the outputs, the seed, the expectations, and `managed_standin`: what the job used,
    and what a run there has not shown.
  * A job that outlasts `timeout_seconds` is cancelled. `seed` is not taken; use `target.seed`.
* The server will not start with a folder that is not a stand-in, or with one set up with `--qpu`:
  a simulation never reaches IBM. `qwl_status` reports the stand-in as `managed_standin`.
* Such a run counts as a simulation of its document, as one from `qwl deploy --standin` does: failed
  expectations there withhold a hardware plan's approval code.
* No change to the language, to the generated files or to approval codes. SPEC.md 9.3, AGENTS-SETUP.md 2.

### `qwl deploy --standin DIR`

* `qwl deploy FILE --standin DIR` sends a managed workflow to the stand-in that
  `qwl managed-standin DIR` set up, instead of IBM, and `qwl collect` follows the run there.
  * It needs no IBM account, unless the workflow uses a backend the stand-in was set up with.
  * A workflow for a backend the stand-in lacks is refused before anything is uploaded.
  * The run's record and `qwl collect` say that it ran on the stand-in, what its job used beside its
    compute profile, and what a run there has not shown.
* **The safety model:** a collected stand-in run that simulated its quantum tasks counts as a
  simulation of its document, as a simulated run at IBM already did. If it failed its expectations,
  a hardware plan of the same document gets no approval code. This was decided by the owner, and the
  plan says when the run it names was on the stand-in.
* `qwl run` on a managed workflow now points to the stand-in as a way to try it here first.
* No change to the language, to the generated files or to approval codes. SPEC.md 9.3.

### A stand-in for IBM's managed-workflow service

* `qwl managed-standin DIR` writes a `qiskit_ibm_catalog` into `DIR/lib`. It keeps workflows in folders
  under `DIR` and runs their jobs on this machine. With `DIR/lib` first on `PYTHONPATH`, the `deploy.py`
  that `qwl compile` writes runs unchanged: upload, run, status, result, `--job` and cancelling. A job
  meets what it meets at IBM:
  * files kept from earlier uploads;
  * the wheel area and the variables IBM's environment sets;
  * a `qiskit_serverless` for its arguments, stages and result;
  * IBM's versions of the packages it uses from IBM's image, in a Python 3.12 environment made once and
    kept (`--python current`: this Python).
* Without `--qpu`, a job has no IBM credentials, no proxy and no saved account, and its Python processes
  reach this machine only. With `--qpu NAMES`, a job may use those backends; `deploy.py` still runs such a
  workflow only with the approval code of its plan.
* What a job used (CPU time, peak memory) is reported beside its `compute_profile`, not enforced. Every
  job's log lists what a job that ends there has not shown. SPEC.md 9.3.
* No change to the language, to the generated files or to approval codes.

### What `qwl collect` says about a managed run

* A managed workflow that ran on `ibm_kingston` and completed was reported with `tasks_completed: []`
  and nothing about QPU usage: it read as if no task had run and no QPU time had been used.
  `qwl deploy` now records the workload's tasks with the run, and once the workflow has completed,
  `tasks_completed` names them (a workflow that completed has run every one; until then, the tasks
  report their progress at IBM and the list stays empty). For a workflow on an IBM backend,
  `usage_not_reported` says that QWL does not fetch the QPU usage of its jobs, which are submitted at
  IBM; `qwl collect` prints both. SPEC.md 9.3.
* No change to the language, to the generated files or to approval codes.

### An index past the end of a sweep is refused before the run

* `${tasks.scan.counts[20]}` on a 5-point sweep was valid. The run then failed with
  `IndexError: list index out of range` once every task had finished: on a QPU, after its time was
  spent. The validator now works out a sample or estimate task's sweep shape from the document and
  the run's inputs (`--set` included; one level for parameters that advance together, one per swept
  parameter with `sweep: grid`) and refuses an index of `counts`, `samples`, `registers.<name>`,
  `values.<observable>` or `std_errors.<observable>` outside it, negative indexes included. A sweep
  only the run knows (bound from a task's result, or nested lists) is left to the run. SPEC.md 8.2.
* A workload with such an index could not have finished; one that could is unaffected. Approval
  codes are unchanged.

### The handoff note, after a managed workflow ran on a real QPU

* `HANDOFF.md` says how the managed workflow on `ibm_kingston` went and takes it off the open list,
  adds what `qwl collect` leaves out for a managed run and the second trial workflow at IBM, and
  says in the rules that hiding the IBM variables does not keep IBM out where an account is saved.
  No change to the language or to any code.

### The handoff note, after the templates were tried

* `HANDOFF.md` says how the owner's try of the approval templates went, adds what it taught (Python
  3.10 or later; an agent through the Claude desktop app; which IBM credentials are used, and
  resuming a run that failed to sign in), corrects what it said about the trial workflow left at IBM
  (IBM's client cannot delete it, and the console may not show it), and lists three more open
  items. No change to the language or to any code.

### The sweep example's last output

* `examples/02-sweep.qwl.yaml` had an output `halfway: ${tasks.scan.counts[2]}`, said to be the
  middle angle, pi/2. That holds only with the default 5 points: with 3 it was the last angle, with
  9 the third. Found running the example template on `ibm_kingston` with `points=3`. It is now
  `last: ${tasks.scan.counts[-1]}`, the angle pi, whatever the number of points. A test runs the
  sweep with 3 and 9 points. `TUTORIAL.md` section 2 shows the new output.
* SPEC.md section 3 says what the grammar already allowed: a negative index counts from the end.
* **Approval codes change** for `02-sweep.qwl.yaml` and for templates built on it: the example
  template's code goes from `cfd89a4022f8` to `3bff59027859`. A plan approved before must be
  planned again.

### An example template, and a handoff note

* `examples/sweep.template.yaml`: an approval template for `02-sweep.qwl.yaml`, with one templated
  input. A test plans it, approves it in the suite's own way, and checks two runs it refuses.
* `HANDOFF.md`: how a person tries the approval templates on their own computer, step by step,
  what is still open, and the rules a new session working on QWL follows.

No change to the language or to any code; approval codes are unchanged.

### Approval templates, part 6c: `revoke --cancel`

* **`qwl template revoke CODE --cancel`** also stops the runs under the template that are still
  going, and works on a template already revoked. Each such run submits no further job, a step
  of it still working here is stopped, and its jobs still queued or running at IBM are cancelled,
  with the session or batch they run in. Completed runs are left alone.
* Cancelling runs in a process of its own (`python -m qwl.cancel RUN_DIR`). It gets IBM's service
  from the run's own generated script, so it uses the run's account, and reads no credentials
  itself. Only the run's own script is ever signaled, never a process that has since taken its
  process ID.
* The ledger gets a `cancelled` line for each run: what was cancelled, what had already finished,
  and what could not be cancelled and why.

No tool revokes or cancels. No language change; template and approval codes are unchanged.

### Approval templates, part 6b: runs with more than one job

A run under a template was limited to one job. It can now have several quantum tasks, `minimize`
and `repeat` loops, and `mode: session` or `batch`, held to the same per-run budget.

* **Every run's jobs are bounded**: one per quantum task, `max_iterations` evaluations per
  `minimize`, and a `repeat`'s body `max_iterations` times. A loop bound must be a number or an
  input; the plan works the bound out with the inputs at their largest allowed values and is
  refused for a loop without one.
* **The per-run budget is shared between the jobs**: each gets `max_execution_time` of at most
  `per_run_seconds` divided by the bound for this run. A budget that leaves a job less than a
  second is refused. Sessions and batches also get `target.max_time` of at most `per_run_seconds`.
* **The script holds the run to the bound** (`JOB_LIMIT`): it refuses to submit one job more,
  counting jobs already on record when a run is continued, so an optimizer that would evaluate
  more than `max_iterations` times stops there.
* **A run whose template is no longer active submits no further job.** Collecting it still
  fetches the results of jobs already at IBM; its script refuses the next submission.
* **Usage is recorded for each `minimize` evaluation and each `calibrate` job**, so runs with
  them can be settled.
* `qwl template plan` shows the bound and each job's share.

Scripts of runs that are not under a template are unchanged apart from usage recording on an IBM
backend. Managed workflows are unchanged. No language change; template and approval codes are
unchanged.

### Approval templates, part 6a: the expectations breaker

* **A template suspends itself after three runs in a row fail their expectations.** When a run
  under a template with an `expect` section is collected, the ledger records once whether it
  passed (`judged`). On the third failure in a row the template is `suspended`: check 1 refuses
  new runs and a stopped run is not continued.
* **`qwl template resume CODE`** lifts it. Like approving, it takes a person at a terminal, who is
  shown the failed runs and types the template's code. No tool resumes a template.
* **A template plan is refused when the latest simulator run of the workload failed its
  expectations**, as a hardware plan is, with no override.
* `qwl collect` shows the template's state with a run under it; `qwl_templates` and
  `qwl template list` show `suspended`.

No language change; template and approval codes are unchanged.

### A workload with an `invoke` task cannot run under a template

A template's checks did not count an `invoke` task as QPU work. A template for a workload with
one sampling task and one `invoke` task was planned as valid and approved, and its run was
submitted, Function call included. The IBM Function's QPU time is outside the per-job cap and
the ledger.

* **`qwl template plan` refuses a workload with an `invoke` task**, so it gets no code.
* **Check 6 refuses such a run**, for a template approved before this.

No language change; template and approval codes are unchanged.

### Approval templates, part 5: templates through the MCP server

* **`qwl mcp --allow-templates`** lets agents submit runs under templates a person approved at a
  terminal. It is a switch of its own: `--allow-submit` does not turn it on, and it does not let
  an agent submit a plan by approval code.
* **`qwl_submit` takes `template`** instead of `approval_code` (exactly one of the two; the
  schema now requires only `backend`). Every check of a template run is made, and a refusal is an
  error naming the check. Without `document` and `path` the template's own workload runs, with
  its profiles. `requester`, at most 200 characters, is recorded with the run and in the ledger,
  not verified.
* **`qwl_templates`**, read-only, lists the templates: state, workload, input rules, machines,
  budget, expiry, today's use and what is left, and whether the server allows runs under them.
  No tool approves, changes or revokes a template.
* `qwl_status` reports `templates_enabled`. A server with templates allowed and submission
  not allowed still follows and continues runs under a template with `qwl_collect`.
* The skill, AGENTS-SETUP.md and README describe the switch; the server has eleven tools.

Nothing changes for a server started as before, and approval codes are unchanged. No language
change.

### A run under a template has to be the template's own workload

Check 2 recomputed the template's code from the workload file the template names, but did not
compare that workload with the document of the run. `qwl submit OTHER.qwl.yaml --template CODE`
therefore ran another document with the template's approved circuits. Such a document had
`shots: 100000` written into its task, past the template's rule of 4000, and was submitted;
only the per-run time cap still applied.

* **Check 2 now also compares the run's document with the template's workload**, loaded with
  the template's profiles and the run's inputs and backend, including the contents of every file
  it names. Anything else is refused as check 2.

Runs that were the template's own workload are unaffected. No language change, and template and
approval codes are unchanged.

### Approval templates, part 4: what IBM charged, and settling the ledger

* **A script run from here on an IBM backend records what IBM charged for each job**, once its
  result is in or it has failed at IBM: a `job_usage` event with the job's ID and
  `qpu_charge_time_seconds`. It waits for IBM to finish calculating usage, as a dry run does
  (`QWL_USAGE_WAIT`), and records no figure rather than a zero if IBM has not finished.
* **`qwl collect RUN` and `qwl_collect` show the run's `usage`**: QPU seconds in all, and the jobs
  without a figure.
* **A run under a template is settled when it is collected**: once every job it submitted has a
  figure, the ledger counts the run at what IBM charged instead of what it reserved (a `settled`
  line, written once). Without a figure it keeps counting at its reservation.
* **A stopped run under a template is continued only while the template is active** and its
  reservation has not been settled.
* `qwl template show CODE` gives the UTC day's total so far as `today`.

Managed workflows' entrypoints are unchanged, so their approval codes are too; approval codes of
other workloads do not cover the generated script and are unchanged. The evaluations of a
`minimize` do not record usage yet. No language change.

### An `invoke` task inside a managed workflow is an error

A trial at IBM, which used no QPU time, found that a managed workflow's job reaches only IBM's
private network: IBM's private API, IAM and serverless hosts answered, and `quantum.cloud.ibm.com`,
`iam.cloud.ibm.com` and PyPI did not. The Functions catalog client (`qiskit-ibm-catalog` 0.22.0,
the version that fits IBM's environment) connects to the public hosts, and an `invoke` task
there hung until the job was stopped. Such a workflow was accepted, its catalog wheel uploaded,
and it failed at IBM.

* **`invoke` inside a managed workflow is now a validation error**, which says to call the
  function from a workload run from here, before or after the workflow.
* The entrypoint no longer takes `qiskit-ibm-catalog` for an `invoke` task. It is uploaded only when
  the workload's `requires` names it.

QPU tasks in a managed workflow are not affected: the entrypoint gets its runtime service from
`qiskit_serverless.get_runtime_service()`, which uses IBM's private endpoint inside the job.

**What changes for existing workloads.** A managed workflow with an `invoke` task was valid and is
now an error; it could not have run. Nothing else changes, and approval codes are unchanged.
There is no language change beyond that rule.

### Approval templates, part 3: runs under a template

* **`qwl submit FILE --backend NAME --template CODE`** submits a run under an approved template,
  in place of an approval code. Seven checks come first, each named when it refuses: the template
  is active; the workload, profiles and files are the ones it covers; the backend is listed; every
  input is within its rule; the saved circuits of the run's combination are the approved ones,
  and the run is handed those; the run is one job; and the day's budget can take it.
* **The per-run budget is IBM's `max_execution_time`** on every job of the run. IBM counts it in
  QPU seconds and stops a job that goes over, though not to the second.
* **The day's budget is reserved in the template's ledger under a lock**, so that runs at once
  cannot overshoot it together; a reservation counts as used until it is settled.
* For now a template run is one job: one quantum task, no loops, no session or batch.

Approval codes and runs without a template are unchanged.

### Approval templates, part 2: approving, listing, revoking, expiring

* **`qwl template approve TEMPLATE`** shows the plan and registers the template when the person
  types its code. It needs a terminal for its input and output, so scripts and agents cannot
  approve one; no MCP tool approves, changes or revokes a template.
* **The store**, under QWL's home in `templates/<code>/`: the file as approved, what it covers, the
  saved circuits of every structural combination, and a ledger.
* **`qwl template list`, `show CODE` and `revoke CODE`.** A template is active, revoked or expired
  (after its last UTC day). Revoking is immediate and not undone; approving the file again
  registers it afresh.

Nothing can be submitted under a template yet. Nothing else changes.

### Approval templates, part 1: the template file and its plan

The first step of `design/approval-templates.md`. A template approves one workload for a range of
inputs, a list of machines and a QPU budget, until a date. This step adds the file and its plan:

* **The template file** (`qwl_template: "1"`), with its own schema: the workload and profiles, a
  rule for each input a run may set, the machines, the budget in QPU seconds per run and per UTC
  day, and an expiry at most 90 days ahead. `least_busy` is not accepted.
* **`qwl template plan TEMPLATE`** sorts the inputs into run inputs and structural ones (those that
  can change a circuit, which need a finite list of values), builds the circuits of every
  structural combination (at most 64), and gives the template's code. It approves nothing, and
  contacts nobody.

Nothing can be submitted under a template yet. Approval codes, and every workload, are unchanged.
### A managed run reports its seed and its expectations

A managed workflow's entrypoint saved its outputs only. Its seed, and what its `expect` section came
to, stayed in its state folder at IBM, which goes with the job. So `qwl collect` could say
neither, and a simulation in IBM's environment that failed its expectations did not stop a
hardware plan of the same document, as a local simulation does.

* **The entrypoint saves its run record beside the outputs**, under `_qwl`: the seed, how the run
  ended, the document identifier and the expectations. No output can have that name.
* **`deploy.py` takes it out of the result**, prints the seed and the expectations, and keeps it
  in its record. The outputs it prints are as before.
* **`qwl collect` reports `seed`, `expectations` and `expectations_passed`** for a managed run.
  A collected managed simulation counts as the latest simulation of its document, so if it failed
  its expectations a hardware plan of that document gets no approval code.

**What changes for existing workloads.** The result a managed job saves at IBM has one more key,
`_qwl`; whoever reads it with IBM's own tools sees it beside the outputs. Every managed
workflow's approval code changes, because the entrypoint changed: plan again before deploying.
There is no language change.

### A managed workflow runs only with the files of its plan

IBM adds an upload's files to what earlier uploads under the same title left, and nothing removed
them. A trial at IBM found three files of earlier uploads still in a workflow's folder. A module
left there, or one the workflow calls without uploading it, was imported at IBM, and the approval
code did not cover it. A missing `include` file was only a warning.

* **Every file a managed workflow names has to be there**: a missing `include` entry or circuit or
  observable file is an error in `qwl validate`, `plan`, `compile` and `deploy`.
* **A module of the workload's own that it calls has to be uploaded**: one beside the workload
  that `include` leaves out is an error, which says to add it to `runtime.include`.
* **`qwl compile` clears `source/`**, as it does `wheels/`, so a file of an earlier compile into
  the same folder is not uploaded.
* **`deploy.py` checks `source/` against the planned files** (SHA-256) before it contacts IBM,
  and refuses with status 5 if they differ. After the upload it removes every other file from the
  workflow's folder at IBM, and says which (`files: N removed from an earlier upload (...)`).
* **The entrypoint checks the files beside it before anything is imported from them**: each
  uploaded file has to be the planned one, and no module the plan does not name may be there.
  Otherwise it stops with `cannot start: the files beside the entrypoint are not the ones of the
  plan, ...`, before any QPU time is used.

**What changes for existing workloads.** **Every managed workflow's approval code changes**: the
entrypoint now carries the SHA-256 of each uploaded file. Plan a managed workflow again before
deploying it. A managed workflow that names a missing file, or calls a module beside it without
uploading it, was valid and is now an error: at IBM it would have failed, or run a file the plan
did not cover. Other workloads, and their approval codes, are unchanged. There is no language
change.

### Managed workflows upload, as wheels, the packages IBM's environment lacks

A managed workflow got none of the packages it needed beyond IBM's environment, in two ways:

* **`deploy.py` asked IBM to install them with `dependencies=`.** The client accepts that and
  ignores it ("deprecated and no longer installs anything"). A trial at IBM confirmed it: a
  workflow that needed `qiskit-ibm-catalog` stopped with `cannot start: ... is not installed here`.
* **`runtime.wheels` were uploaded and never installed.**

So example 08 as a managed workflow, an `invoke` task, or any `requires` package the environment
lacks could not run there. IBM's way now is to upload such packages as wheels into the workflow's
file area, and to install them from the entrypoint.

* **IBM's environment is a measured snapshot**, `src/qwl/data/managed-image.json`. It holds 192
  packages, Python 3.12.15 and glibc 2.34, and `tools/snapshot_managed_image.py` regenerates it
  with a workflow at IBM that uses no QPU time. IBM's own list leaves out most of it, Qiskit
  included.
* **What the environment has is used as it is. Every other package the entrypoint needs is
  uploaded as a wheel**, together with what it needs in turn.
  * Each is the version installed here, where that fits the environment. Otherwise it is the
    newest that fits, and the plan says why. Today that means `qiskit-ibm-catalog 0.22.0`,
    because 0.22.1 needs `qiskit-serverless~=0.38.1` and IBM has 0.38.0.
  * Wheels come from PyPI, or with `--wheelhouse DIR` (also `QWL_WHEELHOUSE`) from that folder
    only. They are kept in QWL's home with the list that was worked out.
  * A version under `requires` that IBM's environment contradicts is a conflict.
    `--ignore-conflicts` (on `qwl plan`, `compile` and `deploy`) uploads it in IBM's version's
    place. `qiskit`, `qiskit-ibm-runtime`, `qiskit-serverless` and `numpy` are never replaced.
* **The approval code covers every wheel's file name and SHA-256.**
  * `deploy.py` refuses wheels that are not the planned ones (status 5) before it contacts IBM.
  * After the upload, it removes every wheel from the workflow's file area, because IBM's
    installer would install any it found, and then uploads the planned ones.
  * The entrypoint checks, before anything imports a package, that the file area holds exactly
    the planned files. Then it installs them offline, first on the path. A difference stops it
    with `cannot start: the uploaded wheels are not the ones of the plan, ...`, before any QPU
    time is used.
* **Other changes:**
  * `dependencies=` and the comparison with IBM's `dependency_report` are gone, and so is
    `deploy.py --ignore-conflicts`.
  * `requirements.txt` for a managed workflow lists each package with the version it has at IBM.
  * The plan lists the wheels.
  * The warnings `deploy.py` prints are kept in the run's log instead of being silenced.
  * The `ibm` and `hpc` extras name `packaging`, which works out the wheels.

**What changes for existing workloads.** **Every managed workflow's approval code changes**: it
covers the wheels instead of the list of packages for IBM to install, and the entrypoint changed.
Plan a managed workflow again before deploying it. Planning and compiling one that needs a
package outside IBM's environment now downloads that package's wheel. `runtime.wheels` are now
installed, as documented. Approval codes of other workloads are unchanged. There is no language
change.

### Generated scripts accept qiskit-ibm-runtime 0.51, as in IBM's managed environment

IBM's managed environment has `qiskit-ibm-runtime` 0.51.0, and a generated script asked for 0.52 or
newer, so a managed workflow that targets a backend or a fake backend refused to start there.

* A script that uses IBM's primitives now needs `qiskit-ibm-runtime>=0.51` (in `requirements.txt`
  and in the check at its start). Checked before lowering it: every name a script imports from the
  client exists in 0.51.0, with the same signatures where it matters; the primitives' options are
  identical to the 0.52.1 snapshot; `qiskit-noise-learning` asks for 0.51 or newer itself; the
  examples run on the simulators in a copy of IBM's environment; and a dry run of the Bell example
  from 0.51.0 against IBM was priced as usual, on the mock device, with no QPU time.
* QWL itself still installs and is checked against 0.52.

**What changes for existing workloads.** `requirements.txt` says `>=0.51`. **The approval code of
every managed workflow that uses IBM's primitives changes**, because the entrypoint's check
changed: plan it again before deploying it. Approval codes of other workloads are unchanged.

### The script checks every package it needs before it starts

A script that learned noise without `qiskit-noise-learning` installed passed its checks at the
start, and stopped at its first task with `MissingOptionalLibraryError`: the runtime client loads
that package itself, and the start of a run checked only `qiskit-ibm-runtime` and the packages
under `requires.python`. Found in IBM's managed environment, which lacks the package.

* The start of every run (and `python workload.py --preflight`) now checks every package that
  `requirements.txt` lists for the script, with the specifier QWL gives it, as it checks
  `requires.python`: `cannot start: qiskit-noise-learning is not installed`, with the hint to
  `pip install -r requirements.txt`. A version that does not fit reads
  `qiskit-ibm-runtime 0.50.0 is installed, and this script needs >=0.51`.
* The managed workflow entrypoint does not check `qiskit-ibm-catalog` unless a task invokes a
  function: only `deploy.py` uses it.
* `--preflight` counts these packages: `preflight: ready (3 package(s), ...)`.

**What changes for existing workloads.** A script now refuses to start where a listed package is
missing or older than QWL asks for (for example `qiskit` before 2.3, or `samplomatic` before
0.18), instead of failing or misbehaving later. **The approval code of every managed workflow
changes**, because it covers the generated entrypoint and the entrypoint's check changed: plan a
managed workflow again before deploying it. Approval codes of other workloads are unchanged.

### The service: a quicker machine check, and advice about queues

* Right before submitting, the service asks IBM about the planned machine only, as `qwl plan` does
  (`python -m qwl.ibm backends --name NAME`), instead of listing every machine. Measured against
  IBM: 6.1 s instead of 10.6 s.
* A plan on a machine with jobs waiting, or one that is not ready, carries `queue_advice`. It says
  that IBM reports a job as running while it waits at the machine, and names up to four ready
  machines with enough qubits and fewer jobs waiting. The list is asked for while the plan is
  being made.

**What changes for existing workloads.** Nothing. Approval codes are unchanged.

### The service: named approvers, and one run per approval

Any caller of `/plan` was given the approval code, and a code could be used again, so a script could
plan and submit, and submit again, with no person in between.

* Two roles, each with API keys: planners (applications) and approvers (people). The service is
  given SHA-256 hashes of the keys (`QWL_SERVICE_PLANNER_KEYS`, `QWL_SERVICE_APPROVER_KEYS`), and
  `python -m qwl_service new-key NAME` makes one. Once there are keys, every endpoint but `/health`
  needs one. The service refuses to start with hardware on and no approver key.
* `POST /plans/{code}/approve`, for approvers only, approves a plan. `GET /plans/{code}` shows it.
* `POST /workloads/{name}/runs` needs an approved plan for the same workload, backend and inputs,
  approved within `QWL_SERVICE_APPROVAL_HOURS` (24). Each approval allows one run. A run whose
  submission had an unknown outcome spends it too. A plan made again needs approving again.
* Each run records who planned, approved and submitted it.

**What changes for existing workloads.** Nothing in QWL: approval codes and `qwl submit` are
unchanged. Clients of the service send a key, and get an approval before each hardware run.

### A prototype HTTP service: `service/`

A small FastAPI service runs the workloads in one directory on the server, on request. It uses the
`qwl` command line as its engine (`--json` throughout) and changes nothing in QWL itself.

* Simulations run at once: `POST /workloads/{name}/simulate` returns the outputs and each
  expectation's result.
* Hardware is off unless `QWL_SERVICE_HARDWARE=1`. With it on, a run on a quantum computer goes
  plan → a person reviews it → `POST /workloads/{name}/runs` with the plan's approval code. The
  service never makes a code, refuses a run without one, and lists the backends again right before
  submitting. QWL checks the code as it does for `qwl submit`. The request returns a `run_id`, and
  a background collector calls `qwl collect` until the run finishes.
* Requests cannot carry a workload, code or credentials. Run records live under `QWL_HOME`, so they
  survive restarts.

**What changes for existing workloads.** Nothing. Approval codes are unchanged.

### Managed workflows declare their Python dependencies

`deploy.py` built `ManagedWorkflow(...)` without `dependencies=`, so the packages under the
workload's `requires` never reached IBM, and the uploaded workflow failed when its entrypoint
imported them.

* `deploy.py` now passes `dependencies`: every package under `requires`, and every package the
  generated entrypoint uses that the managed environment may lack (`qiskit-aer` on a simulator
  target, an addon a `compute` task calls, `samplomatic`).
* Each is pinned to the version installed where `qwl compile` runs, unless the document gives a
  specifier. The same pins are written to `requirements.txt`. The compiler says when a package
  is not installed and so cannot be pinned.
* Before uploading, `deploy.py` compares the list with what IBM's environment holds and reports
  a package IBM ships in another version as a conflict; nothing is then uploaded
  (`--ignore-conflicts` overrides).
* The managed entrypoint makes the preflight checks before its first task, as every run does.

**What changes for existing workloads.** A managed workflow's `requirements.txt` now has pinned
versions for the packages IBM is asked to install. Other runtimes are unchanged.

### `qwl status` lists every host QWL needs, and a blocked host is named

`qwl status` listed four hosts as what a network must allow. Managed workflows and the Functions
catalog also need `qiskit-serverless.quantum.ibm.com`, and their results are downloaded from an
IBM Cloud Object Storage host. Blocked, the first looked like a credentials problem
("Credentials couldn't be verified") and the second like a lost result.

* `qwl status` (and `qwl_status`) has `hosts`: the hosts feature by feature, for the job
  service, managed workflows, the Functions catalog and result storage. The storage host depends
  on the region; it is filled in from the region of the instance when that is written as a CRN,
  and marked as likely, not certain. `ibm_hosts` is unchanged.
* When a connection to an IBM host fails, QWL names the host and says to allow it, in
  `qwl backends`, `qwl plan`, `qwl run` and the generated `deploy.py`, ahead of the client's
  own message.

**What changes for existing workloads.** Nothing.

### Managed workflows: approval for hardware, and results that survive a failed download

For `runtime: managed_workflow`, QWL wrote `deploy.py` and left the upload and the run to it,
outside the plan and its approval code: a workflow compiled with `--backend` used QPU time with
no plan shown. `deploy.py` also ran, waited and downloaded in one go, so when the download
failed the result was out of reach.

* `qwl deploy FILE` uploads a workload as a managed workflow and starts it without waiting. It
  records the run and IBM's job ID at once, in a run folder like any other. `qwl collect RUN`
  (and `qwl_collect`) asks IBM where the job stands and downloads the result once it is there. A
  failed download leaves the run collectable.
* A workflow that uses QPU time needs the approval code of its plan: `qwl deploy --approve
  CODE`. `qwl plan` lists what would be uploaded. For a managed workflow the code also covers
  the generated entrypoint, the included files and wheels, and the packages IBM installs.
  Uploading alone (`--no-run`) needs no code, and says what it uploads.
* `qwl compile --approve CODE` writes a `deploy.py` that may run such a workflow. Without the
  code, `deploy.py` uploads it and refuses to run it.
* An approved workflow's entrypoint compares the circuits it builds at IBM with the plan's
  before its first task, and stops if one differs.
* `deploy.py` on its own: it prints the job's ID as soon as the job exists, `--no-wait` stops
  there, and `--job JOB_ID` fetches the result of an earlier job.

**What changes for existing workloads.** A `deploy.py` compiled for an IBM backend without
`--approve` no longer runs the workflow; it says how to. Approval codes of managed workflows
change, because they cover more. Simulator-target workflows deploy as before.

### `qwl status --online` reports the plan and the services the account can use

Nothing in QWL said whether an account could use managed workflows or Qiskit Functions. The only
way to find out was to upload a workflow, which is a visible action on the account.

* `qwl status --online` (and `qwl_status` with `online: true`) asks IBM read-only questions and
  adds `ibm_online`: the plan of the instance in use, and whether the account can use the job
  service, dry runs, managed workflows and the Functions catalog, each as `yes`, `no` or
  `unknown` with what the answer rests on.
* Nothing is uploaded, run or created to find out. Where reading cannot settle a fact (whether
  an account that has uploaded no workflow may upload one), the answer is `unknown`.
* Without `--online`, `qwl status` contacts nobody, as before.

**What changes for existing workloads.** Nothing.

### The approval code covers what actually runs, and a plan checks it against the machine

The approval code covered only the YAML document. The circuit that a `python:` source builds,
the contents of `qasm_file` and `qpy_file`, and the code of `compute` steps could all change
between the plan a person approved and the run that was submitted, under one code. A plan for a
hardware backend also did not look at what the machine supports: a circuit with a `for` loop
planned without a note, and IBM refused it only when it was submitted.

* `qwl validate` and `qwl plan` (and the `qwl_validate` and `qwl_plan` tools) now build every
  circuit, whatever its source. The approval code covers the document, every built circuit (the
  hash of its canonical form, OpenQASM 3 as Qiskit exports it) and the contents of every file
  the workload names: OpenQASM, QPY and observable files, the source of the Python modules it
  calls, and the scripts its `launch` tasks start.
* A plan saves the built circuits under its code, and `qwl run`, `qwl submit` and `qwl_submit`
  give the script exactly those circuits. Where no saved plan is found, the circuits are built
  again and compared with the code; a mismatch refuses the run.
* The canonical form writes every angle in full and includes the global phase, so two circuits
  that differ by less than Qiskit's exporter would show (an angle within about 1e-9 of a
  fraction of π) do not share a code.
* A circuit built by Python code is built twice, in two processes. If the two differ, that is a
  validation error for hardware and a note for simulators.
* A plan lists, for each circuit, qubits, two-qubit gates and depth, as written and as compiled
  for the target.
* For an IBM backend, the question a plan already asked IBM about the queue now also checks
  each built circuit against the backend's `Target`: unsupported control flow (`for_loop`,
  `while_loop`, `if_else`, `switch_case`) and too many qubits are plan errors that name the
  circuit and the operation. `qwl plan` on the command line now does what the `qwl_plan` tool
  does, queue and machine check included.

**What changes for existing workloads.** Approval codes change once, with this version: a code
from an earlier plan no longer matches, so plan again. `qwl validate` now needs the workload's
circuits to build where it runs (a missing data file or module is reported there, not at run
time); on a machine without Qiskit nothing is built and a note says so. A hardware workload
whose circuit comes out differently on each build no longer validates until its parameters are
frozen.

### Every run has a seed, and records it

Two runs of the same workload on a simulator used to give different answers, with nothing to
repeat either of them by, unless the document set `target.seed`.

* A run of a document with no `target.seed` now chooses a seed, writes it to the run record
  (`run.json` in the state directory) and prints it after the run. `qwl run --seed N`, the
  generated script's `--seed N` and the `seed` argument of the `qwl_simulate` tool repeat a
  recorded run exactly.
* The seed reaches everything random in a run: simulator sampling, the transpiler,
  `initial: {random: {}}` of a `minimize` that has no seed of its own, and Python's and NumPy's
  global random generators.
* A `compute` function that has a parameter named `seed` is now given one, unless the workload
  passes `seed` in `args`.
* A seed written in the document always wins and behaves as before.

**What changes for existing workloads.** Nothing changes for a workload that sets `target.seed`,
except that a `minimize` with `initial: {random: {}}` (no seed of its own) and a `compute`
function with a `seed` parameter now follow that seed instead of drawing fresh values. A workload
without a seed still gives different results from run to run, as before; the difference is that
each run can now be repeated. To get one fixed result every time, write `target: {seed: N}`.

### Every run is kept

`qwl run` kept one state directory per workload, so each run replaced the results of the one
before, and a run of an edited document was refused with a message that pointed towards deleting
the directory.

* Every run now has a directory of its own, `.qwl/<name>/runs/<run id>/`, with a record
  (`run.json`: ID, times, status, target, inputs, seed), its event log, task results and
  outputs. `.qwl/<name>/latest` points at the newest run. Nothing a run wrote is replaced.
* `--resume` continues the latest run of this document and these inputs that did not finish;
  `--resume RUN_ID` names the run. A run of another version of the document or of other inputs
  is never picked up, and is no longer a reason to refuse: a plain run is always a new run.
* `qwl collect` and the `qwl_collect` tool list local runs and simulations beside hardware
  runs, with run ID, time, target, seed, status and outputs.
* Slurm: each run's jobs read and write only that run's directory. `submit.sh` makes a new
  run directory for every submission; `QWL_STATE_DIR` still chooses it from outside.
* `qwl runs prune --keep N | --older-than AGE` removes finished runs when asked. Nothing is
  removed automatically.
* A run that an earlier QWL kept directly in `.qwl/<name>/` is still found: `--resume` continues
  it in place, and a job it is waiting for is collected, not submitted again.

**What changes for existing workloads.** Results are now in `.qwl/<name>/latest/outputs.json`
(or the run's own folder), not `.qwl/<name>/outputs.json`. Generated Slurm job files no longer
export `QWL_STATE_DIR` from `runtime.state_dir`: that folder now holds `runs/` and `latest`.
A script started with `QWL_STATE_DIR` set behaves as before, with one difference: starting a
new run in a directory that already holds one moves the earlier run's files into `earlier/`
there instead of deleting them. `--force` no longer deletes anything either.

### A workload can say what a correct result looks like: `expect`

Validation checked structure, not science, and there was nowhere to state the expected outcome.
A weak circuit that produced only 12 distinct bitstrings went unflagged.

* New optional top-level section `expect`: a list of expectations, each naming a value by
  reference and making one comparison: `below`, `at_most`, `above`, `at_least`, `equals` (the
  words of a repeat's `until`, with a number or a reference on the other side), or `only_keys`
  with a `tolerance` for a histogram of counts. Each may have a `name` and a `note`.
* Expectations are evaluated after every run, on simulators and hardware alike, and reported as
  passed, failed or not evaluated (with the reason) in the result, the run record
  (`expectations`, and `expect.json`) and the summary `qwl run` prints. A failed expectation
  never takes the outputs away.
* `qwl plan` for a hardware backend says whether the latest simulator run of the same document
  passed its expectations, and gives no approval code if it failed them, unless
  `--allow-failed-expect` (`allow_failed_expect` for the `qwl_plan` tool) is given.
* `qwl validate --static` checks the document alone, for editors such as the workload bench.
* New example: `examples/14-expectations.qwl.yaml`.

**What changes for existing workloads.** Nothing: the section is optional and the language
version is still `0.3`.

### An interrupted `minimize` is continued without paying again

`minimize` kept its evaluations in memory until the loop ended. An interruption left nothing
behind, `--resume` evaluated every point again, and on hardware, where each evaluation is an IBM
job, that paid again for everything before the interruption. While the loop ran, the record
listed no job IDs.

* Each evaluation is recorded as it completes, in `<task>.evals.jsonl` in the run's directory:
  its number, the parameter values, the value, the standard error and the IBM job ID. On
  hardware the job ID is on record before the job is waited for.
* `--resume` restarts the optimizer from the same point with the run's seed and answers each
  evaluation from the record, matched on the exact parameter values. Only evaluations that are
  not on record are run or submitted; a job that was submitted and not collected is fetched by
  its ID. The result is that of an uninterrupted run with the same seed. If the optimizer
  leaves the recorded path, the script says so and goes on, still paying only for new points.
* The loop prints the evaluation count and the best value so far, unless `-q`. `qwl collect`
  shows the count and the job IDs for a running or interrupted loop.
* `repeat`: inside an interrupted iteration, the tasks that had finished are kept, so a resumed
  run neither runs nor fetches them again. (Whole iterations were already kept.)

**What changes for existing workloads.** A local run of a workload with `minimize` now prints
progress lines on standard error (not with `-q`). Results are unchanged.

### The classical side is checked before any quantum task runs

`validate` and `plan` accepted workloads whose classical steps could not run: a package under
`requires` that was not installed, a misspelled `compute` function. The quantum task ran first, so
on hardware the typo surfaced after a queue wait and QPU time.

* A preflight now checks that every package under `requires.python` is installed and satisfies
  its version specifier, that every `compute` module, Python circuit source and Python
  observable imports and its function exists, and that the arguments fit the function's
  signature. It also covers what was checked before: launch programs and MPI launchers.
* It runs in `qwl validate` and `qwl plan` (and the `qwl_validate` and `qwl_plan` tools), and
  at the start of every run before the first task. `python workload.py --preflight` runs it
  alone.
* Slurm, one job per task: `submit.sh` submits `qwl-preflight.sbatch` first, in the jobs' own
  environment, and every task's job depends on it. The stand-in runs it too.
* Messages carry their place, for example `tasks.post: compute 'steps:psot': module 'steps' has
  no 'psot'; did you mean 'post'?`, and a missing package keeps the
  `pip install -r requirements.txt` hint.

**What changes for existing workloads.** `qwl validate` now reports a missing package or
function as an error for a workload that runs on this machine (the `client` runtime); for
`slurm` and `managed_workflow` workloads it is a note. Generated scripts import the workload's
own modules when they are first used, not when the script starts. Slurm pipelines have one more
job.

### The Slurm stand-in reports what each job used, and what it did not test

The run summary said only `scheduler QWL's Slurm stand-in` and listed jobs as `COMPLETED`,
which reads as "this will work on the cluster". A job that allocated 3 GB with `memory: 1G`
completed, and two independent jobs ran one after the other.

* The stand-in measures each job's peak memory (all its processes together), CPU time and wall
  time, and records and prints them beside what the job requested.
* A job that goes over its memory request is ended with the state `OUT_OF_MEMORY`, as Slurm
  names it, and the run fails. `QWL_STANDIN_MEMORY=warn` lets the job finish and only reports
  the overrun.
* Every run summary, and the `qwl_simulate` result (`slurm.not_tested`), lists what the
  stand-in did not test.
* Jobs whose dependencies are met run at the same time, as far as the CPUs they request fit the
  machine (`QWL_STANDIN_CPUS`; 1 runs one job at a time).
* A job that exceeds its `walltime` is still cancelled, as before.

**What changes for existing workloads.** A workload whose job uses more memory than its
`resources.memory` now fails on the stand-in, as it would on a cluster. Independent jobs run
side by side, so a run through the stand-in can use more of the machine at once.
