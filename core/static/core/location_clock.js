document.addEventListener('DOMContentLoaded', () => {
  const help = document.querySelector('[data-location-help]');
  const retry = help?.querySelector('[data-location-retry]');
  const close = help?.querySelector('[data-location-close]');
  const helpStatus = help?.querySelector('[data-location-help-status]');
  const result = document.querySelector('[data-location-result-dialog]');
  const resultTitle = result?.querySelector('[data-location-result-title]');
  const resultMessage = result?.querySelector('[data-location-result-message]');
  const resultIcon = result?.querySelector('[data-location-result-icon]');
  const resultRetry = result?.querySelector('[data-location-result-retry]');
  const resultClose = result?.querySelector('[data-location-result-close]');
  let activeForm = null;

  const showResult = (reason, message) => {
    if (!result) return;
    if (help?.open) {
      if (typeof help.close === 'function') help.close();
      else help.removeAttribute('open');
    }
    resultTitle.textContent = result.dataset[`title${reason.charAt(0).toUpperCase()}${reason.slice(1)}`] || result.dataset.titleUnavailable;
    resultMessage.textContent = message;
    resultIcon.textContent = reason === 'outside' ? '☹' : reason === 'imprecise' ? '⌖' : '!';
    resultRetry.hidden = reason === 'config';
    if (!result.open) {
      if (typeof result.showModal === 'function') result.showModal();
      else result.setAttribute('open', '');
    }
  };

  const showHelp = () => {
    if (!help || help.open) return;
    helpStatus.textContent = '';
    if (typeof help.showModal === 'function') help.showModal();
    else help.setAttribute('open', '');
  };

  const checkLocation = (form) => {
    const button = form.querySelector('button[type="submit"]');
    const feedback = form.querySelector('.location-feedback');
    activeForm = form;
    if (window.isSecureContext === false) {
      feedback.textContent = form.dataset.insecure;
      showResult('unavailable', feedback.textContent);
      return;
    }
    if (!navigator.geolocation) {
      feedback.textContent = form.dataset.unavailable;
      showResult('unavailable', feedback.textContent);
      return;
    }
    button.disabled = true;
    if (retry) retry.disabled = true;
    feedback.textContent = form.dataset.checking;
    if (help?.open) helpStatus.textContent = form.dataset.checking;
    navigator.geolocation.getCurrentPosition(
      (position) => {
        form.elements.latitude.value = position.coords.latitude;
        form.elements.longitude.value = position.coords.longitude;
        form.elements.accuracy.value = position.coords.accuracy;
        form.submit();
      },
      (error) => {
        button.disabled = false;
        if (retry) retry.disabled = false;
        if (error.code === 1) {
          feedback.textContent = form.dataset.denied;
          showHelp();
        } else if (error.code === 3) {
          feedback.textContent = form.dataset.timeout;
          showResult('unavailable', feedback.textContent);
        } else {
          feedback.textContent = form.dataset.noPosition;
          showResult('unavailable', feedback.textContent);
        }
        if (help?.open) helpStatus.textContent = feedback.textContent;
      },
      {enableHighAccuracy: true, maximumAge: 0, timeout: 15000},
    );
  };

  document.querySelectorAll('[data-location-form]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      checkLocation(form);
    });
  });
  const resultToast = document.querySelector('[data-location-result^="location-"]');
  if (result && resultToast) {
    const reason = resultToast.dataset.locationResult.slice('location-'.length);
    showResult(reason, resultToast.querySelector('.app-toast__text')?.textContent.trim() || '');
    resultToast.remove();
  }
  resultRetry?.addEventListener('click', () => {
    if (typeof result.close === 'function') result.close();
    else result.removeAttribute('open');
    const form = document.querySelector('[data-location-form]');
    if (form) checkLocation(form);
  });
  resultClose?.addEventListener('click', () => {
    if (typeof result.close === 'function') result.close();
    else result.removeAttribute('open');
  });
  retry?.addEventListener('click', () => {
    if (activeForm) checkLocation(activeForm);
  });
  close?.addEventListener('click', () => {
    if (typeof help.close === 'function') help.close();
    else help.removeAttribute('open');
  });
  help?.addEventListener('close', () => {
    activeForm?.querySelector('button[type="submit"]')?.focus();
  });
});
