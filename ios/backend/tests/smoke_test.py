"""冒烟测试：仅回环 HTTP，不访问外网。用法：cd ios/backend && python3 tests/smoke_test.py

健康探针的 fetch 使用 mock；审计钩子同时阻止本进程及后端子进程访问非回环地址。
真实子进程仅用于验证 Python 后端静态资源路由，不执行 ObjC 壳。
"""
import hashlib, hmac, json, os, re, secrets, socket, subprocess, sys, tempfile, time, urllib.request
from unittest.mock import patch

# 同一防护也通过 -c 安装到后端子进程，禁止外部 DNS 查询及 TCP 连接。
OFFLINE_GUARD = '''
import sys

def _offline_audit(event, args):
    if event == "socket.getaddrinfo":
        host = args[0]
    elif event == "socket.connect":
        address = args[1]
        host = address[0] if isinstance(address, tuple) else None
    else:
        return
    if host not in ("127.0.0.1", "::1", "localhost", b"127.0.0.1", b"::1", b"localhost"):
        raise RuntimeError("offline test blocked non-loopback networking")

sys.addaudithook(_offline_audit)
'''
exec(OFFLINE_GUARD)
HERE = os.path.dirname(os.path.abspath(__file__))
BACK = os.path.dirname(HERE)
sys.path.insert(0, BACK)
fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


# 现有 CI 已运行本脚本，将新增扫描回归接入此入口，无需改 workflow。
scan_tests = subprocess.run([sys.executable, os.path.join(HERE, "test_secret_scan.py")],
                            capture_output=True, text=True, timeout=60)
print(scan_tests.stdout + scan_tests.stderr, end="")
check("合成凭据扫描回归", scan_tests.returncode == 0)

import p115_lixian_crypto as c  # noqa: E402
enc = c.lixian_encrypt(b'{"url":"magnet:?xt=urn:btih:abc"}')
check("lixian_encrypt 输出 base64", bool(re.fullmatch(r"[A-Za-z0-9+/=]+", enc if isinstance(enc, str) else enc.decode())))

import proxy115 as p  # noqa: E402
check("_swallow 不抛异常", p._swallow("t", ValueError("x")) is None)
check("已 TMDB 命名识别", p._already_tmdb_named("Show {tmdb-123}.mkv") and not p._already_tmdb_named("Show.S01E01.mkv"))
check("静态正则只放行扁平资源", bool(p.STATIC_ASSET_RE.fullmatch("js/07-tmdb.js")) and
      not p.STATIC_ASSET_RE.fullmatch("js/../undo_log.json") and not p.STATIC_ASSET_RE.fullmatch("auto_job_config.json"))
with patch.object(p, "fetch", return_value=(b'{"state": true}', {})) as fetch:
    check("check_cookie 空 CK 判无效", p.check_cookie("")["valid"] is False)
    check("空 CK 校验不调用 fetch", fetch.call_count == 0)
    r = p.api_health_probe("")
    check("无 CK 仅调用一次公开扫码探针", fetch.call_count == 1 and
          fetch.call_args.args == ("https://qrcodeapi.115.com/api/1.0/web/1.0/token/", None) and
          fetch.call_args.kwargs == {"timeout": 12, "cookie": None, "extra_headers": p.WEB_UA})
public = [i for i in r["items"] if i["name"] == "扫码取 token"]
login = [i for i in r["items"] if i["name"] != "扫码取 token"]
check("无需 CK 的扫码探针解析 mock 成功", len(public) == 1 and public[0]["ok"] and
      not public[0].get("skipped") and not r["bad"])
check("体检无 CK 时跳过全部六项需登录项", len(login) == 6 and all(i.get("skipped") for i in login))

# index.html 引用的每个 js/css 都存在且被白名单放行
html = open(os.path.join(BACK, "index.html"), encoding="utf-8").read()
refs = re.findall(r'(?:src|href)="((?:js|css)/[^"]+)"', html)
check("拆分资源全部存在", refs and all(os.path.isfile(os.path.join(BACK, x)) for x in refs))
check("拆分资源全部可被后端放行", all(p.STATIC_ASSET_RE.fullmatch(x) for x in refs))
for f in refs:
    if f.endswith(".js"):
        ok = subprocess.run(["node", "--check", os.path.join(BACK, f)], capture_output=True).returncode == 0
        check("JS 语法 " + f, ok)

vault_tests = subprocess.run(["node", "--test", os.path.join(HERE, "vault_migration.test.cjs"),
                              os.path.join(HERE, "vault_face.test.cjs")],
                             capture_output=True, text=True, timeout=30)
print(vault_tests.stdout + vault_tests.stderr, end="")
check("CK 保险库迁移回归", vault_tests.returncode == 0)

# 真起后端：静态资源 200，敏感文件 404
# 先向系统申请空闲端口；释放后到子进程绑定之间仍有竞争窗口，下面用 Proof 兜底。
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    port = listener.getsockname()[1]
token = secrets.token_hex(32)  # 仅本次测试使用的合成启动口令；绝不打印。
nonce = secrets.token_hex(16)
expected = hmac.new(token.encode(), nonce.encode(), hashlib.sha256).hexdigest()
runner = OFFLINE_GUARD + '\nimport runpy; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")'
startup_log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
proc = subprocess.Popen([sys.executable, "-c", runner, os.path.join(BACK, "proxy115.py"), str(port)],
                        stdout=startup_log, stderr=startup_log, cwd=BACK,
                        env=dict(os.environ, CK115_BOOT_TOKEN=token))


def startup_error(message):
    startup_log.seek(0)
    detail = startup_log.read().replace(token, "<redacted>")
    return RuntimeError(message + "\n后端启动日志：\n" + detail)


try:
    ready = False
    for _ in range(60):
        if proc.poll() is not None:
            raise startup_error("本次后端子进程在就绪前退出")
        request = urllib.request.Request("http://127.0.0.1:%d/" % port,
                                         headers={"X-115CK-Nonce": nonce}, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=1) as response:
                if not hmac.compare_digest(response.headers.get("X-115CK-Proof", ""), expected):
                    raise startup_error("测试端口并非本次启动的子进程，拒绝复用已有服务")
            ready = proc.poll() is None
            break
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
    check("本次后端子进程就绪且启动口令 Proof 正确", ready)
    if not ready:
        raise startup_error("本次后端子进程未能就绪")

    def code(path):
        try:
            return urllib.request.urlopen("http://127.0.0.1:%d/%s" % (port, path), timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code
        except Exception:
            return -1
    check("首页 200", code("") == 200)
    check("拆分 JS 200", code(refs[0]) == 200)
    check("auto_job_config.json 404", code("auto_job_config.json") == 404)
    check("路径穿越 404", code("js/..%2Fproxy115.py") == 404)
    check("proxy115.py 404", code("proxy115.py") == 404)
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    startup_log.close()

print("\n%d 项失败" % len(fails) if fails else "\n全部通过")
sys.exit(1 if fails else 0)
