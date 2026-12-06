const review = document.querySelector('.review');
const sections = [...document.querySelectorAll('[data-case]')];
const message = document.querySelector('#message');
let cases;

function display(index) {
  const record = cases[index];
  document.querySelector('#provenance').textContent = record.kind;
  document.querySelector('#scene-title').textContent = record.title;
  const scene = document.querySelector('#scene');
  scene.src = record.image;
  scene.alt = record.kind + ': ' + record.title;
  document.querySelector('#description').textContent = record.description;
  const verdict = document.querySelector('#decision');
  verdict.textContent = record.decision.replaceAll('_', ' ');
  verdict.dataset.state = record.decision;
  document.querySelector('#facts').replaceChildren(...record.facts.map(([key, value]) => {
    const row = document.createElement('div');
    const term = document.createElement('dt');
    const detail = document.createElement('dd');
    term.textContent = key;
    detail.textContent = value;
    row.append(term, detail);
    return row;
  }));
  sections.forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
  message.classList.add('sr-only');
  message.textContent = record.kind + ': ' + verdict.textContent;
  review.hidden = false;
}

sections.forEach(button => button.addEventListener('click', () => {
  if (cases) display(Number(button.dataset.case));
}));
fetch('./cases.json').then(response => {
  if (!response.ok) throw new Error('Replay unavailable');
  return response.json();
}).then(records => {
  cases = records;
  display(0);
}).catch(() => {
  message.textContent = 'Recorded evidence could not be loaded. Reload the page or open the source repository.';
});
