# -*- coding: utf-8 -*-
"""扫描落库判据：`db_sync.py` 变异测试第一批。

来由：`db_sync.py` 53 个变异体基线 66.0%，存活点集中在两个"错了就整轮回滚/静默错位"
的函数上：

- `_merge_reading` —— 同一部作品换过两次归属时两条进度行并存，不合并就撞 UNIQUE 约束，
  **整轮 sync_scan 回滚**：扫描看着完成了，评分/进度/作者/标签一条都没写进 DB。
- `_collect_group_works` —— 按 path/key 去重。去重失效会让同一部作品在库里出现两条，
  阅读进度随之分成两份。
"""
import time

import pytest

import meta_store
from services import db_sync


@pytest.fixture()
def con():
    meta_store.close()
    c = meta_store._connect()
    yield c
    meta_store.close()


def _row(c, key):
    return c.execute("SELECT last_page, finished, last_read_at FROM reading WHERE key=?",
                     (key,)).fetchone()


def _put(c, key, page, finished, at):
    c.execute("INSERT OR REPLACE INTO reading(key, last_page, finished, last_read_at) "
              "VALUES(?,?,?,?)", (key, page, finished, at))


# ---------------- _merge_reading：两条进度行合并 ----------------

def test_merge_reading_keeps_farther_progress_and_later_time(con):
    """合并口径：页数多的赢、读完标记取或、时间取更晚；旧行必须删掉。

    把 `max(int(new[0] or 0), ...)` 里的 `or 0` 改成 `and 0`，页数就永远从 0 开始比，
    读得更远的那条被更近的覆盖——用户会遇到"读到一半，下次打开回到前面"。
    """
    _put(con, "新社/一", 12, 1, 300)      # 当前 key：读得更远、也更新
    _put(con, "旧社/一", 5, 0, 100)

    db_sync._merge_reading(con, "新社/一", "旧社/一")
    con.commit()

    assert tuple(_row(con, "新社/一")) == (12, 1, 300)
    assert _row(con, "旧社/一") is None, "旧 key 的进度行没删，下次还会撞 UNIQUE"


def test_merge_reading_is_symmetric_on_page(con):
    """反过来也一样：旧 key 读得更远时，页数要迁过来而不是丢掉。"""
    _put(con, "新社/一", 3, 0, 100)
    _put(con, "旧社/一", 40, 0, 200)

    db_sync._merge_reading(con, "新社/一", "旧社/一")
    con.commit()

    assert tuple(_row(con, "新社/一")) == (40, 0, 200)


@pytest.mark.parametrize("have_new,have_old", [(True, False), (False, True), (False, False)])
def test_merge_reading_noop_when_one_side_missing(con, have_new, have_old):
    """只有一侧有记录时**什么都不做**（`if not new or not old` 改成 and 会去读 None 崩掉）。"""
    if have_new:
        _put(con, "新社/一", 7, 0, 70)
    if have_old:
        _put(con, "旧社/一", 9, 0, 90)

    db_sync._merge_reading(con, "新社/一", "旧社/一")     # 不该抛
    con.commit()

    if have_new:
        assert tuple(_row(con, "新社/一")) == (7, 0, 70), "单侧存在时被改动了"
    if have_old:
        assert tuple(_row(con, "旧社/一")) == (9, 0, 90), "单侧存在时被误删"


# ---------------- _collect_group_works：path/key 去重与入库时间 ----------------

def _collect(g, seen, wanted, sp=None, sk=None, initial=True):
    sp = set() if sp is None else sp
    sk = set() if sk is None else sk
    db_sync._collect_group_works(g, g["name"], seen, wanted, sp, sk, initial)
    return seen, wanted


