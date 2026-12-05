/* 咖啡烘焙曲线台 · 含水复测 */
(function () {
  const api = "/api/moistures";
  const title = "含水复测";
  async function refresh() {
    const rows = await CF.get(api);
    const items = (rows.items || []).map((r) => {
      if (r.moisture_flag === "overlimit") {
        r.moisture_flag = "超标·禁签封袋";
      } else if (r.moisture_flag === "ok") {
        r.moisture_flag = "合规";
      }
      return r;
    });
    CF.renderTable(document.getElementById("data-table"), items, ["id", "status", "pct", "pct_limit", "moisture_flag", "reject_reason", "note"]);
    const sum = await CF.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    CF.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CF.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CF.post(api, body);
        CF.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { CF.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CF.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CF.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CF.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await CF.boot(title); await refresh(); }
      catch (e) { CF.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
