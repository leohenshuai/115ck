/* ============ TMDB 视频重命名 ============ */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var ckSel = $("tmdbCkSel"), tokenEl = $("tmdbToken"), typeEl = $("tmdbType"),
      langEl = $("tmdbLang"), seasonEl = $("tmdbSeason"), targetEl = $("tmdbTarget"),
      rememberTokenEl = $("tmdbRememberToken"),
      movieTemplateEl = $("tmdbMovieTemplate"), movieCustomEl = $("tmdbMovieCustom"),
      tvTemplateEl = $("tmdbTvTemplate"), tvCustomEl = $("tmdbTvCustom"),
      movieToolsEl = $("tmdbMovieTools"), tvToolsEl = $("tmdbTvTools"),
      movieLiveEl = $("tmdbMovieLive"), tvLiveEl = $("tmdbTvLive"),
      templateSampleEl = $("tmdbTemplateSample"), generateTemplateBtn = $("tmdbGenerateTemplateBtn"),
      clearSampleBtn = $("tmdbClearSampleBtn"), sampleResultEl = $("tmdbSampleResult"),
      scanScopeEl = $("tmdbScanScope"), scopeHintEl = $("tmdbScopeHint"), previewBtn = $("tmdbPreviewBtn"),
      minSizeEnabledEl = $("tmdbMinSizeEnabled"), minSizeEl = $("tmdbMinSize"),
      minSizeValueEl = $("tmdbMinSizeValue"), allowIsoEl = $("tmdbAllowIso"),
      allowStrmEl = $("tmdbAllowStrm"), allowNonBlurayM2tsEl = $("tmdbAllowNonBlurayM2ts"),
      skipDotEl = $("tmdbSkipDot"), skipSampleEl = $("tmdbSkipSample"),
      cancelBtn = $("tmdbCancelBtn"), progressEl = $("tmdbProgress"),
      resultCard = $("tmdbResultCard"), summaryEl = $("tmdbSummary"),
      conflictBannerEl = $("tmdbConflictBanner"), conflictTextEl = $("tmdbConflictText"),
      conflictContinueBtn = $("tmdbConflictContinue"),
      itemsEl = $("tmdbItems"), renameBtn = $("tmdbRenameBtn"), discardBtn = $("tmdbDiscardBtn"),
      selectSafeBtn = $("tmdbSelectSafeBtn"), selectNoneBtn = $("tmdbSelectNoneBtn"),
      sourceDirsEl = $("tmdbSourceDirs"), pickDirBtn = $("tmdbPickDirBtn"),
      dirMask = $("tmdbDirMask"), dirCrumbs = $("tmdbDirCrumbs"),
      dirList = $("tmdbDirList"), dirStatus = $("tmdbDirStatus"),
      dirOkBtn = $("tmdbDirOkBtn"), dirCancelBtn = $("tmdbDirCancelBtn");
  var sourceDirs = [];
  var movieDir = null, tvDir = null, animeDir = null, pickerTarget = "source";
  var rules = [], pendingRuleDir = null, pendingKeywords = [];
  var lastBatchId = "";
  var renameEnabledEl = $("tmdbRenameEnabled"), moveEnabledEl = $("tmdbMoveEnabled"),
      includeSubtitlesEl = $("tmdbIncludeSubtitles"), subtitleKeepLanguageEl = $("tmdbSubtitleKeepLanguage"),
      subtitleKeepTypeEl = $("tmdbSubtitleKeepType"), manualPreviewEl = $("tmdbManualPreview"),
      movieDirNameEl = $("tmdbMovieDirName"),
      tvDirNameEl = $("tmdbTvDirName"), animeDirNameEl = $("tmdbAnimeDirName"),
      pickMovieDirBtn = $("tmdbPickMovieDirBtn"),
      pickTvDirBtn = $("tmdbPickTvDirBtn"), pickAnimeDirBtn = $("tmdbPickAnimeDirBtn"),
      movieFolderTemplateEl = $("tmdbMovieFolderTemplate"), movieFolderCustomEl = $("tmdbMovieFolderCustom"),
      tvFolderTemplateEl = $("tmdbTvFolderTemplate"), tvFolderCustomEl = $("tmdbTvFolderCustom"),
      seasonFolderTemplateEl = $("tmdbSeasonFolderTemplate"), seasonFolderCustomEl = $("tmdbSeasonFolderCustom"),
      movieFolderToolsEl = $("tmdbMovieFolderTools"), tvFolderToolsEl = $("tmdbTvFolderTools"),
      seasonFolderToolsEl = $("tmdbSeasonFolderTools"), movieFolderLiveEl = $("tmdbMovieFolderLive"),
      tvFolderLiveEl = $("tmdbTvFolderLive"), seasonFolderLiveEl = $("tmdbSeasonFolderLive"),
      folderSampleTypeEl = $("tmdbFolderSampleType"), folderTemplateSampleEl = $("tmdbFolderTemplateSample"),
      generateFolderTemplateBtn = $("tmdbGenerateFolderTemplateBtn"),
      clearFolderSampleBtn = $("tmdbClearFolderSampleBtn"), folderSampleResultEl = $("tmdbFolderSampleResult"),
      rulesListEl = $("tmdbRulesList"), ruleNameEl = $("tmdbRuleName"),
      rulePatternEl = $("tmdbRulePattern"), ruleDirNameEl = $("tmdbRuleDirName"),
      ruleKeywordEl = $("tmdbRuleKeyword"), ruleKwChipsEl = $("tmdbRuleKwChips"),
      addKeywordBtn = $("tmdbAddKeywordBtn"), ruleLiveEl = $("tmdbRuleLive"),
      pickRuleDirBtn = $("tmdbPickRuleDirBtn"), addRuleBtn = $("tmdbAddRuleBtn"),
      autoIntervalEl = $("tmdbAutoInterval"), customIntervalRowEl = $("tmdbCustomIntervalRow"),
      customIntervalValueEl = $("tmdbCustomIntervalValue"), customIntervalUnitEl = $("tmdbCustomIntervalUnit"),
      autoConfidenceEl = $("tmdbAutoConfidence"), autoEnabledEl = $("tmdbAutoEnabled"),
      watchEnabledEl = $("tmdbWatchEnabled"), watchStatusEl = $("tmdbWatchStatus"),
      autoUndoBtn = $("tmdbAutoUndoBtn"), undoBtn = $("tmdbUndoBtn"),
      autoCancelBtn = $("tmdbAutoCancelBtn"),
      autoStatusEl = $("tmdbAutoStatus"),
      notifyEnabledEl = $("tmdbNotifyEnabled"), notifyProviderEl = $("tmdbNotifyProvider"),
      notifyAppTokenEl = $("tmdbNotifyAppToken"), notifyUidEl = $("tmdbNotifyUid"),
      notifySptEl = $("tmdbNotifySpt"), notifyWebhookEl = $("tmdbNotifyWebhook"), notifyTestBtn = $("tmdbNotifyTestBtn"),
      notifyStatusEl = $("tmdbNotifyStatus"), wxPusherFieldsEl = $("tmdbWxPusherFields"),
      sptFieldsEl = $("tmdbSptFields"), wecomFieldsEl = $("tmdbWecomFields"),
      notifyStartEl = $("tmdbNotifyStart"),
      notifyProgressEl = $("tmdbNotifyProgress"), notifySuccessEl = $("tmdbNotifySuccess"),
      notifyErrorEl = $("tmdbNotifyError"), notifyAttentionEl = $("tmdbNotifyAttention"),
      notifySuccessModeEl = $("tmdbNotifySuccessMode"), notifyHealthEl = $("tmdbNotifyHealth"),
      notifyDailyEl = $("tmdbNotifyDaily"), notifyDailyTimeEl = $("tmdbNotifyDailyTime"),
      notifyDailyTimeRowEl = $("tmdbNotifyDailyTimeRow"), subtitleOptionsEl = $("tmdbSubtitleOptions"),
      notifySaveBtn = $("tmdbNotifySaveBtn"),
      notifyDailyBtn = $("tmdbNotifyDailyBtn"),
      failureCardEl = $("tmdbFailureCard"), failureCountEl = $("tmdbFailureCount"),
      failureListEl = $("tmdbFailureList"), failureRefreshBtn = $("tmdbFailureRefreshBtn"),
      failureClearBtn = $("tmdbFailureClearBtn");
  var pickerPath = [{ cid: "0", name: "我的网盘（根目录）" }];
  var pickerSeq = 0, scanSeq = 0, scanning = false, proposals = [], lastFilterStats = null;
  var activeScanJobId = "";
  var activePreviewJobId = "";
  var failureRecords = [], failureLoading = false;
  var directExecutePending = false;
  var targetConflictPaused = false, targetConflictHardBlocked = false;
  // 无预览模式把“扫描 → 识别 → 执行”视为同一个手动整理任务。
  var directManualTaskActive = false;
  var lastAutoNoticeRun = 0, taskToastTimer = null;
  var notifyBrowserSecrets = { app_token: "", uid: "", spt: "", webhook: "" };
  var notifyRecordSeen = {};
  var VIDEO_RE = /\.(?:mkv|mp4|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|webm|rmvb|rm|vob|strm|iso)$/i;
  var PREFS_KEY = "tmdb_rename_prefs_v1";

  function tmdbTokenValue() {
    // 不再内置 TMDB Key：未填写时返回空，由调用方提示去设置页填写。
    return tokenEl.value.trim();
  }

  function phoneTimeContext() {
    var zone = "";
    try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {}
    return { client_timezone: zone, client_utc_offset_minutes: -new Date().getTimezoneOffset(),
      client_time_ms: Date.now() };
  }

  function selectedTemplate(selectEl, customEl) {
    return selectEl.value === "custom" ? customEl.value.trim() : selectEl.value;
  }

  function notifyTask(message, level) {
    window.addLog(message, level || "success");
    var taskToast = $("toast");
    if (!taskToast) return;
    taskToast.textContent = message;
    taskToast.style.opacity = 1;
    if (taskToastTimer) clearTimeout(taskToastTimer);
    taskToastTimer = setTimeout(function () { taskToast.style.opacity = 0; }, 3200);
  }

  function notificationConfig() {
    return Object.assign({ enabled: notifyEnabledEl.checked, provider: notifyProviderEl.value,
      external_details: $("tmdbNotifyExternalDetails").checked,
      app_token: notifyAppTokenEl.value.trim(), uid: notifyUidEl.value.trim(),
      spt: notifySptEl.value.trim(), webhook: notifyWebhookEl.value.trim(),
      on_start: notifyStartEl.checked,
      on_progress: notifyProgressEl.checked, on_success: notifySuccessEl.checked,
      on_error: notifyErrorEl.checked, on_attention: notifyAttentionEl.checked,
      success_mode: notifySuccessModeEl.value, health_monitor: notifyHealthEl.checked,
      daily_report: notifyDailyEl.checked, daily_report_time: notifyDailyTimeEl.value || "20:00",
      stage_notice_version: 55 }, phoneTimeContext());
  }

  function applyNotificationConfig(config) {
    config = config || {};
    if (typeof config.enabled === "boolean") notifyEnabledEl.checked = config.enabled;
    if (config.provider) notifyProviderEl.value = config.provider;
    $("tmdbNotifyExternalDetails").checked = config.external_details === true;
    if (config.spt) notifySptEl.value = config.spt;
    if (config.app_token) notifyAppTokenEl.value = config.app_token;
    if (config.uid) notifyUidEl.value = config.uid;
    if (config.webhook) notifyWebhookEl.value = config.webhook;
    notifyStartEl.checked = !!config.on_start;
    notifyProgressEl.checked = !!config.on_progress;
    notifySuccessEl.checked = config.on_success !== false;
    notifyErrorEl.checked = config.on_error !== false;
    notifyAttentionEl.checked = config.on_attention !== false;
    // v58 起 digest 模式已移除；旧配置里的残留值按 "all"（每次成功都通知）处理。
    notifySuccessModeEl.value = (config.success_mode && config.success_mode !== "digest") ? config.success_mode : "all";
    notifyHealthEl.checked = config.health_monitor !== false;
    notifyDailyEl.checked = !!config.daily_report;
    notifyDailyTimeEl.value = /^\d{2}:\d{2}$/.test(config.daily_report_time || "")
      ? config.daily_report_time : String(config.daily_report_hour == null ? 20 : config.daily_report_hour).padStart(2, "0") + ":00";
    updateNotifyProviderUi();
    updateCompactSettingsUi();
  }

  /* ---------- 媒体库刷新（整批任务完成后触发） ---------- */
  function mediaHookConfig() {
    return { enabled: $("mediaHookEnabled").checked, url: $("mediaHookUrl").value.trim(),
      token: $("mediaHookToken").value.trim(), drive: $("mediaHookDrive").value.trim(),
      mount_prefix: $("mediaHookPrefix").value.trim(),
      notify_result: $("mediaHookNotify").checked };
  }

  function applyMediaHookConfig(config) {
    config = config || {};
    $("mediaHookEnabled").checked = !!config.enabled;
    $("mediaHookUrl").value = config.url || "";
    $("mediaHookToken").value = config.token || "";
    $("mediaHookDrive").value = config.drive || "";
    $("mediaHookPrefix").value = config.mount_prefix || "";
    $("mediaHookNotify").checked = config.notify_result !== false;
  }

  function loadMediaHookConfig() {
    return post("/api115/media_hook/config", { action: "load" }).then(function (res) {
      if (res && res.state) applyMediaHookConfig(res.hook);
    }).catch(function () {});
  }

  function saveMediaHookConfig(silent) {
    return post("/api115/media_hook/config", { action: "save", hook: mediaHookConfig() })
      .then(function (res) {
        if (!res || !res.state) throw new Error((res && (res.message || res.error)) || "保存失败");
        $("mediaHookStatus").textContent = "设置已保存到本机后端";
        if (!silent) window.addLog("媒体库刷新设置已保存", "success");
        return res;
      }).catch(function (e) {
        $("mediaHookStatus").textContent = "保存失败：" + e.message;
        window.addLog("媒体库刷新设置保存失败：" + e.message, "error");
      });
  }

  function reportMediaRefresh(hook) {
    if (!hook) return;
    if (hook.skipped) { window.addLog("媒体库刷新：" + (hook.message || "已跳过"), "info"); return; }
    (hook.results || []).forEach(function (r) {
      window.addLog((r.state ? "已通知媒体库刷新：" : "媒体库刷新失败：") + r.path +
        (r.state ? "" : "（" + (r.message || "未知错误") + "）"), r.state ? "success" : "warn");
    });
    $("mediaHookStatus").textContent = hook.message || "";
  }

  function aiConfig() {
    return { enabled: $("aiEnabled").checked, base_url: $("aiBaseUrl").value.trim(),
      api_key: $("aiApiKey").value.trim(), model: $("aiModel").value.trim(),
      min_confidence: parseFloat($("aiMinConf").value) || 0.7 };
  }
  function applyAiConfig(c) {
    c = c || {};
    $("aiEnabled").checked = !!c.enabled; $("aiBaseUrl").value = c.base_url || "";
    $("aiApiKey").value = c.api_key || ""; $("aiModel").value = c.model || "";
    $("aiMinConf").value = c.min_confidence || 0.7;
  }
  function loadAiConfig() {
    return post("/api115/ai/config", { action: "load" }).then(function (res) {
      if (res && res.state) applyAiConfig(res.ai);
    }).catch(function () {});
  }
  function saveAiConfig(silent) {
    return post("/api115/ai/config", { action: "save", ai: aiConfig() }).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "保存失败");
      applyAiConfig(res.ai);
      $("aiStatus").textContent = "设置已保存到本机后端";
      if (!silent) window.addLog("AI 辅助识别设置已保存", "success");
      return res;
    }).catch(function (e) {
      $("aiStatus").textContent = "保存失败：" + e.message;
      window.addLog("AI 辅助识别设置保存失败：" + e.message, "error");
      throw e;
    });
  }
  function testAi() {
    $("aiStatus").textContent = "正在测试（逐条调用 AI 并回 TMDB 校验，约需十几秒）...";
    $("aiTestResult").textContent = "";
    var samples = $("aiTestSamples").value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean);
    return saveAiConfig(true).then(function () {
      return post("/api115/ai/test", { samples: samples, tmdb_token: tmdbTokenValue() });
    }).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "测试失败");
      var names = { ok: "✅ 可用", low: "⚠️ 匹配度低", tmdb_miss: "❌ TMDB 无结果", ep_miss: "⚠️ 片名对但 TMDB 无此集", no_episode: "⚠️ 剧集但 AI 没给集号", ai_only: "⚠️ 未校验",
                    no_title: "❌ AI 未识别", fail: "❌ 失败" };
      var total = 0;
      res.results.forEach(function (r) { total += r.ms || 0; });
      $("aiStatus").textContent = "模型 " + res.model + "：" + res.ok + "/" + res.total + " 条识别并通过 TMDB 校验，平均 " +
        Math.round(total / Math.max(res.total, 1)) + " 毫秒/条" +
        (res.ok === res.total ? "。结论：可用" : (res.ok * 2 >= res.total ? "。结论：基本可用" : "。结论：效果差，建议换模型"));
      var box = $("aiTestResult"); box.textContent = "";
      res.results.forEach(function (r) {
        var d = document.createElement("div"); d.className = "tmdb-filter-note"; d.style.margin = "6px 0";
        var ai = r.ai || {}, tm = r.tmdb || {};
        var lines = [(names[r.verdict] || r.verdict) + "  " + r.ms + "ms", "文件名：" + r.sample];
        if (r.ai) lines.push("AI：" + (ai.title || "（空）") + (ai.year ? " (" + ai.year + ")" : "") + " / " + ai.type +
          (ai.episode != null ? " / S" + (ai.season == null ? "?" : ai.season) + "E" + ai.episode : "") + " / 自评 " + ai.confidence);
        if (r.tmdb) lines.push("TMDB：" + tm.title + " (" + tm.year + ") id " + tm.id + " / 匹配度 " + tm.score);
        var ec = r.episode_check;
        if (ec) {
          if (ec.found === true) lines.push("季集校验：S" + ec.season + "E" + ec.episode + " 存在，集名「" + (ec.episode_title || "无") + "」" +
            (ec.season_guessed ? "（AI 没给季，按第 1 季校验）" : ""));
          else if (ec.found === false) lines.push("季集校验：TMDB 第 " + ec.season + " 季共 " + ec.season_episodes + " 集，没有第 " + ec.episode + " 集" +
            (ec.season_guessed ? "（AI 没给季，按第 1 季校验，可能季不对）" : ""));
          else lines.push("季集校验失败：" + (ec.error || ""));
        }
        if (r.verdict === "no_episode") lines.push("文件名里没有集号，实际整理时会转人工确认");
        if (r.error) lines.push("原因：" + r.error);
        if (r.verdict === "fail" && r.raw) lines.push("模型原文：" + r.raw);
        lines.forEach(function (l) { var p = document.createElement("div"); p.textContent = l; d.appendChild(p); });
        box.appendChild(d);
      });
    }).catch(function (e) {
      $("aiStatus").textContent = "测试失败：" + e.message;
    });
  }

  function testMediaRefresh() {
    var testPath = $("mediaHookPrefix").value.trim() ||
      (movieDir && movieDir.path) || (tvDir && tvDir.path) || "/";
    $("mediaHookStatus").textContent = "正在测试...";
    return saveMediaHookConfig(true).then(function () {
      return post("/api115/media_hook/refresh", { paths: [testPath] });
    }).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "刷新请求失败");
      reportMediaRefresh(res);
      $("mediaHookStatus").textContent = "测试成功：" + (res.message || testPath);
    }).catch(function (e) {
      $("mediaHookStatus").textContent = "测试失败：" + e.message;
      window.addLog("媒体库刷新测试失败：" + e.message, "error");
    });
  }

  function loadNotificationConfig() {
    return post("/api115/notify/config", { action: "load" }).then(function (res) {
      if (res && res.state) applyNotificationConfig(res.notify);
      // v55 一次性迁移：旧版本把开始/进度默认关闭，升级后自动开启一次。
      var migrated = false;
      try { migrated = localStorage.getItem("tmdb_notify_stage_v55") === "1"; } catch (e) {}
      if (!migrated) {
        notifyStartEl.checked = true; notifyProgressEl.checked = true;
        try { localStorage.setItem("tmdb_notify_stage_v55", "1"); } catch (e) {}
        savePrefs();
        return post("/api115/notify/config", { action: "save", notify: notificationConfig() });
      }
    }).catch(function () {});
  }

  function escNotice(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }

  function refreshNotificationRecords() {
    // Pyto 的本地 HTTP 服务一次只处理一个请求。目录扫描占用连接时暂停轮询，
    // 避免浏览器把排队超时误报成“读取通知发送记录失败”。
    if (scanning) return Promise.resolve();
    return post("/api115/notify/records", { limit: 100, days: 1 }).then(function (res) {
      var records = (res && res.records) || [];
      var names = {pending:"等待发送",retrying:"等待重试",submitted:"已提交",failed:"最终失败",cancelled:"已取消"};
      records.slice().reverse().forEach(function (r) {
        var fingerprint = String(r.id || "") + ":" + String(r.status || "") + ":" + String(r.retry_count || 0);
        if (notifyRecordSeen[fingerprint]) return;
        notifyRecordSeen[fingerprint] = 1;
        var timeText = new Date(Number(r.created_at) * 1000).toLocaleString();
        window.addLog("通知记录：" + timeText + " · " + r.title + " · " + (names[r.status] || r.status) +
          (r.retry_count ? " · 重试 " + r.retry_count + " 次" : "") + (r.last_error ? " · " + r.last_error : ""),
          r.status === "failed" ? "error" : (r.status === "retrying" ? "warn" : "info"));
      });
    }).catch(function (e) { window.addLog("读取通知发送记录失败：" + e.message, "error"); });
  }

  function sendRemoteTaskNotice(stage, title, content) {
    var config = notificationConfig();
    if (!config.enabled) return Promise.resolve({ state: 1, skipped: true });
    return post("/api115/notify/send", { notify: config, stage: stage,
      title: title, content: content }).catch(function (e) {
        window.addLog("微信通知失败：" + e.message, "warn");
        return { state: 0, message: e.message };
      });
  }

  function recordTaskStats(mode, stats, startedAt) {
    if (!(window.getMode && window.getMode() === "proxy")) return Promise.resolve();
    return post("/api115/notify/task-run", { mode: mode, stats: stats || {},
      duration_seconds: Math.max(0, (Date.now() - Number(startedAt || Date.now())) / 1000) })
      .catch(function () {});
  }

  function updateNotifyProviderUi() {
   if (notifyProviderEl.value === "system") {
     sptFieldsEl.style.display = "none"; wxPusherFieldsEl.style.display = "none"; wecomFieldsEl.style.display = "none";
     return;
   }
    var provider = notifyProviderEl.value;
    sptFieldsEl.style.display = provider === "spt" ? "" : "none";
    wxPusherFieldsEl.style.display = provider === "wxpusher" ? "" : "none";
    wecomFieldsEl.style.display = provider === "wecom" ? "" : "none";
  }

  function updateCompactSettingsUi() {
    var subtitleOn = includeSubtitlesEl.checked;
    subtitleOptionsEl.style.opacity = subtitleOn ? "1" : ".46";
    subtitleOptionsEl.style.pointerEvents = subtitleOn ? "" : "none";
    subtitleKeepLanguageEl.disabled = !subtitleOn;
    subtitleKeepTypeEl.disabled = !subtitleOn;
    var dailyOn = notifyDailyEl.checked;
    notifyDailyTimeRowEl.style.opacity = dailyOn ? "1" : ".46";
    notifyDailyTimeEl.disabled = !dailyOn;
  }

  function updateManualPreviewUi() {
    previewBtn.textContent = manualPreviewEl.checked ? "扫描并生成预览" : "扫描并立即整理";
  }

  function newTask(mode) {
    var random = Math.random().toString(16).slice(2, 8);
    return { id: "X53-" + random, mode: mode, time: Date.now(), events: [] };
  }

  function addTaskEvent(task, name, detail, ok) {
    task.events.push({ name: name, detail: detail || "", ok: ok !== false, time: Date.now() });
  }

  function detailedTaskNotice(summary, task) {
    var events = (task && task.events) || [];
    var lines = [summary, "", "具体事件："];
    var included = 0;
    for (var i = 0; i < events.length; i++) {
      var event = events[i];
      var detail = String(event.detail || "").trim();
      var block = (event.ok ? "✅ " : "❌ ") + event.name + (detail ? "\n" + detail : "");
      if ((lines.join("\n").length + block.length + 20) > 3600) break;
      lines.push(block); included++;
    }
    if (!events.length) lines.push("无文件变更");
    if (included < events.length) lines.push("另外还有 " + (events.length - included) + " 条事件，请在状态日志中查看。 ");
    return lines.join("\n");
  }

  function clearRenamePreview() {
    proposals = [];
    lastFilterStats = null;
    itemsEl.innerHTML = "";
    summaryEl.textContent = "";
    resultCard.style.display = "none";
    updateRenameButton();
  }

  function toggleCustomTemplate(selectEl, customEl) {
    var custom = selectEl.value === "custom";
    customEl.style.display = custom ? "block" : "none";
    (customEl === movieCustomEl ? movieToolsEl : tvToolsEl).style.display = custom ? "block" : "none";
    updateTemplateExamples();
  }

  function toggleFolderTemplate(selectEl, customEl) {
    var custom = selectEl.value === "custom";
    customEl.style.display = custom ? "block" : "none";
    var tools = customEl === movieFolderCustomEl ? movieFolderToolsEl :
      (customEl === tvFolderCustomEl ? tvFolderToolsEl : seasonFolderToolsEl);
    tools.style.display = custom ? "block" : "none";
    updateFolderExamples();
  }

  function renderTemplatePreview(template, values) {
    var replacements = [];
    var rendered = String(template || "").replace(/\{(title|original_title|year|tmdb_id|season|episode|episode_title|original)(?::0?(\d+))?\}/g,
      function (_, key, width) {
        var value = String(values[key] || "");
        if (width) value = value.padStart(Number(width), "0");
        var token = "\ue000" + replacements.length + "\ue001";
        replacements.push([token, value]); return token;
      });
    rendered = rendered.replace(/\{\{/g, "{").replace(/\}\}/g, "}");
    replacements.forEach(function (pair) { rendered = rendered.replace(pair[0], pair[1]); });
    return rendered;
  }

  function updateFolderExamples() {
    if (!movieFolderLiveEl || !tvFolderLiveEl || !seasonFolderLiveEl) return;
    function example(selectEl, customEl, values) {
      return renderTemplatePreview(selectedTemplate(selectEl, customEl), values);
    }
    movieFolderLiveEl.textContent = "效果预览：" + example(movieFolderTemplateEl, movieFolderCustomEl,
      { title: "示例电影", original_title: "Example Movie", year: "2026", tmdb_id: "12345" });
    tvFolderLiveEl.textContent = "效果预览：" + example(tvFolderTemplateEl, tvFolderCustomEl,
      { title: "示例剧名", original_title: "Example Show", year: "2026", tmdb_id: "12345" });
    seasonFolderLiveEl.textContent = "效果预览：" + example(seasonFolderTemplateEl, seasonFolderCustomEl,
      { season: "1" });
  }

  function updateIntervalUi() {
    customIntervalRowEl.style.display = autoIntervalEl.value === "custom" ? "" : "none";
  }

  function autoIntervalMinutes() {
    if (autoIntervalEl.value !== "custom") return Number(autoIntervalEl.value) || 360;
    var value = Math.max(1, Number(customIntervalValueEl.value) || 1);
    var factor = customIntervalUnitEl.value === "days" ? 1440 : (customIntervalUnitEl.value === "hours" ? 60 : 1);
    return Math.round(value * factor);
  }

  function validateAutoInterval() {
    var minutes = autoIntervalMinutes();
    if (minutes < 1 || minutes > 10080) {
      window.addLog("自动扫描间隔需在 1 分钟到 7 天之间", "warn");
      return false;
    }
    return true;
  }

  function friendlyTemplateExample(template, isTv) {
    var values = { title: isTv ? "示例剧名" : "示例电影", original_title: "Original Title", year: "2026", tmdb_id: "12345", season: "01", episode: "02", episode_title: "示例集名", original: "原文件名" };
    return renderTemplatePreview(template, values) + ".mkv";
  }

  function updateTemplateExamples() {
    if (!movieLiveEl || !tvLiveEl) return;
    movieLiveEl.textContent = "效果预览：" + friendlyTemplateExample(movieCustomEl.value, false);
    tvLiveEl.textContent = "效果预览：" + friendlyTemplateExample(tvCustomEl.value, true);
  }

  function insertTemplateToken(input, token) {
    var start = typeof input.selectionStart === "number" ? input.selectionStart : input.value.length;
    var end = typeof input.selectionEnd === "number" ? input.selectionEnd : start;
    input.value = input.value.slice(0, start) + token + input.value.slice(end);
    var next = start + token.length; input.focus(); input.setSelectionRange(next, next);
    updateTemplateExamples(); updateFolderExamples(); savePrefs();
  }

  function inferTemplateFromSample(sample, mediaType) {
    var name = String(sample || "").trim().replace(/\.(?:mkv|mp4|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|webm|rmvb|rm|vob|strm|iso)$/i, "");
    if (!name) throw new Error("请先输入一个样例文件名");
    var tokens = [];
    function mark(value) { var key = "\u0001" + tokens.length + "\u0002"; tokens.push(value); return key; }
    name = name.replace(/(\[tmdbid-|\btmdb(?:id)?[ ._-]*)(\d+)(\])?/ig, function (all, prefix, id, close) {
      return mark(prefix + "{tmdb_id}" + (close || ""));
    });
    name = name.replace(/\b(?:19|20|21)\d{2}\b/g, function () { return mark("{year}"); });
    var episodeMark = "";
    if (mediaType === "tv") {
      name = name.replace(/\bS\d{1,2}E\d{1,3}\b/i, function () { episodeMark = mark("S{season:02}E{episode:02}"); return episodeMark; });
      if (!episodeMark) name = name.replace(/\b\d{1,2}x\d{1,3}\b/i, function () { episodeMark = mark("{season:02}x{episode:02}"); return episodeMark; });
    }
    if (mediaType === "tv" && episodeMark) {
      var pos = name.indexOf(episodeMark), left = name.slice(0, pos), right = name.slice(pos + episodeMark.length);
      var titleMatch = left.match(/^\s*(.*?[^\s._\-[(])(?=\s*(?:\u0001|[([._-]|$))/);
      if (titleMatch && titleMatch[1].trim()) left = left.replace(titleMatch[1], mark("{title}"));
      var rightHead = right.split("\u0001")[0], episodeText = rightHead.replace(/^[\s._-]+|[\s._-]+$/g, "");
      if (episodeText) right = right.replace(episodeText, mark("{episode_title}"));
      name = left + episodeMark + right;
    } else {
      var titleMatchMovie = name.match(/^\s*(.*?[^\s._\-[(])(?=\s*(?:\u0001|[([._-]|$))/);
      if (titleMatchMovie && titleMatchMovie[1].trim()) name = name.replace(titleMatchMovie[1], mark("{title}"));
    }
    name = name.replace(/\{/g, "{{").replace(/\}/g, "}}");
    tokens.forEach(function (value, i) { name = name.replace("\u0001" + i + "\u0002", value); });
    if (name.indexOf("{title}") < 0) throw new Error("未能识别标题，请把片名或剧名放在样例开头");
    return name.trim();
  }

  function generateTemplateFromSample() {
    try {
      var inferredType = typeEl.value === "auto"
        ? (/\bS\d{1,2}E\d{1,3}\b|\b\d{1,2}x\d{1,3}\b/i.test(templateSampleEl.value) ? "tv" : "movie")
        : (typeEl.value === "anime" ? "tv" : typeEl.value);
      var template = inferTemplateFromSample(templateSampleEl.value, inferredType);
      var selectEl = inferredType === "movie" ? movieTemplateEl : tvTemplateEl;
      var customEl = inferredType === "movie" ? movieCustomEl : tvCustomEl;
      selectEl.value = "custom"; customEl.value = template; toggleCustomTemplate(selectEl, customEl);
      sampleResultEl.textContent = "已生成并选用“" + (inferredType === "movie" ? "电影" :
        (typeEl.value === "anime" ? "动漫（剧集）" : "剧集")) + "”模板：" + template;
      sampleResultEl.style.color = "#3fb950"; savePrefs();
    } catch (e) { sampleResultEl.textContent = e.message; sampleResultEl.style.color = "#f85149"; }
  }

  function inferFolderTemplateFromSample(sample, folderType) {
    var name = String(sample || "").trim().replace(/^[/\\]+|[/\\]+$/g, "");
    if (!name) throw new Error("请先输入一个样例文件夹名称");
    if (folderType === "season") {
      var hit = name.match(/^(.*?)(\d{1,3})(.*?)$/);
      if (!hit) throw new Error("未识别到季数，例如可输入 Season 01、第1季或 S01");
      var padded = hit[2].length > 1 && hit[2].charAt(0) === "0";
      return hit[1] + (padded ? "{season:02}" : "{season}") + hit[3];
    }
    var tokens = [];
    function mark(value) { var key = "\u0001" + tokens.length + "\u0002"; tokens.push(value); return key; }
    name = name.replace(/(\[tmdbid-|\btmdb(?:id)?[ ._-]*)(\d+)(\])?/ig, function (all, prefix, id, close) {
      return mark(prefix + "{tmdb_id}" + (close || ""));
    });
    name = name.replace(/\b(?:19|20|21)\d{2}\b/g, function () { return mark("{year}"); });
    var firstMark = name.indexOf("\u0001");
    var titlePart = firstMark >= 0 ? name.slice(0, firstMark) : name;
    var title = titlePart.replace(/[\s._\-([\]]+$/g, "").trim();
    if (!title) throw new Error("未能识别标题，请把片名或剧名放在样例开头");
    name = name.replace(title, mark("{title}"));
    name = name.replace(/\{/g, "{{").replace(/\}/g, "}}");
    tokens.forEach(function (value, i) { name = name.replace("\u0001" + i + "\u0002", value); });
    return name.trim();
  }

  function generateFolderTemplateFromSample() {
    try {
      var folderType = folderSampleTypeEl.value;
      var template = inferFolderTemplateFromSample(folderTemplateSampleEl.value, folderType);
      var selectEl = folderType === "movie" ? movieFolderTemplateEl :
        (folderType === "tv" ? tvFolderTemplateEl : seasonFolderTemplateEl);
      var customEl = folderType === "movie" ? movieFolderCustomEl :
        (folderType === "tv" ? tvFolderCustomEl : seasonFolderCustomEl);
      selectEl.value = "custom"; customEl.value = template;
      toggleFolderTemplate(selectEl, customEl);
      folderSampleResultEl.textContent = "已生成并使用模板：" + template;
      folderSampleResultEl.style.color = "#3fb950"; savePrefs();
    } catch (e) {
      folderSampleResultEl.textContent = e.message; folderSampleResultEl.style.color = "#f85149";
    }
  }

  function updateMinSizeUi() {
    var mb = Number(minSizeEl.value) || 0;
    minSizeEl.disabled = !minSizeEnabledEl.checked;
    minSizeValueEl.textContent = minSizeEnabledEl.checked ? ("小于 " + mb + "MB") : "不限制";
    minSizeValueEl.style.color = minSizeEnabledEl.checked ? "#4c8dff" : "#7d8590";
  }

  function updateScopeHint() {
    scopeHintEl.textContent = scanScopeEl.value === "current"
      ? "只扫描所选目录当前层的视频文件（mkv / mp4 / avi / ts / m2ts / wmv / mov / flv / rmvb / rm / iso / mpg / mpeg / vob / webm / m4v，及启用后的 strm），不下载内容、不进入子目录。"
      : "扫描所选目录及其全部子目录中的视频文件，只读取文件名、路径与大小，不下载视频内容。";
  }

  function savePrefs() {
    try {
      function backupSecret(value, key) {
        value = String(value || "");
        if (value && value.indexOf("•") < 0) notifyBrowserSecrets[key] = value;
        return notifyBrowserSecrets[key] || value;
      }
      localStorage.setItem(PREFS_KEY, JSON.stringify({
        type: typeEl.value, language: langEl.value, season: seasonEl.value,
        rememberToken: rememberTokenEl.checked,
        scanScope: scanScopeEl.value, recursive: scanScopeEl.value === "recursive",
        movieTemplate: movieTemplateEl.value,
        movieCustom: movieCustomEl.value, tvTemplate: tvTemplateEl.value,
        tvCustom: tvCustomEl.value, minSizeEnabled: minSizeEnabledEl.checked,
        minSize: minSizeEl.value, allowIso: allowIsoEl.checked, allowStrm: allowStrmEl.checked,
        allowNonBlurayM2ts: allowNonBlurayM2tsEl.checked,
        skipDot: skipDotEl.checked, skipSample: skipSampleEl.checked,
        renameEnabled: renameEnabledEl.checked, moveEnabled: moveEnabledEl.checked,
        includeSubtitles: includeSubtitlesEl.checked,
        manualPreview: manualPreviewEl.checked,
        subtitleKeepLanguage: subtitleKeepLanguageEl.checked, subtitleKeepType: subtitleKeepTypeEl.checked,
        movieDir: movieDir, tvDir: tvDir,
        animeDir: animeDir, sourceDirs: sourceDirs, rules: rules,
        movieFolderTemplate: movieFolderTemplateEl.value, movieFolderCustom: movieFolderCustomEl.value,
        tvFolderTemplate: tvFolderTemplateEl.value, tvFolderCustom: tvFolderCustomEl.value,
        seasonFolderTemplate: seasonFolderTemplateEl.value, seasonFolderCustom: seasonFolderCustomEl.value,
        autoInterval: autoIntervalEl.value, customIntervalValue: customIntervalValueEl.value,
        customIntervalUnit: customIntervalUnitEl.value, autoConfidence: autoConfidenceEl.value,
        autoEnabled: autoEnabledEl.checked, watchEnabled: watchEnabledEl.checked,
        notifyEnabled: notifyEnabledEl.checked,
        notifyProvider: notifyProviderEl.value,
        notifyBrowserSecretsSaved: true
      }));
    } catch (e) { /* localStorage 不可用时只影响偏好保存 */ }
    saveSecretsEncrypted(backupSecret);
  }

  /* 凭证（TMDB token、通知密钥）只以加密形式落盘；未解锁时不写、也不会写明文。 */
  var secretsSaveTimer = null;
  function saveSecretsEncrypted(backupSecret) {
    var payload = {
      tmdbToken: rememberTokenEl.checked ? tmdbTokenValue() : "",
      notifyAppToken: backupSecret(notifyAppTokenEl.value, "app_token"),
      notifyUid: backupSecret(notifyUidEl.value, "uid"),
      notifySpt: backupSecret(notifySptEl.value, "spt"),
      notifyWebhook: backupSecret(notifyWebhookEl.value, "webhook")
    };
    if (!(window.ckVault && window.ckVault.isUnlocked())) return;
    clearTimeout(secretsSaveTimer);
    secretsSaveTimer = setTimeout(function () {
      window.ckVault.setSecrets(payload).catch(function () {});
    }, 300);
  }

  // 解锁后从加密存储恢复凭证；同时迁移旧版明文偏好里的凭证并就地清除。
  window.secretsUnlocked = function () {
    var legacy = {};
    try {
      var prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      ["tmdbToken", "notifyAppToken", "notifyUid", "notifySpt", "notifyWebhook"].forEach(function (k) {
        if (prefs[k]) legacy[k] = String(prefs[k]);
        delete prefs[k];
      });
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch (e) {}
    window.ckVault.getSecrets().then(function (stored) {
      var merged = Object.assign({}, legacy, stored);
      // 用户保存过的 token 优先；只有输入框为空或仍是页面自带的默认值时才覆盖，
      // 避免覆盖用户刚在本次会话里手动输入的内容。
      if (merged.tmdbToken && rememberTokenEl.checked &&
          (!tokenEl.value || tokenEl.value === tokenEl.defaultValue)) tokenEl.value = String(merged.tmdbToken);
      notifyBrowserSecrets.app_token = String(merged.notifyAppToken || "");
      notifyBrowserSecrets.uid = String(merged.notifyUid || "");
      notifyBrowserSecrets.spt = String(merged.notifySpt || "");
      notifyBrowserSecrets.webhook = String(merged.notifyWebhook || "");
      if (merged.notifyAppToken && !notifyAppTokenEl.value) notifyAppTokenEl.value = String(merged.notifyAppToken);
      if (merged.notifyUid && !notifyUidEl.value) notifyUidEl.value = String(merged.notifyUid);
      if (merged.notifySpt && !notifySptEl.value) notifySptEl.value = String(merged.notifySpt);
      if (merged.notifyWebhook && !notifyWebhookEl.value) notifyWebhookEl.value = String(merged.notifyWebhook);
      if (Object.keys(legacy).length) saveSecretsEncrypted(function (v, k) { return v; });
      if (typeof updateNotifyProviderUi === "function") updateNotifyProviderUi();
    });
  };
  // 锁定时清掉内存与输入框里的凭证，避免锁屏后仍可读。
  window.secretsLocked = function () {
    notifyBrowserSecrets.app_token = notifyBrowserSecrets.uid = notifyBrowserSecrets.spt =
      notifyBrowserSecrets.webhook = "";
    [notifyAppTokenEl, notifyUidEl, notifySptEl, notifyWebhookEl].forEach(function (el) { el.value = ""; });
    if (rememberTokenEl.checked) tokenEl.value = "";
  };

  function loadPrefs() {
    try {
      var prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      function setValue(el, value) { if (value !== undefined && value !== null) el.value = String(value); }
      function setCheck(el, value) { if (typeof value === "boolean") el.checked = value; }
      setValue(typeEl, prefs.type); setValue(langEl, prefs.language); setValue(seasonEl, prefs.season);
      setCheck(rememberTokenEl, prefs.rememberToken);
      if (prefs.scanScope) setValue(scanScopeEl, prefs.scanScope);
      else if (typeof prefs.recursive === "boolean") scanScopeEl.value = prefs.recursive ? "recursive" : "current";
      setValue(movieTemplateEl, prefs.movieTemplate);
      setValue(movieCustomEl, prefs.movieCustom); setValue(tvTemplateEl, prefs.tvTemplate);
      setValue(tvCustomEl, prefs.tvCustom); setCheck(minSizeEnabledEl, prefs.minSizeEnabled);
      setValue(minSizeEl, prefs.minSize); setCheck(allowIsoEl, prefs.allowIso);
      setCheck(allowStrmEl, prefs.allowStrm); setCheck(allowNonBlurayM2tsEl, prefs.allowNonBlurayM2ts);
      setCheck(skipDotEl, prefs.skipDot); setCheck(skipSampleEl, prefs.skipSample);
      setCheck(renameEnabledEl, prefs.renameEnabled); setCheck(moveEnabledEl, prefs.moveEnabled);
      setCheck(includeSubtitlesEl, prefs.includeSubtitles);
      setCheck(manualPreviewEl, prefs.manualPreview);
      setCheck(subtitleKeepLanguageEl, prefs.subtitleKeepLanguage);
      setCheck(subtitleKeepTypeEl, prefs.subtitleKeepType);
      movieDir = prefs.movieDir || null; tvDir = prefs.tvDir || null;
      setCheck(notifyEnabledEl, prefs.notifyEnabled); setValue(notifyProviderEl, prefs.notifyProvider);
      updateNotifyProviderUi();
      animeDir = prefs.animeDir || null;
      if (Array.isArray(prefs.sourceDirs)) {
        prefs.sourceDirs.forEach(function (dir) {
          if (dir && dir.cid && !sourceDirs.some(function (x) { return String(x.cid) === String(dir.cid); }))
            sourceDirs.push({ cid: String(dir.cid), name: String(dir.name || ""), path: String(dir.path || "/") });
        });
      }
      if (Array.isArray(prefs.rules)) {
        prefs.rules.forEach(function (rule) {
          if (!rule || !rule.dir || !rule.dir.cid) return;
          var keywords = Array.isArray(rule.keywords)
            ? rule.keywords.map(function (k) { return String(k || "").trim(); }).filter(Boolean) : null;
          var pattern = String(rule.pattern || "");
          // 兼容 v27 旧格式：纯文本 pattern 自动拆成关键词标签；/正则/ 保留为高级模式。
          if (!keywords) {
            if (pattern.length >= 2 && pattern.charAt(0) === "/" && pattern.charAt(pattern.length - 1) === "/") {
              keywords = [];
            } else {
              keywords = pattern.split("|").map(function (k) { return k.trim(); }).filter(Boolean);
            }
          }
          if (!keywords.length && !pattern) return;
          if (!pattern && keywords.length) pattern = keywords.join("|");
          rules.push({ name: String(rule.name || ""), keywords: keywords, pattern: pattern,
            dir: { cid: String(rule.dir.cid), path: String(rule.dir.path || "/") },
            enabled: rule.enabled !== false });
        });
      }
      setValue(movieFolderTemplateEl, prefs.movieFolderTemplate); setValue(movieFolderCustomEl, prefs.movieFolderCustom);
      setValue(tvFolderTemplateEl, prefs.tvFolderTemplate); setValue(tvFolderCustomEl, prefs.tvFolderCustom);
      setValue(seasonFolderTemplateEl, prefs.seasonFolderTemplate); setValue(seasonFolderCustomEl, prefs.seasonFolderCustom);
      setValue(autoIntervalEl, prefs.autoInterval); setValue(customIntervalValueEl, prefs.customIntervalValue);
      setValue(customIntervalUnitEl, prefs.customIntervalUnit); setValue(autoConfidenceEl, prefs.autoConfidence);
      setCheck(watchEnabledEl, prefs.watchEnabled);
      if (movieDir) movieDirNameEl.textContent = "📁 " + movieDir.path;
      if (tvDir) tvDirNameEl.textContent = "📁 " + tvDir.path;
      if (animeDir) animeDirNameEl.textContent = "📁 " + animeDir.path;
      renderSourceDirs(); renderRules();
    } catch (e) { /* 忽略旧版或损坏偏好 */ }
    toggleCustomTemplate(movieTemplateEl, movieCustomEl);
    toggleCustomTemplate(tvTemplateEl, tvCustomEl);
    toggleFolderTemplate(movieFolderTemplateEl, movieFolderCustomEl);
    toggleFolderTemplate(tvFolderTemplateEl, tvFolderCustomEl);
    toggleFolderTemplate(seasonFolderTemplateEl, seasonFolderCustomEl);
    updateIntervalUi();
    updateMinSizeUi();
    updateScopeHint();
    updateCompactSettingsUi();
    updateManualPreviewUi();
    seasonEl.disabled = typeEl.value === "movie";
    // iOS Safari 可能出于安全策略清空 HTML 预设的 password 值，运行时重新回填。
    tmdbTokenValue();
  }

  [typeEl, langEl, seasonEl, scanScopeEl, movieTemplateEl, movieCustomEl,
   tvTemplateEl, tvCustomEl, minSizeEnabledEl, minSizeEl, allowIsoEl,
   allowStrmEl, allowNonBlurayM2tsEl, skipDotEl, skipSampleEl].forEach(function (el) {
    el.addEventListener("change", savePrefs);
  });
  [renameEnabledEl, moveEnabledEl, includeSubtitlesEl, subtitleKeepLanguageEl, subtitleKeepTypeEl, manualPreviewEl,
   rememberTokenEl, autoIntervalEl, customIntervalValueEl, customIntervalUnitEl,
   autoConfidenceEl, movieFolderTemplateEl, movieFolderCustomEl, tvFolderTemplateEl,
   tvFolderCustomEl, seasonFolderTemplateEl, seasonFolderCustomEl].forEach(function (el) { el.addEventListener("change", savePrefs); });
  includeSubtitlesEl.addEventListener("change", updateCompactSettingsUi);
  manualPreviewEl.addEventListener("change", function () { updateManualPreviewUi(); savePrefs(); });
  tokenEl.addEventListener("change", savePrefs);
  rememberTokenEl.addEventListener("change", savePrefs);
  autoIntervalEl.addEventListener("change", function () {
    updateIntervalUi(); scheduleAutoIntervalSync();
  });
  customIntervalValueEl.addEventListener("input", scheduleAutoIntervalSync);
  customIntervalUnitEl.addEventListener("change", scheduleAutoIntervalSync);
  [[movieFolderTemplateEl, movieFolderCustomEl], [tvFolderTemplateEl, tvFolderCustomEl],
   [seasonFolderTemplateEl, seasonFolderCustomEl]].forEach(function (pair) {
    pair[0].addEventListener("change", function () { toggleFolderTemplate(pair[0], pair[1]); });
    pair[1].addEventListener("input", updateFolderExamples);
  });
  movieTemplateEl.addEventListener("change", function () { toggleCustomTemplate(movieTemplateEl, movieCustomEl); });
  tvTemplateEl.addEventListener("change", function () { toggleCustomTemplate(tvTemplateEl, tvCustomEl); });
  movieCustomEl.addEventListener("input", updateTemplateExamples);
  tvCustomEl.addEventListener("input", updateTemplateExamples);
  document.querySelectorAll(".tmdb-token").forEach(function (button) {
    button.addEventListener("click", function () { insertTemplateToken($(button.dataset.target), button.dataset.token); });
  });
  minSizeEnabledEl.addEventListener("change", updateMinSizeUi);
  minSizeEl.addEventListener("input", updateMinSizeUi);
  scanScopeEl.addEventListener("change", updateScopeHint);

  function refreshCk() {
    var prev = ckSel.value;
    ckSel.innerHTML = "";
    var list = (window.ckVault && window.ckVault.isUnlocked() && window.ckGetList)
      ? window.ckGetList() : [];
    if (!list.length) {
      var empty = document.createElement("option");
      empty.value = "";
      empty.textContent = (window.ckVault && window.ckVault.isUnlocked())
        ? "暂无已保存 CK" : "请先解锁 CK";
      ckSel.appendChild(empty);
      return;
    }
    list.forEach(function (item, i) {
      var option = document.createElement("option");
      option.value = String(i);
      option.textContent = item.name || item.app || ("CK #" + (i + 1));
      ckSel.appendChild(option);
    });
    if (prev && Number(prev) < list.length) ckSel.value = prev;
  }
  window.tmdbRefreshCk = refreshCk;
  window.tmdbTabShown = function () { refreshCk(); loadFailureRecords(); };

  function resolveCk() {
    var list = window.ckGetList ? window.ckGetList() : [];
    var idx = Number(ckSel.value);
    return list[idx] ? list[idx].cookie : "";
  }

  function precheck(needToken) {
    if (!(window.ckVault && window.ckVault.isUnlocked())) {
      window.addLog("智能托管需要先解锁 CK", "warn"); return false;
    }
    if (window.getMode && window.getMode() !== "proxy") {
      window.addLog("智能托管需要本地后端，请先启动后端", "warn"); return false;
    }
    if (!resolveCk()) { window.addLog("请先选择可用 CK", "warn"); return false; }
    if (needToken && !tmdbTokenValue()) return false;
    return true;
  }

  function post(path, body) {
    return window.fetchJson115(path, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
  }

  function currentFailureContext() {
    return {
      movie_cid: movieDir ? movieDir.cid : "", tv_cid: tvDir ? tvDir.cid : "",
      anime_cid: animeDir ? animeDir.cid : "",
      movie_folder_template: selectedTemplate(movieFolderTemplateEl, movieFolderCustomEl),
      tv_folder_template: selectedTemplate(tvFolderTemplateEl, tvFolderCustomEl),
      season_folder_template: selectedTemplate(seasonFolderTemplateEl, seasonFolderCustomEl),
      include_subtitles: includeSubtitlesEl.checked,
      subtitle_keep_language: subtitleKeepLanguageEl.checked,
      subtitle_keep_type: subtitleKeepTypeEl.checked,
      rename_enabled: renameEnabledEl.checked,
      move_enabled: moveEnabledEl.checked,
      keep_cids: sourceDirs.map(function (d) { return String(d.cid); }),
      target_roots: rules.filter(function (r) { return r && r.dir && r.dir.cid; }).map(function (r) {
        return { cid: String(r.dir.cid), path: String(r.dir.path || r.dir.name || ""), media_type: "rule" };
      })
    };
  }

  function renderFailureRecords() {
    if (!failureListEl) return;
    failureListEl.innerHTML = "";
    failureCountEl.textContent = failureRecords.length
      ? "待处理 " + failureRecords.length + " 个项目"
      : "当前没有待处理项目";
    if (!failureRecords.length) {
      var empty = document.createElement("div"); empty.className = "failure-empty";
      empty.textContent = "需要人工确认或整理失败的项目会显示在这里。";
      failureListEl.appendChild(empty); return;
    }
    failureRecords.forEach(function (record) {
      var item = record.item || {};
      item._failure_id = record.id;
      var isAttention = record.operation === "attention";
      var box = document.createElement("div"); box.className = "failure-item" + (isAttention ? " attention" : "");
      var head = document.createElement("div"); head.className = "failure-item-head";
      var title = document.createElement("div"); title.className = "failure-item-title";
      title.textContent = item.original || record.original || "未知文件";
      var source = document.createElement("span"); source.className = "failure-source";
      source.textContent = isAttention ? "人工确认" :
        (record.source === "auto" ? "定时任务" : (record.source === "retry" ? "重试" : "手动任务"));
      head.appendChild(title); head.appendChild(source); box.appendChild(head);
      var reason = document.createElement("div"); reason.className = "failure-reason";
      reason.textContent = (isAttention ? "需要确认：" : "失败原因：") + (record.error || "未知原因"); box.appendChild(reason);
      var meta = document.createElement("div"); meta.className = "failure-meta";
      meta.textContent = (isAttention ? "确认后继续整理" : (record.operation === "rename" ? "重命名" : "重命名并分类")) +
        " · " + new Date(Number(record.updated_at || record.created_at) * 1000).toLocaleString() +
        (record.retry_count ? " · 已重试 " + record.retry_count + " 次" : "") +
        (item.path ? "\n来源：" + sourceFilePath(item) : "");
      meta.style.whiteSpace = "pre-wrap"; box.appendChild(meta);

      var dot = String(item.original || "").lastIndexOf(".");
      var ext = dot >= 0 ? String(item.original).slice(dot) : "";
      var targetName = String(item.new_name || record.proposed_name || item.original || "");
      var stem = ext && targetName.slice(-ext.length).toLowerCase() === ext.toLowerCase()
        ? targetName.slice(0, -ext.length) : targetName;
      var edit = document.createElement("div"); edit.className = "failure-edit";
      var input = document.createElement("input"); input.type = "text"; input.value = stem;
      input.placeholder = "修改目标文件名"; input.setAttribute("aria-label", "修改失败项的目标文件名");
      var extEl = document.createElement("span"); extEl.className = "tmdb-ext"; extEl.textContent = ext;
      input.addEventListener("input", function () {
        var value = input.value.trim(); if (value) item.new_name = value + ext;
      });
      edit.appendChild(input); edit.appendChild(extEl); box.appendChild(edit);

      var actions = document.createElement("div"); actions.className = "failure-actions";
      var fixBtn = document.createElement("button"); fixBtn.type = "button"; fixBtn.className = "btn-ghost";
      fixBtn.textContent = "修正匹配";
      fixBtn.addEventListener("click", function () {
        if (!tmdbTokenValue()) return;
        openFixModal(item);
      });
      var retryBtn = document.createElement("button"); retryBtn.type = "button"; retryBtn.className = "btn-primary";
      retryBtn.textContent = ($("tmdbRetryGroup") && $("tmdbRetryGroup").checked)
        ? "重试（含同组）" : "立即重试";
      retryBtn.addEventListener("click", function () {
        if (!precheck(false) || failureLoading) return;
        if (!input.value.trim()) { window.addLog("目标文件名不能为空", "warn"); return; }
        item.new_name = input.value.trim() + ext;
        var needsLibrary = record.operation !== "rename" &&
          !(record.operation === "attention" && record.context && record.context.move_enabled === false);
        if (needsLibrary && (!movieDir || !tvDir) &&
            !(record.context && record.context.movie_cid && record.context.tv_cid)) {
          window.addLog("重试分类整理前，请先选择电影和电视剧媒体库目录", "warn"); return;
        }
        retryBtn.disabled = true; retryBtn.textContent = "重试中…";
        /* 记录里没有 TMDB 匹配时，后端会先自动重新识别，需要当前的密钥/语言/命名模板 */
        var request = Object.assign({ failure_id: record.id, cookie: resolveCk(), item: item,
          tmdb_token: tmdbTokenValue(), language: langEl.value, default_season: Number(seasonEl.value) || 1,
          tv_template: selectedTemplate(tvTemplateEl, tvCustomEl),
          movie_template: selectedTemplate(movieTemplateEl, movieCustomEl), rules: rules },
          currentFailureContext());
        // 当前界面未选目录时保留失败记录中的原目标目录，避免空值覆盖。
        ["movie_cid", "tv_cid", "anime_cid"].forEach(function (key) {
          if (!request[key] && record.context && record.context[key]) request[key] = record.context[key];
        });
        var groupMode = $("tmdbRetryGroup") && $("tmdbRetryGroup").checked;
        post(groupMode ? "/api115/failures/retry-group" : "/api115/failures/retry", request)
          .then(function (res) {
          if (!res || !res.state) throw new Error((res && res.message) || "重试请求失败");
          if (groupMode && res.group) {
            res.group.forEach(function (x) {
              window.addLog((x.state ? "重试成功：" : "重试仍然失败：") + (x.original || "") +
                (x.state ? "" : "（" + (x.message || "未知原因") + "）"), x.state ? "success" : "error");
            });
            window.addLog(res.message || "同组重试完成", Number(res.failed || 0) ? "warn" : "success");
          } else if (Number(res.failed || 0) > 0) {
            var failed = (res.results || []).find(function (x) { return !x.state; });
            window.addLog("重试仍然失败：" + ((failed && failed.message) || res.message || "未知原因"), "error");
          } else {
            window.addLog("失败项重试成功：" + (item.original || record.original), "success");
          }
          return loadFailureRecords();
        }).catch(function (e) {
          window.addLog("重试失败：" + e.message, "error");
        }).finally(function () {
          retryBtn.disabled = false;
          retryBtn.textContent = ($("tmdbRetryGroup") && $("tmdbRetryGroup").checked)
            ? "重试（含同组）" : "立即重试";
        });
      });
      actions.appendChild(fixBtn); actions.appendChild(retryBtn); box.appendChild(actions);
      failureListEl.appendChild(box);
    });
  }

  function loadFailureRecords() {
    if (failureLoading || !(window.getMode && window.getMode() === "proxy")) return Promise.resolve();
    failureLoading = true;
    if (failureCountEl) failureCountEl.textContent = "正在读取待处理项目…";
    // 加 30 秒超时：请求卡住时也会释放 failureLoading，避免按钮之后一直无反应。
    var timeout = new Promise(function (_, reject) {
      setTimeout(function () { reject(new Error("请求超时，请检查后端是否在运行")); }, 30000);
    });
    return Promise.race([post("/api115/failures/list", { limit: 100 }), timeout]).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "读取失败记录失败");
      failureRecords = Array.isArray(res.records) ? res.records : [];
      renderFailureRecords();
    }).catch(function (e) {
      if (failureCountEl) failureCountEl.textContent = "读取失败记录失败：" + e.message;
    }).finally(function () { failureLoading = false; });
  }

  // 刷新：先让后端核对一遍（文件已不在来源目录的记录自动标记已解决），再重读列表，并给出明确反馈。
  function refreshFailureRecords() {
    if (!(window.getMode && window.getMode() === "proxy")) {
      window.addLog("刷新待处理项目需要先开启本地后端", "warn"); return;
    }
    if (failureLoading) { window.addLog("正在读取待处理项目，请稍候…", "info"); return; }
    var ck = resolveCk();
    var original = failureRefreshBtn ? failureRefreshBtn.textContent : "";
    if (failureRefreshBtn) { failureRefreshBtn.disabled = true; failureRefreshBtn.textContent = "刷新中…"; }
    var reconcile = ck
      ? post("/api115/failures/reconcile", { cookie: ck }).catch(function (e) {
          window.addLog("核对待处理项目失败（仅重读列表）：" + e.message, "warn"); return null; })
      : Promise.resolve(null);
    reconcile.then(function (rec) {
      return loadFailureRecords().then(function () {
        var cleared = rec && rec.state ? Number(rec.resolved || 0) : 0;
        window.addLog("已刷新：待处理 " + failureRecords.length + " 个" +
          (cleared ? "，自动清理 " + cleared + " 个已不在来源目录的记录" : "") +
          (rec && rec.skipped_dirs ? "（" + rec.skipped_dirs + " 个来源目录读取失败，已跳过核对）" : ""),
          cleared ? "success" : "info");
      });
    }).finally(function () {
      if (failureRefreshBtn) { failureRefreshBtn.disabled = false; failureRefreshBtn.textContent = original || "刷新"; }
    });
  }

  if (failureRefreshBtn) failureRefreshBtn.addEventListener("click", refreshFailureRecords);
  if ($("tmdbRetryGroup")) $("tmdbRetryGroup").addEventListener("change", renderFailureRecords);
  if (failureClearBtn) failureClearBtn.addEventListener("click", function () {
    post("/api115/failures/clear", { all: false }).then(function (res) {
      window.addLog("已清理 " + Number((res && res.cleared) || 0) + " 条已解决记录", "success");
      return loadFailureRecords();
    }).catch(function (e) { window.addLog("清理失败记录失败：" + e.message, "error"); });
  });

  function setProgress(text) {
    progressEl.style.display = text ? "block" : "none";
    progressEl.textContent = text || "";
  }

  var taskStageOrder = { scan: 0, filter: 1, recognize: 2, execute: 3, ready: 4 };
  function setTaskProgress(stage, detail, found, dirs, queued) {
    if (!detail) { setProgress(""); return; }
    progressEl.style.display = "block";
    progressEl.innerHTML = "";
    var wrap = document.createElement("div"); wrap.className = "task-progress";
    var head = document.createElement("div"); head.className = "task-progress-head";
    var title = document.createElement("span"); title.className = "task-progress-title";
    title.textContent = stage === "scan" ? "正在扫描目录" : stage === "filter" ? "正在筛选视频" :
      stage === "recognize" ? "正在识别 TMDB" : stage === "execute" ? "正在执行整理" : "准备执行";
    var count = document.createElement("span"); count.className = "task-progress-count";
    count.textContent = (found == null ? "" : "已找到 " + found + " 个视频") +
      (dirs == null ? "" : " · " + dirs + " 个目录");
    head.appendChild(title); head.appendChild(count); wrap.appendChild(head);
    var steps = document.createElement("div"); steps.className = "task-steps";
    ["扫描目录", "筛选视频", "TMDB识别", "整理执行"].forEach(function (label, i) {
      var node = document.createElement("div"); node.className = "task-step";
      var current = taskStageOrder[stage] == null ? 0 : taskStageOrder[stage];
      if (i < current || stage === "ready") node.classList.add("done");
      else if (i === current) node.classList.add("active");
      node.textContent = label; steps.appendChild(node);
    });
    wrap.appendChild(steps);
    var line = document.createElement("div"); line.className = "task-progress-detail";
    line.textContent = detail + (queued ? " · 待扫描 " + queued + " 个目录" : "");
    wrap.appendChild(line); progressEl.appendChild(wrap);
  }

  function fullPickerPath(extra) {
    var names = [];
    for (var i = 1; i < pickerPath.length; i++) names.push(pickerPath[i].name);
    if (extra) names.push(extra);
    return "/" + names.join("/");
  }

  function renderPickerCrumbs() {
    dirCrumbs.innerHTML = "";
    pickerPath.forEach(function (part, i) {
      if (i) {
        var sep = document.createElement("span"); sep.className = "sep"; sep.textContent = "/";
        dirCrumbs.appendChild(sep);
      }
      if (i === pickerPath.length - 1) {
        var cur = document.createElement("span"); cur.className = "cur"; cur.textContent = part.name;
        dirCrumbs.appendChild(cur);
      } else {
        var button = document.createElement("button"); button.type = "button"; button.textContent = part.name;
        button.addEventListener("click", function () {
          var targetPath = pickerPath.slice(0, i + 1);
          loadPicker(part.cid, function () { pickerPath = targetPath; renderPickerCrumbs(); });
        });
        dirCrumbs.appendChild(button);
      }
    });
  }

  function pickerMessage(text, isError) {
    dirStatus.style.display = text ? "block" : "none";
    dirStatus.innerHTML = "";
    if (!text) return;
    var line = document.createElement("div");
    if (isError) line.className = "err";
    line.textContent = text; dirStatus.appendChild(line);
  }

  function renderSourceDirs() {
    sourceDirsEl.innerHTML = "";
    if (!sourceDirs.length) {
      var empty = document.createElement("div"); empty.className = "tmdb-chips-empty";
      empty.textContent = "尚未添加待整理目录，请点击下方“📁 添加目录”";
      sourceDirsEl.appendChild(empty); return;
    }
    sourceDirs.forEach(function (dir, i) {
      var chip = document.createElement("div"); chip.className = "tmdb-chip";
      var label = document.createElement("span");
      label.textContent = "📁 " + (dir.path || dir.name || dir.cid);
      label.title = label.textContent;
      var remove = document.createElement("button"); remove.type = "button";
      remove.textContent = "×"; remove.setAttribute("aria-label", "移除 " + dir.path);
      remove.addEventListener("click", function () {
        sourceDirs.splice(i, 1); savePrefs(); renderSourceDirs();
      });
      chip.appendChild(label); chip.appendChild(remove); sourceDirsEl.appendChild(chip);
    });
  }

  function ruleEffectText(rule) {
    var target = (rule.dir && rule.dir.path) || "目标目录";
    if (rule.pattern && rule.pattern.length >= 2 && rule.pattern.charAt(0) === "/" &&
        rule.pattern.charAt(rule.pattern.length - 1) === "/")
      return "文件名匹配 " + rule.pattern + "  →  📁 " + target;
    var kws = (rule.keywords && rule.keywords.length ? rule.keywords : String(rule.pattern || "").split("|"))
      .map(function (k) { return String(k || "").trim(); }).filter(Boolean);
    return "包含「" + kws.join("」或「") + "」  →  📁 " + target;
  }

  function renderRules() {
    rulesListEl.innerHTML = "";
    if (!rules.length) {
      var empty = document.createElement("div"); empty.className = "tmdb-rules-empty";
      empty.textContent = "暂无规则。命中规则的视频会优先移入规则目录，不再按电影／电视剧／动漫三库分类。";
      rulesListEl.appendChild(empty); return;
    }
    rules.forEach(function (rule, i) {
      var box = document.createElement("div"); box.className = "tmdb-rule";
      var head = document.createElement("div"); head.className = "tmdb-rule-head";
      var check = document.createElement("input"); check.type = "checkbox";
      check.checked = rule.enabled !== false;
      check.setAttribute("aria-label", "启用规则 " + (rule.name || rule.pattern));
      check.addEventListener("change", function () { rule.enabled = check.checked; savePrefs(); });
      var title = document.createElement("div"); title.className = "tmdb-rule-title";
      title.textContent = rule.name || (rule.keywords && rule.keywords.length
        ? rule.keywords.join(" / ") : rule.pattern);
      var btns = document.createElement("div"); btns.className = "tmdb-rule-btns";
      function mkBtn(text, label, disabled, fn) {
        var b = document.createElement("button"); b.type = "button";
        b.className = "btn-ghost"; b.textContent = text; b.disabled = disabled;
        b.setAttribute("aria-label", label); b.addEventListener("click", fn);
        btns.appendChild(b); return b;
      }
      mkBtn("↑", "上移规则", i === 0, function () {
        rules.splice(i, 1); rules.splice(i - 1, 0, rule); savePrefs(); renderRules();
      });
      mkBtn("↓", "下移规则", i === rules.length - 1, function () {
        rules.splice(i, 1); rules.splice(i + 1, 0, rule); savePrefs(); renderRules();
      });
      mkBtn("删除", "删除规则", false, function () {
        rules.splice(i, 1); savePrefs(); renderRules();
      });
      head.appendChild(check); head.appendChild(title); head.appendChild(btns);
      // 关键词 chips（tag 形式，× 可单独删除）
      var kws = (rule.keywords || []).filter(Boolean);
      if (kws.length) {
        var kwRow = document.createElement("div"); kwRow.className = "tmdb-rule-kws";
        kws.forEach(function (kw, ki) {
          var chip = document.createElement("div"); chip.className = "tmdb-chip";
          var label = document.createElement("span"); label.textContent = kw;
          var remove = document.createElement("button"); remove.type = "button";
          remove.textContent = "×"; remove.setAttribute("aria-label", "删除关键词 " + kw);
          remove.addEventListener("click", function () {
            rule.keywords.splice(ki, 1);
            rule.pattern = rule.keywords.join("|");
            savePrefs(); renderRules();
          });
          chip.appendChild(label); chip.appendChild(remove); kwRow.appendChild(chip);
        });
        box.appendChild(kwRow);
      }
      // 目标目录面包屑 chip，点击可重新选择
      var dirRow = document.createElement("div"); dirRow.className = "tmdb-rule-dir";
      var dirChip = document.createElement("button"); dirChip.type = "button";
      dirChip.className = "btn-ghost";
      dirChip.textContent = "📁 " + ((rule.dir && rule.dir.path) || (rule.dir && rule.dir.cid) || "未选择");
      dirChip.title = "点击重新选择目标目录";
      dirChip.addEventListener("click", function () { openPicker("rule-" + i); });
      dirRow.appendChild(dirChip);
      var preview = document.createElement("div"); preview.className = "tmdb-rule-preview";
      preview.textContent = ruleEffectText(rule);
      box.appendChild(head); box.appendChild(dirRow); box.appendChild(preview);
      rulesListEl.appendChild(box);
    });
  }

  function renderPendingKeywords() {
    ruleKwChipsEl.innerHTML = "";
    pendingKeywords.forEach(function (kw, i) {
      var chip = document.createElement("div"); chip.className = "tmdb-chip";
      var label = document.createElement("span"); label.textContent = kw;
      var remove = document.createElement("button"); remove.type = "button";
      remove.textContent = "×"; remove.setAttribute("aria-label", "删除关键词 " + kw);
      remove.addEventListener("click", function () { pendingKeywords.splice(i, 1); renderPendingKeywords(); });
      chip.appendChild(label); chip.appendChild(remove); ruleKwChipsEl.appendChild(chip);
    });
    updateRuleLive();
  }

  function updateRuleLive() {
    if (!ruleLiveEl) return;
    var pattern = rulePatternEl.value.trim();
    var condition = pattern ? "匹配 " + pattern : (pendingKeywords.length
      ? "包含「" + pendingKeywords.join("」或「") + "」" : "尚未添加关键词");
    var target = pendingRuleDir ? "📁 " + pendingRuleDir.path : "尚未选择目录";
    ruleLiveEl.textContent = condition + "  →  " + target;
  }

  function addPendingKeyword() {
    var kw = ruleKeywordEl.value.trim();
    if (!kw) return;
    if (kw.indexOf("|") >= 0) {
      // 兼容粘贴 v27 的 a|b 写法：自动拆成多个标签
      kw.split("|").forEach(function (part) {
        part = part.trim();
        if (part && pendingKeywords.indexOf(part) < 0) pendingKeywords.push(part);
      });
    } else if (pendingKeywords.indexOf(kw) < 0) pendingKeywords.push(kw);
    ruleKeywordEl.value = ""; renderPendingKeywords();
  }

  function choosePickerDir(dir) {
    if (pickerTarget === "movie") {
      movieDir = dir; movieDirNameEl.textContent = "📁 " + dir.path;
    } else if (pickerTarget === "tv") {
      tvDir = dir; tvDirNameEl.textContent = "📁 " + dir.path;
    } else if (pickerTarget === "anime") {
      animeDir = dir; animeDirNameEl.textContent = "📁 " + dir.path;
    } else if (pickerTarget === "rule-new") {
      pendingRuleDir = dir; ruleDirNameEl.textContent = "📁 " + dir.path;
      updateRuleLive();
    } else if (pickerTarget.indexOf("rule-") === 0) {
      var ruleIndex = Number(pickerTarget.slice(5));
      if (rules[ruleIndex]) { rules[ruleIndex].dir = dir; renderRules(); }
    } else {
      if (sourceDirs.some(function (x) { return String(x.cid) === String(dir.cid); })) {
        window.addLog("该目录已在待整理列表中，忽略重复添加", "info");
      } else {
        sourceDirs.push(dir); renderSourceDirs();
        window.addLog("已添加待整理目录：" + dir.path, "success");
      }
    }
    savePrefs(); closePicker();
  }

  function renderPickerRows(dirs) {
    dirList.innerHTML = "";
    if (!dirs.length) { pickerMessage("该目录下没有子文件夹，可直接选择当前目录。", false); return; }
    pickerMessage("", false);
    dirs.forEach(function (item) {
      var cid = String(item.cid), name = item.n || ("cid:" + cid);
      var row = document.createElement("div"); row.className = "dup-dir-row";
      var enter = document.createElement("button"); enter.type = "button";
      enter.className = "dup-dir-enter"; enter.textContent = "📂 " + name;
      enter.addEventListener("click", function () {
        loadPicker(cid, function () { pickerPath.push({ cid: cid, name: name }); renderPickerCrumbs(); });
      });
      var choose = document.createElement("button"); choose.type = "button";
      choose.className = "btn-ghost dup-dir-pickbtn"; choose.textContent = "选择";
      choose.addEventListener("click", function () {
        choosePickerDir({ cid: cid, name: name, path: fullPickerPath(name) });
      });
      row.appendChild(enter); row.appendChild(choose); dirList.appendChild(row);
    });
  }

  function loadPicker(cid, onSuccess) {
    var seq = ++pickerSeq, offset = 0, dirs = [];
    dirList.innerHTML = ""; pickerMessage("加载中…", false);
    function page() {
      return post("/api115/dup/list", { cookie: resolveCk(), cid: cid, offset: offset,
        limit: 1150, show_dir: 1, cur: 1 }).then(function (res) {
        if (seq !== pickerSeq) return;
        if (!res || !res.state || !Array.isArray(res.data))
          throw new Error((res && (res.message || res.error)) || "115 返回失败");
        res.data.forEach(function (it) {
          if (it && it.cid !== undefined && it.fid === undefined) dirs.push(it);
        });
        var total = Number(res.count);
        var more = res.data.length && (isFinite(total)
          ? offset + res.data.length < total : res.data.length === 1150);
        if (more) { offset += res.data.length; return page(); }
        renderPickerRows(dirs); if (onSuccess) onSuccess();
      }).catch(function (e) {
        if (seq === pickerSeq) { dirList.innerHTML = ""; pickerMessage("目录加载失败：" + e.message, true); }
      });
    }
    return page();
  }

  function closePicker() { pickerSeq++; dirMask.style.display = "none"; }
  function openPicker(target) {
    if (!precheck(false)) return;
    pickerTarget = target;
    pickerPath = [{ cid: "0", name: "我的网盘（根目录）" }];
    renderPickerCrumbs(); dirMask.style.display = "flex"; loadPicker("0");
  }
  pickDirBtn.addEventListener("click", function () { openPicker("source"); });
  pickMovieDirBtn.addEventListener("click", function () { openPicker("movie"); });
  pickTvDirBtn.addEventListener("click", function () { openPicker("tv"); });
  pickAnimeDirBtn.addEventListener("click", function () { openPicker("anime"); });
  pickRuleDirBtn.addEventListener("click", function () { openPicker("rule-new"); });
  ruleKeywordEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); addPendingKeyword(); }
  });
  addKeywordBtn.addEventListener("click", addPendingKeyword);
  rulePatternEl.addEventListener("input", updateRuleLive);
  addRuleBtn.addEventListener("click", function () {
    addPendingKeyword();
    var pattern = rulePatternEl.value.trim();
    if (pattern && !(pattern.length >= 2 && pattern.charAt(0) === "/" && pattern.charAt(pattern.length - 1) === "/")) {
      window.addLog("高级模式请使用 /正则/ 语法；普通关键词请用上方标签输入", "warn"); return;
    }
    if (!pattern && !pendingKeywords.length) {
      window.addLog("请先添加关键词标签（回车生成），或在高级模式中填写 /正则/", "warn"); return;
    }
    if (pattern && pendingKeywords.length) {
      window.addLog("正则模式与关键词标签二选一：请清空其中一种", "warn"); return;
    }
    if (!pendingRuleDir) { window.addLog("请先为规则选择目标目录", "warn"); return; }
    var keywords = pattern ? [] : pendingKeywords.slice();
    rules.push({ name: ruleNameEl.value.trim(), keywords: keywords,
      pattern: pattern || keywords.join("|"), dir: pendingRuleDir, enabled: true });
    ruleNameEl.value = ""; rulePatternEl.value = ""; ruleKeywordEl.value = "";
    pendingKeywords = []; renderPendingKeywords(); pendingRuleDir = null;
    ruleDirNameEl.textContent = "请选择目标目录";
    savePrefs(); renderRules();
    window.addLog("已添加自定义分类规则", "success");
  });
  dirOkBtn.addEventListener("click", function () {
    var cur = pickerPath[pickerPath.length - 1];
    choosePickerDir({ cid: String(cur.cid), name: cur.name, path: fullPickerPath() });
  });
  dirCancelBtn.addEventListener("click", closePicker);
  dirMask.addEventListener("click", function (event) { if (event.target === dirMask) closePicker(); });

  function fileSizeOf(item) {
    var raw = item.s !== undefined ? item.s :
      (item.size !== undefined ? item.size : item.file_size);
    if (raw === undefined || raw === null || raw === "") return null;
    var value = Number(raw);
    return isFinite(value) && value >= 0 ? value : null;
  }

  function currentFilters() {
    return {
      minEnabled: minSizeEnabledEl.checked,
      minBytes: (Number(minSizeEl.value) || 0) * 1024 * 1024,
      allowIso: allowIsoEl.checked, allowStrm: allowStrmEl.checked,
      allowNonBlurayM2ts: allowNonBlurayM2tsEl.checked,
      skipDot: skipDotEl.checked, skipSample: skipSampleEl.checked
    };
  }

  function filterVideo(item, path, filters) {
    var name = String(item.n || ""), lower = name.toLowerCase();
    var dot = lower.lastIndexOf("."), ext = dot >= 0 ? lower.slice(dot) : "";
    if (!VIDEO_RE.test(name)) return "unsupported";
    if (filters.skipDot && name.charAt(0) === ".") return "dot";
    if (filters.skipSample && /(?:^|[ ._\-])(sample|样片)(?:[ ._\-]|$)/i.test(name)) return "sample";
    if (ext === ".iso" && !filters.allowIso) return "iso";
    if (ext === ".strm" && !filters.allowStrm) return "strm";
    if (ext === ".m2ts" && !filters.allowNonBlurayM2ts &&
        !/(?:^|\/)(?:bdmv)(?:\/|$)|blu[- ._]?ray/i.test((path || "") + "/" + name)) return "m2ts";
    var size = fileSizeOf(item);
    // strm 是链接文本文件，允许时不受视频体积阈值影响。
    if (filters.minEnabled && ext !== ".strm" && size !== null && size < filters.minBytes) return "small";
    return "include";
  }

  // TMDB 识别在后端后台线程运行，前端轮询进度；识别期间后端仍可响应其它请求（故障包、通知等）。
  function previewTmdbAsync(payload, seq, stats) {
    return post("/api115/tmdb/preview/start", payload).then(function (start) {
      if (!start || !start.state || !start.job_id)
        throw new Error((start && start.message) || "无法启动 TMDB 识别");
      activePreviewJobId = String(start.job_id);
      return new Promise(function (resolve, reject) {
        var failures = 0;
        function poll() {
          if (seq !== scanSeq) return reject(new Error("__cancel__"));
          post("/api115/tmdb/preview/status", { job_id: activePreviewJobId }).then(function (job) {
            if (!job || !job.state) throw new Error((job && job.message) || "读取识别进度失败");
            failures = 0;
            var total = Number(job.total || 0), done = Number(job.done || 0);
            var detail = job.stage === "preflight" ? "TMDB 识别完成，正在检查目标目录冲突…" :
              "正在查询 TMDB " + Math.min(done + 1, total) + "/" + total +
              (job.current ? "：" + job.current : "");
            setTaskProgress("recognize", filterStatsText(stats) + " · " + detail, total);
            if (job.status === "done") {
              activePreviewJobId = ""; resolve(job.result || {});
            } else if (job.status === "error") {
              activePreviewJobId = ""; reject(new Error(job.error || "TMDB 识别失败"));
            } else if (job.status === "cancelled") {
              activePreviewJobId = ""; reject(new Error("__cancel__"));
            } else {
              setTimeout(poll, 700);
            }
          }).catch(function (error) {
            // 后端短暂无响应（切后台等）时容忍几次，再判定失败。
            if (seq !== scanSeq) return reject(new Error("__cancel__"));
            if (++failures <= 5 && !(error && /不存在或已过期/.test(error.message || ""))) {
              setTimeout(poll, 2000);
            } else {
              activePreviewJobId = ""; reject(error);
            }
          });
        }
        poll();
      });
    });
  }

  // 手动整理在后端后台线程运行，前端轮询进度。
  // 关键：轮询失联 ≠ 整理失败。后端可能早已整理完，所以失联时绝不报"失败"，
  // 而是明确告诉用户"结果未知，请到 115 核对或点撤销/重新扫描"，避免误以为没做而重复提交。
  var activeOrganizeJobId = "";
  function organizeAsync(payload, total) {
    return post("/api115/tmdb/organize/start", payload).then(function (start) {
      if (!start || !start.state || !start.job_id)
        throw new Error((start && (start.message || start.error)) || "无法启动后台整理");
      activeOrganizeJobId = String(start.job_id);
      cancelBtn.disabled = false;
      return new Promise(function (resolve, reject) {
        var failures = 0, startedAt = Date.now();
        function poll() {
          post("/api115/tmdb/organize/status", { job_id: activeOrganizeJobId }).then(function (job) {
            if (!job || !job.state) throw new Error((job && (job.message || job.error)) || "读取整理进度失败");
            failures = 0;
            var done = Number(job.done || 0), all = Number(job.total || total || 0);
            var label = job.stage === "locate" ? "正在核对文件位置" :
                        job.stage === "finish" ? "正在收尾（通知媒体库）" : "正在重命名并移动";
            setTaskProgress("execute", label + (all ? "（" + Math.min(done, all) + "/" + all + "）" : "") + "…", all);
            if (job.status === "done") { activeOrganizeJobId = ""; resolve(job.result || {}); }
            else if (job.status === "cancelled") { activeOrganizeJobId = ""; resolve(job.result || { state: 1, success: 0, failed: 0, results: [], cancelled: true }); }
            else if (job.status === "error") { activeOrganizeJobId = ""; reject(new Error(job.error || "整理失败")); }
            else setTimeout(poll, 1000);
          }).catch(function (error) {
            var gone = error && /不存在或已过期/.test(error.message || "");
            if (!gone && ++failures <= 8) return setTimeout(poll, window.__organizePollRetryMs || 2500);
            var err = new Error("与后端失联，整理结果未知（后端可能已完成）。请先到 115 核对，或点「撤销本次整理」/重新扫描，不要直接重复提交。");
            err.unknownOutcome = true;
            activeOrganizeJobId = ""; reject(err);
          });
        }
        poll();
      });
    });
  }

  window.__organizeAsync = organizeAsync;  // 仅供测试
  function scanVideosFast(roots, recursive, seq) {
    var filters = currentFilters();
    return post("/api115/tmdb/scan/start", {
      cookie: resolveCk(), roots: roots, recursive: recursive,
      options: { min_size_mb: filters.minEnabled ? Number(minSizeEl.value) || 0 : 0,
        allow_iso: filters.allowIso, allow_strm: filters.allowStrm,
        allow_non_bluray_m2ts: filters.allowNonBlurayM2ts,
        skip_dot: filters.skipDot, skip_sample: filters.skipSample }
    }).then(function (start) {
      if (!start || !start.state || !start.job_id)
        throw new Error((start && start.message) || "无法启动后台扫描");
      activeScanJobId = String(start.job_id);
      return new Promise(function (resolve, reject) {
        var lastScanEventSeq = 0, lastSlowRequestKey = "";
        function poll() {
          if (seq !== scanSeq) return reject(new Error("__cancel__"));
          post("/api115/tmdb/scan/status", { job_id: activeScanJobId }).then(function (job) {
            if (!job || !job.state) throw new Error((job && job.message) || "读取扫描进度失败");
            var scanDetail = String(job.scan_detail || ("正在读取 " + (job.current_path || "/")));
            setTaskProgress("scan", scanDetail, Number(job.found || 0),
              Number(job.dirs_scanned || 0), Number(job.queued_dirs || 0));
            var eventSeq = Number(job.scan_event_seq || 0);
            if (eventSeq > lastScanEventSeq) {
              lastScanEventSeq = eventSeq;
              window.addLog(String(job.scan_last_event || "目录扫描发生网络重试"),
                job.scan_event_level || "warn");
            }
            var requestAttempt = Number(job.request_attempt || 0);
            var requestStarted = Number(job.request_started_at || 0);
            var requestKey = requestAttempt + ":" + requestStarted;
            if (requestAttempt && requestStarted && Date.now() / 1000 - requestStarted >= 12 &&
                lastSlowRequestKey !== requestKey) {
              lastSlowRequestKey = requestKey;
              window.addLog("115目录请求等待超过12秒：" + (job.request_path || job.current_path || "/") +
                "（目录 ID " + (job.request_cid || job.current_cid || "未知") + "），第 " +
                requestAttempt + "/" + Number(job.request_total_attempts || 1) + " 次请求，单次上限 " +
                Number(job.request_timeout || 60) + " 秒。等待或重试原因会继续显示在日志里。", "warn");
            }
            if (job.status === "done") {
              activeScanJobId = "";
              resolve({ files: job.files || [], stats: job.stats || {} });
            } else if (job.status === "error") {
              activeScanJobId = ""; reject(new Error(job.error || "后台扫描失败"));
            } else if (job.status === "cancelled") {
              activeScanJobId = ""; reject(new Error("__cancel__"));
            } else {
              setTimeout(poll, 450);
            }
          }).catch(reject);
        }
        poll();
      });
    });
  }

  function scanVideos(root, recursive, seq, onProgress) {
    var queue = [{ cid: root.cid, path: root.path }], files = [], dirCount = 0;
    var filters = currentFilters();
    var stats = { read: 0, included: 0, unsupported: 0, small: 0, iso: 0,
      strm: 0, m2ts: 0, dot: 0, sample: 0 };
    function nextDir() {
      if (seq !== scanSeq) return Promise.reject(new Error("__cancel__"));
      if (!queue.length) return Promise.resolve({ files: files, stats: stats });
      var dir = queue.shift(), offset = 0;
      dirCount++;
      setTaskProgress("scan", "正在读取 " + dir.path, files.length, dirCount, queue.length);
      if (onProgress) onProgress(files.length, dirCount, dir.path, queue.length);
      function page() {
        return post("/api115/dup/list", { cookie: resolveCk(), cid: dir.cid, offset: offset,
          limit: 1150, show_dir: 1, cur: 1 }).then(function (res) {
          if (seq !== scanSeq) throw new Error("__cancel__");
          if (!res || !res.state || !Array.isArray(res.data))
            throw new Error((res && (res.message || res.error)) || "115 返回失败");
          res.data.forEach(function (item) {
            if (!item) return;
            if (item.fid !== undefined && item.n) {
              stats.read++;
              var decision = filterVideo(item, dir.path, filters);
              if (decision === "include") {
                stats.included++;
                files.push({ fid: String(item.fid), name: item.n, path: dir.path,
                  size: fileSizeOf(item), source_cid: String(dir.cid) });
                if (files.length > 500) throw new Error("筛选后仍超过 500 个视频，请选择更小的目录或提高最小大小");
              } else stats[decision] = (stats[decision] || 0) + 1;
            } else if (recursive && item.cid !== undefined && item.fid === undefined) {
              queue.push({ cid: String(item.cid), path: dir.path === "/" ? "/" + item.n : dir.path + "/" + item.n });
            }
          });
          // 每一页回包后立即刷新，而不是等待整个目录树扫描完成。
          setTaskProgress("scan", "正在读取 " + dir.path, files.length, dirCount, queue.length);
          if (onProgress) onProgress(files.length, dirCount, dir.path, queue.length);
          var total = Number(res.count);
          var more = res.data.length && (isFinite(total)
            ? offset + res.data.length < total : res.data.length === 1150);
          if (more) { offset += res.data.length; return page(); }
          return nextDir();
        });
      }
      return page();
    }
    return nextDir();
  }

  function filterStatsText(stats) {
    if (!stats) return "";
    var excluded = stats.read - stats.included - stats.unsupported;
    var details = [];
    if (stats.small) details.push("小文件 " + stats.small);
    if (stats.sample) details.push("sample/样片 " + stats.sample);
    if (stats.dot) details.push("点号开头 " + stats.dot);
    if (stats.iso) details.push("ISO " + stats.iso);
    if (stats.strm) details.push("STRM " + stats.strm);
    if (stats.m2ts) details.push("非蓝光 M2TS " + stats.m2ts);
    return "读取 " + stats.read + " 个文件 · 筛选出 " + stats.included + " 个视频" +
      (excluded ? " · 排除 " + excluded + " 个" : "") +
      (details.length ? "（" + details.join("、") + "）" : "");
  }

  function confidenceText(item) {
    if (item.status === "error") return "";
    var pct = Math.round((item.confidence || 0) * 100);
    return item.confidence >= 0.999 ? "指定 TMDB" : ("匹配度 " + pct + "%");
  }

  function itemSelectable(item) {
    if (item.target_conflict) return false;
    var renameNeeded = item.status === "ready" && renameEnabledEl.checked &&
      String(item.new_name || "") !== String(item.original || "");
    var moveNeeded = (item.status === "ready" || item.status === "named" || item.status === "unchanged") &&
      moveEnabledEl.checked && itemNeedsMove(item);
    return renameNeeded || moveNeeded;
  }

  function setTargetConflictState(check, showNotice) {
    check = check || {};
    var conflicts = Array.isArray(check.target_conflicts) ? check.target_conflicts : [];
    var error = String(check.target_check_error || "");
    targetConflictPaused = !!(error || conflicts.length);
    targetConflictHardBlocked = !!error;
    conflicts.forEach(function (conflict) {
      var item = proposals.find(function (entry) { return String(entry.fid) === String(conflict.source_fid); });
      if (item) { item.target_conflict = conflict; item.selected = false; }
    });
    if (conflictBannerEl) {
      conflictBannerEl.style.display = targetConflictPaused ? "block" : "none";
      conflictContinueBtn.disabled = targetConflictHardBlocked;
      conflictContinueBtn.textContent = targetConflictHardBlocked
        ? "检查未完成，已阻止执行" : "排除重复项，继续处理其余文件";
      if (error) {
        conflictTextEl.textContent = "无法完整检查目标目录，任务已暂停。" + error;
      } else if (conflicts.length) {
        var lines = conflicts.slice(0, 15).map(function (c) {
          var label = c.certainty === "possible" ? "可能同名" : "确认重复";
          return label + "：" + (c.source_path || "/") + "/" + (c.source_name || "") +
            " → " + (c.target_path || "/") + "/" + (c.target_name || "");
        });
        conflictTextEl.textContent = "发现 " + conflicts.length + " 个目标目录匹配项，整理已暂停。重复项目已取消选择；确认后可继续处理其余文件。\n" + lines.join("\n") +
          (conflicts.length > 15 ? "\n其余 " + (conflicts.length - 15) + " 项请查看任务日志。" : "");
      } else {
        conflictTextEl.textContent = "";
      }
    }
    if (showNotice && targetConflictPaused) {
      var content = error || conflicts.slice(0, 15).map(function (c) {
        return (c.source_path || "/") + "/" + (c.source_name || "") + " → " +
          (c.target_path || "/") + "/" + (c.target_name || "");
      }).join("\n");
      window.addLog("发现目标目录匹配资源，任务已暂停：" + (error || (conflicts.length + " 个匹配项")), "warn");
      sendRemoteTaskNotice("attention", "发现目标目录已有重复资源，整理已暂停", content);
    }
    updateRenameButton();
  }

  conflictContinueBtn.addEventListener("click", function () {
    if (targetConflictHardBlocked) return;
    targetConflictPaused = false;
    conflictBannerEl.style.display = "none";
    updateRenameButton();
    window.addLog("已确认跳过目标目录中的重复项目，继续处理其它已选择项目", "info");
    if (directManualTaskActive && !scanning) renameBtn.click();
  });

  function updateRenameButton() {
    var n = 0;
    var namedSelected = 0;
    proposals.forEach(function (item) { if (item.selected && itemSelectable(item)) n++; });
    proposals.forEach(function (item) { if (item.selected && item.status === "named") namedSelected++; });
    renameBtn.disabled = !n || scanning || targetConflictPaused || targetConflictHardBlocked;
    var action = renameEnabledEl.checked && moveEnabledEl.checked ? "确认重命名并分类" :
      (moveEnabledEl.checked ? "确认分类移动" : "确认重命名");
    renameBtn.textContent = n ? (action + "（" + n + " 个）") : action;
  }

  function targetDirText(item) {
    var dir = item.media_type === "movie" ? movieDir :
      (item.media_type === "anime" ? (animeDir || tvDir) : tvDir);
    var base = item.rule_dir ? (item.rule_dir.path || "规则目录") :
      (dir ? dir.path : "（未选择媒体库目录）");
    var folderValues = { title: item.matched_title, original_title: item.original_title || item.matched_title,
      year: item.year, tmdb_id: item.tmdb_id, season: item.season };
    var folderTemplate = item.media_type === "movie"
      ? selectedTemplate(movieFolderTemplateEl, movieFolderCustomEl)
      : selectedTemplate(tvFolderTemplateEl, tvFolderCustomEl);
    var lib = renderTemplatePreview(folderTemplate, folderValues);
    var full = base + "/" + lib;
    if ((item.media_type === "tv" || item.media_type === "anime") && item.season !== null && item.season !== undefined)
      full += "/" + renderTemplatePreview(
        selectedTemplate(seasonFolderTemplateEl, seasonFolderCustomEl), folderValues);
    return full;
  }

  function normalize115Path(path) {
    return ("/" + String(path || "").replace(/^\/+|\/+$/g, "")).replace(/\/{2,}/g, "/").toLocaleLowerCase();
  }

  function itemNeedsMove(item) {
    return normalize115Path(item.path || "/") !== normalize115Path(targetDirText(item));
  }

  function sourceFilePath(item) {
    var base = item.path || "/";
    return base + (base === "/" ? "" : "/") + item.original;
  }

  function targetFilePath(item) {
    var name = renameEnabledEl.checked && !item.named ? item.new_name : item.original;
    return targetDirText(item) + "/" + name;
  }

  function rematchItem(item, targetText, done, override, forcedMediaType) {
    // 同目录、同主文件名的视频作为一组纠错，避免不同封装格式逐个处理。
    var stem = String(item.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase();
    var group = proposals.filter(function (candidate) {
      return String(candidate.path || "/") === String(item.path || "/") &&
        String(candidate.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase() === stem;
    });
    if (!group.length) group = [item];
    var files = group.map(function (candidate) {
      var entry = { fid: candidate.fid, name: candidate.original, path: candidate.path,
        source_cid: candidate.source_cid };
      if (override && Number.isInteger(override.season) && Number.isInteger(override.episode)) {
        entry.force_season = override.season; entry.force_episode = override.episode;
      }
      return entry;
    });
    return post("/api115/tmdb/preview", {
      tmdb_token: tmdbTokenValue(), media_type: forcedMediaType || typeEl.value,
      language: langEl.value, default_season: Number(seasonEl.value) || 1,
      tmdb_target: targetText, skip_named: true, rules: rules,
      classify_named: true,
      movie_template: selectedTemplate(movieTemplateEl, movieCustomEl),
      tv_template: selectedTemplate(tvTemplateEl, tvCustomEl),
      files: files
    }).then(function (res) {
      if (!res || !res.state || !Array.isArray(res.items) || !res.items.length)
        throw new Error((res && (res.message || res.error)) || "重新匹配失败");
      var invalid = res.items.find(function (fresh) {
        return !fresh || fresh.status === "error" || fresh.low_confidence || fresh.warning ||
          !fresh.new_name || !fresh.matched_title || !fresh.tmdb_id ||
          !/^(?:19|20)\d{2}$/.test(String(fresh.year || "")) ||
          ["movie", "tv", "anime"].indexOf(String(fresh.media_type || "")) < 0;
      });
      if (invalid) throw new Error((invalid && (invalid.error || invalid.warning)) ||
        "匹配结果不完整，已阻止重试以免创建错误文件夹");
      var byFid = {};
      res.items.forEach(function (fresh) { byFid[String(fresh.fid)] = fresh; });
      group.forEach(function (candidate) {
        var fresh = byFid[String(candidate.fid)];
        if (!fresh) return;
        ["new_name", "media_type", "tmdb_id", "matched_title", "poster_path", "year", "file_year",
         "season", "episode", "episode_title", "confidence", "low_confidence",
         "candidates", "status", "named", "suggested_name", "warning", "error",
         "rule_dir", "matched_alias", "matched_language", "aliases", "ai_assisted", "ai_title",
         "soft_note", "episode_pending"].forEach(function (key) {
          if (fresh[key] !== undefined) candidate[key] = fresh[key];
          else delete candidate[key];
        });
        candidate.selected = itemSelectable(candidate) && !candidate.low_confidence && !candidate.warning;
      });
      item.last_fix_group_count = group.length;
      renderProposals();
      if (item._failure_id) renderFailureRecords();
      if (done) done();
    });
  }

  /* ---- 修正匹配信息弹窗：搜索 TMDB 点选正确结果 ---- */
  var fixMaskEl = $("tmdbFixMask"), fixFileEl = $("tmdbFixFile"), fixSrcEl = $("tmdbFixSrc"),
    fixTypeEl = $("tmdbFixType"), fixQueryEl = $("tmdbFixQuery"),
    fixSearchBtn = $("tmdbFixSearchBtn"), fixListEl = $("tmdbFixList"),
    fixOkBtn = $("tmdbFixOkBtn"), fixCancelBtn = $("tmdbFixCancelBtn"),
    fixSeRowEl = $("tmdbFixSeRow"), fixSeasonEl = $("tmdbFixSeason"),
    fixEpisodeEl = $("tmdbFixEpisode"), fixEpLineEl = $("tmdbFixEpLine"),
    fixYearEl = $("tmdbFixYear"), fixTargetEl = $("tmdbFixTarget");
  var fixItem = null, fixChoice = null;

  function fixGuessTitle(item) {
    if (item.series_title_hint) return String(item.series_title_hint).trim();
    if (item.matched_title) return item.matched_title;
    var stem = item.original.replace(/\.[^.]+$/, "").replace(/[._]+/g, " ");
    if (item.low_confidence && /可能是集数|缺少明确季集编号|没有明确的季集编号/.test(String(item.error || item.warning || "")))
      stem = stem.replace(/[ ._-]*\d{1,3}$/, "");
    var cut = stem.search(/\b(?:19|20)\d{2}\b/);
    if (cut > 0) stem = stem.slice(0, cut);
    return stem.replace(/\s+/g, " ").trim();
  }

  function fixGuessYear(item) {
    if (item.file_year && /^(?:19|20)\d{2}$/.test(String(item.file_year))) return String(item.file_year);
    if (item.year && /^(?:19|20)\d{2}$/.test(String(item.year))) return String(item.year);
    var m = item.original.match(/\b((?:19|20)\d{2})\b/);
    return m ? m[1] : "";
  }

  function closeFixModal() { fixMaskEl.classList.remove("show"); fixItem = null; fixChoice = null; }

  function fixIsSeries() { return fixTypeEl.value !== "movie"; }

  function updateFixSeRow() {
    fixSeRowEl.classList.toggle("show", fixIsSeries());
    updateFixEpLine();
  }

  function updateFixEpLine() {
    var s = fixSeasonEl.value.trim(), e = fixEpisodeEl.value.trim();
    if (fixIsSeries() && s !== "" && e !== "") {
      fixEpLineEl.textContent = "将按 S" + String(Number(s)).padStart(2, "0") +
        "E" + String(Number(e)).padStart(2, "0") + " 修正匹配（季集以填写的为准）";
      fixEpLineEl.classList.add("show");
    } else {
      fixEpLineEl.classList.remove("show");
    }
    updateFixTargetPreview();
  }

  function updateFixTargetPreview() {
    if (!fixTargetEl || !fixChoice) {
      if (fixTargetEl) { fixTargetEl.textContent = ""; fixTargetEl.classList.remove("show"); }
      return;
    }
    var selectedType = fixTypeEl.value === "anime" ? "anime" : fixChoice.media_type;
    var previewItem = {
      media_type: selectedType,
      matched_title: fixChoice.title || "",
      original_title: fixChoice.original_title || fixChoice.title || "",
      year: fixChoice.year || fixYearEl.value.trim(),
      tmdb_id: fixChoice.id,
      season: selectedType === "movie" ? null : Number(fixSeasonEl.value || 1)
    };
    fixTargetEl.textContent = "识别类型：" + (selectedType === "movie" ? "电影" : (selectedType === "anime" ? "动漫" : "剧集")) +
      " · TMDB：" + fixChoice.id + "\n目标位置：" + targetDirText(previewItem);
    fixTargetEl.style.whiteSpace = "pre-wrap";
    fixTargetEl.classList.add("show");
  }

  function openFixModal(item) {
    fixItem = item; fixChoice = null;
    fixFileEl.textContent = item.original;
    var stem = String(item.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase();
    var sameCount = proposals.filter(function (candidate) {
      return String(candidate.path || "/") === String(item.path || "/") &&
        String(candidate.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase() === stem;
    }).length;
    var episodeHint = item.low_confidence && /可能是集数|缺少明确季集编号|没有明确的季集编号/.test(String(item.error || item.warning || ""))
      ? " · " + String(item.error || item.warning) : "";
    fixSrcEl.textContent = "来源：" + (item.path || "/") + episodeHint +
      (sameCount > 1 ? " · 将联动纠错 " + sameCount + " 个同名视频" : "");
    fixTypeEl.value = item.media_type === "movie" ? "movie" : (item.media_type === "anime" ? "anime" : "tv");
    fixQueryEl.value = fixGuessTitle(item);
    fixSeasonEl.value = (item.season !== null && item.season !== undefined) ? item.season : "";
    fixEpisodeEl.value = (item.episode !== null && item.episode !== undefined) ? item.episode : "";
    fixYearEl.value = fixGuessYear(item);
    fixOkBtn.disabled = true;
    fixListEl.innerHTML = '<div class="tmdb-fix-empty">输入剧名后点搜索</div>';
    if (fixTargetEl) { fixTargetEl.textContent = ""; fixTargetEl.classList.remove("show"); }
    fixMaskEl.classList.add("show");
    updateFixSeRow();
    // 后端给出的候选（前 3 名）可直接点选，无需再搜索。
    var cands = (Array.isArray(item.candidates) ? item.candidates : []).filter(function (c) { return c && c.id; });
    if (cands.length) {
      var ctype = fixTypeEl.value === "movie" ? "movie" : "tv";
      renderFixResults(cands.map(function (c) {
        return { id: c.id, media_type: ctype, title: c.title || String(c.id), year: c.year || "",
                 original_title: c.original_title || "", poster: c.poster || "", overview: "",
                 matched_alias: c.matched_alias || "", matched_language: c.matched_language || "" };
      }));
      return;
    }
    if (fixQueryEl.value.trim()) doFixSearch();
  }

  function renderFixResults(list) {
    fixListEl.innerHTML = "";
    if (!list.length) {
      fixListEl.innerHTML = '<div class="tmdb-fix-empty">没有找到结果，换个关键词或类型试试</div>';
      return;
    }
    list.forEach(function (entry) {
      var opt = document.createElement("div"); opt.className = "tmdb-fix-opt";
      if (entry.poster) {
        var img = document.createElement("img"); img.className = "tmdb-fix-poster";
        img.src = "https://image.tmdb.org/t/p/w92" + entry.poster; img.alt = ""; img.loading = "lazy";
        opt.appendChild(img);
      } else {
        var blank = document.createElement("div"); blank.className = "tmdb-fix-noposter"; blank.textContent = "无海报";
        opt.appendChild(blank);
      }
      var info = document.createElement("div"); info.className = "tmdb-fix-info";
      var title = document.createElement("div"); title.className = "tmdb-fix-title"; title.textContent = entry.title;
      var sub = document.createElement("div"); sub.className = "tmdb-fix-sub";
      var badge = document.createElement("span"); badge.className = "tmdb-fix-badge";
      badge.textContent = entry.media_type === "movie" ? "电影" : "剧集";
      sub.appendChild(badge);
      sub.appendChild(document.createTextNode((entry.year || "年份未知") +
        (entry.original_title && entry.original_title !== entry.title ? " · " + entry.original_title : "")));
      if (entry.matched_alias && entry.matched_alias !== entry.title && entry.matched_alias !== entry.original_title) {
        sub.appendChild(document.createTextNode(" · 别名命中：" + entry.matched_alias +
          (entry.matched_language ? " [" + entry.matched_language + "]" : "")));
      }
      info.appendChild(title); info.appendChild(sub);
      if (entry.overview) {
        var ov = document.createElement("div"); ov.className = "tmdb-fix-ov"; ov.textContent = entry.overview;
        info.appendChild(ov);
      }
      var radio = document.createElement("input"); radio.type = "radio"; radio.name = "tmdbFixPick";
      radio.className = "tmdb-fix-radio"; radio.setAttribute("aria-label", "选择 " + entry.title);
      opt.appendChild(info); opt.appendChild(radio);
      opt.addEventListener("click", function () {
        fixChoice = entry; fixOkBtn.disabled = false;
        fixListEl.querySelectorAll(".tmdb-fix-opt").forEach(function (n) { n.classList.remove("sel"); });
        opt.classList.add("sel"); radio.checked = true; updateFixTargetPreview();
      });
      fixListEl.appendChild(opt);
    });
  }

  function doFixSearch() {
    var query = fixQueryEl.value.trim();
    if (!query) { window.addLog("请输入要搜索的影视剧名", "warn"); return; }
    // TMDB 链接 / 纯数字 ID → 直接精确查询，免年份；否则按片名搜索（必须带年份）。
    var isDirect = /(?:themoviedb\.org\/(?:movie|tv)\/\d+|^\d{1,10}$)/.test(query);
    var year = fixYearEl.value.trim();
    if (!isDirect && !/^(?:19|20)\d{2}$/.test(year)) {
      window.addLog("请填写 4 位年份：纠错必须按年份精确匹配，避免同名不同年份", "warn");
      fixYearEl.focus(); return;
    }
    fixChoice = null; fixOkBtn.disabled = true;
    fixSearchBtn.disabled = true; fixSearchBtn.textContent = "查询中…";
    fixListEl.innerHTML = '<div class="tmdb-fix-empty">正在查询 TMDB…</div>';
    post("/api115/tmdb/search", {
      tmdb_token: tmdbTokenValue(), query: query, year: year,
      media_type: fixTypeEl.value, language: langEl.value
    }).then(function (res) {
      if (!res || !res.state || !Array.isArray(res.results))
        throw new Error((res && res.message) || "搜索失败");
      renderFixResults(res.results);
      // ID / 链接直查：只有一条结果，直接选中，点确认即可。
      if (res.direct && res.results.length) {
        var first = fixListEl.querySelector(".tmdb-fix-opt");
        if (first) first.click();
      }
    }).catch(function (e) {
      fixListEl.innerHTML = '<div class="tmdb-fix-empty"></div>';
      fixListEl.firstChild.textContent = "搜索失败：" + e.message;
    }).finally(function () {
      fixSearchBtn.disabled = false; fixSearchBtn.textContent = "搜索";
    });
  }

  fixSearchBtn.addEventListener("click", doFixSearch);
  fixTypeEl.addEventListener("change", updateFixSeRow);
  [fixSeasonEl, fixEpisodeEl].forEach(function (el) {
    el.addEventListener("input", updateFixEpLine);
  });
  fixQueryEl.addEventListener("keydown", function (e) { if (e.key === "Enter") doFixSearch(); });
  fixCancelBtn.addEventListener("click", closeFixModal);
  fixMaskEl.addEventListener("click", function (e) { if (e.target === fixMaskEl) closeFixModal(); });

  fixOkBtn.addEventListener("click", function () {
    if (!fixItem) return;
    // 优先用点选的结果；未点选时允许直接粘贴的 TMDB 链接 / 纯数字 ID。
    var target = fixChoice
      ? "https://www.themoviedb.org/" + fixChoice.media_type + "/" + fixChoice.id
      : fixQueryEl.value.trim();
    if (!target) return;
    if (!fixChoice && !/(?:themoviedb\.org\/(?:movie|tv)\/\d+|^\d{1,10}$)/.test(target)) {
      window.addLog("请先从搜索结果中选择一项，或粘贴 TMDB 链接 / ID", "warn"); return;
    }
    // 剧集可指定季集：都填→强制覆盖；只填一个→提示；都不填→按文件名解析。
    var override = null;
    if (fixIsSeries()) {
      var fs = fixSeasonEl.value.trim(), fe = fixEpisodeEl.value.trim();
      if ((fs === "") !== (fe === "")) {
        window.addLog("季和集需要同时填写，或都留空按文件名解析", "warn"); return;
      }
      if (fs !== "") {
        var ns = Number(fs), ne = Number(fe);
        if (!Number.isInteger(ns) || !Number.isInteger(ne) || ns < 0 || ns > 100 || ne < 0 || ne > 9999) {
          window.addLog("季请输入 0-100 的整数，集请输入 0-9999 的整数", "warn"); return;
        }
        override = { season: ns, episode: ne };
      }
    }
    fixOkBtn.disabled = true; fixOkBtn.textContent = "修正中…";
    rematchItem(fixItem, target, null, override, fixTypeEl.value).then(function () {
      var fixedCount = fixItem.last_fix_group_count || 1;
      window.addLog("已批量修正 " + fixedCount + " 个同名视频：" + fixItem.original + " → " +
        fixItem.matched_title + "；类型：" +
        (fixItem.media_type === "movie" ? "电影" : (fixItem.media_type === "anime" ? "动漫" : "剧集")) +
        "；目标：" + targetDirText(fixItem), "success");
      closeFixModal();
    }).catch(function (e) {
      window.addLog("修正匹配失败：" + e.message, "error");
    }).finally(function () {
      fixOkBtn.textContent = "确认修正匹配结果";
      fixOkBtn.disabled = !fixChoice;
    });
  });

  function buildEditRow(item) {
    // 手动纠错：改文件名（扩展名锁定），或打开「修正匹配信息」弹窗搜索 TMDB 点选正确结果。
    var row = document.createElement("div"); row.className = "tmdb-edit-row";
    var dot = item.original.lastIndexOf(".");
    var ext = dot >= 0 ? item.original.slice(dot) : "";
    var nameInput = document.createElement("input"); nameInput.type = "text";
    nameInput.value = String(item.new_name || item.original);
    if (ext && nameInput.value.slice(-ext.length) === ext)
      nameInput.value = nameInput.value.slice(0, -ext.length);
    nameInput.setAttribute("aria-label", "修改目标文件名（扩展名不可改）");
    var extSpan = document.createElement("span"); extSpan.className = "tmdb-ext"; extSpan.textContent = ext;
    nameInput.addEventListener("input", function () {
      var stem = nameInput.value.trim();
      if (stem) item.new_name = stem + ext;
    });
    var fixBtn = document.createElement("button"); fixBtn.type = "button";
    fixBtn.className = "btn-ghost"; fixBtn.textContent = "修正匹配";
    fixBtn.setAttribute("aria-label", "搜索 TMDB 修正匹配结果");
    fixBtn.addEventListener("click", function () { openFixModal(item); });
    row.appendChild(nameInput); row.appendChild(extSpan); row.appendChild(fixBtn);
    return row;
  }

  function renderProposals() {
    itemsEl.innerHTML = "";
    var proposalFragment = document.createDocumentFragment();
    var ready = 0, low = 0, errors = 0, done = 0, skipped = 0, named = 0;
    var grouped = [], groupMap = {};
    proposals.forEach(function (item) {
      var titleKey = String(item.matched_title || "").trim().toLocaleLowerCase();
      var key = item.tmdb_id
        ? "tmdb:" + String(item.media_type || "") + ":" + String(item.tmdb_id)
        : (titleKey ? "title:" + String(item.media_type || "") + ":" + titleKey + ":" + String(item.year || "")
          : "file:" + String(item.fid || item.original || grouped.length));
      if (!groupMap[key]) {
        groupMap[key] = { key: key, items: [] };
        grouped.push(groupMap[key]);
      }
      groupMap[key].items.push(item);
    });
    proposals.forEach(function (item) {
      if (item.status === "ready") ready++;
      if (item.status === "named") named++;
      if (item.status === "skipped" || (item.status === "unchanged" && !itemNeedsMove(item))) skipped++;
      if (item.low_confidence && item.status === "ready") low++;
      if (item.status === "error") errors++;
      if (item.status === "done") done++;
    });
    grouped.forEach(function (proposalGroup) {
      var groupItems = proposalGroup.items;
      if (groupItems.length > 1) {
        var item = groupItems[0];
        var eligible = groupItems.filter(itemSelectable);
        var selectedCount = eligible.filter(function (entry) { return !!entry.selected; }).length;
        var box = document.createElement("div");
        box.className = "tmdb-item media-preview-card" +
          (groupItems.some(function (entry) { return entry.status === "error"; }) ? " is-error" : "") +
          (groupItems.every(function (entry) { return entry.status === "done"; }) ? " is-done" : "");
        var top = document.createElement("div"); top.className = "media-preview-main";
        if (item.poster_path) {
          var poster = document.createElement("img"); poster.className = "media-preview-poster";
          poster.src = "https://image.tmdb.org/t/p/w185" + item.poster_path; poster.alt = ""; poster.loading = "lazy";
          top.appendChild(poster);
        } else {
          var noPoster = document.createElement("div"); noPoster.className = "media-preview-poster empty";
          noPoster.textContent = "暂无海报"; top.appendChild(noPoster);
        }
        var body = document.createElement("div"); body.className = "media-preview-info";
        var typeLabel = item.media_type === "tv" ? "剧集" : (item.media_type === "anime" ? "动漫" : "电影");
        var badge = document.createElement("span"); badge.className = "media-preview-badge"; badge.textContent = typeLabel;
        var countBadge = document.createElement("span"); countBadge.className = "media-group-count";
        countBadge.textContent = groupItems.length + " 个文件";
        var title = document.createElement("div"); title.className = "media-preview-title";
        title.textContent = item.matched_title || item.original;
        var sub = document.createElement("div"); sub.className = "media-preview-sub";
        sub.textContent = [item.year, item.tmdb_id ? "TMDB " + item.tmdb_id : "", "已合并同一资源"].filter(Boolean).join(" / ");
        body.appendChild(badge); body.appendChild(countBadge); body.appendChild(title); body.appendChild(sub);
        var episodeLabels = groupItems.filter(function (entry) {
          return entry.season !== null && entry.season !== undefined && entry.episode !== null && entry.episode !== undefined;
        }).sort(function (a, b) { return Number(a.season) - Number(b.season) || Number(a.episode) - Number(b.episode); })
          .map(function (entry) { return "S" + String(entry.season).padStart(2, "0") + "E" + String(entry.episode).padStart(2, "0"); });
        if (episodeLabels.length) {
          var episode = document.createElement("div"); episode.className = "media-preview-episodes";
          episode.textContent = "▣ " + (episodeLabels.length > 3
            ? episodeLabels[0] + "–" + episodeLabels[episodeLabels.length - 1]
            : episodeLabels.join("、")); body.appendChild(episode);
        }
        var check = document.createElement("input"); check.type = "checkbox"; check.className = "media-preview-check";
        check.checked = !!eligible.length && selectedCount === eligible.length;
        check.indeterminate = selectedCount > 0 && selectedCount < eligible.length;
        check.disabled = !eligible.length; check.setAttribute("aria-label", "选择资源组 " + (item.matched_title || item.original));
        check.addEventListener("change", function () {
          eligible.forEach(function (entry) { entry.selected = check.checked; });
          renderProposals();
        });
        top.appendChild(body); top.appendChild(check); box.appendChild(top);
        var paths = document.createElement("div"); paths.className = "media-preview-paths";
        var groupFrom = document.createElement("div"); groupFrom.textContent = "📦 已合并 " + groupItems.length + " 个同资源文件"; paths.appendChild(groupFrom);
        if (eligible.length) {
          var groupTo = document.createElement("div"); groupTo.className = "target";
          groupTo.textContent = "→ " + (moveEnabledEl.checked ? targetDirText(item) : "按各集目标名称处理"); paths.appendChild(groupTo);
        }
        box.appendChild(paths);
        var details = document.createElement("details"); details.className = "media-preview-details";
        var detailSummary = document.createElement("summary"); detailSummary.textContent = "查看 " + groupItems.length + " 个文件";
        var detailBody = document.createElement("div"); detailBody.className = "media-preview-detail-body media-group-files";
        groupItems.slice().sort(function (a, b) { return Number(a.season) - Number(b.season) || Number(a.episode) - Number(b.episode); })
          .forEach(function (entry) {
            var row = document.createElement("div"); row.className = "media-group-file";
            var rowTitle = document.createElement("div"); rowTitle.className = "media-group-file-title";
            rowTitle.textContent = (entry.season !== null && entry.episode !== null && entry.season !== undefined && entry.episode !== undefined
              ? "S" + String(entry.season).padStart(2, "0") + "E" + String(entry.episode).padStart(2, "0") + " · " : "") + entry.original;
            row.appendChild(rowTitle);
            var from = document.createElement("div"); from.className = "media-group-file-path"; from.textContent = "📁 " + sourceFilePath(entry); row.appendChild(from);
            if (itemSelectable(entry)) {
              var to = document.createElement("div"); to.className = "media-group-file-path target";
              to.textContent = "→ " + (moveEnabledEl.checked ? targetFilePath(entry) : (entry.new_name || entry.original)); row.appendChild(to);
            }
            if (entry.status === "ready" || entry.status === "named" || entry.status === "unchanged") {
              var editBtn = document.createElement("button"); editBtn.type = "button"; editBtn.className = "btn-ghost";
              editBtn.textContent = "✏️ 编辑此文件"; editBtn.style.cssText = "width:auto;min-height:26px;padding:2px 10px;margin:7px 0 0;font-size:12px";
              var editRow = null;
              editBtn.addEventListener("click", function () {
                if (editRow && editRow.parentNode) { editRow.parentNode.removeChild(editRow); editRow = null; return; }
                editRow = buildEditRow(entry); row.appendChild(editRow);
              });
              row.appendChild(editBtn);
            }
            detailBody.appendChild(row);
          });
        details.appendChild(detailSummary); details.appendChild(detailBody); box.appendChild(details);
        proposalFragment.appendChild(box);
        return;
      }
      var item = groupItems[0];
      var box = document.createElement("div");
      box.className = "tmdb-item media-preview-card" + (item.status === "error" ? " is-error" : "") +
        (item.low_confidence && item.status === "ready" ? " is-low" : "") +
        (item.status === "done" ? " is-done" : "");
      var top = document.createElement("div"); top.className = "media-preview-main";
      if (item.poster_path) {
        var poster = document.createElement("img"); poster.className = "media-preview-poster";
        poster.src = "https://image.tmdb.org/t/p/w185" + item.poster_path; poster.alt = ""; poster.loading = "lazy";
        top.appendChild(poster);
      } else {
        var noPoster = document.createElement("div"); noPoster.className = "media-preview-poster empty";
        noPoster.textContent = "暂无海报"; top.appendChild(noPoster);
      }
      var check = document.createElement("input"); check.type = "checkbox";
      check.className = "media-preview-check";
      check.checked = !!item.selected; check.disabled = !itemSelectable(item);
      check.setAttribute("aria-label", "选择 " + item.original);
      check.addEventListener("change", function () {
        var stem = String(item.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase();
        proposals.forEach(function (candidate) {
          if (String(candidate.path || "/") === String(item.path || "/") &&
              String(candidate.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase() === stem &&
              itemSelectable(candidate)) candidate.selected = check.checked;
        });
        renderProposals();
      });
      var body = document.createElement("div"); body.className = "media-preview-info";
      var typeLabel = item.media_type === "tv" ? "剧集" : (item.media_type === "anime" ? "动漫" : "电影");
      var badge = document.createElement("span"); badge.className = "media-preview-badge"; badge.textContent = typeLabel;
      var title = document.createElement("div"); title.className = "media-preview-title";
      title.textContent = item.matched_title || item.original;
      var sub = document.createElement("div"); sub.className = "media-preview-sub";
      sub.textContent = [item.year, item.tmdb_id ? "TMDB " + item.tmdb_id : "", confidenceText(item),
        item.ai_assisted ? "AI 辅助" + (item.ai_title ? "：" + item.ai_title : "") : ""].filter(Boolean).join(" / ");
      body.appendChild(badge); body.appendChild(title); body.appendChild(sub);
      if (item.season !== null && item.season !== undefined && item.episode !== null && item.episode !== undefined) {
        var episode = document.createElement("div"); episode.className = "media-preview-episodes";
        episode.textContent = "▣ S" + String(item.season).padStart(2, "0") + "E" + String(item.episode).padStart(2, "0") +
          (item.episode_title ? " · " + item.episode_title : ""); body.appendChild(episode);
      }
      /* 自动放行时的说明（TMDB 暂无该集集名、同集多版本已加后缀等）：卡片上直接可见，不用展开详情 */
      if (item.soft_note && item.status !== "named") {
        var softNote = document.createElement("div"); softNote.className = "media-preview-episodes";
        softNote.style.cssText = "color:#e3b341;font-size:11.5px;line-height:1.5;white-space:normal";
        softNote.textContent = "ℹ " + item.soft_note; body.appendChild(softNote);
      }
      top.appendChild(body); top.appendChild(check); box.appendChild(top);

      var paths = document.createElement("div"); paths.className = "media-preview-paths";
      var from = document.createElement("div"); from.textContent = "📁 " + sourceFilePath(item); paths.appendChild(from);
      if (itemSelectable(item)) {
        var to = document.createElement("div"); to.className = "target";
        to.textContent = "→ " + (moveEnabledEl.checked ? targetFilePath(item) : (item.new_name || item.original)); paths.appendChild(to);
      }
      box.appendChild(paths);

      var details = document.createElement("details"); details.className = "media-preview-details";
      var detailSummary = document.createElement("summary"); detailSummary.textContent = "查看整理详情";
      var detailBody = document.createElement("div"); detailBody.className = "media-preview-detail-body";
      var meta = document.createElement("div"); meta.className = "tmdb-meta";
      if (item.status === "error") {
        var err = document.createElement("span"); err.className = "err"; err.textContent = item.error;
        meta.appendChild(err);
      } else if (item.status === "done") {
        var doneText = document.createElement("span"); doneText.className = "ok";
        doneText.textContent = item.did_move && item.did_rename ? "重命名并分类移动完成" :
          (item.did_move ? "分类移动完成" : "重命名完成");
        meta.appendChild(doneText);
        if (item.did_move && item.move_from && item.move_to) {
          var movedResult = document.createElement("div"); movedResult.className = "tmdb-meta";
          movedResult.textContent = "移动结果：" + item.move_from + " → " + item.move_to;
          meta.appendChild(movedResult);
        }
      } else if (item.status === "skipped") {
        var skipText = document.createElement("span"); skipText.className = "ok";
        skipText.textContent = item.error || "名称已经符合规则，本次跳过"; meta.appendChild(skipText);
      } else if (item.status === "unchanged") {
        var unchangedText = document.createElement("span"); unchangedText.className = "tmdb-badge";
        unchangedText.textContent = itemNeedsMove(item) ? "名称已规范 · 等待分类移动" : "名称和目录均已符合规则";
        meta.appendChild(unchangedText);
      } else if (item.status === "named") {
        // 已规范命名：只分类移动，可勾选
        var namedBadge = document.createElement("span"); namedBadge.className = "tmdb-badge";
        namedBadge.textContent = "名称已规范 · 仅移动"; meta.appendChild(namedBadge);
        if (item.warning) {
          var warnBadge = document.createElement("span"); warnBadge.className = "tmdb-badge warn";
          warnBadge.textContent = "⚠ 信息不符"; meta.appendChild(warnBadge);
        }
        var namedBits = [item.media_type === "tv" ? "电视剧" : (item.media_type === "anime" ? "动漫" : "电影"),
          item.matched_title + (item.year ? " (" + item.year + ")" : ""),
          item.tmdb_id ? "tmdbid-" + item.tmdb_id : ""];
        if (item.season !== null && item.episode !== null && item.season !== undefined)
          namedBits.push("S" + String(item.season).padStart(2, "0") + "E" + String(item.episode).padStart(2, "0"));
        if (item.rule_dir) namedBits.push("规则：" + (item.rule_dir.name || item.rule_dir.path || "自定义目录"));
        meta.appendChild(document.createTextNode(namedBits.filter(Boolean).join(" · ")));
        if (item.warning) {
          var warnLine = document.createElement("div"); warnLine.className = "tmdb-meta";
          var warnSpan = document.createElement("span"); warnSpan.className = "warn-text";
          warnSpan.textContent = "⚠ " + item.warning; warnLine.appendChild(warnSpan);
          detailBody.appendChild(warnLine);
          if (item.suggested_name && item.suggested_name !== item.original) {
            var sugLine = document.createElement("div"); sugLine.className = "tmdb-meta";
            sugLine.textContent = "建议纠正为：" + item.suggested_name + " ";
            var applyBtn = document.createElement("button"); applyBtn.type = "button";
            applyBtn.className = "btn-ghost"; applyBtn.textContent = "采用建议名";
            applyBtn.style.cssText = "width:auto;min-height:24px;padding:1px 8px;margin:0;font-size:11.5px";
            applyBtn.addEventListener("click", function () {
              item.new_name = item.suggested_name; item.named = false; item.status = "ready";
              renderProposals();
            });
            sugLine.appendChild(applyBtn); detailBody.appendChild(sugLine);
          }
        }
        if (!moveEnabledEl.checked) {
          var needMove = document.createElement("span"); needMove.className = "ok";
          needMove.textContent = " · 开启“分类移动文件”后可勾选移动";
          meta.appendChild(needMove);
        }
        if (item.rename_error) {
          var namedErr = document.createElement("span"); namedErr.className = "err";
          namedErr.textContent = " · " + item.rename_error; meta.appendChild(namedErr);
        }
      } else {
        var bits = [typeLabel,
          item.matched_title + (item.year ? " (" + item.year + ")" : ""),
          item.tmdb_id ? "tmdbid-" + item.tmdb_id : "",
          confidenceText(item)];
        if (item.matched_alias && item.matched_alias !== item.matched_title)
          bits.push("别名命中：" + item.matched_alias + (item.matched_language ? " [" + item.matched_language + "]" : ""));
        if (item.season !== null && item.episode !== null)
          bits.push("S" + String(item.season).padStart(2, "0") + "E" + String(item.episode).padStart(2, "0"));
        if (item.rule_dir) bits.push("规则：" + (item.rule_dir.name || item.rule_dir.path || "自定义目录"));
        if (item.tmdb_tags && item.tmdb_tags.length) bits.push("TMDB 标签：" + item.tmdb_tags.join("/"));
        meta.textContent = bits.filter(Boolean).join(" · ");
        if (item.tag_hint) {
          var tagNote = document.createElement("span"); tagNote.className = "warn-text";
          tagNote.textContent = " · ℹ " + item.tag_hint; meta.appendChild(tagNote);
        }
        if (item.low_confidence) {
          var warning = document.createElement("span"); warning.className = "warn-text";
          warning.textContent = " · 请人工确认"; meta.appendChild(warning);
        }
        if (item.rename_error) {
          var renameError = document.createElement("span"); renameError.className = "err";
          renameError.textContent = " · " + item.rename_error; meta.appendChild(renameError);
        }
      }
      // 手动纠错入口：可改名（锁定扩展名）或搜索 TMDB 修正匹配结果
      if (item.status === "ready" || item.status === "named") {
        var editBtn = document.createElement("button"); editBtn.type = "button";
        editBtn.className = "btn-ghost"; editBtn.textContent = "✏️ 编辑";
        editBtn.style.cssText = "width:auto;min-height:26px;padding:2px 10px;margin:6px 0 0;font-size:12px;flex:none";
        var editRow = null;
        editBtn.addEventListener("click", function () {
          if (editRow && editRow.parentNode) { editRow.parentNode.removeChild(editRow); editRow = null; return; }
          editRow = buildEditRow(item); detailBody.appendChild(editRow);
        });
        detailBody.appendChild(editBtn);
      }
      detailBody.appendChild(meta); details.appendChild(detailSummary); details.appendChild(detailBody); box.appendChild(details);
      proposalFragment.appendChild(box);
    });
    itemsEl.appendChild(proposalFragment);
    summaryEl.innerHTML = "共 <b>" + proposals.length + "</b> 个视频 · 合并为 <b>" + grouped.length + "</b> 个资源 · 可改名 <b>" + ready +
      "</b> 个" + (named ? " · 已规范可移动 <b>" + named + "</b> 个" : "") +
      (low ? " · 需确认 <b>" + low + "</b> 个" : "") +
      (errors ? " · 未匹配 <b>" + errors + "</b> 个" : "") +
      (skipped ? " · 已规范跳过 <b>" + skipped + "</b> 个" : "") +
      (done ? " · 已完成 <b>" + done + "</b> 个" : "") +
      (lastFilterStats ? "<br>" + filterStatsText(lastFilterStats) : "");
    resultCard.style.display = "block"; updateRenameButton();
  }

  previewBtn.addEventListener("click", function () {
    if (!precheck(true) || scanning) return;
    if (!sourceDirs.length) {
      window.addLog("请先添加待整理目录", "warn"); return;
    }
    var defaultSeason = Number(seasonEl.value);
    if (!Number.isInteger(defaultSeason) || defaultSeason < 0 || defaultSeason > 99) {
      window.addLog("默认季请输入 0 到 99 的整数", "warn"); return;
    }
    // 锁定本次任务的模式，避免扫描期间切换开关造成通知与实际模式不一致。
    // 关闭预览时，扫描识别只是手动整理的内部准备阶段，不应作为独立“扫描预览任务”通知。
    var showManualPreview = manualPreviewEl.checked;
    scanning = true; directExecutePending = false; directManualTaskActive = false;
    targetConflictPaused = false; targetConflictHardBlocked = false;
    if (conflictBannerEl) conflictBannerEl.style.display = "none";
    var seq = ++scanSeq, scanStartedAt = Date.now(), taskPhase = "scan";
    previewBtn.disabled = true; cancelBtn.disabled = false; resultCard.style.display = "none";
    undoBtn.style.display = "none"; lastBatchId = "";
    proposals = []; setTaskProgress("scan", "正在读取 115 视频目录…", 0, 0, sourceDirs.length);
    window.addLog("开始扫描 " + sourceDirs.length + " 个待整理目录：" +
      sourceDirs.map(function (d) { return d.path; }).join("、"), "info");
    var recursive = scanScopeEl.value === "recursive";
    window.addLog(recursive ? "扫描范围：所选目录及全部子目录" : "扫描范围：仅所选目录当前层", "info");
    var allFiles = [], mergedStats = null;
    // 后端任务一次并发读取最多 3 个目录；页面只轮询轻量进度，不再逐目录串行等待。
    var scanChain = scanVideosFast(sourceDirs.map(function (dir) {
      return { cid: String(dir.cid), path: String(dir.path || "/") };
    }), recursive, seq).then(function (part) {
      allFiles = part.files || [];
      mergedStats = part.stats || {};
    });
    scanChain.then(function () {
      if (seq !== scanSeq) throw new Error("__cancel__");
      var files = allFiles;
      lastFilterStats = mergedStats;
      if (!files.length) throw new Error("所选范围内没有找到视频文件");
      if (files.length > 500) throw new Error("筛选后仍超过 500 个视频，请选择更小的目录或提高最小大小");
      if (showManualPreview) {
        sendRemoteTaskNotice("start", "扫描预览任务开始",
          "发现 " + files.length + " 个待分析视频，正在生成识别结果。\n扫描范围：" +
          (scanScopeEl.value === "recursive" ? "包含全部子目录" : "仅当前目录"));
      } else {
        directManualTaskActive = true;
        sendRemoteTaskNotice("start", "手动整理任务开始",
          "发现 " + files.length + " 个待整理视频，正在执行无预览整理。\n扫描范围：" +
          (scanScopeEl.value === "recursive" ? "包含全部子目录" : "仅当前目录"));
        sendRemoteTaskNotice("progress", "手动整理进行中",
          "目录扫描已完成，发现 " + files.length + " 个待分析视频。\n进度：30%");
      }
      setTaskProgress("recognize", filterStatsText(lastFilterStats) + "，正在查询 TMDB…", files.length);
      window.addLog(filterStatsText(lastFilterStats), "info");
      if (showManualPreview) {
        sendRemoteTaskNotice("progress", "扫描预览进行中",
          filterStatsText(lastFilterStats) + "。\n正在查询 TMDB 并生成匹配结果。\n进度：50%");
      }
      taskPhase = "tmdb";
      return previewTmdbAsync(Object.assign({
        tmdb_token: tmdbTokenValue(), media_type: typeEl.value,
        language: langEl.value, default_season: defaultSeason,
        tmdb_target: targetEl.value.trim(),
        skip_named: true, classify_named: true, rules: rules,
        movie_template: selectedTemplate(movieTemplateEl, movieCustomEl),
        tv_template: selectedTemplate(tvTemplateEl, tvCustomEl), files: files,
        persist_attention: true, cookie: resolveCk(), target_preflight: moveEnabledEl.checked
      }, currentFailureContext()), seq, lastFilterStats);
    }).then(function (res) {
      if (seq !== scanSeq) throw new Error("__cancel__");
      if (!res || !res.state || !Array.isArray(res.items))
        throw new Error((res && (res.message || res.error)) || "生成预览失败");
      proposals = res.items;
      proposals.forEach(function (item) {
        // 名称是否需要修改、目录是否需要纠正是两项独立判断。
        var trustedMove = item.status === "named" && item.trusted_target &&
          moveEnabledEl.checked && itemNeedsMove(item);
        item.selected = itemSelectable(item) &&
          (trustedMove || (!item.low_confidence && !item.warning));
      });
      var hasTargetHold = !!res.target_check_error || !!(res.target_conflicts || []).length;
      if (hasTargetHold) setTargetConflictState(res, true);
      if (showManualPreview || hasTargetHold) {
        resultCard.style.display = "";
        renderProposals();
        window.addLog("智能托管改名预览已生成：" + proposals.length + " 个视频", "success");
      } else {
        resultCard.style.display = "none";
        directExecutePending = proposals.some(function (item) { return item.selected && itemSelectable(item); });
        setTaskProgress("ready", "扫描和识别均已完成，正在准备执行可靠匹配项目", allFiles.length);
        window.addLog("扫描识别完成，已关闭预览，准备直接执行可靠匹配项目", "success");
        sendRemoteTaskNotice("progress", "手动整理进行中",
          "TMDB 识别已完成，共生成 " + proposals.length + " 个匹配结果。\n正在筛选可自动执行项目。\n进度：60%");
      }
      if (showManualPreview) {
        sendRemoteTaskNotice("success", "扫描预览任务完成",
          "已生成 " + proposals.length + " 个视频的预览结果。" +
          (lastFilterStats ? "\n" + filterStatsText(lastFilterStats) : ""));
        recordTaskStats("preview", { scanned: allFiles.length, recognized: proposals.length,
          success: proposals.filter(function (x) { return x.status === "ready" || x.status === "named"; }).length,
          failed: proposals.filter(function (x) { return x.status === "error"; }).length,
          attention_count: proposals.filter(function (x) { return x.low_confidence || x.warning; }).length }, scanStartedAt);
      }
      var needsAttention = proposals.filter(function (item) { return item.low_confidence || item.warning; });
      if (Number(res.attention_saved || 0) > 0) {
        window.addLog("已将 " + Number(res.attention_saved) + " 个需确认项目保存到待处理区域", "warn");
        loadFailureRecords();
      }
      if (showManualPreview && needsAttention.length) {
        sendRemoteTaskNotice("attention", "有 " + needsAttention.length + " 个项目需要人工确认",
          needsAttention.slice(0, 12).map(function (item) {
            return "- " + item.original + "：" + (item.warning || "匹配度不足，请选择正确的 TMDB 结果");
          }).join("\n") + "\n\n项目已保存到整理待处理区域，可修正匹配后重试。");
      }
      if (!showManualPreview && !directExecutePending && !hasTargetHold) {
        var pathCorrect = proposals.filter(function (item) {
          return (item.status === "ready" || item.status === "named" || item.status === "unchanged") && !itemNeedsMove(item) &&
            (!renameEnabledEl.checked || item.named || item.new_name === item.original);
        }).length;
        var blocked = proposals.filter(function (item) {
          return itemSelectable(item) && (item.low_confidence || item.warning) &&
            !(item.status === "named" && item.trusted_target && itemNeedsMove(item));
        }).length;
        window.addLog("本次未生成执行任务：目标路径已正确 " + pathCorrect +
          " 个，需要人工确认 " + blocked + " 个，无法识别 " +
          proposals.filter(function (item) { return item.status === "error"; }).length + " 个", "warn");
        sendRemoteTaskNotice("success", "手动整理任务完成",
          "TMDB 识别已完成，但没有符合可靠匹配条件的可执行项目。\n处理进度：100%");
        recordTaskStats("organize", { scanned: allFiles.length, recognized: proposals.length,
          success: 0, failed: 0, attention_count: needsAttention.length }, scanStartedAt);
        directManualTaskActive = false;
      }
    }).catch(function (e) {
      if (e.message === "__cancel__") {
        window.addLog("已取消 TMDB 扫描", "info");
        if (!showManualPreview && directManualTaskActive)
          sendRemoteTaskNotice("error", "手动整理任务已取消", "任务在扫描或识别阶段被取消。");
      }
      else if (e.message === "所选范围内没有找到视频文件") {
        window.addLog(e.message + "，未发送任务通知", "info");
      } else {
        var failureLabel = taskPhase === "scan" ? "读取115目录失败" : "TMDB 识别失败";
        var failureMessage = String(e.message || e);
        if (failureMessage.indexOf(failureLabel) !== 0)
          failureMessage = failureLabel + "：" + failureMessage;
        window.addLog(failureMessage, "error");
        sendRemoteTaskNotice("error", showManualPreview ? "扫描预览任务失败" : "手动整理任务失败", e.message);
      }
      directManualTaskActive = false;
    }).finally(function () {
      if (seq === scanSeq) {
        scanning = false; previewBtn.disabled = false; cancelBtn.disabled = true; setProgress("");
        // renderProposals 在扫描进行中（scanning=true）调用过 updateRenameButton，
        // 按钮会被残留为禁用；扫描状态复位后必须重新计算一次。
        updateRenameButton();
        if (directExecutePending) {
          directExecutePending = false;
          setTimeout(function () { renameBtn.click(); }, 0);
        }
      }
    });
  });

  cancelBtn.addEventListener("click", function () {
    if (!scanning) return;
    if (activeOrganizeJobId) {
      post("/api115/tmdb/organize/cancel", { job_id: activeOrganizeJobId }).catch(function () {});
      window.addLog("已请求取消整理：已在执行的项目会跑完，其余不再执行", "info");
      return;
    }
    if (activeScanJobId) {
      post("/api115/tmdb/scan/cancel", { job_id: activeScanJobId }).catch(function () {});
      activeScanJobId = "";
    }
    if (activePreviewJobId) {
      post("/api115/tmdb/preview/cancel", { job_id: activePreviewJobId }).catch(function () {});
      activePreviewJobId = "";
    }
    scanSeq++; scanning = false; previewBtn.disabled = false; cancelBtn.disabled = true; setProgress("");
    updateRenameButton();
    window.addLog("已请求取消 TMDB 扫描", "info");
  });

  selectSafeBtn.addEventListener("click", function () {
    proposals.forEach(function (item) {
      item.selected = itemSelectable(item) && !item.low_confidence && !item.warning;
    });
    renderProposals();
  });
  selectNoneBtn.addEventListener("click", function () {
    proposals.forEach(function (item) { item.selected = false; }); renderProposals();
  });

  discardBtn.addEventListener("click", function () {
    if (scanning) { window.addLog("正在执行整理，无法取消本次任务", "warn"); return; }
    if (!proposals.length) { resultCard.style.display = "none"; return; }
    if (!window.confirm("取消本次任务？\n\n将丢弃当前预览与勾选结果，不会改动 115 中的任何文件。")) return;
    proposals = []; lastBatchId = ""; undoBtn.style.display = "none";
    resultCard.style.display = "none"; setProgress("");
    window.addLog("已取消本次任务，预览与勾选已丢弃", "info");
  });

  var renameInFlight = false;
  renameBtn.addEventListener("click", function () {
    // 与 scanning 双保险：多条自动触发路径（预览完成后直接执行、手动点击）同一时刻
    // 只允许一个整理请求在途，防止重复提交。
    if (renameInFlight || !precheck(false) || scanning) return;
    if (!renameEnabledEl.checked && !moveEnabledEl.checked) {
      window.addLog("请至少开启“重命名文件”或“分类移动文件”一项", "warn"); return;
    }
    var selected = proposals.filter(function (item) { return item.selected && itemSelectable(item); });
    // 同目录同主文件名的不同封装/扩展名联动执行，选择其中一个即包含整组。
    var selectedKeys = {};
    selected.forEach(function (item) {
      selectedKeys[String(item.path || "/") + "\n" +
        String(item.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase()] = 1;
    });
    proposals.forEach(function (item) {
      var key = String(item.path || "/") + "\n" +
        String(item.original || "").replace(/\.[^.]+$/, "").toLocaleLowerCase();
      if (selectedKeys[key] && itemSelectable(item) && selected.indexOf(item) < 0) selected.push(item);
    });
    if (!selected.length) return;
    var shouldOrganize = moveEnabledEl.checked;
    if (shouldOrganize && (!movieDir || !tvDir)) {
      window.addLog("请先选择电影和电视剧媒体库目录", "warn"); return;
    }
    var renameCount = 0, moveOnly = 0;
    selected.forEach(function (item) {
      if (!renameEnabledEl.checked || item.named) moveOnly++; else renameCount++;
    });
    var isDirectManualRun = directManualTaskActive;
    directManualTaskActive = false;
    var manualTask = newTask("手动"), manualStartedAt = Date.now();
    scanning = true; renameInFlight = true; renameBtn.disabled = true; previewBtn.disabled = true;
    if (shouldOrganize) {
      setTaskProgress("execute", "正在重命名、创建分类目录并移动…", selected.length);
      if (!isDirectManualRun) {
        sendRemoteTaskNotice("start", "手动整理任务开始",
          "准备处理 " + selected.length + " 个视频：重命名 " + renameCount + " 个，仅移动 " + moveOnly + " 个。");
      }
      sendRemoteTaskNotice("progress", "手动整理进行中",
        "已筛选出 " + selected.length + " 个可执行项目，正在重命名、整理字幕并分类移动。\n进度：75%");
      var organizeItems = selected.map(function (item) {
        item.move_from = sourceFilePath(item);
        item.move_to = targetFilePath(item);
        if (renameEnabledEl.checked && item.new_name !== item.original) return item;
        var copied = Object.assign({}, item); copied.new_name = copied.original; copied.named = true; return copied;
      });
      var keepConflictPreview = false;
      organizeAsync({ cookie: resolveCk(), items: organizeItems,
        include_subtitles: includeSubtitlesEl.checked,
        subtitle_keep_language: subtitleKeepLanguageEl.checked,
        subtitle_keep_type: subtitleKeepTypeEl.checked,
        keep_cids: sourceDirs.map(function (d) { return String(d.cid); }),
        movie_cid: movieDir.cid, tv_cid: tvDir.cid,
        anime_cid: animeDir ? animeDir.cid : "",
        movie_path: movieDir ? movieDir.path : "", tv_path: tvDir ? tvDir.path : "",
        anime_path: animeDir ? animeDir.path : "",
        movie_folder_template: selectedTemplate(movieFolderTemplateEl, movieFolderCustomEl),
        tv_folder_template: selectedTemplate(tvFolderTemplateEl, tvFolderCustomEl),
        season_folder_template: selectedTemplate(seasonFolderTemplateEl, seasonFolderCustomEl) }).then(function (res) {
        if (res && res.conflict_pause) {
          keepConflictPreview = true;
          resultCard.style.display = "";
          setTargetConflictState(res, true);
          renderProposals();
          directManualTaskActive = isDirectManualRun && !targetConflictHardBlocked;
          return;
        }
        if (!res || !res.state) throw new Error((res && (res.message || res.error)) || "自动分类失败");
        var byFid = {}; (res.results || []).forEach(function (x) { byFid[x.fid] = x; });
        reportMediaRefresh(res.media_refresh);
        var mergedNames = {};
        selected.forEach(function (item) {
          var result = byFid[item.fid];
          if (result && result.state) {
            item.did_move = true;
            item.did_rename = renameEnabledEl.checked && !item.named && item.new_name !== item.original;
            item.status = "done"; item.selected = false; item.rename_error = "";
            window.addLog("已移动：" + item.move_from + " → " + item.move_to, "success");
            if (item.did_rename)
              window.addLog("已重命名：" + item.original + " → " + item.new_name, "success");
            (result.folder_events || []).forEach(function (folder) {
              addTaskEvent(manualTask,
                (folder.created ? "创建" : "复用") + (folder.kind === "season_folder" ? "季文件夹" : "媒体文件夹"),
                folder.name + "（目录 ID：" + folder.cid + "）", true);
            });
            addTaskEvent(manualTask, "移动视频文件", item.move_from + " → " + item.move_to, true);
            if (item.did_rename)
              addTaskEvent(manualTask, "重命名视频文件", item.original + " → " + item.new_name + "（文件 ID：" + item.fid + "）", true);
            (result.subtitle_results || []).forEach(function (sub) {
              var detail = sub.original + (sub.new_name !== sub.original ? " → " + sub.new_name : "") +
                (shouldOrganize ? " · 已随视频移动" : "");
              addTaskEvent(manualTask, "整理字幕文件", detail, !!sub.state);
              window.addLog((sub.state ? "已整理字幕：" : "字幕整理失败：") + detail,
                sub.state ? "success" : "warn");
            });
            if (result.merged) mergedNames[result.merged] = 1;
          }
          else {
            item.rename_error = (result && result.message) || "整理失败";
            addTaskEvent(manualTask, "整理视频文件", sourceFilePath(item) + "\n" + item.rename_error, false);
          }
        });
        Object.keys(mergedNames).forEach(function (name) {
          window.addLog("已归并入现有文件夹：" + name, "info");
        });
        // 整理后腾空的旧文件夹已自动移入回收站；清理失败只警告，不影响整理结果
        (res.cleanup || []).forEach(function (c) {
          if (c.state) {
            window.addLog("旧文件夹已移入回收站：" + (c.path || c.name), "info");
            addTaskEvent(manualTask, "空文件夹移入回收站",
              (c.path || c.name) + "（目录 ID：" + c.cid + "）", true);
          } else {
            window.addLog("旧文件夹清理失败：" + (c.path || c.name) + " · " + (c.message || ""), "warn");
            addTaskEvent(manualTask, "空文件夹清理",
              (c.path || c.name) + "\n" + (c.message || ""), false);
          }
        });
        notifyTask("分类整理完成：成功 " + res.success + " 个，失败 " + res.failed + " 个", res.failed ? "warn" : "success");
        sendRemoteTaskNotice(res.failed ? "error" : "success", "手动整理任务完成",
          detailedTaskNotice("成功 " + res.success + " 个，失败 " + res.failed + " 个。", manualTask));
        recordTaskStats("organize", { scanned: selected.length, recognized: selected.length,
          renamed: selected.filter(function (x) { return x.did_rename; }).length,
          moved: selected.filter(function (x) { return x.did_move; }).length,
          subtitles: (res.results || []).reduce(function (n, x) { return n + ((x.subtitle_results || []).length); }, 0),
          cleaned: (res.cleanup || []).filter(function (x) { return x.state; }).length,
          success: Number(res.success || 0), failed: Number(res.failed || 0) }, manualStartedAt);
        if (res.batch_id) {
          lastBatchId = res.batch_id;
          undoBtn.style.display = "";
          undoBtn.textContent = "↩ 撤销本次整理";
          undoBtn.disabled = false;
          window.addLog("如需回滚，可点击下方“撤销本次整理”", "info");
        }
      }).catch(function (e) {
        // 请求超时不等于没做：后端可能已经把文件移完，只是响应没回来。
        // 这里不能直接报"失败"，否则用户会重复提交；提示先核对再决定。
        if (e && e.unknownOutcome) {
          window.addLog(e.message, "warn");
          // 结果未知时保留预览，让用户能对照核对，不清空
          keepConflictPreview = true;
          try { var ub = document.getElementById("undoBtn"); } catch (_) {}
        }
        if (e && e.code === "TIMEOUT") {
          window.addLog("整理请求超时：后端可能已经完成部分或全部移动。请先点“撤销最近整理”旁的记录或刷新目录核对，确认后再重试，避免重复处理。", "warn");
        }
        addTaskEvent(manualTask, "分类整理任务", e.message, false);
        notifyTask("分类整理失败：" + e.message, "error");
        sendRemoteTaskNotice("error", "手动整理任务失败",
          detailedTaskNotice("任务执行失败。", manualTask));
      })
        .finally(function () {
          scanning = false; renameInFlight = false; previewBtn.disabled = false; setProgress("");
          loadFailureRecords();
          if (!keepConflictPreview) clearRenamePreview();
          else updateRenameButton();
        });
      return;
    }
    var renameItems = selected.filter(function (item) { return renameEnabledEl.checked && !item.named; });
    var batches = [];
    for (var i = 0; i < renameItems.length; i += 100) batches.push(renameItems.slice(i, i + 100));
    var ok = 0, fail = 0, chain = Promise.resolve();
    if (!isDirectManualRun) {
      sendRemoteTaskNotice("start", "手动重命名任务开始",
        "准备重命名 " + renameItems.length + " 个视频，共 " + batches.length + " 批。");
    }
    sendRemoteTaskNotice("progress", isDirectManualRun ? "手动整理进行中" : "手动重命名进行中",
      "已筛选出 " + renameItems.length + " 个可执行项目，正在批量重命名。\n进度：75%");
    batches.forEach(function (batch, bi) {
      chain = chain.then(function () {
        setProgress("正在重命名第 " + (bi + 1) + "/" + batches.length + " 批…");
        return post("/api115/tmdb/rename", {
          cookie: resolveCk(),
          include_subtitles: includeSubtitlesEl.checked,
          subtitle_keep_language: subtitleKeepLanguageEl.checked,
          subtitle_keep_type: subtitleKeepTypeEl.checked,
          items: batch.map(function (item) {
            return { fid: item.fid, original: item.original, new_name: item.new_name,
              source_cid: item.source_cid };
          })
        }).then(function (res) {
          if (!res || !res.state) throw new Error((res && (res.message || res.error)) || "115 返回失败");
          var resultByFid = {};
          (res.results || []).forEach(function (result) { resultByFid[String(result.fid)] = result; });
          batch.forEach(function (item) {
            var result = resultByFid[String(item.fid)];
            if (result && result.state) {
              item.did_rename = true; item.did_move = false;
              item.status = "done"; item.selected = false; item.rename_error = ""; ok++;
              window.addLog("已重命名：" + item.original + " → " + item.new_name, "success");
              addTaskEvent(manualTask, "重命名视频文件",
                item.original + " → " + item.new_name + "（文件 ID：" + item.fid + "）", true);
            } else {
              var reason = (result && result.message) || res.message || "115 返回失败";
              item.rename_error = "重命名失败：" + reason; fail++;
              window.addLog(item.original + " 重命名失败：" + reason, "error");
              addTaskEvent(manualTask, "重命名视频文件", item.original + "\n" + reason, false);
            }
          });
          (res.subtitle_results || []).forEach(function (sub) {
            var detail = sub.original + (sub.new_name !== sub.original ? " → " + sub.new_name : "");
            addTaskEvent(manualTask, "重命名字幕文件", detail, !!sub.state);
            window.addLog((sub.state ? "已重命名字幕：" : "字幕重命名失败：") + detail,
              sub.state ? "success" : "warn");
          });
          sendRemoteTaskNotice("progress", "手动重命名进行中",
            "已完成第 " + (bi + 1) + "/" + batches.length + " 批。\n当前成功 " + ok + " 个，失败 " + fail + " 个。\n进度：" +
            Math.round((bi + 1) * 100 / Math.max(batches.length, 1)) + "%");
        }).catch(function (e) {
          fail += batch.length;
          batch.forEach(function (item) { item.rename_error = "重命名失败：" + e.message; });
          batch.forEach(function (item) { addTaskEvent(manualTask, "重命名视频文件", item.original + "\n" + e.message, false); });
          window.addLog("第 " + (bi + 1) + " 批重命名失败：" + e.message, "error");
          sendRemoteTaskNotice("progress", "手动重命名进行中",
            "第 " + (bi + 1) + "/" + batches.length + " 批处理失败，任务继续。\n当前成功 " + ok + " 个，失败 " + fail + " 个。");
        });
      });
    });
    chain.finally(function () {
      scanning = false; renameInFlight = false; previewBtn.disabled = false; setProgress("");
      notifyTask("TMDB 重命名完成：成功 " + ok + " 个，失败 " + fail + " 个", fail ? "warn" : "success");
      sendRemoteTaskNotice(fail ? "error" : "success", isDirectManualRun ? "手动整理任务完成" : "重命名任务完成",
        detailedTaskNotice("成功 " + ok + " 个，失败 " + fail + " 个。", manualTask));
      recordTaskStats("rename", { scanned: renameItems.length, recognized: renameItems.length,
        renamed: ok, success: ok, failed: fail }, manualStartedAt);
      loadFailureRecords();
      clearRenamePreview();
    });
  });

  typeEl.addEventListener("change", function () {
    seasonEl.disabled = typeEl.value === "movie";
  });
  generateTemplateBtn.addEventListener("click", generateTemplateFromSample);
  templateSampleEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); generateTemplateFromSample(); }
  });
  clearSampleBtn.addEventListener("click", function () {
    templateSampleEl.value = ""; sampleResultEl.style.color = "#9aa4b2";
    sampleResultEl.textContent = "自动识别标题、年份、TMDB ID、季集编号和集名；扩展名不会写入模板。";
    templateSampleEl.focus();
  });
  generateFolderTemplateBtn.addEventListener("click", generateFolderTemplateFromSample);
  folderTemplateSampleEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); generateFolderTemplateFromSample(); }
  });
  clearFolderSampleBtn.addEventListener("click", function () {
    folderTemplateSampleEl.value = ""; folderSampleResultEl.style.color = "#9aa4b2";
    folderSampleResultEl.textContent = "选择文件夹类型，输入一个实际名称，即可自动生成相应模板。";
    folderTemplateSampleEl.focus();
  });
  [renameEnabledEl, moveEnabledEl].forEach(function (control) { control.addEventListener("change", function () {
    if (proposals.length) renderProposals(); else updateRenameButton();
  }); });

  function doUndo(batchId) {
    if (!precheck(false) || scanning) return;
    if (!window.confirm("将把该批整理的文件移回来源目录并改回原名。\n\n确定撤销吗？")) return;
    undoBtn.disabled = true; autoUndoBtn.disabled = true;
    sendRemoteTaskNotice("start", "撤销整理开始", "正在撤销最近一次整理，并检查本次整理时新建的文件夹。");
    sendRemoteTaskNotice("progress", "撤销整理进行中", "正在恢复文件原名与原目录，完成后将清理本次整理时新建的空文件夹。");
    post("/api115/tmdb/undo", { cookie: resolveCk(), batch_id: batchId || "" }).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "撤销失败");
      window.addLog("撤销完成：成功 " + res.success + " 个，失败 " + res.failed + " 个（批次 " + res.batch_id + "）",
        (res.failed || res.folders_failed) ? "warn" : "success");
      (res.details || []).forEach(function (d) {
        if (!d.state) window.addLog("撤销失败：" + (d.name || d.fid) + " · " + (d.message || ""), "error");
      });
      (res.folder_details || []).forEach(function (d) {
        window.addLog((d.state ? "已撤销新建文件夹：" : "新建文件夹撤销失败：") + (d.name || d.cid) +
          (d.message ? " · " + d.message : ""), d.state ? "success" : "warn");
      });
      var undoHasFailure = Number(res.failed || 0) + Number(res.folders_failed || 0) > 0;
      sendRemoteTaskNotice(undoHasFailure ? "error" : "success", undoHasFailure ? "撤销整理部分失败" : "撤销整理完成",
        "文件恢复成功 " + res.success + " 个，失败 " + res.failed + " 个；新建文件夹撤销 " +
        Number(res.folders_removed || 0) + " 个，失败 " + Number(res.folders_failed || 0) + " 个。");
      if (batchId && batchId === lastBatchId) { lastBatchId = ""; undoBtn.style.display = "none"; }
    }).catch(function (e) {
      window.addLog("撤销失败：" + e.message, "error");
      sendRemoteTaskNotice("error", "撤销整理失败", e.message);
    }).finally(function () { undoBtn.disabled = !lastBatchId; autoUndoBtn.disabled = false; });
  }
  undoBtn.addEventListener("click", function () { doUndo(lastBatchId); });
  autoUndoBtn.addEventListener("click", function () { doUndo(""); });

  if (autoCancelBtn) {
    autoCancelBtn.addEventListener("click", function () {
      if (autoCancelBtn.disabled) return;
      autoCancelBtn.disabled = true;
      post("/api115/tmdb/auto/cancel", {}).then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "取消失败");
        window.addLog("已请求取消当前整理任务，正在停止…", "info");
        autoStateRevision++; refreshAutoStatus();
      }).catch(function (e) {
        autoCancelBtn.disabled = false;
        window.addLog("取消整理任务失败：" + e.message, "error");
      });
    });
  }

  function autoConfig() {
    return Object.assign({
      cookie: resolveCk(), tmdb_token: tmdbTokenValue(), media_type: typeEl.value,
      language: langEl.value, default_season: Number(seasonEl.value) || 1,
      tmdb_target: targetEl.value.trim(), movie_template: selectedTemplate(movieTemplateEl, movieCustomEl),
      tv_template: selectedTemplate(tvTemplateEl, tvCustomEl), skip_named: true,
      classify_named: true,
      source_cids: sourceDirs.map(function (d) { return String(d.cid); }),
      source_paths: sourceDirs.map(function (d) { return String(d.path || "/"); }),
      movie_cid: movieDir && movieDir.cid, tv_cid: tvDir && tvDir.cid,
      anime_cid: animeDir ? animeDir.cid : "",
      movie_path: movieDir ? movieDir.path : "", tv_path: tvDir ? tvDir.path : "",
      anime_path: animeDir ? animeDir.path : "", rules: rules,
      recursive: scanScopeEl.value === "recursive", min_size_mb: minSizeEnabledEl.checked ? Number(minSizeEl.value) || 0 : 0,
      skip_sample: skipSampleEl.checked, skip_dot: skipDotEl.checked, allow_iso: allowIsoEl.checked,
      allow_strm: allowStrmEl.checked, allow_non_bluray_m2ts: allowNonBlurayM2tsEl.checked,
      interval_minutes: autoIntervalMinutes(),
      watch_enabled: watchEnabledEl.checked, watch_interval_seconds: 90,
      movie_folder_template: selectedTemplate(movieFolderTemplateEl, movieFolderCustomEl),
      tv_folder_template: selectedTemplate(tvFolderTemplateEl, tvFolderCustomEl),
      season_folder_template: selectedTemplate(seasonFolderTemplateEl, seasonFolderCustomEl),
      confidence: Number(autoConfidenceEl.value), run_now: true,
      rename_enabled: renameEnabledEl.checked, move_enabled: moveEnabledEl.checked,
      include_subtitles: includeSubtitlesEl.checked,
      subtitle_keep_language: subtitleKeepLanguageEl.checked,
      subtitle_keep_type: subtitleKeepTypeEl.checked, notify: notificationConfig()
    }, phoneTimeContext());
  }

  var autoTogglePending = false;
  var autoIntervalSyncTimer = null;
  var autoStateRevision = 0;
  var autoStatusSequence = 0;
  var autoProgressShown = false;
  var autoFastTimer = null;
  var autoKnownEnabled = null;
  var autoIntervalSyncQueued = false;

  function syncAutoIntervalNow() {
    savePrefs();
    if (autoTogglePending) { autoIntervalSyncQueued = true; return; }
    if (autoKnownEnabled !== true && !autoEnabledEl.checked) return;
    if (!validateAutoInterval()) return;
    autoTogglePending = true; autoStateRevision++;
    autoStatusEl.textContent = "正在应用新的自动扫描间隔…";
    var payload = Object.assign({ interval_minutes: autoIntervalMinutes() }, phoneTimeContext());
    post("/api115/tmdb/auto/interval", payload).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "更新失败");
      window.addLog("自动扫描间隔已立即更新为 " + res.interval_minutes + " 分钟", "success");
    }).catch(function (e) {
      window.addLog("更新自动扫描间隔失败：" + e.message, "error");
    }).finally(function () {
      autoTogglePending = false; autoStateRevision++; refreshAutoStatus();
      if (autoIntervalSyncQueued) {
        autoIntervalSyncQueued = false; scheduleAutoIntervalSync();
      }
    });
  }

  function scheduleAutoIntervalSync() {
    savePrefs();
    if (autoIntervalSyncTimer) clearTimeout(autoIntervalSyncTimer);
    autoIntervalSyncTimer = setTimeout(syncAutoIntervalNow, 350);
  }

  function renderAutoStatus(status) {
    if (autoTogglePending) return;
    var enabled = !!(status && status.enabled), running = !!(status && status.running);
    autoKnownEnabled = enabled;
    autoEnabledEl.checked = enabled;
    // 不管这次运行是定时任务、手动立即扫描还是目录体积监听触发的，
    // 只要 running 为真就说明有整理任务占着执行锁，随时都可以点取消。
    if (autoCancelBtn) {
      autoCancelBtn.style.display = running ? "" : "none";
      if (!running) autoCancelBtn.disabled = false;
    }
    if (running && status.progress && status.progress.stage) {
      setTaskProgress(status.progress.stage, status.progress.detail || "处理中…",
        status.progress.found == null ? null : status.progress.found, null, 0);
      autoProgressShown = true;
    } else if (autoProgressShown) { autoProgressShown = false; setProgress(""); }
    if (!enabled && !running && !status.last_result) { autoStatusEl.textContent = "定时自动整理未开启；仍可随时立即扫描。"; return; }
    if (!enabled && running) { autoStatusEl.textContent = "正在执行本次扫描整理…"; return; }
    var text = running ? "正在扫描整理…" : (enabled ? "自动整理已开启" : "本次自动任务已完成");
    if (status.next_run && !running) text += " · 下次：" + new Date(status.next_run * 1000).toLocaleString();
    if (status.last_result) text += "\n上次：扫描 " + (status.last_result.scanned || 0) + " 个，成功 " +
      (status.last_result.success || 0) + " 个，失败 " + (status.last_result.failed || 0) + " 个" +
      (status.last_result.cancelled ? "（已手动取消）" : "");
    autoStatusEl.style.whiteSpace = "pre-line"; autoStatusEl.textContent = text;
  }

  var autoStatusFailures = 0, autoStatusInflight = false;

  function refreshAutoStatus() {
    if (!(window.getMode && window.getMode() === "proxy")) return;
    // 上一次请求还没回来就不再叠加新的：慢响应+定时器叠加会导致乱序、状态长时间不更新。
    if (autoStatusInflight) return;
    autoStatusInflight = true;
    var requestRevision = autoStateRevision;
    var requestSequence = ++autoStatusSequence;
    post("/api115/tmdb/auto/status", { }).then(function (res) {
      autoStatusInflight = false;
      if (autoStatusFailures >= 3) {
        window.addLog("后端状态已恢复", "success");
      }
      autoStatusFailures = 0;
      if (!res || !res.state) return;
      // 丢弃操作前发出的旧响应，以及比已处理响应更早返回的乱序响应。
      if (requestRevision !== autoStateRevision || requestSequence < autoStatusSequence || autoTogglePending) return;
      renderAutoStatus(res);
      renderWatchStatus(res);
      if (res.running && !autoFastTimer) {
        autoFastTimer = setTimeout(function () { autoFastTimer = null; refreshAutoStatus(); }, 1500);
      }
      var run = Number(res.last_run) || 0;
      if (run && run > lastAutoNoticeRun && res.last_result) {
        lastAutoNoticeRun = run;
        var result = res.last_result;
        var message = result.cancelled ? "任务已被手动取消" :
          ("自动任务完成：重命名 " + (result.renamed || 0) + " 个，移动 " +
          (result.moved || 0) + " 个，失败 " + (result.failed || 0) + " 个");
        notifyTask(message, result.cancelled ? "warn" : (result.state === 0 || result.failed ? "warn" : "success"));
        loadFailureRecords();
      }
    }).catch(function (e) {
      autoStatusInflight = false;
      // 有长业务请求占着（串行后端）时，状态请求排队超时是预期现象，不计入失联。
      if (window.hasLongProxyRequest && window.hasLongProxyRequest()) return;
      autoStatusFailures++;
      // 连续 3 次拿不到状态：不再保留"正在执行"的假象，明确告诉用户后端失联。
      if (autoStatusFailures === 3) {
        window.addLog("无法获取整理任务状态（" + (e && e.message ? e.message : "未知错误") +
          "），后端可能繁忙或已停止；任务是否完成请稍后再看", "warn");
        if (autoCancelBtn) autoCancelBtn.style.display = "none";
        setProgress("");
        autoProgressShown = false;
        autoStatusEl.textContent = "与后端失联：无法确认任务状态，正在重试…";
      }
    });
  }

  autoEnabledEl.addEventListener("change", function () {
    if (autoTogglePending) return;
    if (autoEnabledEl.checked) {
      if (!precheck(true) || !sourceDirs.length ||
          (!renameEnabledEl.checked && !moveEnabledEl.checked) ||
          (moveEnabledEl.checked && (!movieDir || !tvDir))) {
        autoEnabledEl.checked = false;
        window.addLog(!sourceDirs.length ? "请先添加待整理目录" :
          ((!renameEnabledEl.checked && !moveEnabledEl.checked) ? "请至少开启重命名或分类移动一项" :
           "分类移动需要先选择电影和电视剧媒体库目录"), "warn");
        return;
      }
      if (!validateAutoInterval()) { autoEnabledEl.checked = false; return; }
      var config = autoConfig(); config.run_now = false;
      autoTogglePending = true; autoStateRevision++; autoEnabledEl.disabled = true;
      autoStatusEl.textContent = "正在开启定时自动整理…";
      post("/api115/tmdb/auto/start", config).then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "开启失败");
        autoKnownEnabled = true;
        savePrefs(); renderAutoStatus({ enabled: true, running: false, next_run: res.next_run });
        window.addLog("定时自动整理已开启", "success");
      }).catch(function (e) {
        autoEnabledEl.checked = false; savePrefs();
        window.addLog("开启自动整理失败：" + e.message, "error");
      }).finally(function () {
        autoTogglePending = false; autoStateRevision++; autoEnabledEl.disabled = false; refreshAutoStatus();
        if (autoIntervalSyncQueued) { autoIntervalSyncQueued = false; scheduleAutoIntervalSync(); }
      });
    } else {
      autoTogglePending = true; autoStateRevision++; autoEnabledEl.disabled = true;
      autoStatusEl.textContent = "正在关闭定时自动整理…";
      post("/api115/tmdb/auto/stop", {}).then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "停止失败");
        autoKnownEnabled = false;
        savePrefs(); renderAutoStatus({ enabled: false }); window.addLog("定时自动整理已关闭", "info");
      }).catch(function (e) {
        autoEnabledEl.checked = true; window.addLog("关闭自动整理失败：" + e.message, "error");
      }).finally(function () {
        autoTogglePending = false; autoStateRevision++; autoEnabledEl.disabled = false; refreshAutoStatus();
        autoIntervalSyncQueued = false;
      });
    }
  });
  var watchTogglePending = false;

  function renderWatchStatus(status) {
    if (watchTogglePending) return;
    var enabled = !!(status && status.watch_enabled);
    watchEnabledEl.checked = enabled;
    if (!enabled) { watchStatusEl.textContent = "目录体积监听未开启。"; return; }
    var text = "目录体积监听中";
    if (status.watch_interval_seconds) text += "（空闲每 " + status.watch_interval_seconds + " 秒、" +
      "活跃每 " + (status.watch_active_interval_seconds || 15) + " 秒检查一次）";
    watchStatusEl.textContent = text + "；跟定时自动整理互不依赖。";
  }

  watchEnabledEl.addEventListener("change", function () {
    if (watchTogglePending) return;
    if (watchEnabledEl.checked) {
      if (!precheck(true) || !sourceDirs.length ||
          (!renameEnabledEl.checked && !moveEnabledEl.checked) ||
          (moveEnabledEl.checked && (!movieDir || !tvDir))) {
        watchEnabledEl.checked = false;
        window.addLog(!sourceDirs.length ? "请先添加待整理目录" :
          ((!renameEnabledEl.checked && !moveEnabledEl.checked) ? "请至少开启重命名或分类移动一项" :
           "分类移动需要先选择电影和电视剧媒体库目录"), "warn");
        return;
      }
      var config = autoConfig(); config.watch_enabled = true; config.run_now = false;
      watchTogglePending = true; watchEnabledEl.disabled = true;
      watchStatusEl.textContent = "正在开启目录体积监听…";
      post("/api115/tmdb/watch/start", config).then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "开启失败");
        savePrefs();
        renderWatchStatus({ watch_enabled: true, watch_interval_seconds: res.watch_interval_seconds,
          watch_active_interval_seconds: res.watch_active_interval_seconds });
        window.addLog("目录体积监听已开启", "success");
      }).catch(function (e) {
        watchEnabledEl.checked = false; savePrefs();
        window.addLog("开启目录体积监听失败：" + e.message, "error");
      }).finally(function () {
        watchTogglePending = false; watchEnabledEl.disabled = false; refreshAutoStatus();
      });
    } else {
      watchTogglePending = true; watchEnabledEl.disabled = true;
      watchStatusEl.textContent = "正在关闭目录体积监听…";
      post("/api115/tmdb/watch/stop", {}).then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "停止失败");
        savePrefs(); renderWatchStatus({ watch_enabled: false });
        window.addLog("目录体积监听已关闭", "info");
      }).catch(function (e) {
        watchEnabledEl.checked = true; window.addLog("关闭目录体积监听失败：" + e.message, "error");
      }).finally(function () {
        watchTogglePending = false; watchEnabledEl.disabled = false; refreshAutoStatus();
      });
    }
  });

  var notifyAutoSaveTimer = null;
  function autoSaveNotifySettings() {
    if (notifyAutoSaveTimer) clearTimeout(notifyAutoSaveTimer);
    notifyAutoSaveTimer = setTimeout(function () {
      savePrefs();
      post("/api115/notify/config", { action: "save", notify: notificationConfig() }).then(function (res) {
        if (res && res.state) notifyStatusEl.textContent = "通知设置已自动保存。";
      }).catch(function (e) { notifyStatusEl.textContent = "自动保存失败：" + e.message; });
    }, 250);
  }
  notifyProviderEl.addEventListener("change", function () { updateNotifyProviderUi(); autoSaveNotifySettings(); });
  $("tmdbNotifyExternalDetails").addEventListener("change", autoSaveNotifySettings);
  $("mediaHookSaveBtn").addEventListener("click", function () { saveMediaHookConfig(false); });
  $("mediaHookTestBtn").addEventListener("click", testMediaRefresh);
  $("mediaHookEnabled").addEventListener("change", function () { saveMediaHookConfig(true); });
  loadMediaHookConfig();
  $("aiSaveBtn").addEventListener("click", function () { saveAiConfig(false).catch(function () {}); });
  $("aiTestBtn").addEventListener("click", testAi);
  $("aiEnabled").addEventListener("change", function () { saveAiConfig(true).catch(function () {}); });
  loadAiConfig();
  [notifyEnabledEl, notifySptEl, notifyAppTokenEl, notifyUidEl, notifyWebhookEl,
   notifyStartEl, notifyProgressEl, notifySuccessEl, notifyErrorEl,
   notifyAttentionEl, notifySuccessModeEl, notifyHealthEl, notifyDailyEl, notifyDailyTimeEl]
    .forEach(function (el) { el.addEventListener("change", autoSaveNotifySettings); });
  notifyDailyEl.addEventListener("change", updateCompactSettingsUi);
  notifySaveBtn.addEventListener("click", function () {
    notifySaveBtn.disabled = true; notifyStatusEl.textContent = "正在安全保存到本机后端…";
    post("/api115/notify/config", { action: "save", notify: notificationConfig() }).then(function (res) {
      if (!res || !res.state) throw new Error((res && res.message) || "保存失败");
      savePrefs();
      applyNotificationConfig(res.notify);
      notifyStatusEl.textContent = "已保存；通知密钥会随全部备份一起导出。";
      window.addLog("通知设置已保存到本机后端", "success");
    }).catch(function (e) { notifyStatusEl.textContent = "保存失败：" + e.message; })
      .finally(function () { notifySaveBtn.disabled = false; });
  });
  notifyTestBtn.addEventListener("click", function () {
    var config = notificationConfig(); config.enabled = true;
    notifyTestBtn.disabled = true; notifyStatusEl.textContent = "正在发送测试通知…";
    post("/api115/notify/send", { notify: config, stage: "test",
      title: "115 智能托管测试", content: "通知配置成功，后续会在任务完成后发送包含改名、移动、字幕、空文件夹清理和失败原因的详细汇总。" })
      .then(function (res) {
        if (!res || !res.state) throw new Error((res && res.message) || "发送失败");
        notifyStatusEl.textContent = (notifyProviderEl.value === "system" ? "测试成功，请查看系统通知(首次使用会请求通知权限)。" : "测试成功，可以正常接收任务通知。");
        window.addLog("测试通知发送成功", "success");
      }).catch(function (e) {
        notifyStatusEl.textContent = "测试失败：" + e.message;
        window.addLog("测试通知失败：" + e.message, "error");
      }).finally(function () { notifyTestBtn.disabled = false; });
  });
  function sendDailyReport() {
    notifyDailyBtn.disabled = true;
    post("/api115/notify/report", { days: 1 }).then(function (res) {
      if (res && res.skipped) {
        notifyStatusEl.textContent = res.message || "统计周期内没有任务，无需发送。";
        return;
      }
      notifyStatusEl.textContent = "日报已加入发送队列。";
      setTimeout(refreshNotificationRecords, 600);
    }).catch(function (e) { notifyStatusEl.textContent = "报告发送失败：" + e.message; })
      .finally(function () { notifyDailyBtn.disabled = false; });
  }
  notifyDailyBtn.addEventListener("click", sendDailyReport);
  try { localStorage.removeItem("tmdb_task_logs_v1"); } catch (e) {}
  loadPrefs();
  loadNotificationConfig().then(refreshNotificationRecords);
  refreshCk();

  /* 整理历史：撤销前先看清这一批改了什么，可撤销任意一批（不只最近一批） */
  var histBtn = $("tmdbUndoHistBtn"), histBox = null;
  if (histBtn) histBtn.addEventListener("click", function () {
    if (histBox && histBox.parentNode) { histBox.parentNode.removeChild(histBox); histBox = null; return; }
    histBtn.disabled = true;
    post("/api115/tmdb/undo/list", { limit: 20 }).then(function (res) {
      histBtn.disabled = false;
      histBox = document.createElement("div");
      histBox.className = "task-progress-detail";
      histBox.style.cssText = "margin-top:8px;white-space:normal;max-height:360px;overflow:auto";
      var bs = (res && res.batches) || [];
      if (!bs.length) histBox.textContent = "暂无可撤销的整理记录";
      bs.forEach(function (b) {
        var d = document.createElement("details"); d.style.margin = "6px 0";
        var sm = document.createElement("summary");
        sm.textContent = new Date((b.time || 0) * 1000).toLocaleString() + " · " + b.count + " 个文件" +
          (b.created_dirs ? " · 新建目录 " + b.created_dirs : "");
        d.appendChild(sm);
        (b.items || []).forEach(function (it) {
          var r = document.createElement("div"); r.style.cssText = "font-size:12px;opacity:.85;word-break:break-all";
          r.textContent = it.original + " → " + it.new_name; d.appendChild(r);
        });
        if (b.count > (b.items || []).length) {
          var more = document.createElement("div"); more.style.fontSize = "12px";
          more.textContent = "… 另有 " + (b.count - b.items.length) + " 个"; d.appendChild(more);
        }
        var u = document.createElement("button"); u.className = "btn-ghost"; u.type = "button";
        u.style.marginTop = "6px"; u.textContent = "↩ 撤销这一批";
        u.addEventListener("click", function () { doUndo(b.batch_id); });
        d.appendChild(u); histBox.appendChild(d);
      });
      histBtn.parentNode.parentNode.insertBefore(histBox, histBtn.parentNode.nextSibling);
    }).catch(function (e) { histBtn.disabled = false; window.addLog("读取整理历史失败：" + e.message, "error"); });
  });
  refreshAutoStatus();
  loadFailureRecords();
  window.setInterval(refreshAutoStatus, 5000);
  window.setInterval(refreshNotificationRecords, 15000);
})();
