# -*- coding: utf-8 -*-
"""水印结果表与判定规则的单元测试。

**故意不跑 OCR 模型**：加载一次要 1~2 秒，判定规则本身是纯字符串逻辑，
把它和模型分开测，才能在快档里跑（模型那部分由 `scripts/scan_watermark.py` 的
真实扫描覆盖，见 CHANGELOG 3.9.5 的验收记录）。
"""
import json

from services import watermark as wm


def test_norm_is_case_and_separator_insensitive():
    """Windows 上大小写、正反斜杠都要算同一个文件（否则卡片永远标不上）。"""
    assert wm.norm("D:/<文库根>/x/作品.zip") == wm.norm("d:\\<文库根>\\X\\作品.zip")
    assert wm.norm("") == wm.norm(".")


def test_judge_accepts_only_watermark_like_text():
    assert wm._judge("jmcomic", (0, 0, 200, 30)) == "white"
    assert wm._judge("18comic.org", (0, 0, 250, 55)) == "banner"
    assert wm._judge("禁漫天堂 18comic.org", (0, 0, 250, 55)) == "banner"
    assert wm._judge("jmc", (0, 0, 90, 20)) == "white"
    # 画面里印的杂志名：有 comic 但不够窄长，不算水印
    assert wm._judge("COMIC LO 2019", (0, 0, 120, 90)) == ""
    # 普通对白/拟声词
    assert wm._judge("ああっ", (0, 0, 200, 30)) == ""
    assert wm._judge("", (0, 0, 200, 30)) == ""


def test_judge_ignores_comic_market_marks():
    """同人展标识 / 作品说明里也带 `comic`，但**不是站点水印**（3.9.17 报障）。

    现场一：换源换成干净包后重测，封面底部 OCR 出 `20190811COMICKET96`
    （Comic Market 96 的日期标识）。它横排、贴页底，宽高比这道门槛拦不住，
    旧规则"见到 comic 就算"于是判成 white——角标摘不掉、作品也留在分区里。

    现场二（看图确认）：封面右下角 `R-18 ADULT ONLY / ORIGINAL COMIC`、
    书脊 `ORIGINAL KEMOMIMI COMIC`——OCR 只框出最后那个 `COMIC`，前后什么都没有。
    所以光秃秃一个 comic 也不能判。
    """
    box = (0, 0, 300, 28)
    for text in ("20190811COMICKET96", "COMICKET", "COMICCITY143", "COMIC1",
                 "COMICS", "COMIC MARKET 96", "COMIC☆24 Presented by chihire",
                 "COMIC", "comic", "ORIGINAL COMIC", "ORIGINAL KEMOMIMI COMIC"):
        assert wm._judge(text, box) == "", text
    # 收紧不能把召回一起收掉：真水印连同 OCR 变体（jm→m/jn/i8/B）都要照旧命中
    for text in ("jmcomic", "mcomic", "jncomic", "Bcomic", "i8comic.org",
                 "sscomic.club"):
        assert wm._judge(text, box) == "white", text


def test_state_roundtrip_and_lookup(tmp_path, monkeypatch):
    p = tmp_path / "wm.json"
    monkeypatch.setattr(wm, "STATE_FILE", str(p))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    assert wm.has("D:/<文库根>/甲/作品一.zip") is False        # 表还没生成：不能抛
    wm.save({wm.norm("D:/<文库根>/甲/作品一.zip"): {"k": "white", "t": "jmcomic"}}, scanned=1)
    assert wm.has("d:\\<文库根>\\甲\\作品一.zip")              # 大小写/斜杠不同也命中
    assert wm.kind_of("D:/<文库根>/甲/作品一.zip") == "white"
    assert wm.has("D:/<文库根>/甲/作品二.zip") is False
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["hit"] == 1 and data["scanned"] == 1 and data["version"] == 1


def test_kind_of_tolerates_legacy_plain_string(tmp_path, monkeypatch):
    """早期版本把命中值存成裸字符串；读到老表不能炸。"""
    p = tmp_path / "wm.json"
    monkeypatch.setattr(wm, "STATE_FILE", str(p))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    p.write_text(json.dumps({"items": {wm.norm("D:/a/b.zip"): "white"}}), encoding="utf-8")
    assert wm.kind_of("D:/a/b.zip") == "white"
    assert wm.has("D:/a/b.zip") is True


