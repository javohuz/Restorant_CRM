document.addEventListener('change', (event) => {
  const select = event.target.closest('select[data-page-size]');
  if (!select) return;
  const params = new URLSearchParams(select.dataset.pageQuery || '');
  params.set('per_page', select.value);
  params.delete(select.dataset.pageParam || 'page');
  window.location.assign(`${window.location.pathname}?${params.toString()}`);
});
