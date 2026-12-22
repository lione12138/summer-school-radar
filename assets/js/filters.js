(() => {
    const pageSize = 15;
    let currentPage = 1;
    let activeView = "open";
    const controls = {
      search: document.getElementById("filter-search"),
      kind: document.getElementById("filter-kind"),
      topic: document.getElementById("filter-topic"),
      funding: document.getElementById("filter-funding"),
      fresh: document.getElementById("filter-new"),
      country: document.getElementById("filter-country"),
      level: document.getElementById("filter-level"),
      month: document.getElementById("filter-month"),
      benefit: document.getElementById("filter-benefit"),
      count: document.getElementById("filter-count"),
      reset: document.getElementById("filter-reset"),
      sidebar: document.querySelector(".filter-sidebar"),
      mobileToggle: document.getElementById("filter-mobile-toggle"),
      empty: document.getElementById("filter-empty"),
      pagination: document.getElementById("opportunity-pagination"),
      paginationPages: document.getElementById("pagination-pages"),
      previous: document.getElementById("pagination-previous"),
      next: document.getElementById("pagination-next")
    };
    const params = {kind: "kind", search: "q", topic: "topic", funding: "funding", fresh: "fresh",
      country: "country", level: "level", month: "month", benefit: "benefit"};
    const extended = ["country", "level", "month", "benefit"];
    const filterControls = Object.keys(params).map(key => controls[key]);
    const openSection = document.getElementById("opportunities");
    const views = {
      open: openSection, upcoming: document.getElementById("upcoming-calls"),
      topics: document.getElementById("topics"), library: document.getElementById("programme-library")
    };
    function hashView(hash) {
      return Object.keys(views).find(key => views[key] && '#' + views[key].id === hash);
    }
    const library = document.getElementById("programme-library");
    const librarySearch = document.getElementById("library-search");
    const libraryCards = Array.from(document.querySelectorAll(".library-card"));
    const libraryYear = document.getElementById("library-year");
    if (libraryYear) {
      const years = new Set(libraryCards.map(card => card.dataset.year).filter(Boolean));
      if (years.size > 1) {
        for (const year of Array.from(years).sort().reverse()) libraryYear.add(new Option(year,year));
        libraryYear.hidden = false;
        document.querySelector('label[for="library-year"]').hidden = false;
      }
    }
    let libraryPage = 1;
    const switches = Array.from(document.querySelectorAll(".browse-switch a"));
    const rows = Array.from(document.querySelectorAll(".opportunity-tier tbody tr[data-status]"));
    const tiers = Array.from(document.querySelectorAll(".opportunity-tier"));
    const isChinese = () => document.documentElement.lang.startsWith("zh");

    function writeUrl(push = false) {
      const url = new URL(location.href);
      for (const [key, param] of Object.entries(params)) {
        if (controls[key].value) url.searchParams.set(param, controls[key].value);
        else url.searchParams.delete(param);
      }
      if (librarySearch?.value) url.searchParams.set("library-q", librarySearch.value);
      else url.searchParams.delete("library-q");
      if (libraryYear?.value) url.searchParams.set("library-year", libraryYear.value);
      else url.searchParams.delete("library-year");
      if (libraryPage > 1) url.searchParams.set("library-page", String(libraryPage));
      else url.searchParams.delete("library-page");
      if (activeView !== "open") url.searchParams.set("view", activeView);
      else url.searchParams.delete("view");
      if (currentPage > 1) url.searchParams.set("page", String(currentPage));
      else url.searchParams.delete("page");
      if (push) url.hash = views[activeView].id;
      if (url.href !== location.href) history[push ? "pushState" : "replaceState"]({}, "", url);
    }
    function setView(view) {
      activeView = Object.hasOwn(views, view) && views[view] ? view : "open";
      for (const [key, section] of Object.entries(views)) {
        if (section) section.hidden = key !== activeView;
      }
      for (const link of switches) {
        if (link.dataset.view === activeView) link.setAttribute("aria-current", "true");
        else link.removeAttribute("aria-current");
      }
    }
    function readUrl() {
      const url = new URL(location.href);
      for (const [key, param] of Object.entries(params)) controls[key].value = url.searchParams.get(param) || "";
      if (url.searchParams.get("topic") === "ai") controls.topic.value = "artificial intelligence";
      if (extended.some(key => controls[key].value)) document.getElementById("filter-extra").open = true;
      if (filterControls.some(control => control !== controls.search && control.value)) {
        controls.sidebar.classList.add("is-open");
        controls.mobileToggle.setAttribute("aria-expanded", "true");
      }
      if (libraryYear) libraryYear.value = url.searchParams.get("library-year") || "";
      if (librarySearch) librarySearch.value = url.searchParams.get("library-q") || "";
      libraryPage = Math.max(1, Number.parseInt(url.searchParams.get("library-page"), 10) || 1);
      currentPage = Math.max(1, Number.parseInt(url.searchParams.get("page"), 10) || 1);
      setView(hashView(url.hash) || url.searchParams.get("view") || "open");
      applyFilters();
      applyLibrarySearch();
    }
    function matches(row) {
      if (controls.kind.value && row.dataset.programmeKind !== controls.kind.value) return false;
      for (const key of extended) {
        if (controls[key].value && !(row.dataset[key] || "").split("|").includes(controls[key].value)) return false;
      }
      const search = controls.search.value.trim().toLowerCase();
      if (search && !row.dataset.search.includes(search)) return false;
      if (controls.funding.value && row.dataset.funding !== controls.funding.value) return false;
      if (controls.fresh.value && row.dataset.new !== controls.fresh.value) return false;
      if (controls.topic.value && !row.dataset.topics.split("|").includes(controls.topic.value.toLowerCase())) return false;
      return true;
    }
    function updatePagination(totalPages) {
      controls.paginationPages.replaceChildren();
      for (let page = 1; page <= totalPages; page += 1) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "pagination-page";
        button.textContent = String(page);
        button.dataset.page = String(page);
        button.setAttribute("aria-label", isChinese() ? `第 ${page} 页` : `Page ${page}`);
        if (page === currentPage) { button.classList.add("is-current"); button.setAttribute("aria-current", "page"); }
        controls.paginationPages.appendChild(button);
      }
      controls.pagination.hidden = totalPages <= 1;
      controls.previous.disabled = currentPage <= 1;
      controls.next.disabled = currentPage >= totalPages;
    }
    function applyFilters(resetPage = false) {
      if (resetPage) currentPage = 1;
      const matching = rows.filter(matches);
      const totalPages = Math.max(1, Math.ceil(matching.length / pageSize));
      currentPage = Math.min(currentPage, totalPages);
      const start = (currentPage - 1) * pageSize;
      const pageRows = new Set(matching.slice(start, start + pageSize));
      for (const row of rows) row.hidden = !pageRows.has(row);
      for (const tier of tiers) tier.hidden = !tier.querySelector("tbody tr[data-status]:not([hidden])");
      const first = matching.length ? start + 1 : 0;
      const last = Math.min(start + pageSize, matching.length);
      controls.count.textContent = isChinese() ? `显示 ${first}–${last} / ${matching.length} 条` : `Showing ${first}–${last} of ${matching.length}`;
      controls.sidebar.classList.toggle("has-filters", filterControls.some(control => control.value));
      controls.empty.hidden = matching.length !== 0 || rows.length === 0;
      updatePagination(totalPages);
    }
    function applyLibrarySearch(resetPage = false) {
      if (!librarySearch) return;
      if (resetPage) libraryPage = 1;
      const query = librarySearch.value.trim().toLowerCase();
      const matches = libraryCards.filter(card =>
        (!libraryYear?.value || card.dataset.year === libraryYear.value) &&
        (!query || card.dataset.search?.includes(query) || card.textContent.toLowerCase().includes(query)));
      const count = matches.length;
      const pages = Math.max(1, Math.ceil(count / pageSize));
      libraryPage = Math.min(libraryPage, pages);
      const start = (libraryPage - 1) * pageSize;
      const visible = new Set(matches.slice(start, start + pageSize));
      for (const card of libraryCards) card.hidden = !visible.has(card);
      document.getElementById("library-count").textContent = isChinese() ? `历届项目：${count} / ${libraryCards.length} 条` : `Past editions: ${count} of ${libraryCards.length}`;
      document.getElementById("library-empty").hidden = count !== 0;
      document.getElementById("library-pagination").hidden = pages <= 1;
      document.getElementById("library-page").textContent = `${libraryPage} / ${pages}`;
      document.getElementById("library-previous").disabled = libraryPage <= 1;
      document.getElementById("library-next").disabled = libraryPage >= pages;
    }
    for (const control of filterControls) control.addEventListener("input", () => { applyFilters(true); writeUrl(); });
    controls.reset.addEventListener("click", () => { for (const control of filterControls) control.value = ""; applyFilters(true); writeUrl(); controls.search.focus(); });
    controls.mobileToggle.addEventListener("click", () => {
      const expanded = controls.sidebar.classList.toggle("is-open");
      controls.mobileToggle.setAttribute("aria-expanded", String(expanded));
    });
    function goToPage(page) {
      currentPage = page;
      applyFilters(); writeUrl();
      openSection.scrollIntoView({block: "start"});
    }
    controls.paginationPages.addEventListener("click", event => {
      const button = event.target.closest("button[data-page]");
      if (button) goToPage(Number(button.dataset.page));
    });
    controls.previous.addEventListener("click", () => { if (currentPage > 1) goToPage(currentPage - 1); });
    controls.next.addEventListener("click", () => { if (currentPage < Math.ceil(rows.filter(matches).length / pageSize)) goToPage(currentPage + 1); });
    for (const link of switches) link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); setView(link.dataset.view); writeUrl(true);
    });
    if (librarySearch) {
      libraryYear?.addEventListener("change", () => { applyLibrarySearch(true); writeUrl(); });
      librarySearch.addEventListener("input", () => { applyLibrarySearch(true); writeUrl(); });
      document.getElementById("library-reset").addEventListener("click", () => { librarySearch.value = ""; if (libraryYear) libraryYear.value = ""; applyLibrarySearch(true); writeUrl(); librarySearch.focus(); });
      for (const [id, delta] of [["library-previous", -1], ["library-next", 1]]) {
        document.getElementById(id).addEventListener("click", () => {
          libraryPage += delta;
          applyLibrarySearch();
          writeUrl();
          librarySearch.scrollIntoView({block: "center"});
        });
      }
    }
    window.addEventListener("popstate", readUrl);
    window.addEventListener("hashchange", () => {
      const view = hashView(location.hash);
      if (view) { setView(view); writeUrl(); }
    });
    document.addEventListener("summa:languagechange", () => { applyFilters(); applyLibrarySearch(); });
    controls.sidebar.hidden = rows.length === 0;
    if (rows.length === 0) openSection.querySelector(".opportunity-browser").classList.add("is-empty");
    readUrl();
})();
