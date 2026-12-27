(() => {
  const menu = document.querySelector('.nav-menu');
  if (menu) {
    const mobile = matchMedia('(max-width: 1060px)');
    const syncMenu = () => { menu.open = !mobile.matches; };
    mobile.addEventListener('change', syncMenu);
    syncMenu();
    menu.addEventListener('click', e => { if (mobile.matches && e.target.closest('a')) menu.open = false; });
    document.addEventListener('click', e => { if (mobile.matches && !menu.contains(e.target)) menu.open = false; });
    document.addEventListener('keydown', e => {
      if (mobile.matches && e.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
    });
  }
  // Dynamic results can replace every calendar on the page.
  document.addEventListener('click', e => {
    for (const cal of document.querySelectorAll('details.cal[open]')) {
      if (!cal.contains(e.target)) cal.open = false;
    }
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    for (const cal of document.querySelectorAll('details.cal[open]')) {
      cal.open = false;
      if (cal.contains(document.activeElement)) cal.querySelector('summary').focus();
    }
  });

  // Keep the directory URL private to this tab. Only a known local directory
  // filename can be restored, always relative to the current language tree.
  function rememberDirectory() {
    const key = 'summa:directory';
    const view = document.body.dataset.directory;
    const directory = /^(explore|library)(?:-\d+)?\.html$/;
    const filename = location.pathname.split('/').pop();
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    const back = document.querySelector('.detail-links a.detail-back');
    if (back && saved && saved.target === filename && directory.test(saved.file) &&
        Date.now() - saved.time < 3600000 && location.pathname.includes('/opportunities/')) {
      const url = new URL('../'+saved.file, location.href);
      url.search = saved.search;
      back.href = url.href;
      back.addEventListener('click', () => {
        try { sessionStorage.setItem(key, JSON.stringify({...saved, returning:true})); } catch {}
      });
    }
    if (view !== 'explore' && view !== 'library') return;
    document.addEventListener('click', e => {
      const link = e.target.closest('a[href]');
      if (!link || link.origin !== location.origin || !link.pathname.includes('/opportunities/')) return;
      const state = {file:location.pathname.split('/').pop(), search:location.search,
        target:link.pathname.split('/').pop(), y:scrollY, time:Date.now()};
      try { sessionStorage.setItem(key, JSON.stringify(state)); } catch {}
    });
    if (!saved?.returning || saved.file !== filename || saved.search !== location.search) return;
    sessionStorage.removeItem(key);
    const restore = () => {
      if (document.querySelector('[aria-busy="true"]')) return;
      const link = Array.from(document.querySelectorAll('.call-title a, .library-card h3 a'))
        .find(el => el.pathname.split('/').pop() === saved.target);
      if (!link) return;
      document.removeEventListener('summa:results', restore);
      window.removeEventListener('pageshow', restore);
      requestAnimationFrame(() => {
        scrollTo(0,saved.y);
        link.focus({preventScroll:true});
        const rect = link.getBoundingClientRect();
        if (rect.top < 65 || rect.bottom > innerHeight) link.scrollIntoView({block:'center'});
      });
    };
    document.addEventListener('summa:results', restore);
    window.addEventListener('pageshow', restore);
  }
  try { rememberDirectory(); } catch { /* Browsing still works without session storage. */ }
  function revealAnchor() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    const target = document.getElementById(id);
    if (!target) return;
    let parent = target.parentElement;
    let revealed = false;
    while (parent) {
      if (parent.tagName === 'DETAILS' && !parent.open) {
        parent.open = true;
        revealed = true;
      }
      parent = parent.parentElement;
    }
    if (revealed) target.scrollIntoView({block: 'start'});
  }
  window.addEventListener('hashchange', revealAnchor);
  revealAnchor();
  // Bilingual fallback pages live outside /en and /zh. Their return links
  // must open the directory in the active language.
  if (document.getElementById('lang-toggle') && !document.body.classList.contains('home-page')) {
    const links = [...document.querySelectorAll('a[href*="index.html"]')]
      .map(link => [link,link.getAttribute('href')])
      .filter(([,href]) => /^(?:\.\.\/)?index\.html(?:#|$)/.test(href));
    const updateHome = () => {
      const lang = document.documentElement.lang.startsWith('zh') ? 'zh' : 'en';
      for (const [link, href] of links) link.href = href.replace('index.html', lang + '/');
    };
    updateHome();
    document.addEventListener('summa:languagechange',updateHome);
  }
  const language = document.querySelector('.links > a.toggle');
  if (language) language.addEventListener('click', () => {
    const url = new URL(language.href);
    url.search = location.search;
    url.hash = location.hash;
    language.href = url.href;
  });
})();
