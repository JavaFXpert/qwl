# Workload bench and workload preview

Two ways to look at a QWL workload without reading its YAML.

| File | What it is |
|---|---|
| `index.html` | The **workload bench**: a page that shows each workload's circuit, tasks, target, observables and YAML, and lets you change its settings with controls instead of editing YAML. It runs as a Claude artifact. |
| `preview.js` | The **workload preview**: draws one workload as a single PNG (circuit, tasks and settings, observables, inputs, outputs). Runs anywhere, with no artifact needed. |
| `qwlpy.js` | Helpers both use: find a Python that can read YAML, and run `qwl validate --static`: what the document says, with nothing built, since a workload's own code is not beside a file the bench holds. |
| `catalog.js` | Writes the bench's **catalog** into `index.html`: the fields of QWL and the options of the primitives, taken from `schema/qwl-0.3.schema.json` and `src/qwl/data/options.json`. |
| `test/run.js` | A test of the bench page, with every example in `examples/` and the workloads in `test/fixtures/`. |
| `test/mutants.js` | Breaks the page on purpose, one editor at a time, and makes sure `test/run.js` notices. |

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

The bench (people also say "the QWL workbench") is a single HTML page that uses
the Claude artifact runtime (`window.claude`): a database for the workloads and
for your edits, and comments to wake the Claude conversation that made it. To
use it, ask Claude to publish `tools/bench/index.html` as an artifact of yours
and to add your workloads to it. Each workload gets its own link, such as
`#ghz-phase`.

### What it stores

Two collections, one document per workload, keyed by the workload's `name`:

- `workloads/<name>`: what Claude last wrote.

  | Field | Meaning |
  |---|---|
  | `name`, `file` | the workload's name and its file path |
  | `version` | counts up by one each time Claude writes the workload |
  | `doc` | the workload as JSON (the parsed YAML) |
  | `doc_json` | the same workload as one piece of JSON text, with its keys in the order of the file |
  | `yaml` | the YAML text as written |
  | `validation` | the result of `qwl validate --json` |
  | `updated_at` | when Claude wrote it |

  The database gives `doc` back with its keys in alphabetical order, and in a
  workload the order of some keys matters: named registers
  (`qubits: {msg: 1, link: 2}`) and the parameters of a grid sweep. So the page
  reads the workload from `doc_json`, and falls back to `doc` for a workload
  written without it. Whoever writes a workload writes both.

- `edits/<name>`: what you sent from the page.

  | Field | Meaning |
  |---|---|
  | `doc`, `yaml` | your edited workload; `yaml` has the keys in order, `doc` comes back sorted |
  | `base_version` | the version you edited |
  | `status` | `pending`, then `applied` or `rejected` |
  | `applied_version` | the version Claude wrote for it |
  | `message` | Claude's note on the result |
  | `name`, `file`, `sent_at` | the workload's name and file, and when you sent the edit |

The page never runs anything. It changes values in a draft, keeps the draft in
the browser until you send it, and checks it as you go. A draft with problems
cannot be sent, and each problem says what to type instead.

### What you can change

| Tab | Settings |
|---|---|
| Circuit | the gates of each circuit written as gates (see "The gates of a circuit"); the settings of each circuit (see "The settings of a circuit"): qubits and classical bits as one number or as named registers, the names of its parameters, `description`, `measure_all`, `transpile`, `boxing`; for a circuit that is not written as gates, its source and what the source takes |
| Tasks | the circuit a task runs, or its list of circuits (see "What a task runs"); shots, precision, parameter values and sweeps, and every option of the task's primitive (see below); shots, precision or a parameter can be set by an input; every other field of every verb (see "The other fields of a task"); `defaults`: shots, precision and options for all tasks of one verb |
| Target | where the workload runs (ideal simulator, a fake backend, Aer, an IBM backend by name or the least busy one with `min_qubits`), `seed`, `mode` and `max_time`, `max_execution_time`, `dry_run`, `use_fractional_gates`, and the `transpile` settings |
| Inputs | each input's name, value, type and description; add and remove inputs; where each input is used |
| Outputs | each output's name and the value it shows, picked from what the tasks produce or typed as a reference; add and remove outputs |
| Observables | each observable's name, its terms (Pauli labels with coefficients, or the `sparse` form: letters, qubits, coefficient, with `num_qubits`), its description; add and remove terms and observables; switch between full labels and sparse terms |

Choosing an IBM backend on the Target tab only writes its name into the
workload. Nothing on the page submits a job.

#### The settings of a circuit

