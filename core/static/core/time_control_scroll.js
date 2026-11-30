(() => {
  const key = 'jingiskan-time-control-scroll';
  const path = window.location.pathname + window.location.search;

  document.addEventListener('DOMContentLoaded', () => {
    const liveHours = [...document.querySelectorAll('[data-live-start]')];
    if (liveHours.length) {
      const formatter = new Intl.NumberFormat(document.documentElement.lang || 'en', {
        minimumFractionDigits: 1,
        maximumFractionDigits: 1,
      });
      const updateHours = () => {
        liveHours.forEach((element) => {
          const startedAt = Date.parse(element.dataset.liveStart);
          if (Number.isNaN(startedAt)) return;
          element.textContent = `${formatter.format(Math.max(0, (Date.now() - startedAt) / 3600000))}h`;
        });
      };
      updateHours();
      window.setInterval(updateHours, 15000);
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden) updateHours();
      });
    }

    let saved;
    try {
      saved = JSON.parse(sessionStorage.getItem(key) || 'null');
      sessionStorage.removeItem(key);
    } catch (error) {
      saved = null;
    }

    if (saved && saved.path === path && Date.now() - saved.at < 60000) {
      window.history.scrollRestoration = 'manual';
      window.requestAnimationFrame(() => {
        window.scrollTo(0, saved.y);
        window.history.scrollRestoration = 'auto';
      });
    }

    document.querySelectorAll('.time-control-list form').forEach((form) => {
      form.addEventListener('submit', () => {
        try {
          sessionStorage.setItem(key, JSON.stringify({ path, y: window.scrollY, at: Date.now() }));
        } catch (error) {
          // The action still works when browser storage is unavailable.
        }
      });
    });
  });
})();
