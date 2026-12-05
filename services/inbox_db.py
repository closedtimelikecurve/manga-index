# -*- coding: utf-8 -*-
"""services/inbox_db.py —— 收件箱登记与内容哈希去重（从 meta_store 拆出）。

为什么拆：拆分时 `meta_store` 已顶到 1545 行的冻结上限（后续持续增长到 1626，
再拆三条支线后落到 516 行）；这一簇在 meta_store 内部**没有被调用**，是天然的搬移单元。

调用方式不变：`meta.inbox_list()` / `meta.works_by_size()` 由 meta_store 的
PEP 562 `__getattr__` 惰性转发到这里，`monkeypatch.setattr(meta_store, "DB_PATH", ...)`
仍然生效（连接仍由 `meta._connect()` 提供，读的是打桩后的路径）。
"""
import time

import meta_store as meta


def inbox_upsert(src, name, size, mtime, sha1, proposal):
    """按 src 路径登记/更新收件项（文件重新落盘 = 内容变化 = 重新提案、回到 pending）。"""
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT id, mtime, state FROM inbox WHERE src=?", (src,)).fetchone()
        now = int(time.time())
        if row and row[1] == mtime:
            return row[0], False
        c.execute("INSERT OR REPLACE INTO inbox(src, name, size, mtime, sha1, proposal, state, at)"
                  " VALUES(?,?,?,?,?,?, 'pending', ?)", (src, name, size, mtime, sha1, proposal, now))
        c.commit()
        row2 = c.execute("SELECT id FROM inbox WHERE src=?", (src,)).fetchone()
        return row2[0], True


def inbox_list():
    with meta._LOCK:
        c = meta._connect()
        rows = c.execute("SELECT id, src, name, size, mtime, sha1, proposal, state, at"
                         " FROM inbox ORDER BY CASE state WHEN 'pending' THEN 0 ELSE 1 END, at DESC, id DESC").fetchall()
        return [{"id": r[0], "src": r[1], "name": r[2], "size": r[3], "mtime": r[4],
                 "sha1": r[5], "proposal": r[6], "state": r[7], "at": r[8]} for r in rows]


def inbox_get(iid):
    with meta._LOCK:
        c = meta._connect()
        r = c.execute("SELECT id, src, name, size, mtime, sha1, proposal, state, at"
                      " FROM inbox WHERE id=?", (iid,)).fetchone()
        if not r:
            return None
        return {"id": r[0], "src": r[1], "name": r[2], "size": r[3], "mtime": r[4],
                "sha1": r[5], "proposal": r[6], "state": r[7], "at": r[8]}


def inbox_set_state(iid, state):
    with meta._LOCK:
        c = meta._connect()
        cur = c.execute("UPDATE inbox SET state=? WHERE id=?", (state, iid))
        c.commit()
        return cur.rowcount > 0


def inbox_reset_state(old, new):
    """批量状态迁移（如 3.5.1 移除「忽略」→ ignored 变 pending）。返回影响行数。"""
    with meta._LOCK:
        c = meta._connect()
        cur = c.execute("UPDATE inbox SET state=? WHERE state=?", (new, old))
        c.commit()
        return cur.rowcount


def inbox_delete(iid):
    with meta._LOCK:
        c = meta._connect()
        cur = c.execute("DELETE FROM inbox WHERE id=?", (iid,))
        c.commit()
        return cur.rowcount > 0


def inbox_rebind(iid, src, name, mtime, sha1, size, proposal):
    """收件项**原位重绑**（3.7.126 增补信息改名专用）：id 保持不变——
    阅读进度（收件箱/<id>）与 APP 端引用都锚在 id 上，改名不许换 id。
    sha1/size 由调用方给（改名不动内容，沿用旧行免重哈希大文件）。"""
    with meta._LOCK:
        c = meta._connect()
        cur = c.execute("UPDATE inbox SET src=?, name=?, mtime=?, sha1=?, size=?, proposal=?"
                        " WHERE id=?",
                        (src, name, int(mtime), sha1, int(size), proposal, iid))
        c.commit()
        return cur.rowcount > 0


def inbox_update_proposal(iid, proposal):
    """只刷新提案 JSON（文件没变、解析规则变了时用）。

    `inbox_upsert` 走的是 "mtime 相同就直接返回"，所以规则升级后存量行的提案
    永远停在登记那一刻（实测：`XXの個人サークル` 被误判成汉化组而记下 circle=""，
    修好解析器也不会有任何变化）。这里给同步流程一个只改提案的出口。"""
    with meta._LOCK:
        c = meta._connect()
        cur = c.execute("UPDATE inbox SET proposal=? WHERE id=?", (proposal, iid))
        c.commit()
        return cur.rowcount > 0


def inbox_find_sha1(sha1, exclude_src=None):
    """队列内同内容项（跨改名重复的第一道防线）。"""
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT id, name FROM inbox WHERE sha1=? AND src IS NOT ? AND state='pending'",
                        (sha1, exclude_src)).fetchone()
        return {"id": row[0], "name": row[1]} if row else None


def works_by_size(size):
    """同体积作品（内容哈希去重的候选集：改名副本体积必相同）。"""
    with meta._LOCK:
        c = meta._connect()
        return [(r[0], r[1], r[2], r[3], r[4]) for r in c.execute(
            "SELECT key, group_name, name, path, sha1 FROM works WHERE size=?", (size,))]


def work_sha1_set(key, sha1):
    with meta._LOCK:
        c = meta._connect()
        c.execute("UPDATE works SET sha1=? WHERE key=?", (sha1, key))
        c.commit()


def work_register_sha1(key, path, size, sha1):
    """导入即时登记哈希基准（works 行可能尚未随扫描建立，先占位最小行；
    扫描同步会补全其余字段；同 key 已存在时不覆盖）。

    `added_at` 必须一起写：它就是"首次见到这部作品的时刻"，而占位行是**最早**
    能盖章的地方——占位行一旦存在，扫描认领到既有行后有意不更新 added_at
    （见 `services/db_sync._collect_group_works`），漏写这里就等于让这部作品
    永远没有入库时间（网页按 `added_at || 0` 沉底；社团级也拿不到入库见证）。
    `added_src='first_seen'` 一并写：这是真的"见到"的时刻，不是抄文件 mtime。"""
    with meta._LOCK:
        c = meta._connect()
        grp, _, nm = key.partition("/")
        c.execute("INSERT OR IGNORE INTO works(key, group_name, name, path, size, sha1,"
                  " added_at, added_src) VALUES(?,?,?,?,?,?,?,?)",
                  (key, grp, nm, str(path), int(size), sha1, int(time.time()), "first_seen"))
        c.commit()
