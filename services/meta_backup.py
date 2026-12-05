# -*- coding: utf-8 -*-
"""services/meta_backup.py —— meta.db 的时间机器与全量导出（从 meta_store 拆出）。

为什么拆：`meta_store` 913 有效代码行 / 1235 物理行，已远超 400/800 预算（见
docs/engineering-discipline.md §3）。这一簇（快照/保留策略/列表/恢复/导出）在
`meta_store` 内部**只被外部调用**，是天然的搬移单元。

调用方式不变：`meta.snapshot()` / `meta.backup_list()` 等由 meta_store 的 PEP 562
`__getattr__` 惰性转发到这里；`monkeypatch.setattr(meta_store, "DB_PATH"/"BACKUP_DIR")`
仍然生效（连接与目录都由 `meta.*` 现读，不在导入期取值）。
"""
import logging
import os
import sqlite3
import time
import traceback

import meta_store as meta

log = logging.getLogger(__name__)

_SNAPSHOT_KEEP = 30          # 保留最近 30 份 + 每日首份
_SNAPSHOT_MIN_INTERVAL = 60  # 非强制快照节流（秒）：批量操作（一键归档等）不刷屏
# **硬约束**——backups/ 里快照文件的总字节不得超过这个数。
# 单份约 12MB，150MB 实际只放得下 ~12 份，所以份数规则（30 + 每日首份）在真实体量下
# 基本轮不到生效，字节约束才是真正起作用的那道闸。用户 2026-10-31 明确要求"目录总大小
# 不得超过 150MB"——它曾经涨到 396MB（34 份 × 12MB + 20 个伴生残骸 + 2 个手工孤儿）。
_SNAPSHOT_MAX_BYTES = 150 * 1024 * 1024


def snapshot(note="", force=False):
    """meta.db 快照到 backups/（sqlite backup API 原子复制，WAL 内容一并落盘）。
    非强制快照 60 秒节流：批量操作（一键归档/导入流水线）不产生备份风暴。"""
    with meta._LOCK:
        c = meta._connect()
        try:
            if not force:
                last = float(meta._kv_get(c, "last_snapshot_at") or 0)
                if time.time() - last < _SNAPSHOT_MIN_INTERVAL:
                    return None
            os.makedirs(meta.BACKUP_DIR, exist_ok=True)
            stamp = time.strftime("%Y%m%d%H%M%S")
            fname = "meta_%s.db" % stamp
            dest = os.path.join(meta.BACKUP_DIR, fname)
            i = 0
            while os.path.exists(dest):
                i += 1
                fname = "meta_%s_%02d.db" % (stamp, i)
                dest = os.path.join(meta.BACKUP_DIR, fname)
            c.commit()
            dst = sqlite3.connect(dest)
            try:
                c.backup(dst)
            finally:
                dst.close()
            now = int(time.time())
            c.execute("INSERT INTO snapshots(at, file, note) VALUES(?,?,?)", (now, fname, note))
            meta._kv_set(c, "last_snapshot_at", repr(time.time()))
            c.commit()
            _retention(c)
            return fname
        except Exception:
            try:
                c.rollback()
            except Exception:
                pass
            return None


def _retention(c):
    """快照保留：份数（最近 N + 每日首份）与**总字节（150MB 硬上限）**双重约束。

    字节约束优先：份数规则算出的保留集一旦超限，从**最旧的**开始继续砍，至少留最新一份。
    只裁 `meta_` 前缀的快照文件；用户手工放进 backups/ 的其它 `.db` 一概不碰（宁可让目录
    超限可见，也不误删用户的东西）。删快照时连 `-wal`/`-shm` 一起删——只
    `unlink` 主文件，留下了 20 个伴生残骸（0 字节 .db-wal + 32KB .db-shm）。
    """
    try:
        files = [r[0] for r in c.execute(
            "SELECT file FROM snapshots ORDER BY at DESC, id DESC").fetchall()]
        keep = set(files[:_SNAPSHOT_KEEP])
        first_of_day = {}
        for f in reversed(files):                 # 旧 → 新：同日最早的那份留下
            first_of_day[str(f)[5:13]] = f        # meta_YYYYMMDD…（文件名即时间戳）
        keep.update(first_of_day.values())
        _purge_snapshots(c, _shrink_to_budget(keep, files))
        _sweep_orphans()
    except Exception:
        # 清理失败不该让本次快照失败，但"旧快照堆积"必须留痕
        log.warning("快照保留策略执行失败（旧快照可能无限堆积）：%s", traceback.format_exc())


