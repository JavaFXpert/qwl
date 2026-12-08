// A card for what was tapped in Fig. 1: what it is, its numbers, and how it compares. It sits in the figure's
// corner; × or Escape closes it, and so does tapping the same thing again. Shared by the pages.

let shown = null;      // the key of what the card shows

export function showCard(key, title, rows, note, side = 'right') {
  const fig = document.getElementById('plane-fig');
  let card = document.getElementById('card');
  if (!card) {
    card = document.createElement('div');
    card.id = 'card'; card.className = 'card'; card.setAttribute('role', 'status');
    fig.append(card);
    card.addEventListener('click', (ev) => { if (ev.target.closest('.card-close')) hideCard(); });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && shown !== null) hideCard(); });
  }
  if (shown === key) { hideCard(); return false; }
  shown = key;
  card.innerHTML = `<div class="card-head"><b>${title}</b><button class="card-close" type="button" aria-label="Close" title="Close">×</button></div>
    <div class="card-rows">${rows.map(([k, v]) => `<span class="label">${k}</span><span>${v}</span>`).join('')}</div>${note ? `<p class="note">${note}</p>` : ''}`;
  card.classList.toggle('left', side === 'left');      // away from what was tapped
  card.hidden = false;
  return true;
}

export function hideCard() {
  const card = document.getElementById('card');
  if (card) card.hidden = true;
  if (shown !== null) document.dispatchEvent(new Event('card-closed'));   // a page may unmark what it showed
  shown = null;
}

export const cardKey = () => shown;
