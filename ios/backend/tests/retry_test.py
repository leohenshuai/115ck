import sys, os, re, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # backend 目录（原写死作者本机路径，CI 无法运行）
import proxy115 as p
fails = []
def check(name, cond, extra=''):
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if not cond else ''))
    if not cond: fails.append(name)

tmp = tempfile.mkdtemp()
p.ORGANIZER_DB_FILE = os.path.join(tmp, 'o.db')

SEASON = {('226045', 1): {"episodes": [{"episode_number": i, "name": "第%d集标题" % i} for i in range(1, 100)]}}
def fake_get(path, token, params=None, timeout=20, refresh=False):
    if path.startswith('search/'):
        q = (params or {}).get('query', '')
        if '大主宰' in q:
            return {"results": [{"id": 226045, "name": "大主宰", "original_name": "大主宰", "first_air_date": "2023-06-30", "popularity": 50}]}
        return {"results": []}
    if path.endswith('/alternative_titles'): return {"results": []}
    m = re.fullmatch(r'tv/(\d+)/season/(\d+)', path)
    if m:
        k = (m.group(1), int(m.group(2)))
        if k in SEASON: return SEASON[k]
        raise ValueError("TMDB 页面或 ID 不存在")
    if re.fullmatch(r'tv/\d+', path):
        return {"id": 226045, "name": "大主宰", "first_air_date": "2023-06-30", "status": "Returning Series", "genres": [], "origin_country": ["CN"], "original_language": "zh"}
    return {}
p._tmdb_get = fake_get
p._is_jp_anime = lambda *a, **k: False
p._record_diagnostic = lambda *a, **k: None

# 记录 = 故障包里那条真实记录（旧版识别失败留下的：无匹配、无新文件名）
ORIG = "大主宰 (2023) - S01E100 - 2160p.WEB-DL HDR.H265.DDP 5.1 2Audios.mkv"
record = {"id": "e0b4e17680f8606a", "status": "pending", "operation": "attention", "error": "TMDB 中没有 S01E100",
          "context": {"anime_cid": "11", "movie_cid": "22", "tv_cid": "33", "move_enabled": True, "rename_enabled": True,
                      "include_subtitles": True, "keep_cids": ["99"]},
          "item": {"candidates": [], "confidence": 0, "episode": 100, "episode_title": "", "fid": "3566194742976841477",
                   "low_confidence": True, "matched_title": "", "media_type": "anime", "new_name": "", "original": ORIG,
                   "path": "/爱影", "season": 1, "source_cid": "99", "tmdb_id": None, "year": ""}}
p._failure_get = lambda rid: record
captured = {}
def fake_organize(cookie, items, movie_cid, tv_cid, anime_cid=None, *a, **k):
    captured["items"] = items; captured["kw"] = k; captured["cids"] = (movie_cid, tv_cid, anime_cid)
    return {"state": 1, "success": 1, "failed": 0, "results": [{"fid": items[0]["fid"], "state": 1}]}
p.organize_tmdb_items = fake_organize
p._target_conflict_check = lambda *a, **k: {}

params = {"failure_id": "e0b4e17680f8606a", "cookie": "UID=1_x", "tmdb_token": "x", "language": "zh-CN",
          "item": dict(record["item"]),  # 前端原样带回（new_name 仍为空）
          "movie_cid": "22", "tv_cid": "33", "anime_cid": "11"}

# 1) 复现 BUG：以前这里一定报「TMDB ID 不能为空」。现在应自动重新识别并走整理
try:
    res = p.retry_failure_record(params)
    check("不再报「TMDB ID 不能为空」，进入整理", res.get("success") == 1, res)
except ValueError as e:
    check("不再报「TMDB ID 不能为空」，进入整理", False, str(e))
it = (captured.get("items") or [{}])[0]
check("交给整理的 item 带 TMDB ID 226045", it.get("tmdb_id") == 226045, it.get("tmdb_id"))
check("新文件名用通用集名「第 100 集」", "第 100 集" in (it.get("new_name") or ""), it.get("new_name"))
check("新文件名带 tmdbid 且保留扩展名 .mkv", (it.get("new_name") or "").endswith("[tmdbid-226045].mkv"), it.get("new_name"))
check("文件身份未被改写", it.get("fid") == "3566194742976841477" and it.get("original") == ORIG and it.get("path") == "/爱影")
check("类型为动漫，季集正确", it.get("media_type") == "anime" and it.get("season") == 1 and it.get("episode") == 100)
check("整理传入的媒体库目录正确（电影22/剧33/动漫11）", captured.get("cids") == ("22", "33", "11"), captured.get("cids"))
check("整理时标记为重试来源并带上记录编号", captured["kw"].get("failure_source") == "retry" and captured["kw"].get("retry_failure_id") == "e0b4e17680f8606a", captured["kw"])

