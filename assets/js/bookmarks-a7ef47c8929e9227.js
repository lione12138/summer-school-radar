(() => {
  "use strict";
  const key = "summa:planner:v1";
  const seenKey = query => "summa:planner:seen:" + query;
  const params = ["q","topic","kind","funding","fresh","country","level","month","benefit","access","condition"];
  const t = (en, zh) => document.documentElement.lang.startsWith("zh") ? zh : en;
  const blank = () => ({version: 1, editions: [], searches: []});
  const valid = (s, limit) => typeof s === "string" && !!s.trim() && s.length <= limit &&
    !/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(s);

  // The directory and the planner receive the same explicit routes from the site build.
  const routeHost = document.getElementById("filter-access") || document.getElementById("subscription-list");
  const international = new Set((routeHost?.dataset.international || "").split("|").filter(Boolean));
  function accessValues(value) {
    const keys = (value || "").split("|").filter(Boolean);
    if (keys.some(key => international.has(key))) keys.push("international");
    return keys;
  }

  // Keep only directory filters. Never persist tracking parameters, fragments or arbitrary URLs.
  function criteria(query) {
    const from = new URLSearchParams(query);
    const result = new URLSearchParams();
    for (const name of params) {
      const value = from.get(name)?.trim();
      if (value) result.set(name, name === "topic" && value === "ai" ? "artificial intelligence" : value);
    }
    return result.toString();
  }
  function validate(data) {
    if (!data || data.version !== 1 || !Array.isArray(data.editions) || !Array.isArray(data.searches) ||
        data.editions.length > 1000 || data.searches.length > 50 ||
        !data.editions.every(x => valid(x, 512)) ||
        !data.searches.every(q => valid(q, 2000) && criteria(q) === q &&
          [...new URLSearchParams(q).values()].every(x => valid(x, 400)))) {
      throw new Error("Invalid Summa backup");
    }
    return {version: 1, editions: [...new Set(data.editions)], searches: [...new Set(data.searches)]};
  }
  function merge(first, other) {
    return validate({
      version: 1, editions: [...new Set([...first.editions, ...other.editions])],
      searches: [...new Set([...first.searches, ...other.searches])]
    });
  }
  function read() {
    const raw = localStorage.getItem(key);
    return raw === null ? blank() : validate(JSON.parse(raw));
  }
  function state() {
    try { return read(); } catch { return blank(); }
  }
  function status(message) {
    let box = document.getElementById("planner-status") || document.getElementById("bookmark-status");
    if (!box) {
      box = document.createElement("div");
      box.id = "bookmark-status";
      box.setAttribute("role", "status");
      document.body.append(box);
    }
    box.textContent = message;
    clearTimeout(status.timer);
    if (box.id === "bookmark-status") status.timer = setTimeout(() => { box.textContent = ""; }, 3800);
  }
  function update(change) {
    try {
      const changed = validate(change(read()));
      localStorage.setItem(key, JSON.stringify(changed));
    } catch {
      status(t("Cannot save. Check browser storage or the size of your list.", "保存失败，请检查浏览器存储权限或清单大小。"));
      return false;
    }
    refresh();
    return true;
  }
  function toggle(field, value) {
    let removed = false;
    const changed = update(data => {
      removed = data[field].includes(value);
      if (removed) data[field] = data[field].filter(x => x !== value);
      else data[field].push(value);
      return data;
    });
    if (changed && removed && field === "searches") localStorage.removeItem(seenKey(value));
    return changed;
  }
  function paint() {
    const data = state();
    const saved = new Set(data.editions);
    for (const button of document.querySelectorAll("[data-save-edition], [data-save-filter]")) {
      const id = button.dataset.saveEdition;
      const search = id ? null : criteria(location.search);
      const active = id ? saved.has(id) : data.searches.includes(search);
      const label = id ? (active ? t("Saved", "已收藏") : t("Save", "收藏")) :
        (active ? t("Following search", "已订阅搜索") : t("Follow search", "订阅搜索"));
      const title = id && (button.closest("tr")?.querySelector(".call-title a") ||
        button.closest("article")?.querySelector("h3") || document.querySelector(".detail-header h1"));
      button.textContent = label;
      if (title) button.setAttribute("aria-label", label + " · " + title.textContent.trim());
      button.setAttribute("aria-pressed", String(active));
      button.hidden = !id && (!search || new URLSearchParams(location.search).get("include") === "unknown");
    }
  }
  function refresh() {
    paint();
    document.dispatchEvent(new CustomEvent("summa:savedchange"));
  }
  window.SummaSaved = {t, state, status, validate, merge, criteria, accessValues, update, toggle, paint, seenKey};
  document.addEventListener("click", event => {
    const button = event.target.closest("[data-save-edition], [data-save-filter]");
    if (!button) return;
    const id = button.dataset.saveEdition;
    const query = id ? null : criteria(location.search);
    if (!id && !query) return;
    const prior = button.getAttribute("aria-pressed") === "true";
    if (!toggle(id ? "editions" : "searches", id || query)) return;
    if (id) status(prior ? t("Removed from saved", "已取消收藏") : t("Saved to your planner", "已加入我的收藏"));
    else status(prior ? t("Unfollowed search", "已取消订阅") :
      t("Following this search. Check Saved for updates.", "已订阅搜索，可在我的收藏中查看更新。"));
  });
  document.addEventListener("summa:results", paint);
  document.addEventListener("summa:languagechange", paint);
  window.addEventListener("storage", event => { if (!event.key || event.key === key) refresh(); });
  window.addEventListener("pageshow", event => { if (event.persisted) refresh(); });
  paint();
})();