def _shrink_to_budget(keep, files):
    """按总字节上限裁保留集：从最旧的丢起，至少留最新一份。"""
    sizes = {f: _snapshot_size(f) for f in files}
    total = sum(sizes.values())
    out = set(keep)
    for f in reversed(files):                     # 旧 → 新
        if total <= _SNAPSHOT_MAX_BYTES or len(out) <= 1:
            break
        if f in out:
            out.discard(f)
            total -= sizes.get(f, 0)
    return out


def _snapshot_size(fname):
    """单个快照的字节数（文件已不在 → 0，不参与预算）。"""
    try:
        return os.path.getsize(os.path.join(meta.BACKUP_DIR, str(fname)))
    except OSError:
        return 0


def _purge_snapshots(c, keep):
    """删掉不在保留集里的快照：表记录 + 主文件 + 伴生 -wal/-shm。"""
    for (f,) in c.execute("SELECT file FROM snapshots").fetchall():
        if f in keep:
            continue
        c.execute("DELETE FROM snapshots WHERE file=?", (f,))
        _unlink_snapshot(f)


def _unlink_snapshot(fname):
    for suf in ("", "-wal", "-shm"):
        try:
            os.unlink(os.path.join(meta.BACKUP_DIR, str(fname) + suf))
        except OSError:
            continue


def _sweep_orphans():
    """清掉没有主文件的 -wal/-shm 残骸（历史版本只删主文件留下的）。"""
    try:
        names = os.listdir(meta.BACKUP_DIR)
    except OSError:
        return
    for n in names:
        if not (n.endswith(".db-wal") or n.endswith(".db-shm")):
            continue
        if os.path.exists(os.path.join(meta.BACKUP_DIR, n[:-4])):
            continue
        try:
            os.unlink(os.path.join(meta.BACKUP_DIR, n))
        except OSError:
            continue


def backup_list():
    """目录实况为准（含恢复后遗留的孤儿快照），note 从 snapshots 表尽力补全。"""
    with meta._LOCK:
        c = meta._connect()
        notes = {r[0]: (r[1], r[2]) for r in
                 c.execute("SELECT file, at, note FROM snapshots")}
        out = []
        try:
            names = os.listdir(meta.BACKUP_DIR)
        except OSError:
            names = []
        for n in sorted(names, reverse=True):
            if not (n.startswith("meta_") and n.endswith(".db")):
                continue
            p = os.path.join(meta.BACKUP_DIR, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            at, note = notes.get(n, (int(st.st_mtime), ""))
            out.append({"file": n, "at": at, "size": st.st_size, "note": note})
        return out


def backup_restore(fname):
    """恢复快照：先快照当前（可撤销），再原子替换 meta.db。返回 (ok, message)。"""
    fname = os.path.basename(str(fname or ""))
    if not fname.startswith("meta_") or not fname.endswith(".db"):
        return False, "非法快照文件名"
    src = os.path.join(meta.BACKUP_DIR, fname)
    if not os.path.isfile(src):
        return False, "快照不存在：" + fname
    with meta._LOCK:
        c = meta._connect()
        pre = snapshot("恢复前自动快照", force=True)
        c.close()
        meta.close()                  # 置空 _CONN/_OPEN_PATH 并清缓存，随后按新文件重开
        try:
            os.replace(src, os.path.abspath(meta.DB_PATH))
            for suf in ("-wal", "-shm"):
                try:
                    os.unlink(os.path.abspath(meta.DB_PATH) + suf)
                except OSError:
                    pass
        except OSError as e:
            return False, "恢复失败：" + str(e)
        c2 = meta._connect()
        # 恢复前那份快照的记录随旧库被替换掉了：在新库里补记，保证可再撤销
        if pre:
            c2.execute("INSERT INTO snapshots(at, file, note) VALUES(?,?,?)",
                       (int(time.time()), pre, f"恢复前自动快照（被恢复：{fname}）"))
            c2.commit()
        return True, "已恢复快照：" + fname + (f"（恢复前状态已存为 {pre}）" if pre else "")


def export_json():
    """全量元数据 JSON 导出（灾备兜底，可离开本系统）。"""
    with meta._LOCK:
        c = meta._connect()
        tables = {}
        for t in ("works", "work_authors", "work_tags", "author_aliases", "artist_circles",
                  "circles", "reading", "ratings", "favorites", "meta_kv"):
            cols = [d[1] for d in c.execute("PRAGMA table_info(%s)" % t)]
            tables[t] = [dict(zip(cols, row)) for row in c.execute("SELECT * FROM %s" % t)]
        return {"exported_at": int(time.time()), "schema": 1, "tables": tables}
