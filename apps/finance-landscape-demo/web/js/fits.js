// "Where this fits": the course notebook's section 1.1 on every page. The three kinds of task (this page's marked),
// what the quantum step is proposed to do in each, the two questions the course asks of every proposal, the
// workflow with this page's own steps, and Check 1.1. A page gives its task and its six steps; the rest is shared.

const TASKS = [
  { key: 'optimization', name: 'Optimization', output: 'A decision: what to do, within rules',
    step: 'Sample candidate decisions, written as bitstrings, that tend to score well', pages: [['decide', 'Decide']] },
  { key: 'estimation', name: 'Estimation', output: 'A number calculated from a model that is given',
    step: 'Estimate a probability or an average with fewer repetitions than classical random sampling needs, in principle',
    pages: [['price', 'Price'], ['risk', 'Risk']] },
  { key: 'learning', name: 'Learning', output: 'A prediction, from a model fitted to past data',
    step: 'Turn inputs into new features that a classical model then uses to predict', pages: [['learn', 'Learn']] },
];
const WORKFLOW = ['Financial question', 'Data and assumptions', 'Required answer', 'Calculation, possibly with a quantum step',
  'Classical checks and comparison', 'Financial interpretation'];

export function mountFits({ task, steps }, page) {
  const side = document.querySelector('.side-top');
  if (!side || document.getElementById('fits')) return;
  const open = document.createElement('button');
  open.type = 'button'; open.className = 'fits-open'; open.id = 'open-fits'; open.textContent = 'Where this fits';
  open.setAttribute('aria-haspopup', 'dialog');
  side.prepend(open);

  const rows = TASKS.map((t) => `<tr${t.key === task ? ' class="here"' : ''}><th scope="row">${t.name}${t.key === task ? '<span class="tag">this page</span>' : ''}</th><td data-label="Its output">${t.output}</td><td data-label="The quantum step proposed">${t.step}</td><td data-label="Page">${t.pages.map(([p, n]) => (p === page ? `<b>${n}</b>` : `<a href="${p}.html">${n}</a>`)).join(', ')}</td></tr>`).join('');
  const flow = WORKFLOW.map((w, i) => `<li><span class="label">${w}</span><span>${steps[i]}</span></li>`).join('');
  const dialog = document.createElement('dialog');
  dialog.id = 'fits'; dialog.className = 'fits'; dialog.setAttribute('aria-labelledby', 'fits-h');
  dialog.innerHTML = `
    <div class="fits-body">
      <h2 id="fits-h">Where this fits</h2>
      <p>Finance keeps returning to three kinds of question: what should we do, what is this worth, and what is likely to happen next. Each calls for a different kind of answer. In every example here the quantum computer performs one step inside a longer calculation, and ordinary classical computing prepares its inputs, reads its results and checks the answer. So the course asks two questions of every proposal: <b>which step would the quantum computer perform, and how would we know whether it helped?</b></p>
      <div class="fits-table"><table>
        <thead><tr><th scope="col">Task</th><th scope="col">Its output</th><th scope="col">The quantum step proposed</th><th scope="col">Page</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
      <p class="note">Learning produces a model from data; estimation calculates with a model that is given. And a better forecast does not, by itself, say what to do: a decision also needs a budget, rules and an attitude to losses. Real projects combine all three.</p>
      <h3>The workflow, for this page</h3>
      <ol class="fits-flow">${flow}</ol>
      <p class="note">Using a quantum circuit does not, by itself, make a method better. The examples are small enough to solve exactly, and that exact answer shows what the quantum step found or missed.</p>
      <div class="check"><p class="label">Check your understanding</p><p>Why are predicting an investment’s return and deciding how much to invest different tasks?</p><details class="about"><summary>Show the explanation</summary><p class="note">They produce different outputs. A prediction describes what might happen; a decision says what to do. The decision needs the prediction, but also a budget, rules about what may be held, and a stated attitude to losses, none of which the forecast supplies. Two investors with the same forecast can rightly choose different amounts. So when someone asks for “the best investments”, first ask which holdings are allowed (the constraints) and what “best” means (the objective).</p></details></div>
      <div class="row"><button class="btn primary" type="button" id="close-fits">Close</button></div>
    </div>`;
  document.body.append(dialog);
  open.addEventListener('click', () => dialog.showModal());
  dialog.querySelector('#close-fits').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', (ev) => { if (ev.target === dialog) dialog.close(); });     // a click outside it
}
