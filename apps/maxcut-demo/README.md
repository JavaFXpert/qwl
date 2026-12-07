# MaxCut demo

A web page that shows MaxCut solved by VQE: you draw a graph, press Simulate, and watch the cut form as the
optimizer works. It is a **prototype**: it replays recorded runs and does not call the service yet.

* `web/` is the page: plain JavaScript modules, SVG and CSS, with no build step.
  * `js/model.js` holds the mathematics. The circuit is one RY per qubit, so its state is a product state
    and every picture is exact.
  * `js/app.js` draws the page.
  * `css/looks.css` holds three looks (Drafting sheet, Instrument, Datasheet) as design tokens; the footer's
    Look menu switches between them.
* `web/data/recorded.json` holds runs of `examples/15-maxcut-vqe.qwl.yaml` on the ideal simulator, one for
  each preset graph: every optimizer step, the outputs and the task timings.
  `tools/record.py` makes it; it runs locally and contacts nothing.
* A graph that is not a preset is solved in the browser by a simple pattern search, and the page says it is
  a stand-in, not COBYLA.
* "Run on IBM hardware" replays the simulator's numbers and says so. The presenter's sign-in is a mock that
  accepts any passphrase.

To look at it:

```
cd apps/maxcut-demo/web && python3 -m http.server 8765      # then open http://127.0.0.1:8765
```

What the page may say: it is about Qiskit and IBM Quantum. It names neither the workload language nor where
the service runs; `tests/test_maxcut_demo.py` checks that, and that the recordings agree with `model.js`.

Still to come, each as its own change: the service shows a run's optimizer steps, and a small server for the
demo holds its own planner key, checks the presenter's passphrase, and sends real runs.
