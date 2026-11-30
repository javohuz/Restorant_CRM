(() => {
  const drawer = document.querySelector('[data-drawer]');
  const backdrop = document.querySelector('[data-drawer-backdrop]');
  if (!drawer || !backdrop) return;

  const content = drawer.querySelector('[data-drawer-content]');
  const title = drawer.querySelector('#form-drawer-title');
  const t = (key, fallback) => document.body.dataset[key] || fallback;
  let activeUrl = null;
  let opener = null;
  let generation = 0;

  const close = () => {
    const closedGeneration = ++generation;
    drawer.classList.remove('is-open');
    backdrop.classList.remove('is-open');
    document.body.classList.remove('drawer-open');
    window.setTimeout(() => {
      if (closedGeneration !== generation) return;
      drawer.hidden = true;
      backdrop.hidden = true;
      content.replaceChildren();
      opener?.focus();
    }, 240);
  };

  const placeForm = (doc) => {
    const panel = doc.querySelector('.form-panel');
    if (!panel) throw new Error(t('i18nFormLoadError', 'The form could not be loaded.'));
    title.textContent = doc.querySelector('.page-title h1')?.textContent || t('i18nAdd', 'Add');
    content.replaceChildren(panel);
    const form = content.querySelector('form.app-form');
    if (form) form.action = activeUrl;
    content.scrollTop = 0;
    (content.querySelector('.errorlist + input, .errorlist + select, input:not([type="hidden"]), select, textarea') || drawer).focus();
  };

  const open = async (link) => {
    const openedGeneration = ++generation;
    opener = link;
    activeUrl = link.href;
    drawer.hidden = false;
    backdrop.hidden = false;
    document.body.classList.add('drawer-open');
    title.textContent = t('i18nLoading', 'Loading…');
    content.textContent = '';
    requestAnimationFrame(() => {
      drawer.classList.add('is-open');
      backdrop.classList.add('is-open');
    });
    try {
      const response = await fetch(activeUrl, {credentials: 'same-origin'});
      if (openedGeneration !== generation) return;
      if (!response.ok) throw new Error(t('i18nFormLoadError', 'The form could not be loaded.'));
      placeForm(new DOMParser().parseFromString(await response.text(), 'text/html'));
    } catch (error) {
      if (openedGeneration !== generation) return;
      close();
      window.showAppToast(error.message, 'error');
    }
  };

  const refreshPage = async () => {
    const response = await fetch(window.location.href, {credentials: 'same-origin'});
    if (!response.ok) throw new Error(t('i18nRefreshError', 'Saved, but the page could not refresh. Reload to see the change.'));
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    const freshMain = doc.querySelector('.main-content');
    if (!freshMain) throw new Error(t('i18nRefreshError', 'Saved, but the page could not refresh. Reload to see the change.'));
    document.querySelector('.main-content').replaceChildren(...freshMain.childNodes);
    const freshPicker = doc.querySelector('.workspace-picker');
    if (freshPicker) document.querySelector('.workspace-picker').innerHTML = freshPicker.innerHTML;
    const freshCrumb = doc.querySelector('.topbar .crumb');
    if (freshCrumb) document.querySelector('.topbar .crumb').textContent = freshCrumb.textContent;
  };

  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[data-drawer-open]');
    if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    open(link);
  });

  document.addEventListener('click', (event) => {
    const row = event.target.closest('[data-row-href]');
    if (!row || event.target.closest('a, button, input, select, textarea, label')) return;
    window.location.assign(row.dataset.rowHref);
  });

  document.addEventListener('keydown', (event) => {
    const row = event.target.closest('[data-row-href]');
    if (!row || event.target !== row || !['Enter', ' '].includes(event.key)) return;
    event.preventDefault();
    window.location.assign(row.dataset.rowHref);
  });

  drawer.addEventListener('click', (event) => {
    if (event.target.closest('[data-drawer-close]')) {
      event.preventDefault();
      close();
    }
  });
  backdrop.addEventListener('click', close);

  drawer.addEventListener('submit', async (event) => {
    const form = event.target.closest('form.app-form');
    if (!form) return;
    event.preventDefault();
    const submittedGeneration = generation;
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const response = await fetch(activeUrl, {
        method: 'POST', credentials: 'same-origin',
        headers: {'X-Requested-With': 'XMLHttpRequest'},
        body: new FormData(form),
      });
      if (!response.ok) throw new Error(t('i18nFormSaveError', 'The form could not be saved.'));
      if (response.headers.get('content-type')?.includes('application/json')) {
        const result = await response.json();
        if (submittedGeneration === generation) close();
        if (result.navigate) {
          window.location.assign(result.navigate);
          return;
        }
        await refreshPage();
        window.showAppToast(result.message || t('i18nSaved', 'Saved.'));
      } else {
        if (submittedGeneration !== generation) return;
        placeForm(new DOMParser().parseFromString(await response.text(), 'text/html'));
      }
    } catch (error) {
      if (submittedGeneration !== generation) return;
      submit.disabled = false;
      window.showAppToast(error.message, 'error');
    }
  });

  document.addEventListener('keydown', (event) => {
    if (drawer.hidden) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    }
    if (event.key !== 'Tab') return;
    const focusable = [...drawer.querySelectorAll('a[href], button:not([disabled]), input:not([type="hidden"]), select, textarea')];
    if (!focusable.length) return;
    if (event.shiftKey && document.activeElement === focusable[0]) {
      event.preventDefault(); focusable.at(-1).focus();
    } else if (!event.shiftKey && document.activeElement === focusable.at(-1)) {
      event.preventDefault(); focusable[0].focus();
    }
  });

  const pageUrl = new URL(window.location.href);
  const autoOpen = pageUrl.searchParams.get('open');
  const autoLink = autoOpen === 'add-time'
    ? document.querySelector('[data-drawer-key="add-time"]')
    : autoOpen === 'add-employee'
      ? document.querySelector('[data-drawer-key="add-employee"]')
      : null;
  if (autoLink) {
    pageUrl.searchParams.delete('open');
    window.history.replaceState(window.history.state, '', pageUrl.pathname + pageUrl.search + pageUrl.hash);
    open(autoLink);
  }
})();
