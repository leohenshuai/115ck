import sys
sys.path.insert(0, '/var/minis/shared/115ck-ios-repo-ai/ios/backend')
import proxy115 as p
fails = []
def check(name, cond, extra=''):
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if not cond else ''))
    if not cond: fails.append(name)

def mk(original, new):
    return {"original": original, "new_name": new, "status": "ready", "path": "/爱影"}

# 1) 故障包里的真实文件名：大主宰 S01E99 普通版 vs HDR 双音轨版
base = "大主宰 (2023) - S01E99 - 凤凰涅槃 [tmdbid-226045].mkv"
a = mk("大主宰 (2023) - S01E99 - 2160p.WEB-DL.H265.DDP 5.1.mkv", base)
b = mk("大主宰 (2023) - S01E99 - 2160p.WEB-DL HDR.H265.DDP 5.1 2Audios.mkv", base)
ok = p._disambiguate_same_target([a, b])
check("真实样本：能区分", ok)
check("普通版保持原名", a["new_name"] == base, a["new_name"])
check("HDR 版带 [HDR 2Audios] 后缀且 tmdbid 仍在末尾", b["new_name"] == "大主宰 (2023) - S01E99 - 凤凰涅槃 [HDR 2Audios] [tmdbid-226045].mkv", b["new_name"])
check("两者不再重名", a["new_name"] != b["new_name"])
check("有说明写入 soft_note", "HDR 2Audios" in (b.get("soft_note") or ""))

# 2) 三个版本
c = mk("Show.S01E02.1080p.WEB-DL.mkv", "Show S01E02.mkv")
d = mk("Show.S01E02.2160p.WEB-DL.HDR.mkv", "Show S01E02.mkv")
e = mk("Show.S01E02.2160p.WEB-DL.DV.mkv", "Show S01E02.mkv")
ok = p._disambiguate_same_target([c, d, e])
check("三版本能区分", ok and len({c["new_name"], d["new_name"], e["new_name"]}) == 3, [c["new_name"], d["new_name"], e["new_name"]])

# 3) 完全一样的两个文件名（真重复）：不能区分，必须交人工
f = mk("Show.S01E03.1080p.WEB-DL.mkv", "Show S01E03.mkv")
g = mk("Show.S01E03.1080p.WEB-DL.mkv", "Show S01E03.mkv")
check("真重复文件：不能区分", p._disambiguate_same_target([f, g]) is False)
check("区分失败时不改名", f["new_name"] == "Show S01E03.mkv" and g["new_name"] == "Show S01E03.mkv")

# 4) 版本标记完全相同只是顺序不同
h = mk("Show.S01E04.1080p.HDR.mkv", "Show S01E04.mkv")
i = mk("Show.S01E04.HDR.1080p.mkv", "Show S01E04.mkv")
check("同标记不同顺序：视为重复", p._disambiguate_same_target([h, i]) is False)

# 5) 版本提取
check("HDR10+ 不再重复算 HDR", p._version_labels("x.HDR10+.mkv") == ["HDR10+"], p._version_labels("x.HDR10+.mkv"))
check("DV/Dolby Vision 识别", "DV" in p._version_labels("x.Dolby Vision.mkv") and "DV" in p._version_labels("x.DV.mkv"))
check("词内的 dv 不误判（advance）", "DV" not in p._version_labels("advance.mkv"))
check("hdr 不误匹配进单词", "HDR" not in p._version_labels("hdrive.mkv"))
check("2Audios 识别", "2Audios" in p._version_labels("x.5.1 2Audios.mkv"))

# 6) 带后缀后名字仍合法（无非法字符）
check("后缀后文件名合法", not any(ch in b["new_name"] for ch in '<>:"/\\|?*'))

print('\n%d 项失败' % len(fails) if fails else '\n全部通过')
sys.exit(1 if fails else 0)
