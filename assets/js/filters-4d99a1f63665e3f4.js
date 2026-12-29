(() => {
  "use strict";
  const {directory, index, text, chunks} = document.body.dataset;
  const pageSize = 15;
  const zh = document.documentElement.lang.startsWith("zh");
  const t = (en, cn) => zh ? cn : en;
  const byId = id => document.getElementById(id);
  const params = {q:"search", kind:"kind", topic:"topic", funding:"funding", fresh:"new",
    country:"country", level:"level", month:"month", benefit:"benefit", access:"access", condition:"condition"};
  if (directory === "home") {
    // Resolve old directory bookmarks, including the old tab hashes.
    const route = () => {
      const url = new URL(location.href), view = url.searchParams.get("view");
      const historyTab = url.hash === "#programme-library" || view === "library" ||
        ["library-q", "library-year", "library-page"].some(p => url.searchParams.has(p));
      const query = [...Object.keys(params), "page", "sort"].some(p => url.searchParams.has(p));
      let file = historyTab ? "library.html" : (query || view === "open" || url.hash === "#opportunities") ? "explore.html" : "";
      if (view === "topics" || view === "upcoming") {
        url.hash = view === "topics" ? "#topics" : "#upcoming-calls";
        file = "";
      }
      if (!file && !view) return;
      url.searchParams.delete("view");
      if (file) {
        url.pathname = new URL(file,url).pathname;
        url.hash = "";
      }
      location.replace(url.href);
    };
    addEventListener("hashchange", route);
    route();
    return;
  }
  if (!index) return;
  const library = directory === "library";
  const files = JSON.parse(chunks)[zh ? "zh" : "en"];
  const base = new URL("../data/", document.currentScript.src);
  const cache = new Map();
  function load(name) {
    if (!/^[-a-z0-9]+\.json$/.test(name)) throw new Error("Invalid data path");
    if (!cache.has(name)) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(),12000);
      cache.set(name, fetch(new URL(name,base), {signal:controller.signal})
        .then(r => { if (!r.ok) throw new Error("Unavailable"); return r.json(); })
        .catch(err => { cache.delete(name); throw err; }).finally(() => clearTimeout(timeout)));
    }
    return cache.get(name);
  }

  const pager = byId("opportunity-pagination");
  const listing = library ? document.querySelector(".library-grid") : byId("result-rows");
  const initial = listing.cloneNode(true);
  const initialPager = pager.cloneNode(true);
  const empty = byId(library ? "library-empty" : "filter-empty");
  const status = byId(library ? "library-count" : "result-count");
  const initialStatus = status.textContent;
  const sidebar = document.querySelector(".filter-sidebar");
  const toggle = byId("filter-mobile-toggle");
  const pending = byId("uncertain");
  const controls = library ? {"library-q":byId("library-search"), "library-year":byId("library-year")} :
    Object.fromEntries(Object.entries(params).map(([k, id]) => [k,byId("filter-"+id)]));
  if (!library) controls.sort = byId("sort");
  const pageParam = library ? "library-page" : "page";
  const queryParam = library ? "library-q" : "q";
  let current = Number(document.body.dataset.page), showUnknown = false, revision = 0, timer;
  let failed = false;
  function expand(on) {
    sidebar.classList.toggle("is-open",on);
    toggle.setAttribute("aria-expanded",String(on));
  }
  function read() {
    const p = new URLSearchParams(location.search);
    for (const [k, el] of Object.entries(controls)) {
      const value = p.get(k) || "";
      el.value = k === "topic" && value === "ai" ? "artificial intelligence" : value;
    }
    current = Math.max(1, parseInt(p.get(pageParam),10) || Number(location.pathname.match(/-(\d+)\.html$/)?.[1] || 1));
    showUnknown = !library && p.get("include") === "unknown";
    if (!library && ["country","level","month","benefit"].some(k => controls[k].value)) {
      byId("filter-extra").open = true;
    }
  }
  function sync(push = false) {
    const url = new URL(location.href);
    for (const [key,el] of Object.entries(controls)) {
      if (el.value) url.searchParams.set(key,el.value);
      else url.searchParams.delete(key);
    }
    if (showUnknown) url.searchParams.set("include","unknown"); else url.searchParams.delete("include");
    if (current > 1) url.searchParams.set(pageParam,String(current)); else url.searchParams.delete(pageParam);
    url.pathname = new URL(directory + ".html",url).pathname;
    if (url.href !== location.href) history[push ? "pushState" : "replaceState"]({}, "", url);
  }
  function chips() {
    if (library) return;
    const group = byId("active-filters");
    group.replaceChildren();
    for (const [k,control] of Object.entries(controls)) {
      if (!control.value || k === "sort") continue;
      const value = control.selectedOptions?.[0]?.textContent || control.value;
      const button = document.createElement("button");
      button.type = "button"; button.textContent = value + " ×";
      button.setAttribute("aria-label",t("Remove ","取消筛选 ") + value);
      button.onclick = () => { control.value = ""; change(); byId("filter-search").focus(); };
      group.append(button);
    }
    sidebar.classList.toggle("has-filters",!!group.childElementCount);
    document.querySelectorAll("[data-tier]").forEach(a => {
      if (a.dataset.tier === controls.funding.value) a.setAttribute("aria-current","true");
      else a.removeAttribute("aria-current");
    });
  }
  function renderPager(total) {
    const pages = Math.max(1,Math.ceil(total/pageSize));
    pager.hidden = pages < 2;
    pager.replaceChildren();
    function button(n, label, id) {
      const el = document.createElement("button");
      el.type="button"; el.textContent = label;
      if (id) el.id = "pagination-"+id;
      else el.setAttribute("aria-label",t("Page ","第 ")+n+t(""," 页"));
      if (n === current) {
        el.setAttribute("aria-current","page");
        el.className = "is-current";
      }
      el.disabled = n < 1 || n > pages;
      el.onclick = () => {
        current = n; sync(true);
        refresh().then(() => {
          listing.tabIndex=-1; listing.focus({preventScroll:true});
          listing.scrollIntoView({block:"start"});
        });
      };
      pager.append(el);
    }
    button(current-1,t("Previous","上一页"),"previous");
    for (let i=1;i<=pages;i++) if (i===1 || i===pages || Math.abs(i-current)<=2) button(i,String(i));
    button(current+1,t("Next","下一页"),"next");
  }

  function classify(row, values) {
    let uncertain = false;
    if (library) return !values["library-year"] || row.year === values["library-year"] ? 1 : 0;
    for (const k of ["kind","fresh","funding","benefit","month","topic","country","level","access","condition"]) {
      const filter = values[k];
      if (!filter) continue;
      const value = row[k === "topic" ? "topics" : k];
      if (!value && ["level","country","topic"].includes(k)) {
        if (filter !== "unknown") uncertain = true;
      } else if (!(value||"").split("|").includes(filter)) return 0;
    }
    return uncertain ? 2 : 1;
  }
  async function fragment(rows) {
    // Fetch only the pre-rendered chunks containing this slice. No query
    // strings or field values are interpolated into HTML.
    const html = await Promise.all(rows.map(async row => {
      const part = await load(files[Math.floor(row.pos/pageSize)]);
      const raw = part[row.pos%pageSize];
      if (typeof raw !== "string") throw new Error("Missing row");
      return raw;
    }));
    const mount = document.createElement(library ? "div" : "tbody");
    mount.innerHTML = html.join("");
    const nodes = Array.from(mount.children);
    if (nodes.length !== rows.length || nodes.some((n,i) =>
      (library ? n.querySelector("h3 a")?.getAttribute("href") : n.dataset.edition) !== rows[i].id))
      throw new Error("Invalid directory slice");
    if (library) return mount.childNodes;
    const section = document.createElement("section");
    section.className = "opportunity-tier";
    const table = document.createElement("table");
    table.className = "opportunity-table";
    table.setAttribute("aria-label",t("Matching opportunities","筛选结果"));
    table.append(mount);section.append(table);
    return [section];
  }
  function restoreStatic() {
    listing.replaceChildren(...initial.cloneNode(true).childNodes);
    pager.replaceChildren(...initialPager.cloneNode(true).childNodes);
    pager.hidden = initialPager.hidden;
    status.textContent = initialStatus;
    if (!library) byId("filter-count").textContent = "";
    empty.hidden = true;
    if (pending) pending.hidden = true;
  }
  async function refresh() {
    const id=++revision;
    const values=Object.fromEntries(Object.entries(controls).map(([k,el])=>[k,el.value]));
    const query = values[queryParam].trim().toLowerCase();
    chips();
    byId("load-error").hidden = true;
    failed=false;
    listing.setAttribute("aria-busy","true");
    try {
      const [meta, texts] = await Promise.all([load(index),query ? load(text) : null]);
      if (id!==revision) return;
      if (meta.page_size!==pageSize || !Array.isArray(meta.rows)) throw new Error("Index mismatch");
      const matched=[], unknown=[];
      for (const row of meta.rows) {
        if (query && !texts[row.id]?.includes(query)) continue;
        const type = classify(row,values);
        if (type===1) matched.push(row);
        if (type===2) unknown.push(row);
      }
      if (!unknown.length) showUnknown = false;
      const results = showUnknown ? unknown : matched;
      if (values.sort==="deadline") results.sort((a,b)=>(a.date||"9999").localeCompare(b.date||"9999"));
      current=Math.min(current,Math.max(1,Math.ceil(results.length/pageSize)));
      const start=(current-1)*pageSize;
      const subset=results.slice(start,start+pageSize);
      const nodes=await fragment(subset);
      if (id!==revision) return;
      listing.replaceChildren(...nodes);
      empty.hidden=!!results.length;
      const range = results.length > pageSize ? (start+1)+"–"+(start+subset.length)+" / " : "";
      status.textContent=range+(showUnknown ? t(unknown.length+" unconfirmed", "资料不足 "+unknown.length+" 项") :
        t(matched.length+" matches", "匹配 "+matched.length+" 项")) +
        (unknown.length && !showUnknown?t(" · "+unknown.length+" unconfirmed"," · 资料不足 "+unknown.length+" 项"):"");
      if (pending) {
        pending.hidden=!unknown.length;
        pending.textContent=showUnknown?t("Back to confirmed matches","返回已确认匹配"):t("View unconfirmed only","单独查看资料不足的项目");
        pending.setAttribute("aria-pressed",String(showUnknown));
        byId("filter-count").textContent=showUnknown?t("Unconfirmed","资料不足"):status.textContent;
      }
      renderPager(results.length);
      sync();
    } catch {
      if (id!==revision) return;
      failed=true; restoreStatic();
      byId("load-error").hidden=false;
    } finally {
      if (id===revision) {
        listing.removeAttribute("aria-busy");
        document.dispatchEvent(new CustomEvent("summa:results"));
      }
    }
  }
  function change(event) {
    current=1; showUnknown=false;
    sync(); ++revision; clearTimeout(timer);
    if (event?.target.type==="search") timer=setTimeout(refresh,120);
    else refresh();
  }
  for (const el of Object.values(controls)) el.addEventListener("input",change);
  byId(library ? "library-reset" : "filter-reset").onclick=()=>{
    for (const el of Object.values(controls)) el.value="";
    change();controls[queryParam].focus();
  };
  if (!library) {
    toggle.onclick=()=>expand(!sidebar.classList.contains("is-open"));
    pending.onclick=()=>{showUnknown=!showUnknown;current=1;sync();refresh();};
  }
  byId("retry").onclick=refresh;
  function restore() {
    read();
    const filtered=Object.values(controls).some(el=>el.value) || current!==Number(document.body.dataset.page);
    if (filtered) refresh();
    else {
      ++revision;clearTimeout(timer);restoreStatic();chips();
      listing.removeAttribute("aria-busy");
      if(failed) byId("load-error").hidden=true;
      document.dispatchEvent(new CustomEvent("summa:results"));
    }
  }
  window.addEventListener("popstate",restore);
  restore();
})();
