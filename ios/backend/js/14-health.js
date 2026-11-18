/* 115 接口体检：只读探测各核心接口，115 改版时一眼看出哪个挂了 */
(function () {
  var btn = document.getElementById("apiHealthBtn"), out = document.getElementById("apiHealthOut");
  if (!btn || !out) return;
  btn.addEventListener("click", function () {
    var ck = window.getCurrentCookie ? (window.getCurrentCookie() || "") : "";
    if (!ck && window.ckGetList) { var l = window.ckGetList() || []; if (l[0]) ck = l[0].cookie || ""; }
    btn.disabled = true; out.textContent = "体检中…（约 10 秒）";
    window.fetchJson115("/api115/health/probe", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: ck })
    }).then(function (res) {
      btn.disabled = false; out.textContent = "";
      (res.items || []).forEach(function (it) {
        var d = document.createElement("div");
        d.textContent = (it.skipped ? "⚪ " : it.ok ? "🟢 " : "🔴 ") + it.name + " · " + it.detail + (it.ms ? "（" + it.ms + "ms）" : "");
        out.appendChild(d);
      });
      var sum = document.createElement("div"); sum.style.marginTop = "4px";
      sum.textContent = res.bad && res.bad.length ? "异常 " + res.bad.length + " 项，已写入诊断日志" : "全部正常" + (ck ? "" : "（未选 CK，仅测无需登录的接口）");
      out.appendChild(sum);
      if (window.addLog) window.addLog("接口体检：" + sum.textContent, res.bad && res.bad.length ? "warn" : "success");
    }).catch(function (e) { btn.disabled = false; out.textContent = "体检失败：" + e.message; });
  });
})();
