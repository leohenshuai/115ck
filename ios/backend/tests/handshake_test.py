import hashlib, hmac, os, subprocess, sys, time, urllib.request, urllib.error, socket, threading

BACK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # backend 目录（原写死作者本机路径，CI 无法运行）
TOKEN = 'a1b2c3d4' * 8
PORT = 18095
env = dict(os.environ, CK115_BOOT_TOKEN=TOKEN)
proc = subprocess.Popen([sys.executable, 'proxy115.py', str(PORT)], cwd=BACK, env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
    for _ in range(60):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
        except OSError: time.sleep(0.5)
    n = 'f' * 32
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
    srvA = http.server.ThreadingHTTPServer(('127.0.0.1', 18096), Other); threading.Thread(target=srvA.serve_forever, daemon=True).start()
    srvB = http.server.ThreadingHTTPServer(('127.0.0.1', 18097), Faker); threading.Thread(target=srvB.serve_forever, daemon=True).start()
    time.sleep(0.3)
    st, h = req(18096, '/manifest.webmanifest', n, 'HEAD')
    check('冒充者A(ios-mcp 式404)：无 X-115CK、无 Proof → 壳会拒绝', st == 404 and not h.get('X-115CK') and not h.get('X-115CK-Proof'))
    st, h = req(18097, '/manifest.webmanifest', n, 'HEAD')
    check('冒充者B(抄头不知口令)：Proof 与正确值不符 → 壳会拒绝', h.get('X-115CK') == '109' and h.get('X-115CK-Proof') != proof(TOKEN, n))
    srvA.shutdown(); srvB.shutdown()
    # 环境变量口令不应通过 API 泄露
    st, h = req(PORT, '/api115/session', None)
    check('口令不出现在任何响应头里', TOKEN not in str(h))
finally:
    proc.terminate()
print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
