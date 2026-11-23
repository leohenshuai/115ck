import sys, json, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # backend 目录（原写死作者本机路径，CI 无法运行）
import proxy115 as p
fails = []
def check(name, cond, extra=''):
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if not cond else ''))
    if not cond: fails.append(name)

# 隔离数据库，避免污染真实数据
tmp = tempfile.mkdtemp()
p.ORGANIZER_DB_FILE = os.path.join(tmp, 'o.db')

# —— 模拟 TMDB：按网站上查到的情况搭 ——
# 大主宰 226045：第 1 季 TMDB 里「有标题」的集到 99；100 是未播（网站有占位，但接口不一定返回）
# 仙逆 223911：第 1 季 200 集
SEASON = {
  ('226045', 1): {"episodes": [{"episode_number": i, "name": "大主宰第%d集" % i} for i in range(1, 100)]},
  ('223911', 1): {"episodes": [{"episode_number": i, "name": "仙逆第%d集" % i} for i in range(1, 201)]},
}
calls = []
def fake_get(path, token, params=None, timeout=20, refresh=False):
    calls.append((path, refresh))
    if path.startswith('search/'):
        q = (params or {}).get('query', '')
        if '大主宰' in q:
            return {"results": [{"id": 226045, "name": "大主宰", "original_name": "大主宰", "first_air_date": "2023-06-30", "popularity": 50}]}
        if '仙逆' in q:
            return {"results": [{"id": 223911, "name": "仙逆", "original_name": "仙逆", "first_air_date": "2023-09-25", "popularity": 50}]}
        return {"results": []}
    if path.endswith('/alternative_titles'):
        return {"results": []}
    import re
    m = re.fullmatch(r'tv/(\d+)/season/(\d+)', path)
    if m:
        key = (m.group(1), int(m.group(2)))
        if key in SEASON: return SEASON[key]
        raise ValueError("TMDB 页面或 ID 不存在")
    m = re.fullmatch(r'tv/(\d+)', path)
    if m:
        return {"id": int(m.group(1)), "name": "大主宰" if m.group(1) == '226045' else "仙逆",
                "first_air_date": "2023-06-30", "status": "Returning Series", "genres": [], "origin_country": ["CN"], "original_language": "zh"}
    return {}
p._tmdb_get = fake_get
p._is_jp_anime = lambda *a, **k: False
diag = []
orig_diag = p._record_diagnostic
p._record_diagnostic = lambda level, area, msg, ctx=None: diag.append((level, area, msg, ctx or {}))

def run(names, path="/爱影"):
    files = [{"fid": str(1000 + i), "name": n, "path": path, "source_cid": "1", "size": 1} for i, n in enumerate(names)]
    return p.build_tmdb_proposals({"tmdb_token": "x", "files": files, "media_type": "anime", "language": "zh-CN"})

# 1) 第 100 集：TMDB 暂无 → 以前报错转人工，现在应该用通用集名放行
r = run(["大主宰 (2023) - S01E100 - 2160p.WEB-DL.H265.DDP 5.1.mkv"])
it = r["items"][0]
check("S01E100 不再报错", it["status"] == "ready", (it["status"], it.get("error")))
check("通用集名「第 100 集」写进新文件名", "第 100 集" in it["new_name"], it["new_name"])
check("仍然匹配到 226045", it["tmdb_id"] == 226045)
check("带 soft_note 说明", "TMDB 暂无" in (it.get("soft_note") or ""), it.get("soft_note"))
check("标记 episode_pending", it.get("episode_pending") is True)
check("没有被标成低可信/警告", not it["low_confidence"] and not it.get("warning"))
ev = [d for d in diag if d[1] == "episode_missing"]
check("写了诊断证据", len(ev) == 1 and ev[0][3]["want_episode"] == "100" and ev[0][3]["fresh_max"] == "99" and ev[0][3]["found_after_refresh"] == "no", ev)
check("缺集时确实发起了 refresh 重拉", any(c[0] == "tv/226045/season/1" and c[1] for c in calls))

# 2) 第 99 集正常
diag.clear()
r = run(["大主宰 (2023) - S01E99 - 2160p.WEB-DL.H265.DDP 5.1.mkv"])
it = r["items"][0]
check("S01E99 正常带正式集名", it["status"] == "ready" and "大主宰第99集" in it["new_name"] and not it.get("soft_note"), (it["new_name"], it.get("soft_note")))
check("正常集不写 episode_missing", not [d for d in diag if d[1] == "episode_missing"])

# 3) 离谱集号（远超已知范围）仍然报错，不乱改名
r = run(["大主宰 (2023) - S01E250 - 2160p.WEB-DL.mkv"])
it = r["items"][0]
check("S01E250（远超范围）仍转人工", it["status"] == "error" and "目前只有" in it["error"], (it["status"], it.get("error")))
r = run(["大主宰 (2023) - S01E104 - 2160p.WEB-DL.mkv"])
check("S01E104（已知 99 + 5 内）放行", r["items"][0]["status"] == "ready", r["items"][0].get("error"))
r = run(["大主宰 (2023) - S01E105 - 2160p.WEB-DL.mkv"])
check("S01E105（超出 +5）转人工", r["items"][0]["status"] == "error")

# 4) 同集两个版本：恢复为转人工，不自动加后缀
r = run(["大主宰 (2023) - S01E99 - 2160p.WEB-DL.H265.DDP 5.1.mkv",
         "大主宰 (2023) - S01E99 - 2160p.WEB-DL HDR.H265.DDP 5.1 2Audios.mkv"])
a, b = r["items"]
check("同集多版本：两个都转人工", a["status"] == "error" and b["status"] == "error", (a["status"], b["status"]))
check("报错是重名提示", "同名文件" in a["error"], a["error"])
check("不改文件名、不加后缀", a["new_name"] == "" or "[HDR" not in a.get("new_name", ""))
check("标为低可信", a["low_confidence"] and b["low_confidence"])

# 5) 缺集 + 多版本同时出现（故障包里 E100 的真实情况）：缺集放行，但多版本照旧转人工
r = run(["大主宰 (2023) - S01E100 - 2160p.WEB-DL.H265.DDP 5.1.mkv",
         "大主宰 (2023) - S01E100 - 2160p.WEB-DL HDR.H265.DDP 5.1 2Audios.mkv"])
check("E100 双版本：转人工", all(i["status"] == "error" and "同名文件" in i["error"] for i in r["items"]), [(i["status"], i.get("error")) for i in r["items"]])
r = run(["大主宰 (2023) - S01E100 - 2160p.WEB-DL.H265.DDP 5.1.mkv"])
check("E100 单版本：仍放行", r["items"][0]["status"] == "ready" and "第 100 集" in r["items"][0]["new_name"])

# 6) 仙逆 167 集：TMDB 有数据，应正常
r = run(["仙逆 (2023) - S01E167 - 2160p.WEB-DL.H265.DDP 2.0.mkv"])
it = r["items"][0]
check("仙逆 S01E167 正常", it["status"] == "ready" and "仙逆第167集" in it["new_name"], (it["status"], it.get("error"), it["new_name"]))

# 7) 真重复文件仍然交人工
r = run(["大主宰 (2023) - S01E99 - 2160p.WEB-DL.mkv", "大主宰 (2023) - S01E99 - 2160p.WEB-DL.mkv"])
check("完全相同的两个文件仍转人工", all(i["status"] == "error" for i in r["items"]))

# 8) 缓存时长
check("连载缓存缩短为 2 小时", p.AIRING_CACHE_TTL == 2 * 3600)
p._record_diagnostic = orig_diag
print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
