const mountToast = (toast) => {
  let timer;
  const dismiss = () => {
    if (toast.classList.contains('is-leaving')) return;
    window.clearTimeout(timer);
    toast.classList.add('is-leaving');
    window.setTimeout(() => toast.remove(), 250);
  };
  const resume = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(dismiss, toast.classList.contains('app-toast--error') ? 8000 : 5000);
  };
  toast.querySelector('[data-toast-close]').addEventListener('click', dismiss);
  toast.addEventListener('mouseenter', () => window.clearTimeout(timer));
  toast.addEventListener('mouseleave', resume);
  toast.addEventListener('focusin', () => window.clearTimeout(timer));
  toast.addEventListener('focusout', (event) => {
    if (!toast.contains(event.relatedTarget)) resume();
  });
  resume();
};

document.querySelectorAll('[data-toast]').forEach(mountToast);

window.showAppToast = (message, level = 'success') => {
  let stack = document.querySelector('.app-messages');
  if (!stack) {
    stack = document.createElement('div');
    stack.className = 'app-messages';
    stack.setAttribute('aria-label', document.body.dataset.i18nNotifications || 'Notifications');
    document.body.append(stack);
  }
  const toast = document.createElement('div');
  toast.className = `app-toast app-toast--${level}`;
  toast.dataset.toast = '';
  toast.setAttribute('role', level === 'error' ? 'alert' : 'status');
  const icon = document.createElement('span');
  icon.className = 'app-toast__icon';
  icon.setAttribute('aria-hidden', 'true');
  icon.textContent = level === 'success' ? '✓' : '!';
  const body = document.createElement('span');
  body.className = 'app-toast__text';
  body.textContent = message;
  const close = document.createElement('button');
  close.className = 'app-toast__close';
  close.type = 'button';
  close.dataset.toastClose = '';
  close.setAttribute('aria-label', document.body.dataset.i18nDismissNotification || 'Dismiss notification');
  close.textContent = '×';
  toast.append(icon, body, close);
  stack.append(toast);
  mountToast(toast);
};
