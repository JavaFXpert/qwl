// "Audit this run": the course notebook's section 1.7 in each page's Judge part. Its seven evidence questions,
// answered for this page and the run on show (the page gives six answers; how it was executed comes from the run),
// the unit's distinction for the page's kind of task, and Check 1.7.

const QUESTIONS = ['Problem and data', 'Assumptions', 'Execution', 'Comparator', 'Metric', 'Total computation',
  'Remaining uncertainty'];
const DISTINCTION = {
  optimization: 'Separate the quality and feasibility of a candidate from how often a circuit happens to sample it.',
  estimation: 'Separate how many times the circuit is used from what each use costs to implement.',
  learning: 'Separate held-out prediction scores from business outcomes such as profit.',
};

// How the run on show was executed, in the evidence question's terms
export function execution(S, done) {
  const r = S.run;
  if (!r) return 'Nothing run yet.';
  if (!done()) return 'Running…';
  if (r.kind === 'hardware' && r.source === 'live') return `Hardware: one job on ${r.machine || 'an IBM Quantum machine'}, with its noise.`;
  if (r.kind === 'hardware') return 'A prototype: a simulation replayed at a hardware job’s pace. No hardware was used.';
  if (r.source === 'live') return 'Ideal simulation on Qiskit’s simulator, run by the service: no noise.';
  if (r.source === 'recorded') return 'Ideal simulation on Qiskit’s simulator, recorded: no noise.';
  return 'Ideal simulation, computed in this browser as the simulator computes it: no noise.';
}

export function fillAudit(el, { task, answers, S, done }) {
  if (!el) return;
  const rows = [...answers.slice(0, 2), execution(S, done), ...answers.slice(2)];
  el.innerHTML = `<div class="figline"><span class="label">Audit this run</span><span class="label">the evidence questions</span></div>
    <div class="rows audit-rows">${QUESTIONS.map((q, i) => `<span class="head">${q}</span><span>${rows[i]}</span>`).join('')}</div>
    <p class="note"><b>For ${task}:</b> ${DISTINCTION[task]} Hardware execution and a resource estimate answer different questions; neither should stand in for the other.</p>
    <div class="check"><p class="label">Check your understanding</p><p>What work disappears if only the quantum device’s execution is timed?</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the explanation</summary><p class="note">Potentially almost everything around it: cleaning and encoding data, preparing the model, compiling circuits, searching for circuit parameters, waiting in the queue, calibration and error mitigation, repeated runs, classical checks, and reading out the final result. A fair comparison says exactly what was timed, and compares complete workflows that reach the same accuracy or quality.</p></details></div>`;
}