def test_collect_dedups_same_path_with_different_name():
    """同一个物理文件、两个不同名字 → 只收一条。

    `if path in seen_paths or key in seen_keys` 改成 and 后，名字变了的那条会被当成
    新作品再收一次（path 命中但 key 不命中 → and 为假 → 放行），库里出现两条同 path 记录。
    """
    g = {"name": "社团甲", "created_at": 0, "works": [
        {"name": "原名", "path": "D:/lib/社团甲/x.zip", "mtime": 100},
        {"name": "改名后", "path": "D:/lib/社团甲/x.zip", "mtime": 100},
    ]}
    seen, _wanted = _collect(g, [], [])
    assert seen == ["社团甲/原名"], seen


def test_collect_dedups_same_key_with_different_path():
    """同一个 key（同名作品）出现两条 → 只收一条，不能因为 path 不同就收两次。"""
    g = {"name": "社团甲", "created_at": 0, "works": [
        {"name": "同名", "path": "D:/lib/社团甲/a.zip", "mtime": 100},
        {"name": "同名", "path": "D:/lib/社团甲/b.zip", "mtime": 100},
    ]}
    seen, _wanted = _collect(g, [], [])
    assert len(seen) == 1, seen


def test_collect_skips_key_without_name():
    """作品名为空 → key 会拼成「社团/」，必须跳过（否则落库出现一条空名作品）。"""
    g = {"name": "社团甲", "created_at": 0, "works": [
        {"name": "", "path": "D:/lib/社团甲/x.zip", "mtime": 100},
        {"name": "正常", "path": "D:/lib/社团甲/y.zip", "mtime": 100},
    ]}
    seen, _wanted = _collect(g, [], [])
    assert seen == ["社团甲/正常"], seen


def test_collect_uses_file_mtime_only_on_initial_backfill():
    """首次建库用文件 mtime 作历史近似；日常扫描必须用"现在"（否则新作品沉底）。"""
    g = {"name": "社团甲", "created_at": 0, "updated_at": 500,
         "works": [{"name": "一", "path": "D:/lib/社团甲/一.zip", "mtime": 123}]}

    _s, wanted = _collect(g, [], [], initial=True)
    assert wanted[0][3] == 123, "首次回填应该用文件 mtime"

    before = int(time.time())
    _s, wanted = _collect(g, [], [], initial=False)
    assert wanted[0][3] >= before, "日常扫描应该用当前时刻，不能用 mtime"


# ---------------- 落库差分：变了才写、没变不许标脏 ----------------

def _work(**kw):
    w = {"name": "作品", "path": "P1", "kind": "archive", "mtime": 1,
         "pages": 2, "circle": "", "bare": ""}
    w.update(kw)
    return w


def test_archive_size_uses_file_size(tmp_path):
    """作品体积取文件大小；路径为空给 -1。

    3.7.124 起只剩压缩包，原先「folder 恒 -1」的分支已删除，这里只钉剩下两道语义。
    """
    f = tmp_path / "a.zip"
    f.write_bytes(b"z" * 7)

    assert db_sync._archive_size({"kind": "archive"}, str(f)) == 7
    assert db_sync._archive_size({"kind": "archive"}, "") == -1
    assert db_sync._archive_size({"kind": "archive"}, str(tmp_path / "缺失.zip")) == -1


def test_sync_works_updates_changed_fields(con):
    """字段变了必须 UPDATE（把 `old != fields` 写成 `==` 就反过来：变了不写、没变才写）。"""
    w = _work(bare="画师B")
    db_sync._scan_sync_works(con, [("K", "社", w, 0, "first_seen")], ["K"])
    con.commit()

    row = con.execute("SELECT name, bare FROM works WHERE key='K'").fetchone()
    assert tuple(row) == ("作品", "画师B"), "bare 落库被丢掉了"

    w2 = _work(bare="画师B", name="新名", mtime=9)
    db_sync._scan_sync_works(con, [("K", "社", w2, 0, "first_seen")], ["K"])
    con.commit()

    row = con.execute("SELECT name, mtime FROM works WHERE key='K'").fetchone()
    assert tuple(row) == ("新名", 9), "字段变了却没落库"


