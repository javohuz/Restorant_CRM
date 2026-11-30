document.addEventListener('DOMContentLoaded', () => {
  const menu = document.querySelector('[data-workspace-menu]');
  const opener = document.querySelector('[data-workspace-menu-open]');
  const closer = document.querySelector('[data-workspace-menu-close]');
  const backdrop = document.querySelector('[data-workspace-menu-backdrop]');
  if (!menu || !opener || !closer || !backdrop) return;

  const mobile = window.matchMedia('(max-width: 760px)');
  const close = (restoreFocus = true) => {
    menu.classList.remove('is-open');
    backdrop.hidden = true;
    opener.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('workspace-menu-open');
    if (mobile.matches) {
      menu.inert = true;
      menu.setAttribute('aria-hidden', 'true');
    }
    if (restoreFocus && mobile.matches) opener.focus();
  };
  const sync = () => {
    if (mobile.matches) {
      if (!menu.classList.contains('is-open')) close(false);
    } else {
      close(false);
      menu.inert = false;
      menu.removeAttribute('aria-hidden');
    }
  };

  opener.addEventListener('click', () => {
    if (!mobile.matches) return;
    menu.inert = false;
    menu.removeAttribute('aria-hidden');
    backdrop.hidden = false;
    menu.classList.add('is-open');
    opener.setAttribute('aria-expanded', 'true');
    document.body.classList.add('workspace-menu-open');
    closer.focus();
  });
  closer.addEventListener('click', () => close());
  backdrop.addEventListener('click', () => close());
  document.addEventListener('keydown', (event) => {
    if (!menu.classList.contains('is-open')) return;
    if (event.key === 'Escape') {
      close();
      return;
    }
    if (event.key !== 'Tab') return;
    const items = Array.from(menu.querySelectorAll('a, button, select')).filter((item) => !item.disabled && item.offsetParent !== null);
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
  if (typeof mobile.addEventListener === 'function') mobile.addEventListener('change', sync);
  else mobile.addListener(sync);
  sync();
});
