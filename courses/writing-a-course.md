# Writing a course

How to write a lesson that the QWL companion can teach. [README.md](README.md) describes the format, key by
key; this page is about what to put in it. Part 1, [foundations/](foundations/course.yaml), is the worked
example throughout, and every rule here was learned by playing its lessons with a student
([the design](../design/course-companion.md) has those trials).

## What the companion does with your words

The companion takes a student through your script one step at a time. Three things follow from how it works.

* **Claude is given nothing ahead of the step in hand.** It cannot repair a vague request toward the answer,
  because it does not know the answer. So a step has to stand on what the student has been told so far.
* **Your words are said as they are.** `tell`, `reading`, `notice` and the hints are given to the student in
  your words. Write them for a student, not as notes to the companion.
* **The engine judges, not Claude**, wherever it can: whether a circuit is the lesson's, which choice is
  right, whether a run reaches a goal. Only a typed answer is Claude's to judge, against your rule.

## A lesson

A lesson is about fifteen minutes and one idea, with three or four new words. Its usual shape:

1. a `tell` with the idea;
2. an `experiment`, which the student asks for, predicts and then sees run;
3. a `check` that the run was understood;
4. a `challenge`, where the student works out what to ask for;
5. a closing `tell` that says what was just learned.

Outline it first as a table of steps, one line each, and play it by hand with someone before writing it
out: you as the companion, working only from the outline. Every lesson of Part 1 that was written without
that had to be rewritten after a student took it.

## Eleven rules

**1. The first request of a new kind is given.** A request that needs words the student has never put in a
request (a parameter, an estimate) is `wording: given`, with the sentence to send. The next of its kind is
a small change to one they have sent, and is theirs to word. In Part 1 the first experiment of the course,
the first open angle and the first `estimate` are given; "Z and X" in lesson 5 is the student's own.

**2. A goal names what to ask for.** `request` says the circuit or the question in the lesson's words: "the
same circuit with a second H gate before the measurement". It leaves out only the one thing the student is
meant to think of, such as the measurement. A goal worded in the abstract so as not to hand over the words
("the average answer to the Z question, asked for directly") left a student with nothing to say.

**3. One new word at a time, beside what it names.** Introduce a word where the student can see the thing:
"observable" in the `reading` of the document that has an `observables` section, not two paragraphs before
it. Give a rule with one worked example: "600 zeros and 400 ones score 200 in total, and 200 / 1000 is 0.2".

**4. A check runs forwards before one runs backwards.** "750 zeros and 250 ones: what is the average?" took
one try. "The average is 0.5: in what share of the shots is the answer 0?" took three. If the lesson needs
the backward step, put the forward one first and let a `tell` state the pair.

