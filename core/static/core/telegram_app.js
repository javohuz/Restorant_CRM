document.addEventListener('DOMContentLoaded', async () => {
  const form = document.getElementById('telegram-bootstrap');
  const fallbackUrl = form?.dataset.fallbackUrl || '/login/';
  const app = window.Telegram?.WebApp;
  if (!form || !app?.initData) {
    window.location.replace(fallbackUrl);
    return;
  }
  app.ready();
  app.expand();
  try {
    const response = await fetch(form.dataset.authUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value,
      },
      body: new URLSearchParams({init_data: app.initData, destination: form.dataset.destination || ''}),
    });
    const result = await response.json();
    if (!response.ok || !result.redirect) throw new Error(result.error || 'Could not open the workspace.');
    window.location.replace(result.redirect);
  } catch (error) {
    window.location.replace(fallbackUrl);
  }
});
