# -*- coding: utf-8 -*-
"""备份目录的容量硬约束。

用户 2026-10-31：「给备份留个硬约束程序：目录总大小不得超过 150MB」。实测它曾经涨到
396MB：34 份快照（每份约 12MB）＋ 20 个 `-wal`/`-shm` 伴生残骸 ＋ 2 个手工孤儿文件。

原来只有"份数"规则（最近 30 份 + 每日首份），在单份 12MB 的现实体量下等于没有约束
（30 × 12MB = 360MB）。本版加字节上限，并让删除动作连伴生文件一起清。
"""
import pytest

import meta_store
from services import meta_backup


@pytest.fixture()
def bk(tmp_path, monkeypatch):
    d = tmp_path / "backups"
    d.mkdir()
    monkeypatch.setattr(meta_store, "BACKUP_DIR", str(d))
    meta_store.close()
    c = meta_store._connect()
    yield d, c
    meta_store.close()


def _mk(d, c, fname, size, at):
    p = d / fname
    p.write_bytes(b"x" * size)
    c.execute("INSERT INTO snapshots(at, file, note) VALUES(?,?,?)", (at, fname, "测试"))
    return p


def _left(d):
    return sorted(p.name for p in d.glob("meta_*.db"))


def test_trims_from_oldest_until_under_budget(bk, monkeypatch):
    """超字节上限时从**最旧的**开始删，删到不超为止。"""
    d, c = bk
    monkeypatch.setattr(meta_backup, "_SNAPSHOT_MAX_BYTES", 250)
    for i in range(5):
        _mk(d, c, "meta_2026010%d000000.db" % (i + 1), 100, at=1000 + i)
    c.commit()

    meta_backup._retention(c)

    assert _left(d) == ["meta_20260104000000.db", "meta_20260105000000.db"]


def test_always_keeps_at_least_newest_one(bk, monkeypatch):
    """上限比单份还小时也必须留最新一份 —— 备份全清空等于没有时间机器。"""
    d, c = bk
    monkeypatch.setattr(meta_backup, "_SNAPSHOT_MAX_BYTES", 10)
    for i in range(3):
        _mk(d, c, "meta_2026010%d000000.db" % (i + 1), 100, at=1000 + i)
    c.commit()

    meta_backup._retention(c)

    assert _left(d) == ["meta_20260103000000.db"]


def test_deletes_companion_wal_and_shm(bk, monkeypatch):
    """删快照要连 `-wal`/`-shm` 一起删（旧实现只 unlink 主文件，留下 20 个残骸）。"""
    d, c = bk
    monkeypatch.setattr(meta_backup, "_SNAPSHOT_MAX_BYTES", 100)
    old = _mk(d, c, "meta_20260101000000.db", 100, at=1000)
    (d / (old.name + "-wal")).write_bytes(b"")
    (d / (old.name + "-shm")).write_bytes(b"s" * 20)
    _mk(d, c, "meta_20260102000000.db", 100, at=2000)
    c.commit()

    meta_backup._retention(c)

    assert _left(d) == ["meta_20260102000000.db"]
    assert not (d / (old.name + "-wal")).exists()
    assert not (d / (old.name + "-shm")).exists()


def test_sweeps_orphan_companions(bk):
    """没有主文件的伴生残骸一律清掉（历史版本留下的，占空间又没人管）。"""
    d, c = bk
    (d / "meta_20250101000000.db-wal").write_bytes(b"")
    (d / "meta_20250101000000.db-shm").write_bytes(b"s" * 20)
    (d / "meta_20260101000000.db").write_bytes(b"x" * 10)
    (d / "meta_20260101000000.db-wal").write_bytes(b"")     # 这个有主文件 → 保留
    c.commit()

    meta_backup._retention(c)

    assert not (d / "meta_20250101000000.db-wal").exists()
    assert not (d / "meta_20250101000000.db-shm").exists()
    assert (d / "meta_20260101000000.db-wal").exists(), "有主文件的伴生文件不该被误删"


def test_never_touches_user_owned_files(bk, monkeypatch):
    """用户手工放进 backups/ 的其它 .db 一概不碰（只裁 `meta_` 前缀的快照）。"""
    d, c = bk
    monkeypatch.setattr(meta_backup, "_SNAPSHOT_MAX_BYTES", 50)
    mine = d / "user-own-backup.db"
    mine.write_bytes(b"y" * 500)
    _mk(d, c, "meta_20260101000000.db", 100, at=1000)
    c.commit()

    meta_backup._retention(c)

    assert mine.exists(), "用户自己的文件被删了"
    assert _left(d) == ["meta_20260101000000.db"], "上限比单份还小时也要留最新一份"


def test_noop_when_under_budget(bk, monkeypatch):
    """没超限就什么都不删。"""
    d, c = bk
    monkeypatch.setattr(meta_backup, "_SNAPSHOT_MAX_BYTES", 10 * 1024 * 1024)
    for i in range(3):
        _mk(d, c, "meta_2026010%d000000.db" % (i + 1), 100, at=1000 + i)
    c.commit()

    meta_backup._retention(c)

    assert len(_left(d)) == 3
