/* ============ 磁力离线（115 lixian） ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var lixCkSel = $("lixCkSel"), lixQuota = $("lixQuota"),
      lixRefreshBtn = $("lixRefreshBtn"), lixPrevBtn = $("lixPrevBtn"),
      lixNextBtn = $("lixNextBtn"), lixList = $("lixList"),
      lixClearFailBtn = $("lixClearFailBtn"), lixClearDoneBtn = $("lixClearDoneBtn"),
      lixClearAllBtn = $("lixClearAllBtn"), lixClearMask = $("lixClearMask"),
      lixClearText = $("lixClearText"), lixClearFileRow = $("lixClearFileRow"),
      lixClearFile = $("lixClearFile"), lixClearOk = $("lixClearOk"),
      lixClearCancel = $("lixClearCancel"), lixToastEl = $("toast");
  var page = 1;
  var lastReqAt = 0;

  var APP_NAMES = {};
  (function () {
    var opts = $("appSel").querySelectorAll("option");
    for (var i = 0; i < opts.length; i++) APP_NAMES[opts[i].value] = opts[i].text;
  })();

  // CK 下拉：复用 CK 管理解锁后的内存明文（ckGetList），不落盘、不记录日志
  function lixRefreshCk() {
    var prev = lixCkSel.value;
    lixCkSel.innerHTML = "";
    var list = (window.ckVault && window.ckVault.isUnlocked() && window.ckGetList)
      ? window.ckGetList() : [];
    if (!list.length) {
      var o = document.createElement("option");
      o.value = "";
      o.textContent = (window.ckVault && window.ckVault.isUnlocked())
        ? "（CK 列表为空，请先在「CK 与设备」添加）"
        : "（请先解锁主密码）";
      lixCkSel.appendChild(o);
      return;
    }
    for (var i = 0; i < list.length; i++) {
      var it = list[i] || {};
      var opt = document.createElement("option");
      opt.value = "ck:" + i;
      opt.textContent = it.name || ((APP_NAMES[it.app] || it.app || "未知类型") + " #" + (i + 1));
      lixCkSel.appendChild(opt);
    }
    for (var j = 0; j < lixCkSel.options.length; j++) {
      if (lixCkSel.options[j].value === prev) { lixCkSel.value = prev; break; }
    }
  }
  window.lixRefreshCk = lixRefreshCk;
  window.lixTabShown = function () {
    lixRefreshCk();
    if (window.getMode && window.getMode() === "direct") {
      window.addLog("磁力离线需要代理模式，请用 proxy115.py 启动本页面", "warn");
    }
  };

  function resolveCk() {
    var v = lixCkSel.value;
    if (v.indexOf("ck:") !== 0) return "";
    var list = window.ckGetList ? window.ckGetList() : [];
    var it = list[Number(v.slice(3))];
    return it ? (it.cookie || "") : "";
  }

  function precheck() {
    if (!(window.ckVault && window.ckVault.isUnlocked())) {
      window.addLog("请先解锁主密码再使用磁力离线", "warn");
      return false;
    }
    if (window.getMode && window.getMode() === "direct") {
      window.addLog("直连模式无法调用离线接口，请用 proxy115.py 代理模式打开本页面", "warn");
      return false;
    }
    if (!resolveCk()) {
      window.addLog("请先选择要使用的 CK", "warn");
      return false;
    }
    var now = Date.now();
    if (now - lastReqAt < 3000) {
      window.addLog("操作太频繁，请等几秒再试", "warn");
      return false;
    }
    lastReqAt = now;
    return true;
  }

  function fmtSize(v) {
    var n = Number(v);
    if (!isFinite(n) || n < 0) return "";
    var units = ["B", "KB", "MB", "GB", "TB"];
    var i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : n) + " " + units[i];
  }
  function fmtTime(v) {
    var n = Number(v);
    if (!isFinite(n) || !n) return "";
    var d = new Date(n > 1e12 ? n : n * 1000);
    var pad = function (x) { return (x < 10 ? "0" : "") + x; };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
      " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }
  var STATUS_TEXT = { "-1": "失败", "0": "排队中", "1": "下载中", "2": "已完成" };
  function statusText(s) {
    var t = STATUS_TEXT[String(s)];
    return t || ("状态 " + s);
  }
  function statusCls(s) {
    s = String(s);
    if (s === "2") return "s-done";
    if (s === "-1") return "s-fail";
    if (s === "1") return "s-run";
    return "";
  }

  /* ---------- 添加任务 ----------
     提炼为 window.lixSubmitMagnet 供统一卡片调用：lines 为已分类好的
     磁力/直链行，wpPathId 为统一卡片目录选择器选定的保存目录 cid
     （字符串，缺省 "0" = 根目录）。逐条结果原本渲染在卡片内的结果区，
     该区域已随旧卡片删除，现统一改为 addLog 日志输出。
     返回 Promise 供调用方串行衔接。 */
  window.lixSubmitMagnet = function (lines, wpPathId) {
    if (!lines.length) {
      window.addLog("没有可提交的磁力/直链", "warn");
      return Promise.resolve({ ok: false, successCount: 0, failureCount: 0 });
    }
    if (lines.length > 20) {
      window.addLog("一次最多添加 20 条链接", "warn");
      return Promise.resolve({ ok: false, successCount: 0, failureCount: lines.length });
    }
    // 保存目录名仅用于日志展示，取不到元素时退化为不显示
    var dirNameEl = document.getElementById("mxDirName");
    var dirName = dirNameEl ? dirNameEl.textContent : "";
    window.addLog("提交 " + lines.length + " 条离线任务" +
      (dirName ? "，保存到：" + dirName : "") + "...", "info");
    return window.fetchJson115("/api115/lixian/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: resolveCk(), urls: lines, wp_path_id: wpPathId || "0" })
    }).then(function (res) {
      if (!res || res.state === false || res.state === 0) {
        window.addLog("添加离线任务失败：" + ((res && (res.error_msg || res.message || res.error)) || "115 返回失败"), "error");
        return { ok: false, successCount: 0, failureCount: lines.length };
      }
      // data.result 为逐条结果数组（字段容错）；无明细时按整体成功处理
      var results = res.data && (res.data.result || res.data.results);
      if (Array.isArray(results) && results.length) {
        var ok = 0, failMsgs = [];
        results.forEach(function (r, i) {
          r = r || {};
          var good = r.state === true || r.state === 1 || r.info_hash;
          var reason = good ? "" : String(r.error_msg || r.message || r.error || "未知原因");
          if (good) ok++;
          else failMsgs.push("第 " + (i + 1) + " 条 " + reason);
          window.addLog("第 " + (i + 1) + " 条：" + (good ? "添加成功" : "失败 " + reason) +
            (r.name ? " · " + r.name : ""), good ? "info" : "error");
        });
        var fail = Math.max(0, lines.length - ok);
        if (results.length < lines.length) {
          failMsgs.push("115仅返回 " + results.length + " 条结果，期望 " + lines.length + " 条");
        }
        lixToast(ok + " 条成功，" + fail + " 条失败");
        window.addLog("离线任务添加结果：" + ok + " 条成功，" + fail + " 条失败" +
          (failMsgs.length ? "；失败原因：" + failMsgs.join("；") : ""),
          fail ? "warn" : "success");
        loadTasks(page, true);
        return { ok: fail === 0, successCount: ok, failureCount: fail };
      } else {
        window.addLog("离线任务提交成功（共 " + lines.length + " 条）", "success");
        loadTasks(page, true);
        return { ok: true, successCount: lines.length, failureCount: 0 };
      }
    }).catch(function (e) {
      window.addLog("添加离线任务异常：" + e.message, "error");
      return { ok: false, successCount: 0, failureCount: lines.length };
    });
  };

  // 暴露给统一识别 IIFE 复用（CK 下拉就是 lixCkSel，实现不变）
  window.lixResolveCk = resolveCk;
  window.lixPrecheck = precheck;

  /* ---------- 任务列表 ---------- */
  function loadTasks(p, skipPrecheck) {
    // skipPrecheck：删除/清除成功后的自动刷新，避免被 3 秒防抖拦截
    if (!skipPrecheck && !precheck()) return;
    lixRefreshBtn.disabled = true;
    window.fetchJson115("/api115/lixian/list", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: resolveCk(), page: p })
    }).then(function (res) {
      lixRefreshBtn.disabled = false;
      if (!res || res.state === false || res.state === 0) {
        window.addLog("获取离线任务列表失败：" + ((res && (res.error_msg || res.message || res.error)) || "115 返回失败"), "error");
        return;
      }
      page = p;
      renderTasks(res);
      var tasks = Array.isArray(res.tasks) ? res.tasks : [];
      window.addLog("离线任务列表已刷新（第 " + p + " 页，共 " + tasks.length + " 条）", "success");
    }).catch(function (e) {
      lixRefreshBtn.disabled = false;
      window.addLog("获取离线任务列表异常：" + e.message, "error");
    });
  }

  function renderTasks(res) {
    if (res.quota !== undefined && res.quota !== null) {
      lixQuota.textContent = "本月离线配额剩余：" + res.quota + " 次";
      lixQuota.style.display = "block";
    } else {
      lixQuota.style.display = "none";
    }
    lixList.innerHTML = "";
    var tasks = Array.isArray(res.tasks) ? res.tasks : [];
    if (!tasks.length) {
      var empty = document.createElement("div");
      empty.className = "empty-tip";
      empty.textContent = "暂无离线任务";
      lixList.appendChild(empty);
      return;
    }
    tasks.forEach(function (t) {
      t = t || {};
      var item = document.createElement("div");
      item.className = "lix-item";

      var name = document.createElement("div");
      name.className = "lix-name";
      name.textContent = t.name || t.url || "（未命名任务）";
      item.appendChild(name);

      var meta = document.createElement("div");
      meta.className = "lix-meta";
      var st = document.createElement("span");
      st.className = "lix-status " + statusCls(t.status);
      st.textContent = statusText(t.status);
      meta.appendChild(st);
      var info = document.createElement("span");
      var parts = [];
      var sz = fmtSize(t.size);
      if (sz) parts.push(sz);
      var tm = fmtTime(t.add_time);
      if (tm) parts.push("添加于 " + tm);
      info.textContent = parts.join(" · ");
      meta.appendChild(info);
      item.appendChild(meta);

      var pct = Number(t.percentDone);
      if (!isFinite(pct) || pct < 0) pct = 0;
      if (pct > 100) pct = 100;
      var bar = document.createElement("div");
      bar.className = "lix-bar" + (String(t.status) === "2" ? " done" : String(t.status) === "-1" ? " fail" : "");
      var fill = document.createElement("div");
      fill.style.width = pct + "%";
      bar.appendChild(fill);
      item.appendChild(bar);

      var pctText = document.createElement("div");
      pctText.className = "lix-meta";
      pctText.textContent = "进度 " + (Math.round(pct * 10) / 10) + "%";
      item.appendChild(pctText);

      var del = document.createElement("button");
      del.className = "lix-del";
      del.textContent = "删除";
      (function (hash, tname) {
        del.addEventListener("click", function () { delTask(hash, tname); });
      })(t.info_hash, t.name || t.url || "该任务");
      item.appendChild(del);

      lixList.appendChild(item);
    });
  }

  function delTask(hash, name) {
    if (!hash) { window.addLog("该任务缺少 info_hash，无法删除", "warn"); return; }
    if (!confirm("确定删除离线任务「" + name + "」？")) return;
    // 二次确认：是否连同已离线下载的源文件一起删除
    var flag = confirm("是否同时删除源文件？\n「确定」= 任务和源文件一起删除\n「取消」= 仅删除任务记录") ? 1 : 0;
    if (!precheck()) return;
    window.addLog("删除离线任务（" + (flag ? "含源文件" : "保留源文件") + "）...", "warn");
    window.fetchJson115("/api115/lixian/del", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: resolveCk(), hash: hash, flag: flag })
    }).then(function (res) {
      if (res && res.state !== false && res.state !== 0) {
        window.addLog("任务已删除", "success");
        loadTasks(page, true);
      } else {
        window.addLog("删除失败：" + ((res && (res.error_msg || res.message || res.error)) || "115 返回失败"), "error");
      }
    }).catch(function (e) {
      window.addLog("删除任务异常：" + e.message, "error");
    });
  }

  /* ---------- 批量清除（task_clear） ----------
     说明：单条删除走 ac=task_del，对「已完成」任务 115 网页端实际依赖
     task_clear(flag=0) 才能清掉记录，故批量清除接口同时覆盖该场景。
     flag: 0=已完成 1=全部 2=已失败 4=已完成+删源文件 5=全部+删源文件 */
  function lixToast(msg) {
    lixToastEl.textContent = msg;
    lixToastEl.style.opacity = 1;
    setTimeout(function () { lixToastEl.style.opacity = 0; }, 2000);
  }

  // 二次确认弹窗：text 确认文案，allowFile 是否显示「同时删除源文件」勾选
  function lixConfirmClear(text, allowFile, cb) {
    lixClearText.textContent = text;
    lixClearFileRow.style.display = allowFile ? "flex" : "none";
    lixClearFile.checked = false;
    lixClearMask.className = "show";
    function close() {
      lixClearMask.className = "";
      lixClearOk.removeEventListener("click", onOk);
      lixClearCancel.removeEventListener("click", onCancel);
    }
    function onOk() { var f = lixClearFile.checked; close(); cb(allowFile && f); }
    function onCancel() { close(); window.addLog("已取消：" + text, "info"); }
    lixClearOk.addEventListener("click", onOk);
    lixClearCancel.addEventListener("click", onCancel);
  }

  function clearTasks(label, flagPlain, flagWithFile, allowFile) {
    if (!precheck()) return;
    lixConfirmClear("确定" + label + "？此操作不可恢复。", allowFile, function (delFile) {
      var flag = delFile ? flagWithFile : flagPlain;
      window.addLog(label + "（" + (delFile ? "含源文件" : "保留源文件") + "）...", "warn");
      window.fetchJson115("/api115/lixian/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cookie: resolveCk(), flag: flag })
      }).then(function (res) {
        if (res && res.state !== false && res.state !== 0) {
          lixToast(label + "完成");
          window.addLog(label + "完成，正在刷新任务列表...", "success");
          loadTasks(page, true);
        } else {
          var msg = (res && (res.error_msg || res.message || res.error)) || "115 返回失败";
          lixToast(label + "失败");
          window.addLog(label + "失败：" + msg, "error");
        }
      }).catch(function (e) {
        lixToast(label + "异常");
        window.addLog(label + "异常：" + e.message, "error");
      });
    });
  }

  lixClearFailBtn.addEventListener("click", function () {
    clearTasks("清除失败记录", 2, 2, false);
  });
  lixClearDoneBtn.addEventListener("click", function () {
    clearTasks("清除已完成记录", 0, 4, true);
  });
  lixClearAllBtn.addEventListener("click", function () {
    clearTasks("清除全部记录", 1, 5, true);
  });

  lixRefreshBtn.addEventListener("click", function () { loadTasks(page); });
  lixPrevBtn.addEventListener("click", function () {
    if (page > 1) loadTasks(page - 1);
    else window.addLog("已经是第 1 页", "info");
  });
  lixNextBtn.addEventListener("click", function () { loadTasks(page + 1); });

  lixRefreshCk();
})();
