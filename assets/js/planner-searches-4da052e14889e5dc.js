(() => {
  "use strict";
  const {t, toggle, seenKey} = window.SummaSaved;
  const labels = JSON.parse(document.getElementById("subscription-list")?.dataset.filterLabels || "{}");
  const facets = {
    q: ["Keyword", "关键词"], kind: ["Type", "类型"], topic: ["Topic", "学科"], funding: ["Funding", "资助"],
    country: ["Country", "国家"], level: ["Level", "学段"], month: ["Deadline", "截止月份"],
    benefit: ["Support", "支持"], fresh: ["New", "新增"],
    access: ["Applicants", "申请范围"], condition: ["Application details", "申请信息"]
  };
  function valueLabel(key, value) {
    if (value === "unknown" && ["country","level","topic"].includes(key)) return t("Unconfirmed", "暂未核实");
    const translated = labels[key]?.[value];
    return Array.isArray(translated) ? t(...translated) : value;
  }
  function searchTitle(query) {
    return [...new URLSearchParams(query)].map(([key, value]) =>
      t(...facets[key]) + " · " + valueLabel(key, value)
    ).join(" / ");
  }
  function matches(row, query, texts) {
    const criteria = typeof query === "string" ? new URLSearchParams(query) : query;
    for (const [key, value] of criteria) {
      if (key === "q") {
        if (!Object.hasOwn(texts, row.id) || !texts[row.id].toLowerCase().includes(value.toLowerCase())) return false;
        continue;
      }
      const actual = row[key === "topic" ? "topics" : key] || "";
      if (key === "access") {
        if (!window.SummaSaved.accessValues(actual).includes(value)) return false;
      } else if (value === "unknown" && ["country","level","topic"].includes(key)) {
        if (actual && actual !== "unknown") return false;
      } else if (!actual.split("|").includes(value)) return false;
    }
    return true;
  }
  function follow(queries, index, texts, open) {
    // The API is ranked independently. Keep the directory's default order,
    // including ties, but never bring back a call that has already closed.
    const records = new Map(open.map(item => [item.edition_id, item]));
    const current = index.filter(row => records.has(row.id));
    return queries.map(query => {
      const criteria = new URLSearchParams(query);
      const items = current.filter(row => matches(row, criteria, texts)).map(row => records.get(row.id));
      return [query, items, searchTitle(query)];
    });
  }
  // Only an explicit acknowledgement changes the per-search read state.
  function render({followed, node, title, url, status}) {
    const list = document.getElementById("subscription-list");
    list.replaceChildren();
    if (!followed.length) {
      list.append(node("p", t("No followed searches yet.", "暂无订阅。")));
      return;
    }
    for (const [query, records, label] of followed) {
      const section = node("article"), heading = node("h3"), link = node("a", label);
      link.href = "explore.html?" + query;
      heading.append(link);
      const count = node("p");
      const mark = node("button", t("Mark all as seen", "全部标为已读"), "button tonal");
      const remove = node("button", t("Unfollow", "取消订阅"), "button tonal");
      const results = node("details");
      const summary = node("summary", t("View matches", "查看匹配项目"));
      results.append(summary);
      const items = node("ul");
      results.append(items);
      function draw() {
        let known = [];
        try { known = JSON.parse(localStorage.getItem(seenKey(query))) || []; } catch { /* unread by default */ }
        const seen = new Set(Array.isArray(known) ? known : []);
        const unseen = records.filter(item => !seen.has(item.edition_id)).length;
        count.textContent = t(records.length + " open · " + unseen + " unseen", records.length + " 个开放项目 · " + unseen + " 个未读");
        mark.disabled = unseen === 0;
        items.replaceChildren();
        results.hidden = records.length === 0;
        for (const item of records) {
          const li = node("li"), a = node("a", title(item));
          a.href = url(item);
          const info = node("p", "", "planner-date");
          if (!seen.has(item.edition_id)) info.append(node("strong", t("Unseen · ", "未读 · ")));
          const clock = window.SummaCalendar?.timeLabel?.(item);
          if (!clock && item.sessions?.some(part => part.application_deadline)) {
            info.append(t("Check individual session deadlines", "请按时段核对截止日"));
          } else {
            const date = node("time", item.application_deadline);
            date.dateTime = item.application_deadline;
            info.append(t("Apply by ", "申请截止 "), date);
            if (clock) info.append(" · " + clock);
          }
          li.append(info, a);
          items.append(li);
        }
      }
      mark.onclick = () => {
        try {
          localStorage.setItem(seenKey(query), JSON.stringify(records.map(item => item.edition_id)));
          draw();
          status(t("All matches marked as seen.", "已将全部匹配项目标为已读。"));
        } catch { status(t("Unable to save read status.", "无法保存已读状态。")); }
      };
      remove.onclick = () => {
        if (toggle("searches",query)) {
          status(t("Unfollowed search", "已取消订阅"));
          document.querySelector("#subscriptions a").focus();
        }
      };
      draw();
      const actions = node("div", "", "planner-controls");
      actions.append(mark, remove);
      section.append(heading, count, results, actions);
      list.append(section);
    }
  }
  window.SummaSearches = {matches, valueLabel, searchTitle, follow, render};
})();
