#!/usr/bin/env python3
"""密钥扫描：拦截硬编码的真实凭据（报告 P0-1 防复发）。

扫描仓库文本文件，命中以下模式即以非零码退出：
- WxPusher SPT：SPT_ 后跟 16+ 位字母数字
- WxPusher AppToken：AT_ 后跟 16+ 位字母数字
- 形如 TMDB 32 位十六进制 Key 的赋值、JSON 或 Python 字典字段
占位符（如 placeholder="SPT_..."）长度不足，不会命中。本脚本自身除外。
用法：python3 tools/check_secrets.py [扫描根目录，默认仓库根]
"""
import os
import re
import sys

PATTERNS = [
    ("WxPusher SPT", re.compile(r"SPT_[A-Za-z0-9]{16,}")),
    ("WxPusher AppToken", re.compile(r"AT_[A-Za-z0-9]{16,}")),
    ("硬编码 32 位十六进制 Key", re.compile(
        r"(?i)(?<![\w-])([\"']?)(?:tmdb[_a-z]*token|tmdb[_a-z]*key|api[_-]?key)\b\1"
        r"\s*(?:=|:)\s*([\"'])[0-9a-f]{32}\2")),
]
SKIP_DIRS = {".git", "__pycache__", "node_modules"}
SKIP_FILES = {os.path.basename(os.path.realpath(__file__)), "cacert.pem"}
TEXT_EXTS = {".py", ".js", ".html", ".css", ".m", ".yml", ".yaml", ".md",
             ".json", ".plist", ".txt", ".webmanifest"}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name in SKIP_FILES or os.path.splitext(name)[1].lower() not in TEXT_EXTS:
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, 1):
                        for label, pat in PATTERNS:
                            if pat.search(line):
                                hits.append("%s:%d: %s" % (
                                    os.path.relpath(path, root), lineno, label))
            except OSError:
                continue
    if hits:
        print("发现疑似硬编码凭据，已阻断：")
        for h in hits:
            print("  " + h)
        return 1
    print("secret scan: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
