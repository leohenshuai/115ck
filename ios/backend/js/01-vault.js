/* ============ 安全存储：主密码 + PBKDF2/AES-GCM 加密 CK ============
   主密钥只保存在内存变量，绝不写入任何存储；
   localStorage 仅存 salt + 加密 verifier + 加密后的 CK 列表（base64，含随机 IV）。 */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var SALT_KEY = "ck115_sec_salt";        // PBKDF2 随机盐（base64）
  var VER_KEY = "ck115_sec_verifier";     // 加密后的校验串（验证密码是否正确）
  var DATA_KEY = "ck115_manager_list_enc"; // 加密后的 CK 列表
  var LEGACY_KEY = "ck115_manager_list";   // 旧版明文 key（迁移后即删除）
  var SECRETS_KEY = "ck115_secrets_enc";   // 加密后的其它凭证（TMDB token、通知密钥）
  var VERIFIER_TEXT = "115ck-vault-ok";
  var PBKDF2_ITER = 210000;               // ≥200000 次迭代
  var AUTO_LOCK_MS = 10 * 60 * 1000;      // 页面隐藏超过 10 分钟自动锁定

  var masterKey = null; // CryptoKey，仅内存
  var hiddenAt = 0;

  function b64encode(buf) {
    var bytes = new Uint8Array(buf), s = "";
    for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    return btoa(s);
  }
  function b64decode(b64) {
    var s = atob(b64), bytes = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) bytes[i] = s.charCodeAt(i);
    return bytes;
  }
  function deriveKey(password, saltBytes) {
    return crypto.subtle.importKey("raw", new TextEncoder().encode(password),
      "PBKDF2", false, ["deriveKey"]).then(function (base) {
        return crypto.subtle.deriveKey(
          { name: "PBKDF2", salt: saltBytes, iterations: PBKDF2_ITER, hash: "SHA-256" },
          base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
      });
  }
  function encryptText(key, text) {
    var iv = crypto.getRandomValues(new Uint8Array(12)); // 每次随机 IV
    return crypto.subtle.encrypt({ name: "AES-GCM", iv: iv }, key,
      new TextEncoder().encode(text)).then(function (ct) {
        var out = new Uint8Array(iv.length + ct.byteLength);
        out.set(iv, 0);
        out.set(new Uint8Array(ct), iv.length);
        return b64encode(out.buffer);
      });
  }
  function decryptText(key, b64) {
    var data = b64decode(b64);
    return crypto.subtle.decrypt({ name: "AES-GCM", iv: data.slice(0, 12) },
      key, data.slice(12)).then(function (pt) {
        return new TextDecoder().decode(pt);
      });
  }

  function isSetUp() {
    return !!localStorage.getItem(SALT_KEY) || !!localStorage.getItem(FACE_FLAG) || !!localStorage.getItem(FACE_VER);
  }
  function isUnlocked() { return !!masterKey; }

  function setUp(password) {
    var salt = crypto.getRandomValues(new Uint8Array(16));
    return deriveKey(password, salt).then(function (key) {
      return encryptText(key, VERIFIER_TEXT).then(function (ver) {
        localStorage.setItem(SALT_KEY, b64encode(salt));
        localStorage.setItem(VER_KEY, ver);
        masterKey = key;
      });
    });
  }
  function unlock(password) {
    var saltB64 = localStorage.getItem(SALT_KEY), ver = localStorage.getItem(VER_KEY);
    if (!saltB64 || !ver) return Promise.resolve(false);
    return deriveKey(password, b64decode(saltB64)).then(function (key) {
      return decryptText(key, ver).then(function (text) {
        if (text === VERIFIER_TEXT) { masterKey = key; return true; }
        return false;
      }).catch(function () { return false; });
    });
  }
  function saveList(list) {
    if (!masterKey) return Promise.reject(new Error("locked"));
    return encryptText(masterKey, JSON.stringify(list)).then(function (b64) {
      localStorage.setItem(DATA_KEY, b64);
    });
  }
  function loadList() {
    var key = masterKey;
    if (!key) return Promise.resolve([]);
    var legacy = localStorage.getItem(LEGACY_KEY);
    var enc = localStorage.getItem(DATA_KEY);

    function readList(ciphertext) {
      if (ciphertext === null) return Promise.resolve([]);
      return Promise.resolve().then(function () {
        return decryptText(key, ciphertext);
      }).then(function (text) {
        var list = JSON.parse(text);
        if (!Array.isArray(list)) throw new Error("加密 CK 列表格式无效");
        return list;
      });
    }

    return readList(enc).then(function (list) {
      if (legacy === null) return list;
      var old = JSON.parse(legacy);
      if (!Array.isArray(old)) throw new Error("旧版 CK 列表格式无效");

      // 上一次可能已经写入密文，但在删除旧列表前被中断。
      var existing = new Set(list.map(function (entry) { return JSON.stringify(entry); }));
      var merged = list.concat(old.filter(function (entry) {
        var identity = JSON.stringify(entry);
        if (existing.has(identity)) return false;
        existing.add(identity);
        return true;
      }));

      function checkSnapshot(expected) {
        if (masterKey !== key || localStorage.getItem(LEGACY_KEY) !== legacy ||
            localStorage.getItem(DATA_KEY) !== expected) {
          throw new Error("迁移期间 CK 列表发生变化，请重新解锁");
        }
      }

      return encryptText(key, JSON.stringify(merged)).then(function (ciphertext) {
        checkSnapshot(enc);
        localStorage.setItem(DATA_KEY, ciphertext);
        return readList(localStorage.getItem(DATA_KEY)).then(function (saved) {
          checkSnapshot(ciphertext);
          if (JSON.stringify(saved) !== JSON.stringify(merged)) {
            throw new Error("CK 迁移回读校验失败");
          }
          localStorage.removeItem(LEGACY_KEY);
          return saved;
        });
      });
    });
  }
  function clearSecureData() {
    localStorage.removeItem(DATA_KEY);
    localStorage.removeItem(LEGACY_KEY);
    localStorage.removeItem(SECRETS_KEY);
  }

  /* 其它凭证（TMDB token、通知密钥）与 CK 同样只以 AES-GCM 密文落盘。
     接口：getSecrets() 解密返回对象；setSecrets(obj) 加密保存。未解锁时返回空对象 / 拒绝。 */
  function getSecrets() {
    if (!masterKey) return Promise.resolve({});
    var enc = localStorage.getItem(SECRETS_KEY);
    if (!enc) return Promise.resolve({});
    return decryptText(masterKey, enc).then(function (text) {
      var obj = JSON.parse(text);
      return obj && typeof obj === "object" ? obj : {};
    }).catch(function () { return {}; });
  }
  function setSecrets(obj) {
    if (!masterKey) return Promise.reject(new Error("locked"));
    return encryptText(masterKey, JSON.stringify(obj || {})).then(function (b64) {
      localStorage.setItem(SECRETS_KEY, b64);
    });
  }

  /* ---------- 锁定界面 ---------- */
  var overlay = $("lockOverlay"), title = $("lockTitle"), desc = $("lockDesc"),
      pwd1 = $("lockPwd1"), pwd2 = $("lockPwd2"), pwd2Label = $("lockPwd2Label"),
      submitBtn = $("lockSubmit"), errBox = $("lockErr");

  function showLock() {
    var first = !isSetUp();
    title.textContent = first ? "设置主密码" : "解锁 115CK";
    desc.textContent = first
      ? "首次使用请设置主密码（至少 6 位）。CK 将用 AES-GCM 加密后存储，密码本身不会被保存，忘记密码将无法恢复已存 CK。"
      : "请输入主密码解锁。CK 已加密存储，解锁前无法读取。";
    pwd2Label.style.display = first ? "" : "none";
    pwd2.style.display = first ? "" : "none";
    submitBtn.textContent = first ? "设置并解锁" : "解锁";
    pwd1.value = ""; pwd2.value = "";
    errBox.textContent = "";
    overlay.classList.add("show");
    setAppInert(true);
    setTimeout(function () { pwd1.focus(); }, 50);
  }

  function setAppInert(on) {
    // 锁定时主内容 inert：键盘 Tab、读屏、查找都无法绕过遮罩访问内容。
    document.querySelectorAll("body > *:not(#lockOverlay):not(script):not(style)").forEach(function (el) {
      if (on) { el.setAttribute("inert", ""); el.setAttribute("aria-hidden", "true"); }
      else { el.removeAttribute("inert"); el.removeAttribute("aria-hidden"); }
    });
  }

  function afterUnlock() {
    overlay.classList.remove("show");
    setAppInert(false);
    if (window.secretsUnlocked) window.secretsUnlocked();
    if (window.ckManagerInit) window.ckManagerInit();
    if (window.addLog) window.addLog("已解锁，CK 加密存储就绪", "success");
  }

  function submit() {
    var p1 = pwd1.value, p2 = pwd2.value;
    errBox.textContent = "";
    submitBtn.disabled = true;
    var done = function () { submitBtn.disabled = false; };
    if (!isSetUp()) {
      if (p1.length < 6) { errBox.textContent = "主密码至少 6 位"; done(); return; }
      if (p1 !== p2) { errBox.textContent = "两次输入的密码不一致"; done(); return; }
      setUp(p1).then(function () {
        pwd1.value = ""; pwd2.value = "";
        done(); afterUnlock();
      }).catch(function (e) {
        errBox.textContent = "初始化加密失败：" + e.message; done();
      });
    } else {
      unlock(p1).then(function (ok) {
        pwd1.value = "";
        done();
        if (ok) afterUnlock();
        else errBox.textContent = "密码错误，请重试";
      }).catch(function () {
        done(); errBox.textContent = "解锁失败，请重试";
      });
    }
  }
  submitBtn.addEventListener("click", submit);
  [pwd1, pwd2].forEach(function (el) {
    el.addEventListener("keydown", function (e) {
      if (e.key === "Enter") submit();
    });
  });

  function lock() {
    masterKey = null;
    faceKeyObj = null;
    if (window.secretsLocked) window.secretsLocked();
    if (window.ckManagerLocked) window.ckManagerLocked();
    if (faceMode) { faceShow(hiddenAt > 0); } else { showLock(); }
    if (window.addLog) window.addLog("已锁定，内存中的 CK 明文已清除", "warn");
  }

  // 自动锁定：页面隐藏超过 10 分钟后回来需重新解锁
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    if (masterKey && hiddenAt && Date.now() - hiddenAt > AUTO_LOCK_MS) lock();
    hiddenAt = 0;
  });

  window.ckVault = {
    isSetUp: isSetUp,
    isUnlocked: isUnlocked,
    saveList: saveList,
    loadList: loadList,
    clearSecureData: clearSecureData,
    getSecrets: getSecrets,
    setSecrets: setSecrets,
    lock: lock
  };

  /* ---------- 面容 ID 解锁(原生桥;无原生桥时仍用主密码) ---------- */
  var FACE_FLAG = "ck115_face_v1";
  var FACE_VER = "ck115_face_ver";
  var FACE_BAK = "ck115_pre_face_backup";
  var faceMode = false, faceKeyObj = null, faceBox = null, faceBusy = false, faceStore = "";

  function hasNative() {
    return !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.auth);
  }
  function fEl(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt) e.textContent = txt;
    return e;
  }
  function fBtn(cls, txt, fn) {
    var b = fEl("button", cls, txt);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  function faceRender(mode, msg) {
    var card = overlay.querySelector(".card");
    if (!card) return;
    if (!faceBox) { faceBox = fEl("div", ""); faceBox.id = "faceBox"; card.appendChild(faceBox); }
    overlay.classList.add("faceui");
    while (faceBox.firstChild) faceBox.removeChild(faceBox.firstChild);
    var err = fEl("div", "fb-err", msg || "");
    var icoWrap = fEl("div", "fb-wrap");
    icoWrap.appendChild(fEl("div", "fb-ico"));
    faceBox.appendChild(icoWrap);
    if (mode === "auth") {
      faceBox.appendChild(fEl("h2", "", "解锁 115CK"));
      faceBox.appendChild(fEl("p", "", "使用面容 ID 解锁。CK 与设置已加密存储。"));
      faceBox.appendChild(fEl("p", "fb-tip", "面容失败时会自动改用锁屏密码,也可在验证弹窗里直接点「输入密码」。"));
      faceBox.appendChild(err);
      var go = fBtn("btn-primary", faceBusy ? "验证中…" : "使用面容 ID 解锁", faceAuth);
      go.id = "faceGo";
      go.disabled = faceBusy;
      faceBox.appendChild(go);
    } else if (mode === "migrate") {
      faceBox.appendChild(fEl("h2", "", "升级到面容解锁"));
      faceBox.appendChild(fEl("p", "", "检测到旧的主密码数据。输入一次旧主密码完成升级,之后只用面容 ID。"));
      var inp = fEl("input", "");
      inp.type = "password";
      inp.id = "faceOld";
      inp.placeholder = "旧主密码";
      faceBox.appendChild(inp);
      faceBox.appendChild(err);
      var ok = fBtn("btn-primary", "验证并升级", function () { return faceMigrate(inp.value, err, ok); });
      ok.id = "faceMig";
      faceBox.appendChild(ok);
      inp.addEventListener("keydown", function (e) { if (e.key === "Enter") ok.click(); });
      faceBox.appendChild(fBtn("btn-ghost", "忘记旧密码:清空数据并继续", faceWipe));
      setTimeout(function () { inp.focus(); }, 50);
    } else {
      faceBox.appendChild(fEl("h2", "", "无法解密已存数据"));
      faceBox.appendChild(fEl("p", "", msg || "无法验证本机保险库，已保留原有加密数据。请先重试。"));
      faceBox.appendChild(fBtn("btn-primary", "重试", faceAuth));
      if (faceKeyObj) faceBox.appendChild(fBtn("btn-ghost", "清空加密数据并重新开始", faceWipe));
    }
  }
  function faceShow(auto) {
    overlay.classList.add("show");
    setAppInert(true);
    faceRender("auth", "");
    if (auto) setTimeout(faceAuth, 250);
  }
  function faceMsg(r) {
    var c = r && r.code;
    if (c === -2 || c === -4 || c === -9) return "已取消,可再试一次";
    if (c === -1) return "验证未通过,请再试一次";
    if (c === -5 || c === -6 || c === -7) return "设备未启用面容或锁屏密码,请在系统设置中开启";
    if (c === -8) return "面容多次失败已被系统锁定,请改用锁屏密码";
    return (r && r.err) ? String(r.err) : "验证未通过,请再试一次";
  }
  function authBridge() {
    return window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.auth;
  }
  function faceStage(stage) {
    var h = authBridge();
    if (h) h.postMessage({ op: "vault-status", stage: stage }).catch(function () {});
  }
  function hasStored(keys) {
    return keys.some(function (name) { return localStorage.getItem(name) !== null; });
  }
  function canInitializeFace() {
    return !hasStored([FACE_FLAG, FACE_VER, FACE_BAK, DATA_KEY, SECRETS_KEY, SALT_KEY, VER_KEY]);
  }
  function isPasswordVault() {
    if (hasStored([FACE_FLAG, FACE_VER])) return false;
    var salt = localStorage.getItem(SALT_KEY), ver = localStorage.getItem(VER_KEY);
    if (!salt || !ver) return false;
    var backup = localStorage.getItem(FACE_BAK);
    if (backup === null) return true;
    // 只有当前数据仍和迁移前的备份完全一致，才允许重新走旧密码迁移。
    try {
      var before = JSON.parse(backup);
      return !!before && before.salt === salt && before.ver === ver &&
        before.list === localStorage.getItem(DATA_KEY) && before.sec === localStorage.getItem(SECRETS_KEY);
    } catch (_) { return false; }
  }
  function requestFaceKey(allowCreate) {
    return authBridge().postMessage({ op: "key", allowCreate: allowCreate }).then(function (r) {
      if (!r || !r.key) return { error: r };
      if (r.noauth && window.addLog) window.addLog("设备未设置锁屏密码,已跳过身份验证", "warn");
      faceStore = r.store || "";
      return crypto.subtle.importKey("raw", b64decode(r.key), { name: "AES-GCM" }, false, ["encrypt", "decrypt"])
        .then(function (key) { return { key: key }; });
    });
  }
  function faceAuth() {
    if (faceBusy) return;
    if (!authBridge()) { faceRender("auth", "当前环境没有原生验证接口"); return; }
    faceKeyObj = null;
    if (isPasswordVault()) { faceRender("migrate", ""); return; }
    faceBusy = true;
    faceRender("auth", "");
    return Promise.resolve().then(function () { return requestFaceKey(canInitializeFace()); }).then(function (r) {
      if (r.key) return faceGotKey(r.key);
      faceBusy = false;
      if (r.error && r.error.store === "key-missing") {
        faceRender("mismatch", "未找到原解锁密钥，未生成新密钥，原有数据已保留。请先重试。");
      } else {
        faceRender("auth", faceMsg(r.error));
      }
    }).catch(function (e) {
      faceBusy = false;
      faceRender("auth", "验证失败，请再试一次");
    });
  }
  function faceGotKey(k) {
    faceKeyObj = k;
    var ver = localStorage.getItem(FACE_VER);
    function mismatch(stage) {
      faceStage(stage);
      faceBusy = false;
      faceRender("mismatch", "");
    }
    // 校验密文是证明。单独缺少标记时，仍可用原密钥安全解锁。
    if (ver !== null) {
      return Promise.resolve().then(function () { return decryptText(k, ver); }).then(function (t) {
        if (t !== VERIFIER_TEXT) { mismatch("verifier-failed"); return; }
        faceStage("verifier-ok");
        faceFinish(k);
      }, function () { mismatch("verifier-failed"); });
    }
    if (canInitializeFace()) return faceInit(k);
    faceStage("verifier-absent");
    return recoverFaceVerifier(k).then(function (restored) {
      if (restored) { faceStage("verifier-restored"); faceFinish(k); }
      else { faceBusy = false; faceRender("mismatch", ""); }
    });
  }
  function recoverFaceVerifier(k) {
    // 不猜旧主密码库/未完成迁移的状态。不修改或重写任何原密文。
    var blockers = [SALT_KEY, VER_KEY, FACE_BAK];
    if (hasStored(blockers)) return Promise.resolve(false);
    var list = localStorage.getItem(DATA_KEY), secrets = localStorage.getItem(SECRETS_KEY);
    if (list === null && secrets === null) return Promise.resolve(false);
    function checked(enc, valid) {
      if (enc === null) return Promise.resolve(true);
      return Promise.resolve().then(function () { return decryptText(k, enc); }).then(function (t) {
        return valid(JSON.parse(t));
      });
    }
    return Promise.all([checked(list, Array.isArray), checked(secrets, function (v) {
      return !!v && typeof v === "object" && !Array.isArray(v);
    })]).then(function (ok) {
      if (!ok[0] || !ok[1]) return false;
      return encryptText(k, VERIFIER_TEXT).then(function (ver) {
        if (localStorage.getItem(FACE_VER) !== null || hasStored(blockers) ||
          localStorage.getItem(DATA_KEY) !== list || localStorage.getItem(SECRETS_KEY) !== secrets) return false;
        localStorage.setItem(FACE_VER, ver);
        return true;
      });
    }).catch(function () { return false; });
  }
  function faceInit(k) {
    return encryptText(k, VERIFIER_TEXT).then(function (v) {
      localStorage.setItem(FACE_VER, v);
      localStorage.setItem(FACE_FLAG, "1");
      faceFinish(k);
    });
  }
  function faceFinish(k) {
    masterKey = k;
    faceBusy = false;
    if (faceBox) { while (faceBox.firstChild) faceBox.removeChild(faceBox.firstChild); }
    overlay.classList.remove("faceui");
    try { afterUnlock(); } catch (e) { if (window.addLog) window.addLog("解锁回调异常:" + e.message, "error"); }
    if (window.addLog && faceStore) window.addLog("面容解锁完成,密钥存储:" + faceStore, "success");
  }
  function faceMigrate(pwd, errEl, btn) {
    if (faceBusy) return;
    if (!pwd) { errEl.textContent = "请输入旧主密码"; return; }
    faceBusy = true;
    btn.disabled = true;
    errEl.textContent = "";
    return unlock(pwd).then(function (ok) {
      if (!ok) { btn.disabled = false; errEl.textContent = "密码错误,请重试"; return null; }
      var oldKey = masterKey;
      masterKey = null;
      var encList = localStorage.getItem(DATA_KEY), encSec = localStorage.getItem(SECRETS_KEY);
      function re(enc, key) {
        if (enc === null) return Promise.resolve(null);
        return decryptText(oldKey, enc).then(function (t) { return encryptText(key, t); });
      }
      // 只有验证了旧主密码，才允许为旧密码库初始化面容密钥。
      return requestFaceKey(true).then(function (result) {
        if (!result.key) throw new Error(faceMsg(result.error));
        faceKeyObj = result.key;
        return Promise.all([re(encList, result.key), re(encSec, result.key), encryptText(result.key, VERIFIER_TEXT)]);
      }).then(function (r) {
        // 先写备份，失败就停止迁移，不覆盖原密文。
        localStorage.setItem(FACE_BAK, JSON.stringify({ salt: localStorage.getItem(SALT_KEY), ver: localStorage.getItem(VER_KEY), list: encList, sec: encSec, t: Date.now() }));
        if (r[0]) localStorage.setItem(DATA_KEY, r[0]);
        if (r[1]) localStorage.setItem(SECRETS_KEY, r[1]);
        localStorage.setItem(FACE_VER, r[2]);
        localStorage.setItem(FACE_FLAG, "1");
        localStorage.removeItem(SALT_KEY);
        localStorage.removeItem(VER_KEY);
        faceFinish(faceKeyObj);
      });
    }).catch(function (e) {
      masterKey = null;
      btn.disabled = false;
      errEl.textContent = "升级失败，请保留数据并重试：" + (e && e.message ? e.message : e);
    }).finally(function () { faceBusy = false; });
  }
  function faceWipe() {
    if (faceBusy) return;
    if (!confirm("将清空本机已加密保存的 CK 与设置(TMDB 密钥、通知令牌等),无法恢复。确定继续?")) return;
    faceBusy = true;
    (faceKeyObj ? Promise.resolve({ key: faceKeyObj }) : requestFaceKey(true)).then(function (result) {
      if (!result.key) throw new Error(faceMsg(result.error));
      clearSecureData();
      [SALT_KEY, VER_KEY, FACE_BAK, FACE_VER, FACE_FLAG].forEach(function (k) { localStorage.removeItem(k); });
      masterKey = null;
      return faceInit(result.key);
    }).catch(function (e) {
      faceBusy = false;
      faceRender("auth", "初始化失败:" + (e && e.message ? e.message : e));
    });
  }

  if (hasNative()) { faceMode = true; faceShow(true); } else { showLock(); }
})();
