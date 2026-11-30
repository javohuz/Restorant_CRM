document.addEventListener('DOMContentLoaded', () => {
  const button = document.querySelector('[data-member-menu-open]');
  const panel = document.querySelector('[data-member-menu]');
  const backdrop = document.querySelector('[data-member-menu-backdrop]');
  const closeButton = document.querySelector('[data-member-menu-close]');
  if (!button || !panel || !backdrop || !closeButton) return;

  const close = () => {
    panel.classList.remove('is-open');
    panel.inert = true;
    panel.setAttribute('aria-hidden', 'true');
    backdrop.hidden = true;
    button.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('member-menu-open');
    button.focus();
  };

  button.addEventListener('click', () => {
    panel.inert = false;
    panel.setAttribute('aria-hidden', 'false');
    backdrop.hidden = false;
    panel.classList.add('is-open');
    button.setAttribute('aria-expanded', 'true');
    document.body.classList.add('member-menu-open');
    closeButton.focus();
  });
  closeButton.addEventListener('click', close);
  backdrop.addEventListener('click', close);

  window.matchMedia('(min-width: 651px)').addEventListener('change', (event) => {
    if (event.matches && panel.classList.contains('is-open')) close();
  });

  document.addEventListener('keydown', event => {
    if (!panel.classList.contains('is-open')) return;
    if (event.key === 'Escape') {
      close();
      return;
    }
    if (event.key !== 'Tab') return;
    const items = Array.from(panel.querySelectorAll('a, button, select')).filter(item => !item.disabled);
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
});
