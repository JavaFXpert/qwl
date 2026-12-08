// "Where this fits": the course notebook's section 1.1 on every page. The three kinds of task (this page's marked),
// what the quantum step is proposed to do in each, the two questions the course asks of every proposal, the
// workflow with this page's own steps, and Check 1.1. A page gives its task and its six steps; the rest is shared.
// Two more tabs hold the unit's closing material (section 1.8): its self-check, and the glossary's terms these pages use.

const TASKS = [
  { key: 'optimization', name: 'Optimization', output: 'A decision: what to do, within rules',
    step: 'Sample candidate decisions, written as bitstrings, that tend to score well', pages: [['decide', 'Decide']] },
  { key: 'estimation', name: 'Estimation', output: 'A number calculated from a model that is given',
    step: 'Estimate a probability or an average with fewer repetitions than classical random sampling needs, in principle',
    pages: [['price', 'Price'], ['risk', 'Risk']] },
  { key: 'learning', name: 'Learning', output: 'A prediction, from a model fitted to past data',
    step: 'Turn inputs into new features that a classical model then uses to predict', pages: [['learn', 'Learn']] },
];
// The notebook's quick self-check, its "one use case in three sentences" and "try one number", and the two checks of
// its section 1.6 (sequence models, which have no page here): [label, question, answer]
const SELF_CHECK = [
  ['Question 1', 'A colleague asks for three things: predict whether a loan will default, choose which assets to hold, and compute an expected loss when the default probabilities are given. Which is optimization, which is estimation, and which is learning?',
    'Predicting the default label is learning, choosing holdings is optimization, and computing an expected loss under given probabilities is estimation. See “Where this fits”.'],
  ['Question 2', 'Two loans each have a 10% chance of default. If they become more likely to default together, does either loan’s own chance of default change?',
    'No. The <a href="risk.html">Risk</a> page’s mixture keeps both at 10% while changing how often the loans default together. The expected loss stays the same; the chance of a large combined loss is what moves.'],
  ['Question 3', 'Why is the test set kept out of scaling and tuning?',
    'If test rows influence scaling or tuning, the test score is no longer an honest estimate of how the model does on observations it has not seen. See the <a href="learn.html">Learn</a> page’s fair test.'],
  ['Question 4', 'A paper reports that a quantum method “beats random”. What does that leave unanswered?',
    'How it does against strong classical methods, whether its answers are correct and feasible, its total cost, the uncertainty, and whether the result holds beyond the cases tried. See each page’s “Audit this run”.'],
  ['One use case in three sentences', 'Pick an example (settlement, an option’s price, credit risk or prediction) and say what the quantum circuit would do, what classical code still has to do, and what you would compare the result against.',
    'For settlement: a circuit would propose yes-or-no selections of trades as bitstrings. Classical code would check every account’s closing balances and rank the batches that settle. Compare with every batch here, and with a strong classical optimizer at a larger scale.'],
  ['Try one number', 'Keep the <a href="price.html">Price</a> page’s option (prices of $80 and $130, weights of one half each, money growing 5%) and change only the strike, from $100 to $120. What is the option worth today?',
    'The payoffs are $0 and $10, so the average payoff is $5 and today’s price is $5/1.05, about <b>$4.76</b>. Check it with the Price page’s “Strike $120”.'],
  ['Sequences · a Markov chain', 'A calm day is followed by another calm day with probability 0.9 (stressed with 0.1), and a stressed day by another stressed day with probability 0.7 (calm with 0.3). Today is calm. What is the chance that the next two days are calm, then stressed? And that the day after tomorrow is stressed, by either route?',
    'Calm then stressed: 0.9 × 0.1 = <b>0.09</b>. Stressed the day after tomorrow can come two ways: calm then stressed (0.09), or stressed then stressed (0.1 × 0.7 = 0.07), so <b>0.16</b> in all. Multiplying along a path and adding over paths is what a Markov chain model does; a hidden Markov model adds a second layer, the chance of each observed movement given the hidden state.'],
  ['Sequences', 'Why is generating plausible sequences different from predicting future prices?',
    'Generating plausible sequences means matching the statistical patterns of past data. Several models can do that equally well and still disagree about what happens next, so resembling history does not validate a forecast. A forecasting claim needs testing on later periods the model never saw, comparison with strong simple baselines, a measure of uncertainty, and evidence that it holds when markets change.'],
];
// The course glossary's terms that these pages use, as the notebook defines them
const GLOSSARY = [
  ['Amplitude estimation', 'A quantum method for estimating a probability with fewer uses of a model circuit than independent sampling needs, in principle.'],
  ['Ancilla', 'A helper qubit whose measurement carries the quantity being estimated.'],
  ['Archive', 'Every distinct candidate a search produced, kept so it can be checked again when the rules change.'],
  ['Cost layer and mixer', 'The two alternating parts of a QAOA circuit: the cost layer tags each bitstring with a phase from its score, and the mixer lets those phases interfere.'],
  ['Estimation', 'Calculating a quantity, such as a price or a loss probability, from a model that is given.'],
  ['Exact reference', 'The best answer found by checking every possibility; used only to grade searches, never to guide them.'],
  ['Expected value', 'A probability-weighted average of outcomes; a summary of a model, not a forecast or a promise.'],
  ['Feasible', 'Meets every rule of the model: here, no account ends below zero in cash or shares.'],
  ['Learning', 'Fitting a model or prediction to observed data, judged on data it was not fitted to.'],
  ['Optimization', 'Choosing among allowed alternatives to best meet a stated objective.'],
  ['Penalty', 'Extra score added when a candidate breaks a rule, so that the score discourages it; it does not forbid it.'],
  ['QAOA', 'The Quantum Approximate Optimization Algorithm: a trained circuit whose measurements propose candidate bitstrings.'],
  ['Random (uniform) baseline', 'Proposing candidates uniformly at random, with no training; the bar any guided search must clear.'],
  ['Risk-neutral weights', 'Pricing probabilities chosen so that a model prices its own assets correctly; not forecasts.'],
  ['Shot', 'One run of a circuit and its measurement.'],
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
  const quiz = SELF_CHECK.map(([label, q, a]) => `<div class="check"><p class="label">${label}</p><p>${q}</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the explanation</summary><p class="note">${a}</p></details></div>`).join('');
  const terms = GLOSSARY.map(([t, d]) => `<dt>${t}</dt><dd>${d}</dd>`).join('');
  const dialog = document.createElement('dialog');
  dialog.id = 'fits'; dialog.className = 'fits'; dialog.setAttribute('aria-labelledby', 'fits-h');
  dialog.innerHTML = `
    <div class="fits-tabs seg" role="tablist" aria-label="Where this fits, the self-check and the glossary">
      <button class="btn" role="tab" data-pane="where" aria-selected="true">Where this fits</button><button class="btn" role="tab" data-pane="quiz" aria-selected="false">Self-check</button><button class="btn" role="tab" data-pane="terms" aria-selected="false">Glossary</button>
    </div>
    <div class="fits-body" data-pane="quiz" hidden>
      <h2>A quick self-check</h2>
      <p>About five minutes, from the course unit’s closing section. Answer each question in your head, then open the explanation. Nothing is scored; if an answer surprises you, follow its link back.</p>
      ${quiz}
    </div>
    <div class="fits-body" data-pane="terms" hidden>
      <h2>Glossary</h2>
      <p class="note">The course glossary’s terms that these pages use.</p>
      <dl class="glossary">${terms}</dl>
    </div>
    <div class="fits-body" data-pane="where">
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
      <div class="check"><p class="label">Check your understanding</p><p>Why are predicting an investment’s return and deciding how much to invest different tasks?</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the explanation</summary><p class="note">They produce different outputs. A prediction describes what might happen; a decision says what to do. The decision needs the prediction, but also a budget, rules about what may be held, and a stated attitude to losses, none of which the forecast supplies. Two investors with the same forecast can rightly choose different amounts. So when someone asks for “the best investments”, first ask which holdings are allowed (the constraints) and what “best” means (the objective).</p></details></div>
    </div>
    <div class="row fits-foot"><button class="btn primary" type="button" id="close-fits">Close</button></div>`;
  document.body.append(dialog);
  const show = (pane) => {
    dialog.querySelectorAll('[role="tab"]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.pane === pane)));
    dialog.querySelectorAll('.fits-body').forEach((b) => { b.hidden = b.dataset.pane !== pane; });
    dialog.querySelector(`.fits-body[data-pane="${pane}"]`).scrollTop = 0;
  };
  dialog.querySelectorAll('[role="tab"]').forEach((b) => b.addEventListener('click', () => show(b.dataset.pane)));
  open.addEventListener('click', () => { show('where'); dialog.showModal(); });
  dialog.querySelector('#close-fits').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', (ev) => { if (ev.target === dialog) dialog.close(); });     // a click outside it
}
