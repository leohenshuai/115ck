"""冒烟测试：不联网。用法：cd ios/backend && python3 tests/smoke_test.py"""
import json, os, re, subprocess, sys, tempfile, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
BACK = os.path.dirname(HERE)
sys.path.insert(0, BACK)
fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


import p115_lixian_crypto as c  # noqa: E402
enc = c.lixian_encrypt(b'{"url":"magnet:?xt=urn:btih:abc"}')
check("lixian_encrypt 输出 base64", bool(re.fullmatch(r"[A-Za-z0-9+/=]+", enc if isinstance(enc, str) else enc.decode())))

import proxy115 as p  # noqa: E402
check("_swallow 不抛异常", p._swallow("t", ValueError("x")) is None)
check("已 TMDB 命名识别", p._already_tmdb_named("Show {tmdb-123}.mkv") and not p._already_tmdb_named("Show.S01E01.mkv"))
check("静态正则只放行扁平资源", bool(p.STATIC_ASSET_RE.fullmatch("js/07-tmdb.js")) and
      not p.STATIC_ASSET_RE.fullmatch("js/../undo_log.json") and not p.STATIC_ASSET_RE.fullmatch("auto_job_config.json"))
check("check_cookie 空 CK 判无效", p.check_cookie("")["valid"] is False)
r = p.api_health_probe("")
check("体检无 CK 时跳过需登录项", all(i.get("skipped") for i in r["items"] if i["name"] != "扫码取 token"))

# index.html 引用的每个 js/css 都存在且被白名单放行
html = open(os.path.join(BACK, "index.html"), encoding="utf-8").read()
refs = re.findall(r'(?:src|href)="((?:js|css)/[^"]+)"', html)
check("拆分资源全部存在", refs and all(os.path.isfile(os.path.join(BACK, x)) for x in refs))
check("拆分资源全部可被后端放行", all(p.STATIC_ASSET_RE.fullmatch(x) for x in refs))
for f in refs:
    if f.endswith(".js"):
        ok = subprocess.run(["node", "--check", os.path.join(BACK, f)], capture_output=True).returncode == 0
        check("JS 语法 " + f, ok)

# 真起后端：静态资源 200，敏感文件 404
port = 18090
proc = subprocess.Popen([sys.executable, os.path.join(BACK, "proxy115.py"), str(port)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=BACK)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=1); break
        except Exception:
            time.sleep(0.5)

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

print("\n%d 项失败" % len(fails) if fails else "\n全部通过")
sys.exit(1 if fails else 0)
