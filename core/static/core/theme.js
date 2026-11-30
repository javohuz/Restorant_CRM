document.addEventListener('DOMContentLoaded', () => {
  const buttons = document.querySelectorAll('[data-theme-toggle]');
  if (!buttons.length) return;
  const update = () => {
    const dark = document.documentElement.dataset.theme === 'dark';
    buttons.forEach((button) => {
      button.textContent = dark ? '☀' : '☾';
      button.setAttribute('aria-pressed', String(dark));
    });
  };
  update();
  buttons.forEach((button) => {
    button.addEventListener('click', () => {
      const value = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = value;
      try { localStorage.setItem('jingiskan-theme', value); } catch (error) {}
      update();
    });
  });
});
