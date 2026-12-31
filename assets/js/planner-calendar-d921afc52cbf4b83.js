(() => {
  "use strict";
  const {t} = window.SummaSaved;
  const byId = id => document.getElementById(id);
  const iso = date => date.toISOString().slice(0, 10);
  const dateString = value => /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) &&
    iso(new Date(value)) === value;
  const icsDate = day => day.replaceAll("-", "");
  const escape = text => text.replaceAll("\\", "\\\\").replace(/\r\n?|\n/g, "\\n")
    .replaceAll(",", "\\,").replaceAll(";", "\\;");
  function fold(line) {
    const utf8 = new TextEncoder();
    let output = "", width = 0;
    for (const character of line) {
      const n = utf8.encode(character).length;
      if (width + n > 75) { output += "\r\n "; width = 1; }
      output += character;
      width += n;
    }
    return output;
  }
  function cutoff(record) {
    const clock = record?.application_cutoff;
    if (!clock || record.application_status !== "open" ||
        (record.sessions?.length && (record.sessions.length < 2 || !dateString(record.application_deadline) ||
          record.sessions.some(s => s.application_deadline !== record.application_deadline))) ||
        !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00Z$/.test(clock.utc) ||
        !Number.isFinite(Date.parse(clock.utc)) || new Date(clock.utc).toISOString() !== clock.utc.slice(0, -1) + ".000Z" ||
        !/^[0-2]\d:[0-5]\d [A-Za-z ]+$/.test(clock.official) ||
        !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(clock.beijing)) return null;
    return clock;
  }
  function timeLabel(record) {
    const clock = cutoff(record);
    if (!clock) return "";
    return clock.official + " · " + t(clock.utc.slice(5,16).replace("T"," ") + " UTC",
      "北京时间 " + clock.beijing.slice(5));
  }
  function interval(event) {
    const clock = (!event.session || event.record?.sessions?.length) && cutoff(event.record);
    if (clock && event.record.application_deadline === event.date) {
      const start = Date.parse(clock.utc);
      const stamp = ms => new Date(ms).toISOString().replace(/[-:]/g, "").replace(".000Z", "Z");
      return ["DTSTART:" + stamp(start), "DTEND:" + stamp(start + 60000)];
    }
    const next = new Date(event.date);
    next.setUTCDate(next.getUTCDate() + 1);
    return ["DTSTART;VALUE=DATE:" + icsDate(event.date), "DTEND;VALUE=DATE:" + icsDate(iso(next))];
  }
  function deadlines(records, today) {
    const events = [];
    for (const record of records) {
      if (record.application_status !== "open") continue;
      const sessions = (record.sessions || []).filter(s => s.application_deadline);
      // A latest-session cutoff cannot be re-used for a different or undated session.
      for (const [index, part] of (sessions.length ? sessions : [record]).entries()) {
        const date = part.application_deadline;
        if (!dateString(date) || date < today) continue;
        const session = sessions.length ? part.name || t("Session ", "时段 ") + (index + 1) : "";
        events.push({record, date, session, index});
      }
    }
    return events.sort((a,b) => a.date.localeCompare(b.date));
  }
  function calendarFile(events, alarm) {
    if (![0, 1, 3, 7, 14].includes(alarm)) throw new Error("Invalid reminder interval");
    const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
    const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Summa//Application Calendar//EN", "CALSCALE:GREGORIAN"];
    for (const event of events) {
      lines.push("BEGIN:VEVENT", "UID:" + encodeURIComponent(event.id) + "-" + event.index + "@summa",
        "DTSTAMP:" + stamp, ...interval(event),
        "SUMMARY:" + escape(t("Application deadline · ", "申请截止 · ") + event.title),
        "DESCRIPTION:" + escape(t("Verify the exact cutoff on the official page.", "请在官网核对具体截止时间。") + "\n" + event.url),
        "TRANSP:TRANSPARENT");
      if (alarm) lines.push("BEGIN:VALARM", "TRIGGER:-P" + alarm + "D", "ACTION:DISPLAY",
        "DESCRIPTION:" + escape(event.title), "END:VALARM");
      lines.push("END:VEVENT");
    }
    lines.push("END:VCALENDAR", "");
    return lines.map(fold).join("\r\n");
  }
  function options(select, entries, fallback) {
    const before = select.value;
    select.replaceChildren(...entries.map(([id, label]) => new Option(label, id)));
    select.value = entries.some(([id]) => id === before) ? before : fallback;
  }
  function render({saved, open, followed, day, title, url, node, download}) {
    const scope = byId("calendar-scope"), month = byId("calendar-month");
    const items = byId("calendar-list"), exportButton = byId("calendar-export");
    const scopes = new Map([["saved", saved], ["all", open], ...followed]);
    options(scope, [["saved", t("Saved", "我的收藏")], ["all", t("All open calls", "全部开放项目")],
      ...followed.map(([query,, label]) => [query, label])], saved.length ? "saved" : "all");
    function draw(newScope) {
      const events = deadlines(scopes.get(scope.value), day).map(event => ({
        ...event, id: event.record.edition_id, url: url(event.record),
        title: [title(event.record), event.session].filter(Boolean).join(" · ")
      }));
      if (newScope) month.value = "";
      const months = [...new Set(events.map(e => e.date.slice(0,7)))];
      options(month, [["", t("All months", "全部月份")], ...months.map(m => [m,m])], "");
      const shown = events.filter(e => e.date.startsWith(month.value));
      items.replaceChildren();
      exportButton.disabled = shown.length === 0;
      exportButton.onclick = () => download("summa-deadlines.ics", "text/calendar", calendarFile(shown, Number(byId("calendar-alarm").value)));
      if (!shown.length) {
        items.append(node("p", t("No upcoming deadlines for this selection.", "当前范围暂无待截止的项目。")));
        return;
      }
      const summary = node("p", t(shown.length + " deadlines", "共 " + shown.length + " 个截止日"));
      summary.setAttribute("role", "status");
      items.append(summary);
      let group, current;
      for (const event of shown) {
        if (current !== event.date) {
          current = event.date;
          group = node("ul");
          items.append(node("h3", current), group);
        }
        const li = node("li"), link = node("a", event.title);
        link.href = event.url;
        li.append(link);
        const clock = timeLabel(event.record);
        if (clock) li.append(node("small", " · " + clock));
        group.append(li);
      }
    }
    scope.onchange = () => draw(true);
    month.onchange = () => draw(false);
    draw(false);
  }
  window.SummaCalendar = {render, calendarFile, deadlines, timeLabel};
})();
