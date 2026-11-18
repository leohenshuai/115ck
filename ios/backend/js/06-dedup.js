/* ============ 文件去重（SHA1 + 大小分组，删除进回收站） ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var dupCkSel = $("dupCkSel"), dupScanBtn = $("dupScanBtn"),
      dupCancelBtn = $("dupCancelBtn"), dupProgress = $("dupProgress"),
      dupResultCard = $("dupResultCard"), dupSummary = $("dupSummary"),
      dupAutoBtn = $("dupAutoBtn"), dupDelSelBtn = $("dupDelSelBtn"),
      dupDelProgress = $("dupDelProgress"), dupGroups = $("dupGroups"),
      dupFailList = $("dupFailList"), dupFailMask = $("dupFailMask"),
      dupFailText = $("dupFailText"), dupFailSkipBtn = $("dupFailSkip"),
      dupFailAbortBtn = $("dupFailAbort");

  var APP_NAMES = {};
  (function () {
    var opts = $("appSel").querySelectorAll("option");
    for (var i = 0; i < opts.length; i++) APP_NAMES[opts[i].value] = opts[i].text;
  })();

  var EMPTY_SHA = "DA39A3EE5B6B4B0D3255BFEF95601890AFD80709"; // 空文件 sha1，不参与去重
  var scanning = false, cancelFlag = false, deleting = false;
  var groups = []; // [{key,name,size,files:[{fid,name,path,time}]}]

  // CK 下拉：复用 CK 管理解锁后的内存明文（ckGetList），不落盘、不记录日志
  function dupRefreshCk() {
    var prev = dupCkSel.value;
    dupCkSel.innerHTML = "";
    var list = (window.ckVault && window.ckVault.isUnlocked() && window.ckGetList)
      ? window.ckGetList() : [];
    if (!list.length) {
      var o = document.createElement("option");
      o.value = "";
      o.textContent = (window.ckVault && window.ckVault.isUnlocked())
        ? "（CK 列表为空，请先在「CK 与设备」添加）"
        : "（请先解锁主密码）";
      dupCkSel.appendChild(o);
      return;
    }
    for (var i = 0; i < list.length; i++) {
      var it = list[i] || {};
      var opt = document.createElement("option");
      opt.value = "ck:" + i;
      opt.textContent = it.name || ((APP_NAMES[it.app] || it.app || "未知类型") + " #" + (i + 1));
      dupCkSel.appendChild(opt);
    }
    for (var j = 0; j < dupCkSel.options.length; j++) {
      if (dupCkSel.options[j].value === prev) { dupCkSel.value = prev; break; }
    }
  }
  window.dupRefreshCk = dupRefreshCk;
  window.dupTabShown = function () {
    dupRefreshCk();
    if (window.getMode && window.getMode() === "direct") {
      window.addLog("文件去重需要代理模式，请用 proxy115.py 启动本页面", "warn");
    }
  };

  function resolveCk() {
    var v = dupCkSel.value;
    if (v.indexOf("ck:") !== 0) return "";
    var list = window.ckGetList ? window.ckGetList() : [];
    var it = list[Number(v.slice(3))];
    return it ? (it.cookie || "") : "";
  }

  function precheck() {
    if (!(window.ckVault && window.ckVault.isUnlocked())) {
      window.addLog("请先解锁主密码再使用文件去重", "warn");
      return false;
    }
    if (window.getMode && window.getMode() === "direct") {
      window.addLog("直连模式无法调用文件接口，请用 proxy115.py 代理模式打开本页面", "warn");
      return false;
    }
    if (!resolveCk()) {
      window.addLog("请先选择要使用的 CK", "warn");
      return false;
    }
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

  function setProgress(text) {
    dupProgress.style.display = "block";
    dupProgress.textContent = text;
  }

  /* 回包目录身份校验：115 对不存在/失效的 cid 会静默按 cid=0（根目录）
     返回列表。注意 115 回包的顶层 cid 字段是「请求值原样回显」（真机实测：
     v8 时请求 cid 与回包 cid 被浏览器 JSON.parse 舍入成同一个失真值，
     「恰好相等」使旧的 cid 比对完全失效）；而 path 链由服务端按实际落到
     的目录生成（p115client 亦以 resp["path"][-1]["cid"] 校验目录身份），
     才是可靠信号：
       - path 非空：末级 cid 必须等于请求的 cid，否则已回退到其它目录；
       - path 为空数组：只有根目录没有上级链，非根请求拿到空链即已回退根目录；
       - 无 path 字段：退化为顶层 cid 字段比较（修复后两边均为全精度字符串）。 */
  function dirIdentityMismatch(res, cid) {
    cid = String(cid);
    if (res && Array.isArray(res.path)) {
      if (res.path.length) {
        var last = res.path[res.path.length - 1] || {};
        if (last.cid !== undefined) return String(last.cid) !== cid;
      } else if (cid !== "0") {
        return true;
      }
    }
    if (res && res.cid !== undefined) return String(res.cid) !== cid;
    return false;
  }

  /* ===== dup/list 自动重试（超时/断连） =====
     重试放在前端而不是后端代理，原因：
       1. 需求要求重试过程对用户可见（进度条逐次提示）并可选择跳过/中止——
          后端单次 HTTP 请求内无法向页面反馈中间状态；
       2. 后端 ThreadingHTTPServer 多线程共享 _throttle 限速锁，退避 sleep
          若放后端需额外小心不阻塞其它请求的限速计数；放前端则每次重试都是
          一次普通请求，天然仍走 _throttle，退避 sleep 只在浏览器里；
       3. 可重试错误的判定在前端即可区分：代理把上游超时/断连包装为
          {"state":0,"message":"转发 115 失败: <异常类型>"}；而 115 业务
          错误（如登录失效 state:false）原样透传，绝不重试。 */
  var DUP_RETRY_BACKOFF =
    (window.DUP_RETRY_BACKOFF && window.DUP_RETRY_BACKOFF.length)
      ? window.DUP_RETRY_BACKOFF : [2000, 5000, 10000]; // 退避毫秒数，最多重试 3 次

  function dupIsProxyNetErr(res) {
    // 代理层网络/超时错误（可重试）：{"state":0,"message":"转发 115 失败: ..."}
    return res && res.state === 0 && typeof res.message === "string" &&
      res.message.indexOf("转发 115 失败") === 0;
  }

  function dupNetErrName(res) {
    var m = (res && res.message) || "";
    var p = "转发 115 失败: ";
    return m.indexOf(p) === 0 ? m.slice(p.length) : (m || "网络错误");
  }

  /* 带重试的 dup/list 请求；ctxPath 仅用于进度/日志文案。
     成功 resolve(res)（保证 res.state 且 data 为数组）；
     业务错误（state:false 等）抛出带 dupBiz 标记的 Error（不重试、不弹跳过）；
     重试耗尽后抛出最后一次的网络错误。 */
  function dupListWithRetry(bodyObj, ctxPath) {
    var retried = 0;
    var label = ctxPath || "/";
    function fail(errMsg) {
      if (retried >= DUP_RETRY_BACKOFF.length) throw new Error(errMsg);
      var wait = DUP_RETRY_BACKOFF[retried];
      retried++;
      setProgress("目录 " + label + " 请求失败（" + errMsg + "），正在第 " +
        retried + " 次重试…");
      window.addLog("目录 " + label + " 列表请求失败（" + errMsg + "），" +
        (wait / 1000) + " 秒后进行第 " + retried + " 次重试", "warn");
      return new Promise(function (r) { setTimeout(r, wait); }).then(once);
    }
    function once() {
      if (cancelFlag) throw new Error("__cancel__");
      return window.fetchJson115("/api115/dup/list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyObj)
      }).then(function (res) {
        if (res && res.state && Array.isArray(res.data)) return res;
        if (dupIsProxyNetErr(res)) return fail(dupNetErrName(res)); // 超时/断连 → 重试
        // 115 业务错误（如登录失效 state:false）：不重试，直接失败
        var be = new Error((res && (res.message || res.error)) || "115 返回失败");
        be.dupBiz = true;
        throw be;
      }, function (netErr) {
        // 到代理本身的网络错误（代理不可达 / HTTP 非 200）：按可重试处理
        return fail((netErr && netErr.message) || "网络错误");
      });
    }
    return once();
  }

  /* 「跳过该目录继续扫 / 中止扫描」选择弹窗（复用 lix-cfm 确认弹窗风格），
     resolve(true)=跳过，resolve(false)=中止 */
  var dupFailResolve = null;
  function dupFailSettle(skip) {
    dupFailMask.className = "";
    var r = dupFailResolve;
    dupFailResolve = null;
    if (r) r(skip);
  }
  dupFailSkipBtn.addEventListener("click", function () { dupFailSettle(true); });
  dupFailAbortBtn.addEventListener("click", function () { dupFailSettle(false); });
  var dupFailPending = null;
  function askSkipOrAbort(path, errMsg) {
    // 已有未决弹窗时不能再开：否则 dupFailResolve 被覆盖，旧 Promise 永远不 resolve，扫描挂死。
    if (dupFailPending) return dupFailPending;
    var p = new Promise(function (resolve) {
      dupFailText.textContent = "目录「" + path + "」列表获取失败（已自动重试 " +
        DUP_RETRY_BACKOFF.length + " 次）：" + errMsg +
        "。跳过：该目录及其子目录不参与本次去重；中止：结束整个扫描。";
      dupFailResolve = resolve;
      dupFailMask.className = "show";
    });
    dupFailPending = p;
    var clear = function () { dupFailPending = null; };
    p.then(clear, clear);
    return p;
  }

  // 结果区展示失败目录名单
  function renderFailedDirs(failed) {
    dupFailList.innerHTML = "";
    if (!failed || !failed.length) { dupFailList.style.display = "none"; return; }
    dupFailList.style.display = "block";
    var t = document.createElement("div");
    t.className = "dup-fail-title";
    t.textContent = failed.length + " 个目录扫描失败已跳过（其中文件未参与去重）：";
    dupFailList.appendChild(t);
    failed.forEach(function (f) {
      var d = document.createElement("div");
      d.className = "dup-fail-item";
      d.textContent = f.path + " — " + f.message;
      dupFailList.appendChild(d);
    });
  }

  // 拉取一页文件列表；返回 Promise(res)
  function fetchPage(cookie, cid, offset, ctxPath) {
    return dupListWithRetry(
      { cookie: cookie, cid: cid, offset: offset, limit: 1150, cur: 1 }, ctxPath);
  }

  /* 整树拉取 trick：show_dir=0&cur=0 时接口直接返回整棵目录树（分页取完）；
     失败或返回空时调用方退化为手动递归。 */
  function scanWholeTree(cookie, rootCid, stats) {
    var offset = 0, files = [], got = 0, total = null;
    function step() {
      if (cancelFlag) throw new Error("__cancel__");
      return dupListWithRetry(
        { cookie: cookie, cid: rootCid, offset: offset, limit: 1150, show_dir: 0, cur: 0 },
        "整树拉取"
      ).then(function (res) {
        // 整树模式下若仍返回目录条目（有 cid 无 fid），说明 trick 失效
        for (var i = 0; i < res.data.length; i++) {
          var it = res.data[i] || {};
          if (it.cid !== undefined && it.fid === undefined) throw new Error("tree-mode-failed");
        }
        res.data.forEach(function (it) {
          if (it && it.fid !== undefined) files.push(it);
        });
        got += res.data.length;
        if (total === null) {
          total = Number(res.count);
          if (!isFinite(total)) total = null;
        }
        setProgress("整树扫描中…已获取 " + files.length + " 个文件" +
          (total ? " / 共约 " + total + " 项" : ""));
        if (!res.data.length || (total !== null && got >= total)) return files;
        offset += res.data.length;
        return step();
      });
    }
    return step();
  }

  /* 手动递归：从 rootCid（对应路径 rootPath）开始逐目录分页 DFS，
     目录项（有 cid 无 fid）压栈递归，只进入其子孙目录并记录每个文件
     所在目录路径；visited 集合防重复/循环扫描。
     注意：subs 必须在目录级别累计——某目录条目超过一页时，子目录可能
     出现在任意一页，若按页收集则前面页的子目录会被静默丢弃（表现为
     深层目录扫不到）。 */
  function scanRecursive(cookie, rootCid, rootPath, stats) {
    var files = [];
    var visited = {}; // 已访问目录 id 集合（防死循环/重复扫描）
    stats.failedDirs = stats.failedDirs || []; // 重试后仍失败、被用户跳过的目录
    function scanDir(cid, path) {
      cid = String(cid);
      if (visited[cid]) return Promise.resolve();
      visited[cid] = true;
      var offset = 0;
      var subs = []; // 整个目录（跨所有分页）累计的子目录
      var filesBefore = files.length; // 失败跳过时回滚本目录已收集的文件
      function page() {
        if (cancelFlag) throw new Error("__cancel__");
        stats.dir = path || "/";
        setProgress("已扫描 " + stats.n + " 个文件 / 当前目录：" + (path || "/"));
        return fetchPage(cookie, cid, offset, path).then(function (res) {
          /* 115 对不存在/失效的 cid 会静默按 cid=0（根目录）返回列表——
             曾导致 cid 精度丢失后整盘误扫、结果混入目标目录外的文件；
             校验回包目录身份（path 链为准），不一致立即中止而不是扫描整盘 */
          if (dirIdentityMismatch(res, cid)) {
            var ie = new Error("目录 cid=" + cid + " 已不存在或失效（115 回退到了其它目录），" +
              "已中止扫描，请重新选择起始目录");
            ie.dupFatal = true; // 安全类错误：不弹跳过，整个扫描直接中止
            throw ie;
          }
          res.data.forEach(function (it) {
            it = it || {};
            if (it.fid !== undefined) {
              it.__path = path || "/";
              it.__cid = String(cid);   // 所在目录，删除后据此复核
              files.push(it);
              stats.n++;
            } else if (it.cid !== undefined) {
              subs.push(it);
            }
          });
          if (stats.n % 1150 === 0 || !res.data.length) {
            setProgress("已扫描 " + stats.n + " 个文件 / 当前目录：" + (path || "/"));
          }
          var total = Number(res.count);
          /* count 有效时按 total 判断是否还有下一页；count 缺失/非法时
             退化为“取到满页(1150)就继续取”，保证分页不漏 */
          var hasMore = res.data.length > 0 &&
            (isFinite(total) ? (offset + res.data.length < total)
                             : (res.data.length === 1150));
          if (hasMore) {
            offset += res.data.length;
            return page();
          }
          // 串行递归子目录（限速由后端 _throttle 保证；visited 去重）
          var i = 0;
          function nextSub() {
            if (cancelFlag) throw new Error("__cancel__");
            if (i >= subs.length) return;
            var sub = subs[i++];
            var subPath = (path === "/" ? "" : path) + "/" + (sub.n || ("cid:" + sub.cid));
            return scanDir(sub.cid, subPath).then(nextSub);
          }
          return nextSub();
        }).catch(function (e) {
          var m = String((e && e.message) || e);
          // 取消 / 目录身份安全校验 / 115 业务错误（登录失效等）/ 用户已选中止：
          // 不弹「跳过」，直接向上终止整个扫描
          if (m === "__cancel__" || e.dupFatal || e.dupBiz || e.dupAbort) throw e;
          /* 超时/断连重试后仍失败：不再让整个扫描直接失败——
             记录失败目录并询问用户「跳过该目录继续扫」或「中止扫描」 */
          window.addLog("目录 " + (path || "/") + " 重试后仍失败：" + m, "error");
          setProgress("目录 " + (path || "/") + " 获取失败，等待选择…");
          return askSkipOrAbort(path || "/", m).then(function (skip) {
            if (!skip) {
              var ae = new Error("用户中止扫描（目录 " + (path || "/") + " 获取失败：" + m + "）");
              ae.dupAbort = true;
              throw ae;
            }
            // 跳过：回滚本目录已收集的文件（其中文件不参与去重），
            // 其子目录尚未进入递归，自然也不参与
            files.length = filesBefore;
            stats.n = files.length;
            stats.failedDirs.push({ cid: cid, path: path || "/", message: m });
            window.addLog("已跳过失败目录：" + (path || "/") + "（其中文件不参与去重）", "warn");
            setProgress("已跳过失败目录：" + (path || "/") + "，继续扫描…");
          });
        });
      }
      return page();
    }
    return scanDir(rootCid, rootPath || "/").then(function () { return files; });
  }

  function pickSha(it) {
    var s = String(it.sha || "").toUpperCase();
    return /^[0-9A-F]{40}$/.test(s) ? s : "";
  }

  function buildGroups(files) {
    var map = {};
    files.forEach(function (it) {
      var sha = pickSha(it);
      var size = Number(it.s);
      if (!sha || !isFinite(size) || size <= 0) return; // 空文件 / 无 sha 跳过
      if (sha === EMPTY_SHA) return;
      var key = sha + ":" + size;
      if (!map[key]) map[key] = { key: key, name: it.n || "", size: size, files: [] };
      map[key].files.push({
        fid: String(it.fid),
        name: it.n || "",
        path: it.__path || "/",
        parent: it.__cid || "",
        time: Number(it.tp) || 0,
        hasTime: Number(it.tp) > 0
      });
    });
    var out = [];
    for (var k in map) {
      if (map[k].files.length >= 2) out.push(map[k]);
    }
    // 大组优先展示
    out.sort(function (a, b) { return (b.size * b.files.length) - (a.size * a.files.length); });
    return out;
  }

  function renderGroups() {
    dupGroups.innerHTML = "";
    if (!groups.length) {
      dupSummary.textContent = "扫描完成：未发现重复文件。";
      dupAutoBtn.disabled = true;
      dupDelSelBtn.disabled = true;
      return;
    }
    var dupFiles = 0, freed = 0;
    groups.forEach(function (g) {
      dupFiles += g.files.length;
      freed += g.size * (g.files.length - 1);
    });
    dupSummary.innerHTML = "";
    var s1 = document.createElement("div");
    s1.textContent = "重复组数：" + groups.length + " 组";
    var s2 = document.createElement("div");
    s2.textContent = "重复文件总数：" + dupFiles + " 个";
    var s3 = document.createElement("div");
    s3.textContent = "可释放空间（每组保留 1 份）：" + fmtSize(freed);
    dupSummary.appendChild(s1);
    dupSummary.appendChild(s2);
    dupSummary.appendChild(s3);
    dupAutoBtn.disabled = false;

    groups.forEach(function (g, gi) {
      var box = document.createElement("div");
      box.className = "dup-group";
      var head = document.createElement("div");
      head.className = "dup-g-head";
      var nm = document.createElement("div");
      nm.className = "dup-g-name";
      nm.textContent = g.name || "（未命名）";
      var badge = document.createElement("span");
      badge.className = "dup-g-badge";
      badge.textContent = g.files.length + " 份";
      head.appendChild(nm);
      head.appendChild(badge);
      box.appendChild(head);
      var meta = document.createElement("div");
      meta.className = "dup-g-meta";
      meta.textContent = "大小 " + fmtSize(g.size) + " · SHA1 " + g.key.slice(0, 12) + "… · 点击展开明细";
      box.appendChild(meta);
      var detail = document.createElement("div");
      detail.className = "dup-g-detail";
      head.addEventListener("click", function () {
        detail.className = detail.className === "dup-g-detail show" ? "dup-g-detail" : "dup-g-detail show";
      });
      // 按创建时间升序，最早的一份默认保留
      var sorted = g.files.slice().sort(function (a, b) { return a.time - b.time; });
      sorted.forEach(function (f, fi) {
        var row = document.createElement("label");
        row.className = "dup-file";
        var cb = document.createElement("input");
        cb.type = "checkbox";
        cb.dataset.fid = f.fid;
        cb.dataset.gi = gi;
        cb.addEventListener("change", updateSelBtn);
        row.appendChild(cb);
        var mid = document.createElement("div");
        mid.className = "dup-f-path";
        mid.textContent = f.path + (f.path === "/" ? "" : "/") + f.name;
        row.appendChild(mid);
        var tm = document.createElement("div");
        tm.className = "dup-f-time";
        tm.textContent = fmtTime(f.time) || "-";
        row.appendChild(tm);
        if (fi === 0) {
          var keep = document.createElement("span");
          keep.className = "dup-keep-tag";
          keep.textContent = "最早";
          mid.appendChild(keep);
        }
        detail.appendChild(row);
      });
      box.appendChild(detail);
      dupGroups.appendChild(box);
    });
    updateSelBtn();
  }

  function updateSelBtn() {
    var n = dupGroups.querySelectorAll("input[type=checkbox]:checked").length;
    dupDelSelBtn.disabled = !n || deleting;
    dupDelSelBtn.textContent = n ? ("删除勾选的副本（" + n + " 个）") : "删除勾选的副本";
  }

  /* ===== 可视化目录选择器 ===== */
  var dirMask = $("dupDirMask"), dirCrumbs = $("dupDirCrumbs"),
      dirListEl = $("dupDirList"), dirStatus = $("dupDirStatus"),
      dirOkBtn = $("dupDirOkBtn"), dirDoneBtn = $("dupDirDoneBtn"),
      dirCancelBtn = $("dupDirCancelBtn"),
      pickDirBtn = $("dupPickDirBtn"), resetDirBtn = $("dupResetDirBtn"),
      dirNameEl = $("dupDirName"), selListEl = $("dupSelList"),
      pickedListEl = $("dupDirPickedList");
  var ROOT_NAME = "我的网盘（根目录）";
  /* cid 全程用字符串保存：115 的目录 cid 可达 18~19 位，超出 Number 安全
     整数（2^53），Number() 转换会静默丢精度（如 249163533602609229 →
     249163533602609200），失效 cid 会让 115 静默回退为根目录列表 */
  /* 已选起始目录列表（多选）。空数组 = 扫描整个网盘（根目录）。
     元素：{ cid, name, path }，path 为完整路径（如 "/电影/科幻"），
     用于递归扫描与越界校验 */
  var selDirs = [];
  var dpPath = [{ cid: "0", name: ROOT_NAME }]; // 面包屑栈（只记录加载成功的层）
  var dpReqSeq = 0; // 防止过期响应覆盖新目录列表
  var dpLastTry = { cid: "0", onSuccess: null }; // 最近一次加载尝试（供失败后重试）

  /* pathA 是否覆盖 pathB（pathB 等于 pathA 或位于其子树内）。
     根目录 "/" 覆盖一切 */
  function pathCovers(pathA, pathB) {
    if (pathA === "/") return true;
    return pathB === pathA || pathB.indexOf(pathA + "/") === 0;
  }

  /* 添加一个目录到已选列表：
     - 已被已选目录（或根目录语义）覆盖 → 跳过并提示
     - 新目录覆盖了某些已选目录 → 用新目录替换掉它们 */
  function addSelDir(cid, name, fullPath) {
    cid = String(cid);
    fullPath = fullPath || "/";
    for (var i = 0; i < selDirs.length; i++) {
      if (selDirs[i].cid === cid) {
        window.addLog("目录已添加过，跳过：" + name, "info");
        return;
      }
    }
    for (var j = 0; j < selDirs.length; j++) {
      if (pathCovers(selDirs[j].path, fullPath)) {
        window.addLog("已跳过：" + name + "（已包含在所选目录 " + selDirs[j].path + " 内）", "info");
        return;
      }
    }
    // 移除被新目录覆盖的已选子目录
    selDirs = selDirs.filter(function (d) { return !pathCovers(fullPath, d.path); });
    selDirs.push({ cid: cid, name: name, path: fullPath });
    renderDirSel();
    window.addLog("已添加扫描目录：" + fullPath, "info");
  }

  function removeSelDir(cid) {
    cid = String(cid);
    selDirs = selDirs.filter(function (d) { return d.cid !== cid; });
    renderDirSel();
  }

  function makeSelChip(d) {
    var chip = document.createElement("span");
    chip.className = "dup-sel-chip";
    var label = document.createElement("span");
    label.textContent = "📁 " + d.path;
    var x = document.createElement("button");
    x.type = "button";
    x.className = "dup-sel-x";
    x.textContent = "✕";
    x.title = "移除该目录";
    x.addEventListener("click", function () { removeSelDir(d.cid); });
    chip.appendChild(label);
    chip.appendChild(x);
    return chip;
  }

  function renderDirSel() {
    if (!selDirs.length) {
      dirNameEl.textContent = ROOT_NAME;
      selListEl.style.display = "none";
      selListEl.innerHTML = "";
    } else {
      dirNameEl.textContent = "已选 " + selDirs.length + " 个目录：";
      selListEl.style.display = "flex";
      selListEl.innerHTML = "";
      selDirs.forEach(function (d) { selListEl.appendChild(makeSelChip(d)); });
    }
    // 弹窗内同步展示已选
    pickedListEl.innerHTML = "";
    selDirs.forEach(function (d) { pickedListEl.appendChild(makeSelChip(d)); });
  }

  // 由面包屑栈（可追加一个名字）推导目录完整路径，如 "/电影/科幻"
  function dirPathOf(extraName) {
    var names = [];
    for (var i = 1; i < dpPath.length; i++) names.push(dpPath[i].name);
    if (extraName) names.push(extraName);
    return "/" + names.join("/");
  }

  function renderCrumbs() {
    dirCrumbs.innerHTML = "";
    dpPath.forEach(function (p, i) {
      if (i > 0) {
        var sep = document.createElement("span");
        sep.className = "sep";
        sep.textContent = "/";
        dirCrumbs.appendChild(sep);
      }
      if (i === dpPath.length - 1) {
        var cur = document.createElement("span");
        cur.className = "cur";
        cur.textContent = p.name;
        dirCrumbs.appendChild(cur);
      } else {
        var b = document.createElement("button");
        b.type = "button";
        b.textContent = p.name;
        b.addEventListener("click", function () {
          // 回跳历史层：目标层加载成功后才截断面包屑，失败保持现状
          var target = dpPath.slice(0, i + 1);
          loadDirs(p.cid, function () { dpPath = target; renderCrumbs(); });
        });
        dirCrumbs.appendChild(b);
      }
    });
  }

  function setDirStatus(mode, text) {
    // mode: "loading" | "err"（可重试） | "empty" | "none"
    if (mode === "none") { dirStatus.style.display = "none"; dirStatus.innerHTML = ""; return; }
    dirStatus.style.display = "block";
    dirStatus.innerHTML = "";
    var d = document.createElement("div");
    if (mode === "err") d.className = "err";
    d.textContent = text;
    dirStatus.appendChild(d);
    if (mode === "err") {
      var rb = document.createElement("button");
      rb.type = "button";
      rb.className = "btn-ghost";
      rb.textContent = "重试";
      rb.addEventListener("click", function () {
        loadDirs(dpLastTry.cid, dpLastTry.onSuccess); // 重试最近失败的目标层
      });
      dirStatus.appendChild(rb);
    }
  }

  function renderDirRows(dirs) {
    dirListEl.innerHTML = "";
    if (!dirs.length) {
      setDirStatus("empty", "该目录下没有子文件夹，可直接点下方「选择当前目录」。");
      return;
    }
    setDirStatus("none");
    dirs.forEach(function (it) {
      // 严禁 Number()：18~19 位 cid 会丢精度变成不存在的目录
      var cid = String(it.cid);
      var name = it.n || ("cid:" + it.cid);
      var row = document.createElement("div");
      row.className = "dup-dir-row";
      var enter = document.createElement("button");
      enter.type = "button";
      enter.className = "dup-dir-enter";
      enter.textContent = "📂 " + name;
      enter.addEventListener("click", function () { enterDir(cid, name); });
      var pick = document.createElement("button");
      pick.type = "button";
      pick.className = "btn-ghost dup-dir-pickbtn";
      pick.textContent = "添加";
      pick.addEventListener("click", function () { addSelDir(cid, name, dirPathOf(name)); });
      row.appendChild(enter);
      row.appendChild(pick);
      dirListEl.appendChild(row);
    });
  }

  /* 进入下一层：仅当新层列表加载成功后才把它压入面包屑栈；
     加载失败（cid 失效/网络错误）时面包屑保持不动——v8 是点击即入栈，
     列表原地踏步时面包屑却逐次追加，堆出的各层并非真实父子关系 */
  function enterDir(cid, name) {
    loadDirs(cid, function () {
      dpPath.push({ cid: cid, name: name });
      renderCrumbs();
    });
  }

  // 拉取某目录下全部子文件夹（show_dir=1，分页取完；有 cid 无 fid 的条目即目录）
  function loadDirs(cid, onSuccess) {
    var seq = ++dpReqSeq;
    dpLastTry = { cid: cid, onSuccess: onSuccess || null };
    dirListEl.innerHTML = "";
    setDirStatus("loading", "加载中…");
    var offset = 0, dirs = [];
    function page() {
      return window.fetchJson115("/api115/dup/list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        /* cur=1：只罗列当前目录（cid 生效）。cur=0 时 115 走整树遍历模式、
           无视 cid 恒回根目录列表——曾导致选择器点进文件夹后仍列根目录 */
        body: JSON.stringify({ cookie: resolveCk(), cid: cid, offset: offset, limit: 1150, show_dir: 1, cur: 1 })
      }).then(function (res) {
        if (seq !== dpReqSeq) return; // 已切换到其它目录，丢弃过期响应
        if (!res || !res.state || !Array.isArray(res.data)) {
          throw new Error((res && (res.message || res.error)) || "115 返回失败");
        }
        /* 115 对不存在/失效的 cid 会静默按 cid=0（根目录）返回列表；
           校验回包的目录身份（path 链为准），不一致立即报错，
           防止把根目录当目标目录展示 */
        if (dirIdentityMismatch(res, cid)) {
          throw new Error("目录已不存在或已被移动（115 回退到了其它目录），请重新选择");
        }
        res.data.forEach(function (it) {
          if (it && it.cid !== undefined && it.fid === undefined) dirs.push(it);
        });
        var total = Number(res.count);
        /* count 有效按 total 判断；缺失/非法时退化为「取到满页(1150)即继续取」，
           保证深层大目录分页不漏（与 scanRecursive 同一策略） */
        var hasMore = res.data.length > 0 &&
          (isFinite(total) ? (offset + res.data.length < total)
                           : (res.data.length === 1150));
        if (hasMore) {
          offset += res.data.length;
          return page();
        }
        renderDirRows(dirs);
        if (onSuccess) onSuccess(); // 全部分页取完并渲染后，才算进入成功
      }).catch(function (e) {
        if (seq !== dpReqSeq) return;
        dirListEl.innerHTML = "";
        setDirStatus("err", "目录加载失败：" + e.message + "（可点重试）");
      });
    }
    return page();
  }

  pickDirBtn.addEventListener("click", function () {
    if (!precheck()) return; // 未解锁 / 直连模式 / 未选 CK 均有提示
    dpPath = [{ cid: "0", name: ROOT_NAME }];
    renderCrumbs();
    renderDirSel(); // 同步弹窗内已选列表
    dirMask.className = "show";
    loadDirs("0");
  });
  dirOkBtn.addEventListener("click", function () {
    var cur = dpPath[dpPath.length - 1];
    if (cur.cid === "0") {
      window.addLog("根目录即全盘扫描，无需添加——留空已选目录即可", "info");
      return;
    }
    addSelDir(cur.cid, cur.name, dirPathOf());
  });
  dirDoneBtn.addEventListener("click", function () {
    dirMask.className = "";
    dpReqSeq++; // 关闭后丢弃未完成的加载响应
  });
  dirCancelBtn.addEventListener("click", function () {
    dirMask.className = "";
    dpReqSeq++; // 取消后丢弃未完成的加载响应
  });
  dirMask.addEventListener("click", function (e) {
    if (e.target === dirMask) {
      dirMask.className = "";
      dpReqSeq++;
    }
  });
  resetDirBtn.addEventListener("click", function () {
    selDirs = [];
    renderDirSel();
    window.addLog("已清空已选目录，扫描范围恢复为整个网盘", "info");
  });
  renderDirSel();

  dupScanBtn.addEventListener("click", function () {
    if (!precheck()) return;
    if (scanning) return;
    var cookie = resolveCk();
    // 扫描目标快照：空 = 整个网盘；否则为已选目录列表（cid/path 均为字符串）
    var targets = selDirs.slice();
    var wholeDisk = !targets.length;
    scanning = true;
    cancelFlag = false;
    dupScanBtn.disabled = true;
    dupCancelBtn.disabled = false;
    dupResultCard.style.display = "none";
    dupGroups.innerHTML = "";
    var stats = { n: 0, dir: "/", failedDirs: [] };
    dupFailList.style.display = "none";
    dupFailList.innerHTML = "";
    window.addLog("开始扫描重复文件（" +
      (wholeDisk ? "范围：整个网盘"
                 : "范围：" + targets.length + " 个目录：" +
                   targets.map(function (d) { return d.path; }).join("、")) +
      "）...", "info");
    var t0 = Date.now();
    /* 整树 trick（show_dir=0&cur=0）无视 cid、恒返回全盘文件树，且条目不含完整父
       目录链，无法判断是否属于目标子树；因此仅「扫描整个网盘」时使用，
       已选目录时直接走逐目录递归（严格从各目标 cid 开始、只进入其子孙目录）。 */
    var scanP;
    if (wholeDisk) {
      setProgress("正在扫描（整树模式）…");
      scanP = scanWholeTree(cookie, "0", stats).catch(function (e) {
        if (String(e.message) === "__cancel__") throw e;
        window.addLog("整树拉取不可用，切换为逐目录递归扫描", "info");
        return scanRecursive(cookie, "0", "/", stats);
      });
    } else {
      // 多个目录串行扫描，文件合并到一起参与去重（跨目录重复也能发现）
      var allFiles = [];
      var idx = 0;
      setProgress("正在扫描（逐目录递归，共 " + targets.length + " 个目录）…");
      var chain = Promise.resolve();
      targets.forEach(function (d) {
        chain = chain.then(function () {
          idx++;
          window.addLog("扫描目录 " + idx + "/" + targets.length + "：" + d.path, "info");
          return scanRecursive(cookie, d.cid, d.path, stats).then(function (fs) {
            for (var i = 0; i < fs.length; i++) allFiles.push(fs[i]);
          });
        });
      });
      scanP = chain.then(function () { return allFiles; });
    }
    scanP.then(function (files) {
      // 整树模式下文件条目无目录路径，补充标记
      files.forEach(function (it) { if (!it.__path) it.__path = it.cid !== undefined ? ("目录 cid:" + it.cid) : "/"; });
      var scanned = files.length;
      // 防御性校验：仅保留路径位于任一目标子树内的文件，越界文件直接剔除并写日志
      if (!wholeDisk) {
        var kept = [];
        files.forEach(function (it) {
          var p = it.__path || "/";
          for (var i = 0; i < targets.length; i++) {
            if (pathCovers(targets[i].path, p)) { kept.push(it); return; }
          }
        });
        if (kept.length !== files.length) {
          window.addLog("已剔除 " + (files.length - kept.length) + " 个越界文件（不在所选目录子树内）", "warn");
          files = kept;
        }
      }
      groups = buildGroups(files);
      scanning = false;
      dupScanBtn.disabled = false;
      dupCancelBtn.disabled = true;
      dupProgress.style.display = "none";
      dupResultCard.style.display = "block";
      renderGroups();
      var sec = Math.round((Date.now() - t0) / 1000);
      window.addLog("扫描完成：共 " + scanned + " 个文件，发现 " + groups.length +
        " 组重复（耗时约 " + sec + " 秒）", groups.length ? "warn" : "success");
      if (stats.failedDirs && stats.failedDirs.length) {
        renderFailedDirs(stats.failedDirs);
        window.addLog("注意：" + stats.failedDirs.length +
          " 个目录扫描失败已跳过（名单见结果区，其中文件未参与去重）", "warn");
      }
      if (!groups.length) dupSummary.textContent = "扫描完成：共 " + scanned + " 个文件，未发现重复文件。";
    }).catch(function (e) {
      scanning = false;
      dupScanBtn.disabled = false;
      dupCancelBtn.disabled = true;
      dupProgress.style.display = "none";
      if (String(e.message) === "__cancel__") {
        window.addLog("扫描已取消（已扫描 " + stats.n + " 个文件）", "warn");
        setProgress("");
        dupProgress.style.display = "none";
      } else if (e.dupAbort) {
        window.addLog(e.message, "warn");
        setProgress(e.message);
        dupProgress.style.color = "#d29922";
        setTimeout(function () { dupProgress.style.color = ""; dupProgress.style.display = "none"; }, 6000);
      } else {
        window.addLog("扫描失败：" + e.message, "error");
        setProgress("扫描失败：" + e.message);
        dupProgress.style.color = "#f85149";
        setTimeout(function () { dupProgress.style.color = ""; dupProgress.style.display = "none"; }, 6000);
      }
    });
  });

  dupCancelBtn.addEventListener("click", function () {
    if (scanning) {
      cancelFlag = true;
      setProgress("正在取消…");
      if (dupFailResolve) dupFailSettle(false);   // 弹窗未决时按“中止”收尾，不留悬挂 Promise
    }
  });

  // 分批串行删除（≤200/批），删除进回收站可恢复。
  // 不信任 115 的整体 state：后端删完逐项复核，返回 deleted / failed / unknown。
  // 超时或失联 ≠ 没删：此时整批按“未知”处理，提示用户重新扫描确认，绝不当作失败让用户重复点。
  function deleteFids(fids, done, parentOf) {
    var batches = [];
    for (var i = 0; i < fids.length; i += 200) batches.push(fids.slice(i, i + 200));
    var ok = 0, fail = 0, unknown = 0, bi = 0;
    var deletedSet = {};
    deleting = true;
    dupAutoBtn.disabled = true;
    dupDelSelBtn.disabled = true;
    dupScanBtn.disabled = true;      // 删除期间不允许重新扫描，否则 groups 会被替换
    function step() {
      if (bi >= batches.length) {
        deleting = false;
        dupScanBtn.disabled = scanning;
        dupAutoBtn.disabled = false;
        dupDelSelBtn.disabled = false;
        done(ok, fail, deletedSet, unknown);
        return;
      }
      var batch = batches[bi++];
      dupDelProgress.style.display = "block";
      dupDelProgress.textContent = "正在删除第 " + bi + "/" + batches.length +
        " 批（共 " + fids.length + " 个文件）…";
      var parents = {};
      batch.forEach(function (f) { var pc = parentOf && parentOf[f]; if (pc) parents[f] = pc; });
      window.fetchJson115("/api115/dup/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cookie: resolveCk(), fids: batch, parents: parents })
      }).then(function (res) {
        if (res && Array.isArray(res.deleted)) {
          res.deleted.forEach(function (f) { deletedSet[f] = 1; ok++; });
          (res.failed || []).forEach(function (x) {
            fail++;
            window.addLog("删除失败：文件 " + x.fid + " · " + (x.message || "115 未删除"), "error");
          });
          unknown += (res.unknown || []).length;
          if (res.request_error && res.deleted.length)
            window.addLog("第 " + bi + " 批 115 响应异常（" + res.request_error + "），但复核确认 " +
              res.deleted.length + " 个已删除", "warn");
        } else {
          // 旧后端/异常格式:无逐项信息,只能按未知处理，不能断言成功或失败
          unknown += batch.length;
          window.addLog("第 " + bi + " 批删除结果无法确认，请重新扫描核对", "warn");
        }
        step();
      }).catch(function (e) {
        unknown += batch.length;
        window.addLog("第 " + bi + " 批删除请求" + (e && e.code === "TIMEOUT" ? "超时" : "异常") +
          "：" + e.message + "。115 可能已执行，请重新扫描确认后再决定是否再删。", "warn");
        step();
      });
    }
    step();
  }

  // 自动去重的选择规则：每组保留最早创建的一份。
  // 创建时间缺失(0)的文件排序时会排到最前，导致保留错误的一份；最早时间并列时也无法判断。
  // 这两种组一律跳过，交给用户手动选。返回 {toDel:[fid], skipped:组数}。
  function pickAutoDedupe(list) {
    var toDel = [], skipped = 0;
    list.forEach(function (g) {
      if (g.files.some(function (f) { return !f.hasTime; })) { skipped++; return; }
      var sorted = g.files.slice().sort(function (a, b) { return a.time - b.time; });
      if (sorted.length > 1 && sorted[0].time === sorted[1].time) { skipped++; return; }
      sorted.slice(1).forEach(function (f) { toDel.push(f.fid); });
    });
    return { toDel: toDel, skipped: skipped };
  }

  // 每个 fid 所在目录，供后端删后复核
  function parentMap() {
    var m = {};
    groups.forEach(function (g) { g.files.forEach(function (f) { if (f.parent) m[f.fid] = f.parent; }); });
    return m;
  }

  window.__dupTest = {   // 仅供测试
    deleteFids: deleteFids, askSkipOrAbort: askSkipOrAbort, pickAutoDedupe: pickAutoDedupe,
    setGroups: function (g) { groups = g; }, getGroups: function () { return groups; },
    isDeleting: function () { return deleting; }
  };

  // 删除完成后从分组数据中移除已删 fid 并重渲染
  function applyDeleted(fidSet) {
    groups = groups.map(function (g) {
      g.files = g.files.filter(function (f) { return !fidSet[f.fid]; });
      return g;
    }).filter(function (g) { return g.files.length >= 2; });
    renderGroups();
  }

  dupAutoBtn.addEventListener("click", function () {
    if (!precheck() || deleting || !groups.length) return;
    var pick = pickAutoDedupe(groups), toDel = pick.toDel, skippedNoTime = pick.skipped;
    if (skippedNoTime) window.addLog("有 " + skippedNoTime + " 组缺少可靠的创建时间或最早时间并列，已跳过自动去重，请在明细里手动勾选", "warn");
    if (!toDel.length) { window.addLog("没有需要删除的副本", "info"); return; }
    if (!window.confirm("自动去重：每组保留最早创建的一份，其余 " + toDel.length +
        " 个副本将删除。\n\n删除进回收站，可在 115 回收站恢复。\n\n确定继续？")) {
      window.addLog("已取消自动去重", "info");
      return;
    }
    window.addLog("自动去重：删除 " + toDel.length + " 个副本（进回收站）...", "warn");
    deleteFids(toDel, function (ok, fail, deletedSet, unknown) {
      dupDelProgress.style.display = "none";
      window.addLog("自动去重完成：成功删除 " + ok + " 个，失败 " + fail + " 个" +
        (unknown ? "，结果未确认 " + unknown + " 个（请重新扫描）" : ""),
        (fail || unknown) ? "warn" : "success");
      applyDeleted(deletedSet);
    }, parentMap());
  });

  dupDelSelBtn.addEventListener("click", function () {
    if (!precheck() || deleting) return;
    var checked = dupGroups.querySelectorAll("input[type=checkbox]:checked");
    if (!checked.length) return;
    // 保护：每组至少保留一份未被勾选的副本
    var perGroup = {};
    var fids = [];
    checked.forEach(function (cb) {
      var gi = cb.dataset.gi;
      perGroup[gi] = (perGroup[gi] || 0) + 1;
      fids.push(cb.dataset.fid);
    });
    for (var gi in perGroup) {
      if (perGroup[gi] >= groups[gi].files.length) {
        window.addLog("每组至少要保留一份：第 " + (Number(gi) + 1) + " 组全部被勾选，已取消", "warn");
        return;
      }
    }
    if (!window.confirm("将删除勾选的 " + fids.length + " 个文件副本。\n\n删除进回收站，可在 115 回收站恢复。\n\n确定继续？")) {
      window.addLog("已取消手动删除", "info");
      return;
    }
    window.addLog("手动删除 " + fids.length + " 个勾选副本（进回收站）...", "warn");
    deleteFids(fids, function (ok, fail, deletedSet, unknown) {
      dupDelProgress.style.display = "none";
      window.addLog("手动删除完成：成功删除 " + ok + " 个，失败 " + fail + " 个" +
        (unknown ? "，结果未确认 " + unknown + " 个（请重新扫描）" : ""),
        (fail || unknown) ? "warn" : "success");
      applyDeleted(deletedSet);
    }, parentMap());
  });

  dupRefreshCk();
})();