def test_logo_template_ships_with_the_service():
    """描边 logo 模板是**代码资源**，不能只躺在实验目录里（3.9.7 的漏检就靠它兜）。

    模板丢了 / 被当垃圾清掉时，`probe_logo` 会静默返回 False——那正是最难查的一类
    回归：检测"跑完了、没报错、就是没命中"。
    """
    import numpy as np
    tpl = wm._logo_tpl()
    assert tpl is not None and tpl.shape[0] > 20 and tpl.shape[1] > 100, \
        "logo 模板没加载到：%r" % (tpl.shape,)
    assert int(tpl.max()) > 128, "模板应为边缘图（有 255 的线）"
    assert not np.array_equal(tpl, np.zeros_like(tpl)), "模板是空白图"


def test_probe_logo_never_fires_on_clean_pages():
    """干净页 / 纯色页 / 噪声页不许命中（宁可漏，不能满库挂角标）。"""
    import numpy as np
    assert wm.probe_logo(None) is False
    assert wm.probe_logo(np.full((800, 1280, 3), 215, np.uint8)) is False
    assert wm.probe_logo(np.zeros((8, 8, 3), np.uint8)) is False      # 比模板还小
    rng = np.random.default_rng(7)
    assert wm.probe_logo(rng.integers(0, 255, (800, 1280, 3), dtype=np.uint8)) is False


def test_sample_pages_include_the_cover():
    """抽样页必须含封面（3.9.7 漏检的直接原因）。

    实测那两部带 JM 描边 logo 的作品：水印分别只在**封面**和一张跨页上，
    原来的 (0.35, 0.75) 两页全落空 → 整部判定为干净。
    """
    assert 0.0 in wm.SAMPLE, "抽样页里没有封面：只盖封面的水印会整部漏掉"
    assert len(wm.SAMPLE) >= 3


# ---------------- 入库即检测（3.9.9）----------------

def _fresh(tmp_path, monkeypatch):
    p = tmp_path / "wm.json"
    monkeypatch.setattr(wm, "STATE_FILE", str(p))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    monkeypatch.setattr(wm, "_RECORD_LOCK", wm.threading.Lock())
    return p


def test_record_writes_and_clears(tmp_path, monkeypatch):
    """命中写一条；换成干净包时**那条要消失**（否则角标一直挂着）。"""
    _fresh(tmp_path, monkeypatch)
    assert wm._record("D:/lib/a.zip", "white", "jmcomic") is True
    assert wm.kind_of("D:/lib/a.zip") == "white"
    assert wm.forget("D:/lib/a.zip") is True
    assert wm.has("D:/lib/a.zip") is False
    # 本来就没记录 + 干净 → 不写盘（增量路径不该制造无谓 IO）
    before = wm.STATE_FILE and json.loads(open(wm.STATE_FILE, encoding="utf-8").read())
    assert wm._record("D:/lib/b.zip", "", "") is False
    after = json.loads(open(wm.STATE_FILE, encoding="utf-8").read())
    assert before["generated"] == after["generated"], "无变化时不该重写结果表"


def test_record_preserves_other_entries(tmp_path, monkeypatch):
    """增量写入必须基于**盘上最新**快照，不能把别的条目覆盖掉。"""
    _fresh(tmp_path, monkeypatch)
    wm._record("D:/lib/a.zip", "white", "jmcomic")
    wm._record("D:/lib/b.zip", "banner", "18comic.org")
    assert wm.has("D:/lib/a.zip") and wm.has("D:/lib/b.zip")
    wm.forget("D:/lib/a.zip")
    assert not wm.has("D:/lib/a.zip") and wm.has("D:/lib/b.zip")


def test_save_is_visible_immediately(tmp_path, monkeypatch):
    """写完立刻能查到：`load()` 的 5 秒 TTL 不能把刚写的表挡住。

    这个坑在自动检测里特别难查——导入后角标要等 5 秒才出现，看起来像"没检测"。
    """
    _fresh(tmp_path, monkeypatch)
    wm.save({wm.norm("D:/lib/c.zip"): {"k": "logo", "t": "jmcomic logo"}}, scanned=1)
    assert wm.kind_of("D:/lib/c.zip") == "logo"