# 2) 识别仍然失败时：报错要写真实原因，不是笼统的「ID 不能为空」
fake_get_orig = p._tmdb_get
p._tmdb_get = lambda path, *a, **k: {"results": []} if path.startswith("search/") else {}
captured.clear()
try:
    p.retry_failure_record(params); check("识别失败应报错", False)
except ValueError as e:
    msg = str(e)
    check("识别失败：报「自动重新识别未成功」", "自动重新识别未成功" in msg, msg)
    check("识别失败：不再出现「TMDB ID 不能为空」", "ID 不能为空" not in msg, msg)
    check("识别失败：提示可点「修正匹配」", "修正匹配" in msg)
check("识别失败时没有调用整理（不会乱改文件）", not captured)
p._tmdb_get = fake_get_orig

# 3) 已有完整匹配的记录：走老路径，不重新识别
rec2 = dict(record); rec2["item"] = dict(record["item"], tmdb_id=226045, matched_title="大主宰", year="2023",
            new_name="大主宰 (2023) - S01E100 - 手动.mkv")
p._failure_get = lambda rid: rec2
calls = []
orig_re = p._reidentify_failure_item
p._reidentify_failure_item = lambda *a, **k: (calls.append(1), orig_re(*a, **k))[1]
captured.clear()
res = p.retry_failure_record(dict(params, item=dict(rec2["item"])))
check("已有匹配：不重新识别", not calls)
check("已有匹配：沿用用户填的文件名", captured["items"][0]["new_name"] == "大主宰 (2023) - S01E100 - 手动.mkv", captured["items"][0]["new_name"])

# 4) 文件名不合法的校验仍然生效（已有匹配时）
p._failure_get = lambda rid: rec2
bad = dict(rec2["item"], new_name="a/b.mkv")
try:
    p.retry_failure_record(dict(params, item=bad)); check("非法文件名仍被拒绝", False)
except ValueError as e:
    check("非法文件名仍被拒绝", "文件名无效" in str(e), str(e))
bad = dict(rec2["item"], new_name="x.mp4")
try:
    p.retry_failure_record(dict(params, item=bad)); check("改了扩展名仍被拒绝", False)
except ValueError as e:
    check("改了扩展名仍被拒绝", "扩展名" in str(e), str(e))

# 5) 你的真实场景：文件夹记忆里记着别的剧（诛仙 206484），点「立即重试」大主宰那条，不能串到诛仙
sys.modules.pop('unittest', None)
p.TMDB_API_URL = "https://api.themoviedb.org/3"
DET = {"226045": {"id": 226045, "name": "大主宰", "original_name": "大主宰", "first_air_date": "2023-06-30"},
       "206484": {"id": 206484, "name": "诛仙", "original_name": "诛仙", "first_air_date": "2022-08-02"}}
SEASON[('206484', 1)] = {"episodes": [{"episode_number": i, "name": "诛仙第%d集" % i} for i in range(1, 27)]}
def fake_get2(path, token, params=None, timeout=20, refresh=False):
    if path.startswith('search/'):
        q = (params or {}).get('query', '')
        if '大主宰' in q: return {"results": [dict(DET["226045"], popularity=50)]}
        if '诛仙' in q: return {"results": [dict(DET["206484"], popularity=50)]}
        return {"results": []}
    if path.endswith('/alternative_titles') or path.endswith('/translations'): return {"results": [], "translations": []}
    m = re.fullmatch(r'tv/(\d+)/season/(\d+)', path)
    if m:
        k = (m.group(1), int(m.group(2)))
        if k in SEASON: return SEASON[k]
        raise ValueError("TMDB 页面或 ID 不存在")
    m = re.fullmatch(r'tv/(\d+)', path)
    if m: return dict(DET[m.group(1)], status="Returning Series", genres=[], origin_country=["CN"], original_language="zh")
    return {}
p._tmdb_get = fake_get2
p._folder_correction_save("/爱影", "tv", 206484, 4)
p._failure_get = lambda rid: record
captured.clear()
try:
    res = p.retry_failure_record(params)
    it = captured["items"][0]
    check("文件夹记忆是诛仙时，重试大主宰仍匹配到大主宰", it.get("tmdb_id") == 226045 and "第 100 集" in it["new_name"], (it.get("tmdb_id"), it.get("new_name")))
except ValueError as e:
    check("文件夹记忆是诛仙时，重试大主宰仍匹配到大主宰", False, str(e))

print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
