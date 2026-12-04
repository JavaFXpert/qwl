# Question seeds by QWL construct

For each construct a workload uses: the questions that lead a learner to it,
the evidence to gather, and the insight to reach. These are seeds: rephrase
them to fit the workload and the person's earlier answers.

## Contents

- Circuits and the ideal prediction
- `sample`
- `estimate` and error-mitigation options
- Sweeps (`bind`, `sweep: grid`)
- Feed-forward (`if`, `for`, `while`, `reset`, mid-circuit `measure`)
- Twirling and `boxing` (samplomatic)
- Template and samplex (`randomizations`)
- `execute` (the Executor, directed execution)
- Measurement flips
- `learn_noise` and noise injection (`noise_maps`, `noise_scales`)
- `minimize` (variational loops)
- `repeat`, `compute`, `launch`
- Targets, modes and fractional gates
- Statistics that recur everywhere

## Circuits and the ideal prediction

- "On a perfect machine, what would this circuit give?" Always first. It is
  the yardstick for everything after it.
- Bitstrings read right to left (qubit 0 is the rightmost). Say so the first
  time a bitstring matters.
- Evidence: `qwl draw`, an ideal-simulator run if the workload targets a
  noisy one.
- `--compiled` drawing: "why did `h` become three gates?" (native gate set),
  "which physical qubits did it land on?" (layout).

## `sample`

- "Which of these strings shouldn't exist, and what do the common wrong ones
  have in common?" Look for one qubit that disagrees with the rest: it points
  to where the noise is (end of a CNOT chain, a bad readout).
- Evidence: the histogram, sorted by count.

## `estimate` and error-mitigation options

- "What is ⟨ZZ⟩ of this state, ideally?" before showing it.
- "Why does the ideal simulator give exact values and no error bars?" (no
  shots, exact expectation values).
- Readout mitigation, ZNE, PEC: "what would you have to know about the noise
  to undo it?" Evidence: the same estimate with and without the option on a
  device simulator, with standard errors.

## Sweeps

- "What should this curve look like as θ goes from 0 to π?" before plotting
  (for `ry(θ)` then measure: P(1) = sin²(θ/2)).
- Two swept parameters: "do they advance together or as a grid?"

## Feed-forward

- "Why can't you decide this after the whole circuit has run?" (the
  correction must act on the qubit before it is measured).
- Teleportation: "what do the two measured bits tell you, and what must you
  do for each value?"
- Note: IBM hardware refuses a `for` loop in a circuit even though every
  simulator runs it; a dry run catches it.

## Twirling and `boxing`

- Coherent vs random error: "which builds up faster over many gates, and
  why?" (coherent errors add in amplitude, so the error probability grows
  roughly with N², random errors roughly with N).
- The sandwich: "with P before a CNOT and P′ = G P G† after, what does the
  noiseless sequence do?" (P′ G P = G). Hint path: substitute, cancel G†G,
  use P·P = I.
- "Why only cheap for Clifford gates?" (P′ stays a Pauli and folds into
  neighbouring single-qubit gates; for a general gate P′ would need more
  entangling gates). Fractional gates such as `rzz(θ)` are not Clifford.
- Measurement twirling: "you can't put a Pauli after a measurement; what can
  you do before and after?" (random X before, flip the bit back after; makes
  readout errors symmetric).
- Boxes: "where would you put the Paulis in a 100-gate circuit?" (layers of
  simultaneous gates = boxes). Annotations: `twirl`, `inject_noise`,
  `change_basis`. "Why put `inject_noise` on some boxes only?" (unique layers
  are learned once; you may want to amplify some layers only).
- Prefer the `boxing` modifier: circuits with it still work under `sample`
  and `estimate`; hand-written `box` ops limit a circuit to `execute` and
  `learn_noise`.

## Template and samplex

- "Does `randomizations: 32` mean 32 compiled circuits?" (no: one template
  with parameterized dressing gates, plus a samplex that draws values).
- "Why is the raw result shaped (randomizations, shots, bits)?"

## `execute`

- "The Sampler has a twirling option. Why build it yourself and use another
  primitive?" (control and visibility; the same boxes serve noise learning;
  the Executor adds no suppression or mitigation of its own). Price: you undo
  things yourself.
- Directed execution model is IBM's name; it is in beta.

## Measurement flips

- Show the raw bits of one randomization and its flips record, ask "is the
  machine broken? what were the real outcomes?"
- "What if you summed raw bits over all randomizations without undoing the
  flips?" (peaks scatter over all strings; looks like plausible noise, which
  is why the bug is dangerous).
- QWL's `counts` has the flips undone; `result` keeps the raw arrays and
  `measurement_flips.<register>`.

## `learn_noise` and noise injection

- "Once noise is a Pauli channel, what is there to learn?" (the rate of each
  Pauli error; a Pauli-Lindblad model keeps it compact: rates for one- and
  two-qubit Paulis on neighbouring qubits).
- `implementation: client` (QWL's default) builds the learning experiment
  where the code runs (`qiskit_ibm_runtime.executor_noise_learner`, which
  calls `qiskit_noise_learning.prepare_vanilla_program`), runs it through the
  Executor, and fits the model in a client-side decoder. `server` builds it
  at IBM. Verify in the installed source rather than repeating this from
  memory: versions change.
- "Why add noise you already have?" Two injected levels give two points; a
  line through them, extrapolated to zero, estimates the noiseless value
  (zero-noise extrapolation). Negative scales are the plumbing of
  probabilistic error cancellation. QWL leaves the combining estimator to a
  `compute` task.
- With `uniform_modification`, `noise_scales` sets extra injected noise on
  top of the device's own, so a scale of 2.0 means about 3× in total. Check
  this against samplomatic's documentation for the installed version before
  stating it firmly.
- If injecting several times a layer's noise moves the result little, most
  of the error is elsewhere (often readout, which `inject_noise_targets:
  gates` does not learn).
- Learning needs a device with fixed qubits (a fake backend), not plain Aer.

## `minimize`

- "Why does the optimizer need many jobs?" (one per evaluation).
- "Why tune on a simulator and run once on hardware with the values bound?"
  (cost; an interrupted loop starts over).

## `repeat`, `compute`, `launch`

- "Why can't this decision be an `if` in the circuit?" (it needs classical
  computation on a whole job's result, between jobs).
- `compute` runs the person's Python; show the function before running it.

## Targets, modes and fractional gates

- "Ideal simulator, device simulator, backend: what changes in the
  numbers?" A fake backend runs everything locally (qiskit-ibm-runtime's
  local testing mode on Aer); sessions and dry runs are no-ops there.
- Fractional gates: "what does `rzz(0.1)` cost without them?" (two
  CNOT-class gates). Heron offers `rzz(θ)` for 0 < θ ≤ π/2 and `rx(θ)` for
  any θ; out-of-range angles are rewritten (`convert_to_rzz_valid_pub`); no
  control flow with them.

## Statistics that recur everywhere

- Standard error of a proportion: √(p(1−p)/n). Ask the learner to compute it
  when a comparison looks impressive.
- Compare like with like: equal shots, same seed, same simulator.
- Spread across many small runs vs the shot noise expected for one: if they
  match, the differences are luck.
