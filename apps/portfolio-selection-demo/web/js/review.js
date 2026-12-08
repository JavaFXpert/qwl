// The course's closing material, in a dialog opened from the header: the notebook's "Review across the course" (when a
// page gives one) and the course glossary's terms that the page uses, as the notebooks define them. The same file serves
// the portfolio-selection and portfolio-allocation pages; each gives its own label, review and list of terms.

// The course glossary, shared by all three units, in the notebooks' words (the unit references dropped)
const GLOSSARY = {
  'Archive': 'Every distinct candidate a search produced, kept with its counts so it can be rechecked when the rules change.',
  'Cost layer and mixer': 'The two alternating parts of a QAOA circuit: the cost layer tags each bitstring with a phase from its score, and the mixer lets those phases interfere.',
  'Covariance': 'How two assets’ profits move together; positive when they tend to rise and fall together.',
  'CVaR (conditional value at risk)': 'The average loss in the worst tail of a loss distribution, such as the worst 5% at 95% confidence.',
  'Dominance and Pareto front': 'One candidate dominates another if it is at least as good on every measure and better on one; the non-dominated candidates form the Pareto front.',
  'Exact reference': 'The best answer found by checking every possibility; used only to grade searches, never to guide them.',
  'Expected value': 'A probability-weighted average of outcomes; a summary of a model, not a forecast or a promise.',
  'Feasible': 'Meets every rule of the current model: here, the budget, the units per asset, any sector or asset-count cap, cash after fees, and any risk limit.',
  'Ising operator': 'A score rewritten with Pauli Z signs (+1 for bit 0, −1 for bit 1), the form a quantum circuit uses.',
  'Optimization': 'Choosing among allowed alternatives to best meet a stated objective.',
  'Penalty (λ)': 'Extra score added when a candidate breaks a rule, so that a QUBO discourages it; it does not forbid it.',
  'QAOA': 'The Quantum Approximate Optimization Algorithm: a trained circuit whose measurements propose candidate bitstrings.',
  'QUBO': 'A score for yes-or-no choices built only from single-choice and pair terms.',
  'Random (uniform) baseline': 'Proposing candidates uniformly at random, with no training; the bar any guided search must clear.',
  'Return weight (w)': 'A number from 0 to 1 setting how much a score values expected profit against low variance; some tables call it the return preference. It is not a share of money.',
  'Shot': 'One run of a circuit and its measurement.',
  'Variance and standard deviation': 'Measures of spread around the expected value; variance is in squared dollars, standard deviation in dollars.',
  'VaR (value at risk)': 'The loss threshold where the worst tail begins, such as the worst 5%.',
};

// label: the header button's text; intro: the review's opening paragraphs (HTML); review: [question, answer] pairs, in
// the notebook's words; terms: the glossary's terms this page uses, in its order. With no review, only the glossary.
export function mountReview({ label, intro = '', review = [], terms }) {
  const side = document.querySelector('.side-top');
  if (!side || document.getElementById('review')) return;
  const open = document.createElement('button');
  open.type = 'button'; open.className = 'fits-open'; open.id = 'open-review'; open.textContent = label;
  open.setAttribute('aria-haspopup', 'dialog');
  open.title = review.length ? 'The course’s closing review questions, and the glossary’s terms this page uses'
    : 'The course glossary’s terms this page uses';
  side.prepend(open);

  const quiz = review.map(([q, a], i) => `<div class="check"><p class="label">Question ${i + 1}</p><p>${q}</p><p class="note think">Think it through first, then look.</p><details class="about"><summary>Show the explanation</summary><p class="note">${a}</p></details></div>`).join('');
  const list = terms.map((t) => { if (!GLOSSARY[t]) throw new Error(`no glossary term ${t}`); return `<dt>${t}</dt><dd>${GLOSSARY[t]}</dd>`; }).join('');
  const tabs = review.length ? `<div class="fits-tabs seg" role="tablist" aria-label="${label}">
      <button class="btn" role="tab" data-pane="review" aria-selected="true">Review across the course</button><button class="btn" role="tab" data-pane="terms" aria-selected="false">Glossary</button>
    </div>` : '';
  const dialog = document.createElement('dialog');
  dialog.id = 'review'; dialog.className = 'fits'; dialog.setAttribute('aria-labelledby', review.length ? 'review-h' : 'terms-h');
  dialog.innerHTML = `${tabs}
    ${review.length ? `<div class="fits-body" data-pane="review">
      <h2 id="review-h">Review across the course</h2>
      ${intro}
      <p>Answer each question in your head, then open the explanation. Nothing is scored.</p>
      ${quiz}
    </div>` : ''}
    <div class="fits-body" data-pane="terms"${review.length ? ' hidden' : ''}>
      <h2 id="terms-h">Glossary</h2>
      <p class="note">The course glossary’s terms that this page uses.</p>
      <dl class="glossary">${list}</dl>
    </div>
    <div class="row fits-foot"><button class="btn primary" type="button" id="close-review">Close</button></div>`;
  document.body.append(dialog);
  const first = review.length ? 'review' : 'terms';
  const show = (pane) => {
    dialog.querySelectorAll('[role="tab"]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.pane === pane)));
    dialog.querySelectorAll('.fits-body').forEach((b) => { b.hidden = b.dataset.pane !== pane; });
    dialog.querySelector(`.fits-body[data-pane="${pane}"]`).scrollTop = 0;
  };
  dialog.querySelectorAll('[role="tab"]').forEach((b) => b.addEventListener('click', () => show(b.dataset.pane)));
  open.addEventListener('click', () => { show(first); dialog.showModal(); });
  dialog.querySelector('#close-review').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', (ev) => { if (ev.target === dialog) dialog.close(); });     // a click outside it
}
