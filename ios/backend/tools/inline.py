"""打包前把 index.html 引用的 js/css 内联回单文件（与拆分前的加载方式完全一致）。
用法：python3 ios/backend/tools/inline.py <backend目录>   —— 原地改写该目录的 index.html 并删除 js/ css/
只在 CI 的打包副本上执行，源码仓库保持拆分。"""
import os, re, shutil, sys
D = sys.argv[1]
p = os.path.join(D, "index.html")
s = open(p, encoding="utf-8").read()


def js(m):
    body = open(os.path.join(D, m.group(1)), encoding="utf-8").read()
    return "<script>\n" + body.replace("</script", "<\\/script") + "</script>"


def css(m):
    return "<style>\n" + open(os.path.join(D, m.group(1)), encoding="utf-8").read() + "</style>"


s, nj = re.subn(r'<script src="(js/[^"]+)"></script>', js, s)
s, nc = re.subn(r'<link rel="stylesheet" href="(css/[^"]+)">', css, s)
open(p, "w", encoding="utf-8").write(s)
for sub in ("js", "css", "tests"):
    shutil.rmtree(os.path.join(D, sub), ignore_errors=True)
print("inlined js=%d css=%d" % (nj, nc))
