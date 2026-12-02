"""Python 后端握手协议测试（仅本机回环 HTTP）。

验证后端 Proof 与模拟响应的协议属性；没有加载或执行 ObjC 壳，
因此不能证明 iOS 壳实际拒绝冒充者，也不是壳与后端端到端测试。
"""
import hashlib, hmac, os, secrets, subprocess, sys, tempfile, time, urllib.request, urllib.error, socket, threading

BACK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # backend 目录（原写死作者本机路径，CI 无法运行）
TOKEN = secrets.token_hex(32)  # 每次生成合成启动口令，防止复用已有服务；不打印。
# 释放后到子进程绑定仍有竞争窗口，后续随机口令 Proof 必须匹配。
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    PORT = listener.getsockname()[1]
env = dict(os.environ, CK115_BOOT_TOKEN=TOKEN)
startup_log = tempfile.TemporaryFile(mode='w+t', encoding='utf-8')
proc = subprocess.Popen([sys.executable, 'proxy115.py', str(PORT)], cwd=BACK, env=env,
                        stdout=startup_log, stderr=startup_log)


def startup_error(message):
    startup_log.seek(0)
    detail = startup_log.read().replace(TOKEN, '<redacted>')
    return RuntimeError(message + '\n后端启动日志：\n' + detail)


servers = []
fails = []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond: fails.append(name)

def req(port, path, nonce=None, method='GET'):
    r = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), method=method)
    if nonce: r.add_header('X-115CK-Nonce', nonce)
    try:
        resp = urllib.request.urlopen(r, timeout=5)
        return resp.status, resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.headers

def proof(token, nonce):
    return hmac.new(token.encode(), nonce.encode(), hashlib.sha256).hexdigest()

try:
    ready = False
    n = secrets.token_hex(16)
    for _ in range(60):
        if proc.poll() is not None:
            raise startup_error('本次后端子进程在就绪前退出')
        try:
            st, h = req(PORT, '/manifest.webmanifest', n, 'HEAD')
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
            continue
        if not hmac.compare_digest(h.get('X-115CK-Proof', ''), proof(TOKEN, n)):
            raise startup_error('测试端口并非本次启动的子进程，拒绝复用已有服务')
        ready = proc.poll() is None
        break
    check('本次后端子进程就绪且启动口令 Proof 正确', ready)
    if not ready:
        raise startup_error('本次后端子进程未能就绪')
    st, h = req(PORT, '/manifest.webmanifest', n, 'HEAD')
    check('HEAD 带 nonce → 返回 Proof 且正确', st == 200 and h.get('X-115CK-Proof') == proof(TOKEN, n))
    check('Proof 与错误口令算出的不同（口令不对就对不上）', h.get('X-115CK-Proof') != proof('wrong' * 8, n))
    st, h = req(PORT, '/', n)
    check('首页 GET 带 nonce → Proof 正确', st == 200 and h.get('X-115CK-Proof') == proof(TOKEN, n))
    st, h = req(PORT, '/nope-404', n)
    check('404 响应也带正确 Proof', st == 404 and h.get('X-115CK-Proof') == proof(TOKEN, n))
    st, h = req(PORT, '/manifest.webmanifest')
    check('不带 nonce → 有 X-115CK 但无 Proof', h.get('X-115CK') and not h.get('X-115CK-Proof'))
    st, h = req(PORT, '/manifest.webmanifest', 'short')
    check('nonce 过短被忽略（不被当作签名预言机）', not h.get('X-115CK-Proof'))
    st, h = req(PORT, '/manifest.webmanifest', 'x' * 500)
    check('nonce 过长被忽略', not h.get('X-115CK-Proof'))
    # 假冒者：抄 X-115CK 头，但不知道口令 → 无法给出对的 Proof
    fake = proof('guess' * 12, n)
    check('假冒者猜口令算出的 Proof 与真值不同', fake != proof(TOKEN, n))
    # 冒充者 A：模拟 ios-mcp——别的 App 占着端口，返回 404 JSON，没有任何 115CK 头
    import http.server
    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self): self.send_response(404); self.send_header('Content-Type','application/json'); self.send_header('MCP-Protocol-Version','2025-06-18'); self.end_headers(); self.wfile.write(b'{"error":"Not Found"}')
        do_HEAD = do_GET
        def log_message(self,*a): pass
    # 冒充者 B：恶意程序——抄了 X-115CK 头，但不知道启动口令，只能瞎猜 Proof
    class Faker(Other):
        def do_GET(self):
            self.send_response(200); self.send_header('X-115CK','109')
            self.send_header('X-115CK-Proof', hmac.new(b'guess'*10, (self.headers.get('X-115CK-Nonce') or '').encode(), hashlib.sha256).hexdigest())
            self.end_headers(); self.wfile.write(b'x')
        do_HEAD = do_GET
    # 模拟服务使用系统分配端口，避免串到机器上已有的服务。
    srvA = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Other)
    servers.append(srvA)
    threading.Thread(target=srvA.serve_forever, daemon=True).start()
    srvB = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Faker)
    servers.append(srvB)
    threading.Thread(target=srvB.serve_forever, daemon=True).start()
    st, h = req(srvA.server_port, '/manifest.webmanifest', n, 'HEAD')
    # 这里只检查模拟响应的协议属性，未运行 ObjC 壳的拒绝路径。
    check('模拟冒充者A(ios-mcp 式404)：响应无 X-115CK、无 Proof', st == 404 and not h.get('X-115CK') and not h.get('X-115CK-Proof'))
    st, h = req(srvB.server_port, '/manifest.webmanifest', n, 'HEAD')
    check('模拟冒充者B(抄头不知口令)：响应 Proof 与预期不符', h.get('X-115CK') == '109' and h.get('X-115CK-Proof') != proof(TOKEN, n))
    # 环境变量口令不应通过 API 泄露
    st, h = req(PORT, '/api115/session', None)
    check('口令不出现在任何响应头里', TOKEN not in str(h))
finally:
    for server in servers:
        server.shutdown()
        server.server_close()
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    startup_log.close()
print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