def test_sync_works_marks_dirty_only_when_something_changed(con):
    """没变化的行不该进 fts_dirty —— 否则每轮扫描都全量重建 FTS。"""
    w = _work()
    first = db_sync._scan_sync_works(con, [("K", "社", w, 0, "first_seen")], ["K"])
    assert "K" in first, "新插入的行必须重建 FTS"

    second = db_sync._scan_sync_works(con, [("K", "社", w, 0, "first_seen")], ["K"])
    assert second == set(), second


def test_sync_tags_skips_blank_rows(con):
    """type 或 name 为空的标签行不能落库（`and`→`or` 会把它们放进去）。"""
    db_sync._sync_tags(con, "K", {"tags": [("", "名"), ("tag", ""), ("tag", "正常")]}, {}, set())

    rows = con.execute("SELECT type, name FROM work_tags WHERE key='K'").fetchall()
    assert [tuple(r) for r in rows] == [("tag", "正常")], rows


def test_sync_tags_treats_only_original_as_manual(con):
    """只有 `original` 类型的既有行算"用户手册标签"；author 等解析产出的行该删就删。"""
    con.execute("INSERT INTO work_tags(key, type, name) VALUES('K','author','某作者')")
    _authors, have_tags = db_sync._existing_derived(con, ["K"])   # 与 sync_scan 同一取法

    db_sync._sync_tags(con, "K", {"tags": []}, have_tags, set())

    rows = con.execute("SELECT type FROM work_tags WHERE key='K'").fetchall()
    assert rows == [], "非 original 的既有行被当用户手册标签留下了"


def test_existing_derived_reads_rows_for_seen_keys(con):
    """`if not seen: return 空` —— 反了就在有作品时返回空表，作者/标签全部对账成"没有"。"""
    con.execute("INSERT INTO work_authors(key, author) VALUES('K1','甲')")
    con.execute("INSERT INTO work_tags(key, type, name) VALUES('K1','tag','乙')")

    have_authors, have_tags = db_sync._existing_derived(con, ["K1"])

    assert have_authors == {"K1": {"甲"}}, have_authors
    assert have_tags == {"K1": {("tag", "乙")}}, have_tags


def test_adopt_work_path_reports_no_migration(con):
    """没有别的 key 占着这个 path → (None, False)，不能谎报"迁移过"（会白重建 FTS）。"""
    assert db_sync._adopt_work_path(con, "新key", "没人占用的路径", {}) == (None, False)


def test_merge_reading_finished_is_or_ed(con):
    """读完标记"取或"：任一侧读完就是读完（改成 and 会把已读完的进度改回未读）。"""
    _put(con, "新社/一", 5, 0, 10)
    _put(con, "旧社/一", 3, 1, 5)

    db_sync._merge_reading(con, "新社/一", "旧社/一")
    con.commit()

    assert tuple(_row(con, "新社/一")) == (5, 1, 10)


# ---------------- 首次回填：added_at 与 backfill_done ----------------

def test_collect_falls_back_to_group_arrival_when_mtime_missing(con):
    """回填时文件没有 mtime → 退回社团「最近入库」时间，不能记成 0（会沉到列表最末）。"""
    g = {"name": "社", "updated_at": 123456,
         "works": [{"name": "作品", "path": "P", "mtime": 0}]}

    _seen, wanted = db_sync._scan_collect(con, [g], True)

    assert wanted[0][3] == 123456, wanted


def test_sync_scan_marks_backfill_done(con):
    """首轮回填结束后必须打标，否则每轮都当首轮（added_at 永远取文件时间）。"""
    db_sync.sync_scan([])

    c = meta_store._connect()
    assert meta_store._kv_get(c, "backfill_done") == "1"


def test_prune_warns_when_it_refuses_to_delete(con, caplog):
    """骤减闸门判定"异常扫描"时必须留下一条警告 —— 静默只更新不删，事后没人知道发生过。"""
    for i in range(60):
        con.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages,"
                    " kind, circle, bare, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("k%d" % i, "社", "作品%d" % i, "P%d" % i, 1, 1, 1, "archive", "", "", 0))
    con.commit()

    caplog.set_level("WARNING", logger="meta_store")
    removed = db_sync._scan_prune(con, ["k0"])          # 60 行 → 只剩 1 行，属于骤减

    assert removed == [], "骤减时不该删任何行"
    assert any("拒绝派生表修剪" in r.getMessage() for r in caplog.records), \
        [r.getMessage() for r in caplog.records]


