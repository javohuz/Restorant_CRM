document.addEventListener('change', (event) => {
  const select = event.target.closest('select[data-position-select]');
  if (!select) return;
  const field = select.closest('form').querySelector('[data-new-position-field]');
  if (!field) return;
  const adding = select.value === '__new__';
  field.hidden = !adding;
  const input = field.querySelector('input');
  if (input) input.required = adding;
  if (adding) input?.focus();
});
