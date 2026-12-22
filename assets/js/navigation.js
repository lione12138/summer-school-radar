(() => {
  const menu = document.querySelector('.nav-menu');
  if (menu) {
    const mobile = matchMedia('(max-width: 720px)');
    const syncMenu = () => { menu.open = !mobile.matches; };
    mobile.addEventListener('change', syncMenu);
    syncMenu();
    menu.addEventListener('click', e => { if (mobile.matches && e.target.closest('a')) menu.open = false; });
    document.addEventListener('click', e => { if (mobile.matches && !menu.contains(e.target)) menu.open = false; });
    document.addEventListener('keydown', e => {
      if (mobile.matches && e.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
    });
  }
  // Keep the calendar launcher usable when several calls are visible.
  const calendars = Array.from(document.querySelectorAll('details.cal'));
  if (calendars.length) {
    document.addEventListener('click', e => {
      calendars.forEach(calendar => { if (!calendar.contains(e.target)) calendar.open = false; });
    });
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      for (const calendar of calendars) {
        if (!calendar.open) continue;
        calendar.open = false;
        if (calendar.contains(document.activeElement)) calendar.querySelector('summary').focus();
      }
    });
  }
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
  // must open the directory in the active language, not the root chooser.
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
