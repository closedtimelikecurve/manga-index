# -*- coding: utf-8 -*-
"""`works.added_at`（首次入库时间）的写入不变量。

为什么单独立一个测试文件：added_at 是**排序键**——网页 `core.js` 用
`(w.added_at || 0)` 排分区内"新→旧"、APP 画师/社团/原作/标签页同款、
画师页 SQL 直接 `ORDER BY w.added_at DESC`、社团「最近入库」拿它当唯一见证。
它一旦是 0，这部作品就沉到列表末尾；它一旦是"扫描时刻"而不是"首次见到"，
整库顺序就被一次搬目录全部重置。

2026-11-11 体检实测：2414 部作品里 37 部 added_at = 0（全是 10-17/10-18 那批
先经导入登记、再由扫描认领的作品），其中 6 个社团只有这一批 → 整社没有入库见证。
根因是**写入方不止一处**，只有 `db_sync.sync_scan` 那条路会盖章：

  * `db_sync._collect_group_works`  首次回填时 `mtime or 社团时间` 都缺 → 算出 0
  * `inbox_db.work_register_sha1`   占位行**不写** added_at（默认 0）
  * 占位行一旦存在，扫描认领既有行后**有意不更新** added_at → 0 永久留存

这里把三条钉住：绝不写 0、占位行也要盖章、认领之后 0 会被补回来。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import meta_store as meta  # noqa: E402
from services import db_sync, inbox_db  # noqa: E402


def _row(key):
    c = meta._connect()
    return c.execute("SELECT added_at, mtime FROM works WHERE key=?", (key,)).fetchone()


def _insert_zero(key, mtime=0, path=None):
    c = meta._connect()
    c.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages, kind,"
              " circle, bare, added_at, seen_at, sha1)"
              " VALUES(?,?,?,?,?,?,?,?,?,?,0,0,NULL)",
              (key, key.split("/")[0], key.split("/")[-1], path or ("D:/lib/%s.zip" % key),
               1024, mtime, 10, "archive", "", ""))
    c.commit()


def test_collect_never_emits_zero_added_at():
    """首次回填且 mtime / 社团时间都读不到时，也必须给一个正数时间戳。

    旧实现 `(mtime0 or updated_at) if initial else now` 在这一支上返回 **0**——
    0 不是"很久以前"，它是"没有入库时间"，网页 `|| 0` 直接沉底。"""
    seen, seen_paths, seen_keys = [], set(), set()
    wanted = []
    db_sync._collect_group_works(
        {"name": "社团A", "updated_at": 0,
         "works": [{"name": "作品一", "path": "D:/lib/社团A/作品一.zip", "mtime": 0}]},
        "社团A", seen, wanted, seen_paths, seen_keys, True)
    assert len(wanted) == 1
    assert wanted[0][3] > 0, "首次回填算出 added_at=0：这部作品会在网页端永久沉底"


def test_collect_keeps_mtime_when_available():
    """回填口径不变：有 mtime 就用 mtime（历史近似），不要被上面的兜底改写。"""
    wanted = []
    db_sync._collect_group_works(
        {"name": "社团A", "updated_at": 999,
         "works": [{"name": "作品一", "path": "D:/lib/社团A/作品一.zip", "mtime": 1791000000}]},
        "社团A", [], wanted, set(), set(), True)
    assert wanted[0][3] == 1791000000


def test_inbox_register_stamps_added_at():
    """导入即时登记的占位行必须自带入库时间。

    这个占位行是**最早**能盖章的地方：扫描随后按 path/key 认领它，而认领
    有意不更新 added_at（那是"首次见到"的章），漏写就永久为 0。"""
    key = "社团A/作品一"
    inbox_db.work_register_sha1(key, "D:/lib/社团A/作品一.zip", 1024, "abc")
    row = _row(key)
    assert row is not None
    assert row[0] > 0, "占位行 added_at 仍是 0"

    # 二次登记不得把已有的入库时间往后推（INSERT OR IGNORE 语义）
    first = row[0]
    inbox_db.work_register_sha1(key, "D:/lib/社团A/作品一.zip", 1024, "abc")
    assert _row(key)[0] == first


def test_repair_backfills_zero_with_mtime():
    """库里的 0 会被 `_repair_missing_added_at` 按 mtime 补回来（幂等）。"""
    _insert_zero("社团A/作品一", mtime=1791000000)
    _insert_zero("社团B/作品二", mtime=0)
    c = meta._connect()
    assert db_sync._repair_missing_added_at(c) == 2
    c.commit()

    assert _row("社团A/作品一")[0] == 1791000000
    assert _row("社团B/作品二")[0] > 0, "mtime 也没有时必须退回当前时刻，不能留 0"

    # 幂等：再跑一次不该再命中任何行
    assert db_sync._repair_missing_added_at(c) == 0


def test_repair_is_wired_into_scan(monkeypatch):
    """防止修复被后面的重构删掉：sync_scan 的编排里必须调用修补阶段。"""
    calls = []
    monkeypatch.setattr(db_sync, "_repair_missing_added_at",
                        lambda c: calls.append(1) or 0)
    db_sync.sync_scan([])
    assert calls, "sync_scan 没有调用 _repair_missing_added_at"


def test_added_at_positive_for_every_work_after_scan(tmp_path, monkeypatch):
    """端到端：一部 mtime 读不到的作品走完整扫描后，added_at 依然为正。

    这是用户视角的那条：扫完库，任意一部作品的时间都不该是 0。"""
    root = tmp_path / "lib"
    circ = root / "社团A"
    circ.mkdir(parents=True)
    (circ / "[社团A] 作品一.zip").write_bytes(b"PK\x03\x04fake")
    monkeypatch.setitem(meta.__dict__, "DB_PATH", str(tmp_path / "meta.db"))
    meta.close()

    import app
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setattr(app.state, "index", {"v": 1, "originals_hash": "", "works": {}})
    app.state.index_keys.clear()
    app.state.lib["data"] = None

    lib = app.get_library(force=True)
    keys = [w["key"] if isinstance(w, dict) and "key" in w else None
            for g in lib["groups"] for w in g.get("works") or []]
    assert keys
    for g in lib["groups"]:
        for w in g.get("works") or []:
            assert w.get("added_at"), "扫描后的作品仍没有入库时间：%s" % w.get("name")

def test_batch_new_works_never_share_one_second(tmp_path, monkeypatch):
    """同一批被扫出来的新作品**不能共用同一个 added_at**（3.9.7）。

    用户视角：从外部库搬进 5 部、重扫入库，然后「最近入库」的顺序跟他操作时看到的
    毫无关系——因为 5 行的 added_at 全落在同一秒，排序只能退化成名称补位。
    3.8.4 只修了「从外部库导入」那条路（`routes/extlib_import._stamp_added`），扫描这条路
    仍在用裸 `int(time.time())`，于是同一症状换个入口又复发。
    """
    monkeypatch.setitem(meta.__dict__, "DB_PATH", str(tmp_path / "meta.db"))
    meta.close()
    c = meta._connect()
    meta._kv_set(c, "backfill_done", "1")       # 不是首建回填 → 走 first_seen 分支
    c.commit()

    groups = [{"name": "社团A", "updated_at": 1790000000,
               "works": [{"name": n, "path": "D:/lib/社团A/%s.zip" % n,
                          "mtime": 1790000000, "pages": 1}
                         for n in ("作品一", "作品二", "作品三")]}]
    db_sync.sync_scan(groups)

    rows = c.execute("SELECT added_at, added_src FROM works ORDER BY added_at").fetchall()
    stamps = [r[0] for r in rows]
    assert len(stamps) == 3
    assert len(set(stamps)) == 3, "同批新作品共用 added_at=%r：最近入库会退化成名称补位" % stamps
    assert {r[1] for r in rows} == {"first_seen"}, "扫描新增的时间来源必须标 first_seen"


def test_case_only_path_change_keeps_added_at(tmp_path, monkeypatch):
    """**只有大小写不同**的路径变更必须认领，不能当成新作品（3.9.8）。

    用户报障：「源文件替换不能被算入入库排序」。换源替换 5 部之后，5 个社团集体
    顶到「最近入库」最前——盘上文件名只差大小写（`(C107)` → `(c107)`、
    `[BLVEFO9 …]` → `[blvefo9 …]`、`@MTコミック` → `@mtコミック`）。
    Windows 文件系统不区分大小写，但 SQLite 的 `path = ?` 区分，于是认领落空、
    INSERT 出一行"新作品"，`added_at` 被盖成替换那一刻。

    这不是"改名"该有的结果：文件根本没动过，只是名字的写法变了。
    """
    monkeypatch.setitem(meta.__dict__, "DB_PATH", str(tmp_path / "meta.db"))
    meta.close()
    c = meta._connect()
    meta._kv_set(c, "backfill_done", "1")
    c.execute("INSERT INTO works(key,group_name,name,path,size,mtime,pages,kind,"
              " circle,bare,added_at,added_src) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              ("社团A/(C107) 作品", "社团A", "(C107) 作品", r"D:\lib\社团A\(C107) 作品.zip",
               10, 1, 1, "zip", "社团A", "", 1700000000, "first_seen"))
    c.commit()

    db_sync.sync_scan([{"name": "社团A", "updated_at": 1790000000,
                        "works": [{"name": "(c107) 作品",
                                   "path": r"D:\lib\社团A\(c107) 作品.zip",
                                   "mtime": 1790000000, "pages": 1}]}])

    rows = c.execute("SELECT key, added_at FROM works").fetchall()
    assert len(rows) == 1, "只改大小写不该多出一行（旧行该被认领迁移）：%r" % (rows,)
    assert rows[0][1] == 1700000000, "入库时间被替换动作重置成了扫描时刻：%r" % (rows,)


def test_stamp_matches_by_path_when_key_changed(tmp_path, monkeypatch):
    """改过社团名/换过归属的作品：`works.key` 与 state.lib 拼出的 key 对不上，
    但**物理路径没变**——这时必须按 path 认领，否则 added_at 回落成 0、整段沉底。

    真库实测（2026-11-12）：只按 key 匹配时有 14 部作品在序列化层丢掉 added_at，
    而体检 W1 只看 DB 是 0（DB 里它们好端端的）。这正是"排序总是出错"里最隐蔽的一类：
    数据没坏，是**读取时的连接条件**错了。
    """
    import app
    from services import index_cache

    monkeypatch.setitem(meta.__dict__, "DB_PATH", str(tmp_path / "meta.db"))
    meta.close()
    c = meta._connect()
    c.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages, kind,"
              " circle, bare, added_at, added_src) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              ("旧社团名/作品一", "旧社团名", "作品一", r"D:\<文库根>\旧社团名\作品一.zip",
               10, 1, 1, "zip", "旧社团名", "", 1700000000, "first_seen"))
    c.commit()

    groups = [{"name": "新社团名", "works": [
        {"name": "作品一", "path": r"D:\<文库根>\旧社团名\作品一.zip"}]}]
    index_cache._stamp_added_at(groups)
    w = groups[0]["works"][0]
    assert w["added_at"] == 1700000000, "改过社团名的作品按 path 没认领到入库时间"
    assert w["added_src"] == "first_seen"
