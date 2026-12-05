/* 咖啡烘焙曲线台 · 出厂封袋 */
(function () {
  const api = "/api/packs";
  const title = "出厂封袋";
  async function refresh() {
    const rows = await CF.get(api);
    const items = (rows.items || []).map((r) => {
      if (r.moisture_block === "overlimit") {
        r.status = r.status + " ｜ 拒因：" + (r.reject_reason || "含水超标禁签");
      }
      return r;
    });
    CF.renderTable(document.getElementById("data-table"), items, ["id", "status", "moisture_block", "reject_reason", "note"]);
    const sum = await CF.get(api + "/summary");
    const bundle = await CF.get("/api/gate/snapshot?ref=packs-lamp");
    const gate = bundle.readiness || {};
    const lamp = document.getElementById("seal-lamp");
    if (lamp) {
      const over = gate.overlimit_batches || [];
      lamp.innerHTML =
        '<span class="chip ok">可签批：' + JSON.stringify(gate.compliant_batches || []) + "</span> " +
        '<span class="chip ' + (over.length ? "warn" : "ok") + '">超标剔出：' + JSON.stringify(over) + "</span>";
    }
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
