# Concepts over syntax: learning Qiskit with an AI coding agent and QWL

An eleven-slide talk for developers: as learners prompt more and type less, what
they need to know moves from syntax to concepts, and QWL keeps those concepts
in a file they can read.

| # | Slide | What it shows |
|---|---|---|
| 1 | Cover | The argument, and a link to this repository |
| 2 | More prompting, less typing | The shift from typing code to describing experiments |
| 3 | A prompt is only as good as the concepts behind it | The same request with and without the concepts |
| 4 | QWL in one file: a Bell pair | The file the agent writes and the result it gets |
| 5 | QWL, the Quantum Workload Language, on one slide | A one-page reference, colour-coded by what each piece is (keyword, your value, output, description): the file's sections and targets, circuits and observables, and the verbs with what each gives back |
| 6 | How the agent reaches QWL, and QWL reaches IBM | A diagram: an AI coding agent reaches the qwl package through the MCP tools, or the command line as a fallback; a web app through the HTTP service; the package simulates locally and reaches IBM only for an approved plan or template |
| 7 | A real workload on a real machine, in one session | MaxCut by VQE on an envelope graph, on ibm_kingston, 9 December 2026 |
| 8 | The Python the workload calls, and the cut it found | `cost` and `best_cut` from `examples/lib/maxcut.py`, and the cut drawn |
| 9 | One workload file, six places to run it | Simulator, simulated device, IBM hardware, managed workflow, Slurm, an application tier |
| 10 | The MaxCut demo at runtime | A diagram: the page, the demo's server, the QWL service (with Aer) and an IBM quantum computer, and where QWL sits |
| 11 | The application tier, live: MaxCut by VQE | The [MaxCut demo](https://maxcut-demo.onrender.com/) |

Each slide has speaker notes.

## Files

- `preview.html`: the whole deck on one page. Open it in a browser to read the
  slides; the speaker notes are hidden there.
- `concepts-over-syntax.html`: the same page as one file, with the styles and the
  screenshot inside it, to download, open or send on its own.
- `concepts-over-syntax.pdf`: the deck as a PDF, one 16:9 slide per page, with
  its fonts embedded and its links clickable. No speaker notes.
- `project/`: the deck's source, as the Claude Slides artifact stores it:
  `deck.json` (order, sections, fonts), `deck.css` (the shared look) and one
  file per slide in `slides/`, with the speaker notes in each `<aside>`.
- `images/maxcut-demo.webp`: the screenshot on slide 11. In `project/` the slide
  points to it by its uploaded address, `/_blob/1aaf5891a44ae0791a9d88bbb775e57a`.
- `build_preview.py`: rebuilds `preview.html` and `concepts-over-syntax.html`
  from `project/`:

  ```bash
  python3 build_preview.py .
  ```

- `build_pdf.js`: prints `preview.html` to the PDF with Playwright's Chromium,
  after `build_preview.py`:

  ```bash
  node build_pdf.js "$PWD/preview.html" concepts-over-syntax.pdf
  ```

The figures on slides 7 and 8 are from the run on record: plan c62167e8e1d1,
run maxcut-vqe-20261209-042225-2cbb, 31 jobs in one session on ibm_kingston.
