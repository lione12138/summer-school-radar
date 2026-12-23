(() => {
  const search = document.getElementById('source-search');
  const state = document.getElementById('source-state');
  const rows = [...document.querySelectorAll('.source-row')].map(row => ({
    row,
    text: [...row.querySelectorAll('.source-name, .source-details dd')].map(cell => cell.textContent).join(' ').toLowerCase()
  }));
  function apply() {
    let count = 0;
    const query = search.value.trim().toLowerCase();
    for (const {row, text} of rows) {
      const selected = !state.value || row.dataset.sourceState === state.value || row.dataset.outcome === state.value ||
        (state.value === 'persistent' && row.hasAttribute('data-persistent')) ||
        (state.value === 'repeated-empty' && row.hasAttribute('data-repeated-empty'));
      row.hidden = !selected || !text.includes(query);
      if (!row.hidden) count += 1;
    }
    const zh = document.documentElement.lang.startsWith('zh');
    document.getElementById('source-count').textContent = zh ? `显示 ${count} / ${rows.length} 个来源` : `Showing ${count} of ${rows.length} sources`;
    document.getElementById('source-empty').hidden = count !== 0;
    const url = new URL(location.href);
    for (const [key, value] of [['q', search.value], ['health', state.value]]) {
      if (value) url.searchParams.set(key, value); else url.searchParams.delete(key);
    }
    if (url.href !== location.href) history.replaceState({}, '', url);
  }
  function restore() {
    const url = new URL(location.href);
    search.value = url.searchParams.get('q') || '';
    const filter = url.searchParams.get('health');
    state.value = [...state.options].some(option => option.value === filter) ? filter : '';
    apply();
  }
  search.addEventListener('input', apply);
  state.addEventListener('change', apply);
  document.getElementById('source-reset').addEventListener('click', () => {
    search.value = ''; state.value = ''; apply(); search.focus();
  });
  window.addEventListener('popstate', restore);
  document.addEventListener('summa:languagechange', apply);
  document.querySelector('.source-filters').hidden = false;
  restore();
})();