# ---------------- 搬目录（key + path 同时变）：入库时间必须保住 ----------------

def _mk(path, name):
    """一条扫描结果里的作品（字段与 scan 产出一致的最小集）。"""
    return {"name": name, "path": str(path), "mtime": 100, "pages": 3,
            "kind": "archive", "circle": "社A", "bare": ""}


def _seed(con, key, group, name, path, added):
    con.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages,"
                " kind, circle, bare, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (key, group, name, str(path), 1, 100, 3, "archive", group, "", added))
    con.commit()


def test_moved_dir_keeps_added_at(con, tmp_path):
    """归位把作品搬到合作社团目录后，**入库时间不能被重置**。

    事故（2026-11-11 用户报障 N7747 社团跳到序列顶端）：`ますく堂\某.zip` 被归位到
    `N7747,ますく堂\某.zip`，key 与 path 同时变化 —— 旧实现两边都认不出来，INSERT 出
    一行新作品，added_at 盖成扫描那一刻，社团直接顶到「最近入库」首位。
    """
    old = tmp_path / "社A" / "同名.zip"
    old.parent.mkdir()
    old.write_bytes(b"x")
    _seed(con, "社A/同名", "社A", "同名", old, 1700000000)

    new = tmp_path / "社A,社B" / "同名.zip"
    new.parent.mkdir()
    old.rename(new)                      # 搬家：老路径不复存在

    key = "社A,社B/同名"
    db_sync._scan_sync_works(con, [(key, "社A,社B", _mk(new, "同名"), int(time.time()), "first_seen")], [key])
    con.commit()

    rows = con.execute("SELECT key, added_at, path FROM works").fetchall()
    assert len(rows) == 1, "搬目录后不许留下两条同名作品：%r" % (rows,)
    assert rows[0][0] == key
    assert rows[0][1] == 1700000000, "入库时间被重置了 —— 社团会因此跑到「最近入库」最前"
    assert rows[0][2] == str(new), "新路径没落库"


def test_copy_with_same_name_is_not_adopted(con, tmp_path):
    """**同名副本**（老文件还在）不许认领成同一部：那是两部作品，不是搬家。"""
    old = tmp_path / "社A" / "同名.zip"
    old.parent.mkdir()
    old.write_bytes(b"x")
    _seed(con, "社A/同名", "社A", "同名", old, 1700000000)

    new = tmp_path / "社B" / "同名.zip"
    new.parent.mkdir()
    new.write_bytes(b"y")                 # 副本：老文件仍在

    key = "社B/同名"
    db_sync._scan_sync_works(con, [(key, "社B", _mk(new, "同名"), int(time.time()), "first_seen")], [key])
    con.commit()

    rows = con.execute("SELECT key, added_at FROM works ORDER BY key").fetchall()
    assert len(rows) == 2, "同名副本被误当成搬家，丢掉了一条作品：%r" % (rows,)
    assert dict(rows)[key] != 1700000000, "副本应作为新作品入库（有自己的入库时间）"


def test_ambiguous_same_name_is_not_adopted(con, tmp_path):
    """同名候选不止一条时放弃认领 —— 并错比多一条更糟（会把两部作品的进度搅在一起）。"""
    a = tmp_path / "社A" / "同名.zip"
    a.parent.mkdir()
    a.write_bytes(b"x")
    b = tmp_path / "社C" / "同名.zip"
    b.parent.mkdir()
    b.write_bytes(b"y")
    _seed(con, "社A/同名", "社A", "同名", a, 1700000000)
    _seed(con, "社C/同名", "社C", "同名", b, 1700000000)
    a.unlink()                            # 两部都"文件不在" → 候选不唯一
    b.unlink()

    new = tmp_path / "社D" / "同名.zip"
    new.parent.mkdir()
    new.write_bytes(b"z")
    key = "社D/同名"
    db_sync._scan_sync_works(con, [(key, "社D", _mk(new, "同名"), int(time.time()), "first_seen")], [key])
    con.commit()

    keys = [r[0] for r in con.execute("SELECT key FROM works ORDER BY key")]
    assert key in keys and len(keys) == 3, "候选不唯一时不该认领：%r" % (keys,)


