(() => {
  "use strict";
  const {t, status, validate, merge, state, update} = window.SummaSaved;
  const byId = id => document.getElementById(id);
  const prefix = "#import=";
  const maxURL = 6000;
  function encode(data) {
    const bytes = new TextEncoder().encode(JSON.stringify(data));
    if (bytes.length > maxURL) throw new Error("Use file export");
    const value = btoa(String.fromCharCode(...bytes)).replaceAll("/", "_").replaceAll("+", "-").replace(/=+$/, "");
    if (value.length > maxURL) throw new Error("Use file export");
    return value;
  }
  function decode(value) {
    if (!value || value.length > maxURL || /[^A-Za-z0-9_-]/.test(value)) throw new Error("Invalid transfer");
    const binary = atob(value.replaceAll("_", "/").replaceAll("-", "+"));
    const bytes = Uint8Array.from(binary, c => c.charCodeAt(0));
    return validate(JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes)));
  }
  function attach({download, node, searchTitle, titleOf}) {
    const review = byId("transfer-review"), input = byId("open-backup");
    let pending, generation = 0;
    const fail = () => status(t("Invalid or oversized Summa backup. No changes were made.", "备份无效或过大，未更改本机数据。"));
    function discard() {
      generation++;
      pending = null;
      review.hidden = true;
      input.value = "";
      byId("transfer-items").replaceChildren();
    }
    function preview(data) {
      const {editions, searches} = data;
      pending = data;
      byId("transfer-preview").textContent = t(
        editions.length + " saved editions · " + searches.length + " searches",
        "含 " + editions.length + " 个收藏和 " + searches.length + " 条搜索条件"
      );
      byId("transfer-items").replaceChildren(
        ...searches.map(query => node("li", searchTitle(query))),
        ...editions.map(id => node("li", titleOf(id) || id))
      );
      review.hidden = false;
      byId("cancel-backup").focus();
    }
    byId("cancel-backup").onclick = () => { discard(); input.focus(); };
    byId("merge-backup").onclick = () => {
      if (!pending || !update(current => merge(current, pending))) return;
      discard();
      input.focus();
      status(t("Transfer complete. Your previous items are included.", "已合并，原有收藏和订阅均保留。"));
    };
    byId("save-backup").onclick = () => download("summa-saved.json", "application/json", JSON.stringify(state(), null, 2));
    byId("copy-backup").onclick = async () => {
      const link = new URL("saved.html", location.href);
      try {
        link.hash = prefix + encode(state());
        await navigator.clipboard.writeText(link.href);
        status(t("Link copied. Share it only with someone you trust.", "链接已复制，请仅分享给信任的人。"));
      } catch {
        status(t("Link too long or clipboard unavailable. Download the backup instead.", "链接过长或剪贴板不可用，请下载备份。"));
      }
    };
    input.onchange = async () => {
      const file = input.files[0];
      discard();
      if (!file) return;
      const current = generation;
      if (file.size > 2_000_000) { fail(); return; }
      try {
        const data = validate(JSON.parse(await file.text()));
        if (current === generation) preview(data);
      } catch { if (current === generation) fail(); }
    };
    function receive() {
      if (!location.hash.startsWith(prefix)) return;
      const data = location.hash.slice(prefix.length);
      history.replaceState(null, "", location.pathname + "#transfer");
      discard();
      try { preview(decode(data)); } catch { fail(); }
    }
    window.addEventListener("hashchange", receive);
    receive();
  }
  window.SummaTransfer = {attach, encode, decode};
})();
