# Tutorials

Two ways in, depending on what you want.

| You want to | Read | Needs |
|---|---|---|
| Learn quantum computing by asking Claude for experiments | The course, in four parts (below) | QWL set up with [INSTALL.md](../INSTALL.md). Nothing else for most of it: it runs on simulators |
| Learn the QWL language itself, typing commands | [TUTORIAL.md](../TUTORIAL.md) | Python and a terminal |

The course's lessons are requests in ordinary English, so any agent set up with
QWL can follow them ([AGENTS-SETUP.md](../AGENTS-SETUP.md) covers agents other
than Claude Code on the web).

## The course

Eighteen lessons, each a request to Claude, its result, and how to read it.
No mathematics is assumed.

| Part | Lessons | What it covers |
|---|---|---|
| [1. Foundations](course-1-foundations.md) | 1 to 6 | One qubit, entanglement, rotations, averages, the uncertainty principle, and how to tell an entangled pair from an ordinary one |
| [2. Real machines](course-2-real-machines.md) | 7 to 9 | Noise, a first run on a real IBM quantum computer, and how results worsen as circuits grow |
| [3. Algorithms and accuracy](course-3-algorithms.md) | 10 to 14 | Teleportation, repairing an error, Grover's search, Bell's test, and error mitigation |
| [4. Solving problems](course-4-solving-problems.md) | 15 to 18 | Tuning a circuit automatically, quantum and classical steps taking turns, the energy of a chain of magnets on a real machine, and the path to a supercomputer |

Only lesson 8 needs to run on a real machine, and it can be read without being
run. Results quoted from real machines are from runs on record, with the
machine and the date.

Every lesson's documents have been run, by the tests, on the simulators. What
an agent makes of each lesson's request is a separate matter. Lesson 18 has
been given to an agent as written and came back as the lesson shows; the other
lessons have not yet been tried that way.

Every QWL document in these pages is checked and run by the test suite. The
course's charts are drawn from the numbers in its tables by
`tools/make_tutorial_figures.py`.

## A talk to go with them

[Concepts over syntax: learning Qiskit with an AI coding agent and
QWL](../presentations/concepts-over-syntax/README.md) is an eleven-slide talk for
developers on the idea behind these pages: as learners prompt more and type
less, what they need to know moves from syntax to concepts. It shows a Bell
pair in one file, MaxCut by VQE in one session on ibm_kingston, the six
places a workload runs, the MaxCut demo with a diagram of how it runs, and
the whole language on one slide.
Open its `preview.html` in a browser to read the slides.
