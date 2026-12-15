#!/usr/bin/env python3
# encoding: utf-8

"""115 扫码获取 Cookie 本地服务（iOS / a-Shell / Pyto 通用）

用途：115 的接口不允许浏览器跨域直连，这个脚本在你本机起一个小服务，
既提供网页（index.html），又把页面的请求转发给 115，绕开跨域限制。
所有数据只在你手机 和 115 官方服务器之间传输，不经过任何第三方。

用法：
  1. 把本文件和 index.html 放在同一个文件夹
     （例如 iPhone 的 /Documents/html文件/ 里）
  2. 在 a-Shell 或 Pyto 中运行：python3 proxy115.py
     想换端口就在后面加端口号：python3 proxy115.py 9000
  3. 浏览器打开 http://localhost:端口（默认 8090）
"""

import base64
import difflib
import errno
import http.client
import hashlib
import hmac
import io
import json
import os
import platform
import re
import secrets
import selectors
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import wraps
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener, urlopen
from urllib.error import HTTPError, URLError

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8090
PROXY_VERSION = 109
SERVER_STARTED_AT = time.time()
SERVER_STOPPING = threading.Event()
# Pyto 会包装 threading.Thread 并向 iOS 运行器注册。ThreadingHTTPServer 每个请求
# 新建一条线程，长时间轮询后会在 Pyto 的 registerThread 中崩溃；该环境改为串行处理。
IS_PYTO_RUNTIME = (False if os.environ.get("CK115_EMBEDDED") else
                   (sys.platform == "ios" or
                    any(name == "Python" or name.startswith("rubicon") for name in sys.modules)))
# 端口被占用时的自动候补范围：从指定端口起向后最多尝试 20 个
PORT_FALLBACK_RANGE = 20
BASE_DIR = os.path.dirname(os.path.realpath(__file__))

UA = {"User-Agent": "Mozilla/5.0 (115 Desktop)"}
# 网页端接口（user/info、my.115.com）用真实浏览器 UA，避免截断式 UA 成为风控特征
WEB_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/126.0.0.0 Safari/537.36"}

# ---- 来源校验：只允许本机页面（本服务自己提供的页面）调用 /api115/* ----
# 防止你浏览器里同时打开的其它网页，趁代理在跑偷偷 fetch 这些接口。
def _build_allowed_origins(port):
    return {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}


ALLOWED_ORIGINS = _build_allowed_origins(PORT)

# 静态文件白名单：只放行界面外壳。auto_job_config.json（含 CK）、*.db、undo_log.json
# 等与代码同目录的数据文件一律 404。
STATIC_WHITELIST = frozenset({
    "index.html", "sw.js", "manifest.webmanifest",
    "icon-192.png", "icon-512.png", "apple-touch-icon.png"})
# 拆分后的前端脚本/样式：只允许 js/NN-name.js 与 css/NN-name.css 这种扁平命名
STATIC_ASSET_RE = re.compile(r"(?:js/[0-9]{2}-[a-z0-9-]+\.js|css/[0-9]{2}-[a-z0-9-]+\.css)")


def _host_allowed(host_header):
    """Host 头必须是本机地址 + 本服务端口，防止 DNS rebinding。"""
    host = str(host_header or "").strip().lower()
    return bool(host) and any(host == o.split("://", 1)[1] for o in ALLOWED_ORIGINS)

# 本地会话令牌：服务启动时随机生成，不写死、不落盘。
# 前端通过 GET /api115/session（需合法 Origin/Referer）获取，
# 之后所有 /api115/* API 请求必须携带 Authorization: Bearer <token>。
SESSION_TOKEN = secrets.token_hex(32)
# 启动口令：由 iOS 壳每次启动随机生成并经环境变量传入；读到后立即从环境里删除，
# 不落盘、不写日志。没有（电脑/Pyto 手动运行）时不发 Proof，行为与以前一致。
BOOT_TOKEN = os.environ.pop("CK115_BOOT_TOKEN", "")
EMBEDDED_MODE = bool(os.environ.get("CK115_EMBEDDED"))
NATIVE_SESSION_PROOF = (hmac.new(BOOT_TOKEN.encode(), b"115ck-native-session-v1", hashlib.sha256).hexdigest()
                        if EMBEDDED_MODE and BOOT_TOKEN else "")
if EMBEDDED_MODE:
    try:
        import _ck115_keychain as CONFIG_KEYCHAIN
    except ImportError:
        CONFIG_KEYCHAIN = None
else:
    CONFIG_KEYCHAIN = None

# POST 请求体上限（CK 级别数据远远用不到 64KB）
MAX_POST_BODY = 2 * 1024 * 1024

# 文件列表上游地址（默认官方；可用环境变量覆盖，便于本地 mock 端到端测试）
FILES_API_URL = os.environ.get("P115_FILES_API_URL", "https://webapi.115.com/files")
TMDB_API_URL = os.environ.get("TMDB_API_URL", "https://api.themoviedb.org/3")
DEFAULT_TMDB_TOKEN = ""  # 不再内置：请在设置页填写自己的 TMDB API Key
DEFAULT_WXPUSHER_SPT = ""  # 不再内置：请在设置页填写自己的 WxPusher SPT

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".mov", ".m4v", ".wmv", ".flv",
    ".ts", ".m2ts", ".mpg", ".mpeg", ".webm", ".rmvb", ".rm", ".vob",
    ".strm", ".iso",
}

DEFAULT_MOVIE_TEMPLATE = "{title} ({year}) [tmdbid-{tmdb_id}]"
DEFAULT_TV_TEMPLATE = "{title} ({year}) - S{season:02}E{episode:02} - {episode_title} [tmdbid-{tmdb_id}]"
DEFAULT_MEDIA_FOLDER_TEMPLATE = "{title} ({year}) [tmdbid-{tmdb_id}]"
DEFAULT_SEASON_FOLDER_TEMPLATE = "Season {season:02}"

AUTO_LOCK = threading.Lock()
AUTO_JOB = {"enabled": False, "running": False, "config": None, "next_run": None,
            "last_run": None, "last_result": None, "stop": None,
            "watch_pending_trigger": False, "cancel_requested": False}
WATCH_RESUME_DELAY_SECONDS = 10
WATCH_PAUSE_UNTIL = 0.0

# 目录体积监听自己的开关与配置，跟"定时自动整理"（AUTO_JOB）彻底解耦：
# 不依赖 AUTO_JOB["enabled"]，可以单独开启/关闭/运行，互不影响。
# 触发时仍然复用同一个 AUTO_LOCK/AUTO_JOB["running"]，避免和定时任务、
# 手动立即扫描同时跑起来。
WATCH_JOB = {"enabled": False, "config": None}

# 通知中心：凭据仅保存在后端，任务通知先写入 SQLite，再异步发送/重试。
NOTIFY_CONFIG_FILE = os.path.join(BASE_DIR, "notify_config.json")
MEDIA_HOOK_CONFIG_FILE = os.path.join(BASE_DIR, "media_hook_config.json")
NOTIFY_DB_FILE = os.path.join(BASE_DIR, "notify_center.db")
AUTO_CONFIG_FILE = os.path.join(BASE_DIR, "auto_job_config.json")
WATCH_CONFIG_FILE = os.path.join(BASE_DIR, "watch_job_config.json")
ORGANIZER_DB_FILE = os.path.join(BASE_DIR, "organizer_engine.db")

_SECRET_CONFIG_LOCKS = {}
_SECRET_CONFIG_LOCKS_LOCK = threading.Lock()


def _secret_config_lock(path):
    """同进程每路径可重入锁，可供局部 load -> save 入口覆盖整个读改写过程。"""
    lock_key = os.path.realpath(os.fspath(path))
    with _SECRET_CONFIG_LOCKS_LOCK:
        if lock_key not in _SECRET_CONFIG_LOCKS:
            _SECRET_CONFIG_LOCKS[lock_key] = threading.RLock()
        return _SECRET_CONFIG_LOCKS[lock_key]


def save_secret_config(path, data):
    """含 cookie/令牌的配置统一落盘口：每路径锁 + 独立 0600 临时文件 + 原子替换。

    说明：当前仍是明文 JSON，0600 只降低同机其它进程顺手读取的风险；
    完整加密存储需要壳侧提供加解密桥，列为后续项，不在此自造不安全的“加密”。
    """
    path = os.path.abspath(os.fspath(path))
    with _secret_config_lock(path):
        tmp = None
        try:
            # NamedTemporaryFile 创建时即为 0600，且与目标同目录以保证原子替换。
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=os.path.dirname(path),
                    prefix="." + os.path.basename(path) + ".", suffix=".tmp",
                    delete=False) as f:
                tmp = f.name
                json.dump(data, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            # 只清理本次创建的文件，绝不碰旧版固定 path.tmp 或其它写入者。
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
ORGANIZER_LOCK = threading.RLock()
DIR_CACHE_LOCAL = threading.local()
NOTIFY_LOCK = threading.RLock()
NOTIFY_WAKE = threading.Event()
NOTIFY_STOP = threading.Event()
NOTIFY_RETRY_DELAYS = (60, 300, 900, 1800)
# 原生配置以 Keychain 为唯一存储。无 Keychain 的 CLI 默认只保存在内存。
ALLOW_CLI_PLAINTEXT_CONFIG = os.environ.get("CK115_ALLOW_PLAINTEXT_CONFIG") == "1"
_CLI_PRIVATE_CONFIGS = {}



def _keychain_config_account(path):
    if CONFIG_KEYCHAIN is None:
        if EMBEDDED_MODE:
            raise RuntimeError("原生 Keychain 配置存储不可用")
        return None
    return os.path.basename(path)


def _read_config_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_private_config(path):
    account = _keychain_config_account(path)
    if account is None:
        if ALLOW_CLI_PLAINTEXT_CONFIG:
            return _read_config_file(path)
        with _secret_config_lock(path):
            return json.loads(_CLI_PRIVATE_CONFIGS.get(os.path.realpath(path), b"{}"))
    with _secret_config_lock(path):
        secured = CONFIG_KEYCHAIN.read(account)
        try:
            legacy = _read_config_file(path)
        except FileNotFoundError:
            return {} if secured is None else json.loads(secured)
        if not isinstance(legacy, dict):
            raise RuntimeError("旧配置格式无效，已保留文件")
        if secured is None:
            secured = json.dumps(legacy, ensure_ascii=False).encode("utf-8")
            CONFIG_KEYCHAIN.write(account, secured)
            if CONFIG_KEYCHAIN.read(account) != secured:
                raise RuntimeError("Keychain 配置迁移回读失败，已保留旧文件")
        elif json.loads(secured) != legacy:
            raise RuntimeError("Keychain 和旧配置内容不同，已保留两份数据")
        os.unlink(path)
        return legacy


def _write_private_config(path, value):
    account = _keychain_config_account(path)
    if account is None:
        if ALLOW_CLI_PLAINTEXT_CONFIG:
            save_secret_config(path, value)
        else:
            with _secret_config_lock(path):
                _CLI_PRIVATE_CONFIGS[os.path.realpath(path)] = json.dumps(value, ensure_ascii=False).encode("utf-8")
        return
    with _secret_config_lock(path):
        _read_private_config(path)
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
        CONFIG_KEYCHAIN.write(account, encoded)
        if CONFIG_KEYCHAIN.read(account) != encoded:
            raise RuntimeError("Keychain 配置写入回读失败")


def _clear_private_config(path):
    if _keychain_config_account(path) is not None:
        _write_private_config(path, {})
        return
    with _secret_config_lock(path):
        if not ALLOW_CLI_PLAINTEXT_CONFIG:
            _CLI_PRIVATE_CONFIGS.pop(os.path.realpath(path), None)
            return
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


SYSTEM_NOTIFY_FILE = os.path.join(BASE_DIR, "system_notify_queue.jsonl")
SYSTEM_NOTIFY_LOCK = threading.Lock()
DIR_WATCH_STOP = threading.Event()  # 目录体积监听线程的停止信号
DIAGNOSTIC_LOCK = threading.RLock()
DIAGNOSTIC_EVENTS = deque(maxlen=500)
SCAN_JOB_LOCK = threading.RLock()
SCAN_JOBS = {}
SCAN_JOB_CONTEXT = threading.local()
# TMDB 识别后台任务：Pyto 下 HTTP 服务是串行的，长时间的同步识别会阻塞所有请求，
# 因此识别放到后台线程执行，前端通过 status 轮询进度。
PREVIEW_JOB_LOCK = threading.RLock()
# 手动改名/整理与定时整理互斥，避免两边同时移动同一批文件。
ORGANIZE_EXEC_LOCK = threading.Lock()
ORGANIZE_EXEC_PATHS = ("/api115/tmdb/rename", "/api115/tmdb/organize", "/api115/tmdb/undo",
                       "/api115/failures/retry", "/api115/failures/retry-group")
PREVIEW_JOBS = {}
PREVIEW_JOB_CONTEXT = threading.local()
# 诊断事件同时写入本地 JSONL 文件，后端崩溃或被 iOS 结束后重启仍可导出。
DIAGNOSTIC_LOG_FILE = os.path.join(BASE_DIR, "diagnostic_events.jsonl")
DIAGNOSTIC_LOG_MAX_BYTES = 512 * 1024


def _pause_dir_watcher_after_task(seconds=WATCH_RESUME_DELAY_SECONDS):
    """整理结束后给115短暂喘息，避免监听请求立刻和收尾请求争抢连接。"""
    global WATCH_PAUSE_UNTIL
    WATCH_PAUSE_UNTIL = max(WATCH_PAUSE_UNTIL, time.time() + max(0, float(seconds)))


def _load_persisted_diagnostics():
    try:
        with open(DIAGNOSTIC_LOG_FILE, "r", encoding="utf-8") as fh:
            lines = fh.readlines()[-DIAGNOSTIC_EVENTS.maxlen:]
    except OSError:
        return
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            DIAGNOSTIC_EVENTS.append(event)


def _persist_diagnostic(event):
    """追加写入诊断事件；文件过大时只保留内存中的最近事件。调用方需持有 DIAGNOSTIC_LOCK。"""
    try:
        if (os.path.exists(DIAGNOSTIC_LOG_FILE) and
                os.path.getsize(DIAGNOSTIC_LOG_FILE) > DIAGNOSTIC_LOG_MAX_BYTES):
            tmp = DIAGNOSTIC_LOG_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                for item in DIAGNOSTIC_EVENTS:
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            os.replace(tmp, DIAGNOSTIC_LOG_FILE)
        else:
            with open(DIAGNOSTIC_LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def _preview_job_update(**fields):
    """在识别线程内更新当前任务进度；非后台任务调用时直接忽略。"""
    job_id = getattr(PREVIEW_JOB_CONTEXT, "job_id", "")
    if not job_id:
        return
    with PREVIEW_JOB_LOCK:
        job = PREVIEW_JOBS.get(job_id)
        if not job:
            return
        if job.get("cancelled"):
            raise ValueError("__cancel__")
        job.update(fields)
        job["updated_at"] = time.time()


def _scan_job_network_update(detail=None, event=None, level="warning"):
    """把目录请求等待、重试和错误同步给前端扫描进度。"""
    job_id = getattr(SCAN_JOB_CONTEXT, "job_id", "")
    if not job_id:
        return
    with SCAN_JOB_LOCK:
        job = SCAN_JOBS.get(job_id)
        if not job:
            return
        if detail:
            job["scan_detail"] = str(detail)[:300]
        if event:
            job["scan_event_seq"] = int(job.get("scan_event_seq") or 0) + 1
            job["scan_last_event"] = str(event)[:400]
            job["scan_event_level"] = str(level or "warning")[:16]
        job["updated_at"] = time.time()


def _scrub_diagnostic_text(value, limit=2000):
    """清理诊断文字中的 CK、令牌与常见密钥，故障包绝不导出凭据。"""
    text = str("" if value is None else value)[:max(0, min(int(limit or 2000), 200000))]  # 0 / 0.0 不再被吞成空串
    # 0) Authorization 头：连同 Bearer/Basic 一起整段遮住（要先于通用规则，否则只吃掉 "Bearer"）
    text = re.sub(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)(?:Bearer|Basic)?\s*[A-Za-z0-9._~+/=-]{6,}",
                  r"\1[已隐藏]", text)
    # 0.5) Cookie 值可能含空格和多个分号分隔的键值对：遮到行尾 / 引号为止
    text = re.sub(r"(?i)([\"']?cookie[\"']?\s*[:=]\s*[\"']?)[^\"'\n}]+", r"\1[已隐藏]", text)
    # 1) JSON / 键值形态："spt":"…"、api_key=…（键与值两侧都允许引号）
    text = re.sub(r"(?i)([\"']?(?:app[_-]?token|tmdb[_-]?token|api[_-]?key|access[_-]?token|"
                  r"secret|password|passwd|pwd|token|spt|webhook|uid)[\"']?)"
                  r"(\s*[:=]\s*)([\"']?)[^\"'\s,;}]+([\"']?)",
                  r"\1\2\3[已隐藏]\4", text)
    # 2) Authorization 头里的 Bearer / Basic 令牌
    text = re.sub(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 [已隐藏]", text)
    # 3) JWT（TMDB v4 Read Access Token 即此形态）
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b", "[已隐藏JWT]", text)
    # 4) WxPusher SPT 前缀、32 位十六进制 key（TMDB v3 API key）
    text = re.sub(r"\bSPT_[A-Za-z0-9]{6,}\b", "SPT_[已隐藏]", text)
    text = re.sub(r"(?i)(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", "[已隐藏KEY]", text)
    # 5) 企业微信机器人 / 各类 webhook URL 里的密钥参数
    text = re.sub(r"(?i)(key=)[0-9a-f-]{16,}", r"\1[已隐藏]", text)
    text = re.sub(r"(?i)(https?://[^\s\"']*(?:webhook|hook|send)[^\s\"']*)", "[已隐藏URL]", text)
    # 6) 115 登录态 cookie 键
    text = re.sub(r"(?i)(UID|CID|SEID|KID|PHPSESSID)=[^;\s]+", r"\1=[已隐藏]", text)
    return text


def _record_diagnostic(level, area, message, context=None):
    event = {"time": time.time(), "level": str(level or "info")[:16],
             "area": str(area or "system")[:80],
             "message": _scrub_diagnostic_text(message)}
    if isinstance(context, dict):
        event["context"] = {str(k)[:80]: _scrub_diagnostic_text(v)
                            for k, v in list(context.items())[:20]
                            if str(k).lower() not in ("cookie", "tmdb_token", "token", "authorization",
                                                      "app_token", "spt", "webhook")}
    with DIAGNOSTIC_LOCK:
        DIAGNOSTIC_EVENTS.append(event)
        _persist_diagnostic(event)
    return event



_SWALLOW_LAST = {}


def _swallow(area, exc):
    """替代静默 except: pass —— 记一条诊断（同一位置 5 分钟最多一条），绝不再抛。"""
    try:
        now = time.time()
        if now - _SWALLOW_LAST.get(area, 0) < 300:
            return
        _SWALLOW_LAST[area] = now
        _record_diagnostic("warn", "swallowed:" + str(area),
                           "%s: %s" % (type(exc).__name__, str(exc)[:300]))
    except Exception:
        pass


_DB_SCHEMA_LOCK = threading.Lock()
_DB_SCHEMA_VERSION = 1


class _ClosingConnection:
    """sqlite3 连接的关闭包装：with 退出时先提交/回滚（保持 Connection
    上下文管理器原有的事务语义），再真正 close，避免连接靠 GC 回收、
    在长驻多线程进程里造成文件句柄滞留。"""

    def __init__(self, db):
        self._db = db

    def __enter__(self):
        return self._db

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._db.commit()
            else:
                self._db.rollback()
        finally:
            self._db.close()
        return False

    def __getattr__(self, name):
        return getattr(self._db, name)


def _open_db(path):
    db = sqlite3.connect(path, timeout=10)
    try:
        db.row_factory = sqlite3.Row
        # 新库启用 WAL 也会抢写锁，必须与其它连接建表串行，不能留在锁外。
        with _DB_SCHEMA_LOCK:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
    except BaseException:
        db.close()
        raise
    return db


def _schema_db(path, init_schema):
    """每个连接检查文件自身版本；同路径删库重建也必须重新建表。"""
    db = _open_db(path)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] < _DB_SCHEMA_VERSION:
            with _DB_SCHEMA_LOCK:
                # 等锁期间其它连接可能已完成初始化，在锁内再次确认。
                if db.execute("PRAGMA user_version").fetchone()[0] < _DB_SCHEMA_VERSION:
                    init_schema(db)
                    db.execute("PRAGMA user_version = %d" % _DB_SCHEMA_VERSION)
                    db.commit()
    except BaseException:
        db.close()
        raise
    return _ClosingConnection(db)


def _organizer_db():
    """持久化增量索引、TMDB/目录缓存和任务断点。

    每连接读取 PRAGMA user_version，只对未初始化的库加锁建表；
    _ClosingConnection 保证提交/回滚后关闭，保留 WAL + synchronous=NORMAL。
    """
    return _schema_db(ORGANIZER_DB_FILE, _init_organizer_schema)


def _init_organizer_schema(db):
    """建表/迁移（原 _organizer_db 函数体），只在首次打开库时执行一次。"""
    db.execute("""CREATE TABLE IF NOT EXISTS file_index(
        fid TEXT PRIMARY KEY, signature TEXT NOT NULL, status TEXT NOT NULL,
        source_cid TEXT DEFAULT '', updated_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS tmdb_cache(
        cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, expires_at REAL NOT NULL,
        updated_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS folder_cache(
        cache_key TEXT PRIMARY KEY, cid TEXT NOT NULL, name TEXT DEFAULT '',
        updated_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS task_checkpoint(
        task_key TEXT PRIMARY KEY, phase TEXT NOT NULL, payload TEXT NOT NULL,
        updated_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS correction_rule(
        query_key TEXT NOT NULL, media_type TEXT NOT NULL, tmdb_id TEXT NOT NULL,
        updated_at REAL NOT NULL, season INTEGER,
        PRIMARY KEY(query_key,media_type))""")
    correction_columns = {row[1] for row in db.execute(
        "PRAGMA table_info(correction_rule)").fetchall()}
    if "season" not in correction_columns:
        db.execute("ALTER TABLE correction_rule ADD COLUMN season INTEGER")
    db.execute("""CREATE TABLE IF NOT EXISTS failure_records(
        id TEXT PRIMARY KEY, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        source TEXT NOT NULL, operation TEXT NOT NULL, fid TEXT DEFAULT '',
        original TEXT DEFAULT '', proposed_name TEXT DEFAULT '', error TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending', retry_count INTEGER DEFAULT 0,
        last_retry_at REAL DEFAULT 0, item_json TEXT NOT NULL, context_json TEXT DEFAULT '{}')""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_failure_records_status ON failure_records(status,updated_at)")
    db.execute("""CREATE TABLE IF NOT EXISTS target_file_index(
        target_root TEXT NOT NULL, fid TEXT NOT NULL, parent_cid TEXT NOT NULL,
        name TEXT NOT NULL, path TEXT NOT NULL, size INTEGER DEFAULT 0,
        sha1 TEXT DEFAULT '', media_type TEXT DEFAULT '', tmdb_id TEXT DEFAULT '',
        season INTEGER, episode INTEGER, signature TEXT NOT NULL,
        indexed_at REAL NOT NULL, PRIMARY KEY(target_root,fid))""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_target_media ON target_file_index(tmdb_id,season,episode)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_target_sha_size ON target_file_index(sha1,size)")
    db.execute("""CREATE TABLE IF NOT EXISTS target_conflict_run(
        run_id TEXT PRIMARY KEY, created_at REAL NOT NULL, status TEXT NOT NULL,
        roots_json TEXT NOT NULL, conflict_count INTEGER NOT NULL DEFAULT 0,
        error TEXT DEFAULT '')""")
    db.execute("""CREATE TABLE IF NOT EXISTS target_conflict(
        run_id TEXT NOT NULL, source_fid TEXT NOT NULL, target_root TEXT NOT NULL,
        target_fid TEXT NOT NULL, match_type TEXT NOT NULL, details_json TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY(run_id,source_fid,target_root,target_fid,match_type))""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_target_conflict_source ON target_conflict(source_fid,created_at)")
    db.execute("""CREATE TABLE IF NOT EXISTS dir_watch_state(
        cid TEXT PRIMARY KEY, last_size INTEGER NOT NULL DEFAULT 0,
        pending_size INTEGER, stable_rounds INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL)""")
    db.commit()


def _stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _cache_hash(*parts):
    return hashlib.sha256("\x1f".join(str(x) for x in parts).encode("utf-8")).hexdigest()


def _file_signature(item):
    return _cache_hash(item.get("fid"), item.get("name") or item.get("n"),
                       item.get("size") or item.get("s") or 0,
                       item.get("time") or item.get("te") or item.get("t") or "",
                       item.get("sha") or item.get("sha1") or "")


def _file_index_is_done(item):
    fid = str(item.get("fid") or "")
    if not fid:
        return False
    with ORGANIZER_LOCK, _organizer_db() as db:
        row = db.execute("SELECT signature,status FROM file_index WHERE fid=?", (fid,)).fetchone()
    return bool(row and row["status"] == "done" and row["signature"] == _file_signature(item))


def _file_index_mark(items, status="done"):
    now = time.time()
    rows = [(str(x.get("fid") or ""), _file_signature(x), status,
             str(x.get("source_cid") or ""), now) for x in (items or []) if x.get("fid")]
    if not rows:
        return
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.executemany("INSERT OR REPLACE INTO file_index(fid,signature,status,source_cid,updated_at) VALUES (?,?,?,?,?)", rows)
        db.commit()


def _target_roots_from_params(params):
    """收集电影、剧集、动漫和自定义分类目录，按 cid 去重。"""
    params = params if isinstance(params, dict) else {}
    roots = []
    for key, kind, path_key in (
            ("movie_cid", "movie", "movie_path"),
            ("tv_cid", "tv", "tv_path"),
            ("anime_cid", "anime", "anime_path")):
        cid = str(params.get(key) or "").strip()
        if re.fullmatch(r"\d{1,20}", cid):
            roots.append({"cid": cid, "path": str(params.get(path_key) or ("cid:" + cid))[:1000],
                          "media_type": kind})
    for rule in params.get("rules") or []:
        directory = (rule or {}).get("dir") if isinstance(rule, dict) else None
        if not isinstance(directory, dict):
            directory = (rule or {}).get("rule_dir") if isinstance(rule, dict) else None
        if not isinstance(directory, dict):
            continue
        cid = str(directory.get("cid") or "").strip()
        if re.fullmatch(r"\d{1,20}", cid):
            roots.append({"cid": cid, "path": str(directory.get("path") or directory.get("name") or
                                                   ("cid:" + cid))[:1000],
                          "media_type": "rule"})
    for item in params.get("items") or []:
        directory = item.get("rule_dir") if isinstance(item, dict) else None
        if isinstance(directory, dict):
            cid = str(directory.get("cid") or "").strip()
            if re.fullmatch(r"\d{1,20}", cid):
                roots.append({"cid": cid, "path": str(directory.get("path") or directory.get("name") or
                                                       ("cid:" + cid))[:1000],
                              "media_type": "rule"})
    supplied = params.get("target_roots")
    if isinstance(supplied, list):
        for root in supplied:
            if not isinstance(root, dict):
                continue
            cid = str(root.get("cid") or "").strip()
            if re.fullmatch(r"\d{1,20}", cid):
                roots.append({"cid": cid, "path": str(root.get("path") or ("cid:" + cid))[:1000],
                              "media_type": str(root.get("media_type") or "rule")[:20]})
    unique = {}
    for root in roots:
        unique.setdefault(root["cid"], root)
    return list(unique.values())


DIR_PAGE_MAX = 200  # 单目录分页上限（200 页 × 1150 ≈ 23 万项），防止 115 忽略 offset 时死循环


def _dir_page_done(page, items, count, seen_first, offset):
    """判断分页是否结束。以"返回空页 / 已达总数 / 重复页 / 页数过多"为准，
    不再依赖 len(page) < 1150（115 实际单页条数可能更少，会漏文件）。"""
    if not page or len(items) >= count:
        return True
    key = str((page[0] or {}).get("fid") or (page[0] or {}).get("cid") or "")
    if key and key in seen_first:
        return True  # 同一页重复返回：115 忽略了 offset
    if key:
        seen_first.add(key)
    return offset // max(1, len(page)) > DIR_PAGE_MAX


def _list_115_dir_verified(cookie, cid, use_cache=True):
    """分页读取目标目录，并拒绝115把失效 cid 静默回退到其它目录的情况。

    同一次请求内（冲突检查 → 整理执行）复用结果，减少重复列举带来的等待。
    """
    cache = getattr(DIR_CACHE_LOCAL, "verified", None)
    if not isinstance(cache, dict):
        cache = {}
        DIR_CACHE_LOCAL.verified = cache
    if use_cache and str(cid) in cache:
        return cache[str(cid)]
    offset, items, seen_first = 0, [], set()
    while True:
        qs = urlencode({"aid": 1, "cid": str(cid), "limit": 1150, "offset": offset,
                        "show_dir": 1, "count_folders": 1, "cur": 1, "format": "json"})
        data = _115_json(FILES_API_URL + "?" + qs, cookie, stage="校验目标目录 %s" % cid)
        if isinstance(data.get("path"), list):
            if data["path"]:
                last = data["path"][-1] or {}
                if last.get("cid") is not None and str(last.get("cid")) != str(cid):
                    raise ValueError("目标目录 cid=%s 校验失败，115 返回了其它目录" % cid)
            elif str(cid) != "0":
                raise ValueError("目标目录 cid=%s 不存在或无法确认" % cid)
        elif data.get("cid") is not None and str(data.get("cid")) != str(cid):
            raise ValueError("目标目录 cid=%s 校验失败，115 返回了其它目录" % cid)
        page = data.get("data") if isinstance(data.get("data"), list) else []
        if page and seen_first and str((page[0] or {}).get("fid") or (page[0] or {}).get("cid") or "") in seen_first:
            page = []  # 重复页：丢弃，避免重复项
        items.extend(page)
        count = int(data.get("count") or len(items))
        if _dir_page_done(page, items, count, seen_first, offset):
            cache[str(cid)] = items
            return items
        offset += len(page)


def _episode_from_target(name, path=""):
    text = str(name or "") + " " + str(path or "")
    match = re.search(r"(?i)(?:^|[^a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,4})(?:[^0-9]|$)", text)
    if not match:
        match = re.search(r"(?i)(?:^|[^0-9])(\d{1,2})x(\d{1,4})(?:[^0-9]|$)", text)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"(?i)(?:^|[^a-z0-9])e(\d{1,4})(?:[^0-9]|$)", text)
    if match:
        season_match = re.search(r"(?i)(?:^|[^a-z0-9])s(\d{1,2})(?:[^0-9]|$)", str(path or ""))
        if season_match:
            return int(season_match.group(1)), int(match.group(1))
    return None, None


def _target_wanted_from_items(items):
    """从本次识别结果提取需要核对的 TMDB ID 与片名，用于只读取相关的目标子目录。"""
    ids, titles = set(), set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if item.get("tmdb_id"):
            ids.add(str(item.get("tmdb_id")))
        for key in ("matched_title", "title"):
            title = str(item.get(key) or "").strip().casefold()
            if len(title) >= 2:
                titles.add(title)
    return ids, titles


def _target_dir_relevant(name, depth, wanted_ids, wanted_titles):
    """决定定向检查时是否进入某个子目录。
    - 名称带 tmdbid 的媒体目录：仅当 ID 属于本次识别结果时进入；
    - 名称含本次片名的目录：进入；
    - 不带 tmdbid 的浅层目录（如“华语电影”“欧美剧”分类层）：最多进入两层。"""
    folded = str(name or "").casefold()
    tagged = _dir_tmdb_id(name)
    if tagged:
        return tagged in wanted_ids
    if any(title in folded for title in wanted_titles):
        return True
    return depth <= 2


def _dir_tmdb_id(name):
    # 目录名不能用 splitext（“Mr. Robot”会被当成扩展名），直接匹配标记。
    match = _TMDB_ID_RE.search(str(name or ""))
    return match.group(1) if match else ""


def _refresh_target_file_index(cookie, roots, items=None, full=False):
    """刷新目标目录快照；失败时保留旧索引且禁止执行。
    默认只读取与本次识别结果相关的子目录（按 tmdbid/片名定位），其余部分沿用上次索引；
    full=True 时完整遍历全部目标目录（目标库大时会非常慢）。"""
    wanted_ids, wanted_titles = _target_wanted_from_items(items)
    indexed, root_cids, scanned_dirs = [], [], 0
    visited_all = set()
    source_roots = []
    for root in roots:
        cid = str(root.get("cid") or "")
        if cid and cid not in root_cids:
            root_cids.append(cid)
            source_roots.append(root)
    if not source_roots:
        raise ValueError("没有配置可检查的目标目录")
    now = time.time()
    for root in source_roots:
        root_cid, root_path = str(root["cid"]), str(root.get("path") or ("cid:" + root["cid"]))
        queue, visited = deque([(root_cid, root_path, 0, False)]), set()
        while queue:
            cid, path, depth, inside_match = queue.popleft()
            if cid in visited:
                continue
            visited.add(cid)
            visited_all.add(cid)
            scanned_dirs += 1
            if scanned_dirs > 20000:
                raise ValueError("目标目录超过 20000 个子目录，已停止检查以保护后端")
            _preview_job_update(stage="preflight",
                                current="已检查 %d 个目标目录：%s" % (scanned_dirs, path[-120:]))
            for entry in _list_115_dir_verified(cookie, cid):
                if not isinstance(entry, dict):
                    continue
                if entry.get("fid") is not None and entry.get("n"):
                    fid = str(entry.get("fid"))
                    name = str(entry.get("n") or "")
                    size = int(entry.get("s") or entry.get("size") or 0)
                    sha1 = str(entry.get("sha") or entry.get("sha1") or "").upper()
                    if not re.fullmatch(r"[0-9A-F]{40}", sha1):
                        sha1 = ""
                    tmdb_id = _extract_tmdb_id(name) or _extract_tmdb_id(path) or ""
                    season, episode = _episode_from_target(name, path)
                    signature = _cache_hash(root_cid, fid, name, path, size, sha1,
                                            tmdb_id, season, episode)
                    indexed.append((root_cid, fid, cid, name, path, size, sha1,
                                    str(root.get("media_type") or ""), str(tmdb_id or ""),
                                    season, episode, signature, now))
                elif entry.get("cid") is not None and entry.get("fid") is None:
                    child = str(entry.get("cid"))
                    child_name = str(entry.get("n") or ("cid:" + child))
                    child_path = (path.rstrip("/") + "/" + child_name) if path != "/" else "/" + child_name
                    matched = inside_match or bool(
                        _dir_tmdb_id(child_name) and _dir_tmdb_id(child_name) in wanted_ids)
                    # 已命中媒体目录（含其 Season 子目录）完整读取；其余只按相关性进入。
                    if full or matched or _target_dir_relevant(child_name, depth + 1,
                                                               wanted_ids, wanted_titles):
                        queue.append((child, child_path, depth + 1, matched))
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("BEGIN IMMEDIATE")
        if full:
            for cid in root_cids:
                db.execute("DELETE FROM target_file_index WHERE target_root=?", (cid,))
        else:
            # 只替换本次实际读取过的目录内容，未读取的部分保留上次索引。
            visited_list = list(visited_all)
            for start in range(0, len(visited_list), 500):
                chunk = visited_list[start:start + 500]
                db.execute("DELETE FROM target_file_index WHERE parent_cid IN (%s)" %
                           ",".join("?" for _ in chunk), chunk)
        db.executemany("""INSERT OR REPLACE INTO target_file_index
            (target_root,fid,parent_cid,name,path,size,sha1,media_type,tmdb_id,season,episode,signature,indexed_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", indexed)
        db.commit()
    return root_cids, indexed, scanned_dirs


def _target_conflict_check(cookie, items, params, source="manual"):
    """对已识别项目执行目标库预检，冲突结果持久化并返回匹配路径。"""
    # 已按用户要求停用目标目录重复检查：不再读取目标库，直接视为无冲突。
    # 如需恢复，删除下面这个 return 即可（原逻辑保留在后面）。
    return {"target_check_run_id": "", "target_check_error": "",
            "target_conflicts": [], "target_indexed_files": 0, "target_check_disabled": True}
    roots = _target_roots_from_params(params)
    run_id = secrets.token_hex(12)
    now = time.time()
    if not roots:
        error = "未选择目标目录，无法验证资源是否已存在"
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("INSERT INTO target_conflict_run(run_id,created_at,status,roots_json,error) VALUES (?,?,?,?,?)",
                       (run_id, now, "error", "[]", error)); db.commit()
        return {"target_check_run_id": run_id, "target_check_error": error,
                "target_conflicts": [], "target_indexed_files": 0}
    try:
        root_cids, indexed, dirs_scanned = _refresh_target_file_index(
            cookie, roots, items, full=bool(params.get("target_full_check")))
        with ORGANIZER_LOCK, _organizer_db() as db:
            rows = [dict(row) for row in db.execute(
                "SELECT * FROM target_file_index WHERE target_root IN (%s)" %
                ",".join("?" for _ in root_cids), root_cids).fetchall()]
    except Exception as exc:
        error = ("目标目录完整性检查失败，未执行整理：" + str(exc))[:300]
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("INSERT INTO target_conflict_run(run_id,created_at,status,roots_json,error) VALUES (?,?,?,?,?)",
                       (run_id, now, "error", _stable_json(roots), error)); db.commit()
        _record_diagnostic("error", "target_preflight", error, {"run_id": run_id})
        return {"target_check_run_id": run_id, "target_check_error": error,
                "target_conflicts": [], "target_indexed_files": 0}

    sha_map, media_map, name_map = {}, {}, {}
    for row in rows:
        sha = str(row.get("sha1") or "")
        if sha and int(row.get("size") or 0) > 0:
            sha_map.setdefault((sha, int(row["size"])), []).append(row)
        if row.get("tmdb_id"):
            media_map.setdefault(str(row["tmdb_id"]), []).append(row)
        name_map.setdefault(str(row.get("name") or "").casefold(), []).append(row)

    conflicts = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("fid") or "")
        item_sha = str(item.get("sha") or item.get("sha1") or "").upper()
        try:
            item_size = max(0, int(item.get("size") or 0))
        except (TypeError, ValueError):
            item_size = 0
        tmdb_id = str(item.get("tmdb_id") or "")
        media_type = str(item.get("media_type") or "")
        season, episode = item.get("season"), item.get("episode")
        selected = []
        if re.fullmatch(r"[0-9A-F]{40}", item_sha) and item_size > 0:
            selected = [x for x in sha_map.get((item_sha, item_size), []) if str(x.get("fid")) != fid]
            match_type = "sha1_size"
        if not selected and tmdb_id:
            candidates = [x for x in media_map.get(tmdb_id, []) if str(x.get("fid")) != fid]
            if media_type == "movie":
                selected = [x for x in candidates if x.get("media_type") in ("movie", "rule", "")]
                match_type = "tmdb_movie"
            elif season is not None and episode is not None:
                try:
                    wanted_season, wanted_episode = int(season), int(episode)
                except (TypeError, ValueError):
                    wanted_season, wanted_episode = None, None
                selected = [x for x in candidates
                            if (x.get("media_type") in ("tv", "anime", "rule", "") and
                                x.get("season") is not None and x.get("episode") is not None and
                                str(x.get("season")).isdigit() and str(x.get("episode")).isdigit() and
                                int(x["season"]) == wanted_season and int(x["episode"]) == wanted_episode)]
                match_type = "tmdb_episode"
        if not selected:
            wanted = str(item.get("new_name") or item.get("original") or "").casefold()
            candidates = [x for x in name_map.get(wanted, []) if str(x.get("fid")) != fid]
            if candidates:
                selected = candidates[:1]
                match_type = "filename_possible"
        for target in selected[:3]:
            detail = {"source_fid": fid, "source_name": str(item.get("original") or ""),
                      "source_path": str(item.get("path") or "/"),
                      "target_fid": str(target.get("fid") or ""),
                      "target_name": str(target.get("name") or ""),
                      "target_path": str(target.get("path") or "/"),
                      "target_root": str(target.get("target_root") or ""),
                      "match_type": match_type,
                      "certainty": "possible" if match_type == "filename_possible" else "confirmed",
                      "tmdb_id": tmdb_id, "season": season, "episode": episode}
            conflicts.append(detail)

    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("INSERT INTO target_conflict_run(run_id,created_at,status,roots_json,conflict_count,error) VALUES (?,?,?,?,?,?)",
                   (run_id, now, "conflicts" if conflicts else "clear", _stable_json(roots),
                    len(conflicts), ""))
        db.executemany("""INSERT OR REPLACE INTO target_conflict
            (run_id,source_fid,target_root,target_fid,match_type,details_json,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            [(run_id, str(x["source_fid"]), str(x["target_root"]), str(x["target_fid"]),
              str(x["match_type"]), _stable_json(x), now) for x in conflicts])
        db.commit()
    by_fid = {}
    for conflict in conflicts:
        by_fid.setdefault(str(conflict["source_fid"]), conflict)
    for item in items or []:
        match = by_fid.get(str((item or {}).get("fid") or ""))
        if match:
            item["target_conflict"] = match
    return {"target_check_run_id": run_id, "target_check_error": "",
            "target_conflicts": conflicts, "target_indexed_files": len(indexed),
            "target_dirs_scanned": dirs_scanned}


def _checkpoint_save(task_key, phase, payload):
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("INSERT OR REPLACE INTO task_checkpoint(task_key,phase,payload,updated_at) VALUES (?,?,?,?)",
                   (task_key, phase, _stable_json(payload), time.time()))
        db.commit()


def _checkpoint_load(task_key, max_age=86400):
    with ORGANIZER_LOCK, _organizer_db() as db:
        row = db.execute("SELECT phase,payload,updated_at FROM task_checkpoint WHERE task_key=?", (task_key,)).fetchone()
    if not row or time.time() - float(row["updated_at"]) > max_age:
        return None
    try:
        return {"phase": row["phase"], "payload": json.loads(row["payload"])}
    except (TypeError, ValueError):
        return None


def _checkpoint_clear(task_key):
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("DELETE FROM task_checkpoint WHERE task_key=?", (task_key,))
        db.commit()


def _correction_keys(query, year=""):
    """纠错记忆的键：标题 +（有年份时）年份。同名翻拍（如 2010 版与 2024 版）互不串用。
    返回 [精确键, 旧版无年份键]；读取时先试精确键，再回落旧键以兼容已有数据。"""
    base = _norm_title(query)
    if not base:
        return []
    year = str(year or "").strip()
    keys = []
    if re.fullmatch(r"(?:19|20)\d{2}", year):
        keys.append("%s|%s" % (base, year))
    keys.append(base)
    return keys


def _correction_get(query, media_type, year=""):
    if "unittest" in sys.modules or TMDB_API_URL.rstrip("/") != "https://api.themoviedb.org/3":
        return ""
    with ORGANIZER_LOCK, _organizer_db() as db:
        for key in _correction_keys(query, year):
            row = db.execute("SELECT tmdb_id FROM correction_rule WHERE query_key=? AND media_type=?",
                             (key, media_type)).fetchone()
            if row:
                return str(row["tmdb_id"])
    return ""


def _correction_get_any(query, year=""):
    """读取最近一次人工确认的媒体类型和TMDB ID，供自动模式直接复用。"""
    if "unittest" in sys.modules or TMDB_API_URL.rstrip("/") != "https://api.themoviedb.org/3":
        return None
    with ORGANIZER_LOCK, _organizer_db() as db:
        for key in _correction_keys(query, year):
            row = db.execute(
                "SELECT media_type,tmdb_id FROM correction_rule WHERE query_key=? "
                "AND media_type IN ('movie','tv','anime') ORDER BY updated_at DESC LIMIT 1",
                (key,)).fetchone()
            if row:
                return {"media_type": str(row["media_type"]), "tmdb_id": str(row["tmdb_id"])}
    return None


def _correction_save(query, media_type, tmdb_id, year=""):
    if "unittest" in sys.modules or TMDB_API_URL.rstrip("/") != "https://api.themoviedb.org/3":
        return
    keys = _correction_keys(query, year)
    key = keys[0] if keys else ""
    if not key or not re.fullmatch(r"\d{1,10}", str(tmdb_id or "")):
        return
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("INSERT OR REPLACE INTO correction_rule(query_key,media_type,tmdb_id,updated_at) VALUES (?,?,?,?)",
                   (key, media_type, str(tmdb_id), time.time()))
        db.commit()


def _series_mapping_path(path=""):
    parts = [part.strip() for part in re.split(r"[/\\]+", str(path or "")) if part.strip()]
    if parts and re.fullmatch(
            r"(?i)(?:season|s)\s*0*\d{1,2}|第\s*0*\d{1,2}\s*季", parts[-1]):
        parts.pop()
    return "/" + "/".join(part.casefold() for part in parts) if parts else ""


def _folder_correction_get(path=""):
    normalized = _series_mapping_path(path)
    if not normalized or "unittest" in sys.modules or TMDB_API_URL.rstrip("/") != "https://api.themoviedb.org/3":
        return None
    key = "__folder__:" + _cache_hash(normalized)[:40]
    with ORGANIZER_LOCK, _organizer_db() as db:
        row = db.execute("SELECT media_type,tmdb_id,season FROM correction_rule WHERE query_key=?",
                         (key,)).fetchone()
    return ({"media_type": row["media_type"], "tmdb_id": str(row["tmdb_id"]),
             "season": row["season"]} if row else None)


def _folder_correction_save(path, media_type, tmdb_id, season=None):
    normalized = _series_mapping_path(path)
    if (not normalized or media_type not in ("tv", "anime") or
            not re.fullmatch(r"\d{1,10}", str(tmdb_id or "")) or
            "unittest" in sys.modules or TMDB_API_URL.rstrip("/") != "https://api.themoviedb.org/3"):
        return
    key = "__folder__:" + _cache_hash(normalized)[:40]
    try:
        season_value = int(season) if season is not None else None
    except (TypeError, ValueError):
        season_value = None
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute("""INSERT OR REPLACE INTO correction_rule
            (query_key,media_type,tmdb_id,updated_at,season) VALUES (?,?,?,?,?)""",
                   (key, media_type, str(tmdb_id), time.time(), season_value))
        db.commit()


FAILURE_ITEM_FIELDS = {
    "fid", "original", "new_name", "source_cid", "path", "media_type", "tmdb_id",
    "matched_title", "original_title", "year", "file_year", "season", "episode",
    "episode_title", "poster_path", "confidence", "low_confidence", "named", "rule_dir",
    "matched_alias", "matched_language", "warning", "candidates", "series_title_hint", "soft_note",
    "tmdb_tags", "tag_hint"
}
FAILURE_CONTEXT_FIELDS = {
    "movie_cid", "tv_cid", "anime_cid", "movie_folder_template", "tv_folder_template",
    "season_folder_template", "include_subtitles", "subtitle_keep_language",
    "subtitle_keep_type", "keep_cids", "rename_enabled", "move_enabled"
}


def _safe_failure_item(item):
    if not isinstance(item, dict):
        return {}
    safe = {key: item.get(key) for key in FAILURE_ITEM_FIELDS if key in item}
    # 控制持久化体积，候选结果只保留前三条且不接受任意嵌套字段。
    if isinstance(safe.get("candidates"), list):
        safe["candidates"] = safe["candidates"][:3]
    if not isinstance(safe.get("rule_dir"), dict):
        safe.pop("rule_dir", None)
    return safe


def _safe_failure_context(context):
    if not isinstance(context, dict):
        return {}
    return {key: context.get(key) for key in FAILURE_CONTEXT_FIELDS if key in context}


def _save_failure_record(item, operation, error, source="manual", context=None,
                         record_id="", count_retry=True):
    safe_item = _safe_failure_item(item)
    fid = str(safe_item.get("fid") or "")[:32]
    now = time.time()
    record_id = (str(record_id or "").strip() if record_id else secrets.token_hex(8))
    if not re.fullmatch(r"[0-9a-f]{16,32}", record_id):
        record_id = secrets.token_hex(8)
    clean_error = _scrub_diagnostic_text(error)[:500] or "未知失败原因"
    with ORGANIZER_LOCK, _organizer_db() as db:
        old = db.execute("SELECT created_at,retry_count FROM failure_records WHERE id=?",
                         (record_id,)).fetchone()
        created_at = float(old["created_at"]) if old else now
        retry_count = (int(old["retry_count"] or 0) + (1 if count_retry else 0)) if old else 0
        db.execute("""INSERT OR REPLACE INTO failure_records
            (id,created_at,updated_at,source,operation,fid,original,proposed_name,error,status,
             retry_count,last_retry_at,item_json,context_json)
            VALUES (?,?,?,?,?,?,?,?,?,'pending',?,?,?,?)""",
            (record_id, created_at, now, str(source or "manual")[:30],
             str(operation or "organize")[:30], fid,
             str(safe_item.get("original") or "")[:500],
             str(safe_item.get("new_name") or "")[:500], clean_error,
             retry_count, now if old else 0,
             _stable_json(safe_item), _stable_json(_safe_failure_context(context))))
        db.commit()
    _record_diagnostic("warning" if operation == "attention" else "error", operation, clean_error,
                       {"failure_id": record_id, "fid": fid,
                        "original": safe_item.get("original") or ""})
    return record_id


def _save_attention_records(items, source="manual", context=None):
    """把低可信度、警告或识别失败项目统一保存到待处理区，按文件 ID 去重。"""
    saved = 0
    for item in (items or []):
        if not isinstance(item, dict):
            continue
        needs_attention = bool(item.get("low_confidence") or item.get("warning") or
                               item.get("status") == "error")
        fid = str(item.get("fid") or "")
        if not needs_attention or not re.fullmatch(r"\d{1,20}", fid):
            continue
        reason = item.get("warning") or item.get("error") or "匹配度不足，需要人工选择"
        _save_failure_record(item, "attention", reason, source, context,
                             _cache_hash("attention", fid)[:16], count_retry=False)
        saved += 1
    return saved


def _failure_rows(limit=100, include_resolved=False):
    limit = max(1, min(int(limit or 100), 500))
    where = "" if include_resolved else "WHERE status!='resolved'"
    with ORGANIZER_LOCK, _organizer_db() as db:
        rows = db.execute("SELECT * FROM failure_records %s ORDER BY updated_at DESC LIMIT ?" % where,
                          (limit,)).fetchall()
    result = []
    for row in rows:
        entry = dict(row)
        try:
            entry["item"] = json.loads(entry.pop("item_json") or "{}")
            entry["context"] = json.loads(entry.pop("context_json") or "{}")
        except (TypeError, ValueError):
            entry["item"], entry["context"] = {}, {}
        result.append(entry)
    return result


def _failure_get(record_id):
    rows = []
    with ORGANIZER_LOCK, _organizer_db() as db:
        row = db.execute("SELECT * FROM failure_records WHERE id=?", (record_id,)).fetchone()
        if row:
            rows = [row]
    if not rows:
        return None
    entry = dict(rows[0])
    try:
        entry["item"] = json.loads(entry.pop("item_json") or "{}")
        entry["context"] = json.loads(entry.pop("context_json") or "{}")
    except (TypeError, ValueError):
        entry["item"], entry["context"] = {}, {}
    return entry


def _resolve_failure(record_id):
    with ORGANIZER_LOCK, _organizer_db() as db:
        changed = db.execute("UPDATE failure_records SET status='resolved',updated_at=?,last_retry_at=? WHERE id=?",
                             (time.time(), time.time(), record_id)).rowcount
        db.commit()
    return bool(changed)


def _clear_failure_records(resolved_only=True):
    with ORGANIZER_LOCK, _organizer_db() as db:
        if resolved_only:
            changed = db.execute("DELETE FROM failure_records WHERE status='resolved'").rowcount
        else:
            changed = db.execute("DELETE FROM failure_records").rowcount
        db.commit()
    return int(changed or 0)


def _diagnostic_db_counts():
    result = {}
    try:
        with ORGANIZER_LOCK, _organizer_db() as db:
            for table in ("file_index", "tmdb_cache", "folder_cache", "task_checkpoint",
                          "correction_rule", "failure_records", "target_file_index",
                          "target_conflict_run", "target_conflict"):
                result[table] = int(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0])
    except Exception as exc:
        result["error"] = type(exc).__name__
    return result


def _diagnostic_file_states():
    result = {}
    for name, path in (("organizer_db", ORGANIZER_DB_FILE), ("notify_db", NOTIFY_DB_FILE),
                       ("notify_config", NOTIFY_CONFIG_FILE), ("auto_config", AUTO_CONFIG_FILE),
                       ("watch_config", WATCH_CONFIG_FILE),
                       ("undo_log", os.path.join(BASE_DIR, "undo_log.json"))):
        try:
            stat = os.stat(path)
            result[name] = {"exists": True, "size": stat.st_size, "modified_at": stat.st_mtime}
        except OSError:
            result[name] = {"exists": False, "size": 0}
    return result


_VAULT_DIAGNOSTIC_ROW = re.compile(
    rb"([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} [+-][0-9]{4}) "
    rb"vault-diag: (keychain-read -?[0-9]{1,10}|missing-no-create|reused|migrated|created|"
    rb"verifier-absent|verifier-failed|verifier-ok|verifier-restored)"
)


def _vault_diagnostic_events():
    if not EMBEDDED_MODE:
        return []
    path = os.path.join(BASE_DIR, "embedded_boot.log")
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            start = max(0, handle.tell() - 65536)
            handle.seek(start)
            lines = handle.read(65536).splitlines()
            if start:
                lines = lines[1:]
    except OSError:
        return []
    result = []
    for line in lines:
        row = _VAULT_DIAGNOSTIC_ROW.fullmatch(line)
        if row:
            result.append({"time": row[1].decode("ascii"), "event": row[2].decode("ascii")})
    return result[-80:]


def build_diagnostic_zip(params):
    """默认只导出统计项，详细记录须由用户在导出时选择。"""
    detailed = isinstance(params, dict) and params.get("detailed") is True
    with AUTO_LOCK:
        tasks = {name: {"enabled": bool(job.get("enabled")), "running": bool(job.get("running"))}
                 for name, job in (("auto", AUTO_JOB), ("watch", WATCH_JOB))}
    summary = {
        "proxy_version": PROXY_VERSION, "python": sys.version.split()[0],
        "database_counts": _diagnostic_db_counts(), "local_file_states": _diagnostic_file_states(),
        "tasks": tasks, "detailed": detailed,
    }
    for state in summary["local_file_states"].values():
        state.pop("modified_at", None)

    files = {"诊断摘要.json": json.dumps(summary, ensure_ascii=False, indent=2)}
    if detailed:
        client = params.get("client")
        client = client if isinstance(client, dict) else {}
        client_fields = ("user_agent", "language", "screen", "timezone")
        files["客户端信息.json"] = json.dumps(
            {key: _scrub_diagnostic_text(client[key], 500) for key in client_fields if key in client},
            ensure_ascii=False, indent=2)
        files["前端状态日志.txt"] = _scrub_diagnostic_text(params.get("frontend_logs"), 120000)
        vault_events = _vault_diagnostic_events()
        if vault_events:
            files["保险库诊断.json"] = json.dumps(vault_events, ensure_ascii=False, indent=2)
        with DIAGNOSTIC_LOCK:
            events = list(DIAGNOSTIC_EVENTS)
        safe_events = [
            {key: _scrub_diagnostic_text(event[key]) for key in ("time", "level", "area", "message")
             if key in event}
            for event in events if isinstance(event, dict)]
        failures = []
        for record in _failure_rows(100, include_resolved=True):
            item = record.get("item") or {}
            failures.append({key: _scrub_diagnostic_text(item[key], 500)
                             for key in ("original", "new_name", "path") if key in item})
        files["后端事件.json"] = json.dumps(safe_events, ensure_ascii=False, indent=2)
        files["整理失败摘要.json"] = json.dumps(failures, ensure_ascii=False, indent=2)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    data = buffer.getvalue()
    _record_diagnostic("info", "diagnostic", "已生成故障包", {"bytes": len(data), "detailed": detailed})
    return {"state": 1, "filename": "115CK_Diagnostic_%s.zip" % stamp,
            "mime": "application/zip", "data_base64": base64.b64encode(data).decode("ascii"),
            "size": len(data)}


def _check_failure_new_name(original, new_name):
    if not original or not new_name or len(new_name) > 255 or _safe_media_name(new_name) != new_name:
        raise ValueError("纠错后的目标文件名无效")
    if os.path.splitext(original)[1].lower() != os.path.splitext(new_name)[1].lower():
        raise ValueError("纠错时必须保留原视频扩展名")

def _reidentify_failure_item(item, params, context):
    """「待处理」记录里没有 TMDB 匹配（旧版识别失败时留下的）：重试前先用当前识别逻辑重新识别一次。
    成功则返回带完整匹配信息的新 item；失败返回 (None, 原因)，原因是识别阶段给出的真实原因。"""
    fid = str(item.get("fid") or "")
    entry = {"fid": fid, "name": item.get("original"), "path": item.get("path") or "",
             "source_cid": item.get("source_cid") or ""}
    if item.get("season") is not None and item.get("episode") is not None:
        entry["force_season"], entry["force_episode"] = item.get("season"), item.get("episode")
    req = {
        "files": [entry],
        "tmdb_token": str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip(),
        "media_type": str(item.get("media_type") or params.get("media_type") or "auto"),
        "language": str(params.get("language") or "zh-CN"),
        "default_season": params.get("default_season") or 1,
        "tv_template": context.get("tv_template") or params.get("tv_template") or DEFAULT_TV_TEMPLATE,
        "movie_template": context.get("movie_template") or params.get("movie_template") or DEFAULT_MOVIE_TEMPLATE,
        "rules": params.get("rules") or [],
        "skip_named": True, "classify_named": True,
    }
    if req["media_type"] not in ("auto", "movie", "tv", "anime"):
        req["media_type"] = "auto"
    try:
        preview = build_tmdb_proposals(req)
    except ValueError as exc:
        return None, str(exc)[:200]
    fresh = ((preview or {}).get("items") or [None])[0]
    if not fresh:
        return None, "重新识别没有返回结果"
    if fresh.get("status") == "error" or not fresh.get("tmdb_id") or not fresh.get("new_name"):
        return None, str(fresh.get("error") or fresh.get("warning") or "重新识别仍未匹配到 TMDB 条目")[:200]
    if fresh.get("warning") or fresh.get("low_confidence"):
        return None, str(fresh.get("warning") or "重新识别的匹配可信度偏低，请用「修正匹配」确认")[:200]
    # 最后一道核对：文件名里的片名必须和匹配到的 TMDB 条目对得上，否则宁可拒绝也不静默用错
    # （曾出现文件夹里放进新剧后，被旧的文件夹记忆串到别的剧上）。
    try:
        parsed_q = str(parse_media_filename(str(item.get("original") or ""), str(item.get("path") or ""),
                                            1, allow_sequence=False).get("query") or "").strip()
        if parsed_q and fresh.get("matched_title"):
            fake = {"name": fresh.get("matched_title"), "original_name": fresh.get("original_title") or "",
                    "title": fresh.get("matched_title"), "original_title": fresh.get("original_title") or "",
                    "id": fresh.get("tmdb_id")}
            kind = "movie" if fresh.get("media_type") == "movie" else "tv"
            sim, _via = _verify_title_against_tmdb(parsed_q, fake, kind,
                                                   str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip())
            if sim < 0.45:
                _record_diagnostic("warning", "retry", "重新识别结果与文件名片名不符，已拒绝",
                                   {"failure_id": str(item.get("fid")), "query": parsed_q[:80],
                                    "matched": str(fresh.get("matched_title"))[:80],
                                    "tmdb_id": str(fresh.get("tmdb_id")), "sim": round(sim, 2)})
                return None, "文件名片名《%s》与匹配到的《%s》不符，已拒绝（可点「修正匹配」手动指定）" % (
                    parsed_q[:40], str(fresh.get("matched_title"))[:40])
    except Exception as _e:
        _swallow("_reidentify_failure_item:verify", _e)
    merged = dict(item)
    merged.update(_safe_failure_item(fresh))
    for key in ("fid", "original", "source_cid", "path"):
        if key in item:
            merged[key] = item[key]
    return merged, ""

def retry_failure_record(params):
    record_id = str(params.get("failure_id") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{16,32}", record_id):
        raise ValueError("失败记录编号无效")
    record = _failure_get(record_id)
    if not record or record.get("status") == "resolved":
        raise ValueError("失败记录不存在或已经处理完成")
    cookie = str(params.get("cookie") or "")
    if not cookie:
        raise ValueError("CK 为空")
    original_item = record.get("item") or {}
    corrected = _safe_failure_item(params.get("item") or {})
    item = dict(original_item)
    item.update(corrected)
    # 文件身份和来源不可被纠错界面改写，避免误操作其它文件。
    for key in ("fid", "original", "source_cid", "path"):
        if key in original_item:
            item[key] = original_item[key]
    fid = str(item.get("fid") or "")
    original = str(item.get("original") or "")
    new_name = str(item.get("new_name") or "")
    if not re.fullmatch(r"\d{1,20}", fid):
        raise ValueError("原文件 ID 无效")
    context = dict(record.get("context") or {})
    context.update(_safe_failure_context(params))
    operation = str(record.get("operation") or "organize")
    needs_reidentify = (operation == "attention" and
                        not re.fullmatch(r"\d{1,10}", str(item.get("tmdb_id") or "")))
    if not needs_reidentify:
        _check_failure_new_name(original, new_name)
    rename_only = operation == "rename" or (
        operation == "attention" and context.get("move_enabled") is False)
    if operation == "attention" and context.get("rename_enabled") is False:
        item["new_name"] = original
        item["named"] = True
        new_name = original
    if operation == "attention" and not rename_only:
        # 记录里没有 TMDB 匹配（旧版识别失败留下的，或冲突已解除）：先自动重新识别，
        # 不再要求用户必须先走一遍「修正匹配」。识别不了才报错，并写出识别阶段的真实原因。
        if not re.fullmatch(r"\d{1,10}", str(item.get("tmdb_id") or "")):
            fresh_item, why = _reidentify_failure_item(item, params, context)
            if fresh_item is None:
                raise ValueError("自动重新识别未成功：%s（可点「修正匹配」手动指定）" % (why or "未知原因"))
            item = fresh_item
            new_name = str(item.get("new_name") or "")
            _check_failure_new_name(original, new_name)
            _record_diagnostic("info", "retry", "待处理项缺少匹配，已自动重新识别",
                               {"failure_id": record_id, "fid": fid,
                                "tmdb_id": str(item.get("tmdb_id")), "new_name": new_name[:120]})
        media_type = str(item.get("media_type") or "")
        if media_type not in ("movie", "tv", "anime"):
            raise ValueError("请先确认媒体类型后再重试")
        if not re.fullmatch(r"\d{1,10}", str(item.get("tmdb_id") or "")):
            raise ValueError("请先完成正确的 TMDB 匹配；TMDB ID 不能为空")
        if not str(item.get("matched_title") or "").strip() or not re.fullmatch(
                r"(?:19|20)\d{2}", str(item.get("year") or "")):
            raise ValueError("请先完成正确的 TMDB 匹配；标题和年份不能为空")
        if media_type == "movie":
            # 电影不允许继承此前误判产生的 Season 01 信息。
            item["season"], item["episode"] = None, None
        elif item.get("season") is None or item.get("episode") is None:
            raise ValueError("剧集或动漫必须确认季数和集数后才能重试")
    if rename_only:
        try:
            _115_json("https://webapi.115.com/files/batch_rename", cookie,
                      {"files_new_name[%s]" % fid: new_name}, timeout=30)
            subtitle_results = (_rename_sidecars(
                cookie, str(item.get("source_cid") or ""), original, new_name, None,
                context.get("subtitle_keep_language") is not False,
                context.get("subtitle_keep_type") is not False)
                if context.get("include_subtitles") is not False else [])
            _resolve_failure(record_id)
            _record_diagnostic("info", "retry", "失败项重试成功",
                               {"failure_id": record_id, "fid": fid})
            return {"state": 1, "success": 1, "failed": 0, "failure_id": record_id,
                    "results": [{"fid": fid, "state": 1, "new_name": new_name,
                                 "subtitle_results": subtitle_results}]}
        except Exception as exc:
            _save_failure_record(item, operation, str(exc), "retry", context, record_id)
            return {"state": 1, "success": 0, "failed": 1, "failure_id": record_id,
                    "results": [{"fid": fid, "state": 0,
                                 "message": _scrub_diagnostic_text(exc)[:300],
                                 "failure_id": record_id}]}
    preflight_params = dict(context)
    preflight_params["items"] = [item]
    check = _target_conflict_check(cookie, [item], preflight_params, source="retry")
    if check.get("target_check_error") or check.get("target_conflicts"):
        return {"state": 1, "success": 0, "failed": 1, "failure_id": record_id,
                "conflict_pause": True, "target_check_error": check.get("target_check_error", ""),
                "target_conflicts": check.get("target_conflicts", []),
                "message": "重试已暂停：目标目录存在重复资源或无法完成检查"}
    movie_cid = str(context.get("movie_cid") or "")
    tv_cid = str(context.get("tv_cid") or "")
    anime_cid = str(context.get("anime_cid") or "")
    if not re.fullmatch(r"\d{1,20}", movie_cid) or not re.fullmatch(r"\d{1,20}", tv_cid):
        raise ValueError("请先在当前设置中选择电影和电视剧媒体库目录")
    return organize_tmdb_items(
        cookie, [item], movie_cid, tv_cid, anime_cid or None,
        context.get("movie_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        context.get("tv_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        context.get("season_folder_template") or DEFAULT_SEASON_FOLDER_TEMPLATE,
        context.get("include_subtitles") is not False,
        keep_cids=context.get("keep_cids") or [],
        subtitle_keep_language=context.get("subtitle_keep_language") is not False,
        subtitle_keep_type=context.get("subtitle_keep_type") is not False,
        failure_source="retry", record_failures=True, retry_failure_id=record_id)


def reconcile_failure_records(params):
    """核对待处理记录：文件已不在来源目录（已被整理/移走/删除）的记录自动标记为已解决。

    只在来源目录读取成功时才判定；读取失败的目录整体跳过，不会误清。
    每个来源目录只读一次（实时读取，不用缓存）。"""
    cookie = str(params.get("cookie") or "")
    if not cookie:
        raise ValueError("CK 为空")
    pending = [r for r in _failure_rows(200) if r.get("status") != "resolved"]
    by_source = {}
    for row in pending:
        item = row.get("item") or {}
        fid = str(item.get("fid") or row.get("fid") or "")
        source_cid = str(item.get("source_cid") or "")
        if re.fullmatch(r"\d{1,20}", fid) and re.fullmatch(r"\d{1,20}", source_cid):
            by_source.setdefault(source_cid, []).append((row, fid))
    resolved, skipped_dirs = [], []
    for source_cid, entries in by_source.items():
        try:
            present = {str(x.get("fid")) for x in _list_115_dir(cookie, source_cid, use_cache=False)
                       if x.get("fid") is not None}
        except Exception as exc:
            skipped_dirs.append(source_cid)
            _record_diagnostic("warning", "reconcile", "来源目录读取失败，已跳过核对",
                               {"cid": source_cid, "reason": _scrub_diagnostic_text(exc)[:160]})
            continue
        for row, fid in entries:
            if fid not in present and _resolve_failure(row["id"]):
                resolved.append(row["id"])
    _record_diagnostic("info", "reconcile", "待处理记录核对完成",
                       {"pending": len(pending), "resolved": len(resolved),
                        "skipped_dirs": len(skipped_dirs)})
    return {"state": 1, "pending": len(pending), "resolved": len(resolved),
            "skipped_dirs": len(skipped_dirs)}


def _failure_group_key(record):
    """同一目录下同一部剧（或同一影片）的待处理项目归为一组。"""
    item = (record or {}).get("item") or {}
    name = str(item.get("original") or record.get("original") or "")
    stem = re.split(r"\s*-\s*[Ss]\d{1,2}[Ee]\d{1,3}", name)[0].strip()
    if not stem:
        stem = str(item.get("matched_title") or os.path.splitext(name)[0])
    return (str(item.get("path") or ""), str(item.get("source_cid") or ""), stem.casefold())


def _derive_sibling_name(reference_new_name, reference_item, sibling):
    """按参考项已确认的目标文件名推导同组其它集的目标文件名（只替换 SxxExx 与集标题）。
    无法可靠推导时返回 None，调用方不得在未改名的情况下直接移动该文件。"""
    ref_name = str(reference_new_name or "")
    match = re.search(r"(?i)(S)(\d{1,2})(E)(\d{1,4})", ref_name)
    try:
        season, episode = int(sibling.get("season")), int(sibling.get("episode"))
    except (TypeError, ValueError):
        return None
    if not match:
        return None
    new_marker = "%s%0*d%s%0*d" % (match.group(1), len(match.group(2)), season,
                                   match.group(3), len(match.group(4)), episode)
    stem, ref_ext = os.path.splitext(ref_name)
    new_stem = stem[:match.start()] + new_marker + stem[match.end():]
    ref_title = str(reference_item.get("episode_title") or "").strip()
    if ref_title and ref_title in new_stem:
        sib_title = str(sibling.get("episode_title") or "").strip()
        if not sib_title:
            return None  # 模板含集标题但拿不到本集标题：不猜
        new_stem = new_stem.replace(ref_title, sib_title)
    ext = os.path.splitext(str(sibling.get("original") or ""))[1] or ref_ext
    name = new_stem + ext
    return name if name and len(name) <= 255 and _safe_media_name(name) == name else None


def retry_failure_group(params):
    """先重试参考项，成功后把同目录同名剧集的其余待处理项一起重试。

    参考项的 TMDB 匹配（tmdb_id / 标题 / 年份 / 媒体类型）会继承给同组项目，
    这样“TMDB 中没有 SxxExx”这类整批入库的剧集只需确认一次。
    """
    reference_id = str(params.get("failure_id") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{16,32}", reference_id):
        raise ValueError("失败记录编号无效")
    reference = _failure_get(reference_id)
    if not reference:
        raise ValueError("失败记录不存在")
    results = []
    first = None
    if reference.get("status") != "resolved":
        first = retry_failure_record(params)
        results.append({"failure_id": reference_id,
                        "original": reference.get("original"),
                        "state": 1 if not int(first.get("failed") or 0) else 0,
                        "message": "" if not int(first.get("failed") or 0) else
                        str(((first.get("results") or [{}])[0]).get("message")
                            or first.get("message") or "重试失败")})
        if first.get("conflict_pause") or int(first.get("failed") or 0):
            return {"state": 1, "group": results, "success": 0,
                    "failed": len(results), "first": first,
                    "message": "参考项未成功，已停止同组重试"}
    reference_item = dict(reference.get("item") or {})
    corrected = _safe_failure_item(params.get("item") or {})
    for key in ("tmdb_id", "matched_title", "year", "media_type", "season"):
        if corrected.get(key) not in (None, "", []):
            reference_item[key] = corrected[key]
    if corrected.get("episode_title"):
        reference_item["episode_title"] = corrected["episode_title"]
    reference_new_name = str(corrected.get("new_name") or reference_item.get("new_name")
                             or reference.get("proposed_name") or "")
    key = _failure_group_key(reference)
    ok = sum(1 for x in results if x.get("state"))
    failed = sum(1 for x in results if not x.get("state"))
    _group_started = time.monotonic()
    _req_before = (_REQ_STATS["count"], _REQ_STATS["wait"])
    siblings = []
    for row in _failure_rows(200):
        if row.get("id") == reference_id or row.get("status") == "resolved":
            continue
        if _failure_group_key(row) != key:
            continue
        sibling = dict(row.get("item") or {})
        # 继承参考项确认过的 TMDB 匹配，集号与文件名仍用各自的
        for field in ("tmdb_id", "matched_title", "year", "media_type"):
            if not sibling.get(field) and reference_item.get(field):
                sibling[field] = reference_item[field]
        if not sibling.get("season") and reference_item.get("season"):
            sibling["season"] = reference_item["season"]
        sibling["new_name"] = str(sibling.get("new_name") or row.get("proposed_name") or "")
        sibling["low_confidence"] = False
        original_name = str(sibling.get("original") or "")
        sibling_context = dict(row.get("context") or {})
        sibling_context.update(_safe_failure_context(params))
        if sibling_context.get("rename_enabled") is not False and (
                not sibling["new_name"] or sibling["new_name"] == original_name):
            # 以前这里直接退回原文件名，导致同组其它集被“只移动不改名”。
            derived = _derive_sibling_name(reference_new_name, reference_item, sibling)
            if derived:
                sibling["new_name"] = derived
            else:
                results.append({"failure_id": row["id"], "original": row.get("original"),
                                "state": 0, "message": "无法推断目标文件名，已跳过（未移动），请单独修正后重试"})
                failed += 1
                continue
        elif not sibling["new_name"]:
            sibling["new_name"] = original_name
        siblings.append((row, sibling))

    def _record_outcome(row, entry_failed, message):
        nonlocal ok, failed
        results.append({"failure_id": row["id"], "original": row.get("original"),
                        "state": 0 if entry_failed else 1, "message": message})
        if entry_failed:
            failed += 1
        else:
            ok += 1

    def _retry_single(row, sibling):
        request = dict(params)
        request["failure_id"] = row["id"]
        request["item"] = sibling
        try:
            outcome = retry_failure_record(request)
            entry_failed = int(outcome.get("failed") or 0)
            message = ""
            if entry_failed:
                message = str(((outcome.get("results") or [{}])[0]).get("message")
                              or outcome.get("message") or "重试失败")
        except Exception as exc:
            entry_failed, message = 1, _scrub_diagnostic_text(exc)[:200]
        _record_outcome(row, entry_failed, message)

    # 同组项目合并为一次整理调用：目录只查一次、改名/移动并发提交，
    # 比逐集完整走一遍流程少很多 115 请求（每个请求至少间隔 MIN_INTERVAL 秒）。
    batch, singles = [], []
    for row, sibling in siblings:
        context = dict(row.get("context") or {})
        context.update(_safe_failure_context(params))
        operation = str(row.get("operation") or "organize")
        rename_only = operation == "rename" or (
            operation == "attention" and context.get("move_enabled") is False)
        original = str(sibling.get("original") or "")
        new_name = str(sibling.get("new_name") or "")
        fid = str(sibling.get("fid") or "")
        valid = (operation in ("attention", "organize") and not rename_only
                 and context.get("rename_enabled") is not False
                 and re.fullmatch(r"\d{1,20}", fid)
                 and sibling.get("media_type") in ("tv", "anime")
                 and re.fullmatch(r"\d{1,10}", str(sibling.get("tmdb_id") or ""))
                 and str(sibling.get("matched_title") or "").strip()
                 and re.fullmatch(r"(?:19|20)\d{2}", str(sibling.get("year") or ""))
                 and sibling.get("season") is not None and sibling.get("episode") is not None
                 and original and new_name and len(new_name) <= 255
                 and _safe_media_name(new_name) == new_name
                 and os.path.splitext(original)[1].lower() == os.path.splitext(new_name)[1].lower()
                 and re.fullmatch(r"\d{1,20}", str(context.get("movie_cid") or ""))
                 and re.fullmatch(r"\d{1,20}", str(context.get("tv_cid") or "")))
        if valid:
            batch.append((row, sibling, context))
        else:
            singles.append((row, sibling))

    if batch:
        context = batch[0][2]
        same = [x for x in batch if x[2] == context]
        singles.extend((r, s_) for r, s_, c in batch if c != context)
        batch = same
        batch_items = [x[1] for x in batch]
        try:
            check = _target_conflict_check(str(params.get("cookie") or ""), batch_items,
                                           dict(context, items=batch_items), source="retry")
            if check.get("target_check_error") or check.get("target_conflicts"):
                raise ValueError("目标目录存在重复资源或无法完成检查")
            outcome = organize_tmdb_items(
                str(params.get("cookie") or ""), batch_items,
                str(context.get("movie_cid") or ""), str(context.get("tv_cid") or ""),
                str(context.get("anime_cid") or "") or None,
                context.get("movie_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
                context.get("tv_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
                context.get("season_folder_template") or DEFAULT_SEASON_FOLDER_TEMPLATE,
                context.get("include_subtitles") is not False,
                keep_cids=context.get("keep_cids") or [],
                subtitle_keep_language=context.get("subtitle_keep_language") is not False,
                subtitle_keep_type=context.get("subtitle_keep_type") is not False,
                failure_source="retry", record_failures=True,
                retry_failure_ids={str(x[1].get("fid")): x[0]["id"] for x in batch})
            by_fid = {str(x.get("fid")): x for x in outcome.get("results") or []}
            for row, sibling, _ctx in batch:
                got = by_fid.get(str(sibling.get("fid"))) or {}
                _record_outcome(row, not got.get("state"),
                                "" if got.get("state") else str(got.get("message") or "重试失败"))
        except Exception as exc:
            # 批量路径整体异常：逐个回退到原有的单项重试，保证不比以前更差。
            _record_diagnostic("warning", "retry", "同组批量提交失败，改为逐个重试",
                               {"reason": _scrub_diagnostic_text(exc)[:200]})
            singles = [(r, s_) for r, s_, _c in batch] + singles
    for row, sibling in singles:
        _retry_single(row, sibling)
    _record_diagnostic("info", "retry_timing", "同组重试耗时统计", {
        "siblings": len(siblings), "batched": len(siblings) - len(singles),
        "seconds": round(time.monotonic() - _group_started, 1),
        "requests_115": _REQ_STATS["count"] - _req_before[0],
        "throttle_wait_s": round(_REQ_STATS["wait"] - _req_before[1], 1)})
    _record_diagnostic("info", "retry", "同组批量重试完成",
                       {"success": ok, "failed": failed, "reference": reference_id})
    return {"state": 1, "group": results, "success": ok, "failed": failed,
            "message": "同组重试：成功 %d 个，失败 %d 个" % (ok, failed)}


def _notify_failure_retry_result(result, records=None, automatic=False):
    """失败项重试无论成功或失败，都写入通知中心并交给现有队列发送。"""
    result = result if isinstance(result, dict) else {}
    records = [x for x in (records or []) if isinstance(x, dict)]
    success = int(result.get("success") or 0)
    failed = int(result.get("failed") or 0)
    names = [str(x.get("original") or (x.get("item") or {}).get("original") or "未知文件")
             for x in records[:10]]
    mode = "自动" if automatic else "手动"
    if success and not failed:
        title, stage = "失败项目重试成功", "success"
    elif success:
        title, stage = "失败项目重试部分成功", "error"
    else:
        title, stage = "失败项目重试失败", "error"
    lines = ["%s重试：成功 %d 个，失败 %d 个。" % (mode, success, failed)]
    if names:
        lines.extend(["", "文件："] + ["- " + name for name in names])
    failed_messages = []
    entries = result.get("group") or result.get("results") or []
    for entry in entries:
        if isinstance(entry, dict) and not entry.get("state"):
            message = str(entry.get("message") or "未知错误")
            if message not in failed_messages:
                failed_messages.append(message)
    if failed_messages:
        lines.extend(["", "失败原因："] + ["- " + x[:240] for x in failed_messages[:5]])
    return _notify_quietly({}, title, "\n".join(lines), stage)


def _auto_retry_network_failures(config, result):
    """批次收尾时只补重试瞬时网络失败项，复用原TMDB结果，不重新识别。"""
    result = result if isinstance(result, dict) else {}
    entries = list(result.get("results") or [])
    result["initial_success"] = sum(1 for x in entries if x.get("state"))
    result["initial_failed"] = sum(1 for x in entries if not x.get("state"))
    candidates = [x for x in entries
                  if not x.get("state") and x.get("failure_id")
                  and _is_transient_network_error(x.get("message"))]
    result["auto_retry_attempted"] = len(candidates)
    result["auto_retry_success"] = 0
    result["auto_retry_failed"] = len(candidates)
    if not candidates:
        return result
    _record_diagnostic("info", "auto-retry",
                       "发现%d个网络失败项目，10秒后自动重试" % len(candidates))
    if SERVER_STOPPING.wait(10) or _organize_cancelled():
        return result
    # 首轮目录状态可能已经变化；补重试前建立一份新的单批快照。
    DIR_CACHE_LOCAL.items = {}
    DIR_CACHE_LOCAL.verified = {}
    replacements = {}
    retried_records = []
    retry_success = 0
    for failed_entry in candidates:
        failure_id = str(failed_entry.get("failure_id") or "")
        record = _failure_get(failure_id)
        if not record:
            continue
        retried_records.append(record)
        try:
            outcome = retry_failure_record({"failure_id": failure_id,
                                            "cookie": str(config.get("cookie") or "")})
        except Exception as exc:
            outcome = {"state": 1, "success": 0, "failed": 1,
                       "results": [{"state": 0, "failure_id": failure_id,
                                    "message": _scrub_diagnostic_text(exc)[:300]}]}
        if int(outcome.get("success") or 0) > 0 and not int(outcome.get("failed") or 0):
            replacement = next((x for x in outcome.get("results") or [] if x.get("state")), None)
            if replacement:
                replacement = dict(replacement)
                item = record.get("item") or {}
                replacement.setdefault("original", item.get("original") or record.get("original") or "")
                replacement.setdefault("source_path", item.get("path") or "/")
                replacement.setdefault("media_type", item.get("media_type") or "")
                replacements[failure_id] = replacement
                retry_success += 1
    result["results"] = [replacements.get(str(x.get("failure_id") or ""), x) for x in entries]
    result["auto_retry_success"] = retry_success
    result["auto_retry_failed"] = len(candidates) - retry_success
    result["success"] = sum(1 for x in result["results"] if x.get("state"))
    result["failed"] = sum(1 for x in result["results"] if not x.get("state"))
    result["moved"] = sum(1 for x in result["results"]
                          if x.get("state") and (x.get("destination_relative") or x.get("target_cid")))
    result["renamed"] = sum(1 for x in result["results"]
                            if x.get("state") and x.get("new_name")
                            and x.get("new_name") != x.get("original"))
    _record_diagnostic("info" if not result["auto_retry_failed"] else "warning", "auto-retry",
                       "网络失败项目自动重试完成",
                       {"success": retry_success, "failed": result["auto_retry_failed"]})
    _notify_failure_retry_result(
        {"success": retry_success, "failed": result["auto_retry_failed"],
         "results": result["results"]}, retried_records, automatic=True)
    return result


def _notify_db():
    """通知中心与任务运行记录；每连接检查版本，事务与关闭语义同 _organizer_db。"""
    return _schema_db(NOTIFY_DB_FILE, _init_notify_schema)


def _init_notify_schema(db):
    """建表/迁移（原 _notify_db 函数体），只在首次打开库时执行一次。"""
    db.execute("""CREATE TABLE IF NOT EXISTS notices (
        id TEXT PRIMARY KEY, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        event_type TEXT NOT NULL, level TEXT NOT NULL, title TEXT NOT NULL,
        content TEXT NOT NULL, url TEXT DEFAULT '', status TEXT NOT NULL,
        provider TEXT DEFAULT '', retry_count INTEGER DEFAULT 0,
        next_retry_at REAL DEFAULT 0, send_record_id TEXT DEFAULT '',
        message_content_id TEXT DEFAULT '', last_error TEXT DEFAULT '',
        response_json TEXT DEFAULT '')""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(notices)").fetchall()}
    if "stage" not in columns:
        db.execute("ALTER TABLE notices ADD COLUMN stage TEXT DEFAULT ''")
    db.execute("""CREATE TABLE IF NOT EXISTS task_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL,
        mode TEXT NOT NULL, scanned INTEGER DEFAULT 0, recognized INTEGER DEFAULT 0,
        renamed INTEGER DEFAULT 0, moved INTEGER DEFAULT 0, subtitles INTEGER DEFAULT 0,
        cleaned INTEGER DEFAULT 0, success INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
        attention INTEGER DEFAULT 0, duration_seconds REAL DEFAULT 0)""")
    db.execute("CREATE TABLE IF NOT EXISTS notify_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_notices_due ON notices(status,next_retry_at)")
    db.commit()


def _load_notify_config():
    try:
        data = _read_private_config(NOTIFY_CONFIG_FILE)
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    # 不再内置任何凭据：spt 未在设置页填写时保持缺省，通知发送会提示未配置。
    return data


def _save_notify_config(config):
    with _secret_config_lock(NOTIFY_CONFIG_FILE):
        return _save_notify_config_locked(config)


def _save_notify_config_locked(config):
    allowed = {key: config.get(key) for key in (
        "enabled", "provider", "spt", "app_token", "uid", "webhook", "external_details",
        "on_start", "on_progress", "on_success", "on_error", "on_attention",
        "success_mode", "daily_report", "daily_report_hour", "daily_report_time",
        "health_monitor", "stage_notice_version", "client_timezone",
        "client_utc_offset_minutes", "client_time_ms") if key in config}
    current = _load_notify_config()
    try:
        allowed["client_utc_offset_minutes"] = max(
            -840, min(840, int(allowed.get("client_utc_offset_minutes") or 0)))
    except (TypeError, ValueError):
        allowed["client_utc_offset_minutes"] = 0
    # 掩码或空值表示保留原凭据，避免前端再次拿到秘密。
    for key in ("spt", "app_token", "uid", "webhook"):
        value = str(allowed.get(key) or "")
        if not value or "•" in value:
            if current.get(key):
                allowed[key] = current[key]
            else:
                allowed.pop(key, None)
    _write_private_config(NOTIFY_CONFIG_FILE, allowed)
    return allowed


def _migrate_notify_config_v55():
    """旧版把开始/进度默认关闭；升级时只自动开启一次，之后尊重用户选择。"""
    config = _load_notify_config()
    if config and int(config.get("stage_notice_version") or 0) < 55:
        config["on_start"] = True
        config["on_progress"] = True
        config["stage_notice_version"] = 55
        _save_notify_config(config)


def _migrate_notices_v58():
    """digest 模式已移除：把历史遗留的 digest 记录标记为 cancelled，避免永久占位。"""
    try:
        with NOTIFY_LOCK, _notify_db() as db:
            db.execute("UPDATE notices SET status='cancelled',updated_at=? WHERE status='digest'",
                       (time.time(),))
            db.commit()
    except Exception as _e:
        _swallow("_migrate_notices_v58:0", _e)


def _migrate_notices_v84():
    """升级时取消超过5分钟的旧阶段通知，防止后端恢复后集中补发过期进度。"""
    try:
        with NOTIFY_LOCK, _notify_db() as db:
            db.execute("""UPDATE notices SET status='cancelled',updated_at=?
                WHERE status IN ('pending','retrying') AND stage IN ('start','progress')
                  AND created_at<?""", (time.time(), time.time() - 300))
            db.commit()
    except Exception as _e:
        _swallow("_migrate_notices_v84:1", _e)


def _masked_notify_config():
    config = _load_notify_config()
    def mask(value):
        value = str(value or "")
        return (value[:6] + "••••" + value[-4:]) if len(value) > 12 else ("••••••" if value else "")
    for key in ("spt", "app_token", "uid", "webhook"):
        config[key] = mask(config.get(key))
    config["configured"] = bool(_load_notify_config().get("provider"))
    return config


def _resolved_notify_config(config=None):
    saved = _load_notify_config()
    incoming = config if isinstance(config, dict) else {}
    merged = dict(saved)
    for key, value in incoming.items():
        if key in ("spt", "app_token", "uid", "webhook") and (not value or "•" in str(value)):
            continue
        merged[key] = value
    return merged


def _notification_allowed(config, stage):
    if not config.get("enabled"):
        return False
    setting = {"start": "on_start", "progress": "on_progress", "success": "on_success",
               "error": "on_error", "attention": "on_attention"}.get(stage)
    return bool(config.get(setting, True)) if setting else True


def queue_notification(config, title, content, stage="", event_type="task", url="", force=False):
    config = _resolved_notify_config(config)
    if not _notification_allowed(config, stage):
        return {"state": 1, "skipped": True}
    # 无变化成功消息可按设置忽略；其余成功消息进入队列，供日报汇总统计。
    if not force and stage == "success" and config.get("success_mode") == "errors_only":
        return {"state": 1, "skipped": True, "reason": "errors_only"}
    now = time.time()
    notice_id = "N%s-%s" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(now)), secrets.token_hex(2).upper())
    level = "critical" if stage == "error" else ("attention" if stage == "attention" else "normal")
    with NOTIFY_LOCK, _notify_db() as db:
        # 未及时送出的阶段消息不应在任务结束后成批补发：同一任务类型只保留
        # 最新进度；完成/失败到达时取消仍排队的开始与进度消息。
        if stage == "progress":
            db.execute("""UPDATE notices SET status='cancelled',updated_at=?
                WHERE event_type=? AND stage='progress' AND status IN ('pending','retrying')""",
                       (now, str(event_type or "task")))
        elif stage in ("success", "error"):
            db.execute("""UPDATE notices SET status='cancelled',updated_at=?
                WHERE event_type=? AND stage IN ('start','progress')
                  AND status IN ('pending','retrying')""",
                       (now, str(event_type or "task")))
        if stage in ("error", "attention"):
            duplicate = db.execute("SELECT id FROM notices WHERE title=? AND content=? AND created_at>=? LIMIT 1",
                                   (str(title)[:100], str(content)[:38000], now - 900)).fetchone()
            if duplicate:
                return {"state": 1, "skipped": True, "reason": "duplicate", "notice_id": duplicate["id"]}
        # digest 模式已移除：成功通知统一即时入队发送；如需免打扰请用 errors_only。
        db.execute("""INSERT INTO notices
            (id,created_at,updated_at,event_type,level,title,content,url,status,next_retry_at,stage)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (notice_id, now, now, event_type, level, str(title)[:100], str(content)[:38000],
             "", "pending", now, str(stage or "")))
        db.commit()
    NOTIFY_WAKE.set()
    return {"state": 1, "queued": True, "notice_id": notice_id}


def _is_retryable_notification_error(exc):
    if isinstance(exc, (URLError, TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, HTTPError):
        return exc.code == 429 or 500 <= exc.code <= 599
    text = str(exc).lower()
    return any(word in text for word in ("timeout", "tempor", "network", "connection", "429", "502", "503", "504"))


def _send_queued_notice(row, config):
    stage = str(row["stage"] or "") if "stage" in row.keys() else ""
    if stage not in ("start", "progress", "success", "error", "attention"):
        stage = ("error" if row["level"] == "critical" else
                 ("attention" if row["level"] == "attention" else "success"))
    result = send_task_notification(config, row["title"], row["content"], stage,
                                    url=row["url"], notice_id=row["id"])
    return result


def process_notification_queue(limit=10):
    now = time.time()
    config = _load_notify_config()
    if not config.get("enabled"):
        return 0
    with NOTIFY_LOCK, _notify_db() as db:
        rows = db.execute("SELECT * FROM notices WHERE status IN ('pending','retrying') AND next_retry_at<=? ORDER BY created_at LIMIT ?",
                          (now, int(limit))).fetchall()
    processed = 0
    for row in rows:
        processed += 1
        try:
            result = _send_queued_notice(row, config)
            with NOTIFY_LOCK, _notify_db() as db:
                db.execute("""UPDATE notices SET status='submitted',updated_at=?,provider=?,
                    send_record_id=?,message_content_id=?,last_error='',response_json=? WHERE id=?""",
                    (time.time(), result.get("provider", ""), str(result.get("send_record_id") or ""),
                     str(result.get("message_content_id") or ""), json.dumps(result, ensure_ascii=False)[:4000], row["id"]))
                db.commit()
        except Exception as exc:
            retry_count = int(row["retry_count"] or 0) + 1
            retryable = _is_retryable_notification_error(exc) and retry_count <= len(NOTIFY_RETRY_DELAYS)
            status = "retrying" if retryable else "failed"
            next_retry = time.time() + NOTIFY_RETRY_DELAYS[retry_count - 1] if retryable else 0
            with NOTIFY_LOCK, _notify_db() as db:
                db.execute("UPDATE notices SET status=?,updated_at=?,retry_count=?,next_retry_at=?,last_error=? WHERE id=?",
                           (status, time.time(), retry_count, next_retry, str(exc)[:500], row["id"]))
                db.commit()
    return processed


def notification_records(limit=100):
    with NOTIFY_LOCK, _notify_db() as db:
        rows = db.execute("SELECT * FROM notices ORDER BY created_at DESC LIMIT ?", (min(max(int(limit), 1), 200),)).fetchall()
    return [dict(row) for row in rows]


def notification_summary(days=1):
    since = time.time() - max(1, int(days)) * 86400
    with NOTIFY_LOCK, _notify_db() as db:
        rows = db.execute("SELECT event_type,level,status,COUNT(*) n FROM notices WHERE created_at>=? GROUP BY event_type,level,status", (since,)).fetchall()
    totals = {"total": 0, "failed": 0, "attention": 0, "submitted": 0}
    for row in rows:
        totals["total"] += row["n"]
        if row["status"] == "failed": totals["failed"] += row["n"]
        if row["level"] == "attention": totals["attention"] += row["n"]
        if row["status"] == "submitted": totals["submitted"] += row["n"]
    totals["groups"] = [dict(row) for row in rows]
    return totals


def record_task_run(result, mode="auto", duration_seconds=0):
    result = result if isinstance(result, dict) else {}
    subtitles = sum(len(x.get("subtitle_results") or []) for x in (result.get("results") or [])
                    if isinstance(x, dict))
    cleaned = sum(1 for x in (result.get("cleanup") or []) if isinstance(x, dict) and x.get("state"))
    values = (time.time(), str(mode)[:20], int(result.get("scanned") or 0),
              int(result.get("recognized") or 0), int(result.get("renamed") or 0),
              int(result.get("moved") or 0), int(result.get("subtitles") or subtitles),
              int(result.get("cleaned") or cleaned), int(result.get("success") or 0),
              int(result.get("failed") or 0), int(result.get("attention_count") or 0),
              float(duration_seconds or 0))
    with NOTIFY_LOCK, _notify_db() as db:
        db.execute("""INSERT INTO task_runs
            (created_at,mode,scanned,recognized,renamed,moved,subtitles,cleaned,success,failed,attention,duration_seconds)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        db.commit()


def task_run_summary(days=1):
    since = time.time() - max(1, int(days)) * 86400
    with NOTIFY_LOCK, _notify_db() as db:
        row = db.execute("""SELECT COUNT(*) runs, COALESCE(SUM(scanned),0) scanned,
            COALESCE(SUM(recognized),0) recognized, COALESCE(SUM(renamed),0) renamed,
            COALESCE(SUM(moved),0) moved, COALESCE(SUM(subtitles),0) subtitles,
            COALESCE(SUM(cleaned),0) cleaned, COALESCE(SUM(success),0) success,
            COALESCE(SUM(failed),0) failed, COALESCE(SUM(attention),0) attention,
            COALESCE(SUM(duration_seconds),0) duration_seconds
            FROM task_runs WHERE created_at>=?""", (since,)).fetchone()
    return dict(row)


def _meta_get(key):
    with NOTIFY_LOCK, _notify_db() as db:
        row = db.execute("SELECT value FROM notify_meta WHERE key=?", (str(key),)).fetchone()
    return row["value"] if row else ""


def _meta_set(key, value):
    with NOTIFY_LOCK, _notify_db() as db:
        db.execute("INSERT OR REPLACE INTO notify_meta(key,value) VALUES (?,?)", (str(key), str(value)))
        db.commit()


def _report_content(days, label):
    data = dict(task_run_summary(days))
    data["minutes"] = round(float(data.get("duration_seconds") or 0) / 60)
    data["label"] = label
    # 注意：不能把 %s 与 %(name)d 混在同一个格式串里，否则整段会被当作 dict 输出。
    return ("**%(label)s任务统计**\n\n- 执行任务：%(runs)d 次\n- 扫描视频：%(scanned)d 个\n"
            "- 识别结果：%(recognized)d 个\n- 成功处理：%(success)d 个\n- 重命名：%(renamed)d 个\n"
            "- 分类移动：%(moved)d 个\n- 整理字幕：%(subtitles)d 个\n- 清理空目录：%(cleaned)d 个\n"
            "- 失败：%(failed)d 个\n- 待人工确认：%(attention)d 个\n- 累计耗时：%(minutes)d 分钟\n\n"
            "完整记录可在系统的状态日志中查看。") % data


def queue_task_report(config, event_type="manual_report"):
    """仅在最近24小时内确实执行过任务时发送日报，避免空日报打扰。"""
    summary = task_run_summary(1)
    if int(summary.get("runs") or 0) <= 0:
        return {"state": 1, "skipped": True, "reason": "no_tasks",
                "message": "最近24小时没有任务记录，无需发送日报。"}
    return queue_notification(config, "每日整理报告",
                              _report_content(1, "最近24小时"),
                              "success", event_type, "", force=True)


def _notification_service_worker():
    """处理持久队列、报表和本机可检测的定时任务健康异常。"""
    last_daily = _meta_get("last_daily_report")
    last_health_key = ""
    last_ck_check = 0.0
    last_ck_valid = True
    while not SERVER_STOPPING.is_set() and not NOTIFY_STOP.is_set():
        try:
            process_notification_queue()
            config = _load_notify_config()
            now = time.time()
            # 由前端手机上报 UTC 偏移；后端即使运行在其他时区，日报日期和
            # 触发小时也始终跟随手机系统时间。偏移会在每次打开/保存设置时更新。
            try:
                client_offset = max(-840, min(840, int(config.get("client_utc_offset_minutes") or 0)))
            except (TypeError, ValueError):
                client_offset = 0
            local = time.gmtime(now + client_offset * 60)
            date_key = time.strftime("%Y-%m-%d", local)
            # 不能用 `or 20`：0 点（午夜）是合法设置，会被 or 吞掉。
            report_time = str(config.get("daily_report_time") or "")
            match = re.fullmatch(r"(\d{2}):(\d{2})", report_time)
            if match and int(match.group(1)) < 24 and int(match.group(2)) < 60:
                report_minute = int(match.group(1)) * 60 + int(match.group(2))
            else:
                hour = int(config.get("daily_report_hour") if config.get("daily_report_hour") is not None else 20)
                report_minute = max(0, min(23, hour)) * 60
            local_minute = local.tm_hour * 60 + local.tm_min
            if config.get("daily_report") and local_minute >= report_minute and last_daily != date_key:
                queued = queue_task_report(config, "daily_report")
                if queued.get("queued"):
                    last_daily = date_key
                    _meta_set("last_daily_report", date_key)
            if config.get("health_monitor"):
                with AUTO_LOCK:
                    enabled = AUTO_JOB.get("enabled")
                    running = AUTO_JOB.get("running")
                    next_run = AUTO_JOB.get("next_run")
                    started_at = AUTO_JOB.get("started_at")
                health_key = ""
                health_text = ""
                if enabled and not running and next_run and now > float(next_run) + 600:
                    health_key = "overdue-%s" % int(float(next_run) // 3600)
                    health_text = "定时任务已超过预计运行时间10分钟，请打开系统检查后端状态。"
                elif running and started_at and now > float(started_at) + 7200:
                    health_key = "stuck-%s" % int(float(started_at) // 3600)
                    health_text = "整理任务已连续运行超过2小时，可能卡住，请打开系统检查。"
                if health_key and health_key != last_health_key:
                    last_health_key = health_key
                    queue_notification(config, "智能托管健康异常", health_text,
                                       "error", "health", "")
                if enabled and now - last_ck_check > 6 * 3600:
                    last_ck_check = now
                    with AUTO_LOCK:
                        auto_ck = str((AUTO_JOB.get("config") or {}).get("cookie") or "")
                    if auto_ck:
                        valid = check_cookie(auto_ck).get("valid")
                        if not valid and last_ck_valid:
                            _record_diagnostic("error", "ck-expired", "智能托管使用的 CK 已失效")
                            queue_notification(config, "115 CK 已失效",
                                               "智能托管使用的 CK 已失效，定时整理会失败。请打开 115 工具箱重新扫码并更新托管 CK。",
                                               "error", "health", "")
                        last_ck_valid = bool(valid)
        except Exception as _e:
            _swallow("_notification_service_worker:2", _e)
        NOTIFY_WAKE.wait(15)
        NOTIFY_WAKE.clear()


def retry_notification(notice_id):
    # 只允许失败/重试中的通知重发，避免已成功的通知被重复推送。
    with NOTIFY_LOCK, _notify_db() as db:
        changed = db.execute("""UPDATE notices SET status='pending',next_retry_at=?,last_error='',updated_at=?
            WHERE id=? AND status IN ('failed','retrying')""",
            (time.time(), time.time(), str(notice_id))).rowcount
        db.commit()
    if changed:
        NOTIFY_WAKE.set()
    return bool(changed)


_TMDB_ID_RE = re.compile(r"[\[\{\(（【]?\s*\btmdb(?:id)?\s*[-_=:：. ]\s*(\d+)\s*[\]\}\)）】]?", re.I)


def _already_tmdb_named(name):
    """识别本工具及常见媒体整理器生成的 TMDB 标记。"""
    stem = os.path.splitext(os.path.basename(str(name or "")))[0]
    return bool(_TMDB_ID_RE.search(stem))


def _extract_tmdb_id(name):
    """从已规范命名中解析 TMDB ID；没有标记时返回 None。"""
    # 保留完整路径，使 Season 子目录中的文件也能继承任一父目录的 TMDB 标记。
    text = str(name or "")
    root, ext = os.path.splitext(text)
    # 目录名里的点（Mr. Robot (2015) [tmdbid-1]）不是扩展名：只有"像真实扩展名"
    # （1–5 位字母数字、无空格括号斜杠）才切掉，否则整串保留，避免丢失 ID。
    stem = root if re.fullmatch(r"\.[A-Za-z0-9]{1,5}", ext or "") else text
    match = _TMDB_ID_RE.search(stem)
    return match.group(1) if match else None


def _parse_folder_title_year(name):
    """从媒体库文件夹名解析 (标题, 年份)；无年份时年份为空串。"""
    text = re.sub(r"(?:[\[{]\s*tmdb(?:id)?[ ._-]+\d+\s*[\]}]|\btmdb(?:id)?[ ._-]+\d+\b)",
                  "", str(name or ""), flags=re.I)
    text = text.strip()
    match = re.match(r"^(.*?)\s*\(((?:19|20|21)\d{2})\)\s*$", text)
    if match:
        return match.group(1).strip(), match.group(2)
    return text, ""


def _matches_name_template(name, template):
    """把受限模板转换成整串正则，支持无 TMDB 标记的自定义格式跳过判断。"""
    stem = os.path.splitext(os.path.basename(str(name or "")))[0]
    values = {"title": r".+?", "original_title": r".+?", "year": r"(?:19|20|21)\d{2}",
              "tmdb_id": r"\d+", "season": r"\d+", "episode": r"\d+",
              "episode_title": r".+?", "original": r".+?"}
    variables = []

    def protect(match):
        key, width = match.group(1), int(match.group(2) or 0)
        if key not in values:
            return match.group(0)
        if width > 20:
            return match.group(0)
        token = "\ue000%d\ue001" % len(variables)
        # `:02` is a minimum display width (Python-style zero padding), never
        # an upper digit limit: E01, E158 and E10000 all match the same field.
        variables.append((token, r"\d{%d,}" % width
                          if width and key in ("season", "episode") else values[key]))
        return token

    protected = re.sub(r"\{([a-z_]+)(?::0?(\d+))?\}", protect, str(template or ""))
    brace_check = protected.replace("{{", "").replace("}}", "")
    if not variables or "{" in brace_check or "}" in brace_check:
        return False
    protected = protected.replace("{{", "{").replace("}}", "}")
    pattern = re.escape(protected)
    for token, variable_pattern in variables:
        pattern = pattern.replace(re.escape(token), variable_pattern)
    return bool(re.fullmatch(pattern, stem, re.I))


def _has_allowed_source(headers):
    """API 专用：必须带有 Origin 或 Referer，且匹配本服务地址，否则拒绝。
    （不再放行两头都缺失的 API 请求；静态文件导航不走此校验）"""
    origin = headers.get("Origin")
    if origin:
        return origin in ALLOWED_ORIGINS
    referer = headers.get("Referer")
    if referer:
        return any(referer.startswith(o + "/") or referer == o for o in ALLOWED_ORIGINS)
    return False


# ---- 全局限速：所有发往 115 的请求最小间隔，防止触发官方风控 ----
MIN_INTERVAL = 1.2          # 秒；批量检测时每条 CK 最多会发 2 个上游请求
_last_req = [0.0]
_rate_lock = threading.Lock()
# 诊断统计：发往 115 的请求数、因限速累计等待秒数（用于定位“重试为什么慢”）。
_REQ_STATS = {"count": 0, "wait": 0.0}


def _throttle():
    """保证任意两个发往 115 的请求之间至少间隔 MIN_INTERVAL 秒"""
    with _rate_lock:
        if SERVER_STOPPING.is_set():
            raise RuntimeError("backend stopping")
        wait = MIN_INTERVAL - (time.monotonic() - _last_req[0])
        if wait > 0:
            _REQ_STATS["wait"] += wait
            if SERVER_STOPPING.wait(wait):
                raise RuntimeError("backend stopping")
        _last_req[0] = time.monotonic()
        _REQ_STATS["count"] += 1


# 连接/TLS 握手单独用短超时（默认 8 秒）：握手卡死时快速失败并重试，
# 不必等满整个读取超时；连上之后仍按调用方给的 timeout 读取响应。
CONNECT_TIMEOUT = 8


class _SplitTimeoutHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        if getattr(self, "_tunnel_host", None):
            return super().connect()  # 经代理隧道时沿用标准流程
        read_timeout = self.timeout
        connect_timeout = CONNECT_TIMEOUT
        if isinstance(read_timeout, (int, float)) and read_timeout:
            connect_timeout = min(CONNECT_TIMEOUT, read_timeout)
        sock = socket.create_connection((self.host, self.port), connect_timeout,
                                        self.source_address)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise
        self.sock.settimeout(read_timeout)


class _SplitTimeoutHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_SplitTimeoutHTTPSConnection, req, context=self._context)


class _SafeRedirectHandler(HTTPRedirectHandler):
    """禁止 HTTPS 降级，跨源时剥离会话凭据。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        source, target = urlparse(req.full_url), urlparse(newurl)
        if (source.scheme == "https" and target.scheme != "https") or target.username is not None:
            return None
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and (source.scheme, source.hostname, source.port) != (
                target.scheme, target.hostname, target.port):
            for name in ("Cookie", "Authorization"):
                new_req.remove_header(name)
        return new_req


_OPEN_115 = build_opener(_SplitTimeoutHTTPSHandler(), _SafeRedirectHandler()).open


class _NoExternalRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPEN_EXTERNAL = build_opener(_NoExternalRedirect()).open


def _external_https(value):
    parsed = urlparse(str(value or "").strip())
    return parsed.scheme == "https" and bool(parsed.hostname) and not (
        parsed.username is not None or parsed.password is not None)


def fetch(url, data=None, timeout=15, cookie=None, extra_headers=None, throttle=True, opener=None):
    """统一的上游请求：data 非空即为 POST；cookie / extra_headers 两种用法都支持。
    throttle=False 用于非 115 的目标（如媒体库刷新），不参与 115 的全局限速。"""
    if throttle:
        _throttle()
    headers = dict(UA)
    if cookie:
        headers["Cookie"] = cookie
    if extra_headers:
        headers.update(extra_headers)
    req = Request(url, data=data, headers=headers)
    if SERVER_STOPPING.is_set():
        raise RuntimeError("backend stopping")
    with (opener or _OPEN_115)(req, timeout=timeout) as r:
        if SERVER_STOPPING.is_set():
            raise RuntimeError("backend stopping")
        return r.read(), r.headers.get("Content-Type", "application/octet-stream")


# ==================== TMDB 媒体识别与命名 ====================

EPISODE_LOOKAHEAD = 5  # 资源站抢先 TMDB 的集数上限：集号 ≤ 已知最大集号 + 5 时用通用集名放行
AIRING_CACHE_TTL = 2 * 3600  # 连载中的剧/季：缓存 2 小时（原 6 小时），TMDB 新增集数后更快识别


def _tmdb_cache_ttl(path, data):
    """搜索 7 天；已完结的剧/季 30 天；连载中（含近 3 天刚播、未来待播、缺播出日期）缩短为 2 小时。"""
    path = str(path or "")
    if path.startswith("search/"):
        return 7 * 86400
    try:
        if re.fullmatch(r"tv/\d+/season/\d+", path):
            episodes = data.get("episodes") or []
            cutoff = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 3 * 86400))
            if not episodes or any(not e.get("air_date") or str(e["air_date"]) >= cutoff
                                   for e in episodes):
                return AIRING_CACHE_TTL
        elif re.fullmatch(r"tv/\d+", path):
            if str(data.get("status") or "") not in ("Ended", "Canceled"):
                return AIRING_CACHE_TTL
    except Exception:
        return AIRING_CACHE_TTL
    return 30 * 86400


def _tmdb_get(path, token, params=None, timeout=20, refresh=False):
    """调用 TMDB v3 API；兼容 v3 API Key 与 API Read Access Token。"""
    token = str(token or "").strip()
    if not token:
        raise ValueError("缺少 TMDB API Key / Read Access Token")
    query = dict(params or {})
    cache_key = _cache_hash("tmdb-v1", path, _stable_json(query))
    use_cache = TMDB_API_URL.rstrip("/") == "https://api.themoviedb.org/3"
    if use_cache and not refresh:
        with ORGANIZER_LOCK, _organizer_db() as db:
            row = db.execute("SELECT payload,expires_at FROM tmdb_cache WHERE cache_key=?", (cache_key,)).fetchone()
        if row and float(row["expires_at"]) > time.time():
            try:
                cached = json.loads(row["payload"])
                if isinstance(cached, dict):
                    return cached
            except (TypeError, ValueError):
                pass
    headers = {"Accept": "application/json", "User-Agent": "115-TMDB-Renamer/1.0"}
    # v4 Read Access Token 通常是长 JWT；v3 key 是 32 位十六进制字符串。
    if token.startswith("eyJ") or len(token) > 80:
        headers["Authorization"] = "Bearer " + token
    else:
        query["api_key"] = token
    url = TMDB_API_URL.rstrip("/") + "/" + path.lstrip("/")
    if query:
        url += "?" + urlencode(query)
    req = Request(url, headers=headers)
    data = None
    last_error = None
    # 瞬时故障（读超时、连接中断、429、5xx）最多重试 2 次并退避；
    # 401/404 这类确定性错误立即返回，不浪费时间。
    for attempt in range(3):
        try:
            with urlopen(req, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8", "replace"))
            break
        except HTTPError as exc:
            if exc.code == 401:
                raise ValueError("TMDB 凭据无效或未获授权")
            if exc.code == 404:
                raise ValueError("TMDB 页面或 ID 不存在")
            if exc.code == 429 or 500 <= exc.code <= 599:
                last_error = ValueError("TMDB 请求过于频繁，请稍后重试" if exc.code == 429
                                        else "TMDB 服务返回 HTTP %d" % exc.code)
                try:
                    wait = float(exc.headers.get("Retry-After") or 0)
                except (TypeError, ValueError):
                    wait = 0
                delay = min(max(wait, (1.0, 2.5)[min(attempt, 1)]), 8.0)
            else:
                raise ValueError("TMDB 服务返回 HTTP %d" % exc.code)
        except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
            last_error = ValueError("无法连接 TMDB，请检查网络")
            delay = (1.0, 2.5)[min(attempt, 1)]
        except (ValueError, json.JSONDecodeError):
            raise ValueError("TMDB 返回格式异常")
        if attempt >= 2 or SERVER_STOPPING.wait(delay):
            raise last_error
    if data is None:
        raise last_error or ValueError("无法连接 TMDB，请检查网络")
    if not isinstance(data, dict):
        raise ValueError("TMDB 返回格式异常")
    if use_cache:
        ttl = _tmdb_cache_ttl(path, data)
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("INSERT OR REPLACE INTO tmdb_cache(cache_key,payload,expires_at,updated_at) VALUES (?,?,?,?)",
                       (cache_key, _stable_json(data), time.time() + ttl, time.time()))
            db.commit()
    return data


def _safe_media_name(name):
    """生成 115/Windows/macOS 都较安全的单段文件名。"""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', " ", str(name or ""))
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:240].rstrip(" .")


def _render_name_template(template, values):
    """渲染受限命名模板；不使用 str.format，避免属性访问或任意格式表达式。"""
    template = str(template or "").strip()
    if not template or len(template) > 240:
        raise ValueError("命名模板不能为空且不能超过 240 个字符")
    allowed = {"title", "original_title", "year", "tmdb_id", "season", "episode",
               "episode_title", "original"}
    used = [False]
    variables = []

    def protect(match):
        key, width = match.group(1), match.group(2)
        if key not in allowed:
            raise ValueError("不支持的模板变量：{%s}" % key)
        used[0] = True
        value = values.get(key, "")
        if width:
            if key not in ("season", "episode"):
                raise ValueError("只有 season 和 episode 支持补零格式")
            try:
                width = int(width)
                if not 1 <= width <= 20:
                    raise ValueError("补零位数必须在 1 到 20 之间")
                value = str(int(value)).zfill(width)
            except (TypeError, ValueError):
                value = ""
        token = "\ue000%d\ue001" % len(variables)
        variables.append((token, str(value or "")))
        return token

    rendered = re.sub(r"\{([a-z_]+)(?::0?(\d+))?\}", protect, template)
    brace_check = rendered.replace("{{", "").replace("}}", "")
    if "{" in brace_check or "}" in brace_check:
        raise ValueError("命名模板含有无效的大括号或变量")
    rendered = rendered.replace("{{", "{").replace("}}", "}")
    for token, value in variables:
        rendered = rendered.replace(token, value)
    if not used[0]:
        raise ValueError("命名模板至少需要一个变量")
    rendered = re.sub(r"\s+", " ", rendered).strip()
    rendered = re.sub(r"(?:\s+-){2,}", " -", rendered)
    return _safe_media_name(rendered)




def _norm_title(text):
    text = str(text or "").casefold()
    text = re.sub(r"[^\w\u3400-\u9fff]+", "", text, flags=re.UNICODE)
    return text


def _norm_title_loose(text):
    """更宽松的标题归一化：去括号内容、冠词、季数后缀、空格与标点。"""
    t = str(text or "").casefold()
    t = re.sub(r"[\(\[（【{].*?[\)\]）】}]", " ", t)
    t = re.sub(r"\b\d+(?:st|nd|rd|th)\s+season\b|\bseason\s*\d+\b|\bs\d{1,2}\b|"
               r"第\s*[0-9一二三四五六七八九十]+\s*[季期部]|\bpart\s*\d+\b", " ", t)
    t = re.sub(r"^\s*(?:the|a|an)\s+", "", t)
    return _norm_title(t)


def _title_sim(a, b):
    """综合相似度：整串比对 + 包含关系 + 字符二元组 Dice，取最高。0~1。"""
    na, nb = _norm_title_loose(a), _norm_title_loose(b)
    if not na or not nb:
        na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return 0.0
    best = max(difflib.SequenceMatcher(None, na, nb).ratio(),
               difflib.SequenceMatcher(None, _norm_title(a), _norm_title(b)).ratio())
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    min_len = 2 if re.search(r"[\u3400-\u9fff]", short) else 4
    if len(short) >= min_len and short in long_:
        best = max(best, min(0.95, 0.75 + 0.2 * len(short) / len(long_)))
    if len(na) >= 3 and len(nb) >= 3:
        ga = {na[i:i + 2] for i in range(len(na) - 1)}
        gb = {nb[i:i + 2] for i in range(len(nb) - 1)}
        if ga and gb:
            best = max(best, 0.95 * 2 * len(ga & gb) / (len(ga) + len(gb)))
    return best


def _title_score(query, result, media_type, year_hint=""):
    name_keys = ("title", "original_title") if media_type == "movie" else ("name", "original_name")
    ratios = [_title_sim(query, result.get(k)) for k in name_keys if result.get(k)]
    ratios.extend(_title_sim(query, alias) for alias in (result.get("_aliases") or []) if alias)
    score = max(ratios or [0.0])
    date_key = "release_date" if media_type == "movie" else "first_air_date"
    result_year = str(result.get(date_key) or "")[:4]
    if year_hint and result_year:
        if year_hint == result_year:
            score += 0.22
        elif (media_type != "movie" and year_hint.isdigit() and result_year.isdigit()
              and abs(int(year_hint) - int(result_year)) <= 1):
            score += 0.08  # 剧集首播年与文件年份常差一年
        else:
            score -= 0.08
    popularity = float(result.get("popularity") or 0)
    score += min(popularity / 10000.0, 0.04)
    return score


TMDB_FALLBACK_LANGUAGES = ("en-US", "zh-CN", "zh-TW", "ja-JP", "ko-KR", "es-ES")


def _tmdb_search_multilingual(query, media_type, token, language, year_hint="", prefer_ja=False):
    """首选语言结果不足时有限回退，避免单个文件长时间占住扫描请求。"""
    languages = []
    if not prefer_ja and re.search(r"[\u3040-\u30ff]", str(query or "")):
        prefer_ja = True  # 查询词含假名
    order = ((language, "ja-JP", "en-US") if prefer_ja else (language,)) + TMDB_FALLBACK_LANGUAGES
    for value in order:
        if value and value not in languages:
            languages.append(value)
    # 六种语言串行查询会把一次识别拖到数分钟；保留首选语言和两个常用回退。
    languages = languages[:3]
    combined = {}
    for index, lang in enumerate(languages):
        params = {"query": query, "language": lang, "include_adult": "false"}
        if year_hint:
            params["year" if media_type == "movie" else "first_air_date_year"] = year_hint
        try:
            data = _tmdb_get("search/" + media_type, token, params, timeout=8)
        except Exception:
            # 首选语言失败就如实抛出（否则会静默得到"没找到"）；
            # 回退语言只是补充，失败时跳过它，不连累已拿到的结果。
            if index == 0 or not combined:
                raise
            continue
        page = data.get("results") if isinstance(data.get("results"), list) else []
        for entry in page[:10]:
            tmdb_id = entry.get("id")
            if not tmdb_id:
                continue
            title_key = "title" if media_type == "movie" else "name"
            original_key = "original_title" if media_type == "movie" else "original_name"
            localized = entry.get(title_key) or ""
            original = entry.get(original_key) or ""
            if tmdb_id not in combined:
                combined[tmdb_id] = dict(entry)
                combined[tmdb_id]["_aliases"] = []
                combined[tmdb_id]["_alias_languages"] = {}
            target = combined[tmdb_id]
            for alias in (localized, original):
                if alias and alias not in target["_aliases"]:
                    target["_aliases"].append(alias)
                    target["_alias_languages"][alias] = lang if alias == localized else "original"
            # 始终优先使用用户所选语言的标题作为最终命名标题。
            if index == 0:
                target.update(entry)
                target["_aliases"] = list(dict.fromkeys(target.get("_aliases") or []))
                target["_alias_languages"] = dict(target.get("_alias_languages") or {})
        # 首选语言已经精确命中时无需继续请求其它语言。
        if index == 0 and page:
            best = max((_title_score(query, x, media_type, year_hint) for x in combined.values()), default=0)
            if best >= 0.92:
                break
    results = sorted(combined.values(), key=lambda item: _title_score(
        query, item, media_type, year_hint), reverse=True)
    # 最优分不够高时，并发查询前 3 名的官方别名（线程池，避免串行拖慢）。
    current_best = _title_score(query, results[0], media_type, year_hint) if results else 0
    if results and current_best < 0.92:
        def _fetch_alias(entry):
            try:
                data = _tmdb_get("%s/%s/alternative_titles" % (media_type, entry.get("id")),
                                 token, {}, timeout=8)
                return entry, (data.get("titles") if media_type == "movie" else data.get("results"))
            except Exception:
                return entry, None
        with ThreadPoolExecutor(max_workers=3) as pool:
            for entry, rows in pool.map(_fetch_alias, results[:3]):
                for row in (rows or []):
                    alias = str((row or {}).get("title") or "").strip()
                    if alias and alias not in entry["_aliases"]:
                        entry["_aliases"].append(alias)
                        entry["_alias_languages"][alias] = str(
                            (row or {}).get("iso_3166_1") or "alias")
        results.sort(key=lambda item: _title_score(query, item, media_type, year_hint), reverse=True)
    for entry in results:
        q = _norm_title(query)
        ranked = sorted((entry.get("_aliases") or []), key=lambda alias:
                        _title_sim(query, alias), reverse=True)
        entry["_matched_alias"] = ranked[0] if ranked else ""
        entry["_matched_language"] = (entry.get("_alias_languages") or {}).get(
            entry["_matched_alias"], "")
    return results


def _parse_tmdb_target(value, forced_type="auto"):
    """返回 (类型, id, 搜索词)。支持 TMDB URL、纯数字 ID 或标题。"""
    value = str(value or "").strip()
    if not value:
        return None, None, ""
    match = re.search(r"(?:themoviedb\.org)/(movie|tv)/(\d+)", value, re.I)
    if match:
        return match.group(1).lower(), match.group(2), ""
    if re.fullmatch(r"\d{1,10}", value):
        return (forced_type if forced_type in ("movie", "tv") else None), value, ""
    return None, None, value


# 边界规则：Python 的 \b 把下划线、中文都当作"单词字符"，所以 S01E05_1080p、S01E05中文
# 都匹配不上。这里改成"前面不是字母数字、后面不是数字"的显式边界。
# 季集编号后面允许直接跟字母/中文/下划线（S01E05WEB-DL、S01E05中文字幕）。
_RE_EPISODES = (
    re.compile(r"(?i)(?<![A-Za-z0-9])S(\d{1,2})[ ._-]*E(\d{1,3})(?!\d)"),
    # NxM：两侧都不能是数字；排除 1920x1080 这类分辨率（季/集上限 2 位/3 位）
    re.compile(r"(?i)(?<![A-Za-z0-9])(\d{1,2})x(\d{1,3})(?![0-9])"),
    re.compile(r"(?i)(?<![A-Za-z0-9])Season[ ._-]*(\d{1,2})[ ._-]*(?:Episode|Ep|E)[ ._-]*(\d{1,3})(?!\d)"),
    re.compile(r"第\s*(\d+)\s*季.*?第\s*(\d+)\s*集"),
)

# 常见分辨率：NxM 命中它们时一律不当作季集
_RESOLUTION_PAIRS = {(1920, 1080), (1280, 720), (3840, 2160), (4096, 2160), (2560, 1440),
                     (1440, 1080), (1024, 576), (854, 480), (720, 480), (720, 576), (640, 480),
                     (7680, 4320), (1600, 900), (1366, 768), (1920, 800), (1920, 1040)}


def _is_resolution_match(match):
    try:
        return (int(match.group(1)), int(match.group(2))) in _RESOLUTION_PAIRS
    except (TypeError, ValueError):
        return False


# 路径里的季目录：只认"整段就是季标记"，不认 Friends 2、Ocean's 11 这类片名结尾的数字
_RE_PATH_SEASON = re.compile(
    r"(?i)(?:^|[/\\])\s*(?:Season[ ._-]*|S|第)\s*0*(\d{1,2})\s*(?:季)?\s*(?=$|[/\\])")


def parse_media_filename(filename, path="", default_season=1, allow_sequence=False):
    """从发布名提取检索词、年份、季集；只使用文件名，不读取视频内容。"""
    filename = os.path.basename(str(filename or ""))
    stem, ext = os.path.splitext(filename)
    episode_match = None
    for pattern in _RE_EPISODES:
        for candidate_match in pattern.finditer(stem):
            if _is_resolution_match(candidate_match):
                continue
            episode_match = candidate_match
            break
        if episode_match:
            break
    season = episode = None
    episode_marker = bool(episode_match)
    if episode_match:
        season, episode = int(episode_match.group(1)), int(episode_match.group(2))
    else:
        eonly = re.search(r"(?i)(?:^|[ ._\-\[])E(?:P)?[ ._\-]*(\d+)(?:\D|$)", stem)
        if eonly:
            episode = int(eonly.group(1))
            episode_marker = True
        elif allow_sequence:
            # 只接受独立的尾部整数。AAC 2.0、DDP 5.1 等小数声道，以及
            # H264/H265、1080p/2160p 都不能被当成集数。
            bare = re.search(r"(?<![\d.])(\d{1,4})(?![\d.])(?:\s*)$", stem)
            if bare:
                candidate = int(bare.group(1))
                if candidate > 0 and not re.search(
                        r"(?i)(?:aac|ddp?|ac3|eac3|dts|truehd|atmos|h\.?26[45]|x26[45]|"
                        r"1080p|2160p|720p|480p)\s*[._ -]*%s$" % re.escape(bare.group(1)), stem):
                    episode = candidate
        if episode is not None:
            pseason = None
            for pseason in _RE_PATH_SEASON.finditer(str(path or "")):
                pass  # 取最靠近文件的那一级季目录
            season = int(pseason.group(1)) if pseason else int(default_season or 1)
    year_match = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", stem)
    year = year_match.group(1) if year_match else ""
    query = stem
    if episode_match:
        query = query[:episode_match.start()]
    query = re.sub(r"[\[\(\{].*?[\]\)\}]", " ", query)
    query = re.sub(r"(?i)\b(?:19|20)\d{2}\b", " ", query)
    query = re.sub(
        r"(?i)\b(?:2160p|1080p|1080i|720p|480p|4k|uhd|bluray|blu-ray|web[- .]?dl|webrip|"
        r"hdtv|dvdrip|remux|x26[45]|h\.?26[45]|hevc|avc|aac|dts|ddp?\d(?:\.\d)?|hdr10?|dv)\b.*$",
        " ", query)
    query = re.sub(r"[._+\-]+", " ", query)
    query = re.sub(r"\s+", " ", query).strip()
    return {"name": filename, "stem": stem, "ext": ext, "query": query,
            "year": year, "season": season, "episode": episode,
            "episode_marker": episode_marker}


def _unmarked_episode_hint(parsed, path="", default_season=1, sibling_episode_context=False):
    """返回疑似但未明确标注的季集线索；仅供人工确认，不作为自动整理依据。"""
    if parsed.get("episode_marker"):
        return None
    path_text = str(path or "")
    season_match = re.search(
        r"(?i)(?:^|[/\\ ._-])(?:season|s|第)\s*0*(\d{1,2})(?:\s*季)?(?:$|[/\\ ._-])",
        path_text)
    season = int(season_match.group(1)) if season_match else parsed.get("season")
    stem = str(parsed.get("stem") or "")
    tail = re.search(r"(?:^|\D)(\d{1,3})$", stem)
    candidate_episode = None
    if not tail:
        # 动漫常见的绝对集数写法："[字幕组] 片名 - 25 [1080p]"、"片名 第25话/集"、"片名 25v2"。
        # 只作为线索转人工确认；剔除 1080/720 这类分辨率与四位年份。
        absolute = (re.search(r"(?:^|\s)-\s*(\d{1,3})(?:v\d)?(?=\s|\[|\(|$)", stem) or
                    re.search(r"第\s*0*(\d{1,3})\s*[话話集]", stem))
        if absolute and int(absolute.group(1)) > 0:
            candidate_episode = int(absolute.group(1))
            try:
                fallback_season = min(max(int(default_season or 1), 0), 99)
            except (TypeError, ValueError):
                fallback_season = 1
            return {"season": fallback_season, "episode": candidate_episode,
                    "reason": "文件名里的 %d 疑似动漫绝对集数（第二季之后可能与 TMDB 的季内集数不一致）" % candidate_episode}
    if tail:
        candidate = int(tail.group(1))
        # 四位年份不作为集数候选；超出合理范围的数字也不猜测。
        if candidate > 0:
            candidate_episode = candidate
    if season is not None:
        return {"season": season, "episode": candidate_episode,
                "reason": ("路径中包含第 %d 季，但文件名没有明确集数" % season)}
    if sibling_episode_context:
        try:
            fallback_season = min(max(int(default_season or 1), 0), 99)
        except (TypeError, ValueError):
            fallback_season = 1
        return {"season": fallback_season, "episode": candidate_episode,
                "reason": "同目录有明确季集编号的剧集文件，但当前文件缺少明确集数"}
    if candidate_episode is not None:
        try:
            fallback_season = min(max(int(default_season or 1), 0), 99)
        except (TypeError, ValueError):
            fallback_season = 1
        return {"season": fallback_season, "episode": candidate_episode,
                "reason": ("文件名末尾数字 %d 可能是集数，也可能属于片名" % candidate_episode)}
    return None


def _series_title_hint(path=""):
    """从来源路径给纠错弹窗提供剧名搜索提示，不直接用于自动匹配。"""
    parts = [part.strip() for part in re.split(r"[/\\]+", str(path or "")) if part.strip()]
    if parts and re.fullmatch(
            r"(?i)(?:season|s)\s*0*\d{1,2}|第\s*0*\d{1,2}\s*季", parts[-1]):
        parts.pop()
    if not parts:
        return ""
    candidate = _TMDB_ID_RE.sub("", parts[-1]).strip()
    if re.fullmatch(r"(?i)(?:待整理|未整理|影视|视频|电视剧|剧集|tv|series|anime)", candidate):
        return ""
    return candidate[:100]


def _verify_title_against_tmdb(query, detail, kind, token):
    """文件名标题 vs 指定 TMDB 条目：先比主标题/原名，不足再比别名与各语言译名。
    返回 (最高相似度, 命中的名称)。"""
    kind = "movie" if kind == "movie" else "tv"
    best, via = 0.0, ""
    for key in ("title", "name", "original_title", "original_name"):
        value = detail.get(key)
        if value:
            r = _title_sim(query, value)
            if r > best:
                best, via = r, str(value)
    if best >= 0.6:
        return best, via
    names = []
    try:
        alt = _tmdb_get("%s/%s/alternative_titles" % (kind, detail.get("id")), token, {}, timeout=8)
        rows = alt.get("titles") if kind == "movie" else alt.get("results")
        names += [str((r or {}).get("title") or "") for r in (rows or [])]
    except Exception as _e:
        _swallow("_verify_title_against_tmdb:4", _e)
    try:
        tr = _tmdb_get("%s/%s/translations" % (kind, detail.get("id")), token, {}, timeout=8)
        for t in (tr.get("translations") or []):
            d = (t or {}).get("data") or {}
            names += [str(d.get("name") or ""), str(d.get("title") or "")]
    except Exception as _e:
        _swallow("_verify_title_against_tmdb:5", _e)
    for name in names:
        if name:
            r = _title_sim(query, name)
            if r > best:
                best, via = r, name
    return best, via


def _tmdb_pick(query, media_type, token, language, year_hint="", cache=None, prefer_ja=False):
    cache = cache if cache is not None else {}
    key = (media_type, query.casefold(), year_hint, language, bool(prefer_ja))
    if key not in cache:
        results = _tmdb_search_multilingual(query, media_type, token, language, year_hint, prefer_ja)
        cache[key] = results
    results = cache[key]
    if not results:
        return None, [], 0.0
    top = results[0]
    candidates = []
    for item in results[:3]:
        date_key = "release_date" if media_type == "movie" else "first_air_date"
        title_key = "title" if media_type == "movie" else "name"
        candidates.append({"id": item.get("id"), "title": item.get(title_key) or "",
                           "year": str(item.get(date_key) or "")[:4],
                           "poster": item.get("poster_path") or "",
                           "original_title": item.get("original_title" if media_type == "movie" else "original_name") or "",
                           "score": round(_title_score(query, item, media_type, year_hint), 3),
                           "matched_alias": item.get("_matched_alias") or "",
                           "matched_language": item.get("_matched_language") or "",
                           "aliases": (item.get("_aliases") or [])[:8]})
    return top, candidates, _title_score(query, top, media_type, year_hint)


def _rule_pattern_matches(pattern, text):
    """关键词（| 分隔，大小写不敏感）或 /正则/ 匹配文件名（不含扩展名）。"""
    pattern = str(pattern or "").strip()
    if not pattern:
        return False
    if len(pattern) >= 2 and pattern.startswith("/") and pattern.endswith("/"):
        try:
            return bool(re.search(pattern[1:-1], text, re.I))
        except re.error:
            return False
    for keyword in pattern.split("|"):
        keyword = keyword.strip()
        if keyword and keyword.casefold() in text.casefold():
            return True
    return False


def _match_rule_dir(rules, name):
    """按规则顺序匹配文件名，命中第一条启用规则即返回其目标目录。"""
    if not isinstance(rules, list):
        return None
    stem = os.path.splitext(os.path.basename(str(name or "")))[0]
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("enabled") is False:
            continue
        target = rule.get("dir") or {}
        cid = str(target.get("cid") or "")
        if not re.fullmatch(r"\d{1,20}", cid):
            continue
        matched = False
        keywords = rule.get("keywords")
        # v28 起规则优先使用关键词数组（任一命中即匹配）；兼容 v27 的 pattern 字符串。
        if isinstance(keywords, list) and any(str(k or "").strip() for k in keywords):
            for keyword in keywords:
                keyword = str(keyword or "").strip()
                if keyword and keyword.casefold() in stem.casefold():
                    matched = True
                    break
        else:
            matched = _rule_pattern_matches(rule.get("pattern"), stem)
        if matched:
            return {"cid": cid, "path": str(target.get("path") or ""),
                    "name": str(rule.get("name") or rule.get("pattern") or
                                "|".join(str(k) for k in (keywords or [])))}
    return None


# TMDB 里"动画"类型的 genre id，以及"anime"关键词 id(210024)。
TMDB_GENRE_ANIMATION = 16
TMDB_KEYWORD_ANIME_ID = 210024
EAST_ASIA_LANGS = {"ja", "zh", "cn", "ko", "yue"}
EAST_ASIA_COUNTRIES = {"JP", "CN", "KR", "TW", "HK", "MO"}


def _tmdb_genre_ids(detail):
    ids = detail.get("genre_ids")
    if ids is None:
        ids = [g.get("id") for g in detail.get("genres") or [] if isinstance(g, dict)]
    return ids or []


def _tmdb_keywords(kind, tmdb_id, token, cache=None):
    """TMDB 关键词名称集合(小写)与 id 集合。失败返回空集合，不影响识别。结果进 TMDB 持久缓存。"""
    key = "kw:%s:%s" % (kind, tmdb_id)
    if cache is not None and key in cache:
        return cache[key]
    names, ids = set(), set()
    try:
        data = _tmdb_get("%s/%s/keywords" % ("movie" if kind == "movie" else "tv", tmdb_id), token, {})
        rows = data.get("keywords") if kind == "movie" else data.get("results")
        for row in rows or []:
            if isinstance(row, dict):
                names.add(str(row.get("name") or "").strip().lower())
                if row.get("id") is not None:
                    ids.add(int(row["id"]))
    except Exception as _e:
        _swallow("_tmdb_keywords:6", _e)
    out = (names, ids)
    if cache is not None:
        cache[key] = out
    return out


def _anime_verdict(detail, keywords=None):
    """按 TMDB 自带的标签判断是不是"动漫"。返回 (是否动漫, 依据)。
    前提:有"动画"类型(16)。在此之上任一成立即算动漫:
      1. TMDB 关键词里有 anime(不分国家，欧美作品被标了 anime 也算);
      2. 原语言或产地属于东亚(日/中/韩/台/港)——国漫、韩国动画一样算;
      3. 原名含日文假名。
    动画类型但产地、语言都在东亚之外、又没有 anime 关键词(《辛普森一家》之类)→ 保持电视剧。
    语言/产地信息都缺失且没传关键词时无法判断 → 沿用旧行为算动漫，依据里注明。
    keywords 为 None 表示尚未查询，此时若需要关键词才能定论，返回 (None, 原因) 让调用方去查。"""
    if not isinstance(detail, dict):
        return False, "无详情"
    if TMDB_GENRE_ANIMATION not in _tmdb_genre_ids(detail):
        return False, "无动画类型"
    if keywords is not None:
        names, ids = keywords
        if "anime" in names or TMDB_KEYWORD_ANIME_ID in ids:
            return True, "TMDB 关键词含 anime"
    lang = str(detail.get("original_language") or "").lower()
    countries = [str(c).upper() for c in (detail.get("origin_country") or [])]
    if not countries:
        countries = [str(c.get("iso_3166_1") or "").upper()
                     for c in detail.get("production_countries") or [] if isinstance(c, dict)]
    original_name = str(detail.get("original_name") or detail.get("original_title") or "")
    if re.search(r"[\u3040-\u30ff]", original_name):
        return True, "原名含日文假名"
    if lang in EAST_ASIA_LANGS:
        return True, "动画类型 + 东亚语言(%s)" % lang
    if EAST_ASIA_COUNTRIES & set(countries):
        return True, "动画类型 + 东亚产地(%s)" % ",".join(sorted(EAST_ASIA_COUNTRIES & set(countries)))
    if lang or countries:
        if keywords is None:
            return None, "非东亚动画，需查 TMDB 关键词确认是否标注 anime"
        return False, "动画类型但语言=%s 产地=%s，且无 anime 关键词" % (lang or "?", ",".join(countries) or "?")
    return True, "依据不足(无语言/产地)，按动画类型判定"


def _is_jp_anime(selected, token, language, cache, kind="tv"):
    """条目是否归入动漫(沿用旧函数名)。失败时保持原类型。"""
    tmdb_id = (selected or {}).get("id")
    if not tmdb_id:
        return False
    key = str(tmdb_id)
    try:
        if key not in cache:
            cache[key] = _tmdb_get("tv/%s" % tmdb_id, token, {"language": language})
        verdict, reason = _anime_verdict(cache[key])
        if verdict is None:
            verdict, reason = _anime_verdict(cache[key], _tmdb_keywords(kind, tmdb_id, token, cache))
            if not verdict:
                _record_diagnostic("info", "anime_check", "动画类型但非东亚且无 anime 标签，保持电视剧",
                                   {"tmdb_id": key, "reason": reason})
        return bool(verdict)
    except Exception:
        return False


def _tag_hint(detail, media_type, parsed_has_episode):
    """用 TMDB 标签给出“只提示、不拦截”的辅助说明，返回字符串(可为空)。
    标签只是辅助：它不改变归类，也不会让条目变成 warning（那会阻止勾选）。"""
    if not isinstance(detail, dict):
        return ""
    genres = set(_tmdb_genre_ids(detail))
    notes = []
    if media_type == "movie":
        if TMDB_GENRE_ANIMATION in genres:
            # 不再发请求查关键词，只看详情里已有的语言/产地；剧场版按电影归类是预期行为，仅作说明。
            verdict, _ = _anime_verdict(detail, (set(), set()))
            if verdict:
                notes.append("TMDB 标注为动画电影(东亚动画)；动漫库只收剧集，已按电影归类")
        # 纪录片(99) / 真人秀(10764) / 脱口秀(10767) 等不会是普通电影，但文件名带季集时值得看一眼
        if parsed_has_episode and genres & {99}:
            notes.append("TMDB 标注为纪录片，但文件名带季集编号，请确认类型")
    else:
        if genres & {10764, 10767, 10763}:
            labels = [TMDB_GENRE_NAMES[i] for i in (10764, 10767, 10763) if i in genres]
            notes.append("TMDB 标注为" + "/".join(labels) + "类节目，请确认是否要放进剧集库")
    return "；".join(notes)


# TMDB 类型 id → 中文名。搜索结果只带 genre_ids 没有名称，详情才带 genres[].name；
# 为了不为展示标签多发请求，没有名称时用这张表兜底。
TMDB_GENRE_NAMES = {
    28: "动作", 12: "冒险", 16: "动画", 35: "喜剧", 80: "犯罪", 99: "纪录", 18: "剧情",
    10751: "家庭", 14: "奇幻", 36: "历史", 27: "恐怖", 10402: "音乐", 9648: "悬疑",
    10749: "爱情", 878: "科幻", 10770: "电视电影", 53: "惊悚", 10752: "战争", 37: "西部",
    10759: "动作冒险", 10762: "儿童", 10763: "新闻", 10764: "真人秀", 10765: "科幻奇幻",
    10766: "肥皂剧", 10767: "脱口秀", 10768: "战争政治"}


def _tmdb_tag_names(detail, limit=4):
    """给界面展示用的 TMDB 类型标签。优先用详情里的名称，其次用 genre_ids 查表。"""
    detail = detail or {}
    names = [str(g.get("name") or "") for g in detail.get("genres") or []
             if isinstance(g, dict) and g.get("name")]
    if not names:
        names = [TMDB_GENRE_NAMES[i] for i in _tmdb_genre_ids(detail) if i in TMDB_GENRE_NAMES]
    return names[:limit]


def _resolve_tmdb_id_media_type(tmdb_id, query, year_hint, original, path,
                                token, language, detail_cache):
    """无类型的{tmdb-ID}同时核对movie/tv，以标题、年份和明确关键词决定归属。"""
    candidates = []
    for kind in ("movie", "tv"):
        key = (kind, str(tmdb_id), language)
        try:
            if key not in detail_cache:
                detail_cache[key] = _tmdb_get(
                    "%s/%s" % (kind, tmdb_id), token, {"language": language})
            detail = detail_cache[key]
        except Exception:
            continue
        score = _title_score(query, detail, kind, year_hint)
        date_key = "release_date" if kind == "movie" else "first_air_date"
        found_year = str(detail.get(date_key) or "")[:4]
        if year_hint and found_year == str(year_hint):
            score += 0.2
        candidates.append((score, kind, detail))
    if not candidates:
        return None
    text = "%s %s" % (str(original or ""), str(path or ""))
    movie_hint = bool(re.search(r"(?i)剧场版|电影|movie|\bfilm\b|theatrical", text))
    series_hint = bool(re.search(
        r"(?i)(?:^|[/\\ ._-])(?:season|s)\s*0*\d{1,2}|S\d{1,2}E\d{1,4}|\d{1,2}x\d{1,4}",
        text))
    adjusted = []
    for score, kind, detail in candidates:
        if movie_hint and kind == "movie":
            score += 0.5
        if series_hint and kind == "tv":
            score += 0.5
        adjusted.append((score, kind, detail))
    adjusted.sort(key=lambda row: row[0], reverse=True)
    if len(adjusted) > 1 and abs(adjusted[0][0] - adjusted[1][0]) < 0.08:
        return None
    return {"media_type": adjusted[0][1], "detail": adjusted[0][2]}


# ---------------------------------------------------------------------------
# AI 辅助识别：文件名不规范、TMDB 匹配不上或匹配度偏低时，让大模型从文件名/目录名
# 抽取片名、年份、季集，再回到 TMDB 校验。AI 只提供"检索线索"，最终条目仍由 TMDB 决定。
# 仅发送文件名与所在目录最后两级名称，不发送 CK、完整路径或 TMDB 凭据。
# ---------------------------------------------------------------------------
AI_CONFIG_FILE = os.path.join(BASE_DIR, "ai_config.json")
AI_DEFAULT = {"enabled": False, "base_url": "", "api_key": "", "model": "", "min_confidence": 0.7}
AI_CALLS_PER_RUN = 200
AI_CACHE_TTL = 30 * 86400
AI_SYSTEM_PROMPT = (
    "你是影视资源文件名识别助手。根据给出的文件名和所在目录名，识别它对应的影视作品。"
    "只输出一个 JSON 对象，不要任何解释，字段：\n"
    '{"title":"作品名，优先中文通用译名，没有则用原名；不含年份、季集、字幕组、清晰度、编码、发布组",'
    '"original_title":"原名（英文/日文等），不知道留空",'
    '"year":"首播/上映年份4位数字，不确定留空",'
    '"type":"movie|tv|anime|unknown",'
    '"season":季号整数或null,"episode":集号整数或null,"confidence":0到1的小数}\n'
    "规则：不要凭空编造；文件名里没有集号就填 null；特典/SP/OVA 的 season 填 0；"
    "文件名信息不足时可参考目录名；完全无法判断时 title 为空且 confidence 为 0。")


def _load_ai_config():
    try:
        data = _read_private_config(AI_CONFIG_FILE)
        return dict(AI_DEFAULT, **data) if isinstance(data, dict) else dict(AI_DEFAULT)
    except (OSError, ValueError):
        return dict(AI_DEFAULT)


def _save_ai_config(config):
    with _secret_config_lock(AI_CONFIG_FILE):
        return _save_ai_config_locked(config)


def _save_ai_config_locked(config):
    config = config if isinstance(config, dict) else {}
    current = _load_ai_config()
    saved = dict(current)
    saved["enabled"] = bool(config.get("enabled"))
    for key in ("base_url", "api_key", "model"):
        value = config.get(key)
        if value is None:
            continue
        value = str(value).strip()
        if key == "api_key" and ("\u2022" in value):
            continue  # 掩码回传：保留原密钥
        saved[key] = value[:500]
    try:
        saved["min_confidence"] = min(max(float(config.get("min_confidence") or
                                              current.get("min_confidence") or 0.7), 0.3), 0.95)
    except (TypeError, ValueError):
        saved["min_confidence"] = 0.7
    url = str(saved.get("base_url") or "").strip()
    if url and not _external_https(url):
        raise ValueError("AI 接口地址必须使用 HTTPS，且网址不能包含账号或密码")
    _write_private_config(AI_CONFIG_FILE, saved)
    return saved


def _masked_ai_config():
    config = dict(_load_ai_config())
    if config.get("api_key"):
        config["api_key"] = "••••••" + str(config["api_key"])[-4:]
    return config


def _ai_active_config():
    """启用且配置完整才返回配置，否则返回 None（调用方据此完全跳过 AI）。"""
    if "unittest" in sys.modules:
        return None
    cfg = _load_ai_config()
    if cfg.get("enabled") and cfg.get("base_url") and cfg.get("api_key") and cfg.get("model"):
        return cfg
    return None


def _ai_endpoint(base_url):
    url = str(base_url or "").strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _ai_chat(cfg, user_text, timeout=30):
    if not _external_https(cfg.get("base_url")):
        raise ValueError("AI 接口必须使用 HTTPS，请更新旧设置")
    body = json.dumps({
        "model": cfg["model"], "temperature": 0, "max_tokens": 2000,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": AI_SYSTEM_PROMPT},
                     {"role": "user", "content": user_text}]}, ensure_ascii=False).encode("utf-8")
    req = Request(_ai_endpoint(cfg["base_url"]), data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "Authorization": "Bearer " + str(cfg["api_key"]), "User-Agent": "115-TMDB-Renamer/1.0"})
    try:
        with _OPEN_EXTERNAL(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("AI 接口密钥无效或无权限")
        if exc.code == 404:
            raise ValueError("AI 接口地址或模型不存在（HTTP 404）")
        if exc.code == 429:
            raise ValueError("AI 接口请求过于频繁（HTTP 429）")
        raise ValueError("AI 接口返回 HTTP %d" % exc.code)
    except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError):
        raise ValueError("无法连接 AI 接口，请检查网络或地址")
    except (ValueError, json.JSONDecodeError):
        raise ValueError("AI 接口返回格式异常")
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise ValueError("AI 接口返回格式异常")
    content = str(msg.get("content") or "")
    if "{" not in content:
        # 推理模型正文为空时，JSON 可能只出现在思考内容里
        content = content + "\n" + str(msg.get("reasoning_content") or "")
    return content


def _ai_parse_reply(text):
    """从模型回复里取第一个 JSON 对象并规范化；解析失败返回 None。"""
    text = re.sub(r"(?s)<think>.*?</think>", "", str(text or ""))
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        raw = json.loads(text[start:end + 1])
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None

    def _int(value, lo, hi):
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if lo <= number <= hi else None
    year = str(raw.get("year") or "").strip()
    kind = str(raw.get("type") or "unknown").strip().lower()
    try:
        confidence = min(max(float(raw.get("confidence") or 0), 0.0), 1.0)
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "title": str(raw.get("title") or "").strip()[:100],
        "original_title": str(raw.get("original_title") or "").strip()[:100],
        "year": year if re.fullmatch(r"(?:19|20)\d{2}", year) else "",
        "type": kind if kind in ("movie", "tv", "anime") else "unknown",
        "season": _int(raw.get("season"), 0, 99), "episode": _int(raw.get("episode"), 0, 9999),
        "confidence": confidence}


def _ai_input_text(original, path):
    tail = [p for p in re.split(r"[/\\]+", str(path or "")) if p.strip()][-2:]
    return "目录：%s\n文件名：%s" % ("/".join(tail) or "（无）", original)


def _ai_identify(original, path, cfg, budget):
    """识别单个文件名；结果缓存 30 天，失败只记诊断并返回 None，绝不影响原有流程。"""
    if not cfg:
        return None
    text = _ai_input_text(original, path)
    key = _cache_hash("ai-v1", cfg["model"], text)
    try:
        with ORGANIZER_LOCK, _organizer_db() as db:
            row = db.execute("SELECT payload,expires_at FROM tmdb_cache WHERE cache_key=?", (key,)).fetchone()
        if row and float(row["expires_at"]) > time.time():
            cached = json.loads(row["payload"])
            if isinstance(cached, dict):
                return cached
    except Exception as _e:
        _swallow("_ai_identify:7", _e)
    if budget is not None:
        if budget.get("left", 0) <= 0 or budget.get("failed", 0) >= 3:
            return None
        budget["left"] = budget.get("left", 0) - 1
    try:
        info = _ai_parse_reply(_ai_chat(cfg, text))
    except ValueError as exc:
        if budget is not None:
            budget["failed"] = budget.get("failed", 0) + 1  # 连续失败 3 次本轮不再调用，避免卡住
        _record_diagnostic("warning", "ai_identify", "AI 识别失败", {
            "filename": str(original)[:120], "reason": str(exc)[:120]})
        return None
    if budget is not None:
        budget["failed"] = 0
    if not info:
        return None
    try:
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("INSERT OR REPLACE INTO tmdb_cache(cache_key,payload,expires_at,updated_at) VALUES (?,?,?,?)",
                       (key, _stable_json(info), time.time() + AI_CACHE_TTL, time.time()))
            db.commit()
    except Exception as _e:
        _swallow("_ai_identify:8", _e)
    return info


AI_TEST_SAMPLES = [
    "[LoliHouse] 巨人 第五话 [WebRip 1080p HEVC-10bit AAC].mkv",
    "[字幕组] 进击的巨人 最终季 - 76 [1080p][简繁内封]",
    "Avengers.Endgame.2019.2160p.UHD.BluRay.x265.10bit.HDR.TrueHD.7.1.Atmos-FGT.mkv",
    "狂飙.The.Knockout.EP12.2023.WEB-DL.4K.H265.AAC-HHWEB.mp4",
    "盗梦空间 国英双语 BD1080P 中英字幕",
    "[Nekomoe kissaten][Spy x Family][07][1080p][JPSC].mp4",
    "名侦探柯南 第1050集 国语版.mp4",
    "Breaking Bad S03E07 One Minute 720p.mkv",
]


def _ai_run_test(cfg, samples, token, language):
    """逐条调用 AI，再回 TMDB 检索校验，返回每条的耗时与结论，用于判断 AI 识别是否可用。"""
    from concurrent.futures import ThreadPoolExecutor

    def one(sample):
        t0 = time.time()
        row = {"sample": sample, "verdict": "fail", "ms": 0, "error": "", "raw": ""}
        try:
            raw = _ai_chat(cfg, _ai_input_text(sample, ""), timeout=60)
            row["raw"] = raw.strip().replace("\n", " ")[:120]
            info = _ai_parse_reply(raw)
        except ValueError as exc:
            row["ms"] = int((time.time() - t0) * 1000)
            row["error"] = str(exc)[:120]
            return row
        row["ms"] = int((time.time() - t0) * 1000)
        if not info:
            row["error"] = "回复不是有效 JSON"
            return row
        row["ai"] = info
        row["verdict"] = "no_title" if not info["title"] else "ai_only"
        if info["title"]:
            kind = "movie" if info["type"] == "movie" else "tv"
            try:
                top, _cands, score = _tmdb_pick(info["title"], kind, token, language, info["year"], {},
                                                prefer_ja=(info["type"] == "anime"))
                if top:
                    row["tmdb"] = {
                        "id": top.get("id"),
                        "title": top.get("title") or top.get("name") or "",
                        "year": str(top.get("release_date") or top.get("first_air_date") or "")[:4],
                        "score": round(score, 2)}
                    row["verdict"] = "ok" if score >= 0.56 else "low"
                    if kind == "tv" and info["episode"] is not None:
                        # 校验季集：季未给出时按第 1 季试；到 TMDB 查该集是否存在并取集名
                        season = info["season"] if info["season"] is not None else 1
                        ep_check = {"season": season, "episode": info["episode"],
                                    "season_guessed": info["season"] is None}
                        try:
                            sdata = _tmdb_get("tv/%s/season/%d" % (top.get("id"), season), token,
                                              {"language": language})
                            eps = {int(e.get("episode_number")): e for e in sdata.get("episodes", [])
                                   if e.get("episode_number") is not None}
                            ep = eps.get(info["episode"])
                            ep_check["season_episodes"] = len(eps)
                            ep_check["found"] = bool(ep)
                            ep_check["episode_title"] = (ep or {}).get("name") or ""
                            if not ep and row["verdict"] == "ok":
                                row["verdict"] = "ep_miss"
                        except Exception as exc:
                            ep_check["found"] = None
                            ep_check["error"] = str(exc)[:60] if isinstance(exc, ValueError) else type(exc).__name__
                        row["episode_check"] = ep_check
                    elif kind == "tv":
                        row["verdict"] = "no_episode" if row["verdict"] == "ok" else row["verdict"]
                else:
                    row["verdict"] = "tmdb_miss"
            except Exception as exc:
                row["error"] = "TMDB 校验失败：" + (str(exc)[:60] if isinstance(exc, ValueError) else type(exc).__name__)
        return row

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(one, samples))


def build_tmdb_proposals(params):
    token = str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip()
    if not token:
        raise ValueError("未配置 TMDB API Key，请先在设置页填写")
    language = str(params.get("language") or "zh-CN").strip()
    if not re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", language):
        raise ValueError("无效的 TMDB 语言代码")
    media_mode = str(params.get("media_type") or "auto")
    if media_mode not in ("auto", "movie", "tv", "anime"):
        raise ValueError("媒体类型仅允许 auto/movie/tv/anime")
    rules = params.get("rules") or []
    try:
        default_season = min(max(int(params.get("default_season") or 1), 0), 99)
    except (TypeError, ValueError):
        raise ValueError("默认季数必须为整数")
    files = params.get("files") or []
    if not isinstance(files, list) or not files:
        raise ValueError("没有可识别的视频文件")
    if len(files) > 500:
        raise ValueError("单次最多识别 500 个视频，请缩小目录范围")
    target_type, target_id, target_query = _parse_tmdb_target(params.get("tmdb_target"), media_mode)
    if target_id and not target_type and media_mode == "anime":
        target_type = "tv"  # 动漫库基于 TMDB 电视剧条目
    if target_id and not target_type:
        raise ValueError("使用纯数字 TMDB ID 时，请先选择电影或电视剧")
    movie_template = str(params.get("movie_template") or DEFAULT_MOVIE_TEMPLATE)
    tv_template = str(params.get("tv_template") or DEFAULT_TV_TEMPLATE)
    # 在发出 TMDB 请求前先验证模板语法，避免识别完成后才发现配置错误。
    _render_name_template(movie_template, {
        "title": "片名", "original_title": "Original", "year": "2024", "tmdb_id": "1",
        "season": 1, "episode": 1, "episode_title": "集名", "original": "原文件名",
    })
    _render_name_template(tv_template, {
        "title": "剧名", "original_title": "Original", "year": "2024", "tmdb_id": "1",
        "season": 1, "episode": 1, "episode_title": "集名", "original": "原文件名",
    })

    search_cache, detail_cache, season_cache, anime_cache = {}, {}, {}, {}
    verify_cache = {}
    folder_rule_cache = {}
    # 同一来源目录中若已有明确季集编号，未编号的视频很可能是该剧的特典/漏标集，
    # 将其作为待确认项，避免自动归到电影库。
    episode_context_dirs = set()
    for candidate in files:
        candidate = candidate or {}
        candidate_name = str(candidate.get("name") or "")
        candidate_path = str(candidate.get("path") or "")
        candidate_parsed = parse_media_filename(candidate_name, candidate_path,
                                                default_season, allow_sequence=False)
        if candidate_parsed.get("episode_marker"):
            episode_context_dirs.add((str(candidate.get("source_cid") or ""),
                                      candidate_path.casefold()))
    proposals = []
    ai_cfg = _ai_active_config()
    ai_budget = {"left": AI_CALLS_PER_RUN, "failed": 0}
    ai_min = float((ai_cfg or {}).get("min_confidence") or 0.7)
    for index, item in enumerate(files):
        fid = str((item or {}).get("fid") or "").strip()
        original = str((item or {}).get("name") or "")
        path = str((item or {}).get("path") or "")
        _preview_job_update(done=index, total=len(files), current=original[:200],
                            stage="tmdb")
        if AUTO_JOB.get("running"):
            _auto_touch("正在识别 TMDB（%d/%d）" % (index, len(files)))  # 心跳：几百个文件的识别可能很慢
        _remember_after_match = False
        inherited_tmdb_id = _extract_tmdb_id(path)
        folder_key = _series_mapping_path(path)
        if folder_key not in folder_rule_cache:
            folder_rule_cache[folder_key] = (_folder_correction_get(path)
                                             if media_mode != "movie" else None)
        folder_mapping = folder_rule_cache.get(folder_key)
        preliminary = parse_media_filename(original, path, default_season, allow_sequence=False)
        remembered = _correction_get_any(preliminary.get("query"), preliminary.get("year"))
        inherited_identity = None
        if inherited_tmdb_id and not target_type and not folder_mapping:
            if remembered and str(remembered.get("tmdb_id")) == str(inherited_tmdb_id):
                inherited_identity = remembered
            else:
                inherited_identity = _resolve_tmdb_id_media_type(
                    inherited_tmdb_id, preliminary.get("query") or "",
                    preliminary.get("year") or "", original, path,
                    token, language, detail_cache)
                if inherited_identity:
                    _correction_save(preliminary.get("query"),
                                     inherited_identity.get("media_type"), inherited_tmdb_id,
                                     preliminary.get("year"))
        item_target_type = (target_type or (inherited_identity or {}).get("media_type") or
                            (folder_mapping or {}).get("media_type") or
                            ((remembered or {}).get("media_type") if not inherited_tmdb_id else None))
        item_target_id = (target_id or inherited_tmdb_id or
                          (folder_mapping or {}).get("tmdb_id") or
                          ((remembered or {}).get("tmdb_id") if not inherited_tmdb_id else None))
        # 这个 ID 是不是「用户/文件自己明确给的」：只有这类才免核对；来自记忆（文件夹记忆、
        # 片名记忆）的 ID 只是推测，文件夹里后来放进别的剧时会串到错误的剧上，必须核对标题。
        id_is_explicit = bool(target_id or inherited_tmdb_id)
        if not re.fullmatch(r"\d{1,20}", fid) or not original:
            continue
        # 以用户模板为准：只有真正符合模板的文件才算“已规范”。
        # 仅带 tmdbid 标记但格式不符合模板的文件，会信任其中的 ID 并按模板重命名。
        named_compliant = (_matches_name_template(original, movie_template) or
                           _matches_name_template(original, tv_template))
        extracted_named_id = _extract_tmdb_id(original)
        if extracted_named_id and not named_compliant and not item_target_id:
            item_target_id = extracted_named_id
            id_is_explicit = True
            if not item_target_type:
                if media_mode in ("movie", "tv"):
                    item_target_type = media_mode
                elif media_mode == "anime":
                    item_target_type = "tv"
                else:
                    item_target_type = ("tv" if preliminary.get("season") is not None and
                                        preliminary.get("episode") is not None else "movie")
        if not named_compliant:
            extracted_named_id = None  # 不再走“已规范”分支
        classify_named_no_id = bool(params.get("classify_named") and named_compliant
                                    and not extracted_named_id and not item_target_id)
        # 已符合命名但用户指定了 TMDB 目标时，仍走正常匹配流程（手动纠错）。
        # 开启分类移动时，无 ID 的已规范项继续识别，但最终只移动、不修改文件名。
        if (params.get("skip_named", True) and named_compliant and not item_target_id
                and not classify_named_no_id):
            parsed_named = parse_media_filename(original, path, default_season,
                                                allow_sequence=True)
            named_id = extracted_named_id or inherited_tmdb_id
            if not named_id:
                # 无 tmdbid 标记（如无 ID 的自定义模板）：保留原跳过行为。
                proposals.append({
                    "fid": fid, "path": path, "original": original, "new_name": original,
                    "media_type": "", "tmdb_id": None, "matched_title": "", "year": "",
                    "season": None, "episode": None, "episode_title": "", "confidence": 1,
                    "low_confidence": False, "candidates": [], "status": "skipped",
                    "source_cid": str((item or {}).get("source_cid") or ""),
                    "error": "已符合命名模板但缺少 TMDB ID 标记，本次跳过",
                })
                continue
            # 有 tmdbid：直查详情确定类型/标题/年份，使该项可勾选参与分类移动。
            try:
                named_type = media_mode if media_mode in ("movie", "tv") else (
                    "tv" if parsed_named["season"] is not None and
                    parsed_named["episode"] is not None else "movie")
                detail_key = (named_type, named_id, language)
                if detail_key not in detail_cache:
                    detail_cache[detail_key] = _tmdb_get(
                        "%s/%s" % (named_type, named_id), token, {"language": language})
                detail = detail_cache[detail_key]
                if named_type == "movie":
                    named_title = detail.get("title") or detail.get("original_title") or ""
                    named_year = str(detail.get("release_date") or "")[:4]
                    episode_title = ""
                else:
                    named_title = detail.get("name") or detail.get("original_name") or ""
                    named_year = str(detail.get("first_air_date") or "")[:4]
                    episode_title = ""
                    if parsed_named["season"] is not None and parsed_named["episode"] is not None:
                        season_key = (named_id, parsed_named["season"], language)
                        if season_key not in season_cache:
                            season_cache[season_key] = _tmdb_get(
                                "tv/%s/season/%d" % (named_id, parsed_named["season"]),
                                token, {"language": language})
                        episode_map = {int(ep.get("episode_number")): ep
                                       for ep in season_cache[season_key].get("episodes", [])
                                       if ep.get("episode_number") is not None}
                        ep = episode_map.get(parsed_named["episode"])
                        episode_title = (ep or {}).get("name") or ""
                    if media_mode == "anime" or _is_jp_anime(detail, token, language, anime_cache):
                        named_type = "anime"
                # 生成按 TMDB 信息纠正后的建议名，并比对文件名中的年份/标题。
                suggested_name = _render_name_template(
                    tv_template if named_type in ("tv", "anime") else movie_template, {
                        "title": named_title, "original_title": named_title,
                        "year": named_year, "tmdb_id": detail.get("id"),
                        "season": parsed_named["season"], "episode": parsed_named["episode"],
                        "episode_title": episode_title, "original": parsed_named["stem"],
                    }) + parsed_named["ext"]
                warnings = []
                if parsed_named["year"] and named_year and parsed_named["year"] != named_year:
                    warnings.append("文件名年份 %s 与 TMDB 年份 %s 不一致" %
                                    (parsed_named["year"], named_year))
                # 父目录继承的 TMDB ID 已经明确了媒体归属。剧集文件名可能包含
                # 集标题或较长的发布标题，不能再拿它与剧名做相似度拦截；否则
                # 规范命名的文件会被错误标为 warning，导致分类移动不执行。
                named_candidates, soft_note = [], ""
                if extracted_named_id and parsed_named["query"] and named_title:
                    vkind = "movie" if named_type == "movie" else "tv"
                    vkey = (str(named_id), vkind, _norm_title_loose(parsed_named["query"]))
                    if vkey not in verify_cache:
                        verify_cache[vkey] = _verify_title_against_tmdb(
                            parsed_named["query"], detail, vkind, token)
                        _record_diagnostic("info", "title_check", "文件名标题与 TMDB 条目比对", {
                            "query": parsed_named["query"][:120], "tmdb_id": named_id,
                            "tmdb_title": named_title[:120], "similarity": round(verify_cache[vkey][0], 3),
                            "matched_name": verify_cache[vkey][1][:120], "threshold": 0.6,
                            "file_year": parsed_named["year"], "tmdb_year": named_year})
                    ratio, via = verify_cache[vkey]
                    if ratio < 0.6:
                        fy, ty = str(parsed_named["year"] or ""), str(named_year or "")
                        year_ok = bool(fy and ty and fy.isdigit() and ty.isdigit() and (
                            fy == ty or (vkind == "tv" and abs(int(fy) - int(ty)) <= 1)))
                        if year_ok:
                            # 带明确 ID 且年份吻合：只提示，不拦截自动整理。
                            soft_note = "文件名标题与《%s》相似度较低(%.2f)，但 ID 与年份一致，已信任 ID" % (
                                named_title, ratio)
                        else:
                            warnings.append("文件名标题与 TMDB ID %s 对应的《%s》不符，可能标错 ID"
                                            % (named_id, named_title))
                            try:  # 提供候选，便于一键改选
                                _, named_candidates, _ = _tmdb_pick(
                                    parsed_named["query"], vkind, token, language,
                                    parsed_named["year"] or "", search_cache,
                                    prefer_ja=(named_type == "anime"))
                            except Exception:
                                named_candidates = []
                warning = "；".join(warnings)
                proposal = {
                    "fid": fid, "path": path, "original": original, "new_name": original,
                    "media_type": named_type, "tmdb_id": detail.get("id"),
                    "matched_title": named_title,
                    "poster_path": detail.get("poster_path") or "",
                    "original_title": (detail.get("original_title") if named_type == "movie"
                                       else detail.get("original_name")) or named_title,
                    "year": named_year,
                    "file_year": parsed_named["year"],
                    "season": parsed_named["season"], "episode": parsed_named["episode"],
                    "episode_title": episode_title, "confidence": 1,
                    "low_confidence": False, "candidates": named_candidates, "status": "named",
                    "named": True, "suggested_name": suggested_name,
                    "trusted_target": True, "soft_note": soft_note,
                    "warning": warning, "error": "",
                    "source_cid": str((item or {}).get("source_cid") or ""),
                }
                rule_dir = _match_rule_dir(rules, original)
                if rule_dir:
                    proposal["rule_dir"] = rule_dir
                proposals.append(proposal)
            except Exception as exc:
                message = str(exc)
                if not isinstance(exc, ValueError):
                    message = "TMDB 请求失败：" + type(exc).__name__
                _record_diagnostic("warning", "tmdb_item", "单个媒体识别失败",
                                   {"fid": fid, "reason": message[:160]})
                proposals.append({
                    "fid": fid, "path": path, "original": original, "new_name": original,
                    "media_type": "", "tmdb_id": named_id, "matched_title": "",
                    "year": "", "season": parsed_named["season"],
                    "episode": parsed_named["episode"], "episode_title": "",
                    "confidence": 0, "low_confidence": True, "candidates": [],
                    "status": "error", "named": True,
                    "source_cid": str((item or {}).get("source_cid") or ""),
                    "error": ("已规范命名的 TMDB ID 直查失败：" + message)[:180],
                })
            continue
        mapped_season = (folder_mapping or {}).get("season")
        item_default_season = mapped_season if mapped_season is not None else default_season
        parsed = parse_media_filename(
            original, path, item_default_season,
            allow_sequence=(item_target_type in ("tv", "anime") or
                            (not item_target_type and media_mode in ("tv", "anime"))))
        # 手动纠错可强制指定季/集，覆盖文件名解析结果（含文件名缺季集的情形）。
        force_season = (item or {}).get("force_season")
        force_episode = (item or {}).get("force_episode")
        if force_season is not None or force_episode is not None:
            try:
                f_season = int(force_season)
                f_episode = int(force_episode)
            except (TypeError, ValueError):
                continue
            if not (0 <= f_season <= 100) or not (0 <= f_episode <= 9999):
                continue
            parsed["season"], parsed["episode"] = f_season, f_episode
        if parsed["ext"].lower() not in VIDEO_EXTS:
            continue
        sibling_episode_context = ((str((item or {}).get("source_cid") or ""), path.casefold())
                                   in episode_context_dirs)
        episode_hint = _unmarked_episode_hint(parsed, path, item_default_season,
                                              sibling_episode_context)
        selected_series_type = (item_target_type in ("tv", "anime") or
                                (not item_target_type and media_mode in ("tv", "anime")) or
                                (inherited_tmdb_id and bool(re.search(
                                    r"(?i)(?:^|[/\\ ._-])(?:season|s|第)\s*0*\d{1,2}(?:\s*季)?(?:$|[/\\ ._-])",
                                    path))))
        # 尾部数字、Season 目录和显式选择的电视剧类型都只能提供候选信息。
        # 没有 SxxEyy / 1x02 / E02 等明确标识时先交给人工确认，避免误当电影移动。
        trusted_folder_sequence = bool(folder_mapping and
                                       folder_mapping.get("media_type") == "tv" and
                                       parsed.get("episode") is not None)
        explicit_movie_hint = bool(re.search(
            r"(?i)剧场版|电影|movie|\bfilm\b|theatrical", original))
        should_confirm_episode = bool(item_target_type != "movie" and not explicit_movie_hint and
                                      not trusted_folder_sequence and (
            (episode_hint and (media_mode == "auto" or selected_series_type)) or
            (selected_series_type and not parsed.get("episode_marker"))))
        ai_info, ai_used = None, False
        if should_confirm_episode and ai_cfg:
            # 文件名没有明确季集：让 AI 从文件名/目录名判断，置信度够高才放行，否则仍转人工确认。
            ai_info = _ai_identify(original, path, ai_cfg, ai_budget)
            if (ai_info and ai_info["title"] and ai_info["confidence"] >= ai_min and
                    ai_info["episode"] is not None and ai_info["type"] in ("tv", "anime")):
                parsed["episode"] = ai_info["episode"]
                parsed["season"] = (ai_info["season"] if ai_info["season"] is not None
                                    else (parsed["season"] if parsed["season"] is not None
                                          else item_default_season))
                should_confirm_episode = False
        if should_confirm_episode:
            if not episode_hint:
                episode_hint = {
                    "season": parsed.get("season") if parsed.get("season") is not None else item_default_season,
                    "episode": None,
                    "reason": "已选择电视剧类型，但文件名没有明确的季集编号",
                }
            season_candidate = episode_hint.get("season")
            if season_candidate is None:
                season_candidate = default_season
            try:
                season_candidate = min(max(int(season_candidate), 0), 99)
            except (TypeError, ValueError):
                season_candidate = 1
            episode_candidate = episode_hint.get("episode")
            reason = ((episode_hint.get("reason") or "缺少明确季集编号") +
                      "；为避免误判，已暂停此文件，确认剧名、季和集后再重试")
            _record_diagnostic(
                "warning", "episode_metadata", "疑似剧集缺少明确季集编号，已转入待确认",
                {"fid": fid, "path": path[:240], "filename": original[:180],
                 "candidate_season": season_candidate,
                 "candidate_episode": episode_candidate, "reason": reason[:240]})
            proposals.append({
                "fid": fid, "path": path, "original": original, "new_name": "",
                "media_type": "anime" if media_mode == "anime" else "tv",
                "tmdb_id": None, "matched_title": "", "original_title": "",
                "year": "", "file_year": parsed.get("year") or "",
                "season": season_candidate, "episode": episode_candidate,
                "series_title_hint": _series_title_hint(path),
                "episode_title": "", "confidence": 0, "low_confidence": True,
                "candidates": [], "status": "error", "named": False,
                "warning": reason, "error": reason,
                "source_cid": str((item or {}).get("source_cid") or ""),
            })
            continue
        if inherited_tmdb_id and not item_target_type:
            item_target_type = ("tv" if parsed["season"] is not None and
                                parsed["episode"] is not None else "movie")
        media_type = item_target_type or ("tv" if media_mode == "anime" else media_mode)
        if media_type == "auto":
            media_type = "tv" if parsed["season"] is not None and parsed["episode"] is not None else "movie"
        query = target_query or parsed["query"]
        if ai_info and ai_info["title"] and ai_info["confidence"] >= ai_min and not target_query:
            query = ai_info["title"]
            ai_used = True
            if not parsed["year"] and ai_info["year"]:
                parsed["year"] = ai_info["year"]
        effective_target_id = item_target_id or _correction_get(query, media_type, parsed.get("year"))
        # 记忆只在"用户明确指定了 ID"时写入；批量指定同一个 ID 时，只记与该条目标题
        # 真正相近的文件名，避免把每个文件的 query 都映射到同一部剧而污染记忆库。
        _remember_after_match = bool(target_id and query)
        selected, candidates, confidence = None, [], 1.0 if effective_target_id else 0.0
        try:
            if effective_target_id:
                detail_key = (media_type, effective_target_id, language)
                if detail_key not in detail_cache:
                    detail_cache[detail_key] = _tmdb_get(
                        "%s/%s" % (media_type, effective_target_id), token, {"language": language})
                selected = detail_cache[detail_key]
                # TMDB 的电影 ID 与电视剧 ID 是两套独立编号，数字会重叠。
                # 用户/记忆给的是"某个 ID"，按我们推断的类型去查，可能静默取到一部无关作品。
                # 凡是来自记忆（不是用户这次明确指定）的 ID，都要拿文件名标题核对一遍。
                if not id_is_explicit and query:
                    _sim, _via = _verify_title_against_tmdb(
                        str(parsed.get("query") or query), selected,
                        "movie" if media_type == "movie" else "tv", token)
                    if _sim < 0.45:
                        _record_diagnostic("warning", "memory_mismatch",
                                           "记忆里的 TMDB ID 与文件名标题不符，已忽略记忆",
                                           {"query": str(query)[:80], "id": str(effective_target_id),
                                            "source": ("文件夹记忆" if (folder_mapping and str(folder_mapping.get("tmdb_id")) == str(effective_target_id)) else "片名记忆"),
                                            "path": str(path)[:120],
                                            "picked": str(selected.get("title") or selected.get("name") or "")[:80],
                                            "sim": round(_sim, 2)})
                        effective_target_id, selected, confidence = None, None, 0.0
            if selected is None:
                if not query and ai_cfg and not ai_info and not target_query:
                    ai_info = _ai_identify(original, path, ai_cfg, ai_budget)
                    if ai_info and ai_info["title"] and ai_info["confidence"] >= ai_min:
                        query, ai_used = ai_info["title"], True
                        parsed["year"] = parsed["year"] or ai_info["year"]
                if not query:
                    raise ValueError("无法从文件名提取片名，请填写 TMDB 链接或搜索标题")
                selected, candidates, confidence = _tmdb_pick(
                    query, media_type, token, language, parsed["year"], search_cache,
                    prefer_ja=(media_mode == "anime"))
                if ai_cfg and not ai_used and not target_query and (not selected or confidence < 0.56):
                    # 规则解析找不到/匹配度低 → 请 AI 重新抽取片名再回 TMDB 校验，取更高者。
                    if not ai_info:
                        ai_info = _ai_identify(original, path, ai_cfg, ai_budget)
                    if ai_info and ai_info["title"] and ai_info["confidence"] >= ai_min:
                        ai_type = media_type
                        if media_mode == "auto" and not item_target_type and ai_info["type"] != "unknown":
                            ai_type = "movie" if ai_info["type"] == "movie" else "tv"
                        ai_year = ai_info["year"] or parsed["year"]
                        best = (selected, candidates, confidence, ai_info["title"])
                        for ai_q in [x for x in (ai_info["title"], ai_info["original_title"]) if x]:
                            sel2, cand2, conf2 = _tmdb_pick(
                                ai_q, ai_type, token, language, ai_year, search_cache,
                                prefer_ja=(media_mode == "anime"))
                            if sel2 and (not best[0] or conf2 > best[2]):
                                best = (sel2, cand2, conf2, ai_q)
                        if best[0] is not selected:
                            selected, candidates, confidence, query = best
                            ai_used = True
                            media_type = ai_type
                            parsed["year"] = parsed["year"] or ai_info["year"]
                            if media_type == "tv" and (parsed["season"] is None or parsed["episode"] is None) \
                                    and ai_info["episode"] is not None:
                                parsed["episode"] = ai_info["episode"]
                                parsed["season"] = (ai_info["season"] if ai_info["season"] is not None
                                                    else item_default_season)
                if not selected:
                    raise ValueError("TMDB 未找到匹配结果" + ("（AI 辅助也未能识别）" if ai_info else ""))
                if ai_used:
                    _record_diagnostic("info", "ai_identify", "AI 辅助识别生效", {
                        "filename": original[:120], "ai_title": str(query)[:80],
                        "picked": str(selected.get("title") or selected.get("name") or "")[:80],
                        "score": round(confidence, 3)})

            if media_type == "tv" and media_mode == "anime":
                media_type = "anime"  # 用户强制指定为动漫
            elif media_type == "tv" and media_mode in ("auto", "tv"):
                if _is_jp_anime(selected, token, language, anime_cache):
                    media_type = "anime"
            missing_note = ""
            if media_type == "movie":
                title = selected.get("title") or selected.get("original_title") or query
                year = str(selected.get("release_date") or "")[:4] or parsed["year"]
                original_title = selected.get("original_title") or title
                matched_title = title
                episode_title = ""
            else:
                if parsed["season"] is None or parsed["episode"] is None:
                    raise ValueError("未识别到集数；文件名请包含 S01E01、1x01、E01 或末尾数字")
                show_title = selected.get("name") or selected.get("original_name") or query
                show_year = str(selected.get("first_air_date") or "")[:4]
                season_key = (str(selected.get("id")), parsed["season"], language)
                if season_key not in season_cache:
                    season_cache[season_key] = _tmdb_get(
                        "tv/%s/season/%d" % (selected.get("id"), parsed["season"]),
                        token, {"language": language})
                episode_map = {int(ep.get("episode_number")): ep
                               for ep in season_cache[season_key].get("episodes", [])
                               if ep.get("episode_number") is not None}
                ep = episode_map.get(parsed["episode"])
                if not ep:
                    # 缓存的季数据可能是连载期间的旧版本：缺集时绕过缓存强制重拉一次
                    cached_max = max(episode_map) if episode_map else 0
                    fresh = _tmdb_get(
                        "tv/%s/season/%d" % (selected.get("id"), parsed["season"]),
                        token, {"language": language}, refresh=True)
                    season_cache[season_key] = fresh
                    episode_map = {int(e.get("episode_number")): e
                                   for e in fresh.get("episodes", [])
                                   if e.get("episode_number") is not None}
                    ep = episode_map.get(parsed["episode"])
                    # 留证据：重拉前后各有几集、最大集号，下次再缺集时能在故障包里分辨
                    # 是「缓存旧」（重拉后变多）还是「接口本来就没返回」（前后一样）。
                    _record_diagnostic("info" if ep else "warning", "episode_missing", "季数据缺集，已强制重拉", {
                        "tmdb_id": str(selected.get("id")), "season": str(parsed["season"]),
                        "want_episode": str(parsed["episode"]),
                        "cached_max": str(cached_max), "fresh_count": str(len(episode_map)),
                        "fresh_max": str(max(episode_map) if episode_map else 0),
                        "found_after_refresh": "yes" if ep else "no"})
                if not ep:
                    # 剧已经确认（走到这里说明 TMDB 条目已匹配成功），只是这一集暂时没有元数据：
                    # 连载剧资源站常比 TMDB 抢先一两集。集号落在「已知最大集号 + 合理范围」内就用
                    # 通用集名放行，不转人工；明显离谱（远超已知范围）才报错。
                    known_max = max(episode_map) if episode_map else 0
                    if (media_type in ("tv", "anime") and known_max > 0 and
                            parsed["episode"] <= known_max + EPISODE_LOOKAHEAD):
                        generic = "第 %d 集" % parsed["episode"]
                        ep = {"name": generic, "_generic": True}
                        missing_note = "TMDB 暂无 S%02dE%02d 的集名（已知到第 %d 集），先用「%s」命名，TMDB 补全后可重新整理" % (
                            parsed["season"], parsed["episode"], known_max, generic)
                    else:
                        raise ValueError("TMDB 第 %d 季目前只有 %d 集（最大集号 %d），没有 S%02dE%02d" % (
                            parsed["season"], len(episode_map), known_max, parsed["season"], parsed["episode"]))
                episode_title = ep.get("name") or ""
                title = show_title
                year = show_year
                original_title = selected.get("original_name") or show_title
                matched_title = show_title
            template_values = {
                "title": title, "original_title": original_title, "year": year,
                "tmdb_id": selected.get("id"), "season": parsed["season"],
                "episode": parsed["episode"], "episode_title": episode_title,
                "original": parsed["stem"],
            }
            new_name = _render_name_template(
                tv_template if media_type in ("tv", "anime") else movie_template, template_values) + parsed["ext"]
            suggested_name = new_name
            if classify_named_no_id:
                new_name = original
            low_confidence = (not effective_target_id and confidence < 0.56)
            if low_confidence:
                _record_diagnostic("warning", "match_score", "匹配置信度偏低", {
                    "query": str(query)[:120], "picked": str(matched_title)[:120],
                    "score": round(confidence, 3), "threshold": 0.56, "year_hint": parsed["year"],
                    "candidates": "; ".join("%s(%s)=%s" % (c.get("title"), c.get("year"), c.get("score"))
                                            for c in candidates)[:300]})
            proposal = {
                "fid": fid, "path": path, "original": original, "new_name": new_name,
                "media_type": media_type, "tmdb_id": selected.get("id"),
                "matched_title": matched_title, "original_title": original_title,
                "poster_path": selected.get("poster_path") or "",
                "matched_alias": selected.get("_matched_alias") or "",
                "matched_language": selected.get("_matched_language") or "",
                "aliases": (selected.get("_aliases") or [])[:12],
                "year": str(selected.get("release_date") or selected.get("first_air_date") or "")[:4],
                "season": parsed["season"], "episode": parsed["episode"],
                "episode_title": episode_title, "confidence": round(min(confidence, 1.0), 3),
                "low_confidence": low_confidence, "candidates": candidates,
                "status": "named" if classify_named_no_id else
                          ("ready" if new_name != original else "unchanged"),
                "named": classify_named_no_id,
                "suggested_name": suggested_name if classify_named_no_id else "", "error": "",
                "source_cid": str((item or {}).get("source_cid") or ""),
                "parsed_query": str(parsed.get("query") or ""),
                "ai_assisted": bool(ai_used), "ai_title": str(query)[:100] if ai_used else "",
                "tmdb_tags": _tmdb_tag_names(selected),
                "tag_hint": _tag_hint(selected, media_type,
                                      parsed["season"] is not None and parsed["episode"] is not None),
            }
            if missing_note:
                proposal["soft_note"] = missing_note
                proposal["episode_pending"] = True
            rule_dir = _match_rule_dir(rules, original)
            if rule_dir:
                proposal["rule_dir"] = rule_dir
            if _remember_after_match:
                # 仅当文件名标题与所选条目确实相近时才写入记忆，
                # 否则"批量指定一个 ID"会把每个文件的标题都映射到同一部剧。
                try:
                    _sim, _via = _verify_title_against_tmdb(
                        str(parsed.get("query") or query), selected,
                        "movie" if media_type == "movie" else "tv", token)
                except Exception:
                    _sim = 0.0
                if _sim >= 0.6 or (target_query and _norm_title(target_query) == _norm_title(query)):
                    _correction_save(query, "movie" if media_type == "movie" else media_type,
                                     target_id, parsed.get("year"))
            if target_id and target_type == "tv":
                _folder_correction_save(path, "tv", target_id, parsed.get("season"))
            proposals.append(proposal)
        except Exception as exc:
            message = str(exc)
            if not isinstance(exc, ValueError):
                message = "TMDB 请求失败：" + type(exc).__name__
            _record_diagnostic("warning", "tmdb_item", "单个媒体识别失败",
                               {"fid": fid, "reason": message[:160]})
            proposals.append({
                "fid": fid, "path": path, "original": original, "new_name": "",
                "media_type": media_type, "tmdb_id": None, "matched_title": "",
                "year": "", "season": parsed["season"], "episode": parsed["episode"],
                "episode_title": "", "confidence": 0, "low_confidence": True,
                "candidates": [], "status": "error", "error": message[:180],
                "source_cid": str((item or {}).get("source_cid") or ""),
            })
    # 同组一致性：同目录、同标题的多集若匹配到不同 TMDB 条目，标记待确认。
    group_votes = {}
    for proposal in proposals:
        if proposal.get("tmdb_id") and proposal.get("status") in ("ready", "unchanged", "named"):
            gkey = (str(proposal.get("path") or "").casefold(), proposal.get("media_type") == "movie",
                    _norm_title_loose(proposal.get("parsed_query") or proposal.get("original") or ""))
            group_votes.setdefault(gkey, {}).setdefault(proposal["tmdb_id"], []).append(proposal)
    for gkey, votes in group_votes.items():
        if gkey[1] or len(votes) < 2:
            continue
        top_id = max(votes, key=lambda k: len(votes[k]))
        for tid, plist in votes.items():
            if tid != top_id and len(plist) < len(votes[top_id]):
                for proposal in plist:
                    note = "同目录多数剧集匹配到《%s》，此项匹配到不同条目，请确认" % (
                        votes[top_id][0].get("matched_title") or top_id)
                    proposal["warning"] = "；".join(x for x in (proposal.get("warning"), note) if x)
                    proposal["low_confidence"] = True
                    if not proposal.get("candidates"):
                        proposal["candidates"] = [{
                            "id": top_id, "title": votes[top_id][0].get("matched_title") or "",
                            "year": votes[top_id][0].get("year") or "",
                            "poster": votes[top_id][0].get("poster_path") or "",
                            "original_title": votes[top_id][0].get("original_title") or "", "score": 0}]
    # 同一目录内的同名目标会互相覆盖/冲突，必须在预览阶段阻止批量提交。
    target_groups = {}
    for proposal in proposals:
        if proposal["status"] == "ready":
            key = (proposal["path"].casefold(), proposal["new_name"].casefold())
            target_groups.setdefault(key, []).append(proposal)
    for same_target in target_groups.values():
        if len(same_target) > 1:
            for proposal in same_target:
                proposal["status"] = "error"
                proposal["error"] = "同一目录有多个视频将变成同名文件，请分别处理或手动修改"
                proposal["low_confidence"] = True
    source_by_fid = {str((x or {}).get("fid") or ""): x for x in files if isinstance(x, dict)}
    for proposal in proposals:
        source = source_by_fid.get(str(proposal.get("fid") or ""), {})
        proposal["size"] = int(source.get("size") or source.get("s") or 0)
        proposal["sha"] = str(source.get("sha") or source.get("sha1") or "").upper()
    return {"state": 1, "items": proposals, "total": len(proposals),
            "ready": sum(1 for p in proposals if p["status"] == "ready")}


def _is_transient_network_error(exc):
    text = str(exc or "").casefold()
    return any(marker in text for marker in (
        "eof occurred", "timed out", "timeout", "connection reset",
        "remote end closed", "temporarily unavailable", "network is unreachable",
        "connection aborted", "connection refused", "ssl"))


# 握手卡死时，首次尝试用较短超时快速失败再重试；最后一次仍用完整超时，
# 避免真正的大目录分页被误杀。
ATTEMPT_TIMEOUT_STEPS = (15, 20)
SLOW_REQUEST_SECONDS = 3.0  # 单个 115 请求超过该耗时会写入诊断日志


def _attempt_timeout(timeout, attempt, retries):
    """阶梯超时：先短后长，最后一次用完整上限。

    握手卡死时前几次快速失败重试；真正的慢响应（大目录分页）第二次就有
    20 秒，最后一次仍是完整超时；遇到握手卡死可以更快转入下一次请求。
    """
    timeout = int(timeout)
    if retries and attempt < retries and attempt < len(ATTEMPT_TIMEOUT_STEPS):
        return min(timeout, ATTEMPT_TIMEOUT_STEPS[attempt])
    return timeout


def _115_raw_with_retry(url, cookie, timeout=60, stage="115 请求", retries=2):
    """读取115原始响应；目录列表等透传接口遇到瞬时断线时由后端重试。"""
    retries = max(0, min(int(retries), 3))
    for attempt in range(retries + 1):
        try:
            return fetch(url, timeout=_attempt_timeout(timeout, attempt, retries),
                         cookie=cookie, extra_headers=WEB_UA)
        except Exception as exc:
            if attempt >= retries or not _is_transient_network_error(exc):
                if _is_transient_network_error(exc):
                    raise ValueError("%s：网络连接连续中断%d次，请检查网络后重试" %
                                     (stage, attempt + 1))
                raise ValueError("%s：%s" % (stage, type(exc).__name__))
            delay = (1.5, 3.0, 6.0)[attempt]
            _record_diagnostic("warning", "115-network", "%s连接中断，%s秒后重试" %
                               (stage, delay), {"attempt": attempt + 1})
            if SERVER_STOPPING.wait(delay):
                raise RuntimeError("backend stopping")


class _115MutationRejected(ValueError):
    """115 明确拒绝写请求。传输中断或无法解析的响应不属于此类。"""


def _115_json(url, cookie, form=None, timeout=60, stage="115 请求", retries=None):
    """读取115 JSON；GET类请求遇到瞬时网络故障自动重试，写操作由上层核对状态后重试。"""
    data = urlencode(form).encode("utf-8") if form is not None else None
    retries = (2 if form is None else 0) if retries is None else max(0, min(int(retries), 3))
    scan_job_id = getattr(SCAN_JOB_CONTEXT, "job_id", "")
    for attempt in range(retries + 1):
        if scan_job_id:
            with SCAN_JOB_LOCK:
                job = SCAN_JOBS.get(scan_job_id)
                if job:
                    job.update({
                        "request_attempt": attempt + 1,
                        "request_total_attempts": retries + 1,
                        "request_timeout": timeout,
                        "request_started_at": time.time(),
                        "request_path": getattr(SCAN_JOB_CONTEXT, "path", ""),
                        "request_cid": getattr(SCAN_JOB_CONTEXT, "cid", ""),
                        "scan_detail": "%s（目录 ID %s）：115 请求第 %d/%d 次，单次等待上限 %d 秒" %
                            (getattr(SCAN_JOB_CONTEXT, "path", "") or stage,
                             getattr(SCAN_JOB_CONTEXT, "cid", ""), attempt + 1, retries + 1,
                             _attempt_timeout(timeout, attempt, retries)),
                        "updated_at": time.time()})
        _req_started = time.monotonic()
        try:
            body, _ = fetch(url, data, timeout=_attempt_timeout(timeout, attempt, retries), cookie=cookie, extra_headers=WEB_UA)
            _req_elapsed = time.monotonic() - _req_started
            if _req_elapsed >= SLOW_REQUEST_SECONDS:
                _record_diagnostic("info", "115-slow", "115 请求较慢：%s" % stage,
                                   {"seconds": round(_req_elapsed, 1), "attempt": attempt + 1})
            result = json.loads(body.decode("utf-8"))
            if not isinstance(result, dict) or not result.get("state"):
                explicit_rejection = (isinstance(result, dict) and
                                      result.get("state") in (False, 0))
                result = result if isinstance(result, dict) else {}
                message = next((result.get(key) for key in
                                ("message", "error_msg", "msg", "error", "errno")
                                if result.get(key) not in (None, "")), "115 返回失败")
                code = next((result.get(key) for key in ("code", "errNo", "errno")
                             if result.get(key) not in (None, "", 0, "0")), None)
                if code is not None and str(code) not in str(message):
                    message = "%s（错误码 %s）" % (message, code)
                if form is not None and explicit_rejection:
                    raise _115MutationRejected(str(message)[:180])
                raise ValueError(str(message)[:180])
            return result
        except Exception as exc:
            reason = _scrub_diagnostic_text(str(exc), 180) or type(exc).__name__
            if attempt >= retries or not _is_transient_network_error(exc):
                failure = "%s失败：%s" % (stage, reason)
                if scan_job_id:
                    _scan_job_network_update(
                        detail="目录读取最终失败：%s（%s）" % (stage, reason),
                        event="目录读取最终失败：%s；原因：%s" % (stage, reason), level="error")
                    _record_diagnostic("error", "115-network", failure,
                        {"cid": getattr(SCAN_JOB_CONTEXT, "cid", ""),
                         "path": getattr(SCAN_JOB_CONTEXT, "path", ""),
                         "attempt": attempt + 1, "timeout_seconds": timeout})
                if isinstance(exc, _115MutationRejected) and attempt == 0:
                    raise _115MutationRejected(failure[:240]) from exc
                raise ValueError(failure[:240]) from exc
            delay = (1.5, 3.0, 6.0)[attempt]
            retry_message = ("%s连接中断：%s；%s秒后开始第%d/%d次请求" %
                             (stage, reason, delay, attempt + 2, retries + 1))
            if scan_job_id:
                _scan_job_network_update(
                    detail="目录连接中断，%s秒后重试（%d/%d）：%s" %
                           (delay, attempt + 1, retries, reason),
                    event=retry_message, level="warning")
            _record_diagnostic("warning", "115-network", retry_message,
                {"delay_seconds": delay, "reason": reason, "attempt": attempt + 1,
                 "cid": getattr(SCAN_JOB_CONTEXT, "cid", "") if scan_job_id else "",
                 "path": getattr(SCAN_JOB_CONTEXT, "path", "") if scan_job_id else ""})
            if SERVER_STOPPING.wait(delay):
                raise RuntimeError("backend stopping")


def _run_115_mutation(stage, action, verify=None, retries=2):
    """写操作仅在复核尚未完成后重试，避免响应丢失导致重复改名或移动。"""
    retries = max(0, min(int(retries), 3))
    for attempt in range(retries + 1):
        try:
            return action()
        except _115MutationRejected as exc:
            if attempt == 0:
                raise
            # 后一次被拒绝，不能证明前一次中断的请求没有执行。
            raise ValueError("%s结果未确认：%s" % (stage, str(exc)[:160])) from exc
        except Exception as exc:
            if not _is_transient_network_error(exc):
                raise ValueError("%s失败：%s" % (stage, str(exc)[:180]))
            if verify:
                try:
                    if verify():
                        _record_diagnostic("info", "115-network", "%s响应中断，但复核确认操作已完成" % stage)
                        return {"state": 1, "verified_after_error": True}
                except Exception as _e:
                    _swallow("_run_115_mutation:9", _e)
            if attempt >= retries:
                raise ValueError("%s失败：SSL连接连续中断%d次（%s）" %
                                 (stage, attempt + 1, str(exc)[:140]))
            delay = (1.5, 3.0, 6.0)[attempt]
            _record_diagnostic("warning", "115-network", "%s连接中断，%s秒后重试" %
                               (stage, delay), {"attempt": attempt + 1})
            if SERVER_STOPPING.wait(delay):
                raise RuntimeError("backend stopping")


def _batch_rename_115(cookie, entries, batch_size=100):
    """合并重命名并逐项复核。返回 {fid: ""成功 | 失败原因}。
    115 的 batch_rename 返回 state=true 不代表每一项都成功，所以每批提交后
    重新列目录，按 fid 核对名称；响应丢失时也据此判断，避免盲目重试造成重复改名。"""
    entries = [x for x in entries if x.get("fid") and x.get("new_name") and
               x.get("new_name") != x.get("original")]
    outcome = {}

    def current_names(chunk):
        names = {}
        cids = list(dict.fromkeys(str(x.get("source_cid") or "") for x in chunk
                                  if re.fullmatch(r"\d{1,20}", str(x.get("source_cid") or ""))))
        for cid in cids:
            for entry in _list_115_dir(cookie, cid, use_cache=False):
                if entry.get("fid") is not None:
                    names[str(entry["fid"])] = str(entry.get("n") or entry.get("name") or "")
        return names

    for start in range(0, len(entries), batch_size):
        chunk = entries[start:start + batch_size]
        form = {"files_new_name[%s]" % x["fid"]: x["new_name"] for x in chunk}
        has_source = all(re.fullmatch(r"\d{1,20}", str(x.get("source_cid") or "")) for x in chunk)

        def all_done():
            now = current_names(chunk)
            return all(now.get(str(x["fid"])) == x["new_name"] for x in chunk)

        try:
            _run_115_mutation(
                "批量重命名",
                lambda: _115_json("https://webapi.115.com/files/batch_rename", cookie, form,
                                  timeout=45, stage="批量重命名"),
                verify=all_done if has_source else None, retries=2)
        except Exception as exc:
            for x in chunk:
                outcome[str(x["fid"])] = str(exc)[:140] or "批量重命名失败"
            continue
        if not has_source:
            # 缺少来源目录无法复核：保持旧行为（信任 115 的整体 state）。
            for x in chunk:
                outcome[str(x["fid"])] = ""
            continue
        try:
            now = current_names(chunk)
        except Exception as exc:
            # 复核本身失败：不能断言成功，也不能断言失败，明确告诉用户去核对。
            for x in chunk:
                outcome[str(x["fid"])] = "115 已受理，但无法复核结果：" + str(exc)[:80]
            continue
        for x in chunk:
            fid, want = str(x["fid"]), x["new_name"]
            got = now.get(fid)
            if got == want:
                outcome[fid] = ""
            elif got is None:
                outcome[fid] = "改名后在来源目录中找不到该文件，请到 115 核对"
            else:
                outcome[fid] = "115 未应用新名称（当前仍为：%s）" % got[:60]
    return outcome


def send_task_notification(config, title, content, stage="", url="", notice_id=""):
    """发送任务通知；仅允许 WxPusher 或企业微信机器人固定官方入口。"""
    config = config if isinstance(config, dict) else {}
    if config.get("enabled") is False:
        return {"state": 1, "skipped": True}
    provider = str(config.get("provider") or "").strip().lower()
    if provider == "system":
        _sys_title = str(title or "115 智能托管")[:100]
        _sys_body = str(content or "")[:600]
        _sys_stage = stage if stage in ("start", "progress", "success", "error", "attention", "test") else "success"
        _sys_rec = {"id": notice_id or ("S%d" % int(time.time() * 1000)), "t": time.time(),
                    "title": _sys_title, "body": _sys_body, "stage": _sys_stage}
        with SYSTEM_NOTIFY_LOCK:
            try:
                with open(SYSTEM_NOTIFY_FILE, "a", encoding="utf-8") as _f:
                    _f.write(json.dumps(_sys_rec, ensure_ascii=False) + "\n")
            except OSError as _exc:
                raise ValueError("系统通知队列写入失败：" + str(_exc)[:100])
        return {"state": 1, "provider": "system", "response": {"queued": True}}
    if config.get("external_details") is not True:
        title = "115 智能托管"
        content = {"start": "任务已开始", "progress": "任务进行中", "success": "任务已完成",
                   "error": "任务出现错误", "attention": "任务需要确认", "test": "测试通知"}.get(
                       stage, "有新的任务通知")
        url = ""
    title = str(title or "115 智能托管")[:100]
    content = str(content or "")[:38000]
    prefix = {"start": "🚀", "progress": "⏳", "success": "✅", "error": "❌",
              "attention": "⚠️"}.get(stage, "🔔")
    footer = "\n\n---\n通知编号：%s" % notice_id if notice_id else ""
    rich_content = "## %s %s\n\n%s%s" % (prefix, title, content, footer)
    if provider == "spt":
        spt = str(config.get("spt") or "").strip()
        if not re.fullmatch(r"SPT_[A-Za-z0-9_-]{6,}", spt):
            raise ValueError("WxPusher SPT 格式不正确")
        payload = {"content": rich_content, "summary": (prefix + " " + title)[:100],
                   "contentType": 3, "spt": spt}
        if url:
            payload["url"] = str(url)[:1000]
        body, _ = fetch("https://wxpusher.zjiecode.com/api/send/message/simple-push",
                        json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=20,
                        throttle=False,
                        extra_headers={"Content-Type": "application/json", "User-Agent": "115-TMDB/1.0"})
        result = json.loads(body.decode("utf-8", "replace"))
        if int(result.get("code") or 0) != 1000:
            raise ValueError(str(result.get("msg") or "WxPusher SPT 推送失败")[:120])
        return {"state": 1, "provider": provider, "response": result}
    if provider == "wxpusher":
        token = str(config.get("app_token") or "").strip()
        uid = str(config.get("uid") or "").strip()
        if not re.fullmatch(r"AT_[A-Za-z0-9_-]{6,}", token) or not re.fullmatch(
                r"UID_[A-Za-z0-9_-]{4,}", uid):
            raise ValueError("WxPusher AppToken 或 UID 格式不正确")
        payload = {"appToken": token, "content": rich_content,
                   "summary": (prefix + " " + title)[:100], "contentType": 3, "uids": [uid]}
        if url:
            payload["url"] = str(url)[:1000]
        body, _ = fetch("https://wxpusher.zjiecode.com/api/send/message",
                        json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=20,
                        throttle=False,
                        extra_headers={"Content-Type": "application/json", "User-Agent": "115-TMDB/1.0"})
        result = json.loads(body.decode("utf-8", "replace"))
        if int(result.get("code") or 0) != 1000:
            raise ValueError(str(result.get("msg") or "WxPusher 推送失败")[:120])
        data = result.get("data") or []
        first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        return {"state": 1, "provider": provider,
                "send_record_id": first.get("sendRecordId") or result.get("sendRecordId"),
                "message_content_id": first.get("messageContentId") or result.get("messageContentId"),
                "response": result}
    if provider == "wecom":
        webhook = str(config.get("webhook") or "").strip()
        parsed = urlparse(webhook)
        if (parsed.scheme != "https" or parsed.hostname != "qyapi.weixin.qq.com" or
                parsed.path != "/cgi-bin/webhook/send" or not re.fullmatch(
                    r"[0-9a-fA-F-]{20,80}", (parse_qs(parsed.query).get("key") or [""])[0])):
            raise ValueError("企业微信机器人 Webhook 格式不正确")
        # 企业微信上限是 4096 字节（不是字符）：中文每字 3 字节，按字符切会超限被拒。
        # 先按字节安全截断（留余量给省略号），并把末尾的通知编号单独保留。
        content_text = str(rich_content)
        tail = ""
        tail_match = re.search(r"\n[^\n]*通知编号[^\n]*$", content_text)
        if tail_match:
            tail = tail_match.group(0)
            content_text = content_text[:tail_match.start()]
        budget = 4000 - len(tail.encode("utf-8")) - 6
        encoded = content_text.encode("utf-8")
        if len(encoded) > budget:
            content_text = encoded[:max(0, budget)].decode("utf-8", "ignore") + "…"
        payload = {"msgtype": "markdown", "markdown": {"content": content_text + tail}}
        body, _ = fetch(webhook, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        timeout=20, throttle=False,
                        extra_headers={"Content-Type": "application/json",
                                       "User-Agent": "115-TMDB/1.0"})
        result = json.loads(body.decode("utf-8", "replace"))
        if int(result.get("errcode") or 0) != 0:
            raise ValueError(str(result.get("errmsg") or "企业微信推送失败")[:120])
        return {"state": 1, "provider": provider, "response": result}
    raise ValueError("请选择系统通知、SPT、WxPusher 标准推送或企业微信机器人")


def _notify_quietly(config, title, content, stage=""):
    try:
        # 自动任务可能持有旧通知开关；只把旧配置作为无后端配置时的兜底，
        # 正常情况始终使用用户刚保存的最新通知设置。
        saved = _load_notify_config()
        notify = saved if saved else _resolved_notify_config((config or {}).get("notify") or {})
        if notify.get("enabled"):
            return queue_notification(notify, title, content, stage, "auto_task", "")
    except Exception as exc:
        return {"state": 0, "message": str(exc)[:140]}
    return {"state": 1, "skipped": True}


# ==================== 媒体库刷新通知（整批任务完成后触发） ====================

MEDIA_HOOK_DEFAULT = {
    "enabled": False, "url": "", "token": "", "drive": "", "mount_prefix": "",
    "notify_result": True, "max_paths": 20
}


def _load_media_hook_config():
    try:
        data = _read_private_config(MEDIA_HOOK_CONFIG_FILE)
        return dict(MEDIA_HOOK_DEFAULT, **data) if isinstance(data, dict) else dict(MEDIA_HOOK_DEFAULT)
    except (OSError, ValueError):
        return dict(MEDIA_HOOK_DEFAULT)


def _save_media_hook_config(config):
    with _secret_config_lock(MEDIA_HOOK_CONFIG_FILE):
        return _save_media_hook_config_locked(config)


def _save_media_hook_config_locked(config):
    config = config if isinstance(config, dict) else {}
    current = _load_media_hook_config()
    saved = dict(current)
    saved["enabled"] = bool(config.get("enabled"))
    saved["notify_result"] = config.get("notify_result") is not False
    for key in ("url", "token", "drive", "mount_prefix"):
        value = config.get(key)
        if value is None:
            continue
        value = str(value).strip()
        # 掩码回传（••••）表示未修改，保留原值
        if key == "token" and ("\u2022" in value or "•" in value):
            continue
        saved[key] = value[:500]
    try:
        saved["max_paths"] = max(1, min(50, int(config.get("max_paths") or current.get("max_paths") or 20)))
    except Exception:
        saved["max_paths"] = 20
    url = str(saved.get("url") or "").strip()
    if url and not _external_https(url):
        raise ValueError("媒体库刷新地址必须使用 HTTPS，且网址不能包含账号或密码")
    _write_private_config(MEDIA_HOOK_CONFIG_FILE, saved)
    return saved


def _masked_media_hook_config():
    config = _load_media_hook_config()
    config = dict(config)
    if config.get("token"):
        config["token"] = "••••••" + str(config["token"])[-4:]
    config["configured"] = bool(_load_media_hook_config().get("url"))
    return config


def _hook_path(path, mount_prefix=""):
    """把 115 网盘内的目录路径转成媒体库可识别的路径（可选挂载前缀）。"""
    path = "/" + str(path or "").strip().strip("/")
    prefix = str(mount_prefix or "").strip().rstrip("/")
    if prefix and not path.startswith(prefix + "/"):
        path = prefix + path
    return re.sub(r"/{2,}", "/", path) or "/"


def _dedupe_parent_paths(paths, limit=20):
    """去重并丢弃已被父目录覆盖的子目录，减少刷新请求数。"""
    clean = []
    for item in paths:
        item = "/" + str(item or "").strip().strip("/")
        if item and item != "/" and item not in clean:
            clean.append(item)
    clean.sort(key=len)
    kept = []
    for item in clean:
        if any(item == k or item.startswith(k + "/") for k in kept):
            continue
        kept.append(item)
    return kept[:max(1, int(limit or 20))]


def _collapse_refresh_paths(paths, limit=20, roots=None):
    """目录太多时逐层向上收敛，而不是截断丢弃，保证整批资源都会被扫到。

    同一父目录下有 3 个及以上新目录就改发父目录；仍然超过上限时退回媒体库根目录。
    """
    kept = _dedupe_parent_paths(paths, 500)
    for _ in range(6):
        if len(kept) <= limit:
            return kept
        groups = {}
        for item in kept:
            groups.setdefault(os.path.dirname(item) or "/", []).append(item)
        merged = []
        for parent, children in groups.items():
            if len(children) >= 3 and parent not in ("", "/"):
                merged.append(parent)
            else:
                merged.extend(children)
        merged = _dedupe_parent_paths(merged, 500)
        if merged == kept:
            break
        kept = merged
    if len(kept) > limit:
        root_paths = _dedupe_parent_paths(
            [x for x in (roots or []) if str(x or "").strip()], limit)
        if root_paths and all(
                any(x == r or x.startswith(r + "/") for r in root_paths) for x in kept):
            return root_paths
    return kept[:limit]


def collect_refresh_paths(result, base_paths=None, limit=20):
    """从一批整理/重命名结果里收集需要媒体库刷新的目标目录。"""
    base_paths = base_paths or {}
    raw = []
    for entry in (result or {}).get("results") or []:
        if not isinstance(entry, dict) or not entry.get("state"):
            continue
        full = str(entry.get("destination_path") or "")
        if not full:
            relative = str(entry.get("destination_relative") or "")
            media_type = entry.get("media_type") or ""
            base = (base_paths.get("movie_path") if media_type == "movie" else
                    (base_paths.get("anime_path") or base_paths.get("tv_path")
                     if media_type == "anime" else base_paths.get("tv_path")))
            if relative and base:
                full = str(base).rstrip("/") + "/" + relative.lstrip("/")
        if not full:
            # 仅重命名未移动：刷新原目录
            full = str(entry.get("source_path") or "") + "/" + str(entry.get("new_name") or "")
        directory = os.path.dirname(full.rstrip("/"))
        if directory:
            raw.append(directory)
    roots = [str((base_paths or {}).get(k) or "").rstrip("/")
             for k in ("movie_path", "tv_path", "anime_path")]
    return _collapse_refresh_paths(raw, limit, roots)


def trigger_media_refresh(paths, config=None):
    """整批任务完成后，通知媒体库对目标目录做增量扫描识别。"""
    config = dict(_load_media_hook_config(), **(config or {}))
    if not config.get("enabled"):
        return {"state": 1, "skipped": True, "message": "媒体库刷新未开启"}
    url = str(config.get("url") or "").strip()
    if not url:
        return {"state": 0, "message": "未配置媒体库刷新地址"}
    if not _external_https(url):
        return {"state": 0, "message": "媒体库刷新必须使用 HTTPS，请更新旧设置"}
    targets = _collapse_refresh_paths(
        [_hook_path(x, config.get("mount_prefix")) for x in (paths or [])],
        config.get("max_paths") or 20)
    if not targets:
        return {"state": 1, "skipped": True, "message": "本批没有需要刷新的目录", "paths": []}
    token = str(config.get("token") or "").strip()
    drive = str(config.get("drive") or "").strip()
    headers = {"Content-Type": "application/json", "User-Agent": "115-TMDB/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    def _send_one(target):
        payload = {"path": target}
        if drive:
            payload["drive"] = drive
        last_error = ""
        for attempt in range(2):
            try:
                body, _ = fetch(url, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                timeout=20, extra_headers=headers, throttle=False, opener=_OPEN_EXTERNAL)
                text = body.decode("utf-8", "replace")[:300]
                try:
                    data = json.loads(text)
                except Exception:
                    data = {}
                if isinstance(data, dict) and (data.get("code") not in (None, 0, 200)
                                               or data.get("state") is False):
                    raise ValueError(str(data.get("message") or data.get("msg") or text)[:160])
                return {"path": target, "state": 1, "response": text}
            except Exception as exc:
                last_error = _scrub_diagnostic_text(exc)[:200] or type(exc).__name__
                if attempt == 0:
                    time.sleep(2)
        return {"path": target, "state": 0, "message": last_error}

    # 媒体库不是 115，不受 115 限速约束；多个目录并发通知，结果顺序与 targets 一致。
    started = time.monotonic()
    if len(targets) > 1:
        with ThreadPoolExecutor(max_workers=min(3, len(targets))) as pool:
            results = list(pool.map(_send_one, targets))
    else:
        results = [_send_one(targets[0])]
    ok = sum(1 for x in results if x.get("state"))
    summary = "媒体库刷新：成功 %d/%d 个目录" % (ok, len(targets))
    _record_diagnostic("info" if ok == len(targets) else "warning", "media_hook", summary,
                       {"paths": targets, "seconds": round(time.monotonic() - started, 1)})
    return {"state": 1 if ok else 0, "sent": ok, "total": len(targets),
            "paths": targets, "results": results, "message": summary}


def media_refresh_after_batch(result, base_paths=None, source="manual", max_wait=45):
    """整批任务完成后的统一入口。媒体库通知放到后台线程，最多等 max_wait 秒，
    媒体库服务器/DNS 卡死时不再拖住整个整理任务（否则页面一直停在"整理执行"）。"""
    box = {}
    def _run():
        box["hook"] = _media_refresh_after_batch_impl(result, base_paths, source)
    t = threading.Thread(target=_run, daemon=True, name="media-refresh")
    t.start()
    t.join(max_wait)
    if t.is_alive():
        _record_diagnostic("warning", "media_hook",
                           "媒体库刷新超过%d秒未返回，已转入后台继续，不再阻塞整理任务" % max_wait)
        return {"state": 0, "message": "媒体库刷新仍在后台进行"}
    return box.get("hook")


def _media_refresh_after_batch_impl(result, base_paths=None, source="manual"):
    try:
        config = _load_media_hook_config()
        if not config.get("enabled") or not (result or {}).get("results"):
            return None
        paths = collect_refresh_paths(result, base_paths, config.get("max_paths") or 20)
        if not paths:
            return None
        hook = trigger_media_refresh(paths, config)
        if isinstance(result, dict):
            result["media_refresh"] = hook
        if config.get("notify_result") is not False:
            lines = ["本批任务已完成，已通知媒体库刷新识别以下目录：", ""]
            lines += ["- " + x for x in (hook.get("paths") or [])]
            failed = [x for x in (hook.get("results") or []) if not x.get("state")]
            if failed:
                lines += ["", "刷新失败："] + ["- %s：%s" % (x.get("path"), x.get("message"))
                                               for x in failed]
            _notify_quietly(None, "媒体库刷新（%s）" % source, "\n".join(lines),
                            "success" if not failed else "error")
        return hook
    except Exception as exc:
        _record_diagnostic("warning", "media_hook",
                           "媒体库刷新失败：" + _scrub_diagnostic_text(exc)[:200])
        return {"state": 0, "message": _scrub_diagnostic_text(exc)[:200]}


def _task_notification_content(result, max_chars=3800):
    """把任务结果整理成一条可读的详细通知，并为微信长度限制安全截断。"""
    result = result if isinstance(result, dict) else {}
    if result.get("cancelled"):
        return "任务已被手动取消。\n\n%s" % str(
            result.get("message") or "已停止执行")[:1000]
    if not result.get("state"):
        return "任务执行失败。\n\n❌ 失败原因\n%s" % str(
            result.get("message") or "未知错误")[:1000]
    summary = ("扫描 %(scanned)s 个，成功 %(success)s 个，失败 %(failed)s 个；"
               "重命名 %(renamed)s 个，移动 %(moved)s 个。" % {
                   "scanned": result.get("scanned", 0),
                   "success": result.get("success", 0),
                   "failed": result.get("failed", 0),
                   "renamed": result.get("renamed", 0),
                   "moved": result.get("moved", 0)})
    if int(result.get("auto_retry_attempted") or 0):
        summary += ("\n首次成功 %d 个；网络失败自动重试成功 %d 个，重试后仍失败 %d 个。" % (
            int(result.get("initial_success") or 0),
            int(result.get("auto_retry_success") or 0),
            int(result.get("auto_retry_failed") or 0)))
    if int(result.get("job_retry_attempted") or 0):
        summary += "\n任务扫描阶段曾因网络中断，已自动补跑成功。"
    if result.get("duration_seconds") is not None:
        summary += "\n总耗时：%.1f 秒。" % float(result.get("duration_seconds") or 0)
    events = []
    for entry in result.get("results") or []:
        if not isinstance(entry, dict):
            continue
        original = str(entry.get("original") or "文件 ID：%s" % entry.get("fid", "未知"))
        source_dir = str(entry.get("source_path") or "/").rstrip("/")
        source = (source_dir + "/" + original) if source_dir else "/" + original
        if not entry.get("state"):
            events.append("❌ 处理失败\n%s\n原因：%s" % (
                source, str(entry.get("message") or "未知错误")))
            continue
        for folder in entry.get("folder_events") or []:
            action = "创建" if folder.get("created") else "复用"
            kind = "季文件夹" if folder.get("kind") == "season_folder" else "媒体文件夹"
            events.append("✅ %s%s\n%s（目录 ID：%s）" % (
                action, kind, folder.get("name") or "未命名", folder.get("cid") or ""))
        new_name = str(entry.get("new_name") or original)
        if new_name != original:
            events.append("✅ 重命名视频\n%s → %s" % (original, new_name))
        if entry.get("destination_relative"):
            target = str(entry.get("destination_path") or ("目标目录 ID：%s/%s" % (
                entry.get("target_cid") or "未知", entry.get("destination_relative"))))
            events.append("✅ 分类移动\n%s → %s" % (source, target))
        for subtitle in entry.get("subtitle_results") or []:
            old_sub = str(subtitle.get("original") or "字幕文件")
            new_sub = str(subtitle.get("new_name") or old_sub)
            detail = old_sub + ((" → " + new_sub) if new_sub != old_sub else "")
            if subtitle.get("state"):
                events.append("✅ 整理字幕\n" + detail)
            else:
                events.append("❌ 字幕处理失败\n%s\n原因：%s" % (
                    detail, subtitle.get("message") or "未知错误"))
    for cleanup in result.get("cleanup") or []:
        path = str(cleanup.get("path") or cleanup.get("name") or "未知文件夹")
        if cleanup.get("state"):
            events.append("✅ 空文件夹移入回收站\n" + path)
        else:
            events.append("❌ 空文件夹清理失败\n%s\n原因：%s" % (
                path, cleanup.get("message") or "未知错误"))
    lines = [summary, "", "具体事件："]
    included = 0
    for event in events:
        candidate = "\n\n".join(lines + [event])
        if len(candidate) > max_chars:
            break
        lines.append(event)
        included += 1
    if not events:
        lines.append(str(result.get("message") or "没有产生文件变更"))
    if included < len(events):
        lines.append("另外还有 %d 条事件，请在状态日志中查看。" % (len(events) - included))
    return "\n\n".join(lines)


def _list_115_dir(cookie, cid, use_cache=True):
    cache = getattr(DIR_CACHE_LOCAL, "items", None)
    cache_key = str(cid)
    if use_cache and isinstance(cache, dict) and cache_key in cache:
        return cache[cache_key]
    offset, items, seen_first = 0, [], set()
    while True:
        qs = urlencode({"aid": 1, "cid": str(cid), "limit": 1150, "offset": offset,
                        "show_dir": 1, "count_folders": 1, "cur": 1, "format": "json"})
        data = _115_json(FILES_API_URL + "?" + qs, cookie,
                         stage="读取目录 %s" % cid)
        page = data.get("data") if isinstance(data.get("data"), list) else []
        if page and seen_first and str((page[0] or {}).get("fid") or (page[0] or {}).get("cid") or "") in seen_first:
            page = []
        items.extend(page)
        count = int(data.get("count") or len(items))
        if _dir_page_done(page, items, count, seen_first, offset):
            if use_cache and isinstance(cache, dict):
                cache[cache_key] = items
            return items
        offset += len(page)


_SIZE_UNIT_MULTIPLIERS = {
    "B": 1, "K": 1024, "KB": 1024, "M": 1024 ** 2, "MB": 1024 ** 2,
    "G": 1024 ** 3, "GB": 1024 ** 3, "T": 1024 ** 4, "TB": 1024 ** 4,
    "P": 1024 ** 5, "PB": 1024 ** 5,
}


def _parse_115_size_value(value):
    """解析 category/get 里的大小字段：有的账号/版本返回原始字节数
    （数字或纯数字字符串），有的返回已经格式化好的人类可读字符串
    （比如 "1.71GB"，跟 115 客户端界面上显示的一样）。两种都要能解析成
    字节数，否则无法判断目录是否变大。返回 None 表示这个值确实解析不了。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if s == "":
        return 0  # 空字符串：115 对空目录常见的表示方式，视为合法的 0
    try:
        return int(s)
    except (TypeError, ValueError):
        pass
    m = re.match(r'^([\d.]+)\s*([A-Za-z]+)$', s)
    if m:
        multiplier = _SIZE_UNIT_MULTIPLIERS.get(m.group(2).upper())
        if multiplier is not None:
            try:
                return int(float(m.group(1)) * multiplier)
            except (TypeError, ValueError):
                return None
    return None


def _get_115_dir_size(cookie, cid):
    """轻量查询目录（含子目录）总大小，用于“监听有没有新文件写入”，
    不做完整列目录（比 _list_115_dir 省请求、也更快）。
    115 category/get 在不同账号/客户端版本下返回的字段名、以及字段的
    值格式（原始字节数 vs. 已格式化的 "1.71GB" 这种字符串）都可能不同，
    这里做多字段 + 多格式兜底；如果全部解析不了，记一条诊断日志（带上
    原始值）方便对照实际响应调整。
    """
    qs = urlencode({"cid": str(cid), "aid": 1})
    data = _115_json("https://webapi.115.com/category/get?" + qs, cookie,
                     stage="读取目录体积 %s" % cid, retries=1)
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(payload, dict):
        return None
    for key in ("size_byte", "size", "total_size"):
        if key not in payload:
            continue
        parsed = _parse_115_size_value(payload.get(key))
        if parsed is not None:
            return parsed
    _record_diagnostic("warning", "dir-watch",
                       "无法从 category/get 响应中解析目录大小，字段名或格式可能与预期不同",
                       {"cid": str(cid),
                        "keys": ",".join(sorted(str(k) for k in payload.keys()))[:200],
                        "size_byte": repr(payload.get("size_byte"))[:40],
                        "size": repr(payload.get("size"))[:40],
                        "total_size": repr(payload.get("total_size"))[:40]})
    return None


def _dir_watch_get_state(cid):
    with ORGANIZER_LOCK, _organizer_db() as db:
        row = db.execute(
            "SELECT last_size,pending_size,stable_rounds FROM dir_watch_state WHERE cid=?",
            (str(cid),)).fetchone()
    if not row:
        return None, None, 0
    pending = row["pending_size"]
    return (int(row["last_size"] or 0), None if pending is None else int(pending),
            int(row["stable_rounds"] or 0))


def _dir_watch_set_state(cid, last_size, pending_size, stable_rounds):
    with ORGANIZER_LOCK, _organizer_db() as db:
        db.execute(
            """INSERT INTO dir_watch_state(cid,last_size,pending_size,stable_rounds,updated_at)
               VALUES (?,?,?,?,?)
               ON CONFLICT(cid) DO UPDATE SET last_size=excluded.last_size,
                   pending_size=excluded.pending_size, stable_rounds=excluded.stable_rounds,
                   updated_at=excluded.updated_at""",
            (str(cid), int(last_size), None if pending_size is None else int(pending_size),
             int(stable_rounds), time.time()))
        db.commit()


def _dir_watch_prune(keep_cids):
    """待整理目录列表变化后，清理已不再监听的目录残留状态（数据卫生，非功能必需）。"""
    keep = [str(x) for x in (keep_cids or []) if str(x)]
    with ORGANIZER_LOCK, _organizer_db() as db:
        if keep:
            placeholders = ",".join("?" * len(keep))
            db.execute("DELETE FROM dir_watch_state WHERE cid NOT IN (%s)" % placeholders, keep)
        else:
            db.execute("DELETE FROM dir_watch_state")
        db.commit()


def _dir_size_watcher():
    """轮询待整理目录的总体积；发现体积增大且之后趋于稳定（写入完成）时触发
    一次整理。跟"定时自动整理"（AUTO_JOB）是否开启完全无关——自己有独立的
    开关和配置（WATCH_JOB），可以单独开、单独跑：
    - 如果"定时自动整理"当前也开着：复用它的调度循环，把 next_run 提前到
      现在（或标记 watch_pending_trigger 等它当前任务跑完），不改动那条
      路径本身的行为；
    - 如果"定时自动整理"没开：自己直接起一个一次性任务线程（跟手动点"立即
      扫描"是同一条执行路径），不依赖 _auto_worker 是否在跑。
    两种情况都通过 AUTO_JOB["running"] 这个共享标记防止和别的任务重叠。

    体积减小（删除，或本程序整理完把文件移出目录）不触发，直接更新基线，
    避免“整理完 → 目录变小 → 又触发一次扫描”的空转循环。

    轮询间隔是“空闲慢、活跃快”两档，而不是恒定频率死等：
    - 平时（所有目录都在基线上，没有检测到写入）用较长的 watch_interval_seconds
      （默认 90 秒），几乎不产生额外请求；
    - 一旦有目录进入“观察中”（体积正在变化、还没稳定），本轮结束后改用更短的
      watch_active_interval_seconds（默认 15 秒）紧盯，直到判定写入完成为止；
    - 判定完成、触发一次之后自动退回慢档。
    这样比固定间隔轮询更省（空闲时几乎不耗请求），也更快（真正有文件在传时
    响应比固定间隔更灵敏）。
    """
    idle_wait = 30
    last_pruned_cids = None
    while not SERVER_STOPPING.is_set() and not DIR_WATCH_STOP.is_set():
        with AUTO_LOCK:
            watch_enabled = bool(WATCH_JOB.get("enabled"))
            config = dict(WATCH_JOB.get("config") or {}) if watch_enabled else {}
        if not watch_enabled:
            last_pruned_cids = None
            if DIR_WATCH_STOP.wait(idle_wait):
                break
            continue
        try:
            interval = max(30, min(int(config.get("watch_interval_seconds") or 90), 1800))
        except (TypeError, ValueError):
            interval = 90
        try:
            active_interval = max(5, min(int(config.get("watch_active_interval_seconds") or 15), interval))
        except (TypeError, ValueError):
            active_interval = min(15, interval)
        try:
            stable_target = max(1, min(int(config.get("watch_stable_rounds") or 2), 5))
        except (TypeError, ValueError):
            stable_target = 2
        cookie = str(config.get("cookie") or "")
        source_cids = [str(x) for x in (config.get("source_cids") or []) if str(x)]
        any_active = False
        # 整理任务会密集读取、改名和移动。此时暂停体积轮询，任务结束后再留
        # 10 秒冷却期，避免监听请求与整理请求争抢同一条115连接。
        with AUTO_LOCK:
            organize_running = bool(AUTO_JOB.get("running"))
        pause_until = WATCH_PAUSE_UNTIL
        if organize_running or ORGANIZE_EXEC_LOCK.locked() or time.time() < pause_until:
            remaining = max(1.0, pause_until - time.time()) if not organize_running else 5.0
            if DIR_WATCH_STOP.wait(min(5.0, remaining)):
                break
            continue
        if source_cids != last_pruned_cids:
            # 待整理目录列表变化（增删）时，清掉不再监听的目录留下的旧状态。
            try:
                _dir_watch_prune(source_cids)
            except Exception as _e:
                _swallow("_dir_size_watcher:10", _e)
            last_pruned_cids = list(source_cids)
        if cookie and source_cids:
            for cid in source_cids:
                if not re.fullmatch(r"\d{1,20}", cid) or (SERVER_STOPPING.is_set() or DIR_WATCH_STOP.is_set()):
                    continue
                try:
                    size = _get_115_dir_size(cookie, cid)
                    if size is None:
                        continue
                    last_size, pending_size, stable_rounds = _dir_watch_get_state(cid)
                    first_seen = last_size is None
                    if first_seen:
                        # 该目录第一次被监听：基线按 0 处理（而不是把现有的积压大小
                        # 直接当基线、静默跳过），这样已经堆积在里面的文件也会被当作
                        # "增大"走一遍下面的观察/稳定判断，不用等到下一次无关的大小
                        # 变化才被处理。防抖（稳定 N 轮才触发）本身已能避免把正在写入
                        # 的半个文件当成完成；触发一次之后基线会照常转为动态基线，
                        # 不会一直固定为 0，不会重新引入"整理完→变小→又触发"的死循环。
                        last_size = 0
                    if pending_size is None:
                        if size > last_size:
                            _dir_watch_set_state(cid, last_size, size, 0)  # 开始观察是否稳定
                            any_active = True
                        elif size != last_size or first_seen:
                            _dir_watch_set_state(cid, size, None, 0)  # 变小，或首次见到就是空目录：直接记录基线
                        continue
                    if size == pending_size:
                        stable_rounds += 1
                        if stable_rounds >= stable_target:
                            triggered_now = False
                            queued_pending = False
                            standalone_config = None
                            with AUTO_LOCK:
                                if AUTO_JOB.get("enabled"):
                                    # 定时自动整理本身也开着：复用它的调度循环。
                                    if AUTO_JOB.get("running"):
                                        # 任务正在跑：不丢弃这次触发，标记待处理，
                                        # 由 _auto_worker 在任务结束后消费。
                                        AUTO_JOB["watch_pending_trigger"] = True
                                        queued_pending = True
                                    else:
                                        AUTO_JOB["next_run"] = time.time()
                                        triggered_now = True
                                elif not AUTO_JOB.get("running"):
                                    # 定时自动整理没开：监听独立触发一次性任务，
                                    # 走跟手动"立即扫描"完全相同的执行路径。
                                    AUTO_JOB["running"] = True
                                    AUTO_JOB["started_at"] = time.time()
                                    standalone_config = dict(config)
                                    triggered_now = True
                                # else：定时任务没开，但恰好有别的任务（比如手动
                                # 扫描）正在跑——这里既没有 _auto_worker 帮忙消费
                                # pending 标记，也不能直接抢跑，所以既不重置基线、
                                # 也不推进 stable_rounds，下一轮轮询会原样重新判断，
                                # 等那个任务结束后自然能顺利触发，不会丢事件。
                            if triggered_now or queued_pending:
                                _dir_watch_set_state(cid, size, None, 0)
                                if standalone_config is not None:
                                    # 目录体积监听独立触发的任务，通知文案与"定时整理
                                    # 任务"保持一致，便于用户区分它不是手动点的立即扫描。
                                    try:
                                        threading.Thread(target=_run_once_worker,
                                                         args=(standalone_config, "定时整理任务"),
                                                         daemon=True).start()
                                    except Exception:
                                        with AUTO_LOCK:
                                            AUTO_JOB["running"] = False
                                            AUTO_JOB["started_at"] = None
                                        raise
                                _record_diagnostic("info", "dir-watch",
                                    "监测到目录体积增大且已稳定，%s" %
                                    ("提前触发一次整理" if triggered_now else "已标记为待处理（当前有任务在运行）"),
                                    {"cid": cid, "size_byte": size})
                            else:
                                # 有别的任务占着 running，先原样保留、不推进，
                                # 下一轮快速重试（active 档），等它让开就能触发。
                                _dir_watch_set_state(cid, last_size, pending_size, stable_rounds - 1)
                                any_active = True
                        else:
                            _dir_watch_set_state(cid, last_size, pending_size, stable_rounds)
                            any_active = True
                    elif size > pending_size:
                        _dir_watch_set_state(cid, last_size, size, 0)  # 还在继续写入，重新计时
                        any_active = True
                    else:
                        _dir_watch_set_state(cid, size, None, 0)  # 期间又变小了，放弃本轮观察
                except Exception as exc:
                    _record_diagnostic("warning", "dir-watch",
                                       "目录体积监听出错：%s" % str(exc)[:160], {"cid": cid})
        if DIR_WATCH_STOP.wait(active_interval if any_active else interval):
            break


def _manual_scan_worker(job_id, cookie, roots, recursive, options):
    """后台并发目录扫描；HTTP 请求立即返回 job_id，前端轮询实时进度。"""
    stats = {"read": 0, "included": 0, "unsupported": 0, "small": 0,
             "iso": 0, "strm": 0, "m2ts": 0, "dot": 0, "sample": 0}
    queue = deque((str(x["cid"]), str(x.get("path") or "/")) for x in roots)
    visited, seen_fids, files = set(), set(), []
    minimum = max(0, int(options.get("min_size_mb") or 0)) * 1024 * 1024

    def load(entry):
        cid, path = entry
        SCAN_JOB_CONTEXT.job_id = job_id
        SCAN_JOB_CONTEXT.cid = cid
        SCAN_JOB_CONTEXT.path = path
        with SCAN_JOB_LOCK:
            job = SCAN_JOBS.get(job_id)
            if job:
                job.update({"current_cid": cid, "current_path": path,
                            "scan_detail": "正在连接 115 并读取目录：%s（目录 ID %s）" % (path, cid),
                            "updated_at": time.time()})
        try:
            return cid, path, _list_115_dir(cookie, cid, use_cache=False)
        finally:
            for key in ("job_id", "cid", "path"):
                if hasattr(SCAN_JOB_CONTEXT, key):
                    delattr(SCAN_JOB_CONTEXT, key)

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            while queue:
                with SCAN_JOB_LOCK:
                    job = SCAN_JOBS.get(job_id)
                    if not job or job.get("cancelled"):
                        raise RuntimeError("__cancel__")
                batch = []
                while queue and len(batch) < 3:
                    entry = queue.popleft()
                    if entry[0] not in visited:
                        visited.add(entry[0]); batch.append(entry)
                if not batch:
                    continue
                futures = [pool.submit(load, entry) for entry in batch]
                for future in as_completed(futures):
                    cid, path, entries = future.result()
                    with SCAN_JOB_LOCK:
                        job = SCAN_JOBS.get(job_id)
                        if job:
                            job.update({"current_cid": cid, "current_path": path,
                                        "scan_detail": "已收到 115 目录响应：%s（%d 个条目），正在筛选" %
                                                       (path, len(entries)),
                                        "request_started_at": 0, "updated_at": time.time()})
                    for item in entries:
                        if item.get("fid") is not None and item.get("n"):
                            name = str(item.get("n") or "")
                            ext = os.path.splitext(name)[1].lower()
                            stats["read"] += 1
                            reason = "included"
                            if ext not in VIDEO_EXTS: reason = "unsupported"
                            elif options.get("skip_dot", True) and name.startswith("."): reason = "dot"
                            elif options.get("skip_sample", True) and re.search(
                                    r"(?:^|[ ._-])(sample|样片)(?:[ ._-]|$)", name, re.I): reason = "sample"
                            elif ext == ".iso" and not options.get("allow_iso", True): reason = "iso"
                            elif ext == ".strm" and not options.get("allow_strm", True): reason = "strm"
                            elif ext == ".m2ts" and not options.get("allow_non_bluray_m2ts", False) and not re.search(
                                    r"(?:^|/)(?:bdmv)(?:/|$)|blu[- ._]?ray", path + "/" + name, re.I): reason = "m2ts"
                            else:
                                size = int(item.get("s") or item.get("size") or 0)
                                if minimum and ext != ".strm" and size and size < minimum: reason = "small"
                            stats[reason] = stats.get(reason, 0) + 1
                            if reason == "included":
                                fid = str(item.get("fid"))
                                if fid not in seen_fids:
                                    seen_fids.add(fid)
                                    files.append({"fid": fid, "name": name, "path": path,
                                                  "size": int(item.get("s") or item.get("size") or 0),
                                                  "sha": str(item.get("sha") or item.get("sha1") or "").upper(),
                                                  "source_cid": cid})
                                    if len(files) > 500:
                                        raise ValueError("筛选后超过 500 个视频，请缩小目录范围或提高最小大小")
                        elif recursive and item.get("cid") is not None and item.get("fid") is None:
                            subpath = path.rstrip("/") + "/" + str(item.get("n") or item.get("cid"))
                            queue.append((str(item.get("cid")), subpath or "/"))
                    with SCAN_JOB_LOCK:
                        job = SCAN_JOBS.get(job_id)
                        if job:
                            job.update({"found": len(files), "dirs_scanned": len(visited),
                                        "queued_dirs": len(queue), "current_path": path,
                                        "stats": dict(stats), "updated_at": time.time()})
        with SCAN_JOB_LOCK:
            job = SCAN_JOBS.get(job_id)
            if job:
                job.update({"status": "done", "files": files, "stats": stats,
                            "found": len(files), "queued_dirs": 0, "updated_at": time.time()})
    except Exception as exc:
        if str(exc) != "__cancel__":
            _record_diagnostic("error", "manual_scan", "手动目录扫描失败：%s" % str(exc)[:200],
                               {"job_id": job_id})
        with SCAN_JOB_LOCK:
            job = SCAN_JOBS.get(job_id)
            if job:
                job.update({"status": "cancelled" if str(exc) == "__cancel__" else "error",
                            "error": "" if str(exc) == "__cancel__" else str(exc)[:300],
                            "scan_detail": "扫描已取消" if str(exc) == "__cancel__" else
                                           "目录扫描失败：" + str(exc)[:240],
                            "updated_at": time.time()})


def _start_manual_scan(params):
    cookie = str(params.get("cookie") or "")
    roots = params.get("roots") or []
    if not cookie or not isinstance(roots, list) or not roots or len(roots) > 50:
        raise ValueError("缺少 CK 或待扫描目录")
    clean_roots = []
    for root in roots:
        cid = str((root or {}).get("cid") or "")
        if not re.fullmatch(r"\d{1,20}", cid):
            raise ValueError("待扫描目录 ID 无效")
        clean_roots.append({"cid": cid, "path": str((root or {}).get("path") or "/")[:1000]})
    job_id = secrets.token_hex(12)
    now = time.time()
    with SCAN_JOB_LOCK:
        # 清理一小时前的历史任务，避免长期开启后端时积累。
        for old_id in [key for key, value in SCAN_JOBS.items()
                       if now - float(value.get("updated_at") or now) > 3600]:
            SCAN_JOBS.pop(old_id, None)
        SCAN_JOBS[job_id] = {"status": "running", "created_at": now, "updated_at": now,
                             "found": 0, "dirs_scanned": 0, "queued_dirs": len(clean_roots),
                             "current_path": clean_roots[0]["path"], "current_cid": clean_roots[0]["cid"],
                             "scan_detail": "准备读取目录：%s（目录 ID %s）" %
                                            (clean_roots[0]["path"], clean_roots[0]["cid"]),
                             "scan_event_seq": 0, "scan_last_event": "",
                             "request_attempt": 0, "request_total_attempts": 0,
                             "request_started_at": 0, "request_timeout": 60,
                             "stats": {}, "cancelled": False}
    threading.Thread(target=_manual_scan_worker,
                     args=(job_id, cookie, clean_roots, bool(params.get("recursive")),
                           params.get("options") if isinstance(params.get("options"), dict) else {}),
                     daemon=True).start()
    return job_id


def run_tmdb_preview(params):
    """TMDB 识别 + 可选目标冲突预检 + 待确认项持久化；同步与后台任务共用。"""
    preview_started = time.monotonic()
    try:
        result = build_tmdb_proposals(params)
    except ValueError as exc:
        if str(exc) != "__cancel__":
            _record_diagnostic("error", "tmdb_preview", "TMDB 扫描请求失败",
                               {"seconds": round(time.monotonic() - preview_started, 2),
                                "reason": str(exc)[:160]})
        raise
    _record_diagnostic("info", "tmdb_preview", "TMDB 识别请求完成",
                       {"files": int(result.get("total") or 0),
                        "errors": sum(1 for x in result.get("items") or []
                                      if x.get("status") == "error"),
                        "seconds": round(time.monotonic() - preview_started, 2)})
    if params.get("target_preflight"):
        check = _target_conflict_check(str(params.get("cookie") or ""),
                                       result.get("items") or [], params, source="manual")
        result.update(check)
    if params.get("persist_attention"):
        result["attention_saved"] = _save_attention_records(
            result.get("items") or [], "manual", _safe_failure_context(params))
    return result


ORGANIZE_JOBS = {}
ORGANIZE_JOB_LOCK = threading.RLock()
ORGANIZE_JOB_KEEP_SECONDS = 3600
ORGANIZE_JOB_KEEP_COUNT = 5


def _run_manual_organize(params, cancel_check=None, progress_cb=None):
    """手动整理的完整流程（校验 → 冲突预检 → 整理 → 通知媒体库），同步接口与后台任务共用。"""
    DIR_CACHE_LOCAL.items = {}
    DIR_CACHE_LOCAL.verified = {}
    cookie = str(params.get("cookie") or "")
    items = params.get("items") or []
    movie_cid = str(params.get("movie_cid") or "")
    tv_cid = str(params.get("tv_cid") or "")
    anime_cid = str(params.get("anime_cid") or "")
    if not cookie or not isinstance(items, list) or not items:
        raise ValueError("缺少 CK 或待整理项目")
    if not re.fullmatch(r"\d{1,20}", movie_cid) or not re.fullmatch(r"\d{1,20}", tv_cid):
        raise ValueError("电影或剧集目标目录无效")
    if anime_cid and not re.fullmatch(r"\d{1,20}", anime_cid):
        raise ValueError("动漫目标目录无效")
    check_params = dict(params)
    check_params["items"] = items
    check = _target_conflict_check(cookie, items, check_params, source="manual_execute")
    if check.get("target_check_error") or check.get("target_conflicts"):
        conflicts = check.get("target_conflicts") or []
        message = check.get("target_check_error") or "目标目录已存在相同资源，整理已暂停"
        return {"state": 1, "success": 0, "failed": len(items), "results": [],
                "conflict_pause": True, "target_check_run_id": check.get("target_check_run_id"),
                "target_check_error": check.get("target_check_error", ""),
                "target_conflicts": conflicts, "message": message}
    # 待整理目录根：空目录清理的保护区与向上清理的边界，永不越过
    keep_cids = params.get("keep_cids")
    if not isinstance(keep_cids, list) or len(keep_cids) > 50:
        keep_cids = []
    keep_cids = [str(c).strip() for c in keep_cids if re.fullmatch(r"\d{1,20}", str(c).strip())]
    result = organize_tmdb_items(
        cookie, items, movie_cid, tv_cid, anime_cid or None,
        params.get("movie_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        params.get("tv_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        params.get("season_folder_template") or DEFAULT_SEASON_FOLDER_TEMPLATE,
        params.get("include_subtitles") is not False,
        keep_cids=keep_cids,
        subtitle_keep_language=params.get("subtitle_keep_language") is not False,
        subtitle_keep_type=params.get("subtitle_keep_type") is not False,
        cancel_check=cancel_check, progress_cb=progress_cb)
    # 整批整理结束后统一通知媒体库刷新对应目标目录（内部有总时限，不会拖住任务）
    media_refresh_after_batch(result, {
        "movie_path": params.get("movie_path") or "",
        "tv_path": params.get("tv_path") or "",
        "anime_path": params.get("anime_path") or ""}, "手动整理")
    return result


def _organize_worker(job_id, params):
    """后台线程：持有整理互斥锁直到结束（锁由 _start_organize_job 抢到后移交）。"""
    def cancelled():
        with ORGANIZE_JOB_LOCK:
            job = ORGANIZE_JOBS.get(job_id)
            return bool(job and job.get("cancelled"))

    def progress(stage, done, total):
        with ORGANIZE_JOB_LOCK:
            job = ORGANIZE_JOBS.get(job_id)
            if job:
                job.update({"stage": stage, "done": int(done), "total": int(total),
                            "updated_at": time.time()})
    try:
        response = _run_manual_organize(params, cancel_check=cancelled, progress_cb=progress)
        with ORGANIZE_JOB_LOCK:
            job = ORGANIZE_JOBS.get(job_id)
            if job:
                job.update({"status": "cancelled" if job.get("cancelled") else "done",
                            "result": response, "stage": "finish", "updated_at": time.time()})
                job["done"] = job.get("total", 0)
    except Exception as exc:
        if not isinstance(exc, ValueError):
            _record_diagnostic("error", "organize_job", "后台整理异常：%s" % type(exc).__name__,
                               {"reason": _scrub_diagnostic_text(exc, 200)})
        with ORGANIZE_JOB_LOCK:
            job = ORGANIZE_JOBS.get(job_id)
            if job:
                job.update({"status": "error", "stage": "finish",
                            "error": _scrub_diagnostic_text(exc)[:300] or type(exc).__name__,
                            "updated_at": time.time()})
    finally:
        ORGANIZE_EXEC_LOCK.release()
        _pause_dir_watcher_after_task()


def _start_organize_job(params):
    items = params.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("缺少 CK 或待整理项目")
    if not ORGANIZE_EXEC_LOCK.acquire(blocking=False):
        with AUTO_LOCK:
            scheduled_running = bool(AUTO_JOB.get("enabled")) and bool(AUTO_JOB.get("running"))
        raise ValueError(("定时整理任务" if scheduled_running else "整理任务（手动立即扫描或目录体积监听触发）")
                         + "正在运行，请等它结束后再执行")
    try:
        job_id = secrets.token_hex(12)
        now = time.time()
        with ORGANIZE_JOB_LOCK:
            finished = sorted((k for k, v in ORGANIZE_JOBS.items() if v.get("status") != "running"),
                              key=lambda k: float(ORGANIZE_JOBS[k].get("updated_at") or 0), reverse=True)
            # 已结束的任务：超过 1 小时的清掉；剩下的最多留最近 ORGANIZE_JOB_KEEP_COUNT 个。
            # 运行中的任务永远不清。撤销记录在 undo_log.json，不依赖这份缓存。
            for rank, old_id in enumerate(finished):
                aged = now - float(ORGANIZE_JOBS[old_id].get("updated_at") or now) > ORGANIZE_JOB_KEEP_SECONDS
                if aged or rank >= ORGANIZE_JOB_KEEP_COUNT:
                    ORGANIZE_JOBS.pop(old_id, None)
            ORGANIZE_JOBS[job_id] = {"status": "running", "created_at": now, "updated_at": now,
                                     "stage": "locate", "done": 0, "total": min(len(items), 500),
                                     "cancelled": False}
        threading.Thread(target=_organize_worker, args=(job_id, params), daemon=True).start()
        return job_id
    except Exception:
        ORGANIZE_EXEC_LOCK.release()
        raise


def _preview_worker(job_id, params):
    PREVIEW_JOB_CONTEXT.job_id = job_id
    try:
        result = run_tmdb_preview(params)
        with PREVIEW_JOB_LOCK:
            job = PREVIEW_JOBS.get(job_id)
            if job:
                job.update({"status": "cancelled" if job.get("cancelled") else "done",
                            "result": result, "done": job.get("total", 0),
                            "updated_at": time.time()})
    except Exception as exc:
        cancelled = str(exc) == "__cancel__"
        if not cancelled and not isinstance(exc, ValueError):
            _record_diagnostic("error", "tmdb_preview", "TMDB 后台识别异常：%s" % type(exc).__name__,
                               {"reason": str(exc)[:200]})
        with PREVIEW_JOB_LOCK:
            job = PREVIEW_JOBS.get(job_id)
            if job:
                job.update({"status": "cancelled" if cancelled else "error",
                            "error": _scrub_diagnostic_text(exc)[:300] or type(exc).__name__,
                            "updated_at": time.time()})
    finally:
        PREVIEW_JOB_CONTEXT.job_id = ""


def _start_preview_job(params):
    files = params.get("files") or []
    if not isinstance(files, list) or not files:
        raise ValueError("没有可识别的视频文件")
    job_id = secrets.token_hex(12)
    now = time.time()
    with PREVIEW_JOB_LOCK:
        for old_id in [key for key, value in PREVIEW_JOBS.items()
                       if value.get("status") != "running" and
                       now - float(value.get("updated_at") or now) > 600]:
            PREVIEW_JOBS.pop(old_id, None)
        # 同一时间只跑一个识别任务，旧任务标记取消，避免 TMDB 请求叠加。
        for value in PREVIEW_JOBS.values():
            if value.get("status") == "running":
                value["cancelled"] = True
        PREVIEW_JOBS[job_id] = {"status": "running", "created_at": now, "updated_at": now,
                                "done": 0, "total": len(files), "current": "",
                                "stage": "tmdb", "cancelled": False}
    threading.Thread(target=_preview_worker, args=(job_id, params), daemon=True).start()
    return job_id


def _locate_115_file(cookie, fid, cids):
    """从指定目录实时核对文件当前位置和名称；不使用本轮旧目录缓存。"""
    fid = str(fid or "")
    for cid in dict.fromkeys(str(x or "") for x in cids if str(x or "")):
        for entry in _list_115_dir(cookie, cid, use_cache=False):
            if str(entry.get("fid") or "") == fid:
                return {"cid": cid, "name": str(entry.get("n") or entry.get("name") or "")}
    return None


SUBTITLE_EXTS = {".srt", ".ass", ".ssa", ".vtt", ".sub", ".sup", ".idx"}


def _sidecar_subtitles(cookie, source_cid, video_name):
    """查找同目录、同主文件名的外挂字幕，并保留语言/版本后缀。"""
    if not re.fullmatch(r"\d{1,20}", str(source_cid or "")):
        return []
    video_stem = os.path.splitext(os.path.basename(str(video_name or "")))[0]
    if not video_stem:
        return []
    prefix = video_stem.casefold()
    matches = []
    for entry in _list_115_dir(cookie, source_cid):
        if entry.get("fid") is None or not entry.get("n"):
            continue
        name = os.path.basename(str(entry.get("n") or ""))
        stem, ext = os.path.splitext(name)
        if ext.lower() not in SUBTITLE_EXTS:
            continue
        folded = stem.casefold()
        if folded == prefix or folded.startswith(prefix + "."):
            matches.append({"fid": str(entry["fid"]), "original": name,
                            "suffix": stem[len(video_stem):], "ext": ext})
    return matches


SUBTITLE_LANGUAGE_TOKENS = {
    "zh", "zho", "chi", "chs", "cht", "zh-cn", "zh-tw", "zh-hans", "zh-hant",
    "cn", "tw", "en", "eng", "es", "spa", "ja", "jpn", "ko", "kor", "fr", "fra",
    "de", "deu", "it", "ita", "pt", "por", "ru", "rus", "ar", "ara", "th", "tha",
    "vi", "vie", "id", "ind", "ms", "msa", "und"
}


def _filtered_subtitle_suffix(suffix, keep_language=True, keep_type=True):
    """按点分段区分语言与类型后缀；未知段按类型处理，默认予以保留。"""
    parts = [part for part in str(suffix or "").lstrip(".").split(".") if part]
    kept = []
    for part in parts:
        is_language = part.casefold().replace("_", "-") in SUBTITLE_LANGUAGE_TOKENS
        if (is_language and keep_language) or (not is_language and keep_type):
            kept.append(part)
    return ("." + ".".join(kept)) if kept else ""


def _rename_sidecars(cookie, source_cid, original_video, new_video, target_cid=None,
                     keep_language=True, keep_type=True, undo_batch_id=None):
    """让字幕跟随视频重命名，并可一起移动；单个字幕失败不影响其它字幕。"""
    new_stem = os.path.splitext(os.path.basename(str(new_video or "")))[0]
    results = []
    try:
        subs = _sidecar_subtitles(cookie, source_cid, original_video)
    except Exception as exc:
        # 视频已经处理完，字幕查找失败只记警告，绝不能让视频被判为失败。
        _record_diagnostic("warning", "subtitle", "查找外挂字幕失败，已跳过",
                           {"reason": _scrub_diagnostic_text(exc, 120)})
        return [{"fid": "", "state": 0, "original": "", "new_name": "",
                 "message": "查找字幕失败：" + str(exc)[:100]}]
    for sub in subs:
        suffix = _filtered_subtitle_suffix(sub["suffix"], keep_language, keep_type)
        new_name = _safe_media_name(new_stem + suffix + sub["ext"])
        fid = sub["fid"]
        need_rename = new_name != sub["original"]
        need_move = target_cid is not None and str(target_cid) != str(source_cid)
        planned = False
        renamed = False
        try:
            if not new_name or len(new_name) > 255:
                raise ValueError("字幕目标文件名无效")
            if undo_batch_id is not None and (need_rename or need_move):
                _undo_batch_add(undo_batch_id, [{
                    "fid": fid, "original": sub["original"], "new_name": new_name,
                    "source_cid": str(source_cid), "target_cid": str(target_cid or source_cid),
                    "partial": "planned",
                }])
                planned = True
            if need_rename:
                _run_115_mutation(
                    "重命名字幕",
                    lambda: _115_json("https://webapi.115.com/files/batch_rename", cookie,
                                      {"files_new_name[%s]" % fid: new_name},
                                      timeout=30, stage="重命名字幕"), retries=2)
                renamed = True
            if need_move:
                _run_115_mutation(
                    "移动字幕",
                    lambda: _115_json("https://webapi.115.com/files/move", cookie,
                                      {"fid[0]": sub["fid"], "pid": str(target_cid)},
                                      timeout=30, stage="移动字幕"), retries=2)
            results.append({"fid": fid, "state": 1, "original": sub["original"],
                            "new_name": new_name, "target_cid": str(target_cid or "")})
            if planned:
                results[-1]["undo_planned"] = True
        except Exception as exc:
            if planned and not renamed and isinstance(exc, _115MutationRejected):
                _undo_batch_retract(undo_batch_id, fid, "planned")
            results.append({"fid": fid, "state": 0, "original": sub["original"],
                            "new_name": new_name, "message": str(exc)[:140]})
    return results


def _scan_115_for_auto(config):
    cookie = config["cookie"]
    # 兼容旧单值字段 source_cid/source_path；新字段 source_cids/source_paths 为列表。
    cids = config.get("source_cids")
    paths = config.get("source_paths")
    queue = []
    if isinstance(cids, list):
        # 空列表 = 用户未配置待整理目录，直接不扫描，绝不回落根目录。
        if not cids:
            return []
        for index, cid in enumerate(cids):
            path = ""
            if isinstance(paths, list) and index < len(paths):
                path = str(paths[index] or "")
            queue.append((str(cid), path or "/"))
    else:
        queue.append((str(config.get("source_cid") or "0"),
                      str(config.get("source_path") or "/")))
    recursive = bool(config.get("recursive"))
    minimum = max(0, int(config.get("min_size_mb") or 0)) * 1024 * 1024
    found, visited, seen_fids = [], set(), set()
    incremental_skipped = 0
    while queue:
        cid, path = queue.pop(0)
        if cid in visited:
            continue
        visited.add(cid)
        _auto_touch("正在扫描待整理目录（已读 %d 个目录，找到 %d 个视频）" % (len(visited), len(found)))
        for item in _list_115_dir(cookie, cid):
            if item.get("fid") is not None and item.get("n"):
                name = str(item["n"])
                ext = os.path.splitext(name)[1].lower()
                size = int(item.get("s") or item.get("size") or 0)
                if ext not in VIDEO_EXTS:
                    continue
                if config.get("skip_dot", True) and name.startswith("."):
                    continue
                if ext == ".iso" and not config.get("allow_iso", True):
                    continue
                if ext == ".strm" and not config.get("allow_strm", True):
                    continue
                if ext == ".m2ts" and not config.get("allow_non_bluray_m2ts", False) and not re.search(
                        r"(?:^|/)(?:bdmv)(?:/|$)|blu[- ._]?ray", path + "/" + name, re.I):
                    continue
                if minimum and ext != ".strm" and size and size < minimum:
                    continue
                if config.get("skip_sample", True) and re.search(r"(?:^|[ ._-])(sample|样片)(?:[ ._-]|$)", name, re.I):
                    continue
                fid = str(item["fid"])
                if fid in seen_fids:
                    continue
                seen_fids.add(fid)
                candidate = {"fid": fid, "name": name, "path": path, "size": size,
                             "time": item.get("te") or item.get("t") or "",
                             "source_cid": str(cid)}
                if config.get("incremental", True) and _file_index_is_done(candidate):
                    incremental_skipped += 1
                    continue
                found.append(candidate)
                if len(found) >= 500:
                    config["_incremental_skipped"] = incremental_skipped
                    return found
            elif recursive and item.get("cid") is not None and item.get("fid") is None:
                subpath = (path.rstrip("/") + "/" + str(item.get("n") or item["cid"])) or "/"
                queue.append((str(item["cid"]), subpath))
    config["_incremental_skipped"] = incremental_skipped
    return found


def _prefetch_source_dirs(cookie, cids, workers=3):
    """受控并发预读多个待整理根目录；结果写入本轮目录快照。"""
    cids = list(dict.fromkeys(str(x) for x in (cids or []) if str(x)))
    if len(cids) < 2:
        return
    cache = getattr(DIR_CACHE_LOCAL, "items", None)
    if not isinstance(cache, dict):
        return
    def load(cid):
        # 子线程没有 thread-local 缓存，返回结果后由主线程统一写入。
        return cid, _list_115_dir(cookie, cid)
    with ThreadPoolExecutor(max_workers=min(max(1, workers), 3)) as pool:
        futures = [pool.submit(load, cid) for cid in cids]
        for future in as_completed(futures):
            cid, items = future.result()
            cache[cid] = items


FOLDER_CACHE_TTL = 86400  # 目录缓存 1 天；目标目录被删除/改动导致移动失败时会立即作废


def _invalidate_folder_cache(cid):
    try:
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("DELETE FROM folder_cache WHERE cid=?", (str(cid),))
            db.commit()
    except Exception as _e:
        _swallow("_invalidate_folder_cache:11", _e)


def _ensure_115_folder(cookie, parent_cid, name, fuzzy=False):
    """确保父目录下存在目标文件夹，返回 (cid, 复用的已有文件夹名或 None)。

    fuzzy=True 时（仅用于带 [tmdbid-ID] 的媒体库文件夹）：
    先按完整名 casefold 精确匹配；若无标记的旧文件夹，再按“片名+年份”模糊匹配
    （年份必须一致，防止 剧名(2011) 与 剧名(2024) 混淆）；都找不到才新建。
    """
    safe = _safe_media_name(name)[:100]
    persistent_key = _cache_hash("folder-v1", parent_cid, safe.casefold(), bool(fuzzy))
    cached = None
    # 旧版用 "unittest" not in sys.modules 判断，在 Pyto 里 unittest 常被预先导入，
    # 会导致持久缓存从不生效（诊断包里 folder_cache 恒为 0）；改为显式环境变量开关。
    use_persistent_cache = (not os.environ.get("P115_NO_FOLDER_CACHE") and
                            FILES_API_URL.rstrip("/") == "https://webapi.115.com/files")
    if use_persistent_cache:
        with ORGANIZER_LOCK, _organizer_db() as db:
            cached = db.execute("SELECT cid,name,updated_at FROM folder_cache WHERE cache_key=?", (persistent_key,)).fetchone()
    if cached and time.time() - float(cached["updated_at"]) < FOLDER_CACHE_TTL:
        # 缓存只能证明"以前存在"：目录可能已被删除、改名或被空目录清理移入回收站。
        # 命中后用一次轻量查询确认它仍然存在，失效就作废缓存并重新定位/创建。
        try:
            _empty, _n, _parent, _p = _folder_stat(cookie, str(cached["cid"]))
            if not _n:
                raise ValueError("目录不存在")
            return str(cached["cid"]), str(cached["name"] or safe)
        except Exception as exc:
            _record_diagnostic("info", "folder-cache",
                               "缓存的目录已失效，重新定位：" + _scrub_diagnostic_text(exc)[:100],
                               {"cid": str(cached["cid"])})
            _invalidate_folder_cache(str(cached["cid"]))
            DIR_CACHE_LOCAL.items = {}
            DIR_CACHE_LOCAL.verified = {}
    existing = [item for item in _list_115_dir(cookie, parent_cid)
                if item.get("fid") is None and item.get("cid") is not None]
    for item in existing:
        if str(item.get("n") or "").casefold() == safe.casefold():
            if use_persistent_cache:
                with ORGANIZER_LOCK, _organizer_db() as db:
                    db.execute("INSERT OR REPLACE INTO folder_cache(cache_key,cid,name,updated_at) VALUES (?,?,?,?)",
                               (persistent_key, str(item["cid"]), str(item.get("n") or safe), time.time()))
                    db.commit()
            return str(item["cid"]), str(item.get("n") or safe)
    if fuzzy and _extract_tmdb_id(safe):
        want_title, want_year = _parse_folder_title_year(safe)
        for item in existing:
            old_name = str(item.get("n") or "")
            if _extract_tmdb_id(old_name):
                continue  # 带标记的文件夹只接受完整名精确匹配
            old_title, old_year = _parse_folder_title_year(old_name)
            if (old_year and want_year and old_year == want_year and
                    old_title.casefold() == want_title.casefold()):
                if use_persistent_cache:
                    with ORGANIZER_LOCK, _organizer_db() as db:
                        db.execute("INSERT OR REPLACE INTO folder_cache(cache_key,cid,name,updated_at) VALUES (?,?,?,?)",
                                   (persistent_key, str(item["cid"]), old_name, time.time()))
                        db.commit()
                return str(item["cid"]), old_name
    def _create_dir():
        return _115_json("https://webapi.115.com/files/add", cookie,
                         {"pid": str(parent_cid), "cname": safe}, timeout=30,
                         stage="创建目录 %s" % safe)

    def _verify_dir():
        # 握手超时可能发生在响应回程，目录其实已建好：复核父目录避免重复创建
        for existing_item in _list_115_dir(cookie, parent_cid, use_cache=False):
            if str(existing_item.get("n") or "") == safe and existing_item.get("cid"):
                _verify_dir.cid = str(existing_item["cid"])
                return True
        return False

    _verify_dir.cid = ""
    DIR_CACHE_LOCAL.verified = {}
    result = _run_115_mutation("创建目录 %s" % safe, _create_dir, _verify_dir, retries=2)
    cid = result.get("cid") or (result.get("data") or {}).get("cid") or _verify_dir.cid
    if cid is None or cid == "":
        raise ValueError("新建目录后未返回 cid")
    # 新建后让本线程的目录列表缓存作废：下一个同名目录会重新列举到它，不会再建一个。
    DIR_CACHE_LOCAL.items = {}
    DIR_CACHE_LOCAL.verified = {}
    if use_persistent_cache:
        with ORGANIZER_LOCK, _organizer_db() as db:
            db.execute("INSERT OR REPLACE INTO folder_cache(cache_key,cid,name,updated_at) VALUES (?,?,?,?)",
                       (persistent_key, str(cid), safe, time.time()))
            db.commit()
    return str(cid), None


def _folder_stat(cookie, cid):
    """列举目录第一页；仅在响应明确证明无内容时才判空。"""
    qs = urlencode({"aid": 1, "cid": str(cid), "limit": 1, "offset": 0,
                    "show_dir": 1, "count_folders": 1, "cur": 1, "format": "json"})
    data = _115_json(FILES_API_URL + "?" + qs, cookie)
    payload = data.get("data")
    nested = payload if isinstance(payload, dict) else {}
    entries = payload if isinstance(payload, list) else None
    if entries is None:
        for key in ("data", "list", "items", "files"):
            if isinstance(nested.get(key), list):
                entries = nested.get(key)
                break
    trail = data.get("path") if isinstance(data.get("path"), list) else nested.get("path")
    trail = trail if isinstance(trail, list) else []
    names = [str(node.get("name") or "") for node in trail]
    name = names[-1] if names else ""
    parent = str(trail[-2].get("cid") or "") if len(trail) >= 2 else ""
    full_path = "/" + "/".join(x for x in names if x)
    total_counts = []
    split_counts = []
    for source in (data, nested):
        for key in ("count", "total"):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
                total_counts.append(int(value))
        if isinstance(source, dict):
            file_value = source.get("file_count", source.get("fileCount"))
            folder_value = source.get("folder_count", source.get("folderCount"))
            if all(isinstance(value, (int, float)) or
                   (isinstance(value, str) and value.isdigit())
                   for value in (file_value, folder_value)):
                split_counts.append(int(file_value) + int(folder_value))
    if entries:
        empty = False
    elif total_counts:
        empty = max(total_counts) == 0
    elif split_counts:
        empty = max(split_counts) == 0
    elif entries == []:
        # 兼容旧接口的纯列表返回，但没有明确列表时绝不冒险删除。
        empty = True
    else:
        raise ValueError("115 目录响应缺少文件列表，已停止清理以避免误删")
    return (empty, name, parent, full_path)


def _delete_files_verified(cookie, fids, parents=None):
    """移入回收站并逐项复核。返回 {"state":1,"deleted":[fid],"failed":[{fid,message}],"unknown":[fid]}。
    - deleted : 已确认不在原目录
    - failed  : 确认仍在原目录(115 没删)
    - unknown : 无法复核(缺少目录信息或列目录失败)，由前端提示用户重新扫描确认，不当作失败
    响应丢失(瞬时网络错误)时同样先复核，避免“实际已删、界面当失败、用户再点一次”。"""
    parents = parents or {}
    form = {"ignore_warn": "1"}
    for i, f in enumerate(fids):
        form["fid[%d]" % i] = f
    request_error = ""
    try:
        _115_json("https://webapi.115.com/rb/delete", cookie, form, timeout=45, stage="删除文件")
    except Exception as exc:
        request_error = _scrub_diagnostic_text(exc, 160) or type(exc).__name__
    # 复核：按目录列出，看这些 fid 是否还在
    still_there, checked = set(), set()
    by_parent = {}
    for f in fids:
        pc = str(parents.get(f) or "")
        if re.fullmatch(r"\d{1,20}", pc):
            by_parent.setdefault(pc, []).append(f)
    for pc, group in by_parent.items():
        try:
            present = {str(e.get("fid")) for e in _list_115_dir(cookie, pc, use_cache=False)
                       if e.get("fid") is not None}
        except Exception:
            continue
        for f in group:
            checked.add(f)
            if f in present:
                still_there.add(f)
    deleted = [f for f in fids if f in checked and f not in still_there]
    failed_msg = request_error or "115 未删除该文件"
    failed = [{"fid": f, "message": failed_msg} for f in fids if f in still_there]
    unknown = [f for f in fids if f not in checked]
    if unknown and not request_error:
        # 115 明确返回成功、只是无法复核：按成功处理，但标记为已受理未复核。
        deleted.extend(unknown)
        unknown = []
    return {"state": 1, "deleted": deleted, "failed": failed, "unknown": unknown,
            "request_error": request_error}


def _trash_115_entries(cookie, cids):
    """移入回收站（rb/delete，可恢复）；cids 为文件或文件夹 id。"""
    form = {"ignore_warn": "1"}
    for i, cid in enumerate(cids):
        form["fid[%d]" % i] = str(cid)
    _115_json("https://webapi.115.com/rb/delete", cookie, form, timeout=30)


def _cleanup_empty_source_dirs(cookie, source_cids, protected_cids, keep_roots=None,
                               before_trash=None):
    """整理完成后把腾空的旧文件夹移入回收站，并自下而上清理同样腾空的祖先目录。
    只删完全为空的目录；受保护目录（待整理目录根、媒体库根）与根目录永不删除。
    单个目录失败只记为失败项，不影响其它目录和整理结果本身。"""
    protected = {str(c).strip() for c in (protected_cids or []) if str(c).strip()}
    protected.add("0")
    results, seen = [], set()
    queue = [str(c) for c in (source_cids or []) if re.fullmatch(r"\d{1,20}", str(c or ""))]
    direct = set(queue)
    # 向上清理的边界：只有位于“待整理目录根”之内的祖先才允许被删。
    # 没有可靠的根（keep_cids 为空/查询失败）时只清理来源目录本身，绝不向上追溯，
    # 否则会一路删到媒体库或网盘的中间目录。
    root_paths = []
    for root_cid in sorted(c for c in (keep_roots or []) if re.fullmatch(r"\d{1,20}", str(c))):
        try:
            _e, _n, _p, root_path = _folder_stat(cookie, root_cid)
            if root_path and root_path != "/":
                root_paths.append(root_path.rstrip("/"))
        except Exception:
            continue

    def inside_root(path):
        path = str(path or "").rstrip("/")
        return bool(path) and any(path == r or path.startswith(r + "/") for r in root_paths)

    while queue:
        cid = queue.pop(0)
        if cid in seen or cid in protected:
            continue
        seen.add(cid)
        name, full_path = cid, "/" + cid
        try:
            empty, name, parent, full_path = _folder_stat(cookie, cid)
            if not empty:
                continue  # 仍有其它文件/子目录：保留，也不再向上清理
            if cid not in direct and not inside_root(full_path):
                _record_diagnostic("info", "cleanup", "祖先目录不在待整理目录范围内，已保留",
                                   {"cid": cid, "path": full_path})
                continue
            # 移动完成后 115 的目录列表可能短暂延迟；删除前再次确认。
            time.sleep(0.8)
            empty, name, parent, full_path = _folder_stat(cookie, cid)
            if not empty:
                _record_diagnostic("info", "cleanup", "目录仍有内容，已跳过清理",
                                   {"cid": cid, "path": full_path})
                continue
            if before_trash is not None:
                before_trash({"cid": cid, "name": name or cid, "path": full_path})
            try:
                _trash_115_entries(cookie, [cid])
            except Exception:
                # 删除端比列表端更新更快时，会拒绝删除非空目录；复查后按实际状态处理。
                time.sleep(0.5)
                empty_now, name, parent, full_path = _folder_stat(cookie, cid)
                if not empty_now:
                    _record_diagnostic("info", "cleanup", "目录已恢复为非空，已保留",
                                       {"cid": cid, "path": full_path})
                    continue
                raise
            _invalidate_folder_cache(cid)
            DIR_CACHE_LOCAL.items = {}
            DIR_CACHE_LOCAL.verified = {}
            results.append({"cid": cid, "name": name or cid, "path": full_path, "state": 1})
            if parent and root_paths:
                queue.append(parent)  # 子目录删完再判父目录是否也腾空（仅限待整理目录根之内）
        except Exception as exc:
            results.append({"cid": cid, "name": name, "path": full_path,
                            "state": 0, "message": str(exc)[:140]})
    return results


def _ensure_path(cookie, path):
    """按绝对路径逐级确保文件夹存在（撤销时重建已清理的旧目录），返回末级 cid。"""
    cid = "0"
    for segment in [s for s in str(path or "").split("/") if s]:
        cid, _existing = _ensure_115_folder(cookie, cid, segment)
    return cid


# ---- 整理撤销日志：只记录操作明细（不含 cookie），最多保留最近 20 批 ----
UNDO_LOG_PATH = os.path.join(BASE_DIR, "undo_log.json")
UNDO_LOG_LIMIT = 20
UNDO_LOCK = threading.Lock()
UNDO_OPERATION_LOCK = threading.Lock()


def _exclusive_undo_operation(action):
    @wraps(action)
    def run(*args, **kwargs):
        if not UNDO_OPERATION_LOCK.acquire(blocking=False):
            raise ValueError("正在整理或撤销，请等待当前操作结束")
        try:
            return action(*args, **kwargs)
        finally:
            UNDO_OPERATION_LOCK.release()
    return run


def _read_undo_log():
    try:
        with open(UNDO_LOG_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise ValueError("无法读取整理撤销记录，请保留原文件并检查存储") from exc
    if not isinstance(data, list) or any(not isinstance(batch, dict) for batch in data):
        raise ValueError("整理撤销记录格式无效，请保留原文件")
    return data


def _append_undo_batch(items, deleted_dirs=None, created_dirs=None):
    """items: [{fid, original, new_name, source_cid, target_cid}]，返回批次 id。
    deleted_dirs: 整理后已移入回收站的空目录 [{cid, path, name}]，供撤销时按需重建。"""
    if not items:
        return ""
    batch = {"batch_id": secrets.token_hex(8), "time": time.time(), "items": items,
             "deleted_dirs": deleted_dirs or [], "created_dirs": created_dirs or []}
    with UNDO_LOCK:
        batches = _read_undo_log()
        batches.append(batch)
        batches = batches[-UNDO_LOG_LIMIT:]
        try:
            tmp_path = UNDO_LOG_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(batches, fh, ensure_ascii=False)
            os.replace(tmp_path, UNDO_LOG_PATH)
        except OSError:
            return ""
    return batch["batch_id"]


def _undo_batch_open(created_dirs=None):
    """整理开始前先建一个空批次并落盘；之后每完成一项就追加一条。
    进程在整理中途被杀，已完成的改名/移动仍能撤销。返回批次 id（失败返回空串）。"""
    batch = {"batch_id": secrets.token_hex(8), "time": time.time(), "items": [],
             "deleted_dirs": [], "created_dirs": list(created_dirs or []), "open": True}
    with UNDO_LOCK:
        batches = _read_undo_log()
        batches.append(batch)
        closed = [b for b in batches if not b.get("open")]
        retained = {id(b) for b in closed[-UNDO_LOG_LIMIT:]}
        batches = [b for b in batches if b.get("open") or id(b) in retained]
        if not _undo_write(batches):
            raise ValueError("无法创建整理撤销记录，已停止整理")
    return batch["batch_id"]


def _undo_write(batches):
    try:
        save_secret_config(UNDO_LOG_PATH, batches)
        return True
    except OSError as exc:
        _swallow("undo-write", exc)
        return False


def _undo_batch_add(batch_id, entries, field="items"):
    """写入预备撤销项。调用方成功写入后才能发出远端请求。"""
    with UNDO_LOCK:
        batches = _read_undo_log()
        for batch in reversed(batches):
            if batch_id and batch.get("batch_id") == batch_id and batch.get("open"):
                batch.setdefault(field, []).extend(entries)
                if not _undo_write(batches):
                    raise ValueError("无法保存整理撤销记录，已停止本项操作")
                return
    raise ValueError("找不到可写入的整理撤销批次，已停止本项操作")


def _undo_batch_retract(batch_id, fid, marker):
    """预写登记的意图没有真正执行（115 明确拒绝）时撤回，避免撤销时对没动过的文件做无谓操作。"""
    if not batch_id:
        return
    with UNDO_LOCK:
        batches = _read_undo_log()
        for b in reversed(batches):
            if b.get("batch_id") == batch_id:
                items = b.get("items") or []
                for i in range(len(items) - 1, -1, -1):
                    if items[i].get("fid") == fid and items[i].get("partial") == marker:
                        del items[i]
                        break
                return _undo_write(batches)
    return False


def _undo_batch_close(batch_id, done_fids):
    """关闭批次。保留未确认的意图，也保留在规划期间创建的空目录。"""
    if not batch_id:
        return ""
    with UNDO_LOCK:
        batches = _read_undo_log()
        for batch in batches:
            if batch.get("batch_id") != batch_id:
                continue
            if not batch.get("items") and not batch.get("created_dirs"):
                batches.remove(batch)
                _undo_write(batches)
                return ""
            batch.pop("open", None)
            for item in batch.get("items") or []:
                if str(item.get("fid")) in done_fids:
                    item.pop("partial", None)
                item.pop("_ok", None)
            # 写入失败时，先前的预写记录依然可用。
            _undo_write(batches)
            return batch_id
    return ""


def list_undo_batches(limit=20):
    """撤销历史（最新在前）：每批给出时间、文件数与前 30 条改名明细，供前端撤销前预览。"""
    with UNDO_LOCK:
        batches = _read_undo_log()
    out = []
    for b in reversed(batches[-max(1, min(int(limit or 20), 50)):]):
        items = b.get("items") or []
        out.append({"batch_id": str(b.get("batch_id") or ""), "time": b.get("time"),
                    "count": len(items),
                    "created_dirs": len(b.get("created_dirs") or []),
                    "items": [{"original": str((it or {}).get("original") or "")[:200],
                               "new_name": str((it or {}).get("new_name") or "")[:200]}
                              for it in items[:30]]})
    return {"state": 1, "batches": out}


@_exclusive_undo_operation
def undo_tmdb_batch(cookie, batch_id=""):
    """撤销一批整理：逐项移回来源目录并改回原名；失败项跳过并汇总。"""
    with UNDO_LOCK:
        batches = _read_undo_log()
        if not batches:
            raise ValueError("没有可撤销的整理记录")
        batch = None
        if batch_id:
            for candidate in batches:
                if str(candidate.get("batch_id")) == batch_id:
                    batch = candidate
                    break
            if batch is None:
                raise ValueError("未找到该批次的整理记录（可能已撤销）")
        else:
            batch = batches[-1]
    details = []
    # 整理时被清理进回收站的空目录：撤销移回失败时按记录路径原地重建后重试一次。
    deleted_dirs = {str(d.get("cid") or ""): d for d in (batch.get("deleted_dirs") or [])}
    repaired = {}
    for entry in batch.get("items") or []:
        fid = str((entry or {}).get("fid") or "")
        source_cid = str((entry or {}).get("source_cid") or "")
        original = str((entry or {}).get("original") or "")
        new_name = str((entry or {}).get("new_name") or "")
        try:
            if not re.fullmatch(r"\d{1,20}", fid) or not re.fullmatch(r"\d{1,20}", source_cid):
                raise ValueError("记录缺少文件 id 或来源目录，无法撤销")
            if entry.get("partial") == "planned":
                target_cid = str(entry.get("target_cid") or "")
                current = _locate_115_file(cookie, fid, [target_cid])
                source = repaired.get(source_cid, source_cid)
                current = current or _locate_115_file(cookie, fid, [source])
                if not current or current.get("name") not in (original, new_name):
                    raise ValueError("无法确认文件仍处于本批次的整理状态，请先核对网盘")
                if current.get("cid") == source and current.get("name") == original:
                    details.append({"fid": fid, "state": 1, "name": original})
                    continue
            try:
                _115_json("https://webapi.115.com/files/move", cookie,
                          {"fid[0]": fid, "pid": repaired.get(source_cid, source_cid)}, timeout=30)
            except Exception:
                repair = deleted_dirs.get(source_cid)
                if not repair or source_cid in repaired:
                    raise
                repaired[source_cid] = _ensure_path(cookie, repair.get("path"))
                _115_json("https://webapi.115.com/files/move", cookie,
                          {"fid[0]": fid, "pid": repaired[source_cid]}, timeout=30)
            if original and new_name and original != new_name:
                _115_json("https://webapi.115.com/files/batch_rename", cookie,
                          {"files_new_name[%s]" % fid: original}, timeout=30)
            details.append({"fid": fid, "state": 1, "name": original or new_name})
        except Exception as exc:
            details.append({"fid": fid, "state": 0, "name": new_name or original,
                            "message": str(exc)[:140]})
    # 文件全部移回后，自内向外删除本批整理时创建且现已为空的目录。
    # 若目录中仍有其它文件则保留，绝不强制删除用户内容。
    folder_details = []
    created_dirs = sorted(batch.get("created_dirs") or [],
                          key=lambda d: int((d or {}).get("depth") or 0), reverse=True)
    for folder in created_dirs:
        cid = str((folder or {}).get("cid") or "")
        name = str((folder or {}).get("name") or cid)
        try:
            if not re.fullmatch(r"\d{1,20}", cid):
                raise ValueError("目录 ID 无效")
            empty, actual_name, _parent, _path = _folder_stat(cookie, cid)
            if not empty:
                raise ValueError("文件夹中仍有其它内容，已安全保留")
            _trash_115_entries(cookie, [cid])
            folder_details.append({"cid": cid, "name": actual_name or name, "state": 1})
        except Exception as exc:
            folder_details.append({"cid": cid, "name": name, "state": 0,
                                   "message": str(exc)[:140]})
    # 回滚完成后才更新日志：全部成功则移除该批；有失败则只保留失败项供重试。
    with UNDO_LOCK:
        batches = _read_undo_log()
        kept = []
        for candidate in batches:
            if candidate is batch or str(candidate.get("batch_id")) == str(batch.get("batch_id")):
                failed_items = [entry for entry, d in zip(batch.get("items") or [], details)
                                if not d["state"]]
                failed_dirs = [folder for folder, detail in zip(created_dirs, folder_details)
                               if not detail["state"]]
                if failed_items or failed_dirs:
                    candidate["items"] = failed_items
                    candidate["created_dirs"] = failed_dirs
                    kept.append(candidate)
            else:
                kept.append(candidate)
        if not _undo_write(kept):
            raise ValueError("撤销已执行，但无法更新撤销记录，请检查存储后核对")
    return {"state": 1, "batch_id": batch.get("batch_id"), "time": batch.get("time"),
            "details": details,
            "success": sum(1 for d in details if d["state"]),
            "failed": sum(1 for d in details if not d["state"]),
            "folder_details": folder_details,
            "folders_removed": sum(1 for d in folder_details if d["state"]),
            "folders_failed": sum(1 for d in folder_details if not d["state"])}


def _organize_cancelled():
    """当前正在执行的整理任务（定时/手动立即扫描/目录体积监听触发，三者共用
    AUTO_JOB["running"]）是否被用户请求取消。供 organize_tmdb_items 和
    _run_auto_job_core 在各个阶段之间检查，做到"随时可以取消"，而不是只能
    等它自己跑完。"""
    with AUTO_LOCK:
        return bool(AUTO_JOB.get("cancel_requested"))


def _cancelled_result(message="任务已取消"):
    return {"state": 0, "cancelled": True, "success": 0, "failed": 0, "message": message}


@_exclusive_undo_operation
def organize_tmdb_items(cookie, items, movie_cid, tv_cid, anime_cid=None,
                        movie_folder_template=DEFAULT_MEDIA_FOLDER_TEMPLATE,
                        tv_folder_template=DEFAULT_MEDIA_FOLDER_TEMPLATE,
                        season_folder_template=DEFAULT_SEASON_FOLDER_TEMPLATE,
                        include_subtitles=False, keep_cids=None,
                        subtitle_keep_language=True, subtitle_keep_type=True,
                        failure_source="manual", record_failures=True,
                        retry_failure_id="", workers=2, cancel_check=None,
                        retry_failure_ids=None, progress_cb=None):
    items = items[:500]
    _org_started = time.monotonic()
    _req_before = (_REQ_STATS["count"], _REQ_STATS["wait"])
    retry_failure_ids = retry_failure_ids or {}

    def _failure_id_for(item):
        mapped = retry_failure_ids.get(str(item.get("fid") or ""))
        return mapped or (retry_failure_id if len(items) == 1 else "")
    results = [None] * len(items)
    folder_cache = {}
    # 同一来源目录常有大量剧集：每个目录只实时列举一次，避免逐文件重复扫描。
    location_cache = {}
    def locate_cached(fid, cids):
        for cid in dict.fromkeys(str(x or "") for x in cids if str(x or "")):
            if cid not in location_cache:
                location_cache[cid] = {
                    str(x.get("fid")): str(x.get("n") or x.get("name") or "")
                    for x in _list_115_dir(cookie, cid, use_cache=True)
                    if x.get("fid") is not None}
            if fid in location_cache[cid]:
                return {"cid": cid, "name": location_cache[cid][fid]}
        return None
    undo_batch_id = _undo_batch_open() if items else ""
    partial_recorded = set()
    done_undo_fids = set()
    created_dirs = set()
    moved_source_cids = set()  # 成功移出的来源目录，整理完成后做空目录清理
    failure_context = {
        "movie_cid": str(movie_cid or ""), "tv_cid": str(tv_cid or ""),
        "anime_cid": str(anime_cid or ""),
        "movie_folder_template": movie_folder_template,
        "tv_folder_template": tv_folder_template,
        "season_folder_template": season_folder_template,
        "include_subtitles": bool(include_subtitles),
        "subtitle_keep_language": bool(subtitle_keep_language),
        "subtitle_keep_type": bool(subtitle_keep_type),
        "keep_cids": list(keep_cids or [])[:50]
    }

    # ---------- 第一阶段：顺序解析目标目录、核对文件当前位置 ----------
    # folder_cache/location_cache 不是线程安全的，但这一阶段大量命中缓存、开销很小；
    # 真正慢的是第二阶段对 115 的改名/移动请求，所以只把那部分改成并发执行。
    plans = []
    for idx, item in enumerate(items):
        fid = str(item.get("fid") or "")
        _auto_touch()  # 心跳：第一阶段要逐项解析目录，可能很慢
        if progress_cb:
            try:
                progress_cb("locate", idx, len(items))
            except Exception as _e:
                _swallow("locate_cached:12", _e)
        if cancel_check and cancel_check():
            results[idx] = {"fid": fid, "state": 0, "message": "已取消，未执行", "cancelled": True}
            continue
        try:
            if not re.fullmatch(r"\d{1,20}", fid) or item.get("media_type") not in ("movie", "tv", "anime"):
                raise ValueError("无效整理项目")
            original = str(item.get("original") or "")
            named_only = bool(item.get("named"))  # 已规范项默认只移动不改名
            new_name = str(item.get("new_name") or "") or original
            old_ext = os.path.splitext(original)[1].lower()
            new_ext = os.path.splitext(new_name)[1].lower()
            if _safe_media_name(new_name) != new_name or new_ext not in VIDEO_EXTS or old_ext != new_ext:
                raise ValueError("目标文件名无效")
            moved_only = named_only and new_name == original
            # 自定义分类规则目录优先于默认三库分类。
            rule_cid = str((item.get("rule_dir") or {}).get("cid") or "")
            if re.fullmatch(r"\d{1,20}", rule_cid):
                base_cid = rule_cid
            elif item["media_type"] == "movie":
                base_cid = str(movie_cid)
            elif item["media_type"] == "anime" and anime_cid:
                base_cid = str(anime_cid)
            else:
                base_cid = str(tv_cid)
            title = str(item.get("matched_title") or "未知影片")
            year = str(item.get("year") or "")
            tmdb_id = str(item.get("tmdb_id") or "")
            folder_values = {"title": title, "original_title": item.get("original_title") or title, "year": year,
                             "tmdb_id": tmdb_id, "season": item.get("season") or 0,
                             "episode": item.get("episode") or 0,
                             "episode_title": item.get("episode_title") or "", "original": title}
            folder_template = (movie_folder_template if item["media_type"] == "movie"
                               else tv_folder_template)
            library_name = _render_name_template(folder_template, folder_values)
            key = (base_cid, library_name.casefold())
            cached = folder_cache.get(key)
            if not cached:
                merged_with = None
                target_cid, merged_with = _ensure_115_folder(
                    cookie, base_cid, library_name, fuzzy=bool(tmdb_id))
                cached = (target_cid, merged_with)
                folder_cache[key] = cached
            target_cid, merged_with = cached
            folder_events = [{"kind": "media_folder", "created": not bool(merged_with),
                              "name": merged_with or library_name, "cid": target_cid}]
            if not merged_with and str(target_cid) not in created_dirs:
                _undo_batch_add(undo_batch_id, [
                    {"cid": str(target_cid), "name": library_name, "depth": 1}
                ], field="created_dirs")
                created_dirs.add(str(target_cid))
            season_name = ""
            if item["media_type"] in ("tv", "anime"):
                season_name = _render_name_template(season_folder_template, folder_values)
                skey = (target_cid, season_name.casefold())
                if skey not in folder_cache:
                    folder_cache[skey] = _ensure_115_folder(cookie, target_cid, season_name)
                season_cid, existing_season = folder_cache[skey]
                folder_events.append({"kind": "season_folder", "created": not bool(existing_season),
                                      "name": existing_season or season_name, "cid": season_cid})
                if not existing_season and str(season_cid) not in created_dirs:
                    _undo_batch_add(undo_batch_id, [
                        {"cid": str(season_cid), "name": season_name, "depth": 2}
                    ], field="created_dirs")
                    created_dirs.add(str(season_cid))
                target_cid = season_cid
            source_cid = str(item.get("source_cid") or "")
            # 普通新任务先查扫描阶段已经缓存的来源目录；只有来源中不存在时
            # 才读取目标目录（用于恢复响应中断但实际已移动的项目）。
            current = locate_cached(fid, [source_cid, target_cid])
            if not current:
                raise ValueError("核对文件状态失败：在来源目录和目标目录中均未找到文件")
            plans.append({
                "idx": idx, "item": item, "fid": fid, "original": original,
                "new_name": new_name, "moved_only": moved_only, "target_cid": target_cid,
                "merged_with": merged_with, "library_name": library_name,
                "season_name": season_name, "source_cid": source_cid,
                "current_name": current.get("name"), "current_cid": current.get("cid"),
                "folder_events": folder_events,
            })
        except Exception as exc:
            failure_id = ""
            if record_failures:
                failure_id = _save_failure_record(
                    item, "organize", str(exc), failure_source, failure_context,
                    _failure_id_for(item))
            results[idx] = {"fid": fid, "state": 0, "message": str(exc)[:300],
                            "failure_id": failure_id}
    _phase1_seconds = time.monotonic() - _org_started

    # ---------- 第二阶段：并发执行改名/移动（真正耗时的 115 网络请求） ----------
    def execute_plan(plan):
        fid, target_cid, source_cid = plan["fid"], plan["target_cid"], plan["source_cid"]
        new_name, original = plan["new_name"], plan["original"]
        need_rename = new_name != original and plan["current_name"] != new_name
        need_move = plan["current_cid"] != str(target_cid)
        renamed = False
        if need_rename or need_move:
            if not re.fullmatch(r"\d{1,20}", source_cid):
                raise ValueError("缺少可用于撤销的来源目录，已停止本项操作")
            _undo_batch_add(undo_batch_id, [{
                "fid": fid, "original": original, "new_name": new_name,
                "source_cid": source_cid, "target_cid": target_cid, "partial": "planned"}])
            partial_recorded.add(fid)
        try:
            if need_rename:
                _run_115_mutation(
                    "重命名视频",
                    lambda: _115_json("https://webapi.115.com/files/batch_rename", cookie,
                                      {"files_new_name[%s]" % fid: new_name}, timeout=30,
                                      stage="重命名视频"),
                    verify=lambda: ((_locate_115_file(cookie, fid, [target_cid, source_cid]) or {})
                                    .get("name") == new_name), retries=2)
                renamed = True
            if need_move:
                _run_115_mutation(
                    "移动视频",
                    lambda: _115_json("https://webapi.115.com/files/move", cookie,
                                      {"fid[0]": fid, "pid": target_cid}, timeout=30,
                                      stage="移动视频"),
                    verify=lambda: ((_locate_115_file(cookie, fid, [target_cid]) or {})
                                    .get("cid") == str(target_cid)), retries=2)
        except _115MutationRejected:
            # 第一个请求被明确拒绝才撤回，超时等未知结果保留预写记录。
            if not renamed and _undo_batch_retract(undo_batch_id, fid, "planned"):
                partial_recorded.discard(fid)
            raise
        if not include_subtitles:
            return []
        try:
            return _rename_sidecars(cookie, source_cid, original, new_name, target_cid,
                                    subtitle_keep_language, subtitle_keep_type,
                                    undo_batch_id=undo_batch_id)
        except Exception as exc:  # 视频已移动成功，字幕问题不得让它变成失败
            return [{"fid": "", "state": 0, "original": original, "new_name": "",
                     "message": "字幕整理异常：" + str(exc)[:100]}]

    if plans and cancel_check and cancel_check():
        # 还没进入第二阶段（真正发请求）之前就已经被取消，一个请求都不用发。
        for plan in plans:
            results[plan["idx"]] = {"fid": plan["fid"], "state": 0,
                                    "message": "已取消，未执行", "cancelled": True}
        plans = []
    if plans:
        cancel_issued = False
        completed = 0
        with ThreadPoolExecutor(max_workers=min(max(1, int(workers or 1)), 4)) as pool:
            future_map = {pool.submit(execute_plan, plan): plan for plan in plans}
            for future in as_completed(future_map):
                completed += 1
                _auto_touch("正在重命名并移动（已处理 %d/%d）" % (completed, len(future_map)))
                if progress_cb:
                    try:
                        progress_cb("execute", completed, len(future_map))
                    except Exception as _e:
                        _swallow("execute_plan:13", _e)
                # 每完成一个就检查一次是否被取消；一旦发现，把还没真正开始
                # 执行的任务尽量撤掉（未提交给线程的会直接取消成功），已经在
                # 跑的那一两个请求让它自然跑完，不强行中断网络请求本身。
                if not cancel_issued and cancel_check and cancel_check():
                    cancel_issued = True
                    for other in future_map:
                        if other is not future:
                            other.cancel()
                plan = future_map[future]
                idx, item, fid = plan["idx"], plan["item"], plan["fid"]
                source_cid, target_cid = plan["source_cid"], plan["target_cid"]
                if future.cancelled():
                    results[idx] = {"fid": fid, "state": 0, "message": "已取消，未执行", "cancelled": True}
                    continue
                try:
                    subtitle_results = future.result()
                except Exception as exc:
                    failure_id = ""
                    _invalidate_folder_cache(target_cid)
                    if record_failures:
                        failure_id = _save_failure_record(
                            item, "organize", str(exc), failure_source, failure_context,
                            _failure_id_for(item))
                    note = "（操作可能已生效，可在撤销里核对）" if fid in partial_recorded else ""
                    results[idx] = {"fid": fid, "state": 0, "message": str(exc)[:300] + note,
                                    "failure_id": failure_id, "partial": fid in partial_recorded}
                    continue
                if fid in partial_recorded:
                    done_undo_fids.add(fid)
                    if plan["current_cid"] == source_cid and str(target_cid) != source_cid:
                        moved_source_cids.add(source_cid)
                for sub_result in subtitle_results:
                    if sub_result.pop("undo_planned", False):
                        done_undo_fids.add(sub_result["fid"])
                results[idx] = {"fid": fid, "state": 1, "new_name": plan["new_name"],
                                "target_cid": target_cid, "moved_only": plan["moved_only"],
                                "merged": plan["merged_with"] or "", "media_type": item["media_type"],
                                "original": plan["original"], "source_path": str(item.get("path") or "/"),
                                "folder_events": plan["folder_events"],
                                "subtitle_results": subtitle_results,
                                "destination_relative": "/".join(
                                    [x for x in [plan["merged_with"] or plan["library_name"],
                                                 plan["season_name"], plan["new_name"]] if x])}
                _resolved_id = _failure_id_for(item)
                if _resolved_id:
                    _resolve_failure(_resolved_id)

    _phase2_seconds = time.monotonic() - _org_started - _phase1_seconds

    # 理论上每个下标都会被第一或第二阶段填充；留一道保险，避免异常路径留空。
    results = [r for r in results if r is not None]
    # 整理完成：把腾空的旧文件夹移入回收站（含同样腾空的祖先目录）。
    # 保护待整理目录根与媒体库根；清理失败不影响整理结果。
    cleanup = []
    if moved_source_cids:
        protected = [movie_cid, tv_cid, anime_cid or ""] + list(keep_cids or [])
        cleanup = _cleanup_empty_source_dirs(
            cookie, sorted(moved_source_cids), protected, keep_roots=list(keep_cids or []),
            before_trash=lambda entry: _undo_batch_add(undo_batch_id, [entry], field="deleted_dirs"))
    batch_id = _undo_batch_close(undo_batch_id, done_undo_fids)
    cancelled_count = sum(1 for x in results if x.get("cancelled"))
    _record_diagnostic("info", "organize_timing", "整理耗时统计", {
        "items": len(items), "locate_folders_s": round(_phase1_seconds, 1),
        "rename_move_s": round(_phase2_seconds, 1),
        "cleanup_s": round(time.monotonic() - _org_started - _phase1_seconds - _phase2_seconds, 1),
        "total_s": round(time.monotonic() - _org_started, 1),
        "requests_115": _REQ_STATS["count"] - _req_before[0],
        "throttle_wait_s": round(_REQ_STATS["wait"] - _req_before[1], 1)})
    return {"state": 1, "results": results, "batch_id": batch_id,
            "cleanup": cleanup,
            "success": sum(1 for x in results if x["state"]),
            "failed": sum(1 for x in results if not x["state"]),
            "cancelled_count": cancelled_count,
            "cancelled": cancelled_count > 0 and cancelled_count >= len(results)}


def _auto_progress(stage, detail, found=None):
    """记录自动/监控任务当前阶段，供 /tmdb/auto/status 返回给页面进度条。"""
    AUTO_JOB["progress"] = {"stage": stage, "detail": detail, "found": found,
                            "updated_at": time.time()}


def _auto_touch(detail=None):
    """长阶段内部的"心跳"：只刷新活动时间（和可选的说明），不改变阶段。
    看门狗靠它区分"正在慢慢干活"和"卡死"，没有它几百个文件的正常整理会被误判。"""
    if not AUTO_JOB.get("running"):
        return  # 手动整理等非自动任务也会经过这里，不能伪造自动任务的进度
    progress = AUTO_JOB.get("progress")
    if isinstance(progress, dict):
        progress = dict(progress)
        progress["updated_at"] = time.time()
        if detail:
            progress["detail"] = detail
        AUTO_JOB["progress"] = progress
    else:
        AUTO_JOB["progress"] = {"stage": "execute", "detail": detail or "处理中…",
                                "found": None, "updated_at": time.time()}


def _run_auto_job_core(config, task_title="智能托管任务"):
    task_key = str(config.get("_task_key") or "")
    # 定时任务只改“开始/完成/失败”的任务名称；阶段进度标题保持原样。
    progress_title = ("定时自动整理进行中" if task_title == "定时整理任务" else
                      (task_title[:-2] + "进行中" if task_title.endswith("任务") else task_title + "进行中"))
    _auto_progress("scan", "正在扫描待整理目录…")
    files = config.get("_resume_files") or _scan_115_for_auto(config)
    if task_key:
        _checkpoint_save(task_key, "scanned", {"files": files})
    if not files:
        return {"state": 1, "scanned": 0, "success": 0, "failed": 0,
                "no_task": True, "message": "没有待整理视频"}
    if _organize_cancelled():
        return _cancelled_result("任务已取消（扫描刚完成，还没开始识别）")
    _notify_quietly(config, task_title + "开始", "发现 %d 个待分析视频，正在生成识别结果。" % len(files), "start")
    _notify_quietly(config, progress_title,
                    "目录扫描已完成，发现 %d 个待分析视频。\n进度：30%%" % len(files), "progress")
    request = dict(config)
    request["files"] = files
    request["skip_named"] = True
    _auto_progress("recognize", "正在查询 TMDB 并生成匹配结果…", len(files))
    preview = config.get("_resume_preview") or build_tmdb_proposals(request)
    if task_key:
        _checkpoint_save(task_key, "recognized", {"files": files, "preview": preview})
    _notify_quietly(config, progress_title,
                    "TMDB 识别已完成，共生成 %d 个匹配结果。\n正在筛选可自动执行项目。\n进度：60%%" %
                    len(preview.get("items") or []), "progress")
    threshold = float(config.get("confidence") or 0.75)
    # named/unchanged 项无需改名，但识别成功后仍参与分类移动；
    # 带信息不符警告（疑似标错 ID/年份）的 named 项不自动移动，需人工确认。
    ready = [x for x in preview["items"] if x["status"] in ("ready", "named", "unchanged")
             and not x["low_confidence"] and not x.get("warning")
             and float(x.get("confidence") or 0) >= threshold]
    if task_key:
        _checkpoint_save(task_key, "planned", {"files": files, "preview": preview,
                                                "ready_count": len(ready)})
    if _organize_cancelled():
        return _cancelled_result("任务已取消（识别刚完成，还没开始移动/改名）")
    rename_enabled = config.get("rename_enabled") is not False
    move_enabled = config.get("move_enabled") is not False
    if move_enabled:
        check = _target_conflict_check(config.get("cookie") or "", ready, config, source="auto")
        if check.get("target_check_error") or check.get("target_conflicts"):
            conflicts = check.get("target_conflicts") or []
            summary = check.get("target_check_error") or "\n".join(
                "%s → %s" % (x.get("source_path", "") + "/" + x.get("source_name", ""),
                              x.get("target_path", "") + "/" + x.get("target_name", ""))
                for x in conflicts[:15])
            message = "发现目标目录已有重复资源，自动整理已暂停。\n" + summary[:2500]
            _notify_quietly(config, "发现目标目录已有重复资源，自动整理已暂停", message, "attention")
            blocked = {"state": 1, "success": 0, "failed": len(ready), "moved": 0,
                       "conflict_pause": True, "target_check_run_id": check.get("target_check_run_id"),
                       "target_check_error": check.get("target_check_error", ""),
                       "target_conflicts": conflicts, "message": message}
            if task_key:
                _checkpoint_save(task_key, "target_conflict_paused", {"files": files,
                    "preview": preview, "check": check})
            return blocked
        organize_items = []
        for item in ready:
            copied = dict(item)
            if not rename_enabled:
                copied["new_name"] = copied["original"]
                copied["named"] = True
            organize_items.append(copied)
        _auto_progress("execute", "正在重命名、整理字幕并分类移动 %d 个项目…" % len(organize_items), len(files))
        _notify_quietly(config, progress_title,
                        "已筛选出 %d 个可执行项目，正在重命名、整理字幕和分类移动。\n进度：75%%" %
                        len(organize_items), "progress")
        result = organize_tmdb_items(
            config["cookie"], organize_items, config["movie_cid"], config["tv_cid"],
            config.get("anime_cid"),
            config.get("movie_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
            config.get("tv_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
            config.get("season_folder_template") or DEFAULT_SEASON_FOLDER_TEMPLATE,
            config.get("include_subtitles") is not False,
            keep_cids=config.get("source_cids"),
            subtitle_keep_language=config.get("subtitle_keep_language") is not False,
            subtitle_keep_type=config.get("subtitle_keep_type") is not False,
            failure_source="auto", cancel_check=_organize_cancelled)
        result["moved"] = int(result.get("success") or 0)
        result["renamed"] = sum(1 for x in organize_items
                                if rename_enabled and not x.get("named")
                                and x.get("new_name") != x.get("original"))
    else:
        details = []
        _auto_progress("execute", "正在批量重命名 %d 个项目…" % len(ready), len(files))
        _notify_quietly(config, progress_title,
                        "已筛选出 %d 个可执行项目，正在批量重命名。\n进度：75%%" % len(ready),
                        "progress")
        rename_entries = [{"fid": str(item.get("fid") or ""),
                           "original": str(item.get("original") or ""),
                           "new_name": str(item.get("new_name") or ""),
                           "source_cid": str(item.get("source_cid") or "")}
                          for item in ready if rename_enabled and not item.get("named")]
        try:
            rename_outcome = _batch_rename_115(config["cookie"], rename_entries)
        except Exception as exc:
            rename_outcome = {e["fid"]: str(exc)[:140] for e in rename_entries}
        cancelled_rename_count = 0
        for item in ready:
            fid, original = str(item.get("fid") or ""), str(item.get("original") or "")
            new_name = str(item.get("new_name") or "")
            if _organize_cancelled():
                cancelled_rename_count += 1
                continue
            try:
                if not rename_enabled or item.get("named") or not new_name or new_name == original:
                    continue
                if not re.fullmatch(r"\d{1,20}", fid):
                    raise ValueError("无效文件 id")
                if rename_outcome.get(fid):
                    raise ValueError(rename_outcome[fid])
                subtitle_results = (_rename_sidecars(
                    config["cookie"], str(item.get("source_cid") or ""), original, new_name, None,
                    config.get("subtitle_keep_language") is not False,
                    config.get("subtitle_keep_type") is not False)
                    if config.get("include_subtitles") is not False else [])
                details.append({"fid": fid, "state": 1, "new_name": new_name,
                                "original": original, "source_path": str(item.get("path") or "/"),
                                "media_type": item.get("media_type") or "",
                                "subtitle_results": subtitle_results})
            except Exception as exc:
                failure_id = _save_failure_record(
                    item, "rename", str(exc), "auto",
                    {"include_subtitles": config.get("include_subtitles") is not False,
                     "subtitle_keep_language": config.get("subtitle_keep_language") is not False,
                     "subtitle_keep_type": config.get("subtitle_keep_type") is not False})
                details.append({"fid": fid, "state": 0, "message": str(exc)[:300],
                                "failure_id": failure_id})
        result = {"state": 1, "results": details,
                  "success": sum(1 for x in details if x["state"]),
                  "failed": sum(1 for x in details if not x["state"]),
                  "renamed": sum(1 for x in details if x["state"]), "moved": 0,
                  "cancelled_count": cancelled_rename_count,
                  "cancelled": bool(ready) and cancelled_rename_count == len(ready)}
    result = _auto_retry_network_failures(config, result)
    named_failed = sum(1 for x in preview["items"]
                       if x.get("named") and x["status"] == "error")
    result.update({"scanned": len(files), "recognized": len(preview["items"]),
                   "eligible": len(ready), "named_failed": named_failed})
    attention = [x for x in preview["items"] if x.get("low_confidence") or x.get("warning")]
    attention_context = {
        "movie_cid": config.get("movie_cid"), "tv_cid": config.get("tv_cid"),
        "anime_cid": config.get("anime_cid"),
        "movie_folder_template": config.get("movie_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        "tv_folder_template": config.get("tv_folder_template") or DEFAULT_MEDIA_FOLDER_TEMPLATE,
        "season_folder_template": config.get("season_folder_template") or DEFAULT_SEASON_FOLDER_TEMPLATE,
        "include_subtitles": config.get("include_subtitles") is not False,
        "subtitle_keep_language": config.get("subtitle_keep_language") is not False,
        "subtitle_keep_type": config.get("subtitle_keep_type") is not False,
        "keep_cids": config.get("source_cids") or [],
        "rename_enabled": rename_enabled, "move_enabled": move_enabled
    }
    _save_attention_records(attention, "auto", attention_context)
    result["attention_count"] = len(attention)
    result["attention_items"] = [{"name": x.get("original") or "未知文件",
                                  "reason": x.get("warning") or "匹配度不足，需要人工选择",
                                  "candidates": (x.get("candidates") or [])[:3]}
                                 for x in attention[:20]]
    for entry in result.get("results") or []:
        if not entry.get("destination_relative"):
            continue
        media_type = entry.get("media_type")
        base_path = (config.get("movie_path") if media_type == "movie" else
                     (config.get("anime_path") or config.get("tv_path")
                      if media_type == "anime" else config.get("tv_path")))
        if base_path:
            entry["destination_path"] = str(base_path).rstrip("/") + "/" + str(
                entry.get("destination_relative") or "").lstrip("/")
    # 本批自动任务处理完毕：通知媒体库增量扫描新入库目录
    _auto_progress("finish", "整理已完成，正在收尾（通知媒体库）…", len(files))
    media_refresh_after_batch(result, {
        "movie_path": config.get("movie_path") or "", "tv_path": config.get("tv_path") or "",
        "anime_path": config.get("anime_path") or ""}, "智能托管")
    success_map = {str(x.get("fid")): x for x in result.get("results") or [] if x.get("state")}
    for fid in success_map:
        _resolve_failure(_cache_hash("attention", fid)[:16])
    indexed = []
    for source in files:
        done = success_map.get(str(source.get("fid")))
        if not done:
            continue
        current = dict(source)
        current["name"] = done.get("new_name") or current.get("name")
        indexed.append(current)
    _file_index_mark(indexed, "done")
    result["incremental_skipped"] = int(config.get("_incremental_skipped") or 0)
    return result


def _run_auto_job(config, task_title="智能托管任务"):
    """带目录级缓存与断点续传的自动整理入口。"""
    config = dict(config or {})
    public_config = {k: v for k, v in config.items()
                     if k not in ("cookie", "tmdb_token", "notify", "client_time_ms") and not k.startswith("_")}
    task_key = _cache_hash("auto-task-v1", _stable_json(public_config))
    config["_task_key"] = task_key
    checkpoint = _checkpoint_load(task_key)
    if checkpoint:
        payload = checkpoint.get("payload") or {}
        if checkpoint.get("phase") in ("scanned", "recognized", "planned"):
            config["_resume_files"] = payload.get("files") or []
        if checkpoint.get("phase") in ("recognized", "planned"):
            config["_resume_preview"] = payload.get("preview") or None
    DIR_CACHE_LOCAL.items = {}
    DIR_CACHE_LOCAL.verified = {}
    # 等待正在进行的手动整理结束后再开始，避免并发移动。
    # 等锁期间用户点取消、或后端要停止，都要能及时退出，不能无限阻塞。
    while not ORGANIZE_EXEC_LOCK.acquire(timeout=1):
        if _organize_cancelled():
            with AUTO_LOCK:
                AUTO_JOB["cancel_requested"] = False
            return _cancelled_result("任务已取消（还在排队等待执行锁）")
        if SERVER_STOPPING.is_set():
            return _cancelled_result("后端正在停止")
    with AUTO_LOCK:
        # 拿到锁之后才重置取消标记（此时已确认没有等锁期间的取消请求），
        # 避免上一次任务被取消后，这个标记还留着，导致新任务一开始就被误判为"已取消"。
        AUTO_JOB["cancel_requested"] = False
    try:
        if not config.get("_resume_files"):
            _prefetch_source_dirs(config.get("cookie"), config.get("source_cids") or [], 3)
        result = _run_auto_job_core(config, task_title)
        _checkpoint_clear(task_key)
        return result
    finally:
        ORGANIZE_EXEC_LOCK.release()
        _pause_dir_watcher_after_task()
        DIR_CACHE_LOCAL.items = {}
        DIR_CACHE_LOCAL.verified = {}


def _run_auto_job_with_network_recovery(config, task_title="智能托管任务"):
    """整个扫描阶段因瞬时网络故障中断时，冷却后从检查点补跑一次。"""
    try:
        result = _run_auto_job(config, task_title)
        result.setdefault("job_retry_attempted", 0)
        return result
    except Exception as exc:
        if not _is_transient_network_error(exc):
            raise
        _record_diagnostic("warning", "auto-retry",
                           "任务因临时网络故障中断，10秒后自动补跑一次",
                           {"reason": _scrub_diagnostic_text(exc)[:180]})
        if SERVER_STOPPING.wait(10):
            raise
        result = _run_auto_job(config, task_title)
        result["job_retry_attempted"] = 1
        result["job_retry_success"] = 1
        return result


def _validate_auto_config(params):
    """校验并规范化定时/单次自动整理的共享配置。"""
    params = dict(params or {})
    params["tmdb_token"] = str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip()
    rename_enabled = params.get("rename_enabled") is not False
    move_enabled = params.get("move_enabled") is not False
    source_cids = params.get("source_cids")
    if isinstance(source_cids, list) and source_cids:
        source_cids = [str(cid).strip() for cid in source_cids]
    elif str(params.get("source_cid") or "").strip():
        source_cids = [str(params["source_cid"]).strip()]
    else:
        source_cids = []
    required = ("cookie", "tmdb_token") + (("movie_cid", "tv_cid") if move_enabled else ())
    if not source_cids or any(not str(params.get(key) or "").strip() for key in required):
        raise ValueError("自动整理配置不完整")
    for cid in source_cids:
        if not re.fullmatch(r"\d{1,20}", cid):
            raise ValueError("待整理目录 cid 无效")
    if move_enabled:
        for key in ("movie_cid", "tv_cid"):
            if not re.fullmatch(r"\d{1,20}", str(params[key])):
                raise ValueError("媒体库目录 cid 无效")
    anime_cid = str(params.get("anime_cid") or "").strip()
    if anime_cid and not re.fullmatch(r"\d{1,20}", anime_cid):
        raise ValueError("动漫媒体库目录 cid 无效")
    raw_interval = params.get("interval_minutes", 360)
    interval = int(360 if raw_interval in (None, "") else raw_interval)
    if interval < 1 or interval > 10080:
        raise ValueError("扫描间隔必须在 1 分钟到 7 天之间")
    config = dict(params)
    config["rename_enabled"] = rename_enabled
    config["move_enabled"] = move_enabled
    if not config["rename_enabled"] and not config["move_enabled"]:
        raise ValueError("重命名和分类移动至少开启一项")
    config["source_cids"] = source_cids
    config["interval_minutes"] = interval
    config["watch_enabled"] = bool(params.get("watch_enabled"))
    raw_watch_interval = params.get("watch_interval_seconds", 90)
    try:
        watch_interval = int(90 if raw_watch_interval in (None, "") else raw_watch_interval)
    except (TypeError, ValueError):
        watch_interval = 90
    config["watch_interval_seconds"] = max(30, min(watch_interval, 1800))
    raw_active_interval = params.get("watch_active_interval_seconds", 15)
    try:
        active_interval = int(15 if raw_active_interval in (None, "") else raw_active_interval)
    except (TypeError, ValueError):
        active_interval = 15
    config["watch_active_interval_seconds"] = max(5, min(active_interval, config["watch_interval_seconds"]))
    raw_stable_rounds = params.get("watch_stable_rounds", 2)
    try:
        stable_rounds = int(2 if raw_stable_rounds in (None, "") else raw_stable_rounds)
    except (TypeError, ValueError):
        stable_rounds = 2
    config["watch_stable_rounds"] = max(1, min(stable_rounds, 5))
    # 提前渲染样例以拒绝非法或空模板，避免扫描结束后才报错。
    sample = {"title": "示例", "original_title": "示例", "year": "2026",
              "tmdb_id": "1", "season": 1, "episode": 1,
              "episode_title": "示例", "original": "示例"}
    for key, default in (("movie_folder_template", DEFAULT_MEDIA_FOLDER_TEMPLATE),
                         ("tv_folder_template", DEFAULT_MEDIA_FOLDER_TEMPLATE),
                         ("season_folder_template", DEFAULT_SEASON_FOLDER_TEMPLATE)):
        config[key] = str(config.get(key) or default)
        _render_name_template(config[key], sample)
    return config


def _persist_auto_job(enabled, config=None, next_run=None):
    data = {"enabled": bool(enabled), "config": config if enabled else None,
            "next_run": float(next_run or 0) if enabled else None, "saved_at": time.time()}
    try:
        _write_private_config(AUTO_CONFIG_FILE, data)
    except OSError:
        if EMBEDDED_MODE:
            raise


def _restore_auto_job():
    try:
        saved = _read_private_config(AUTO_CONFIG_FILE)
        if not saved.get("enabled") or not isinstance(saved.get("config"), dict):
            return False
        config = _validate_auto_config(saved["config"])
        stop_event = threading.Event()
        next_run = max(time.time() + 3, float(saved.get("next_run") or 0))
        with AUTO_LOCK:
            AUTO_JOB.update({"enabled": True, "running": False, "config": config,
                             "next_run": next_run, "last_run": None, "last_result": None,
                             "started_at": None, "stop": stop_event, "watch_pending_trigger": False})
        threading.Thread(target=_auto_worker, args=(stop_event,), daemon=True).start()
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def _persist_watch_job(enabled, config=None):
    """目录体积监听自己的持久化，跟定时任务（_persist_auto_job）各存各的文件，
    互不覆盖，这样关掉定时任务不会连带把监听配置也清空。"""
    data = {"enabled": bool(enabled), "config": config if enabled else None, "saved_at": time.time()}
    try:
        _write_private_config(WATCH_CONFIG_FILE, data)
    except OSError:
        if EMBEDDED_MODE:
            raise


def _restore_watch_job():
    try:
        saved = _read_private_config(WATCH_CONFIG_FILE)
        if not saved.get("enabled") or not isinstance(saved.get("config"), dict):
            return False
        config = _validate_auto_config(saved["config"])
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False
    with AUTO_LOCK:
        WATCH_JOB.update({"enabled": True, "config": config})
    return True


def _auto_run_epilogue(config, task_title, started, result, run_kind, finish_note=""):
    """任务结束后的记录与通知。每一步独立保护：任何一步出错都只记诊断，
    不允许抛出去（否则 running 标记收尾会被跳过，界面永远卡在"运行中"）。"""
    def _safe(label, fn):
        try:
            fn()
        except Exception as exc:
            _record_diagnostic("warning", "task-epilogue",
                               "%s失败：%s" % (label, _scrub_diagnostic_text(exc)[:160]))
    result["duration_seconds"] = round(time.time() - started, 1)
    if result.get("no_task"):
        return
    _safe("记录任务", lambda: record_task_run(result, run_kind, result["duration_seconds"]))
    if result.get("cancelled"):
        _safe("取消通知", lambda: _notify_quietly(
            config, task_title + "已取消", _task_notification_content(result), "warning"))
    else:
        ok = bool(result.get("state"))
        _safe("完成通知", lambda: _notify_quietly(
            config, task_title + ("完成" if ok else "失败"),
            _task_notification_content(result) + (finish_note if ok else ""),
            "success" if ok and not result.get("failed") else "error"))
    if result.get("attention_count"):
        def _attention():
            names = ["- %s：%s" % (x.get("name"), x.get("reason"))
                     for x in result.get("attention_items") or []]
            _notify_quietly(config, "有%d个项目需要人工确认" % result["attention_count"],
                            "\n".join(names) + "\n\n请打开智能托管预览进行选择。", "attention")
        _safe("待确认通知", _attention)


def _auto_job_reset(token, result):
    """按任务令牌复位运行状态；令牌已被看门狗作废时不再覆盖新任务的状态。"""
    with AUTO_LOCK:
        if AUTO_JOB.get("job_token") != token:
            return False
        AUTO_JOB["running"] = False
        AUTO_JOB["progress"] = None
        AUTO_JOB["started_at"] = None
        AUTO_JOB["job_token"] = None
        AUTO_JOB["last_run"] = time.time()
        AUTO_JOB["last_result"] = result
    return True


def _run_once_worker(config, task_title="智能托管任务"):
    started = time.time()
    run_kind = "scheduled" if task_title == "定时整理任务" else "immediate"
    token = secrets.token_hex(4)
    result = {"state": 0, "message": task_title + "异常结束"}
    with AUTO_LOCK:
        AUTO_JOB["started_at"] = time.time()
        AUTO_JOB["job_token"] = token
    try:
        try:
            result = _run_auto_job_with_network_recovery(config, task_title)
        except Exception as exc:
            result = {"state": 0, "message": ((task_title + "失败：") + str(exc))[:180]}
        _auto_run_epilogue(config, task_title, started, result, run_kind)
    finally:
        _auto_job_reset(token, result)


def _auto_worker_tick(stop_event):
    with AUTO_LOCK:
        config = dict(AUTO_JOB.get("config") or {})
        next_run = AUTO_JOB.get("next_run") or time.time()
        # 目录体积监听在上一轮任务运行期间发出的触发不会被丢弃：任务一结束、
        # 本循环下一次醒来（至多 30 秒）就会在这里消费掉，立即补跑一次。
        if AUTO_JOB.get("watch_pending_trigger") and not AUTO_JOB.get("running"):
            AUTO_JOB["watch_pending_trigger"] = False
            AUTO_JOB["next_run"] = time.time()
            next_run = AUTO_JOB["next_run"]
    wait = max(0, next_run - time.time())
    if stop_event.wait(min(wait, 30)):
        return False
    if wait > 0:
        return True
    token = secrets.token_hex(4)
    with AUTO_LOCK:
        # 检查与置位在同一次加锁内完成：手动/监听任务正在跑时不抢跑，
        # 推迟 60 秒再看，避免两个任务互相覆盖 running 状态。
        busy = bool(AUTO_JOB.get("running"))
        if busy:
            AUTO_JOB["next_run"] = time.time() + 60
        else:
            AUTO_JOB["running"] = True
            AUTO_JOB["started_at"] = time.time()
            AUTO_JOB["job_token"] = token
    if busy:
        return True
    started = time.time()
    result = {"state": 0, "message": "定时整理任务异常结束"}
    try:
        try:
            result = _run_auto_job_with_network_recovery(config, "定时整理任务")
        except Exception as exc:
            result = {"state": 0, "message": ("自动整理失败：" + str(exc))[:180]}
        _auto_run_epilogue(config, "定时整理任务", started, result, "scheduled", "\n\n进度：100%")
    finally:
        with AUTO_LOCK:
            owner = AUTO_JOB.get("job_token") == token
        if owner:
            _auto_job_reset(token, result)
            with AUTO_LOCK:
                # 任务运行期间用户可能修改了间隔；完成后必须读取最新配置，不能
                # 用本轮开始时复制的旧 config 把新设置覆盖回去。
                latest_config = dict(AUTO_JOB.get("config") or config)
                AUTO_JOB["next_run"] = time.time() + int(latest_config.get("interval_minutes") or 360) * 60
                persisted_next_run = AUTO_JOB["next_run"]
            try:
                _pause_dir_watcher_after_task()
            except Exception as exc:
                _record_diagnostic("warning", "task-epilogue", "暂停目录监听失败：" + str(exc)[:120])
            try:
                _persist_auto_job(True, latest_config, persisted_next_run)
            except Exception as exc:
                _record_diagnostic("warning", "task-epilogue", "保存定时配置失败：" + str(exc)[:120])
    return True


def _auto_worker(stop_event):
    while not SERVER_STOPPING.is_set() and not stop_event.is_set():
        try:
            if not _auto_worker_tick(stop_event):
                break
        except Exception as exc:
            # 任何意外都不能让调度线程死掉，否则定时任务从此不再触发。
            _record_diagnostic("error", "auto-worker",
                               "定时调度循环异常：" + _scrub_diagnostic_text(exc)[:160])
            if stop_event.wait(30):
                break


# 看门狗：任务长时间没有任何进度更新时先请求取消，仍无响应则强制复位运行状态，
# 避免界面和后续任务被一个卡死的任务永久挡住。
WATCHDOG_CANCEL_SECONDS = 20 * 60
WATCHDOG_FORCE_SECONDS = 40 * 60


def _job_watchdog():
    cancelled_token = None
    while not SERVER_STOPPING.wait(60):
        try:
            notice = None
            now = time.time()
            with AUTO_LOCK:
                if not AUTO_JOB.get("running"):
                    cancelled_token = None
                    continue
                progress = AUTO_JOB.get("progress") or {}
                last = max(float(AUTO_JOB.get("started_at") or 0),
                           float(progress.get("updated_at") or 0))
                stale = now - last if last else 0
                token = AUTO_JOB.get("job_token")
                if stale >= WATCHDOG_FORCE_SECONDS:
                    AUTO_JOB.update({
                        "running": False, "progress": None, "started_at": None,
                        "job_token": None, "cancel_requested": False, "last_run": now,
                        "last_result": {"state": 0, "message": "任务长时间无进展，已被看门狗强制复位"}})
                    notice = ("error", "整理任务长时间无进展，已强制复位",
                              "任务超过 %d 分钟没有任何进度，已强制复位运行状态。" % (stale // 60))
                    cancelled_token = None
                elif stale >= WATCHDOG_CANCEL_SECONDS and cancelled_token != token:
                    AUTO_JOB["cancel_requested"] = True
                    cancelled_token = token
                    notice = ("attention", "整理任务长时间无进展，已请求取消",
                              "任务超过 %d 分钟没有任何进度，已请求取消；仍无响应将被强制复位。" % (stale // 60))
            if notice:
                _record_diagnostic("error" if notice[0] == "error" else "warning",
                                   "watchdog", notice[1])
                _notify_quietly(None, notice[1], notice[2], notice[0])
        except Exception as exc:
            _record_diagnostic("warning", "watchdog", "看门狗异常：" + str(exc)[:120])


# ==================== 115 离线（lixian）SSP 加密 ====================
# 纯标准库移植自 p115cipher（ChenyangGao，GPLv3）的 RSA-1024 + XOR 算法，
# 仅依赖 os.urandom 与内置 pow()，iOS a-Shell / Pyto 无需 pip 即可运行。
# 结构：rand_key(16B) 嵌入密文头部 → 明文 XOR 混淆 → 字节反转 → XOR G_key_l
#       → 分块 117 字节 → PKCS#1 v1.5 type2 填充 → RSA 公钥加密为 128 字节块
#       → 整体 base64。
from p115_lixian_crypto import (  # noqa: E402  拆分模块，见 p115_lixian_crypto.py
    _LX_RSA_KEY, LIXIAN_UA, LIXIAN_APP_VER, _lx_xor, _lx_gen_key,
    _lx_rsa_encrypt_blocks, _lx_rsa_decrypt_blocks, lixian_encrypt, lixian_decrypt)


def lixian_uid_from_cookie(cookie):
    """从 cookie 中解析 UID 数字（格式 UID=12345_xxx → 12345）"""
    m = re.search(r"(?:^|;\s*)UID=(\d+)", cookie or "")
    return m.group(1) if m else ""



def api_health_probe(cookie):
    """接口体检：只调用只读接口，逐项报告 115 侧接口是否仍按预期返回。
    任何一项失败都不影响其它项；绝不调用会改动数据的接口。"""
    probes = [
        ("扫码取 token", "https://qrcodeapi.115.com/api/1.0/web/1.0/token/", None, False),
        ("用户信息", "https://webapi.115.com/user/info", None, True),
        ("导航(兜底校验)", "https://my.115.com/?ct=ajax&ac=nav", None, True),
        ("文件列表", FILES_API_URL + "?" + urlencode({"cid": 0, "limit": 1, "offset": 0,
                                                     "show_dir": 1, "aid": 1}), None, True),
        ("目录信息", "https://webapi.115.com/category/get?" + urlencode({"cid": 0, "aid": 1}), None, True),
        ("登录设备", "https://passportapi.115.com/app/1.0/web/1.0/login_log/login_devices", None, True),
        ("离线任务列表", "https://lixian.115.com/lixian/?ct=lixian&ac=task_lists&page=1", b"", True),
    ]
    results = []
    for label, url, data, need_ck in probes:
        item = {"name": label, "ok": False, "ms": 0, "detail": ""}
        if need_ck and not cookie:
            item["detail"] = "未提供 CK，跳过"
            item["skipped"] = True
            results.append(item)
            continue
        t0 = time.time()
        try:
            body, _ = fetch(url, data, timeout=12, cookie=cookie if need_ck else None,
                            extra_headers=WEB_UA)
            item["ms"] = int((time.time() - t0) * 1000)
            try:
                js = json.loads(body.decode("utf-8", "replace"))
            except ValueError:
                item["detail"] = "返回不是 JSON（接口可能已改版）"
                results.append(item)
                continue
            st = js.get("state") if isinstance(js, dict) else None
            if st in (True, 1, "1") or (isinstance(js, dict) and js.get("errno") == 0 and "state" not in js):
                item["ok"] = True
                item["detail"] = "正常"
            else:
                msg = ""
                if isinstance(js, dict):
                    msg = js.get("error") or js.get("message") or js.get("msg") or js.get("errno") or ""
                item["detail"] = "state=%r %s" % (st, str(msg)[:120])
        except Exception as e:
            item["ms"] = int((time.time() - t0) * 1000)
            item["detail"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        results.append(item)
    bad = [r["name"] for r in results if not r["ok"] and not r.get("skipped")]
    if bad:
        _record_diagnostic("warn", "api-health", "接口体检异常：" + "、".join(bad))
    return {"state": 1, "items": results, "bad": bad, "time": time.time()}


def check_cookie(cookie):
    """检测 115 cookie 是否有效，返回 {"state":1,"valid":bool,"name":str}"""
    if not cookie:
        return {"state": 1, "valid": False, "name": ""}
    name = ""
    try:
        body, _ = fetch("https://webapi.115.com/user/info", cookie=cookie,
                        extra_headers=WEB_UA)
        data = json.loads(body.decode("utf-8", "replace"))
        if data.get("state") and data.get("data"):
            info = data["data"]
            name = info.get("user_name") or info.get("user_pun") or ""
            return {"state": 1, "valid": True, "name": name}
    except Exception as _e:
        _swallow("check_cookie:14", _e)
    # 兜底：再试 my.115.com nav 接口（取不到用户名，只判断有效性）
    try:
        body, _ = fetch("https://my.115.com/?ct=ajax&ac=nav", cookie=cookie,
                        extra_headers=WEB_UA)
        data = json.loads(body.decode("utf-8", "replace"))
        if data.get("state"):
            return {"state": 1, "valid": True, "name": name}
    except Exception as _e:
        _swallow("check_cookie:15", _e)
    return {"state": 1, "valid": False, "name": ""}


class LocalHTTPServer(ThreadingHTTPServer):
    """关闭监听和现有浏览器连接，不等待长轮询或嵌入式解释器退出。"""

    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, *args, **kwargs):
        self._connections_lock = threading.Lock()
        self._connections = set()
        self._stopping = False
        self._shutdown_started = False
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        with self._connections_lock:
            stopping = self._stopping
            if not stopping:
                self._connections.add(request)
        if stopping:
            self.shutdown_request(request)
        elif IS_PYTO_RUNTIME:
            try:
                self.finish_request(request, client_address)
            except Exception:
                self.handle_error(request, client_address)
            finally:
                self.shutdown_request(request)
        else:
            super().process_request(request, client_address)

    def shutdown_request(self, request):
        with self._connections_lock:
            self._connections.discard(request)
        super().shutdown_request(request)

    def stop_accepting(self, response_socket=None):
        with self._connections_lock:
            self._stopping = True
            SERVER_STOPPING.set()
            # select() 可能仍持有监听 socket 的内核引用；只 close() 会短暂允许连接。
            # 先 shutdown() 唤醒等待并停止接受连接，再关闭文件描述符。
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            # 只关闭监听端口；daemon_threads + block_on_close=False 不等待业务线程。
            super().server_close()
            connections = [s for s in self._connections if s is not response_socket]
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()

    def finish_shutdown(self):
        with self._connections_lock:
            if self._shutdown_started:
                return
            self._shutdown_started = True
        # 响应发送完成后才退出服务循环，避免独立运行时进程提前退出、丢失响应。
        threading.Thread(target=self.shutdown, daemon=True).start()

    def server_close(self):
        self.stop_accepting()

    def handle_error(self, request, client_address):
        if not self._stopping:
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # 半开/慢速连接最多占线程 30 秒，避免卡在 rfile.read 耗尽线程。
    timeout = 30

    def handle_one_request(self):
        # 所有请求（含静态文件）先校验 Host，防 DNS rebinding。
        try:
            super().handle_one_request()
        except (TimeoutError, socket.timeout):
            self.close_connection = True

    def log_message(self, fmt, *args):  # 安静模式
        pass

    def _send(self, body, ctype="application/json; charset=utf-8", code=200):
        self.close_connection = True
        try:
            self.send_response(code)
            # 身份标记：壳用它确认 8090 上应答的是 115CK 自己，而不是别的 App
            # （实测 ios-mcp 也监听 8090，壳会把它的 404 当成首页加载 → 黑屏）。
            self.send_header("X-115CK", str(PROXY_VERSION))
            # 身份证明：壳每次启动生成随机口令（环境变量，不落盘），请求带 nonce，
            # 这里回 HMAC-SHA256(口令, nonce)。只抄 X-115CK 头的程序算不出这个值。
            _nonce = self.headers.get("X-115CK-Nonce") or ""
            if BOOT_TOKEN and 8 <= len(_nonce) <= 128:
                self.send_header("X-115CK-Proof", hmac.new(BOOT_TOKEN.encode("utf-8"),
                                 _nonce.encode("utf-8"), hashlib.sha256).hexdigest())
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            # CORS 严格白名单：仅当请求 Origin 属于本服务时回显该 Origin，
            # 否则不发送 Access-Control-Allow-Origin 头（绝不用 *）。
            origin = self.headers.get("Origin")
            if origin in ALLOWED_ORIGINS:
                self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # iOS Safari/Chrome 刷新、切到后台或取消 fetch 时会主动关闭 socket。
            # 响应已经无人接收，安静结束即可，不能在错误处理里再次写回连接。
            self.close_connection = True
            return

    def _send_error(self, msg, code=200):
        # 注意：错误信息只写固定文案 / 异常类型，绝不回显 cookie（CK）
        self._send(json.dumps({"state": 0, "message": msg}).encode("utf-8"), code=code)

    def _check_api(self, path):
        """/api115/* 统一门禁：来源白名单 + 会话令牌。通过返回 True。"""
        if not _has_allowed_source(self.headers):
            self._send_error("forbidden origin", code=403)
            return False
        if path == "/api115/session":
            if EMBEDDED_MODE:
                proof = self.headers.get("X-115CK-Native-Session", "")
                if not NATIVE_SESSION_PROOF or not hmac.compare_digest(
                        proof.encode("utf-8"), NATIVE_SESSION_PROOF.encode("ascii")):
                    self._send_error("native session required", code=403)
                    return False
            return True
        auth = self.headers.get("Authorization", "")
        if auth != "Bearer " + SESSION_TOKEN:
            self._send_error("unauthorized", code=401)
            return False
        return True

    def _host_ok(self):
        if _host_allowed(self.headers.get("Host")):
            return True
        self._send(b"403 Forbidden", "text/plain; charset=utf-8", 403)
        return False

    def do_HEAD(self):
        if not self._host_ok():
            return
        # 通道探测：本地直接应答，不转发 115。
        # 否则前端每次打开页面都会白拿一次 token，徒增请求特征。
        if urlparse(self.path).path == "/api115/token":
            if not self._check_api("/api115/token"):
                return
            return self._send(b"")
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)
        if path.startswith("/api115/") and not self._check_api(path):
            return
        try:
            if path == "/api115/session":
                # 颁发本地会话令牌（已通过 _check_api 的 Origin/Referer 白名单校验）
                self._send(json.dumps({"state": 1, "token": SESSION_TOKEN,
                                       "version": PROXY_VERSION,
                                       "capabilities": {"immediate_shutdown": True,
                                                        "tmdb_rename": True,
                                                        "tmdb_auto_organize": True}}).encode("utf-8"))
            elif path == "/api115/probe":
                with AUTO_LOCK:
                    auto_running = bool(AUTO_JOB.get("running"))
                    auto_enabled = bool(AUTO_JOB.get("enabled"))
                with DIAGNOSTIC_LOCK:
                    last_error = next((dict(x) for x in reversed(DIAGNOSTIC_EVENTS)
                                       if x.get("level") == "error"), None)
                self._send(json.dumps({
                    "state": 1, "version": PROXY_VERSION,
                    "uptime_seconds": round(time.time() - SERVER_STARTED_AT, 1),
                    "runtime": "Pyto" if IS_PYTO_RUNTIME else platform.python_implementation(),
                    "threads": threading.active_count(),
                    "auto_running": auto_running, "auto_enabled": auto_enabled,
                    "last_error": last_error, "server_time": time.time(),
                }, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/token":
                body, _ = fetch("https://qrcodeapi.115.com/api/1.0/web/1.0/token/")
                self._send(body)
            elif path == "/api115/status":
                # 注意：115 的 status 接口是长轮询，无变化时挂起约 30 秒才返回空 data
                try:
                    body, _ = fetch("https://qrcodeapi.115.com/get/status/?" + urlparse(self.path).query,
                                    timeout=45)
                except Exception:
                    # 上游超时或断线时回一个"继续等待"，让前端接着轮询
                    body = b'{"state":1,"code":0,"message":"","data":{"status":null}}'
                self._send(body)
            elif path == "/api115/qr":
                uid = qs.get("uid", [""])[0]
                body, ctype = fetch(f"https://qrcodeapi.115.com/api/1.0/mac/1.0/qrcode?uid={uid}")
                self._send(body, ctype)
            else:
                self._serve_static(path)
        except Exception as e:
            _record_diagnostic("error", "http_get", type(e).__name__, {"path": path})
            self._send_error(f"转发 115 失败: {type(e).__name__}")

    def do_POST(self):
        if not self._host_ok():
            return
        path = urlparse(self.path).path
        if path not in ORGANIZE_EXEC_PATHS:
            return self._do_post_inner()
        if not self._check_api(path):
            return
        if not ORGANIZE_EXEC_LOCK.acquire(blocking=False):
            # 这把锁是通用的整理互斥锁：定时任务、手动立即扫描、目录体积监听
            # 触发的一次性任务都会占用它，提示文案不能只写死成"定时整理任务"，
            # 否则用户明明关了定时自动整理、看到这句话会觉得是误报。
            with AUTO_LOCK:
                scheduled_running = bool(AUTO_JOB.get("enabled")) and bool(AUTO_JOB.get("running"))
            reason = "定时整理任务" if scheduled_running else "整理任务（手动立即扫描或目录体积监听触发）"
            return self._send_error(reason + "正在运行，请等它结束后再执行")
        try:
            return self._do_post_inner()
        finally:
            ORGANIZE_EXEC_LOCK.release()
            _pause_dir_watcher_after_task()

    def _do_post_inner(self):
        path = urlparse(self.path).path
        if path not in ("/api115/result", "/api115/devices", "/api115/logout", "/api115/check",
                        "/api115/shutdown",
                        "/api115/lixian/add", "/api115/lixian/list", "/api115/lixian/del",
                        "/api115/lixian/clear", "/api115/share/list", "/api115/share/save",
                        "/api115/dup/list", "/api115/dup/delete",
                        "/api115/notify/send", "/api115/notify/config", "/api115/notify/records",
                        "/api115/notify/system_pull",
                        "/api115/notify/retry", "/api115/notify/report", "/api115/notify/task-run",
                        "/api115/diagnostic/export", "/api115/failures/list",
                        "/api115/failures/retry", "/api115/failures/clear",
                        "/api115/failures/retry-group", "/api115/failures/reconcile",
                        "/api115/media_hook/config", "/api115/media_hook/refresh",
                        "/api115/ai/config", "/api115/ai/test", "/api115/health/probe", "/api115/tmdb/undo/list",
                        "/api115/tmdb/scan/start", "/api115/tmdb/scan/status",
                        "/api115/tmdb/scan/cancel",
                        "/api115/tmdb/preview", "/api115/tmdb/preview/start",
                        "/api115/tmdb/preview/status", "/api115/tmdb/preview/cancel",
                        "/api115/tmdb/rename", "/api115/tmdb/organize",
                        "/api115/tmdb/organize/start", "/api115/tmdb/organize/status",
                        "/api115/tmdb/organize/cancel",
                        "/api115/tmdb/search",
                        "/api115/tmdb/auto/start", "/api115/tmdb/auto/stop",
                        "/api115/tmdb/auto/interval",
                        "/api115/tmdb/auto/status", "/api115/tmdb/auto/run",
                        "/api115/tmdb/auto/cancel",
                        "/api115/tmdb/watch/start", "/api115/tmdb/watch/stop",
                        "/api115/tmdb/undo"):
            return self._send_error("unknown path")
        if not self._check_api(path):
            return
        # 只接受 JSON 请求体
        ctype = self.headers.get("Content-Type", "")
        if "application/json" not in ctype.lower():
            return self._send_error("只接受 application/json 请求体")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send_error("无效的 Content-Length")
        # 请求体大小上限，防止异常大请求耗资源
        if length <= 0 or length > MAX_POST_BODY:
            return self._send_error("请求体为空或超过 2MB 上限")
        try:
            params = json.loads(self.rfile.read(length) or b"{}")
            if path == "/api115/shutdown":
                # 只允许已通过“本机来源 + 临时会话令牌”双重校验的页面关闭后端。
                # 先关闭监听和其它浏览器连接，再返回确认；无需前端等待断线探测。
                self.server.stop_accepting(response_socket=self.connection)
                try:
                    self._send(json.dumps({"state": 1, "stopped": True,
                                           "version": PROXY_VERSION,
                                           "message": "后端监听已关闭"},
                                          ensure_ascii=False).encode("utf-8"))
                    self.wfile.flush()
                finally:
                    # 即使浏览器提前取消响应，也必须完成关闭。
                    self.server.finish_shutdown()
            elif path == "/api115/check":
                # 检测 cookie 有效性（webapi.115.com 取用户名，my.115.com 兜底）
                # cookie 走 POST JSON 正文，不再出现在 URL 中
                cookie = params.get("cookie", "")
                self._send(json.dumps(check_cookie(cookie),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/result":
                app = params.get("app", "web")
                uid = params.get("account", "")
                url = f"https://passportapi.115.com/app/1.0/{app}/1.0/login/qrcode/"
                body, _ = fetch(url, urlencode({"app": app, "account": uid}).encode("utf-8"))
                self._send(body)
            elif path == "/api115/health/probe":
                self._send(json.dumps(api_health_probe(params.get("cookie", "")),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/devices":
                # 查询已登录设备，cookie 由前端传入（passportapi 域名，GET 带 Cookie 头）
                cookie = params.get("cookie", "")
                url = "https://passportapi.115.com/app/1.0/web/1.0/login_log/login_devices"
                body, _ = fetch(url, cookie=cookie)
                self._send(body)
            elif path == "/api115/lixian/add":
                # 添加磁力离线任务：明文 JSON 内联 SSP 加密后转发 lixianssp 接口
                cookie = params.get("cookie", "")
                urls = params.get("urls") or []
                if not isinstance(urls, list):
                    urls = [urls]
                urls = [str(u).strip() for u in urls if str(u).strip()][:20]
                if not urls:
                    return self._send_error("urls 为空")
                # 离线任务保存目录：前端目录选择器透传（cid 字符串），缺省 "0" = 根目录
                wp_path_id = str(params.get("wp_path_id") or "0").strip()
                if not re.fullmatch(r"\d{1,20}", wp_path_id):
                    return self._send_error("无效的 wp_path_id")
                uid = lixian_uid_from_cookie(cookie)
                if not uid:
                    return self._send_error("无法从 cookie 解析 UID，请确认 CK 包含 UID 字段")
                payload = {
                    "ac": "add_task_urls",
                    "wp_path_id": wp_path_id,
                    "app_ver": LIXIAN_APP_VER,
                    "uid": uid,
                }
                for i, u in enumerate(urls):
                    payload["url[%d]" % i] = u
                enc = lixian_encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                body, _ = fetch("https://lixian.115.com/lixianssp/?ac=add_task_urls",
                                urlencode({"data": enc.decode("ascii")}).encode("utf-8"),
                                cookie=cookie, extra_headers=LIXIAN_UA)
                resp = json.loads(body.decode("utf-8", "replace"))
                # 响应的 data 字段用同一算法逆向还原后再返回给前端
                if isinstance(resp, dict) and resp.get("data"):
                    try:
                        resp["data"] = json.loads(
                            lixian_decrypt(resp["data"]).decode("utf-8", "replace"))
                    except Exception as _e:
                        _swallow("_do_post_inner:16", _e)  # 还原失败则原样返回，由前端容错展示
                self._send(json.dumps(resp, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/lixian/list":
                # 离线任务列表（固定 ct/ac 白名单转发，仅 page 可控）
                cookie = params.get("cookie", "")
                try:
                    page = int(params.get("page") or 1)
                except (TypeError, ValueError):
                    page = 1
                page = min(max(page, 1), 999)
                url = ("https://lixian.115.com/lixian/?ct=lixian&ac=task_lists&page=%d" % page)
                body, _ = fetch(url, b"", cookie=cookie, extra_headers=WEB_UA)
                self._send(body)
            elif path == "/api115/lixian/del":
                # 删除离线任务：hash[0]=<info_hash>&flag=0（flag=1 同时删除源文件）
                cookie = params.get("cookie", "")
                info_hash = str(params.get("hash", "")).strip().lower()
                if not re.fullmatch(r"[0-9a-f]{40}", info_hash):
                    return self._send_error("无效的 info_hash")
                flag = "1" if str(params.get("flag", "0")) == "1" else "0"
                url = "https://lixian.115.com/lixian/?ct=lixian&ac=task_del"
                body, _ = fetch(url, urlencode({"hash[0]": info_hash, "flag": flag}).encode("utf-8"),
                                cookie=cookie, extra_headers=WEB_UA)
                self._send(body)
            elif path == "/api115/lixian/clear":
                # 批量清除离线记录：task_clear 接口（p115client 确认）
                # flag: 0=已完成 1=全部 2=已失败 4=已完成+删源文件 5=全部+删源文件
                # 白名单校验，拒绝其它值（如 3=进行中，误伤风险高，不开放）
                cookie = params.get("cookie", "")
                flag = params.get("flag")
                try:
                    flag = int(flag)
                except (TypeError, ValueError):
                    return self._send_error("无效的 flag")
                if flag not in (0, 1, 2, 4, 5):
                    return self._send_error("flag 仅允许 0/1/2/4/5")
                url = "https://clouddownload.115.com/web/?ac=task_clear"
                body, _ = fetch(url, urlencode({"flag": flag}).encode("utf-8"),
                                cookie=cookie, extra_headers=WEB_UA)
                self._send(body)
            elif path == "/api115/share/list":
                # 分享链接文件列表：snap 接口纯转发
                # （接口方案参考开源实现 115sharebatchsave / alist 的 snap+receive 流程）
                cookie = params.get("cookie", "")
                share_code = str(params.get("share_code", "")).strip()
                receive_code = str(params.get("receive_code", "")).strip()
                if not re.fullmatch(r"[0-9a-zA-Z]{5,20}", share_code):
                    return self._send_error("无效的 share_code")
                if receive_code and not re.fullmatch(r"[0-9a-zA-Z]{1,10}", receive_code):
                    return self._send_error("无效的 receive_code（提取码）")
                try:
                    offset = int(params.get("offset") or 0)
                    limit = int(params.get("limit") or 100)
                except (TypeError, ValueError):
                    return self._send_error("offset/limit 必须为整数")
                if offset < 0:
                    return self._send_error("offset 不能为负数")
                limit = min(max(limit, 1), 1150)  # 与文件列表一致，单页上限 1150
                url = "https://webapi.115.com/share/snap?" + urlencode({
                    "share_code": share_code, "receive_code": receive_code,
                    "offset": offset, "limit": limit, "cid": "",
                })
                body, _ = fetch(url, timeout=30, cookie=cookie, extra_headers=WEB_UA)
                self._send(body)
            elif path == "/api115/share/save":
                # 分享转存：可选先建文件夹（files/add），再 share/receive 批量转存
                # （接口方案参考开源实现 115sharebatchsave / alist 的 snap+receive 流程）
                cookie = params.get("cookie", "")
                share_code = str(params.get("share_code", "")).strip()
                receive_code = str(params.get("receive_code", "")).strip()
                if not re.fullmatch(r"[0-9a-zA-Z]{5,20}", share_code):
                    return self._send_error("无效的 share_code")
                if receive_code and not re.fullmatch(r"[0-9a-zA-Z]{1,10}", receive_code):
                    return self._send_error("无效的 receive_code（提取码）")
                file_ids = params.get("file_ids") or []
                if not isinstance(file_ids, list):
                    file_ids = [file_ids]
                file_ids = [str(f).strip() for f in file_ids if str(f).strip()]
                if not file_ids:
                    return self._send_error("file_ids 为空")
                if len(file_ids) > 1150:
                    return self._send_error("单次最多转存 1150 项")
                for f in file_ids:
                    if not re.fullmatch(r"\d{1,20}", f):
                        return self._send_error("非法的文件 id")
                # 目标目录 cid：字符串处理（18~19 位 cid 超出 JS 安全整数，不做数值转换）
                cid = str(params.get("cid") or "0").strip()
                if not re.fullmatch(r"\d{1,20}", cid):
                    return self._send_error("无效的目标目录 cid")
                # 新文件夹名：剥掉路径分隔符与控制字符，防注入路径/怪异名称，截断 100 字
                new_folder = re.sub(r"[/\\\x00-\x1f\x7f]", "",
                                    str(params.get("new_folder") or "")).strip()[:100]
                uid = lixian_uid_from_cookie(cookie)
                if not uid:
                    return self._send_error("无法从 cookie 解析 UID，请确认 CK 包含 UID 字段")
                created_folder = ""
                if new_folder:
                    body, _ = fetch("https://webapi.115.com/files/add",
                                    urlencode({"pid": cid, "cname": new_folder}).encode("utf-8"),
                                    cookie=cookie, extra_headers=WEB_UA)
                    resp = json.loads(body.decode("utf-8", "replace"))
                    if not isinstance(resp, dict) or not resp.get("state"):
                        msg = ""
                        if isinstance(resp, dict):
                            msg = resp.get("error") or resp.get("error_msg") or ""
                        return self._send_error("新建文件夹失败：" + (msg or "115 返回失败"))
                    # 新目录 cid 可能在顶层或 data.cid，取不到则中止（不能静默存错位置）
                    new_cid = resp.get("cid")
                    if new_cid is None and isinstance(resp.get("data"), dict):
                        new_cid = resp["data"].get("cid")
                    if new_cid is None or str(new_cid) == "":
                        return self._send_error("新建文件夹成功但未返回 cid，请稍后在网盘中确认")
                    cid = str(new_cid)
                    created_folder = new_folder
                form = {"user_id": uid, "share_code": share_code,
                        "receive_code": receive_code, "file_id": ",".join(file_ids)}
                if cid != "0":
                    form["cid"] = cid
                body, _ = fetch("https://webapi.115.com/share/receive",
                                urlencode(form).encode("utf-8"),
                                cookie=cookie, extra_headers=WEB_UA)
                # 往透传的 JSON 里注入实际落点信息，供前端日志展示；
                # 解析失败（非 JSON 响应）则原样透传，由前端容错展示
                try:
                    resp = json.loads(body.decode("utf-8", "replace"))
                except Exception:
                    self._send(body)
                    return
                if isinstance(resp, dict):
                    resp["_proxy_saved_cid"] = cid
                    if created_folder:
                        resp["_proxy_created_folder"] = created_folder
                self._send(json.dumps(resp, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/dup/list":
                # 文件去重：文件列表纯转发（参数白名单化，只允许 aid/cid/limit/offset/show_dir/count_folders/cur）
                # body: {cookie, cid, offset, limit}
                cookie = params.get("cookie", "")
                # 前端以字符串形式传 cid：115 的 cid 可达 18~19 位，超出 JS Number
                # 安全整数，若以 JSON 数字传输已在浏览器端静默丢精度（无法在此挽回）
                try:
                    cid = int(params.get("cid") or 0)
                    offset = int(params.get("offset") or 0)
                    limit = int(params.get("limit") or 1150)
                except (TypeError, ValueError):
                    return self._send_error("cid/offset/limit 必须为整数")
                if cid < 0 or offset < 0:
                    return self._send_error("cid/offset 不能为负数")
                limit = min(max(limit, 1), 1150)  # 115 单页上限 1150
                show_dir = 1 if str(params.get("show_dir", "1")) == "1" else 0
                # cur=1 只罗列当前目录（cid 生效）；cur=0 为整树遍历模式，
                # 115 在该模式下无视 cid（恒回根目录），仅允许前端显式指定
                cur = 0 if str(params.get("cur", "1")) == "0" else 1
                qs = urlencode({
                    "aid": 1, "cid": cid, "limit": limit, "offset": offset,
                    "show_dir": show_dir, "count_folders": 1,
                    "cur": cur, "format": "json",
                })
                # 大目录时 115 响应慢，列表请求单独放宽到 60s；瞬时 SSL EOF、
                # 超时或连接重置由后端自动重试，避免一次网络抖动中断整个扫描。
                body, _ = _115_raw_with_retry(
                    FILES_API_URL + "?" + qs, cookie, timeout=60,
                    stage="读取115目录失败", retries=2)
                self._send(body)
            elif path == "/api115/dup/delete":
                # 文件去重：批量删除进回收站（rb/delete，可恢复），fids ≤200 纯数字
                cookie = params.get("cookie", "")
                fids = params.get("fids") or []
                if not isinstance(fids, list):
                    fids = [fids]
                fids = [str(f).strip() for f in fids if str(f).strip()]
                if not fids:
                    return self._send_error("fids 为空")
                if len(fids) > 200:
                    return self._send_error("单次最多删除 200 个文件")
                for f in fids:
                    if not re.fullmatch(r"\d{1,20}", f):
                        return self._send_error("非法的文件 id")
                # 去重删除不可逆(虽进回收站)：不信任 115 的整体 state，删完逐项核对。
                # parents 是前端告诉我们每个文件所在目录的 cid，用于删后确认"不在原目录了"。
                parents = params.get("parents")
                parents = parents if isinstance(parents, dict) else {}
                result = _delete_files_verified(cookie, fids, parents)
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/send":
                try:
                    stage = str(params.get("stage") or "").strip().lower()
                    if stage not in ("start", "progress", "success", "error", "attention", "test"):
                        stage = ""
                    notify = _resolved_notify_config(params.get("notify") or {})
                    if stage == "test":
                        result = send_task_notification(
                            notify, params.get("title") or "115 智能托管",
                            params.get("content") or "通知测试成功，本机后端可以正常发送消息。",
                            "success", url="")
                    else:
                        # 页面当前启用的通知配置立即成为队列发送配置，避免消息已入队
                        # 但后台仍读取旧的 disabled 配置，直到用户再次点保存才集中补发。
                        _save_notify_config(notify)
                        result = queue_notification(
                            notify, params.get("title") or "115 智能托管",
                            params.get("content") or "任务状态已更新。", stage,
                            "manual_task", "")
                    self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
                except (ValueError, HTTPError, URLError) as exc:
                    return self._send_error(("通知发送失败：" + str(exc))[:180])
            elif path == "/api115/notify/system_pull":
                items = []
                with SYSTEM_NOTIFY_LOCK:
                    try:
                        with open(SYSTEM_NOTIFY_FILE, "r", encoding="utf-8") as _f:
                            for _line in _f:
                                _line = _line.strip()
                                if _line:
                                    try:
                                        items.append(json.loads(_line))
                                    except ValueError:
                                        pass
                        open(SYSTEM_NOTIFY_FILE, "w").close()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        pass
                self._send(json.dumps({"state": 1, "items": items[-20:]}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/config":
                action = str(params.get("action") or "load")
                if action == "save":
                    _save_notify_config(params.get("notify") or {})
                    result = {"state": 1, "notify": _masked_notify_config()}
                elif action == "clear":
                    _clear_private_config(NOTIFY_CONFIG_FILE)
                    # 清除配置的同时取消队列里未发送的通知，
                    # 避免日后重新开启时把过期消息补发出去。
                    with NOTIFY_LOCK, _notify_db() as db:
                        db.execute("""UPDATE notices SET status='cancelled',updated_at=?
                            WHERE status IN ('pending','retrying')""", (time.time(),))
                        db.commit()
                    result = {"state": 1, "notify": {}}
                else:
                    result = {"state": 1, "notify": _masked_notify_config()}
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/records":
                result = {"state": 1, "records": notification_records(params.get("limit") or 100),
                          "summary": notification_summary(params.get("days") or 1)}
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/retry":
                notice_id = str(params.get("notice_id") or "")
                if not re.fullmatch(r"N[0-9-]+[A-F0-9]+", notice_id):
                    return self._send_error("通知编号无效")
                if not retry_notification(notice_id):
                    return self._send_error("没有找到可重发的通知（仅失败或重试中的通知可以重发）")
                self._send(json.dumps({"state": 1, "notice_id": notice_id}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/report":
                # v59 起仅保留日报；days 参数兼容旧前端，忽略其取值。
                config = _load_notify_config()
                result = queue_task_report(config, "manual_report")
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/notify/task-run":
                stats = params.get("stats") if isinstance(params.get("stats"), dict) else {}
                safe = {key: max(0, min(int(stats.get(key) or 0), 1000000)) for key in
                        ("scanned", "recognized", "renamed", "moved", "subtitles",
                         "cleaned", "success", "failed", "attention_count")}
                record_task_run(safe, str(params.get("mode") or "manual")[:20],
                                max(0, min(float(params.get("duration_seconds") or 0), 86400)))
                self._send(b'{"state":1}')
            elif path == "/api115/diagnostic/export":
                result = build_diagnostic_zip(params)
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/failures/list":
                result = {"state": 1, "records": _failure_rows(params.get("limit") or 100,
                                                                  bool(params.get("include_resolved")))}
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/failures/retry-group":
                retry_record = _failure_get(str(params.get("failure_id") or ""))
                try:
                    result = retry_failure_group(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                _notify_failure_retry_result(result, [retry_record] if retry_record else [],
                                             automatic=False)
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/failures/retry":
                retry_record = _failure_get(str(params.get("failure_id") or ""))
                try:
                    result = retry_failure_record(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:300])
                _notify_failure_retry_result(result, [retry_record] if retry_record else [],
                                             automatic=False)
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/failures/reconcile":
                try:
                    result = reconcile_failure_records(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/failures/clear":
                count = _clear_failure_records(resolved_only=params.get("all") is not True)
                self._send(json.dumps({"state": 1, "cleared": count},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/preview":
                # 同步版本保留给单条重新匹配等小请求；整目录识别请走 preview/start。
                try:
                    result = run_tmdb_preview(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/preview/start":
                try:
                    job_id = _start_preview_job(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:240])
                self._send(json.dumps({"state": 1, "job_id": job_id}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/preview/status":
                job_id = str(params.get("job_id") or "")
                with PREVIEW_JOB_LOCK:
                    job = PREVIEW_JOBS.get(job_id)
                    if not job:
                        return self._send_error("识别任务不存在或已过期")
                    result = {key: value for key, value in job.items() if key != "cancelled"}
                    # 结束的任务不立即删除：响应若在切后台时丢失，前端重试仍能取回结果。
                    # 过期任务在下次 start 时按 updated_at 清理。
                self._send(json.dumps(dict({"state": 1, "job_id": job_id}, **result),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/preview/cancel":
                job_id = str(params.get("job_id") or "")
                with PREVIEW_JOB_LOCK:
                    job = PREVIEW_JOBS.get(job_id)
                    if job:
                        job["cancelled"] = True
                        job["updated_at"] = time.time()
                self._send(json.dumps({"state": 1, "cancelled": bool(job)},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/search":
                # 手动纠错用：按标题搜索 TMDB，返回精简结果供用户挑选；不发送 115 CK。
                token = str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip()
                query = str(params.get("query") or "").strip()
                media_type = str(params.get("media_type") or "").strip().lower()
                language = str(params.get("language") or "zh-CN").strip() or "zh-CN"
                year = str(params.get("year") or "").strip()
                try:
                    if not query:
                        raise ValueError("请输入要搜索的影视剧名")
                    # 直查分支：TMDB 链接（类型取自链接）或纯数字 ID（类型取自下拉）。
                    direct_type, direct_id, _ = _parse_tmdb_target(
                        query, "movie" if media_type == "movie" else "tv")
                    if direct_id:
                        lookup_type = direct_type or ("movie" if media_type == "movie" else "tv")
                        entry = _tmdb_get("%s/%s" % (lookup_type, direct_id), token,
                                          {"language": language})
                        name_key = "title" if lookup_type == "movie" else "name"
                        orig_key = "original_title" if lookup_type == "movie" else "original_name"
                        date_key = "release_date" if lookup_type == "movie" else "first_air_date"
                        results = [{
                            "id": entry.get("id"),
                            "media_type": lookup_type,
                            "title": entry.get(name_key) or entry.get(orig_key) or "",
                            "original_title": entry.get(orig_key) or "",
                            "year": str(entry.get(date_key) or "")[:4],
                            "overview": str(entry.get("overview") or "")[:240],
                            "poster": entry.get("poster_path") or "",
                            "popularity": entry.get("popularity") or 0,
                        }]
                        return self._send(json.dumps(
                            {"state": 1, "results": results, "direct": True},
                            ensure_ascii=False).encode("utf-8"))
                    # 电影走 movie 库；电视剧与动漫同属 tv 库。
                    search_type = "movie" if media_type == "movie" else "tv"
                    year_hint = year if re.fullmatch(r"(?:19|20)\d{2}", year) else ""
                    multilingual = _tmdb_search_multilingual(
                        query, search_type, token, language, year_hint,
                        prefer_ja=(media_type == "anime"))
                    results = []
                    name_key = "title" if search_type == "movie" else "name"
                    orig_key = "original_title" if search_type == "movie" else "original_name"
                    date_key = "release_date" if search_type == "movie" else "first_air_date"
                    for entry in multilingual[:10]:
                        results.append({
                            "id": entry.get("id"),
                            "media_type": search_type,
                            "title": entry.get(name_key) or entry.get(orig_key) or "",
                            "original_title": entry.get(orig_key) or "",
                            "year": str(entry.get(date_key) or "")[:4],
                            "overview": str(entry.get("overview") or "")[:240],
                            "poster": entry.get("poster_path") or "",
                            "popularity": entry.get("popularity") or 0,
                            "matched_alias": entry.get("_matched_alias") or "",
                            "matched_language": entry.get("_matched_language") or "",
                            "aliases": (entry.get("_aliases") or [])[:12],
                        })
                    self._send(json.dumps({"state": 1, "results": results},
                                          ensure_ascii=False).encode("utf-8"))
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
            elif path == "/api115/tmdb/scan/start":
                try:
                    job_id = _start_manual_scan(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:240])
                self._send(json.dumps({"state": 1, "job_id": job_id}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/scan/status":
                job_id = str(params.get("job_id") or "")
                with SCAN_JOB_LOCK:
                    job = SCAN_JOBS.get(job_id)
                    if not job:
                        return self._send_error("扫描任务不存在或已过期")
                    result = {key: value for key, value in job.items() if key != "cancelled"}
                self._send(json.dumps(dict({"state": 1, "job_id": job_id}, **result),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/scan/cancel":
                job_id = str(params.get("job_id") or "")
                with SCAN_JOB_LOCK:
                    job = SCAN_JOBS.get(job_id)
                    if job:
                        job["cancelled"] = True
                        job["updated_at"] = time.time()
                self._send(json.dumps({"state": 1, "cancelled": bool(job)},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/rename":
                DIR_CACHE_LOCAL.items = {}
                DIR_CACHE_LOCAL.verified = {}
                # 批量重命名：执行前再次验证 id、名称、扩展名，防止路径与扩展名被改写。
                cookie = str(params.get("cookie") or "")
                items = params.get("items") or []
                if not cookie:
                    return self._send_error("CK 为空")
                if not isinstance(items, list) or not items:
                    return self._send_error("没有待重命名项目")
                if len(items) > 100:
                    return self._send_error("单次最多重命名 100 个文件")
                form = {}
                valid_items = []
                for item in items:
                    fid = str((item or {}).get("fid") or "").strip()
                    original = os.path.basename(str((item or {}).get("original") or ""))
                    new_name = str((item or {}).get("new_name") or "").strip()
                    if not re.fullmatch(r"\d{1,20}", fid):
                        return self._send_error("非法的文件 id")
                    if not new_name or len(new_name) > 255 or _safe_media_name(new_name) != new_name:
                        return self._send_error("新文件名包含非法字符或超过 255 字符")
                    old_ext = os.path.splitext(original)[1].lower()
                    new_ext = os.path.splitext(new_name)[1].lower()
                    if old_ext not in VIDEO_EXTS or old_ext != new_ext:
                        return self._send_error("重命名必须保留原视频扩展名")
                    form["files_new_name[%s]" % fid] = new_name
                    valid_items.append((item, original, new_name))
                try:
                    entries = [{"fid": str(item.get("fid") or "").strip(), "original": original,
                                "new_name": new_name,
                                "source_cid": str((item or {}).get("source_cid") or "")}
                               for item, original, new_name in valid_items]
                    outcome = _batch_rename_115(cookie, entries)
                    failure_context = {
                        "include_subtitles": params.get("include_subtitles") is not False,
                        "subtitle_keep_language": params.get("subtitle_keep_language") is not False,
                        "subtitle_keep_type": params.get("subtitle_keep_type") is not False}
                    results_out, subtitle_results = [], []
                    for item, original, new_name in valid_items:
                        fid = str(item.get("fid") or "").strip()
                        error = outcome.get(fid, "") if fid in outcome else ""
                        if error:
                            failure_id = _save_failure_record(item, "rename", error, "manual",
                                                              failure_context)
                            results_out.append({"fid": fid, "state": 0, "message": error,
                                                "failure_id": failure_id})
                            continue
                        # 视频已确认改名成功：字幕的任何问题都只记在字幕上，不影响视频结果。
                        if params.get("include_subtitles") is not False:
                            try:
                                subtitle_results.extend(_rename_sidecars(
                                    cookie, str((item or {}).get("source_cid") or ""),
                                    original, new_name, None,
                                    params.get("subtitle_keep_language") is not False,
                                    params.get("subtitle_keep_type") is not False))
                            except Exception as exc:
                                subtitle_results.append({"fid": "", "state": 0, "original": original,
                                                         "new_name": "", "message": str(exc)[:100]})
                        results_out.append({"fid": fid, "state": 1, "new_name": new_name})
                    ok_count = sum(1 for r in results_out if r["state"])
                    response = {"state": 1, "success": ok_count, "failed": len(results_out) - ok_count,
                                "results": results_out}
                    if params.get("include_subtitles") is not False:
                        response["subtitle_results"] = subtitle_results
                except Exception as exc:
                    message = _scrub_diagnostic_text(exc)[:300] or type(exc).__name__
                    failed_results = []
                    failure_context = {
                        "include_subtitles": params.get("include_subtitles") is not False,
                        "subtitle_keep_language": params.get("subtitle_keep_language") is not False,
                        "subtitle_keep_type": params.get("subtitle_keep_type") is not False}
                    for item, original, new_name in valid_items:
                        failure_id = _save_failure_record(item, "rename", message, "manual",
                                                          failure_context)
                        failed_results.append({"fid": str(item.get("fid") or ""), "state": 0,
                                               "message": message, "failure_id": failure_id})
                    response = {"state": 1, "success": 0, "failed": len(failed_results),
                                "results": failed_results, "message": message}
                self._send(json.dumps(response, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/organize":
                try:
                    response = _run_manual_organize(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:240])
                self._send(json.dumps(response, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/organize/start":
                try:
                    job_id = _start_organize_job(params)
                except ValueError as exc:
                    return self._send_error(str(exc)[:240])
                self._send(json.dumps({"state": 1, "job_id": job_id}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/organize/status":
                job_id = str(params.get("job_id") or "")
                with ORGANIZE_JOB_LOCK:
                    job = ORGANIZE_JOBS.get(job_id)
                    if not job:
                        return self._send_error("整理任务不存在或已过期")
                    result = {k: v for k, v in job.items() if k != "cancelled"}
                self._send(json.dumps(dict({"state": 1, "job_id": job_id}, **result),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/organize/cancel":
                job_id = str(params.get("job_id") or "")
                with ORGANIZE_JOB_LOCK:
                    job = ORGANIZE_JOBS.get(job_id)
                    if job and job.get("status") == "running":
                        job["cancelled"] = True
                        job["updated_at"] = time.time()
                self._send(json.dumps({"state": 1, "cancelled": bool(job)}, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/media_hook/config":
                action = str(params.get("action") or "load")
                try:
                    if action == "save":
                        _save_media_hook_config(params.get("hook") or {})
                    elif action == "clear":
                        _clear_private_config(MEDIA_HOOK_CONFIG_FILE)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                self._send(json.dumps({"state": 1, "hook": _masked_media_hook_config()},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/ai/config":
                action = str(params.get("action") or "load")
                try:
                    if action == "save":
                        _save_ai_config(params.get("ai") or {})
                    elif action == "clear":
                        _clear_private_config(AI_CONFIG_FILE)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                self._send(json.dumps({"state": 1, "ai": _masked_ai_config()},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/ai/test":
                cfg = dict(_load_ai_config())
                if not (cfg.get("base_url") and cfg.get("api_key") and cfg.get("model")):
                    return self._send_error("请先填写并保存接口地址、密钥和模型")
                samples = params.get("samples")
                if not isinstance(samples, list) or not samples:
                    samples = AI_TEST_SAMPLES
                samples = [str(x).strip()[:200] for x in samples if str(x).strip()][:12]
                token = str(params.get("tmdb_token") or DEFAULT_TMDB_TOKEN).strip()
                language = str(params.get("language") or "zh-CN").strip() or "zh-CN"
                results = _ai_run_test(cfg, samples, token, language)
                ok = sum(1 for r in results if r.get("verdict") == "ok")
                self._send(json.dumps({"state": 1, "results": results, "total": len(results),
                                       "ok": ok, "model": cfg.get("model")},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/media_hook/refresh":
                # 手动/外部触发：paths 为空时用最近一次整理的目标目录
                hook_cfg = dict(_load_media_hook_config())
                override = params.get("hook")
                if isinstance(override, dict):
                    hook_cfg.update({k: v for k, v in override.items() if v not in (None, "")})
                hook_cfg["enabled"] = True
                paths = params.get("paths")
                if not isinstance(paths, list) or not paths:
                    return self._send_error("没有需要刷新的目录")
                result = trigger_media_refresh([str(x) for x in paths[:50]], hook_cfg)
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/undo/list":
                self._send(json.dumps(list_undo_batches(params.get("limit") or 20),
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/undo":
                # 撤销整理：undo_log.json 只含操作明细，不含 cookie；默认撤销最近一批。
                cookie = str(params.get("cookie") or "")
                if not cookie:
                    return self._send_error("CK 为空")
                batch_id = str(params.get("batch_id") or "").strip()
                if batch_id and not re.fullmatch(r"[0-9a-f]{1,32}", batch_id):
                    return self._send_error("无效的批次 id")
                try:
                    result = undo_tmdb_batch(cookie, batch_id)
                except ValueError as exc:
                    return self._send_error(str(exc)[:180])
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/auto/start":
                try:
                    config = _validate_auto_config(params)
                except ValueError as exc:
                    return self._send_error(str(exc))
                interval = config["interval_minutes"]
                old_stop = None
                with AUTO_LOCK:
                    old_stop = AUTO_JOB.get("stop")
                    stop_event = threading.Event()
                    next_run = time.time() if params.get("run_now", True) else time.time() + interval * 60
                    AUTO_JOB.update({"enabled": True, "running": False, "config": config,
                                     "next_run": next_run,
                                     "last_run": None, "last_result": None, "started_at": None,
                                     "stop": stop_event, "watch_pending_trigger": False})
                if old_stop:
                    old_stop.set()
                _persist_auto_job(True, config, next_run)
                threading.Thread(target=_auto_worker, args=(stop_event,), daemon=True).start()
                self._send(json.dumps({"state": 1, "enabled": True, "interval_minutes": interval,
                                       "next_run": next_run},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/auto/stop":
                with AUTO_LOCK:
                    stop_event = AUTO_JOB.get("stop")
                    AUTO_JOB.update({"enabled": False, "next_run": None, "config": None,
                                     "watch_pending_trigger": False})
                if stop_event:
                    stop_event.set()
                _persist_auto_job(False)
                self._send(b'{"state":1,"enabled":false}')
            elif path == "/api115/tmdb/watch/start":
                # 目录体积监听自己的开关，跟"定时自动整理"完全独立：不要求
                # AUTO_JOB["enabled"]，可以单独开启/更新参数。监听线程
                # （_dir_size_watcher）本来就是常驻的，这里更新 WATCH_JOB 之后
                # 它下一轮循环会自动读到新配置，不需要重启线程。
                try:
                    config = _validate_auto_config(params)
                except ValueError as exc:
                    return self._send_error(str(exc))
                with AUTO_LOCK:
                    WATCH_JOB.update({"enabled": True, "config": config})
                _persist_watch_job(True, config)
                self._send(json.dumps({"state": 1, "enabled": True,
                                       "watch_interval_seconds": config.get("watch_interval_seconds"),
                                       "watch_active_interval_seconds":
                                           config.get("watch_active_interval_seconds"),
                                       "watch_stable_rounds": config.get("watch_stable_rounds")},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/watch/stop":
                with AUTO_LOCK:
                    WATCH_JOB.update({"enabled": False, "config": None})
                _persist_watch_job(False)
                self._send(b'{"state":1,"enabled":false}')
            elif path == "/api115/tmdb/auto/interval":
                try:
                    interval = int(params.get("interval_minutes"))
                except (TypeError, ValueError):
                    return self._send_error("自动扫描间隔无效")
                if interval < 1 or interval > 10080:
                    return self._send_error("扫描间隔必须在 1 分钟到 7 天之间")
                with AUTO_LOCK:
                    if not AUTO_JOB.get("enabled") or not isinstance(AUTO_JOB.get("config"), dict):
                        return self._send_error("定时自动整理尚未开启")
                    config = dict(AUTO_JOB["config"])
                    config["interval_minutes"] = interval
                    for key in ("client_timezone", "client_utc_offset_minutes", "client_time_ms"):
                        if key in params:
                            config[key] = params[key]
                    next_run = time.time() + interval * 60
                    AUTO_JOB["config"] = config
                    AUTO_JOB["next_run"] = next_run
                _persist_auto_job(True, config, next_run)
                self._send(json.dumps({"state": 1, "enabled": True,
                                       "interval_minutes": interval, "next_run": next_run},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/auto/status":
                with AUTO_LOCK:
                    result = {key: AUTO_JOB.get(key) for key in
                              ("enabled", "running", "next_run", "last_run", "last_result")}
                    result["progress"] = AUTO_JOB.get("progress") if AUTO_JOB.get("running") else None
                    watch_config = WATCH_JOB.get("config") or {}
                    result["watch_enabled"] = bool(WATCH_JOB.get("enabled"))
                    result["watch_interval_seconds"] = watch_config.get("watch_interval_seconds")
                    result["watch_active_interval_seconds"] = watch_config.get("watch_active_interval_seconds")
                    result["watch_stable_rounds"] = watch_config.get("watch_stable_rounds")
                result["state"] = 1
                self._send(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/auto/run":
                with AUTO_LOCK:
                    config = dict(AUTO_JOB.get("config") or {})
                    running = AUTO_JOB.get("running")
                if running:
                    return self._send_error("自动整理任务正在运行")
                if config and AUTO_JOB.get("enabled"):
                    # 前端会附带当前表单配置；立即扫描时同步更新后续定时任务。
                    if params.get("source_cids") or params.get("source_cid"):
                        try:
                            config = _validate_auto_config(params)
                        except ValueError as exc:
                            return self._send_error(str(exc))
                    with AUTO_LOCK:
                        AUTO_JOB["config"] = config
                        AUTO_JOB["next_run"] = time.time()
                    _persist_auto_job(True, config, time.time())
                else:
                    try:
                        config = _validate_auto_config(params)
                    except ValueError as exc:
                        return self._send_error(str(exc))
                    with AUTO_LOCK:
                        if AUTO_JOB.get("running"):
                            return self._send_error("自动整理任务正在运行")
                        AUTO_JOB["running"] = True
                    try:
                        threading.Thread(target=_run_once_worker, args=(config,), daemon=True).start()
                    except Exception:
                        with AUTO_LOCK:
                            AUTO_JOB["running"] = False
                            AUTO_JOB["started_at"] = None
                        raise
                self._send(json.dumps({"state": 1, "message": "已安排立即扫描"},
                                      ensure_ascii=False).encode("utf-8"))
            elif path == "/api115/tmdb/auto/cancel":
                # 注意：这个接口专门用来打断正在跑的整理任务，所以不能放进
                # ORGANIZE_EXEC_PATHS——那样会先去抢 ORGANIZE_EXEC_LOCK，
                # 而这把锁正被要取消的任务本身占着，会直接卡死取消请求。
                with AUTO_LOCK:
                    is_running = bool(AUTO_JOB.get("running"))
                    if is_running:
                        AUTO_JOB["cancel_requested"] = True
                if not is_running:
                    return self._send_error("当前没有正在运行的整理任务")
                self._send(json.dumps({"state": 1, "message": "已请求取消，正在停止当前任务"},
                                      ensure_ascii=False).encode("utf-8"))
            else:  # /api115/logout
                # 踢指定设备下线：前端 POST 过来，后端内部用 GET + 查询参数转发
                cookie = params.get("cookie", "")
                ssoent = params.get("ssoent", "")
                url = ("https://passportapi.115.com/app/1.0/web/1.0/logout/mange?"
                       + urlencode({"ssoent": ssoent}))
                body, _ = fetch(url, cookie=cookie)
                self._send(body)
        except Exception as e:
            detail = str(e)[:240] if path == "/api115/dup/list" else type(e).__name__
            _record_diagnostic("error", "http_post", detail, {"path": path})
            # 只回显异常类型名，避免异常文本里夹带上游 URL / 敏感信息
            if path == "/api115/result":
                self._send_error(f"获取 cookie 失败: {type(e).__name__}")
            elif path == "/api115/dup/list":
                self._send_error(detail)
            else:
                self._send_error(f"转发 115 失败: {type(e).__name__}")

    def _serve_static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        # 白名单：配置、数据库、撤销记录等都在同一目录，绝不能被 GET 读走。
        if (path.lstrip("/") not in STATIC_WHITELIST and
                not STATIC_ASSET_RE.fullmatch(path.lstrip("/"))):
            self._send(b"404 Not Found", "text/plain; charset=utf-8", 404)
            return
        fpath = os.path.realpath(os.path.join(BASE_DIR, path.lstrip("/")))
        in_base_dir = fpath == BASE_DIR or fpath.startswith(BASE_DIR + os.sep)
        if not in_base_dir or not os.path.isfile(fpath):
            self._send(b"404 Not Found", "text/plain; charset=utf-8", 404)
            return
        ext = os.path.splitext(fpath)[1].lower()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
            ".json": "application/json; charset=utf-8",
            ".webmanifest": "application/manifest+json",
        }.get(ext, "application/octet-stream")
        with open(fpath, "rb") as f:
            # _send 已统一返回 Cache-Control: no-store，版本入口不会被长期缓存。
            self._send(f.read(), ctype)


def _bind_embedded_with_retry(retry_fd):
    """只重试端口占用。短暂自动重试后，阻塞等待壳传来的下一次重试。"""
    with selectors.DefaultSelector() as wake:
        wake.register(retry_fd, selectors.EVENT_READ)
        remaining = 4
        while True:
            try:
                return LocalHTTPServer(("127.0.0.1", PORT), Handler)
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE:
                    raise

            if remaining:
                remaining -= 1
                timeout = 0.5
            else:
                print(f"端口 {PORT} 仍被占用，等待 App 请求重试", flush=True)
                timeout = None
            if wake.select(timeout):
                if not os.read(retry_fd, 4096):
                    raise OSError(errno.EPIPE, "后端重试通道已关闭")
                remaining = 4


if __name__ == "__main__":
    # 安全要求：必须只绑定 127.0.0.1（本机回环），严禁改为 0.0.0.0 或其它地址，
    # 否则局域网内任何设备都能访问本代理并调用 /api115/* 接口，CK 将暴露给网络。
    # 嵌入模式必须保持固定 WebView origin，只绑定 PORT（默认 8090）；
    # 独立命令行模式仍允许候补端口，并同步更新来源白名单。
    _load_persisted_diagnostics()
    server = None
    actual_port = PORT
    embedded = bool(os.environ.get("CK115_EMBEDDED"))
    retry_fd = os.environ.get("CK115_RETRY_FD") if embedded else None
    port_attempts = 1 if embedded else PORT_FALLBACK_RANGE
    if retry_fd is not None:
        try:
            server = _bind_embedded_with_retry(int(retry_fd))
        except (OSError, ValueError) as exc:
            print(f"后端无法绑定 127.0.0.1:{PORT}：{exc}", flush=True)
            sys.exit(1)
    else:
        for candidate in range(PORT, PORT + port_attempts):
            try:
                server = LocalHTTPServer(("127.0.0.1", candidate), Handler)
                actual_port = candidate
                break
            except OSError:
                continue
    if server is None:
        print(f"端口 {PORT}~{PORT + port_attempts - 1} 全部被占用，请稍后再试")
        sys.exit(1)
    _record_diagnostic("info", "startup", "后端已启动 v%d" % PROXY_VERSION)
    if actual_port != PORT:
        ALLOWED_ORIGINS.clear()
        ALLOWED_ORIGINS.update(_build_allowed_origins(actual_port))
        print(f"端口 {PORT} 被占用，已自动改用 {actual_port}")
    if EMBEDDED_MODE and BOOT_TOKEN:
        # 在启用后台任务之前迁移已有配置；任一失败时保留原文件并停止启动。
        try:
            for config_path in (NOTIFY_CONFIG_FILE, MEDIA_HOOK_CONFIG_FILE, AUTO_CONFIG_FILE,
                                WATCH_CONFIG_FILE, AI_CONFIG_FILE):
                _read_private_config(config_path)
        except Exception:
            server.server_close()
            raise
    elif not ALLOW_CLI_PLAINTEXT_CONFIG and not os.environ.get("CK115_EMBEDDED"):
        print("命令行模式默认仅在内存中保存含凭据的配置。")
    # 候补端口构造失败时会触发清理；成功绑定后再重置本次运行的停止标志。
    # SQLite 启动时完成初始化，运行期每连接仍检查版本以支持同路径重建。
    with _organizer_db():
        pass
    with _notify_db():
        pass
    SERVER_STOPPING.clear()
    NOTIFY_STOP.clear()
    DIR_WATCH_STOP.clear()
    _migrate_notify_config_v55()
    _migrate_notices_v58()
    _migrate_notices_v84()
    threading.Thread(target=_notification_service_worker, daemon=True).start()
    threading.Thread(target=_dir_size_watcher, daemon=True).start()
    threading.Thread(target=_job_watchdog, daemon=True).start()
    restored_auto = _restore_auto_job()
    restored_watch = _restore_watch_job()
    print(f"115CK 后端 v{PROXY_VERSION} · 支持快速关闭")
    if restored_auto:
        print("已恢复上次的定时自动整理任务")
    if restored_watch:
        print("已恢复上次的目录体积监听配置")
    print(f"服务已启动：http://localhost:{actual_port}")
    print("在浏览器中打开上面的地址即可（Ctrl+C 停止）")
    try:
        server.serve_forever(poll_interval=0.05)
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        NOTIFY_STOP.set()
        NOTIFY_WAKE.set()
        DIR_WATCH_STOP.set()
        server.server_close()
        print("后端已关闭，端口已释放")