# ---------------- 入库即检测（3.9.9）----------------

def test_scan_queues_only_new_or_changed_works(con, tmp_path, monkeypatch):
    """扫描只把「新入库」和「mtime 变了」的包排给水印检测。

    3.9.9 之前检测全靠手动跑脚本，两次扫描之间入库的作品一直不带角标。
    这条钉住三件事：新作品要排、内容没变的**不要**重复排（每部要跑 OCR，很贵）、
    换源替换（mtime 变）要重排。
    """
    from services import watermark

    queued = []
    monkeypatch.setattr(watermark, "submit", lambda paths, reason="": queued.append(list(paths)) or len(paths))
    folder = tmp_path / "社A"
    folder.mkdir()
    a = folder / "作品一.zip"
    a.write_bytes(b"x")

    def scan(mtime):
        key = "社A/作品一"
        w = {"name": "作品一", "path": str(a), "mtime": mtime, "pages": 3,
             "kind": "archive", "circle": "社A", "bare": ""}
        db_sync.sync_scan([{"name": "社A", "updated_at": 1790000000, "works": [w]}])
        return key

    scan(100)
    assert queued and queued[-1] == [str(a)], "新入库的包没有排队检测：%r" % (queued,)

    queued.clear()
    scan(100)                                   # 内容没变
    assert not queued, "没变化的作品被重复排队（每部要跑一次 OCR，太贵）：%r" % (queued,)

    scan(200)                                   # mtime 变 = 换源替换的形状
    assert queued and queued[-1] == [str(a)], "替换后的包没有重新排队：%r" % (queued,)


# ---------------- 换源改名（3.9.13）----------------

def _put_work(c, key, name, path, at=1790000000):
    c.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages, kind,"
              " circle, bare, added_at, added_src) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (key, key.split("/")[0], name, path, 10, 100, 4, "zip",
               key.split("/")[0], "", at, "first_seen"))


def test_rename_work_path_moves_row_and_progress(con):
    """换源把作品名换掉之后，works 行与阅读进度必须跟着新 key 走。

    不迁的话，下一次扫描看到"旧 path 没了、新 path 出现"，就把这部当**新作品**入库：
    入库时间被重置（社团排序又乱）、阅读进度/收藏/标签全丢。
    """
    _put_work(con, "社A/旧名", "旧名", "D:/lib/社A/旧名.zip")
    _put(con, "社A/旧名", 3, 0, 1790000100)
    con.commit()

    new_key = db_sync.rename_work_path("D:/lib/社A/旧名.zip", "D:/lib/社A/新名.zip")

    assert new_key == "社A/新名"
    row = con.execute("SELECT name, path, added_at FROM works WHERE key=?", (new_key,)).fetchone()
    assert row == ("新名", "D:/lib/社A/新名.zip", 1790000000), "入库时间不能被改名重置"
    assert _row(con, new_key) == (3, 0, 1790000100), "阅读进度要跟着走"
    assert not con.execute("SELECT 1 FROM works WHERE key='社A/旧名'").fetchone()


def test_rename_work_path_is_a_noop_for_external_library(con):
    """外部库作品本就**不在** works 表里：换源改名对这里必须是空操作，不能顺手插一行。"""
    before = con.execute("SELECT COUNT(*) FROM works").fetchone()[0]
    assert db_sync.rename_work_path("D:/outer/社A/a.zip", "D:/outer/社A/b.zip") == ""
    assert con.execute("SELECT COUNT(*) FROM works").fetchone()[0] == before
