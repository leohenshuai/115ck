import sys, os, re, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # backend 目录（原写死作者本机路径，CI 无法运行）
import proxy115 as p
fails = []
def check(name, cond, extra=''):
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if not cond else ''))
    if not cond: fails.append(name)

p.ORGANIZER_DB_FILE = os.path.join(tempfile.mkdtemp(), 'o.db')
# 单元测试里记忆功能被关；这里要测记忆，临时绕过 "unittest" 判断
sys.modules.pop('unittest', None)

SEASON = {('226045', 1): {"episodes": [{"episode_number": i, "name": "大主宰第%d集" % i} for i in range(1, 100)]},
          ('206484', 1): {"episodes": [{"episode_number": i, "name": "诛仙第%d集" % i} for i in range(1, 27)]},
          ('206484', 4): {"episodes": [{"episode_number": i, "name": "诛仙第四季第%d集" % i} for i in range(1, 27)]}}
DETAIL = {"226045": {"id": 226045, "name": "大主宰", "original_name": "大主宰", "first_air_date": "2023-06-30"},
          "206484": {"id": 206484, "name": "诛仙", "original_name": "诛仙", "first_air_date": "2022-08-02"}}
def fake_get(path, token, params=None, timeout=20, refresh=False):
    if path.startswith('search/'):
        q = (params or {}).get('query', '')
        if '大主宰' in q: return {"results": [dict(DETAIL["226045"], popularity=50)]}
        if '诛仙' in q: return {"results": [dict(DETAIL["206484"], popularity=50)]}
        return {"results": []}
    if path.endswith('/alternative_titles') or path.endswith('/translations'): return {"results": [], "translations": []}
    m = re.fullmatch(r'tv/(\d+)/season/(\d+)', path)
    if m:
        k = (m.group(1), int(m.group(2)))
        if k in SEASON: return SEASON[k]
        raise ValueError("TMDB 页面或 ID 不存在")
    m = re.fullmatch(r'tv/(\d+)', path)
    if m: return dict(DETAIL[m.group(1)], status="Returning Series", genres=[], origin_country=["CN"], original_language="zh")
    return {}
p._tmdb_get = fake_get
p._is_jp_anime = lambda *a, **k: False
diag = []
p._record_diagnostic = lambda level, area, msg, ctx=None: diag.append((area, msg, ctx or {}))
p.TMDB_API_URL = "https://api.themoviedb.org/3"   # 打开记忆功能（线上就是这个值）

def run(name, path="/爱影"):
    return p.build_tmdb_proposals({"tmdb_token": "x", "media_type": "anime",
        "files": [{"fid": "1", "name": name, "path": path, "source_cid": "1"}]})["items"][0]

# 场景：用户以前在「/爱影」这个文件夹里确认过一部剧（诛仙），文件夹记忆记下了「/爱影 → 206484」。
# 后来「/爱影」里放进了别的剧（大主宰）。
p._folder_correction_save("/爱影", "tv", 206484, 4)
check("前置：文件夹记忆已写入", (p._folder_correction_get("/爱影") or {}).get("tmdb_id") == "206484")

it = run("大主宰 (2023) - S01E99 - 2160p.WEB-DL.mkv")
print('   ->', it["status"], it.get("matched_title"), it.get("tmdb_id"), it.get("error") or it.get("warning"))
check("大主宰文件不应被文件夹记忆带到诛仙", it.get("tmdb_id") != 206484, (it.get("matched_title"), it.get("tmdb_id")))
check("应匹配到大主宰 226045", it.get("tmdb_id") == 226045, it.get("tmdb_id"))
check("留下「记忆与文件名不符」的诊断", any(d[0] == "memory_mismatch" for d in diag), [d[0] for d in diag])

# 对照：文件夹记忆确实对的时候（诛仙文件放诛仙文件夹）仍然可用，不被误杀
diag.clear()
it = run("诛仙 (2022) - S04E16 - 2160p.WEB-DL.mkv")
check("诛仙文件仍然用记忆（标题吻合）", it.get("tmdb_id") == 206484, (it.get("matched_title"), it.get("tmdb_id"), it.get("error")))
check("标题吻合时不写 mismatch", not any(d[0] == "memory_mismatch" for d in diag))

# 用户明确指定了 TMDB（手动纠错）时必须照用，不被核对推翻：用诛仙的 S01E10，指定 206484
it = p.build_tmdb_proposals({"tmdb_token": "x", "media_type": "anime", "tmdb_target": "https://www.themoviedb.org/tv/206484",
        "files": [{"fid": "1", "name": "随便什么名字 (2022) - S01E10 - x.mkv", "path": "/别处", "source_cid": "1"}]})["items"][0]
check("用户明确指定的 ID 仍照用（片名与 ID 不相干也不被推翻）", it.get("tmdb_id") == 206484 and it["status"] == "ready", (it.get("tmdb_id"), it.get("status"), it.get("error")))

print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
