/* ============ PWA Service Worker 注册 ============ */
(function () {
  if (!("serviceWorker" in navigator)) {
    window.addLog && window.addLog("当前环境不支持 Service Worker，无法离线缓存", "warn");
    return;
  }
  var refreshing = false, updatePending = false;
  // 任务进行中（扫描/整理/去重/后端自动任务）不强制刷新页面：刷新会中断进行中的请求，
  // 还可能让用户误以为任务丢失。有任务时推迟，空闲后再刷新。
  function pageBusy() {
    try {
      if (document.getElementById("tmdbAutoCancelBtn") &&
          document.getElementById("tmdbAutoCancelBtn").style.display !== "none") return true;
      var cancel = document.getElementById("tmdbCancelBtn");
      if (cancel && !cancel.disabled) return true;
    } catch (e) {}
    return false;
  }
  function reloadWhenIdle() {
    if (refreshing) return;
    if (pageBusy()) {
      if (!updatePending) {
        updatePending = true;
        window.addLog && window.addLog("发现新版本，任务结束后自动更新", "info");
      }
      window.setTimeout(reloadWhenIdle, 5000);
      return;
    }
    refreshing = true;
    window.addLog && window.addLog("检测到新版本，正在自动更新…", "success");
    window.location.reload();
  }
  navigator.serviceWorker.addEventListener("controllerchange", reloadWhenIdle);

  navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).then(function (reg) {
    if (reg.active) {
      window.addLog && window.addLog("PWA 已缓存，可离线打开界面", "success");
    }
    reg.addEventListener("updatefound", function () {
      var w = reg.installing;
      if (!w) return;
      w.addEventListener("statechange", function () {
        if (w.state === "installed") {
          if (navigator.serviceWorker.controller) {
            window.addLog && window.addLog("发现新版本，正在自动安装…", "success");
          } else {
            window.addLog && window.addLog("PWA 已缓存，可离线打开界面", "success");
          }
        }
      });
    });

    // 打开页面、从后台回来、重新聚焦以及每 5 分钟主动检查一次。
    function checkUpdate() {
      if (navigator.onLine) reg.update().catch(function () {});
    }
    checkUpdate();
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) checkUpdate();
    });
    window.addEventListener("focus", checkUpdate);
    window.addEventListener("online", checkUpdate);
    window.setInterval(checkUpdate, 5 * 60 * 1000);
  }).catch(function (e) {
    window.addLog && window.addLog("Service Worker 注册失败：" + e.message, "error");
  });
})();
