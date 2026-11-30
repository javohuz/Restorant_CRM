(() => {
  const clock = document.querySelector('[data-live-clock]');
  if (!clock) return;

  const serverEpoch = Number(clock.dataset.serverEpochMs);
  if (!Number.isFinite(serverEpoch)) return;
  const offset = serverEpoch - Date.now();
  const timeNode = clock.querySelector('[data-live-time]');
  const dateNode = clock.querySelector('[data-live-date]');
  const shift = document.querySelector('[data-shift-progress]');
  const shiftStart = Number(shift?.dataset.startEpochMs);
  const shiftDuration = shift?.querySelector('[data-shift-duration]');
  const shiftHours = shift?.querySelector('[data-shift-hours]');
  const language = document.documentElement.lang || 'en';

  let timeFormat;
  let dateFormat;
  let hoursFormat;
  try {
    timeFormat = new Intl.DateTimeFormat(language, {
      timeZone: 'Asia/Tashkent', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    });
    dateFormat = new Intl.DateTimeFormat(language, {
      timeZone: 'Asia/Tashkent', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
    });
    hoursFormat = new Intl.NumberFormat(language, {minimumFractionDigits: 1, maximumFractionDigits: 1});
  } catch (error) {
    return;
  }

  const update = () => {
    const current = new Date(Date.now() + offset);
    timeNode.textContent = timeFormat.format(current);
    dateNode.textContent = `${dateFormat.format(current)} · Asia/Tashkent`;
    if (shift && Number.isFinite(shiftStart)) {
      const seconds = Math.max(0, Math.floor((current.getTime() - shiftStart) / 1000));
      const pad = (value) => String(value).padStart(2, '0');
      shiftDuration.textContent = `${pad(Math.floor(seconds / 3600))}:${pad(Math.floor(seconds / 60) % 60)}:${pad(seconds % 60)}`;
      shiftHours.textContent = `${hoursFormat.format(seconds / 3600)} ${shift.dataset.hoursLabel}`;
    }
  };

  update();
  window.setInterval(update, 1000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) update();
  });
})();
