const form = document.querySelector('#upload form');
const submit = form.querySelector('button[type="submit"]');
const status = form.querySelector('[role="status"]');

form.addEventListener('submit', (event) => {
  if (submit.hasAttribute('aria-disabled')) {
    event.preventDefault();
    return;
  }
  submit.setAttribute('aria-disabled', 'true');
  status.textContent = 'Reading photos and checking project records. Keep this tab open.';
});

// Restore the controls when returning to the form from browser history.
window.addEventListener('pageshow', () => {
  submit.removeAttribute('aria-disabled');
  status.textContent = '';
});
