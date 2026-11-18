/* ============ CK 管理 + 登录设备管理 + 标签页 ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var ckList = $("ckList");
  var devSrc = $("devSrc"), devCk = $("devCk"),
      devQueryBtn = $("devQueryBtn"), devStat = $("devStat"), devList = $("devList");
  var list = [];

  // 客户端类型中文名映射（与 appSel 选项一致）
  var APP_NAMES = {};
  (function () {
    var opts = $("appSel").querySelectorAll("option");
    for (var i = 0; i < opts.length; i++) APP_NAMES[opts[i].value] = opts[i].text;
  })();
  // 填充手动添加的类型下拉（克隆 appSel 的 options）
  (function () {
    var src = $("appSel"), dst = $("ckAddApp");
    dst.innerHTML = src.innerHTML;
    dst.value = src.value;
  })();

  // CK 列表只以 AES-GCM 密文落盘（ckVault），明文仅存内存
  function load() {
    return window.ckVault.loadList().then(function (arr) {
      list = arr;
      if (!Array.isArray(list)) list = [];
    });
  }
  function save() {
    if (!window.ckVault.isUnlocked()) {
      window.addLog("已锁定，CK 变更未保存", "warn");
      return;
    }
    window.ckVault.saveList(list).catch(function (e) {
      window.addLog("CK 加密保存失败：" + e.message, "error");
    });
  }
  function fmtTime(t) {
    var d = new Date(t);
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
      " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  function render() {
    ckList.innerHTML = "";
    if (!list.length) {
      ckList.innerHTML = '<div class="empty-tip">暂无 CK，扫码获取或手动添加</div>';
    }
    list.forEach(function (item, idx) {
      var div = document.createElement("div");
      div.className = "ck-item";

      var top = document.createElement("div");
      top.className = "ck-top";
      var dot = document.createElement("span");
      dot.className = "ck-dot" + (item.status === "valid" ? " ok" : item.status === "invalid" ? " bad" : "");
      var name = document.createElement("span");
      name.className = "ck-name";
      name.textContent = item.name || "（未备注）";
      top.appendChild(dot);
      top.appendChild(name);
      div.appendChild(top);

      var meta = document.createElement("div");
      meta.className = "ck-meta";
      meta.textContent = (APP_NAMES[item.app] || item.app || "未知类型") + "（" + (item.app || "-") + "）· 获取/添加：" + fmtTime(item.time) +
        (item.checkTime ? " · 最近检测：" + fmtTime(item.checkTime) : "");
      div.appendChild(meta);

      var prev = document.createElement("div");
      prev.className = "ck-preview";
      prev.textContent = String(item.cookie || "").slice(0, 30) + "…";
      div.appendChild(prev);

      var btns = document.createElement("div");
      btns.className = "ck-btns";
      function mkBtn(text, cls, fn) {
        var b = document.createElement("button");
        b.textContent = text;
        if (cls) b.className = cls;
        b.addEventListener("click", fn);
        btns.appendChild(b);
      }
      mkBtn("复制", "", function () { window.copyText115(item.cookie, "CK 已复制到剪贴板"); });
      mkBtn("检测", "", function () { checkOne(idx); });
      mkBtn("查设备", "", function () { useForDevices(idx); });
      mkBtn("备注", "", function () { editName(idx); });
      mkBtn("删除", "danger", function () {
        if (confirm("确定删除这条 CK（" + (item.name || "未备注") + "）？")) {
          list.splice(idx, 1); save(); render();
          window.addLog("已删除一条 CK", "info");
        }
      });
      div.appendChild(btns);
      ckList.appendChild(div);
    });
    // 列表变化后同步刷新设备管理 / 磁力离线的来源下拉
    devRefreshSources();
    if (window.lixRefreshCk) window.lixRefreshCk();
    if (window.dupRefreshCk) window.dupRefreshCk();
  }

  var lastCheckAt = {}; // 手动「检测」防抖（批量检测自带 1.5s 间隔，不在此限）
  function checkOne(idx, silent) {
    var item = list[idx];
    if (!item) return Promise.resolve();
    if (!silent) {
      var now = Date.now();
      if (now - (lastCheckAt[idx] || 0) < 3000) {
        window.addLog("操作太频繁，请等几秒再检测", "warn");
        return Promise.resolve();
      }
      lastCheckAt[idx] = now;
    }
    // 直连模式下无法携带 cookie 调检测接口，降级为提示
    if (window.getMode && window.getMode() === "direct") {
      if (!silent) {
        window.addLog("直连模式无法检测有效性，请用 proxy115.py 代理模式打开本页面", "warn");
        // 单击检测的调用方未 catch，resolve 掉避免 unhandled rejection
        return Promise.resolve();
      }
      // 批量检测（silent）保留 reject，让调用方计入"检测失败"
      return Promise.reject(new Error("direct mode"));
    }
    // CK 检测改为 POST JSON，cookie 不再出现在 URL 中
    return window.fetchJson115("/api115/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: item.cookie })
    })
      .then(function (res) {
        if (res.state !== 1) throw new Error(res.message || "检测失败");
        item.status = res.valid ? "valid" : "invalid";
        item.checkTime = Date.now();
        // 检测成功且备注为空时自动填入用户名
        if (res.valid && res.name && !item.name) {
          item.name = res.name;
          window.addLog("已自动填入备注：" + res.name, "info");
        }
        save(); render();
        if (!silent) {
          window.addLog("检测完成：" + (item.name || item.app) + " → " +
            (res.valid ? "有效" + (res.name ? "（" + res.name + "）" : "") : "已失效"),
            res.valid ? "success" : "error");
        }
      })
      .catch(function (e) {
        if (!silent) window.addLog("检测需代理模式或网络异常：" + e.message, "warn");
        else throw e;
      });
  }

  function editName(idx) {
    var item = list[idx];
    var v = prompt("编辑备注名：", item.name || "");
    if (v === null) return;
    item.name = v.trim();
    save(); render();
    window.addLog("备注已更新", "info");
  }

  // 「查设备」：把该条 CK 设为设备管理的选中来源，滚动过去并自动查询
  function useForDevices(idx) {
    var item = list[idx];
    if (!item) return;
    devSrc.value = "ck:" + idx;
    onDevSrcChange();
    window.addLog("已选择 CK「" + (item.name || APP_NAMES[item.app] || item.app || ("#" + (idx + 1))) + "」作为设备查询来源", "info");
    $("devCard").scrollIntoView({ behavior: "smooth", block: "start" });
    queryDevices();
  }

  // 供扫码成功后自动入库调用
  // 同一设备类型重新扫码时，115 会把旧会话踢下线（页面顶部已有提示），
  // 旧 cookie 随之失效，所以这里复用未命名的同类型旧记录，而不是无限堆积重复项；
  // 已手动备注过名字的记录视为用户想保留的独立账号，不会被覆盖。
  window.ckManagerAdd = function (data) {
    var app = data.app || "";
    var reuse = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].app === app && !list[i].name) { reuse = list.splice(i, 1)[0]; break; }
    }
    if (reuse) {
      reuse.cookie = data.cookie || "";
      reuse.time = Date.now();
      reuse.status = "unknown";
      reuse.checkTime = 0;
      list.unshift(reuse); // 更新后置顶，和新增记录的排序保持一致
    } else {
      list.unshift({
        name: "",
        app: app,
        cookie: data.cookie || "",
        time: Date.now(),
        status: "unknown",
        checkTime: 0
      });
    }
    save(); render();
  };

  $("ckAddBtn").addEventListener("click", function () {
    var cookie = $("ckAddCookie").value.trim();
    if (!cookie) { window.addLog("手动添加失败：cookie 不能为空", "warn"); return; }
    var app = $("ckAddApp").value;
    list.unshift({
      name: $("ckAddName").value.trim(),
      app: app,
      cookie: cookie,
      time: Date.now(),
      status: "unknown",
      checkTime: 0
    });
    save(); render();
    $("ckAddName").value = "";
    $("ckAddCookie").value = "";
    window.addLog("已手动添加 CK（" + (APP_NAMES[app] || app) + "）", "success");
  });

  $("ckCheckAllBtn").addEventListener("click", function () {
    if (!list.length) { window.addLog("CK 列表为空", "warn"); return; }
    window.addLog("开始批量检测 " + list.length + " 条 CK...", "info");
    var ok = 0, bad = 0, fail = 0;
    var CHECK_GAP = 1500; // 每条之间停顿，避免短时间密集请求触发 115 风控
    list.reduce(function (p, _, idx) {
      return p.then(function () {
        return checkOne(idx, true).then(function () {
          if (list[idx].status === "valid") ok++; else bad++;
        }).catch(function () { fail++; });
      }).then(function () {
        // 最后一条之后也要停顿无妨，统一间隔
        return new Promise(function (res) { setTimeout(res, CHECK_GAP); });
      });
    }, Promise.resolve()).then(function () {
      save(); render();
      window.addLog("批量检测完成：有效 " + ok + "，失效 " + bad + "，检测失败 " + fail, fail ? "warn" : "success");
    });
  });

  $("ckExportBtn").addEventListener("click", function () {
    if (!list.length) { window.addLog("CK 列表为空，无可导出", "warn"); return; }
    var blob = new Blob([JSON.stringify(list, null, 2)], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "115ck_backup_" + Date.now() + ".json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.addLog("已导出 " + list.length + " 条 CK（JSON）", "success");
  });

  $("ckImportBtn").addEventListener("click", function () { $("ckImportFile").click(); });
  $("ckImportFile").addEventListener("change", function () {
    var f = this.files && this.files[0];
    this.value = "";
    if (!f) return;
    var reader = new FileReader();
    reader.onload = function () {
      try {
        var arr = JSON.parse(reader.result);
        if (!Array.isArray(arr)) throw new Error("JSON 需为数组");
        var n = 0;
        arr.forEach(function (it) {
          if (it && it.cookie) {
            // 字段容错：缺啥补啥，status 只认 valid/invalid
            list.push({
              name: String(it.name || ""),
              app: String(it.app || ""),
              cookie: String(it.cookie),
              time: it.time || Date.now(),
              status: it.status === "valid" || it.status === "invalid" ? it.status : "unknown",
              checkTime: it.checkTime || 0
            });
            n++;
          }
        });
        save(); render();
        window.addLog("导入完成，新增 " + n + " 条 CK", "success");
      } catch (e) {
        window.addLog("导入失败：" + e.message, "error");
      }
    };
    reader.readAsText(f);
  });

  $("ckClearBtn").addEventListener("click", function () {
    if (!list.length) { window.addLog("CK 列表为空", "warn"); return; }
    if (!confirm("确定清空全部 " + list.length + " 条 CK？此操作不可恢复！")) return;
    if (!confirm("再次确认：将同时删除本机的加密 CK 数据，删除后无法找回。确定继续？")) return;
    list = [];
    window.ckVault.clearSecureData(); // 同时清除加密存储与旧版明文残留
    save(); render();
    window.addLog("已清空全部 CK（含本地加密数据）", "warn");
  });

  $("ckLockBtn").addEventListener("click", function () {
    window.ckVault.lock();
  });

  // 锁定后清空内存中的 CK 明文并刷新界面为空列表
  window.ckManagerLocked = function () {
    list = [];
    render();
    devRefreshSources();
    if (window.lixRefreshCk) window.lixRefreshCk();
    if (window.dupRefreshCk) window.dupRefreshCk();
    if (window.tmdbRefreshCk) window.tmdbRefreshCk();
  };

  /* ---------- 登录设备管理 ---------- */
  // ssoent 设备标识码 → 客户端名称（与 p115client 的 APP_TO_SSOENT 一致）
  var SSOENT_NAMES = {
    A1: "网页版Web", D1: "115生活(iOS)", D3: "115网盘(iOS)",
    F1: "115生活(Android)", F3: "115网盘(Android)",
    M1: "115管理(QAndroid)", N1: "115管理(QiOS)",
    H1: "115生活(iPad)", H3: "115网盘(iPad)", O1: "115管理(iPad)",
    I1: "115网盘(安卓电视端)",
    P1: "115生活(Windows)", P2: "115生活(macOS)", P3: "115生活(Linux)",
    R1: "微信小程序", R2: "支付宝小程序", S1: "115(鸿蒙Harmony)",
    A2: "未知", A3: "未知", A4: "未知", B1: "未知", D2: "未知", F2: "未知", H2: "未知"
  };
  var devLastCk = "";

  function ssoentName(code) {
    code = (code === undefined || code === null) ? "" : String(code).trim().toUpperCase();
    if (SSOENT_NAMES[code]) return SSOENT_NAMES[code];
    return "未知(" + (code || "?") + ")";
  }

  // 字段容错：按候选字段名依次取值
  function pickField(obj, keys) {
    for (var i = 0; i < keys.length; i++) {
      var v = obj[keys[i]];
      if (v !== undefined && v !== null && v !== "") return v;
    }
    return "";
  }

  // 时间戳（秒/毫秒）或日期字符串 → 本地 YYYY-MM-DD HH:mm
  function fmtDevTime(v) {
    if (v === undefined || v === null || v === "") return "";
    var d;
    if (typeof v === "number" || /^\d{9,}$/.test(String(v))) {
      var n = Number(v);
      d = new Date(n > 1e12 ? n : n * 1000);
    } else {
      d = new Date(String(v).replace(/-/g, "/"));
    }
    if (!d || isNaN(d.getTime())) return String(v);
    var pad = function (x) { return (x < 10 ? "0" : "") + x; };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
           " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  // CK 来源下拉：本次扫码 cookie → 已存 CK 列表 → 手动粘贴
  function addSrcOpt(value, label) {
    var o = document.createElement("option");
    o.value = value;
    o.textContent = label;
    devSrc.appendChild(o);
  }
  function devRefreshSources() {
    var prev = devSrc.value;
    devSrc.innerHTML = "";
    var cur = window.getCurrentCookie ? window.getCurrentCookie() : "";
    if (cur) addSrcOpt("current", "本次扫码获取的 cookie");
    for (var i = 0; i < list.length; i++) {
      var it = list[i] || {};
      var label = it.name || ((APP_NAMES[it.app] || it.app || "未知类型") + " #" + (i + 1));
      addSrcOpt("ck:" + i, label);
    }
    addSrcOpt("manual", "手动粘贴 cookie…");
    // 尽量保留之前的选择
    var found = false;
    for (var j = 0; j < devSrc.options.length; j++) {
      if (devSrc.options[j].value === prev) { found = true; break; }
    }
    devSrc.value = found ? prev : devSrc.options[0].value;
    onDevSrcChange();
  }
  window.devRefreshSources = devRefreshSources;
  // 扫码成功后把来源切到「本次扫码获取的 cookie」
  window.devSelectCurrent = function () {
    if (devSrc.options.length && devSrc.options[0].value === "current") {
      devSrc.value = "current";
      onDevSrcChange();
    }
  };

  function onDevSrcChange() {
    devCk.style.display = (devSrc.value === "manual") ? "block" : "none";
  }
  devSrc.addEventListener("change", onDevSrcChange);

  function resolveDevCk() {
    var v = devSrc.value;
    if (v === "current") return window.getCurrentCookie ? window.getCurrentCookie() : "";
    if (v === "manual") return devCk.value.trim();
    if (v.indexOf("ck:") === 0) {
      var it = list[Number(v.slice(3))];
      return it ? (it.cookie || "") : "";
    }
    return "";
  }

  function isCurrentDev(item) {
    var v = item && item.is_current;
    return v === true || v === 1 || v === "1" || v === "true";
  }

  function doQueryDevices(ck) {
    devQueryBtn.disabled = true;
    return window.fetchJson115("/api115/devices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: ck })
    }).then(function (res) {
      devQueryBtn.disabled = false;
      if (!res || !res.state) {
        devStat.style.display = "none";
        devList.innerHTML = "";
        window.addLog("查询设备失败：" + ((res && (res.message || res.error)) || "115 返回失败"), "error");
        return;
      }
      var list2 = (res.data && res.data.list) || [];
      if (!Array.isArray(list2)) list2 = [];
      window.addLog("查询成功，共 " + list2.length + " 个已登录会话", "success");
      renderDevices(list2, res);
    }).catch(function (e) {
      devQueryBtn.disabled = false;
      window.addLog("查询设备异常：" + e.message, "error");
    });
  }

  var lastDevQueryAt = 0; // 手动查询设备防抖（踢下线后的内部刷新不受此限）
  function queryDevices() {
    var now = Date.now();
    if (now - lastDevQueryAt < 3000) {
      window.addLog("操作太频繁，请等几秒再查询", "warn");
      return;
    }
    lastDevQueryAt = now;
    window.addLog("点击「查询设备」", "info");
    if (window.getMode && window.getMode() === "direct") {
      window.addLog("直连模式下浏览器跨域无法携带 cookie 查询设备，请用 proxy115.py 代理模式打开本页面", "warn");
      return;
    }
    var ck = resolveDevCk();
    if (!ck) {
      window.addLog("请先选择 CK 来源或手动粘贴 cookie", "warn");
      return;
    }
    devLastCk = ck;
    doQueryDevices(ck);
  }

  function renderDevices(devItems, rawRes) {
    try {
      var cur = 0;
      devItems.forEach(function (it) { if (isCurrentDev(it)) cur++; });
      devStat.innerHTML = "共 <b>" + devItems.length + "</b> 个已登录会话，除当前外 <b>" + (devItems.length - cur) + "</b> 个";
      devStat.style.display = "block";
      devList.innerHTML = "";
      devItems.forEach(function (item) {
        item = item || {};
        var row = document.createElement("div");
        row.className = "dev-item";
        var left = document.createElement("div");
        var nameEl = document.createElement("div");
        nameEl.className = "dev-name";
        var name = ssoentName(item.ssoent);
        nameEl.textContent = name;
        if (isCurrentDev(item)) {
          var tag = document.createElement("span");
          tag.className = "dev-tag";
          tag.textContent = "当前";
          nameEl.appendChild(tag);
        }
        var meta = document.createElement("div");
        meta.className = "dev-meta";
        var parts = [];
        var t = fmtDevTime(pickField(item, ["login_time", "loginTime", "logintime", "time", "created_at"]));
        if (t) parts.push(t);
        var ip = pickField(item, ["ip", "IP", "login_ip", "loginIp"]);
        if (ip) parts.push("IP " + ip);
        var addr = pickField(item, ["login_address", "loginAddress", "address", "area", "country"]);
        if (addr) parts.push(String(addr));
        var model = pickField(item, ["model", "device_name", "device"]);
        if (model) parts.push(String(model));
        meta.textContent = parts.join(" · ") || "（无更多设备信息）";
        left.appendChild(nameEl);
        left.appendChild(meta);
        row.appendChild(left);
        if (!isCurrentDev(item)) {
          var kick = document.createElement("button");
          kick.className = "dev-kick";
          kick.textContent = "下线";
          (function (ssoent, devName) {
            kick.addEventListener("click", function () { kickDevice(ssoent, devName); });
          })(item.ssoent, name);
          row.appendChild(kick);
        }
        devList.appendChild(row);
      });
    } catch (e) {
      window.addLog("设备列表渲染失败：" + e.message, "error");
      try {
        window.addLog("原始返回：" + JSON.stringify(rawRes).slice(0, 800), "info");
      } catch (e2) { /* ignore */ }
    }
  }

  function kickDevice(ssoent, name) {
    if (!window.confirm("确定让 " + name + " 下线吗？该客户端的 cookie 将立即失效")) {
      window.addLog("已取消下线：" + name, "info");
      return;
    }
    window.addLog("确认下线：" + name + "（ssoent=" + ssoent + "）", "warn");
    window.fetchJson115("/api115/logout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie: devLastCk, ssoent: ssoent })
    }).then(function (res) {
      if (res && res.state) {
        window.addLog(name + " 已下线", "success");
        window.addLog("正在刷新设备列表...", "info");
        doQueryDevices(devLastCk);
      } else {
        window.addLog("下线失败：" + ((res && (res.message || res.error)) || "115 返回失败"), "error");
      }
    }).catch(function (e) {
      window.addLog("下线请求异常：" + e.message, "error");
    });
  }

  devQueryBtn.addEventListener("click", queryDevices);

  // 供「磁力离线」标签页读取解锁后的内存 CK 明文（不落盘、不复制）
  window.ckGetList = function () { return list; };

  /* ---------- 标签页切换 ---------- */
  $("tabBtnScan").addEventListener("click", function () { switchTab("scan"); });
  $("tabBtnCk").addEventListener("click", function () { switchTab("ck"); });
  $("tabBtnLix").addEventListener("click", function () { switchTab("lix"); });
  $("tabBtnDup").addEventListener("click", function () { switchTab("dup"); });
  $("tabBtnTmdb").addEventListener("click", function () { switchTab("tmdb"); });
  function switchTab(which) {
    $("tabBtnScan").className = "tab-btn" + (which === "scan" ? " active" : "");
    $("tabBtnCk").className = "tab-btn" + (which === "ck" ? " active" : "");
    $("tabBtnLix").className = "tab-btn" + (which === "lix" ? " active" : "");
    $("tabBtnDup").className = "tab-btn" + (which === "dup" ? " active" : "");
    $("tabBtnTmdb").className = "tab-btn" + (which === "tmdb" ? " active" : "");
    $("tabScan").className = "tab-pane" + (which === "scan" ? " active" : "");
    $("tabCk").className = "tab-pane" + (which === "ck" ? " active" : "");
    $("tabLix").className = "tab-pane" + (which === "lix" ? " active" : "");
    $("tabDup").className = "tab-pane" + (which === "dup" ? " active" : "");
    $("tabTmdb").className = "tab-pane" + (which === "tmdb" ? " active" : "");
    if (which === "ck") { render(); }
    if (which === "lix" && window.lixTabShown) window.lixTabShown();
    if (which === "dup" && window.dupTabShown) window.dupTabShown();
    if (which === "tmdb" && window.tmdbTabShown) window.tmdbTabShown();
  }
  try {
    var openParams = new URLSearchParams(window.location.search);
    if (openParams.get("tab") === "tmdb") {
      switchTab("tmdb");
      if (openParams.get("view") === "notifications") {
        setTimeout(function () {
          var target = document.getElementById("tmdbNotifyStatus");
          var panel = target && target.closest("details");
          if (panel) panel.open = true;
          if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 300);
      }
    }
  } catch (e) {}

  // 解锁后由 ckVault 回调：解密加载 CK 列表并渲染
  window.ckManagerInit = function () {
    load().then(function () {
      render();
      devRefreshSources();
      if (window.lixRefreshCk) window.lixRefreshCk();
      if (window.dupRefreshCk) window.dupRefreshCk();
      if (window.tmdbRefreshCk) window.tmdbRefreshCk();
    }).catch(function (e) {
      window.addLog("CK 列表解密失败：" + e.message, "error");
    });
  };
})();
