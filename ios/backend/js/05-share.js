/* ============ 统一识别与分享转存（磁力离线 + 分享链接合并入口） ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var mxLinks = $("mxLinks"), mxCode = $("mxCode"), mxRunBtn = $("mxRunBtn"),
      mxClearBtn = $("mxClearBtn"),
      mxShareArea = $("mxShareArea"), mxShareBlocks = $("mxShareBlocks"),
      mxSelAllBtn = $("mxSelAllBtn"), mxSelNoneBtn = $("mxSelNoneBtn"),
      mxDirName = $("mxDirName"), mxPickDirBtn = $("mxPickDirBtn"),
      mxResetDirBtn = $("mxResetDirBtn"), mxNewFolder = $("mxNewFolder"),
      mxSaveBtn = $("mxSaveBtn");
  /* cid 全程用字符串保存：115 的目录 cid 可达 18~19 位，超出 Number 安全
     整数（2^53），Number() 转换会静默丢精度（与去重目录选择器同一原因） */
  var mxCid = "0";
  // 已解析的分享 block 列表：{share_code, receive_code, title, items:[{id,name,size,isDir,checkboxEl}], headEl, done}
  var mxBlocks = [];
  var mxParseFailures = 0;
  var mxHadUnknowns = false;
  var mxRunMagnetFailed = false;

  /* CK 获取与预检直接复用磁力离线 IIFE 暴露的函数：合并后 CK 下拉就是
     lixCkSel，由原 lixRefreshCk 统一维护，本 IIFE 不再另管下拉 */
  function mxResolveCk() {
    return window.lixResolveCk ? window.lixResolveCk() : "";
  }
  function mxPrecheck() {
    return window.lixPrecheck ? window.lixPrecheck() : false;
  }

  function fmtSize(v) {
    var n = Number(v);
    if (!isFinite(n) || n < 0) return "";
    var units = ["B", "KB", "MB", "GB", "TB"];
    var i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : n) + " " + units[i];
  }

  /* ---------- 链接分类 ----------
     分享链接：域名限 115.com / 115cdn.com 的 /s/ 短链（兼容带协议或纯路径的粘贴）；
     magnet:/ed2k:/thunder: 开头或其它 http(s):// 一律归磁力组走离线接口；
     空行跳过，其余视为无法识别 */
  var RE_SHARE = /((?:115\.com|115cdn\.com)\/s\/([0-9a-zA-Z]{5,20}))/i;
  var RE_PASSWORD = /[?&#]password=([0-9a-zA-Z]{1,10})/;
  function classifyLine(line) {
    var m = RE_SHARE.exec(line);
    if (m) {
      // 提取码优先取链接里的 password 参数；没有则回落到统一提取码输入框
      var pm = RE_PASSWORD.exec(line);
      return { type: "share", shareCode: m[2],
               receiveCode: pm ? pm[1] : mxCode.value.trim() };
    }
    if (/^(?:magnet|ed2k|thunder):/i.test(line) || /^https?:\/\//i.test(line)) {
      return { type: "magnet", url: line };
    }
    return { type: "unknown" };
  }

  /* 单页拉取的重试策略：仅代理层网络/超时错误（代理包装为 state:0
     「转发 115 失败」，或 fetch 直接 throw = 代理不可达）按 2s/5s 退避
     重试至多 2 次；115 业务错误（state:false，如链接失效/提取码错误）
     绝不重试，直接中止（与 dup/list 的重试边界一致） */
  function fetchSharePage(shareCode, receiveCode, offset) {
    var delays = [2000, 5000];
    var attempt = 0, pageNo = Math.floor(offset / 100) + 1;
    function once() {
      return window.fetchJson115("/api115/share/list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cookie: mxResolveCk(), share_code: shareCode,
          receive_code: receiveCode, offset: offset, limit: 100
        })
      }).then(function (res) {
        if (res && res.state === 0 && /转发 115 失败/.test(res.message || "")) {
          return retry(res.message);
        }
        if (!res || res.state === false || res.state === 0) {
          throw new Error((res && (res.error || res.error_msg || res.message)) || "115 返回失败");
        }
        return res;
      }, function (e) {
        // fetch throw：代理不可达/HTTP 非 200，按可重试处理
        return retry((e && e.message) || "代理不可达");
      });
    }
    function retry(msg) {
      if (attempt >= delays.length) throw new Error(msg);
      var d = delays[attempt++];
      window.addLog("分享 " + shareCode + " 列表第 " + pageNo + " 页拉取失败（" + msg + "），" +
        (d / 1000) + " 秒后重试...", "warn");
      return new Promise(function (resolve) { setTimeout(resolve, d); }).then(once);
    }
    return once();
  }

  /* 分页拉完整个分享列表：直到取满 count 或某页为空；页数上限 50 防死循环。
     返回 {title, items}，供每个分享各自渲染成一个 block（多分享并存） */
  function loadShareList(shareCode, receiveCode) {
    var offset = 0, items = [], total = -1, pages = 0, title = "";
    function page() {
      return fetchSharePage(shareCode, receiveCode, offset).then(function (res) {
        var data = res.data || res;
        var list = Array.isArray(data.list) ? data.list : [];
        if (total < 0) {
          var c = Number(data.count);
          total = isFinite(c) ? c : -1;
          title = data.share_title || data.sharename || data.title || ("分享_" + shareCode);
        }
        list.forEach(function (it) {
          if (!it) return;
          // id 一律 String()：较短 fid/cid 经大整数保护后仍可能是 Number
          var id = String(it.fid !== undefined ? it.fid : it.cid);
          items.push({ id: id, isDir: it.fid === undefined,
                       name: it.n || ("id:" + id), size: it.s });
        });
        pages++;
        if (!list.length) return; // 空页 = 取完
        offset += list.length;
        if (total >= 0 && offset >= total) return;
        if (pages >= 50) return;
        return page();
      });
    }
    return page().then(function () { return { title: title, items: items }; });
  }

  /* 把一条分享渲染为一个 block：头部（沿用 .sh-info 样式）+ 可勾选文件列表
     （复用 .dup-file 行结构，默认全选），勾选框引用存进 item.checkboxEl */
  function renderShareBlock(bk) {
    var nFile = 0, nDir = 0;
    bk.items.forEach(function (it) { if (it.isDir) nDir++; else nFile++; });
    var box = document.createElement("div");
    var head = document.createElement("div");
    head.className = "sh-info";
    var b1 = document.createElement("b");
    b1.textContent = bk.title;
    head.appendChild(b1);
    head.appendChild(document.createTextNode(
      "｜共 " + bk.items.length + " 项（文件 " + nFile + " 个 / 目录 " + nDir + " 个）"));
    bk.headEl = head;
    box.appendChild(head);
    bk.items.forEach(function (it) {
      var row = document.createElement("label");
      row.className = "dup-file";
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = true;
      it.checkboxEl = cb;
      var name = document.createElement("span");
      name.className = "dup-f-path";
      name.textContent = (it.isDir ? "📂 " : "📄 ") + it.name;
      var size = document.createElement("span");
      size.className = "dup-f-time";
      size.textContent = it.isDir ? "" : fmtSize(it.size);
      row.appendChild(cb);
      row.appendChild(name);
      row.appendChild(size);
      box.appendChild(row);
    });
    mxShareBlocks.appendChild(box);
  }

  /* 逐个串行解析分享组：单条失败（业务错误或重试耗尽）只记录日志，
     中止该条并继续下一条，不影响其它分享的解析 */
  function parseAllShares(shares) {
    var i = 0;
    function next() {
      if (i >= shares.length) return Promise.resolve();
      var sh = shares[i++];
      window.addLog("解析分享 " + sh.shareCode + " ...", "info");
      return loadShareList(sh.shareCode, sh.receiveCode).then(function (r) {
        if (!r.items.length) {
          mxParseFailures++;
          window.addLog("分享 " + sh.shareCode + " 内容为空（链接可能已失效或提取码错误）", "warn");
          return;
        }
        var bk = { share_code: sh.shareCode, receive_code: sh.receiveCode,
                   title: r.title, items: r.items, done: false };
        renderShareBlock(bk);
        mxBlocks.push(bk);
        window.addLog("分享「" + r.title + "」解析成功：共 " + r.items.length +
          " 项，已默认全选", "success");
      }).catch(function (e) {
        mxParseFailures++;
        window.addLog("解析分享 " + sh.shareCode + " 失败：" + e.message, "error");
      }).then(next);
    }
    return next();
  }

  /* ---------- 识别并处理 ---------- */
  mxRunBtn.addEventListener("click", function () {
    if (!mxPrecheck()) return;
    var lines = mxLinks.value.split("\n").map(function (s) { return s.trim(); })
      .filter(function (s) { return !!s; });
    // 每次重新识别都重置上次的解析结果，避免新旧 block 混杂
    mxShareBlocks.innerHTML = "";
    mxBlocks = [];
    mxParseFailures = 0;
    mxShareArea.style.display = "none";
    if (!lines.length) {
      window.addLog("请先粘贴链接（每行一条）", "warn");
      return;
    }
    var magnetLines = [], shares = [], unknowns = [];
    lines.forEach(function (line) {
      var c = classifyLine(line);
      if (c.type === "share") shares.push(c);
      else if (c.type === "magnet") magnetLines.push(c.url);
      else unknowns.push(line);
    });
    unknowns.forEach(function (l) {
      window.addLog("无法识别的行，已跳过：" + l, "warn");
    });
    mxHadUnknowns = unknowns.length > 0;
    mxRunMagnetFailed = false;
    if (!magnetLines.length && !shares.length) {
      window.addLog("没有可识别的链接，请检查链接格式", "warn");
      return;
    }
    mxRunBtn.disabled = true;
    mxClearBtn.disabled = true;
    var p = Promise.resolve(), magnetResult = null;
    // 磁力组：识别后立即批量提交离线任务（≤20 条校验在 lixSubmitMagnet 内）；
    // 保存目录与分享转存共用同一个 mxCid（目录选择器选定的 cid 字符串）
    if (magnetLines.length) {
      p = p.then(function () {
        return window.lixSubmitMagnet(magnetLines, mxCid).then(function (r) {
          magnetResult = r || { ok: false };
          mxRunMagnetFailed = !magnetResult.ok;
        });
      });
    }
    // 分享组：先解析出文件列表渲染成 block，等用户勾选确认后再转存
    if (shares.length) {
      p = p.then(function () { return parseAllShares(shares); });
    }
    function finish() {
      mxRunBtn.disabled = false;
      mxClearBtn.disabled = false;
      if (mxBlocks.length) mxShareArea.style.display = "block";
      // 仅磁力/直链任务在全部成功提交后清空；混合输入仍含待确认的分享结果，予以保留。
      if (magnetLines.length && !shares.length && !unknowns.length && magnetResult && magnetResult.ok) {
        mxClearCompletedInput();
        window.addLog("离线任务已全部成功提交，链接和提取码已清空", "info");
      }
    }
    p.then(finish, finish); // lixSubmitMagnet 内部已 catch，这里兜底防异常中断
  });

  /* 全选 / 全不选：作用于所有 block 的勾选框（已转存成功的被禁用，跳过） */
  mxSelAllBtn.addEventListener("click", function () { mxSetAll(true); });
  mxSelNoneBtn.addEventListener("click", function () { mxSetAll(false); });
  function mxSetAll(v) {
    mxBlocks.forEach(function (bk) {
      bk.items.forEach(function (it) {
        if (!it.checkboxEl.disabled) it.checkboxEl.checked = v;
      });
    });
  }

  function mxClearCompletedInput() {
    mxLinks.value = "";
    mxCode.value = "";
    mxShareBlocks.innerHTML = "";
    mxBlocks = [];
    mxParseFailures = 0;
    mxHadUnknowns = false;
    mxRunMagnetFailed = false;
    mxShareArea.style.display = "none";
  }
  mxClearBtn.addEventListener("click", function () {
    if (mxRunBtn.disabled || mxSaveBtn.disabled) return;
    mxClearCompletedInput();
    window.addLog("已手动清空链接、提取码和分享解析记录", "info");
  });

  /* ===== 保存目录选择器（逻辑复制自去重标签页目录选择器；弹窗仍用 shDirMask
     系列 id 互不影响，触发按钮与结果显示绑定到统一卡片的 mx* 元素） ===== */
  var shDirMaskEl = $("shDirMask"), shDirCrumbs = $("shDirCrumbs"),
      shDirListEl = $("shDirList"), shDirStatus = $("shDirStatus"),
      shDirOkBtn = $("shDirOkBtn"), shDirCancelBtn = $("shDirCancelBtn");
  var ROOT_NAME = "我的网盘（根目录）";
  var shPath = [{ cid: "0", name: ROOT_NAME }]; // 面包屑栈（只记录加载成功的层）
  var shReqSeq = 0; // 防止过期响应覆盖新目录列表
  var shLastTry = { cid: "0", onSuccess: null }; // 最近一次加载尝试（供失败后重试）

  /* 回包目录身份校验：115 对不存在/失效的 cid 会静默回退根目录列表，
     以 path 链末级 cid 为准（同去重目录选择器的 dirIdentityMismatch） */
  function shDirIdentityMismatch(res, cid) {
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

  function shRenderCrumbs() {
    shDirCrumbs.innerHTML = "";
    shPath.forEach(function (p, i) {
      if (i > 0) {
        var sep = document.createElement("span");
        sep.className = "sep";
        sep.textContent = "/";
        shDirCrumbs.appendChild(sep);
      }
      if (i === shPath.length - 1) {
        var cur = document.createElement("span");
        cur.className = "cur";
        cur.textContent = p.name;
        shDirCrumbs.appendChild(cur);
      } else {
        var b = document.createElement("button");
        b.type = "button";
        b.textContent = p.name;
        b.addEventListener("click", function () {
          // 回跳历史层：目标层加载成功后才截断面包屑，失败保持现状
          var target = shPath.slice(0, i + 1);
          shLoadDirs(p.cid, function () { shPath = target; shRenderCrumbs(); });
        });
        shDirCrumbs.appendChild(b);
      }
    });
  }

  function shSetDirStatus(mode, text) {
    // mode: "loading" | "err"（可重试） | "empty" | "none"
    if (mode === "none") { shDirStatus.style.display = "none"; shDirStatus.innerHTML = ""; return; }
    shDirStatus.style.display = "block";
    shDirStatus.innerHTML = "";
    var d = document.createElement("div");
    if (mode === "err") d.className = "err";
    d.textContent = text;
    shDirStatus.appendChild(d);
    if (mode === "err") {
      var rb = document.createElement("button");
      rb.type = "button";
      rb.className = "btn-ghost";
      rb.textContent = "重试";
      rb.addEventListener("click", function () {
        shLoadDirs(shLastTry.cid, shLastTry.onSuccess); // 重试最近失败的目标层
      });
      shDirStatus.appendChild(rb);
    }
  }

  function shRenderDirRows(dirs) {
    shDirListEl.innerHTML = "";
    if (!dirs.length) {
      shSetDirStatus("empty", "该目录下没有子文件夹，可直接点下方「选择当前目录」。");
      return;
    }
    shSetDirStatus("none");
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
      enter.addEventListener("click", function () { shEnterDir(cid, name); });
      var pick = document.createElement("button");
      pick.type = "button";
      pick.className = "btn-ghost dup-dir-pickbtn";
      pick.textContent = "选这个";
      pick.addEventListener("click", function () { shChooseDir(cid, name); });
      row.appendChild(enter);
      row.appendChild(pick);
      shDirListEl.appendChild(row);
    });
  }

  /* 进入下一层：仅当新层列表加载成功后才把它压入面包屑栈 */
  function shEnterDir(cid, name) {
    shLoadDirs(cid, function () {
      shPath.push({ cid: cid, name: name });
      shRenderCrumbs();
    });
  }

  // 拉取某目录下全部子文件夹（show_dir=1，分页取完；有 cid 无 fid 的条目即目录）
  function shLoadDirs(cid, onSuccess) {
    var seq = ++shReqSeq;
    shLastTry = { cid: cid, onSuccess: onSuccess || null };
    shDirListEl.innerHTML = "";
    shSetDirStatus("loading", "加载中…");
    var offset = 0, dirs = [];
    function page() {
      return window.fetchJson115("/api115/dup/list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // cur=1：只罗列当前目录（cid 生效）；cur=0 时 115 无视 cid 恒回根目录列表
        body: JSON.stringify({ cookie: mxResolveCk(), cid: cid, offset: offset, limit: 1150, show_dir: 1, cur: 1 })
      }).then(function (res) {
        if (seq !== shReqSeq) return; // 已切换到其它目录，丢弃过期响应
        if (!res || !res.state || !Array.isArray(res.data)) {
          throw new Error((res && (res.message || res.error)) || "115 返回失败");
        }
        if (shDirIdentityMismatch(res, cid)) {
          throw new Error("目录已不存在或已被移动（115 回退到了其它目录），请重新选择");
        }
        res.data.forEach(function (it) {
          if (it && it.cid !== undefined && it.fid === undefined) dirs.push(it);
        });
        var total = Number(res.count);
        // count 缺失/非法时退化为「取到满页(1150)即继续取」，保证大目录分页不漏
        var hasMore = res.data.length > 0 &&
          (isFinite(total) ? (offset + res.data.length < total)
                           : (res.data.length === 1150));
        if (hasMore) {
          offset += res.data.length;
          return page();
        }
        shRenderDirRows(dirs);
        if (onSuccess) onSuccess(); // 全部分页取完并渲染后，才算进入成功
      }).catch(function (e) {
        if (seq !== shReqSeq) return;
        shDirListEl.innerHTML = "";
        shSetDirStatus("err", "目录加载失败：" + e.message + "（可点重试）");
      });
    }
    return page();
  }

  function shChooseDir(cid, name) {
    mxCid = cid;
    mxDirName.textContent = name;
    shDirMaskEl.className = "";
    window.addLog("已选择保存目录：" + name, "info");
  }

  mxPickDirBtn.addEventListener("click", function () {
    if (!mxPrecheck()) return; // 未解锁 / 直连模式 / 未选 CK 均有提示
    shPath = [{ cid: "0", name: ROOT_NAME }];
    shRenderCrumbs();
    shDirMaskEl.className = "show";
    shLoadDirs("0");
  });
  shDirOkBtn.addEventListener("click", function () {
    var cur = shPath[shPath.length - 1];
    shChooseDir(cur.cid, cur.name);
  });
  shDirCancelBtn.addEventListener("click", function () {
    shDirMaskEl.className = "";
    shReqSeq++; // 取消后丢弃未完成的加载响应
  });
  shDirMaskEl.addEventListener("click", function (e) {
    if (e.target === shDirMaskEl) {
      shDirMaskEl.className = "";
      shReqSeq++;
    }
  });
  mxResetDirBtn.addEventListener("click", function () {
    mxCid = "0";
    mxDirName.textContent = ROOT_NAME;
    window.addLog("保存目录已重置为根目录", "info");
  });

  /* ---------- 转存（遍历所有分享 block，逐个串行提交） ---------- */
  // 在 block 头部追加转存结果标记（✅ 已转存 / ❌ 失败）
  function mxMarkBlock(bk, ok) {
    var tag = document.createElement("span");
    tag.style.fontWeight = "600";
    tag.style.color = ok ? "#3fb950" : "#f85149";
    tag.textContent = ok ? " ✅ 已转存" : " ❌ 失败";
    bk.headEl.appendChild(tag);
  }

  mxSaveBtn.addEventListener("click", function () {
    if (!mxPrecheck()) return;
    // 收集各 block 勾选的 id：全不勾的 block 跳过并提示；已转存成功的不重复提交
    var targets = [];
    mxBlocks.forEach(function (bk) {
      if (bk.done) return;
      var ids = [];
      bk.items.forEach(function (it) {
        if (!it.checkboxEl.disabled && it.checkboxEl.checked) ids.push(it.id);
      });
      if (ids.length) targets.push({ bk: bk, ids: ids });
      else window.addLog("分享「" + bk.title + "」未勾选任何条目，已跳过", "warn");
    });
    if (!targets.length) {
      window.addLog("请先勾选要转存的条目", "warn");
      return;
    }
    mxSaveBtn.disabled = true;
    mxClearBtn.disabled = true;
    var okN = 0, failN = 0, i = 0;
    function next() {
      if (i >= targets.length) {
        mxSaveBtn.disabled = false;
        mxClearBtn.disabled = false;
        window.addLog("分享转存完成：成功 " + okN + " 个分享 / 失败 " + failN + " 个",
          failN ? "warn" : "success");
        // 所有已解析分享均完成后再清空；失败或未勾选的分享继续留在页面供重试。
        if (!failN && !mxParseFailures && !mxHadUnknowns && !mxRunMagnetFailed &&
            mxBlocks.length && mxBlocks.every(function (bk) { return bk.done; })) {
          mxClearCompletedInput();
          window.addLog("分享转存已全部成功，链接、提取码和解析记录已清空", "info");
        }
        return;
      }
      var t = targets[i++], bk = t.bk, ids = t.ids;
      var newFolder = mxNewFolder.checked ? bk.title : "";
      window.addLog("开始转存「" + bk.title + "」" + ids.length + " 项到「" +
        mxDirName.textContent + "」" +
        (newFolder ? "（新建文件夹「" + newFolder + "」）" : "") + "...", "info");
      window.fetchJson115("/api115/share/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cookie: mxResolveCk(), share_code: bk.share_code,
          receive_code: bk.receive_code,
          file_ids: ids, cid: mxCid, new_folder: newFolder
        })
      }).then(function (res) {
        if (!res || !res.state) {
          failN++;
          mxMarkBlock(bk, false);
          window.addLog("「" + bk.title + "」转存失败：" +
            ((res && (res.error || res.error_msg || res.message)) || "115 返回失败"), "error");
        } else {
          okN++;
          bk.done = true;
          // 成功后禁用该 block 勾选框，防止误操作重复转存
          bk.items.forEach(function (it) { it.checkboxEl.disabled = true; });
          mxMarkBlock(bk, true);
          // _proxy_saved_cid / _proxy_created_folder 由代理注入，标记实际落点
          var where = mxDirName.textContent;
          if (res._proxy_created_folder) where += " / " + res._proxy_created_folder;
          window.addLog("「" + bk.title + "」转存成功：" + ids.length + " 项已保存到「" + where + "」" +
            (res._proxy_created_folder ? "（已新建文件夹「" + res._proxy_created_folder + "」）" : ""), "success");
        }
        next(); // 单个分享失败不中断，继续下一个
      }).catch(function (e) {
        failN++;
        mxMarkBlock(bk, false);
        window.addLog("「" + bk.title + "」转存异常：" + e.message, "error");
        next();
      });
    }
    next();
  });
})();