**5. A challenge says what to use.** Name the result or the picture the answer can be read from ("your
curve from lesson 3"), and give the form of the request where that form is new ("Estimate Z at an angle of
..."). The student still has to find the answer.

**6. A number has a window.** A challenge on a number tells the student what passes, and the engine says it
for you from the rule. Choose the number and the window as "Numbers and chance" below says.

**7. Point only at what the student can see.** A conversation scrolls. By the time a step asks about "your
table" or "the circuit", that table or circuit is a long way up, or in another lesson. A step that starts
from a circuit has it shown again by `from`. A step that leans on a circuit or a result names it with
`recall`, and the companion shows it before the question. Write "shown above", and say which it is ("your
curve from lesson 3"). A hint that points at a table points at one the step has just shown.

**8. Show a fact; do not cite a lesson.** "Lesson 5 gives a way to find out" hands a student a conclusion
from another day. Where a step needs a fact from an earlier lesson, show the circuit and the run that
established it (`recall`), or have the student run a thirty-second experiment that shows it again.

**9. Say it in the words of what the student did.** "An H gate just before the measurement" is something a
student has done. "Asked X" and "a glove pair of the 11 kind" are an author's shorthand, each defined once
and then used as if everyday. Name a thing after the student has seen it, and keep one word for one
thing: in Part 1 a *shot* is one go and a *run* is a thousand of them, and a lesson that called a shot a
run lost its student.

**10. One change at a time, to a circuit that is shown.** No step asks for a circuit of several parts from
scratch after the first lessons. Each starts from a circuit drawn with the step and changes one thing.

**11. Run it before you conclude from it.** "That is true of every state" does not follow from nine
angles. Say what the student saw, and say plainly when the rest is to be taken on trust for now.

## Writing each kind of step

### `tell`

Say the idea, then stop. A `tell` is shown with the step that follows it, so read the two together.

* **Do not answer the prediction that follows.** "H gives each answer half of the time" before an
  experiment that asks what H gives has taught nothing. Say what the gate is; let the run say what it does.
* **Do not answer the check that follows**, either in a `tell` or in the `notice` before it.
* A closing `tell` is the place for the conclusion, and for what the next lesson will do with it.

### `experiment`

* **What the student asks for.** For a workload that samples, the circuit, measurement included. For one
  that estimates, the question as well. The values of a sweep and the number of shots are yours, and arrive
  with the lesson's document; `reading` explains them.
* **`from`.** Start from a workload the student has already made where you can, so that the request is one
  change. The companion shows that circuit again with the step, as its drawing and its document, so write
  "the circuit shown above", and say which circuit it is when it is not the last one ("your first circuit of
  lesson 3"). Do not write "the circuit on screen": the student last saw it some way up the conversation.
* **`reading`** explains what is new in the document and in the drawing, a line or two each. It is said
  before the run, so it says nothing of the result.
* **`predict` and `choices`.** Put what the student already knows into the question, since the question may
  cover what was written above it. Make the tempting wrong answers the choices: what a coin would do, what
  the last experiment did. Any answer moves on, and a prediction the run contradicts is the lesson working.
* **`shows`** is what makes `outcome` the right choice. The check of a course runs the workload and holds
  you to it.
* **`notice`** says what the run showed and what follows from it, in the order the student should take it
  in.
* **`beside`** brings back the student's own earlier run when the comparison is the point.

### `check`

* **With choices** where one fact or one sum settles it. The choices are shown bare, so each has to make
  sense on its own, and the wrong ones should be the mistakes a student makes (0.88 for the share of zeros).
* **Typed** where the student has to give a reason. `passes_when` says what a passing answer has to
  contain, and is as strict as you write it: "Says no, and that both give only 00 and 11" will not pass a
  bare "no".

### `challenge`

* Say the whole goal. "The two qubits always disagree" alone is met by a circuit with no superposition in
  it; "with each of them still random on its own" is the rest of it.
* Whatever the student needs and cannot work out, such as a gate they have not met, goes in a `tell` before
  the challenge, not in a hint.
* `solution` is a workload that passes, and `from` one that does not. The check of a course runs both.

## Numbers and chance

A result from `estimate` on the ideal simulator is exact. A share of the shots is not: a share p from n
shots strays from its true value by about √(p(1−p)/n), which is 0.016 for 60% of 1000 shots.

* **Give a rule about a share a `within` of at least three times that**, or your own answer fails now and
  then. The check of a course notes a rule that does not.
* **Choose the goal so that the results a student already has miss it clearly.** Lesson 3 first asked for
  "about three quarters". The nearest point of the student's curve was 69%, and with 70% to 80% passing,
  about one run in four of that wrong answer would have passed. It now asks for 60%, with 55% to 65%
  passing: the two nearest points are 50% and 69%, and the answer has to be read from between them.

## Hints

A student can ask for a hint at any step that is not a prediction. Write two for each step the student
words or works out:

1. a pointer to what is on screen or in an earlier result ("Between which two of your nine angles does 60%
   fall?");
2. a smaller step. For an experiment this can be the request itself ("Ask: add an H gate after the RY
   gate, before the measurement"). For a check it is never the answer, and for a challenge never the change
   to make.

Where a request leaves out something the student is meant to think of, a hint leaves it out too, or only
points at it: "Think about what a circuit needs at its end."

## Asides

`asides` are not steps. They are for the student who asks: the maths, a picture, a "what if". The companion
draws on them when a question calls for one and may offer them at the end of a lesson. Put there whatever
is true and interesting and not needed for the next step.

## Workloads

* One circuit to a step. Where two circuits are compared, make two steps.
* A workload is a whole QWL document with its task and its output, named as the file is.
* Keep to circuits and counts until a lesson needs more. A workload that names code is checked and taught
  only where the person who runs QWL allows it ([README.md](README.md), "Checking a course").

## A cold read

Before a student's time is spent, have the lesson read by someone who has not seen it: a person, or a
fresh AI agent given nothing but what a student is shown, in order (the words, and a note of each picture
that appears), after the lessons before it. Ask them, as a beginner, for every word used as if known,
everything pointed at that is not shown at that moment, every place they could not tell what to type,
every conclusion that goes further than what was run, and every answer given away before its question.
A cold read of lessons 5 and 6 of Part 1 found a dozen such faults in each, and changed the order of both.

## Check it, then take it

```
qwl course check courses/foundations
```

The check runs every workload on the ideal simulator and holds the script to what the runs show. It cannot
tell you how the lesson teaches. For that, take it yourself in a session: put the course's folder in
`~/.qwl/courses` on the session's machine, or name its place in `QWL_COURSES`, and say "Start the ...
course". Then play it badly as well as well:

* leave the measurement out of a request;
* pick the wrong prediction;
* answer a check wrongly twice;
* fail a challenge with the nearest wrong answer;
* ask for a hint at each step;
* ask a question of your own in the middle of a step.

What to look for: a place where you did not know what to say, a result that was shown without the picture
that would have explained it, and an answer you were given before you were asked for it.
