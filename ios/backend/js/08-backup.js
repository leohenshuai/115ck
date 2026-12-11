/* ============ 全部设置/数据 导出与导入 ============ */
(function () {
  var exportBtn = document.getElementById("exportDataBtn"),
    importBtn = document.getElementById("importDataBtn"),
    diagnosticBtn = document.getElementById("exportDiagnosticBtn"),
    detailBtn = document.getElementById("exportDiagnosticDetailBtn"),
    fileInput = document.getElementById("importDataFile");
  if (!exportBtn || !importBtn || !fileInput) return;

  function stamp() {
    var d = new Date();
    function p(n) { return String(n).padStart(2, "0"); }
    return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "_" + p(d.getHours()) + p(d.getMinutes());
  }

  exportBtn.addEventListener("click", function () {
    try {
      var data = {};
      for (var i = 0; i < localStorage.length; i++) {
        var key = localStorage.key(i);
        data[key] = localStorage.getItem(key);
      }
      if (!Object.keys(data).length) { window.addLog("本机还没有可导出的设置或数据", "warn"); return; }
      var payload = {
        app: "115ck_pwa", kind: "full_backup", version: 1,
        exported_at: new Date().toISOString(), data: data
      };
      var blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url; a.download = "115ck_备份_" + stamp() + ".json";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
      window.addLog("已导出全部设置与数据（" + Object.keys(data).length +
        " 项，含加密 CK），请妥善保管备份文件", "success");
    } catch (e) {
      window.addLog("导出失败：" + e.message, "error");
    }
  });

  function exportDiagnostic(detailed, button) {
    if (!(window.getMode && window.getMode() === "proxy") || !window.fetchJson115) {
      window.addLog("导出故障包需要先启动本地后端", "warn"); return;
    }
    var logBox = detailed && document.getElementById("logBox");
    var logs = logBox ? logBox.innerText : "";
    var client = detailed ? {
      user_agent: navigator.userAgent,
      language: navigator.language,
      screen: screen.width + "x" + screen.height,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone
    } : {};
    if (detailed && !window.confirm("详细故障包预览\n\n" +
        "包含最近的前端日志（" + logs.length + " 字符）、后端事件、最近失败项的文件名与目录，" +
        "以及设备浏览器信息、语言、屏幕尺寸和时区。请在分享前检查内容。\n\n导出详细故障包？")) return;

    var label = button.textContent;
    button.disabled = true; button.textContent = "正在生成故障包…";
    window.fetchJson115("/api115/diagnostic/export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(detailed ? { detailed: true, frontend_logs: logs, client: client } : {})
    }).then(function (res) {
      if (!res || !res.state || !res.data_base64) throw new Error((res && res.message) || "后端未返回故障包");
      var binary = atob(res.data_base64), bytes = new Uint8Array(binary.length);
      for (var j = 0; j < binary.length; j++) bytes[j] = binary.charCodeAt(j);
      var blob = new Blob([bytes], { type: res.mime || "application/zip" });
      var url = URL.createObjectURL(blob), a = document.createElement("a");
      a.href = url; a.download = res.filename || ("115CK_Diagnostic_" + stamp() + ".zip");
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
      window.addLog(detailed ? "详细故障包已导出，请检查后再分享" : "脱敏故障包已导出", "success");
    }).catch(function (e) {
      window.addLog("故障包导出失败：" + e.message, "error");
    }).finally(function () {
      button.disabled = false; button.textContent = label;
    });
  }

  if (diagnosticBtn) diagnosticBtn.addEventListener("click", function () {
    exportDiagnostic(false, diagnosticBtn);
  });
  if (detailBtn) detailBtn.addEventListener("click", function () {
    exportDiagnostic(true, detailBtn);
  });

  importBtn.addEventListener("click", function () { fileInput.click(); });
  fileInput.addEventListener("change", function () {
    var file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function () {
      try {
        var payload = JSON.parse(String(reader.result || ""));
        var data = payload && payload.data;
        if (!data || typeof data !== "object" || Array.isArray(data))
          throw new Error("不是有效的 115 工具箱备份文件");
        var keys = Object.keys(data);
        if (!keys.length) throw new Error("备份文件内没有数据");
        if (!window.confirm("将从「" + file.name + "」导入 " + keys.length +
            " 项设置/数据。\n\n本机现有数据会被备份内容整体替换，导入后页面自动刷新。\n\n确定继续？")) {
          window.addLog("已取消导入", "info"); return;
        }
        // 只导入本应用自己的 key，且单项不超过 2MB；其它一律跳过，防止塞入无关或超大数据。
        var KNOWN = /^(ck115_|tmdb_|upload_|ui_prefs_|dup_|ck_)/;
        var accepted = keys.filter(function (k) {
          return KNOWN.test(k) && typeof data[k] === "string" && data[k].length <= 2 * 1024 * 1024;
        });
        if (!accepted.length) throw new Error("备份里没有可识别的数据项");
        var skipped = keys.length - accepted.length;
        // 先整体备份当前数据；写入任何一步失败都回滚，绝不留下半截数据。
        var backup = {};
        for (var bi = 0; bi < localStorage.length; bi++) {
          var bk = localStorage.key(bi); backup[bk] = localStorage.getItem(bk);
        }
        try {
          localStorage.clear();
          accepted.forEach(function (key) { localStorage.setItem(key, String(data[key])); });
        } catch (writeError) {
          try {
            localStorage.clear();
            Object.keys(backup).forEach(function (k) { localStorage.setItem(k, backup[k]); });
          } catch (e2) {}
          throw new Error("写入失败，已恢复原有数据（" + writeError.message + "）");
        }
        window.addLog("导入完成：" + accepted.length + " 项已恢复" +
          (skipped ? "，跳过 " + skipped + " 项无法识别的数据" : "") + "，正在刷新页面…", "success");
        setTimeout(function () { window.location.reload(); }, 800);
      } catch (e) {
        window.addLog("导入失败：" + e.message, "error");
      }
    };
    reader.onerror = function () { window.addLog("读取备份文件失败", "error"); };
    reader.readAsText(file);
  });
})();
