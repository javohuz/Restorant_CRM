(() => {
  const start = () => {
    const dialog = document.querySelector('[data-password-dialog]');
    if (!dialog) return;
    const required = dialog.dataset.required === 'true';
    const open = () => {
      if (!dialog.open) {
        if (typeof dialog.showModal === 'function') dialog.showModal();
        else dialog.setAttribute('open', '');
      }
      dialog.querySelector('[name="old_password"]')?.focus();
    };
    document.querySelectorAll('[data-password-dialog-open]').forEach((button) => {
      button.addEventListener('click', open);
    });
    dialog.querySelectorAll('[data-password-dialog-close]').forEach((button) => {
      button.addEventListener('click', () => {
        if (typeof dialog.close === 'function') dialog.close();
        else dialog.removeAttribute('open');
      });
    });
    dialog.addEventListener('cancel', (event) => {
      if (required) event.preventDefault();
    });
    if (dialog.dataset.autoOpen === 'true') open();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, {once: true});
  } else {
    start();
  }
})();
