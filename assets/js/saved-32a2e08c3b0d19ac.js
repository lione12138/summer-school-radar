(() => {
  "use strict";
  const {t, state, status, toggle} = window.SummaSaved;
  const byId = id => document.getElementById(id);
  const api = byId("planner-data").href;
  const pages = ["saved", "compare", "calendar", "subscriptions", "transfer"];
  const store = new Map();
  const pending = new Map();
  let records = new Map(), turns = 0;
  let compared = [];
  function node(tag, text = "", css = "") {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (css) element.className = css;
    return element;
  }
  const translated = (record, key) => t(record[key], record[key + "_zh"] || record[key]);
  const title = item => translated(item, "title");
  function url(item) {
    const file = item.url?.split("/").pop();
    // Resolve only a known detail filename, never an imported URL or a query string.
    if (!file || !/^[\w.%~-]+\.html$/.test(file)) return new URL("explore.html", location.href).href;
    const root = byId("lang-toggle") ? t("en/", "zh/") : "";
    return new URL(root + "opportunities/" + file, location.href).href;
  }
  function download(name, type, text) {
    const link = node("a");
    link.download = name;
    link.href = URL.createObjectURL(new Blob([text], {type: type + ";charset=utf-8"}));
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  const unknown = () => t("Unconfirmed", "暂未核实");
  function day() {
    const now = new Date();
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0,10);
    return [local, store.get("opportunities.json")?.generated || ""].sort()[1];
  }
  function isOpen(row) {
    return row.application_status === "open" && row.application_deadline >= day();
  }
  function timing(item) {
    if (item.sessions?.length) {
      return item.sessions.map(s => [s.name, s.start_date, s.end_date].filter(Boolean).join(" · ")).join(" / ");
    }
    const dates = [item.start_date, item.end_date].filter(Boolean).join(" – ");
    return dates || (item.flexible_research_dates ? t("Flexible dates", "弹性安排") : unknown());
  }
  function funding(item, comparing = false) {
    const names = {
      funded: t("Funding offered", "提供资助"), competitive: t("Competitive funding", "竞争性资助"),
      "self-funded": t("Self-funded", "自费"), "low-fee": t("Low fee", "低费用"),
      unresolved: t("Official listing", "一般目录")
    };
    const summary = translated(item, "financial_summary");
    // Keep the full summary on cards. In a comparison the linked row already
    // shows an identical fee or payment, but any extra conditions must stay.
    if (comparing && isOpen(item) && item.application_brief?.some(note =>
        ["fee", "pay", "cost"].includes(note.key) && t(note.en, note.zh) === summary)) {
      return names[item.funding_tier] || summary;
    }
    return [names[item.funding_tier], summary].filter(Boolean).join(" · ");
  }
  function deadlines(item) {
    const sessions = item.sessions?.filter(s => s.application_deadline) || [];
    const dates = sessions.length ?
      sessions.map(s => [s.name, s.application_deadline].filter(Boolean).join(" · ")).join(" / ") :
      [item.application_deadline, window.SummaCalendar?.timeLabel?.(item)].filter(Boolean).join(" · ");
    return isOpen(item) ? dates : t("Closed", "已截止");
  }
  function compareTable(items) {
    const target = byId("compare-result");
    target.replaceChildren();
    if (items.length < 2) {
      target.append(node("p", t("Choose at least two editions.", "至少选择两个届次。")));
      return;
    }
    const wrapper = node("div", "", "compare-scroll");
    wrapper.tabIndex = 0;
    wrapper.setAttribute("role","region");
    wrapper.setAttribute("aria-label",t("Programme comparison. Scroll horizontally to see all columns.", "项目比较，可横向滚动查看所有列。"));
    const table = node("table"), head = node("thead"), first = node("tr"), body = node("tbody");
    first.append(node("th", t("Edition", "项目")));
    for (const item of items) {
      const heading = node("th"), link = node("a", title(item));
      heading.scope = "col";
      link.href = url(item);
      heading.append(link);
      first.append(heading);
    }
    head.append(first);
    const checks = (keys) => keys.flatMap(key => {
      const lookup = item => isOpen(item) && item.application_brief?.find(note => note.key === key);
      const sample = items.map(lookup).find(Boolean);
      return sample ? [[translated(sample, "label"), lookup, key]] : [];
    });
    const columns = [
      [t("Deadline", "截止日"), deadlines],
      [t("Dates", "项目日期"), timing],
      [t("Location", "地点"), item => translated(item, "location")],
      [t("Organiser", "主办方"), item => translated(item, "organizer")],
      ...checks(["places", "selection", "history"]),
      [t("Fees and funding", "费用与资助"), item => funding(item, true)],
      ...checks(["fee", "pay", "accommodation", "meals", "travel", "cost"]),
      ...checks(["access", "study", "aid", "english", "documents", "references"]),
      [t("Eligibility", "申请资格"), item => translated(item, "eligibility")],
      [t("Topics", "学科"), item => (item.topics || []).map(topic =>
        t(topic, window.SummaSearches.valueLabel("topic", topic.toLowerCase()))).join(" · ")]
    ];
    for (const [label, field, key] of columns) {
      const row = node("tr"), heading = node("th", label);
      heading.scope = "row";
      if (key) row.dataset.check = key;
      row.append(heading, ...items.map(item => {
        const value = field(item);
        if (!key || !value) return node("td", value || unknown());
        const cell = node("td"), link = node("a", t(value.en, value.zh));
        link.href = url(item) + "#check-" + key;
        cell.append(link);
        return cell;
      }));
      body.append(row);
    }
    table.append(head, body);
    wrapper.append(table);
    target.append(wrapper);
  }
  function compare(saved) {
    const box = byId("compare-choices");
    box.replaceChildren();
    compared = compared.filter(id => saved.some(item => item.edition_id === id));
    if (!saved.length) { noSaved(box); byId("compare-result").replaceChildren(); return; }
    const choices = [];
    function select() {
      for (const input of choices) input.disabled = !input.checked && compared.length >= 4;
      compareTable(compared.map(id => records.get(id)));
    }
    for (const item of saved) {
      const label = node("label"), checkbox = node("input");
      checkbox.type = "checkbox";
      checkbox.checked = compared.includes(item.edition_id);
      checkbox.onchange = () => {
        if (checkbox.checked) compared.push(item.edition_id);
        else compared = compared.filter(id => id !== item.edition_id);
        select();
      };
      choices.push(checkbox);
      label.append(checkbox, node("span", title(item)));
      box.append(label);
    }
    select();
  }
  function noSaved(container) {
    const p = node("p", t("Save an edition in the directory to compare deadlines, fees and eligibility here. ",
      "在项目目录中收藏感兴趣的届次，即可在此比较申请截止日、费用和资格。"), "planner-empty");
    const link = node("a", t("Browse opportunities", "浏览全部项目"));
    link.href = "explore.html";
    p.append(link);
    container.append(p);
  }
  let nextRemoval = null;
  function savedList(saved, missing) {
    const container = byId("saved-list");
    container.replaceChildren();
    if (!saved.length && !missing.length) noSaved(container);
    function append(item, id) {
      const article = node("article"), info = node("div");
      const label = item ? title(item) : id;
      if (item) {
        const heading = node("h3"), link = node("a", label);
        link.href = url(item);
        heading.append(link);
        const date = node("p", isOpen(item) ? t("Apply by ", "申请截止 ") + deadlines(item) : deadlines(item), "planner-date");
        info.append(date, heading, node("p", [translated(item,"location"), funding(item)].filter(Boolean).join(" · ")));
      } else {
        info.append(node("h3", t("No longer listed", "当前目录暂未收录")), node("p", label));
      }
      const remove = node("button", t("Remove", "移除"), "button tonal");
      remove.setAttribute("aria-label", remove.textContent + " · " + label);
      remove.onclick = () => {
        nextRemoval = [...container.children].indexOf(article);
        if (toggle("editions",id)) status(t("Removed from saved", "已移除收藏"));
        else nextRemoval = null;
      };
      article.append(info, remove);
      container.append(article);
    }
    saved.forEach(item => append(item, item.edition_id));
    missing.forEach(id => append(null,id));
    if (nextRemoval !== null) {
      const buttons = container.querySelectorAll("button");
      (buttons[Math.min(nextRemoval, buttons.length-1)] || container.querySelector("a")).focus();
      nextRemoval = null;
    }
  }

  function data(name) {
    if (store.has(name)) return Promise.resolve(store.get(name));
    if (pending.has(name)) return pending.get(name);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    const request = fetch(new URL(name, api), {credentials: "omit", signal: controller.signal}).then(response => {
      if (!response.ok) throw new Error("Directory missing");
      return response.json();
    }).then(content => { store.set(name,content); return content; }).finally(() => {
      clearTimeout(timer);
      pending.delete(name);
    });
    pending.set(name, request);
    return request;
  }
  async function render() {
    const turn = ++turns;
    const route = location.hash.slice(1);
    const page = pages.includes(route) ? route : "saved";
    byId("planner-error").hidden = true;
    byId("planner-loading").hidden = true;
    const {editions, searches} = state();
    byId("saved-total").textContent = String(editions.length);
    for (const name of pages) {
      byId(name).hidden = page !== name;
      const anchor = document.querySelector('.planner nav a[href="#' + name + '"]');
      if (page === name) anchor.setAttribute("aria-current","page");
      else anchor.removeAttribute("aria-current");
    }
    if (page === "transfer") return;
    const tools = {node, title, url, status, download};
    if (page === "subscriptions" && searches.length === 0) {
      window.SummaSearches.render({...tools,followed:[]});
      return;
    }
    if (["saved","compare"].includes(page) && editions.length === 0) {
      savedList([],[]);
      compare([]);
      return;
    }
    try {
      byId("planner-loading").hidden = false;
      const filters = page === "calendar" || page === "subscriptions" ? searches : [];
      const [directory, fields, texts] = await Promise.all([
        data("opportunities.json"),
        filters.length ? data("directory.json") : null,
        filters.some(q => new URLSearchParams(q).has("q")) ? data("search.json") : {}
      ]);
      if (turn !== turns) return;
      records = new Map(directory.opportunities.map(row => [row.edition_id,row]));
      const open = directory.opportunities.filter(isOpen);
      const saved = editions.map(id => records.get(id)).filter(Boolean)
        .sort((a,b) => Number(isOpen(b)) - Number(isOpen(a)) ||
          (a.application_deadline || "").localeCompare(b.application_deadline || ""));
      if (page === "saved") savedList(saved, editions.filter(id => !records.has(id)));
      if (page === "compare") compare(saved);
      if (filters.length || page === "calendar") {
        const followed = window.SummaSearches.follow(filters, fields?.rows || [], texts, open);
        if (page === "subscriptions") window.SummaSearches.render({...tools,followed});
        if (page === "calendar") window.SummaCalendar.render({...tools,saved,open,followed,day:day()});
      }
    } catch {
      if (turn !== turns) return;
      store.clear();
      byId("planner-error").hidden = false;
    } finally {
      if (turn === turns) byId("planner-loading").hidden = true;
    }
  }
  window.SummaTransfer.attach({
    node, download, searchTitle:window.SummaSearches.searchTitle,
    titleOf:id => records.has(id) ? title(records.get(id)) : null
  });
  byId("planner-retry").onclick = render;
  document.addEventListener("summa:savedchange", render);
  document.addEventListener("summa:languagechange", render);
  window.addEventListener("hashchange", event => {
    if (!new URL(event.newURL).hash.startsWith("#import=")) status("");
    render();
    window.scrollTo(0,0);
  });
  render();
})();
