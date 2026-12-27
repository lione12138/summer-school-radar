(() => {
  const filters = document.querySelector('.source-filters');
  const search = document.getElementById('source-search');
  const state = document.getElementById('source-state');
  const body = document.querySelector('.registry-table tbody');
  const counter = document.getElementById('source-count');
  const offline = document.getElementById('source-offline');
  const template = document.getElementById('source-row-template');
  const pagers = document.querySelectorAll('.source-pagination');
  const size = Number(filters.dataset.size);
  const total = Number(filters.dataset.total);
  const initialPage = Number(filters.dataset.page);
  const indexName = filters.dataset.index;
  const script = document.currentScript.src;
  const zh = () => document.documentElement.lang.startsWith('zh');
  const normalize = value => value.trim().normalize('NFKC').toLowerCase();
  const namedPage = number => number === 1 ? 'sources.html' : 'sources-' + number + '.html';
  const staticRows = [...body.rows];
  let items, pending, revision = 0;
  let rendered = new Map();

  function pageNumber(url) {
    const value = url.searchParams.get('page') || url.pathname.match(/sources-(\d+)\.html$/)?.[1];
    const n = Number(value);
    return Number.isSafeInteger(n) && n > 0 ? n : 1;
  }

  function link(number) {
    const url = new URL(namedPage(number), location.href);
    url.search = location.search;
    url.searchParams.delete('page');
    for (const [key, value] of [['q', search.value], ['health', state.value]]) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    return url;
  }

  function updatePage(number, pages, count, navigate) {
    const end = Math.min(number * size, count);
    const first = count ? (number - 1) * size + 1 : 0;
    counter.textContent = zh() ? '显示 ' + first + '–' + end + ' / ' + count + ' 个来源'
                               : 'Showing ' + first + '–' + end + ' of ' + count + ' sources';
    document.getElementById('source-empty').hidden = count > 0;
    for (const pager of pagers) {
      pager.hidden = pages < 2;
      pager.querySelector('.source-position').textContent = number + ' / ' + pages;
      for (const anchor of pager.querySelectorAll('a')) {
        const target = number + (anchor.rel === 'next' ? 1 : -1);
        if (target > 0 && target <= pages) {
          anchor.href = link(target).href + '#source-title';
          anchor.removeAttribute('aria-disabled');
        } else {
          anchor.removeAttribute('href');
          anchor.setAttribute('aria-disabled', 'true');
        }
      }
    }
    const url = link(number);
    url.hash = navigate ? '#source-title' : location.hash;
    if (url.href !== location.href) history[navigate ? 'pushState' : 'replaceState']({}, '', url);
    const language = document.querySelector('.links > a.toggle[href]');
    if (language) language.href = new URL(namedPage(number), language.href).href + url.search + url.hash;
    if (navigate) {
      counter.focus({preventScroll: true});
      filters.scrollIntoView({block: 'start'});
    }
  }

  // Only the current page has DOM nodes. The index is the public projection
  // used by the static row template, with plain strings in both languages.
  function makeRow(entry) {
    const row = template.content.querySelector('tr').cloneNode(true);
    row.className = 'source-row';
    row.dataset.sourceState = entry.source_state;
    row.dataset.outcome = entry.outcome;
    row.toggleAttribute('data-persistent', entry.persistent);
    row.toggleAttribute('data-repeated-empty', entry.repeated_empty);
    const name = row.querySelector('.source-name');
    if (/^https?:\/\//i.test(entry.url)) {
      const anchor = document.createElement('a');
      anchor.href = entry.url;
      anchor.target = '_blank';
      anchor.rel = 'noopener';
      anchor.textContent = entry.name;
      name.appendChild(anchor);
    } else name.textContent = entry.name;
    row.querySelector('.source-status').classList.add(entry.source_state === 'disabled' ? 'status-disabled' : 'status-enabled');
    row.querySelector('.source-unknown').hidden = entry.extracted != null;
    for (const cell of row.querySelectorAll('[data-source-field]')) {
      const field = cell.dataset.sourceField;
      let value = entry[field];
      if (field === 'empty_streak' && !value) {
        cell.parentElement.previousElementSibling.remove();
        cell.parentElement.remove();
      } else {
        if (field === 'last_success' && !value) value = ['Never', '从未'];
        cell.textContent = Array.isArray(value) ? (value[zh() ? 1 : 0] || value[0]) : (value ?? '');
      }
    }
    return row;
  }

  async function loadIndex() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      if (!/^sources-[0-9a-f]{16}\.json$/.test(indexName)) throw new Error('Missing index');
      const response = await fetch(new URL('../data/' + indexName, script), {signal: controller.signal});
      if (!response.ok) throw new Error('Index not available');
      const data = await response.json();
      if (data.schema_version !== 1 || data.page_size !== size || !Array.isArray(data.sources) ||
          data.sources.length !== total || data.sources.some(s => !s.name || !s.outcome || !s.source_state)) {
        throw new Error('Incompatible index');
      }
      for (const item of data.sources) {
        for (const key of ['region', 'source_type', 'status', 'health', 'extraction_health']) {
          const value = data.labels[key][item[key]];
          if (!Array.isArray(value) || value.length !== 2) throw new Error('Missing label');
          item[key] = value;
        }
        item.text = normalize([item.name, item.url.replace(/^https?:\/\//i, ''), item.region, item.source_type,
          item.keywords, item.notes, item.extraction_health, item.layer, item.failures, item.scanner_records,
          item.public_records].flat().join(' '));
      }
      return data.sources;
    } finally {
      clearTimeout(timeout);
    }
  }

  function localItems() {
    return staticRows.map(row => ({
      row, source_state: row.dataset.sourceState, outcome: row.dataset.outcome,
      persistent: row.hasAttribute('data-persistent'), repeated_empty: row.hasAttribute('data-repeated-empty'),
      text: normalize([...row.querySelectorAll('.source-name, .source-details dd')].map(cell => cell.textContent)
        .concat(row.querySelector('a')?.href || '').join(' '))
    }));
  }

  async function apply(number = 1, navigate = false) {
    const token = ++revision;
    const query = normalize(search.value);
    const status = state.value;
    offline.hidden = true;
    if (indexName && !items) {
      // Unfiltered static links work immediately, even on file:// or offline.
      if (!query && !status && number === initialPage) {
        filters.removeAttribute('aria-busy');
        updatePage(initialPage, Math.ceil(total / size), total, false);
        return;
      }
      filters.setAttribute('aria-busy', 'true');
      try {
        pending ??= loadIndex();
        const result = await pending;
        if (token !== revision) return;
        items = result;
        staticRows.forEach((row, i) => { items[(initialPage - 1) * size + i].row = row; });
      } catch {
        pending = null;
        if (token === revision) offline.hidden = false;
        return;
      } finally {
        if (token === revision) filters.removeAttribute('aria-busy');
      }
    }
    const matches = (items || localItems()).filter(item =>
      (!status || status === item.source_state || status === item.outcome ||
        (status === 'persistent' && item.persistent) || (status === 'repeated-empty' && item.repeated_empty)) &&
      (!query || item.text.includes(query)));
    const pages = Math.max(1, Math.ceil(matches.length / size));
    number = Math.min(number, pages);
    const visible = matches.slice((number - 1) * size, number * size);
    // Reuse rows that stayed visible and release previous pages.
    const next = new Map(visible.map(item => [item, item.row || rendered.get(item) || makeRow(item)]));
    const rows = [...next.values()];
    if (rows.length !== body.rows.length || rows.some((row, i) => body.rows[i] !== row)) {
      body.replaceChildren(...rows);
    }
    rendered = next;
    updatePage(number, pages, matches.length, navigate);
  }

  function restore() {
    const url = new URL(location.href);
    search.value = url.searchParams.get('q') || '';
    const status = url.searchParams.get('health');
    state.value = [...state.options].some(option => option.value === status) ? status : '';
    apply(pageNumber(url));
  }

  for (const pager of pagers) pager.addEventListener('click', event => {
    const anchor = event.target.closest('a[href]');
    if (!items || !anchor || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    apply(pageNumber(new URL(anchor.href)), true);
  });
  search.addEventListener('input', () => apply());
  state.addEventListener('change', () => apply());
  document.getElementById('source-retry').addEventListener('click', () => apply(pageNumber(new URL(location.href))));
  document.getElementById('source-reset').addEventListener('click', () => {
    search.value = ''; state.value = ''; apply(items ? 1 : initialPage); search.focus();
  });
  window.addEventListener('popstate', restore);
  document.addEventListener('summa:languagechange', () => { rendered.clear(); restore(); });
  filters.hidden = false;
  restore();
})();