The Circuit tab draws each circuit that is written as gates, and under it has a
list of the circuit's operations (see "The gates of a circuit") and a card
with the circuit's settings.

- **Qubits and classical bits.** One number, or named registers with a size
  each. "Name the registers" turns a number into one register (`q` or `c`,
  the names QWL gives them); "Use one number" turns registers back into their
  total, and is offered only when the gates do not use the register names. A
  register can be added, resized and removed. The page checks the gates
  against the sizes as `qwl validate` does, so a size that leaves a gate
  without its qubit is refused, with the gate and the size it needs. A whole
  register of qubits is measured into a register of the same size
  (`{data: final}`), so giving one of the two another size is refused too,
  with the measurement and both sizes. When an input sets a size
  (`qubits: ${inputs.n}`), the gates are checked against the number the input
  holds, and such a problem starts with the input ("with input n at 2, it
  uses qubit 5 ..."); changing the input on the Inputs tab is checked the same
  way. While a circuit has such a problem it is not drawn.
- **Parameters.** Each parameter has a box for its name. A new name is written
  into the list, into every angle of the circuit's gates that uses the
  parameter, and into the values that tasks give it (`bind`, also in a list of
  circuits and in a task inside a `repeat`), which keep their order. A name is
  refused when it is not a QWL name, is `pi`, is a word that Python keeps for
  itself (`lambda`, `in`, `not`, ...), or is another parameter of the circuit.
  QWL refuses a parameter that no gate uses, so a parameter goes when the last
  gate that uses it is changed or removed (see "The gates of a circuit"). When
  a workload arrives with a parameter that no gate uses, the page says so at
  its name and offers Remove, which also removes the values tasks give it.
- **`description`, `measure_all`, `transpile` and `boxing`**, added from "Add
  a setting" and removed with Remove. `measure_all` is drawn. Removing the
  boxing of a circuit that a task runs with `randomizations`, or learns the
  noise of, is refused, with the task named.
- **A circuit that is not written as gates** (OpenQASM text, an OpenQASM or
  QPY file, the Qiskit circuit library, a Python function) shows its source
  as text, with `args` for a Python function and `index` for a QPY file. It is
  not drawn, and it has no qubits, classical bits or parameters to set, since
  QWL takes those from the source.

A circuit of more than 128 qubits is described, not drawn. In a drawing, a
column is as wide as its widest gate, so a long angle does not run into the
gate after it.

Every sample, estimate, execute, learn_noise and minimize task has an
**Options** section with the options of its primitive, in the groups the
catalog has them in: error mitigation (`resilience_level` and `resilience`:
measurement mitigation, ZNE noise factors and extrapolators, PEC, a learned
noise model), twirling, dynamical decoupling, execution, environment and
simulator, with the ungrouped ones under General. A group that has something
set is open and says how many.

An option that takes a Python object, such as `resilience.layer_noise_model`,
is set by a reference to a task's result (`${tasks.learn.result}`). Learning
the noise is the `learn_noise` verb: qiskit-ibm-runtime 0.52 has no
layer-noise-learning options on the Estimator.

The page shows what the workload sets and offers everything else under **Add a
setting**. An option you add starts at the primitive's own default.

Renaming an observable renames it in the tasks that measure or minimize it and
in every reference to it or to its values (`${tasks.scan.values.xxx}`).
Removing one takes it out of the tasks that measure it and removes the outputs
that show it; the card says so beforehand. An observable that a minimize task
minimizes cannot be removed. Observables given by `file` or `python` are shown
as text fields; the page never opens the file or runs the function.

An input's value is saved as you type it: `pi/3` stays `pi/3`, and the page
shows the number QWL will work it out to. An input with a type or a
description is written in the long form (`type`, `default`, `description`);
with neither it goes back to the short form. The page follows QWL's reading of
a value: an input with no declared type, or declared `integer` or `number`, is
worked out when it is an expression; one declared `text` never is. Renaming an
input renames every reference to it, including one inside a circuit. An input
that something uses cannot be removed until that place has its own value.

The page refuses an input whose value does not suit the place that uses it,
such as text for shots, as `qwl validate` does.

The Outputs tab offers, for each task, the values that kind of task produces:
a histogram for a sample task, a value and a standard error for each
observable of an estimate task, each circuit by its index when a task runs a
list, a repeat's state, and so on. Anything else is typed as a reference, for
example `${tasks.scan.values.xxx[3]}` for one parameter point. A reference to
something that does not exist is refused, with the reason.

#### The gates of a circuit

Under the drawing of a circuit written as gates is the list of its operations,
in the order they run. Choosing one opens it, marks it in the drawing, and
shows what can be changed:

- **A gate**: which gate it is (every gate in `src/qwl/gates.py`; those that
  need more qubits than the circuit has are off), its angles, and its qubits.
  Another gate keeps the angles and qubits it can take; a new angle starts at
  `pi/2`, and a new qubit is the first one the gate does not use yet. Choosing
  a qubit the gate already uses exchanges the two. A gate on one qubit can act
  on several (`h: [0, 1]`): each can be taken out, and one more added.
- **An angle** is typed as QWL writes it: numbers, `pi`, the circuit's
  parameters, `+ - * / **`, brackets, and `${inputs.name}`. One that cannot be
  read is refused where it is typed, and the gate stays as it was.
- **A measurement**: each qubit and the classical bit it is read into; a
  measurement can be taken out and one more qubit added, which is read into
  the first classical bit the operation does not write yet. A measurement of
  a whole register (`{data: final}`) is shown, not changed.
- **`reset`, a barrier on some qubits, `delay`**: their qubits, and for a delay
  how long it lasts and in which unit.
- **Move earlier, Move later, Remove**, for every operation. An `if`, a loop
  or a box moves and goes whole; what is inside is not changed on the page. A
  circuit keeps at least one operation.
- **Add an operation**, from the list under the operations: any gate, a
  measurement, `measure_all`, a reset, a barrier on all or on some qubits, a
  delay. It goes after the open operation, or at the end when none is open,
  and opens. It starts on the first qubits of the circuit, with each angle at
  `pi/2`; a measurement reads the first qubit into the first classical bit,
  and a delay lasts 16 dt.

Qubits are chosen from a list. When the size of the circuit comes from an
input, or the circuit has more than 256 qubits, they are typed. A typed qubit
is checked like a chosen one: against the size of the circuit, which is the
number the input holds when an input sets it.

**A change that would leave a problem is not made.** The page works out the
workload as it would be, runs its checks, and refuses the change when a
problem appears that was not there before, with that problem as the reason.
So removing the only measurement of a circuit that is sampled is refused, and
so is a change that leaves one of a vector of parameters without a gate. A
problem that was already there does not stop other changes, and can be put
right here: a gate on a qubit the circuit has not shows that qubit marked,
and another can be chosen.

**Parameters follow the gates.** When a change leaves a parameter without any
gate, the parameter is removed, with the values tasks give it, since QWL
refuses a parameter no gate uses. The open operation says so beforehand when
it is the only one that uses a parameter. Undo brings all of it back.

**A new parameter is made by typing its name in an angle.** A name that is
not a parameter yet is not taken at once: the page says so and offers "Make
... a parameter". That adds the name to the circuit's parameters, sets the
angle, and gives the parameter the value 0 in every task that runs the
circuit (in `bind`, in its entry of a list of circuits, and in the starting
point of a `minimize` that lists one value per parameter), since a run needs a
value for each. Change the value on the Tasks tab. A name that QWL does not
take for a parameter (a capital letter, `pi`, a word of Python) gets no
offer.

Not on the page: what is inside an `if`, a loop or a box; an `instruction`;
a measurement of a whole register; making a vector of parameters, or making
one longer or shorter (a change that leaves one of a vector without a gate is
refused). Ask Claude for these.

#### The other fields of a task

Each task's card has a **Settings of this task** section with the rest of its
fields, built from the catalog: what the task sets is shown, and everything
else its verb takes is under **Add a setting**.

| Verb | Fields |
|---|---|
| every verb | `description`, and `needs` (the other tasks, as switches) |
| `sample`, `estimate` | `dry_run` |
| `execute` | `as`, `randomizations`, `shape`, `samplex_arguments`, `chunk_size`, `meas_level`, `noise_maps`, `dry_run` |
| `learn_noise` | the circuits to learn (as switches), `implementation`, `dry_run` |
| `calibrate` | what is calibrated (only `target`) |
| `minimize` | the observable and the circuit (chosen from the workload's own), `initial`, `optimizer` (`method`, `tolerance`, `max_iterations`, `options`), `precision` |
| `compute` | the function (`python: module:function`, a text field), `args`, `resources` |
| `launch` | the program and its arguments, `files`, `stdin`, `env`, `mpi`, `capture`, `timeout`, `resources` |
| `invoke` | the function, `service`, `args` |
| `repeat` | `max_iterations`, `state`, `update`, `until` |

A mapping (`args`, `state`, `update`, `files`, `env`, `samplex_arguments`,
`optimizer.options`) is shown as one box for each entry, with a way to add and
remove entries. A value is read as a number, text, `true` or `false`, a
reference, or JSON for a list or a mapping. The program of a `launch` task has
one box for each argument; a new argument goes at the end.

A field a task cannot do without has no Remove button: what the task runs,
`shots` for `execute`, `circuit` and `initial` for `minimize`, `max_iterations`
for `repeat`, the function of `compute`.

#### What a task runs

A `sample`, `estimate` or `execute` task has a picker for its circuit. Another
circuit keeps the values of the parameters it also has and drops the others;
a parameter that is new to the task then asks for a value. The page says what
else no longer fits (a circuit that measures nothing under `sample`, an
observable of another width, a reference to a register the new circuit does
not have).

A task that runs a list of circuits shows each one in its place, with:

- a picker for the circuit;
- the values of its parameters, with the same editor as a task that runs one
  circuit (one value, list, range, from an input, every combination);
- for `estimate`, the observables it measures;
- its other settings (`as`, `randomizations`, `chunk_size`, ...);
- Remove, unless it is the only circuit, or something uses its results. The
  page names what uses them (`output teleported`). Removing a circuit moves
  the results of the circuits after it up one place, and the page rewrites the
  references to them (`${tasks.run.counts[2]}` becomes `[1]`). While a
  reference counts from the end (`[-1]`), no circuit can be removed.

"Add a circuit" puts a circuit at the end of the list; in an `estimate` list
it starts with the observables of the one before it. A circuit written by its
name alone becomes an entry (`circuit: name`) when it gets a value or a
setting.

For a circuit that is not written as gates (OpenQASM, a file, the library, a
Python function) the page cannot see the parameters. It shows the values the
task gives, each with Remove, and a box to give a value to a parameter by
name. A list of lists there is shown and left alone.

A value for a parameter that the circuit does not have is refused, with
Remove. A `bind` that is one reference is shown as that, with a button to set
each parameter on the page instead.

Not on the page: turning a task that runs one circuit into a list or back,
reordering a list, adding and removing tasks or circuits, and the tasks inside
a `repeat` (each has its own card, but the loop keeps the tasks it has).

The page checks these fields as `qwl validate` does: a field of another verb,
`randomizations` on a circuit that is not boxed, `randomizations` with `shape`,
a starting point with the wrong number of values, an `until` that is not one
comparison, an `update` of something `state` does not declare, a catalog
function with no provider, a dry run of one task where the target cannot price
it, and so on. A reference is taken only where the schema takes one.

The page is stricter than `qwl validate` in two places. It draws every point
of a sweep, so a range takes at most 1000 points; QWL has no such limit. And
it does not take a text field with nothing in it (`description: ""`): remove
the field instead. Otherwise the two refuse the same things, and the test
compares them. That includes four things neither refuses yet, on the width of
an observable and on `initial_layout`: section 13 of `SPEC.md` lists them.

**Defaults for tasks**, at the top of the Tasks tab, holds what every task of
one verb takes unless it sets its own. It offers only what QWL uses: shots and
options for sample and execute, precision and options for estimate and
minimize, options for learn_noise. (The schema also accepts, say,
`defaults.estimate.shots`; nothing reads it, and `qwl validate` notes it.) The
card says which tasks take each default, and a task says what defaults gives
it.

Shots are a whole number of at least 1 and a precision is above 0, in a task
and in defaults; the limits come from the schema. A setting you
add is written where the schema puts it, and one you remove leaves no empty
section behind.

### The YAML tab

The YAML tab shows the workload as it will be sent, with the lines you have
changed highlighted. It also shows which keys belong to QWL and which are
yours:

- **Bold** is a word of QWL: a section (`circuits`, `tasks`), a field (`qubits`,
  `shots`, `bind`), a verb (`sample`), a gate or another operation (`h`,
  `measure`, `if`, `measure_all`), a key of a range (`from`, `to`, `points`).
  Spell it differently and `qwl validate` refuses the workload. Of
  `ry(theta)` only `ry` is bold.
- **Underlined** is a name the workload gives: an input, a circuit, a
  register, an observable, a task, a parameter under `bind`, an output, what a
  loop carries. You may call it what you like, as long as what refers to it
  uses the same name.
- Plain is neither: the options of a primitive and the arguments of Aer and of
  the transpiler (Qiskit's words), the arguments of a function, the labels of
  an observable, the qubits of a measurement, file names, packages, and `x-`
  keys.

So in `tasks: {table: {sample: bell}}`, `tasks` and `sample` are bold and
`table` is underlined. The marks are only on the page: Copy, Send and the
comparison with the last version use the text without them.

The page does not keep a list of QWL's words. It reads them from the schema,
through the catalog below. The schema leaves two places open, and the catalog
fills them in from the code that checks them: the operations of a circuit
(the gates and the other operations in `src/qwl/gates.py`) and the values
under `bind` (parameter names, and the keys of a range in
`src/qwl/validate.py`).

### The catalog

The page does not list QWL's fields or the primitives' options by hand. They
are in a catalog inside `index.html`, which `catalog.js` builds from the
schema, from the options snapshot, from the table of gates in
`src/qwl/gates.py`, and from the keys of a range in `src/qwl/validate.py`:

```
node tools/bench/catalog.js            # after changing the schema, the snapshot, the gates or the keys of a range
node tools/bench/catalog.js --check    # exit 1 if index.html is out of date
```

The snapshot records each option's type, choices, limits and default, so the
page can offer the right control for it and refuse a bad value. After upgrading
qiskit-ibm-runtime, run `python tools/snapshot_options.py` and then
`node tools/bench/catalog.js`.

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

Any Claude session that has the QWL skill can do steps 3 and 4, since the
skill carries them (`skill/quantum-workload/SKILL.md`, "The workload bench").
Only the conversation that made the bench is woken by Send. In another one,
say "apply my edit".

Sending an edit only changes the file and runs the simulator. Running on a
quantum computer still goes through the usual QWL steps in
`skill/quantum-workload/SKILL.md`: plan, approval code and your yes.

## The test

```
node tools/bench/test/run.js
node tools/bench/test/run.js --keep /tmp/bench    # also keep the edited YAML and screenshots
```

The test loads the page in Chromium with a stand-in for the artifact runtime
and checks these things:

- every workload reads back from the YAML tab as the same document, with its
  keys in the order of the file (the stand-in database sorts keys, as the real
  one does);
- the YAML tab marks the words of QWL and the names a workload gives, without
  changing the text, in colors that stand out in light and dark;
- edits made with the controls produce YAML that `qwl validate` accepts, and
  bad values are refused;
- Send saves the edit, and sends a comment only when a conversation is
  available;
- the page has no script errors; on a phone-width screen nothing scrolls
  sideways, and every control is labeled and at least 44 px tall;
- the page's own checks agree with `qwl validate`: every workload is tried on
  every kind of target, every option of every primitive and every field of
  every verb with values it takes and values it does not, counts and
  precisions at their limits and given by inputs that suit them and do not,
  parameter values and ranges (also in a list of circuits and for a circuit
  from Python), every task given each circuit of its workload, every list
  with a circuit added or removed, every parameter renamed, every form of
  observable, input and output, and circuits: every setting, sizes and registers, and each kind of operation
  (gates and their angles, measurements, branches, loops, boxes) written well
  and badly; and every operation of every circuit removed, moved, given
  another gate, each other qubit and other angles, each kind of operation
  added, and a new parameter made from each angle, the way the editor does
  each. Whatever the page lets you send must validate,
  and whatever validates, the page must let you send. This comparison uses the
  QWL in this repository (`src/`), not the installed one;
- the marks in the YAML tab agree with `qwl validate`: every key of every
  workload is respelled, one at a time (about 700 keys). A key marked as a word
  of QWL must then be refused for itself; a key marked as a name must be
  accepted, or refused only because something that refers to it no longer
  finds it; a key left plain must not be one QWL knows;
- the catalog inside `index.html` matches the schema and the options snapshot.

```
node tools/bench/test/mutants.js            # about an hour
node tools/bench/test/mutants.js target     # only the mutants named "target…"
BENCH_PARTS=target,options node tools/bench/test/run.js    # only those parts of the test
```

`mutants.js` holds one small break of the page for each check in `run.js`:
for example, "a dry run in session mode is accepted". It runs `run.js` against
each broken copy and fails if `run.js` passes, or fails for another reason.
When you add a check to `run.js`, add the break that it should catch.

It needs the same things as the preview. The fixtures are three demo
workloads. `ghz-fidelity` estimates 15 stabilizers of a 4-qubit GHZ state.
`ghz-phase` sweeps two parameters and has run inputs, a sparse observable and
measurement twirling. `calibrated` asks for a calibration inside a session and
runs one twirled circuit through the Executor, with `needs`. Together they
exercise the editors that the examples do not.