def test_submit_dedupes_and_never_blocks(tmp_path, monkeypatch):
    """同一部作品重复提交只排一次；submit 本身只入队、不跑检测。"""
    _fresh(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(wm, "_QUEUED", set())
    monkeypatch.setattr(wm, "_INBOX", None)
    monkeypatch.setattr(wm, "_ensure_worker", lambda: started.append(1))
    n1 = wm.submit(["D:/lib/x.zip", "D:/lib/x.zip", ""], "test")
    n2 = wm.submit(["D:/lib/X.ZIP"], "test")      # 大小写不同 = 同一部
    assert (n1, n2) == (1, 0), "重复提交被重复排进队列：%r" % ((n1, n2),)
    assert started, "没有触发后台线程"
    assert wm.pending() == 1


# ---------------- 结论必须对得上当前那份文件（3.9.10）----------------

def _fake_zip(p, t):
    p.write_bytes(b"x")
    import os
    os.utime(p, (t, t))
    return str(p)


def test_record_carries_file_mtime(tmp_path, monkeypatch):
    """写进表里的记录要带上「检测时文件的 mtime」，否则没法判断文件换没换。"""
    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "wm.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    z = _fake_zip(tmp_path / "作品.zip", 1790000000)
    wm._record(z, "white", "jmcomic")
    item = wm.load()[wm.norm(z)]
    assert item["m"] == 1790000000


def test_replaced_file_drops_the_badge(tmp_path, monkeypatch):
    """**报障正题**：外部库换源在同一个路径上换了文件，旧结论必须立刻失效。

    换掉的包 mtime 变了，表里那条记录是上一份文件的检测结果，不能再当数——
    否则角标会一直挂到后台重测跑完（甚至永久，如果那次替换时服务还跑着没接检测的旧版）。
    """
    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "wm.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    monkeypatch.setattr(wm, "submit", lambda paths, reason="": 0)   # 别真去排 OCR
    z = _fake_zip(tmp_path / "作品.zip", 1790000000)
    wm._record(z, "white", "jmcomic")
    assert wm.kind_of(z) == "white"

    _fake_zip(tmp_path / "作品.zip", 1790009999)                    # 换源替换：同路径、新文件
    wm.invalidate(z)                     # 真实链路里 submit() 会做这件事，测试替它做
    assert wm.kind_of(z) == "", "文件换了但旧结论还在生效，角标撤不下来"
    assert wm.has(z) is False


def test_untouched_file_keeps_the_badge(tmp_path, monkeypatch):
    """文件没动过就不能误撤——否则每次浏览都闪一下角标。"""
    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "wm.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    monkeypatch.setattr(wm, "submit", lambda paths, reason="": 0)
    z = _fake_zip(tmp_path / "作品.zip", 1790000000)
    wm._record(z, "banner", "18comic")
    assert wm.kind_of(z) == "banner"
    assert wm.kind_of(z) == "banner"


def test_legacy_record_without_mtime_uses_table_generated(tmp_path, monkeypatch):
    """老表（3.9.10 之前写的记录没有 m）也要能判出「文件比表还新」。"""
    p = tmp_path / "wm.json"
    monkeypatch.setattr(wm, "STATE_FILE", str(p))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    monkeypatch.setattr(wm, "submit", lambda paths, reason="": 0)
    old = _fake_zip(tmp_path / "a.zip", 1780000000)
    new = _fake_zip(tmp_path / "b.zip", 1790009999)
    # 老表：条目里没有 m，只能靠整表 generated 兜底（save() 会把 generated 改成"现在"，
    # 所以这里直接写盘，还原 3.9.10 之前那张表的样子）
    p.write_text(json.dumps({"version": 1, "generated": 1790000000, "scanned": 2, "hit": 2,
                             "items": {wm.norm(old): {"k": "white", "t": "jmcomic"},
                                       wm.norm(new): {"k": "white", "t": "jmcomic"}}},
                            ensure_ascii=False), encoding="utf-8")
    assert wm.kind_of(old) == "white", "文件比表老，结论仍然有效"
    assert wm.kind_of(new) == "", "文件比表新：是检测之后换进来的，旧结论不算数"


def test_rename_drops_the_old_watermark_record(tmp_path, monkeypatch):
    """换源改名之后，旧路径那条水印结论必须摘掉（3.9.13）。

    不摘的话：旧文件名已经不存在了，角标却还挂在表里——用户从列表里再也看不到它，
    而任何按旧路径查询的地方（历史链接、日志复盘）都会命中一条幽灵记录。
    """
    from services import refsettle

    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "wm.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0})
    old = tmp_path / "旧名.zip"
    new = tmp_path / "新名.zip"
    old.write_bytes(b"x")
    wm._record(str(old), "white", "jmcomic")
    assert wm.has(str(old))

    refsettle._move_old_facts(str(old), str(new))     # works 行迁移对不存在的路径是空操作
    assert wm.has(str(old)) is False, "旧路径的结论必须摘掉，否则就是幽灵角标"
