# -*- coding: utf-8 -*-
"""跨库重复筛查（`scripts/find_ext_duplicates.py`）回归。

这个脚本的误报与漏报代价不对称：**误报 = 删掉外部库里唯一一份**（不可还原），
漏报只是"再筛一遍"，所以这里钉的全是"边界上不许乱判"的几条：

  * 收窄（同社团/同画师）不能损失召回 —— 用一份"社团名完全不同、只有画师相同"
    的样本，证明候选池那条路走得通；
  * 系列作必须被拒 —— `第2報` / `第3報`、`ももかよいつま1/2/3` 这种是另一部，
    裸词条相似度能到 0.93，只有 `_same_work` 的中日文/数字守卫挡得住；
  * 短标题必须放行 —— `色ハ毒` 这种三字标题会被 `_too_generic` 挡住，而它恰恰是
    外库最常见的重复形态（跨库两版只差汉化组名）；
  * 只删外部库那一份 —— 主库路径永远不出现在 victim 里。

夹具全在 tmp_path，不碰真实库（`meta.db` 只读打开，且由参数传入）。
"""
import json
import os
import sqlite3
import sys
import zipfile

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "scripts"))

import find_ext_duplicates as fx  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"x" * 400


def _mk_zip(path, pages=(JPG, JPG + b"1")):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i, data in enumerate(pages):
            z.writestr("%02d.jpg" % (i + 1), data)
    return str(path)


