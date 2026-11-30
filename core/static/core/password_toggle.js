(() => {
  const eyeIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12s3.4-5.5 9.5-5.5 9.5 5.5 9.5 5.5-3.4 5.5-9.5 5.5S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.5"/><path class="password-eye-slash" d="M3 3l18 18"/></svg>';
  const passwordLabel = (showing) => {
    const key = showing ? 'i18nHidePassword' : 'i18nShowPassword';
    const fallback = document.documentElement.lang === 'ja'
      ? (showing ? 'パスワードを隠す' : 'パスワードを表示')
      : (showing ? 'Hide password' : 'Show password');
    return document.body.dataset[key] || fallback;
  };

  const addToggle = (input) => {
    if (input.dataset.passwordToggleReady) return;
    input.dataset.passwordToggleReady = 'true';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'password-toggle';
    button.dataset.passwordToggle = 'true';
    button.setAttribute('aria-label', passwordLabel(false));
    button.setAttribute('aria-pressed', 'false');
    button.innerHTML = eyeIcon;

    if (input.parentElement.classList.contains('input-group')) {
      input.parentElement.classList.add('password-toggle-group');
      input.after(button);
    } else {
      const wrapper = document.createElement('span');
      wrapper.className = 'password-toggle-field';
      input.before(wrapper);
      wrapper.append(input, button);
    }

    button.addEventListener('click', () => {
      const showing = input.type === 'password';
      input.type = showing ? 'text' : 'password';
      button.setAttribute('aria-label', passwordLabel(showing));
      button.setAttribute('aria-pressed', String(showing));
      input.focus({preventScroll: true});
    });
  };

  const scan = (root) => {
    if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
    if (root.matches?.('input[type="password"]')) addToggle(root);
    root.querySelectorAll('input[type="password"]').forEach(addToggle);
  };

  const start = () => {
    scan(document);
    new MutationObserver((changes) => {
      changes.forEach((change) => change.addedNodes.forEach(scan));
    }).observe(document.body, {childList: true, subtree: true});
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, {once: true});
  } else {
    start();
  }
})();
