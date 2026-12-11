/* ============ 扫码获取 Cookie ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var qrImg = $("qrImg"), qrMask = $("qrMask"), qrHint = $("qrHint"),
      statusDot = $("statusDot"), cookieBox = $("cookieBox"),
      genBtn = $("genBtn"), copyBtn = $("copyBtn"),
      appSel = $("appSel"), toast = $("toast"), modeInfo = $("modeInfo"),
      logBox = $("logBox"), logClearBtn = $("logClearBtn"),
      ckSavedHint = $("ckSavedHint");
  var backendState = $("backendState"), backendStateText = $("backendStateText"),
      backendActions = $("backendActions"), startBackendBtn = $("startBackendBtn"),
      stopBackendBtn = $("stopBackendBtn"), backendHelp = $("backendHelp");

  // 状态日志
  window.addLog = function (msg, level) {
    level = level || "info";
    var now = new Date();
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    var ts = pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds());
    var line = document.createElement("div");
    line.className = "log-line";
    var timeSpan = document.createElement("span");
    timeSpan.className = "log-time";
    timeSpan.textContent = "[" + ts + "] ";
    var msgSpan = document.createElement("span");
    msgSpan.className = "log-" + level;
    msgSpan.textContent = msg;
    line.appendChild(timeSpan);
    line.appendChild(msgSpan);
    logBox.appendChild(line);
    logBox.scrollTop = logBox.scrollHeight;
  };

  logClearBtn.addEventListener("click", function () {
    logBox.innerHTML = "";
    window.addLog("日志已清空", "info");
  });

  // 两种通道：直连 115（需要接口允许跨域）或本地代理 /api115/
  var MODE = null; // "direct" | "proxy"
  var token = null;
  var sessionToken = ""; // 本地代理会话令牌，仅存内存，不落盘
  var nativeSessionProof = window.__ck115NativeSession || "";
  delete window.__ck115NativeSession;
  var backendVersion = 0;
  var backendCapabilities = {};
  var backendStatus = "checking";
  var backendStopping = false;
  var backendCheckSerial = 0;
  var backendProbe = null;
  var proxyPaused = false;
  var proxyRequestEpoch = 0;
  var pendingProxyRequests = [];
  var scanRevision = 0;
  var pollInFlightRevision = -1;
  var pollTimer = null;
  var expireTimer = null;
  var currentCookie = "";
  var POLL_INTERVAL = 4000; // 轮询间隔加大，降低请求频率防风控
  var pollFail = 0;         // 连续失败计数，用于指数退避
  var lastGenAt = 0;        // 「生成/重新生成」防抖时间戳
  var MAX_WAIT = 300000;
  var lastLoggedStatus = null; // 轮询状态去重：仅状态变化时写日志
  var lastBackendUp = null;

  // 暴露给「CK 与设备」脚本使用
  window.getMode = function () { return proxyPaused && MODE === "proxy" ? "paused" : MODE; };
  window.getCurrentCookie = function () { return currentCookie; };

  function setHint(text, color) {
    qrHint.childNodes[1].nodeValue = text;
    statusDot.style.background = color || "#7d8590";
  }

  /* 115 接口返回的 JSON 里，cid/fid 是不带引号的 18~19 位整数，超出 Number
     安全整数（2^53≈9.0e15）：浏览器 JSON.parse 会把所有数字转成 Number，
     大整数被静默舍入（249163533602609229 → 249163533602609200），下游再
     String() 也拿不回原值；失真 cid 会让 115 静默回退根目录列表。因此先
     取原始文本，把「字符串字面量之外」的 ≥16 位整数包上引号再解析，大整数
     全程以字符串形式全精度存活。
     边界说明：
     - 交替匹配先整体吃掉字符串字面量（含 \" \\ 转义），字符串内容绝不改动，
       已带引号的 "249163533602609229" 与字符串里的数字都不会被二次加引号；
     - 只匹配 JSON 结构位置上的「整数」：整数前必须用捕获组 ([:\[,\s]) 匹配到
       : [ , 或空白（不用 lookbehind，兼容老版 Safari），整数后紧跟 , ] } 或
       空白（前向断言）；
     - v9 旧写法只查后向断言 (?![\d.eE])，会误伤小数：115 响应里有长小数
       （percentDone: 100.0000000000000000 这类），小数点后 ≥16 位的数字串
       也被包上引号，产生 100."0000..." 非法 JSON（真机目录加载失败）。
       现在小数点后的数字串前面是 .，不满足前缀捕获组，绝不被动到；
       浮点/科学计数法数字的整数部分后面紧跟 . 或 e/E，不满足后向断言，
       同样不会被切坏；
     - <16 位的数字（size、时间戳、count 等，远低于 2^53）保持 number 不变；
     - 嵌套对象/数组无需特殊处理：正则只关心字符串内外，与结构深度无关。 */
  function quoteBigInts115(text) {
    return text.replace(
      /"(?:[^"\\]|\\.)*"|([:\[,\s])(-?\d{16,})(?=[,\]}\s])/g,
      function (m, prefix, num) {
        return m.charAt(0) === '"' ? m : prefix + '"' + num + '"';
      });
  }
  window.quoteBigInts115 = quoteBigInts115;

  function stoppedError() {
    var error = new Error("后端关闭中，请求已取消");
    error.name = "AbortError";
    return error;
  }

  /* 业务请求总时限（含读取正文）。后端一卡，请求不再永远挂着、按钮不再永远禁用。
     长任务本身已改为"后台任务 + 状态轮询"，所以这里的上限只需覆盖单次请求：
     - 长轮询类（扫码状态）60 秒；
     - 识别/整理/去重/分享这类单次可能较慢的请求 5 分钟；
     - 其余 45 秒。
     调用方可通过 opts.timeoutMs 显式指定（0 表示不限时）。 */
  function proxyTimeoutFor(url) {
    var path = String(url || "").split("?")[0];
    if (path === "/api115/status") return 60000;
    // 状态轮询和取消必须快速失败：它们本身不干活，卡住只说明后端失联。
    if (/\/(status|cancel)$/.test(path)) return 20000;
    // 媒体库刷新后端内部最多重试约 5 分钟，前端要略长于它，否则会提前报超时。
    if (path === "/api115/media_hook/refresh") return 330000;
    if (path === "/api115/ai/test") return 240000;
    if (/^\/api115\/(tmdb\/(preview|rename|organize|search|undo)|dup\/|share\/|failures\/retry|lixian\/(add|clear))/.test(path)) return 300000;
    return 45000;
  }

  function proxyFetch(url, opts, readResponse) {
    var local = url.indexOf("/api115/") === 0;
    if (local && proxyPaused) return Promise.reject(stoppedError());
    var controller = local ? new AbortController() : null;
    var epoch = proxyRequestEpoch;
    opts = Object.assign({}, opts || {});
    var timeoutMs = opts.timeoutMs != null ? Number(opts.timeoutMs) : (local ? proxyTimeoutFor(url) : 0);
    delete opts.timeoutMs;
    if (controller) controller.__long = timeoutMs >= 120000;
    var timedOut = false, timer = null;
    if (controller) {
      opts.signal = controller.signal;
      pendingProxyRequests.push(controller);
      if (timeoutMs > 0) {
        timer = window.setTimeout(function () {
          timedOut = true;
          controller.abort();
        }, timeoutMs);
      }
    }
    function cleanup() {
      if (timer) window.clearTimeout(timer);
      var index = pendingProxyRequests.indexOf(controller);
      if (index !== -1) pendingProxyRequests.splice(index, 1);
    }
    function asTimeout(error) {
      if (!timedOut) return error;
      var e = new Error("请求超时（" + Math.round(timeoutMs / 1000) + " 秒无响应），后端可能繁忙或已卡住");
      e.code = "TIMEOUT";
      return e;
    }
    var work = fetch(url, opts).then(readResponse).then(function (value) {
      cleanup();
      if (local && epoch !== proxyRequestEpoch) throw stoppedError();
      return value;
    }, function (error) {
      cleanup();
      throw asTimeout(error);
    });
    if (!(controller && timeoutMs > 0)) return work;
    // 不依赖浏览器是否真的让 fetch 响应 abort：到点直接 reject，界面一定能恢复。
    return new Promise(function (resolve, reject) {
      var guard = window.setTimeout(function () {
        timedOut = true;
        cleanup();
        reject(asTimeout(new Error("aborted")));
      }, timeoutMs + 500);
      work.then(function (v) { window.clearTimeout(guard); resolve(v); },
                function (e) { window.clearTimeout(guard); reject(e); });
    });
  }

  // 控制请求有独立截止时间，包含接收正文的时间；不排在业务长轮询之后。
  function controlJson(url, opts, timeoutMs, controller) {
    controller = controller || new AbortController();
    opts = Object.assign({}, opts || {}, { signal: controller.signal, cache: "no-store" });
    return new Promise(function (resolve, reject) {
      var finished = false;
      var timer = window.setTimeout(function () {
        var error = new Error("后端未在规定时间内响应");
        error.code = "TIMEOUT";
        finish(error);
        controller.abort();
      }, timeoutMs);
      function finish(error, value) {
        if (finished) return;
        finished = true;
        window.clearTimeout(timer);
        if (error) reject(error); else resolve(value);
      }
      fetch(url, opts).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      }).then(function (value) { finish(null, value); }, function (error) { finish(error); });
    });
  }

  /* 后端每次重启都会重新生成 SESSION_TOKEN，而页面缓存的旧令牌只存内存、
     不会自动更新；持旧令牌请求会被后端门禁拒绝（HTTP 401）。
     这里统一兜底：遇到 401 时清空缓存令牌、重新握手一次，成功后由调用方
     重发原请求；只自动处理一次，仍失败则抛出原始错误，绝不死循环。
     /api115/session 是颁发令牌的入口本身，不参与重认证；
     后端关闭流程（backendStopping）中也不再尝试重握手。 */
  function reauthAndRetry(url, error, retryFn) {
    if (!error || error.message !== "HTTP 401" ||
        url.indexOf("/api115/") !== 0 || url.indexOf("/api115/session") === 0 ||
        backendStopping) {
      return Promise.reject(error);
    }
    sessionToken = "";
    // detectMode 内部有 backendProbe 去重：并发 401 共享同一次握手。
    return detectMode(true).then(function () {
      if (MODE === "proxy" && sessionToken) {
        window.addLog("会话令牌已过期，已自动重新握手并重试", "warn");
        return retryFn();
      }
      throw error;
    }, function () { throw error; });
  }

  function fetchJson(url, opts, reauthed) {
    opts = opts || {};
    // 代理模式的 API 请求统一携带会话令牌（/api115/session 除外）
    if (url.indexOf("/api115/") === 0 && sessionToken &&
        url.indexOf("/api115/session") !== 0) {
      var h = {};
      if (opts.headers) { for (var k in opts.headers) h[k] = opts.headers[k]; }
      h["Authorization"] = "Bearer " + sessionToken;
      opts.headers = h;
    }
    return proxyFetch(url, opts, function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      // 先拿原始文本做大整数保护，再 JSON.parse（r.json() 会直接丢精度）
      return r.text().then(function (text) {
        return JSON.parse(quoteBigInts115(text));
      });
    }).catch(function (error) {
      if (reauthed) throw error;
      return reauthAndRetry(url, error, function () {
        return fetchJson(url, opts, true);
      });
    });
  }
  window.fetchJson115 = fetchJson;
  // 是否有"非轮询类"业务请求在途。Pyto 下后端串行处理：长请求（整理、识别、去重）
  // 占着后端时，状态轮询必然排队超时——这不代表后端失联，不能据此报警。
  window.hasLongProxyRequest = function () {
    return pendingProxyRequests.some(function (c) { return c && c.__long; });
  };

  function apiToken() {
    if (MODE === "proxy") return fetchJson("/api115/token");
    return fetchJson("https://qrcodeapi.115.com/api/1.0/web/1.0/token/");
  }
  function apiStatus(t) {
    var q = "uid=" + t.uid + "&time=" + t.time + "&sign=" + t.sign;
    if (MODE === "proxy") return fetchJson("/api115/status?" + q);
    return fetchJson("https://qrcodeapi.115.com/get/status/?" + q);
  }
  function apiResult(app, uid) {
    if (MODE === "proxy") {
      return fetchJson("/api115/result", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ app: app, account: uid })
      });
    }
    return fetchJson("https://passportapi.115.com/app/1.0/" + app + "/1.0/login/qrcode/", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "app=" + app + "&account=" + uid
    });
  }
  function qrImageUrl(uid) {
    if (MODE === "proxy") return "/api115/qr?uid=" + uid;
    return "https://qrcodeapi.115.com/api/1.0/mac/1.0/qrcode?uid=" + uid;
  }

  // 二维码图片：代理模式下 /api115/qr 需要会话令牌，<img> 无法带 Authorization 头，
  // 因此用 fetch 拉取后转 blob URL；直连模式仍直接设置 src
  function loadQrImage(uid, reauthed) {
    var url = qrImageUrl(uid);
    if (MODE !== "proxy") {
      qrImg.src = url;
      qrImg.style.display = "block";
      return;
    }
    var revision = scanRevision;
    proxyFetch(url, { headers: { "Authorization": "Bearer " + sessionToken } }, function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.blob();
      })
      .then(function (b) {
        if (revision !== scanRevision) return;
        qrImg.src = URL.createObjectURL(b);
        qrImg.style.display = "block";
      })
      .catch(function (e) {
        if (revision !== scanRevision) return;
        if (reauthed) {
          window.addLog("二维码图片加载失败：" + e.message, "error");
          return;
        }
        // <img> 无法带 Authorization 头，这里同样走 401 自动重认证再重试一次
        reauthAndRetry(url, e, function () { loadQrImage(uid, true); })
          .catch(function (err) {
            if (revision !== scanRevision) return;
            window.addLog("二维码图片加载失败：" + err.message, "error");
          });
      });
  }

  function showBackendState(status, message) {
    backendStatus = status;
    var up = status === "online";
    backendState.className = "backend-state " + status;
    backendStateText.textContent = message || (up
      ? (backendVersion >= 21 && backendCapabilities.immediate_shutdown
          ? "后端已开启 · v" + backendVersion + " · 支持快速关闭"
          : "后端已开启 · 请更新后端至 v21")
      : "后端未连接 · 未开启或已被系统暂停");
    backendActions.style.display = "block";
    startBackendBtn.style.display = (status === "offline" || status === "stopped") ? "inline-block" : "none";
    stopBackendBtn.style.display = (up || status === "stopping" || status === "unknown") ? "inline-block" : "none";
    stopBackendBtn.disabled = status === "stopping";
    stopBackendBtn.textContent = status === "stopping" ? "正在关闭…" : (status === "unknown" ? "重试关闭" : "关闭后端");
    backendHelp.style.display = up && backendVersion >= 21 && backendCapabilities.immediate_shutdown ? "none" : "block";
    if (status === "unknown") backendHelp.open = true;
  }

  function requestBackendStart() {
    if (backendStopping) return;
    // 仅打开固定名称的快捷指令；不接受网页、URL 参数或输入框传入的命令。
    // 这样网页无法借此执行任意本机代码。
    var shortcutUrl = "shortcuts://run-shortcut?name=" + encodeURIComponent("启动115CK后端");
    startBackendBtn.disabled = true;
    startBackendBtn.textContent = "正在打开快捷指令…";
    window.addLog("已请求快捷指令启动本地后端", "info");
    window.location.href = shortcutUrl;

    // 从快捷指令返回页面后，连续检测一小段时间；成功后状态会自动变绿。
    var tries = 0;
    function retry() {
      detectMode(true).then(function () {
        if (MODE === "proxy" || tries >= 10) {
          startBackendBtn.disabled = false;
          startBackendBtn.textContent = "启动后端";
          return;
        }
        tries++;
        window.setTimeout(retry, 1500);
      });
    }
    window.setTimeout(retry, 1500);
  }

  function requestBackendStop() {
    if (backendStopping) return;
    if (!window.confirm("确定关闭本机 115CK 后端？\n\n将取消扫码和本页代理请求。已经提交给 115 的操作无法撤回，已保存的 CK 不受影响。")) return;
    backendStopping = true;
    proxyPaused = true;
    backendCheckSerial++;
    if (backendProbe) { backendProbe.controller.abort(); backendProbe = null; }
    stopPolling();
    token = null; // 防止切回前台或旧长轮询回调再次启动扫码。
    proxyRequestEpoch++;
    pendingProxyRequests.splice(0).forEach(function (controller) { controller.abort(); });
    genBtn.disabled = false;
    qrImg.style.display = "none";
    setHint("扫码已停止，正在关闭本地后端", "#d29922");
    showBackendState("stopping", "正在关闭后端…");
    window.addLog("已取消本页代理请求，正在请求关闭后端", "info");

    function unconfirmed(message) {
      backendStopping = false;
      showBackendState("unknown", message);
      modeInfo.textContent = "通道已暂停 · 后端关闭结果未确认";
      window.addLog(message + "；请切回 Pyto 检查，或点击重试关闭", "warn");
      setHint("扫码已停止；后端关闭结果未确认", "#d29922");
    }
    // 不通过普通 API 队列；使用刚才保留的令牌发送独立控制请求。
    controlJson("/api115/shutdown", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Authorization": "Bearer " + sessionToken },
      body: "{}"
    }, 1800).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "关闭请求被拒绝");
      if (res.stopped !== true || !(Number(res.version) >= 21)) {
        unconfirmed("旧后端已接收请求 · 请更新后端至 v21");
        return;
      }
      backendStopping = false;
      MODE = "direct";
      sessionToken = "";
      lastBackendUp = false;
      showBackendState("stopped", "后端已关闭 · 端口已释放");
      modeInfo.textContent = "通道：直连 115 · 本地后端已关闭";
      setHint("本地后端已关闭，扫码已停止", "#7d8590");
      window.addLog("后端确认监听端口已关闭", "success");
    }).catch(function (e) {
      unconfirmed(e.code === "TIMEOUT"
        ? "关闭未确认 · 后端响应超时，请检查 Pyto"
        : "关闭未确认 · " + e.message);
    });
  }

  function detectMode(silent) {
    if (backendStopping) return Promise.resolve();
    if (backendProbe) return backendProbe.promise;
    var checkId = ++backendCheckSerial;
    var controller = new AbortController();
    // 原生壳额外证明此页面属于当前启动的 App。
    var headers = nativeSessionProof ? { "X-115CK-Native-Session": nativeSessionProof } : {};
    var promise = controlJson("/api115/session?_=" + Date.now(), { headers: headers }, 1200, controller).then(function (res) {
      if (!res || !res.token) throw new Error("no token");
      if (checkId !== backendCheckSerial || backendStopping) return;
      sessionToken = res.token;
      backendVersion = Number(res.version || 0);
      backendCapabilities = res.capabilities || {};
      MODE = "proxy";
      proxyPaused = false;
      showBackendState("online");
    }).catch(function () {
      if (checkId !== backendCheckSerial || backendStopping) return;
      // 暂时联系不上不等于已关闭；保留待确认状态和重试所需的令牌。
      if (backendStatus === "unknown" || backendStatus === "stopped") return;
      // Pyto(iOS) 下后端串行处理请求：整理/重命名等长任务执行期间，
      // 探测请求排队超时是必然现象，不代表后端掉线。只要还有业务请求
      // 在飞（pendingProxyRequests 非空），就证明后端活着且正忙，
      // 跳过本次离线判定，避免误报「后端未连接」并清空令牌。
      if (pendingProxyRequests.length) return;
      sessionToken = "";
      backendVersion = 0;
      backendCapabilities = {};
      MODE = "direct";
      showBackendState("offline");
    }).then(function () {
      if (checkId !== backendCheckSerial || backendStopping) return;
      backendProbe = null;
      if (backendStatus === "unknown" || backendStatus === "stopped") return;
      var up = MODE === "proxy";
      modeInfo.textContent = MODE === "proxy"
        ? "通道：本地代理（全平台可用）"
        : "通道：直连 115（如遇失败请用 proxy115.py 启动本页面）";
      if (!silent || lastBackendUp !== up) {
        window.addLog(up
          ? "后端已开启：本地代理连接正常"
          : "后端未连接：可能未开启、已暂停或网络受限，请检查 Pyto", up ? "success" : "warn");
      }
      lastBackendUp = up;
    });
    backendProbe = { controller: controller, promise: promise };
    return promise;
  }

  function formatProbeUptime(seconds) {
    seconds = Math.max(0, Number(seconds) || 0);
    var h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = Math.floor(seconds % 60);
    return (h ? h + "小时 " : "") + (m ? m + "分 " : "") + s + "秒";
  }
  function refreshHealthProbe() {
    var summary = document.getElementById("probeSummary");
    if (!summary || backendStopping) return;
    if (MODE !== "proxy" || !sessionToken) {
      summary.textContent = "未连接";
      document.getElementById("probeTask").textContent = "后端离线";
      return;
    }
    if (pendingProxyRequests.length) {
      summary.textContent = "忙碌中";
      document.getElementById("probeTask").textContent = "正在处理请求";
      return;
    }
    var started = performance.now();
    fetchJson115("/api115/probe?_=" + Date.now()).then(function (res) {
      var latency = Math.max(0, Math.round(performance.now() - started));
      summary.textContent = "正常";
      document.getElementById("probeLatency").textContent = latency + " ms";
      document.getElementById("probeUptime").textContent = formatProbeUptime(res.uptime_seconds);
      document.getElementById("probeRuntime").textContent = (res.runtime || "Python") + " · v" + (res.version || "?");
      document.getElementById("probeTask").textContent = res.auto_running ? "定时整理运行中" :
        (res.auto_enabled ? "等待定时任务" : "空闲");
      var last = res.last_error;
      document.getElementById("probeError").textContent = last
        ? "最近异常：" + new Date(Number(last.time || 0) * 1000).toLocaleString() + " · " + (last.message || last.area || "未知")
        : "最近异常：无";
    }).catch(function () {
      summary.textContent = pendingProxyRequests.length ? "忙碌中" : "暂时无响应";
      document.getElementById("probeTask").textContent = pendingProxyRequests.length ? "正在处理请求" : "等待下次探测";
    });
  }
  window.setInterval(refreshHealthProbe, 5000);
  window.setTimeout(refreshHealthProbe, 1600);

  function stopPolling() {
    scanRevision++;
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    if (expireTimer) { clearTimeout(expireTimer); expireTimer = null; }
  }

  function reset() {
    stopPolling();
    token = null;
    currentCookie = "";
    lastLoggedStatus = null;
    pollFail = 0;
    qrImg.style.display = "none";
    qrImg.removeAttribute("src");
    qrMask.classList.remove("show");
    cookieBox.textContent = "等待扫码...";
    copyBtn.disabled = true;
    genBtn.disabled = false;
    ckSavedHint.style.display = "none";
    setHint("尚未生成二维码", "#7d8590");
    // 设备管理的 CK 来源下拉里去掉「本次扫码获取的 cookie」
    if (window.devRefreshSources) window.devRefreshSources();
  }

  function generate() {
    if (backendStopping || backendStatus === "unknown") {
      window.addLog("请先确认后端关闭状态，再重新生成二维码", "warn");
      return;
    }
    // 防抖：每次生成都会向 115 发 token + 二维码两个请求，限制 5 秒一次
    var now = Date.now();
    if (now - lastGenAt < 5000) {
      window.addLog("操作太频繁，请等几秒再生成二维码", "warn");
      return;
    }
    lastGenAt = now;
    reset();
    var revision = scanRevision;
    genBtn.disabled = true;
    setHint("正在获取二维码...", "#d29922");
    var appLabel = appSel.options[appSel.selectedIndex].text;
    window.addLog("生成二维码，设备类型：" + appLabel + "（" + appSel.value + "）", "info");
    apiToken().then(function (res) {
      if (revision !== scanRevision) return;
      if (!res.data || !res.data.uid) throw new Error(res.message || "token 接口异常");
      token = { uid: res.data.uid, time: res.data.time, sign: res.data.sign };
      window.addLog("token 获取成功，uid: " + String(token.uid).slice(0, 8) + "…", "success");
      loadQrImage(token.uid);
      setHint("请打开 115 App 扫码（约 2 分钟内有效）", "#4c8dff");
      window.addLog("二维码就绪，等待扫码", "info");
      expireTimer = setTimeout(function () {
        stopPolling();
        qrMask.classList.add("show");
        setHint("二维码已过期", "#f85149");
        window.addLog("二维码已过期（超时未扫码）", "warn");
      }, MAX_WAIT);
      poll();
    }).catch(function (e) {
      if (revision !== scanRevision) return;
      setHint("获取二维码失败：" + e.message + "，请重试", "#f85149");
      window.addLog("获取二维码失败：" + e.message, "error");
      genBtn.disabled = false;
    });
  }

  function poll() {
    if (!token || backendStopping || backendStatus === "unknown") return;
    if (pollInFlightRevision === scanRevision) return;
    var revision = scanRevision;
    pollInFlightRevision = revision;
    apiStatus(token).then(function (res) {
      if (revision !== scanRevision) return;
      pollInFlightRevision = -1;
      var s = res.data && res.data.status;
      // 状态去重：仅状态值变化时写日志，避免每 2 秒刷屏
      var changed = (s !== undefined && s !== null && s !== lastLoggedStatus);
      if (changed) lastLoggedStatus = s;
      if (s === 0) {
        setHint("等待扫码...", "#4c8dff");
        if (changed) window.addLog("等待扫码...", "info");
      } else if (s === 1) {
        setHint("已扫描，请在 115 App 上确认登录", "#d29922");
        if (changed) window.addLog("已扫描，等待在 115 App 上确认登录", "warn");
      } else if (s === 2) {
        setHint("登录成功，正在获取 cookie...", "#3fb950");
        if (changed) window.addLog("扫码登录成功，开始获取 cookie", "success");
        stopPolling();
        fetchCookie();
        return;
      } else if (s === -1) {
        stopPolling();
        qrMask.classList.add("show");
        setHint("二维码已过期，请重新生成", "#f85149");
        if (changed) window.addLog("二维码已过期", "error");
        return;
      } else if (s === -2) {
        stopPolling();
        setHint("已取消登录，请重新生成", "#f85149");
        if (changed) window.addLog("已取消登录", "warn");
        return;
      } else if (s === undefined || s === null) {
        // 长轮询无变化时空响应，继续等待
      }
      pollFail = 0; // 成功一次即重置退避
      pollTimer = setTimeout(poll, POLL_INTERVAL);
    }).catch(function () {
      if (revision !== scanRevision) return;
      pollInFlightRevision = -1;
      // 失败指数退避：4s → 8s → 16s…封顶 15s，避免故障时持续打 115
      pollFail++;
      var gap = Math.min(POLL_INTERVAL * Math.pow(2, pollFail), 15000);
      pollTimer = setTimeout(poll, gap);
    });
  }

  function fetchCookie() {
    if (!token) return;
    var revision = scanRevision;
    var app = appSel.value;
    apiResult(app, token.uid).then(function (res) {
      if (revision !== scanRevision) return;
      if (!res.state || !res.data || !res.data.cookie) {
        throw new Error(res.message || res.error || "115 返回失败");
      }
      var ck = res.data.cookie;
      currentCookie = Object.keys(ck).map(function (k) { return k + "=" + ck[k]; }).join("; ");
      cookieBox.textContent = currentCookie;
      copyBtn.disabled = false;
      setHint("完成！" + app + " 的 cookie 已生成", "#3fb950");
      window.addLog("cookie 获取成功（目标 app：" + app + "）", "success");
      // 扫码成功后自动入库 CK管理，并把它加入设备管理的来源下拉
      if (window.ckManagerAdd) {
        window.ckManagerAdd({ app: app, cookie: currentCookie });
        ckSavedHint.style.display = "block";
        window.addLog("已自动保存到CK管理", "success");
      }
      if (window.devRefreshSources) {
        window.devRefreshSources();
        window.devSelectCurrent && window.devSelectCurrent();
      }
    }).catch(function (e) {
      if (revision !== scanRevision) return;
      cookieBox.textContent = "获取 cookie 失败：" + e.message + "，请重新生成二维码再试";
      setHint("获取 cookie 失败", "#f85149");
      window.addLog("获取 cookie 失败：" + e.message, "error");
    });
  }

  genBtn.addEventListener("click", generate);
  $("refreshBtn").addEventListener("click", function () {
    window.addLog("点击「重新生成」", "info");
    generate();
  });
  $("resetBtn").addEventListener("click", function () {
    window.addLog("点击「重置」", "info");
    reset();
  });

  // 复制到剪贴板（含 execCommand 兜底）
  function copyText(text, logMsg) {
    function done() {
      toast.style.opacity = 1;
      setTimeout(function () { toast.style.opacity = 0; }, 1500);
      window.addLog(logMsg, "success");
    }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallback(); done(); });
    } else { fallback(); done(); }
  }
  window.copyText115 = copyText;

  copyBtn.addEventListener("click", function () {
    if (!currentCookie) return;
    copyText(currentCookie, "cookie 已复制到剪贴板");
  });

  // 页面回到前台时恢复轮询
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && token && !currentCookie && !pollTimer) poll();
  });

  window.addLog("页面加载完成，正在检测通道...", "info");
  startBackendBtn.addEventListener("click", requestBackendStart);
  stopBackendBtn.addEventListener("click", requestBackendStop);
  detectMode();
  window.setInterval(function () { if (!document.hidden) detectMode(true); }, 5000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) detectMode(true);
  });
})();
