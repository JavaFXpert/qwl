# Workload bench and workload preview

Two ways to look at a QWL workload without reading its YAML.

| File | What it is |
|---|---|
| `index.html` | The **workload bench**: a page that shows each workload's circuit, tasks and settings, observables and YAML, and lets you change values with controls (shots, precision, mitigation level, parameter sweeps, run inputs, observables). It runs as a Claude artifact. |
| `preview.js` | The **workload preview**: draws one workload as a single PNG (circuit, tasks and settings, observables, inputs, outputs). Runs anywhere, with no artifact needed. |
| `qwlpy.js` | Helpers both use: find a Python that can read YAML, and run `qwl validate`. |
| `test/run.js` | A test of the bench page, with every example in `examples/` and the workloads in `test/fixtures/`. |

The preview is a picture of a workload. It is not `qwl card`, which prints the
language reference card.

## The workload preview

```
node tools/bench/preview.js examples/02-sweep.qwl.yaml            # writes examples/02-sweep.preview.png
node tools/bench/preview.js examples/02-sweep.qwl.yaml out.png
```

It needs `qwl` on the PATH, and Node with the `playwright` package and its
Chromium (`npm install playwright`, then `npx playwright install chromium`). It
reads the YAML with the Python that `qwl` was installed into; set `QWL_PYTHON`
to use another Python that can import `yaml`.

## The workload bench

The bench is a single HTML page that uses the Claude artifact runtime
(`window.claude`): a database for the workloads and for your edits, and
comments to wake the Claude conversation that made it. To use it, ask Claude to
publish `tools/bench/index.html` as an artifact of yours and to add your
workloads to it. Each workload gets its own link, such as `#ghz-phase`.

### What it stores

Two collections, one document per workload, keyed by the workload's `name`:

- `workloads/<name>`: what Claude last wrote.

  | Field | Meaning |
  |---|---|
  | `name`, `file` | the workload's name and its file path |
  | `version` | counts up by one each time Claude writes the workload |
  | `doc` | the workload as JSON (the parsed YAML) |
  | `yaml` | the YAML text as written |
  | `validation` | the result of `qwl validate --json` |
  | `updated_at` | when Claude wrote it |

- `edits/<name>`: what you sent from the page.

  | Field | Meaning |
  |---|---|
  | `doc`, `yaml` | your edited workload |
  | `base_version` | the version you edited |
  | `status` | `pending`, then `applied` or `rejected` |
  | `applied_version` | the version Claude wrote for it |
  | `message` | Claude's note on the result |

The page never runs anything. It changes values in a draft, keeps the draft in
the browser until you send it, and checks it as you go: shots, precision,
bindings, sweep lengths, observable sizes and references to inputs. A draft
with problems cannot be sent.

### The round trip

1. You change values on the page and press **Send changes to Claude**.
2. The page saves your edit as `edits/<name>` with status `pending`. If the
   conversation that made the bench is open, it also sends that conversation
   a comment asking Claude to apply the edit. Otherwise it tells you what to
   say to Claude.
3. Claude reads the edit and writes it to the workload file. It then validates
   and simulates the workload.
4. Claude saves the new version to `workloads/<name>` and marks the edit
   `applied` (or `rejected`, with the reason). It also replies on the page.

Sending an edit only changes the file and runs the simulator. Running on a
quantum computer still goes through the usual QWL steps in
`skill/quantum-workload/SKILL.md`: plan, approval code and your yes.

## The test

```
node tools/bench/test/run.js
node tools/bench/test/run.js --keep /tmp/bench    # also keep the edited YAML and screenshots
```

The test loads the page in Chromium with a stand-in for the artifact runtime
and checks four things:

- every workload reads back from the YAML tab as the same document;
- edits made with the controls produce YAML that `qwl validate` accepts, and
  bad values are refused;
- Send saves the edit, and sends a comment only when a conversation is
  available;
- the page has no script errors, and nothing on a phone-width screen scrolls
  sideways.

It needs the same things as the preview. The fixtures are two demo workloads.
`ghz-fidelity` estimates 15 stabilizers of a 4-qubit GHZ state. `ghz-phase`
sweeps two parameters and has run inputs, a sparse observable and measurement
twirling. Together they exercise the editors that the examples do not.