def _mk_db(path, works, authors=()):
    """最小 meta.db：只建脚本真正读的两张表。"""
    con = sqlite3.connect(str(path))
    con.executescript(
        "CREATE TABLE works(key TEXT PRIMARY KEY, name TEXT, group_name TEXT,"
        " path TEXT, size INTEGER, mtime INTEGER, pages INTEGER, kind TEXT,"
        " circle TEXT, bare TEXT);"
        "CREATE TABLE work_authors(key TEXT, author TEXT);")
    for key, name, circle, bare, wpath, kind in works:
        con.execute("INSERT INTO works VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (key, name, "", wpath, 10, 100, 2, kind, circle, bare))
    for key, author in authors:
        con.execute("INSERT INTO work_authors VALUES(?,?)", (key, author))
    con.commit()
    con.close()
    return str(path)


def _lib(tmp_path):
    """主库 4 部 + 外部库 5 部（其中 4 部是真重复的不同形态）。"""
    main = tmp_path / "index"
    db = _mk_db(
        tmp_path / "meta.db",
        [("社A/色ハ毒", "[社A (画師甲)] 色ハ毒 (ブルーアーカイブ) [DL版].zip",
          "社A", "", _mk_zip(main / "社A" / "色ハ毒.zip"), "archive"),
         ("社B/a", "[社B (画師乙)] キヴォトス子作り活動報告書 第2報.zip",
          "社B", "", _mk_zip(main / "社B" / "第2報.zip"), "archive"),
         ("社B/b", "[社B (画師乙)] ももかよいつま1.zip",
          "社B", "", _mk_zip(main / "社B" / "ももかよいつま1.zip"), "archive"),
         # 只有画师相同、社团名与目录名都不同：收窄如果不走 work_authors 就漏
         ("社C/x", "[本物の社 (画師丙)] だれも知らない花 【一匙】 [DL版].zip",
          "社C", "", _mk_zip(main / "社C" / "花.zip"), "archive")],
        # 画师是收窄的第二条腿：外库目录名（`社甲`/`社乙`/`別の社`）跟主库社团名都不一样，
        # 全靠 work_authors 才进得了候选池——这正是实测里 286/319 部的来源
        authors=[("社A/色ハ毒", "画師甲"), ("社B/a", "画師乙"),
                 ("社B/b", "画師乙"), ("社C/x", "画師丙")])
    ext = tmp_path / "outer"
    pairs = [
        # 短标题 + 双语标题 + 汉化组名不同 → 必须命中
        ("社甲", "[無修正] [社甲 (画師甲)] 色即毒｜色ハ毒 【另一家汉化】 [DL版].zip", True),
        # 系列作（第3報 vs 第2報）→ 必须拒
        ("社乙", "[社乙 (画師乙)] キヴォトス子作り活動報告書 第3報.zip", False),
        # 系列作（ももかよいつま2 vs …1）→ 必须拒
        ("社乙", "[社乙 (画師乙)] ももかよいつま2.zip", False),
        # 只有画师相同，社团完全不同 → 必须命中（证明收窄走到 work_authors）
        ("別の社", "[別の社 (画師丙)] 谁也未曾见过的花朵｜だれも知らない花 【另一家】.zip", True),
        # 完全不相关 → 不该进任何报告
        ("社丁", "[社丁 (画師丁)] まったく別の作品です.zip", False),
    ]
    for i, (group, name, _hit) in enumerate(pairs):
        _mk_zip(ext / group / name, pages=(JPG, JPG + bytes([i]), JPG))
    return db, str(ext), pairs


def test_scan_hits_repeats_and_rejects_series(tmp_path):
    db, ext, pairs = _lib(tmp_path)
    hits, review, stats = fx.scan(ext, db)
    got = {(r["ext_group"], r["ext_name"]) for r in hits}
    want = {(g, n) for g, n, want_hit in pairs if want_hit}
    assert got == want                       # 三个真重复全中，两条系列作全拒
    assert stats["scanned"] == len(pairs)
    assert stats["pooled"] >= 4              # 每条同类样本都进了候选池
    assert any(r["cand"] for r in review)    # 系列作进复核清单而不是被丢掉


def test_candidates_reach_author_only_matches(tmp_path):
    """只有画师相同也要能进池：外库目录名往往不是主库社团名。"""
    db, ext, _pairs = _lib(tmp_path)
    works, authors = fx.load_main(db)
    idx = fx.build_indexes(works, authors)
    base = "[別の社 (画師丙)] 谁也未曾见过的花朵｜だれも知らない花"
    parsed = fx._dp.analyze_filename(base)
    pool, hit = fx.candidates(
        [("dir", "別の社"), ("circle", parsed.get("circle") or ""),
         ("bare", parsed.get("bare") or ""), ("personal", parsed.get("personal") or "")], idx)
    assert pool and "画" in hit
    assert any(w["name"].startswith("[本物の社") for w in pool)


def test_bare_term_strips_version_suffix_only():
    """`_2`/`(2)` 是版本后缀要剥；`ももかよいつま1` 的 `1` 是正文，不许剥。"""
    assert fx.bare_term("[社A] 色ハ毒 [DL版]_2.zip") == "色ハ毒"
    assert fx.bare_term("[社A] 色ハ毒 (2).zip") == "色ハ毒"
    assert fx.bare_term("[社A] ももかよいつま1.zip") == "ももかよいつま1"


def test_apply_deletes_only_ext_side(tmp_path):
    db, ext, _pairs = _lib(tmp_path)
    hits, _review, _stats = fx.scan(ext, db)
    assert hits
    fx.RESCUE_DIR = str(tmp_path / "rescue")      # 清单别写进真实 _rescue/
    victims = {r["ext_path"] for r in hits}
    removed, _freed, out = fx.apply(hits)
    assert removed == len(hits) == len(victims)
    assert all(not os.path.exists(v) for v in victims)
    assert all(os.path.exists(r["main_path"]) for r in hits)   # 主库一份不动
    with open(out, encoding="utf-8") as f:
        manifest = json.load(f)
    assert {i["victim"] for i in manifest["items"]} == victims
    assert all(i["keeper"] == r["main_path"] for i, r in zip(manifest["items"], hits))


def test_apply_bytes_only_skips_different_versions(tmp_path):
    """`--bytes-only` 只删内容指纹完全相同的；夹具里那些是"同作品不同版本"。"""
    db, ext, _pairs = _lib(tmp_path)
    hits, _review, _stats = fx.scan(ext, db)
    before = {r["ext_path"] for r in hits}
    assert before
    fx.RESCUE_DIR = str(tmp_path / "rescue")
    removed, _freed, _out = fx.apply(hits, bytes_only=True)
    assert removed == 0
    assert all(os.path.exists(p) for p in before)


def test_dry_run_reports_without_touching_disk(tmp_path):
    db, ext, _pairs = _lib(tmp_path)
    hits, _review, _stats = fx.scan(ext, db)
    victims = [r["ext_path"] for r in hits]
    fx.RESCUE_DIR = str(tmp_path / "rescue")
    removed, _freed, out = fx.apply(hits, dry=True)
    assert (removed, out) == (0, "")
    assert all(os.path.exists(v) for v in victims)
    assert not os.path.exists(str(tmp_path / "rescue"))


def test_scan_does_not_write_report(tmp_path):
    """`scan()` 必须是纯读：报告落盘由 `main()` 决定，测试跑一遍不该留下文件。"""
    db, ext, _pairs = _lib(tmp_path)
    fx.scan(ext, db)
    assert not os.path.exists(fx.REPORT) or fx.REPORT.startswith(PROG_DIR + os.sep)
    assert not os.path.exists(str(tmp_path / "rescue"))
