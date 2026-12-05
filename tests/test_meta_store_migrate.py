# -*- coding: utf-8 -*-
"""meta.db 列迁移：补不上列时必须发声，且不能把缺列的连接交出去。

来由（用户指出的具体隐患）：`_ensure_columns` 原本整段 `except Exception: pass`
（实现搬到 `services/db_bootstrap.ensure_columns`，`meta_store._ensure_columns` 只转发）。
库被锁（`database is locked`，两进程同时首启、或备份/杀软短时占用）时 `ALTER TABLE` 会失败，
连接照样交出去 —— 此后**任何读写 `sha1` 的地方**都会以「no such column: sha1」炸在很远的位置
（可能是一次扫描跑到一半，也可能只是某个面板请求），而日志里一个字都没有。排查时只能看到
"用着用着就报错"，看不出是启动时那一次迁移没成。

修法与判据：
  * 缺列是**必炸**状态 → 补不上就不交连接（`_connect` 抛，错误指向根因）；
  * 失败必须留痕（CRITICAL，带表名/列名/原始错误）；
  * 并发首启的 `duplicate column name` 属于"别人刚补上"，复查确认后放行；
  * 建连失败要把半成品连接关掉，且**不缓存**（下次调用能重试）。
"""
import logging
import os
import re
import sqlite3
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import meta_store  # noqa: E402
from services import db_bootstrap  # noqa: E402


class _Conn:
    """假连接：PRAGMA 返回列清单，ALTER 按剧本抛异常或补列；UPDATE 当无操作。

    补的列名从 ALTER 语句里解析，所以新增列（sha1 / added_src …）不用改这个假连接。
    """

    def __init__(self, cols, alter_exc=None, grow_on_alter=False):
        self.cols = list(cols)
        self.alter_exc = alter_exc
        self.grow_on_alter = grow_on_alter
        self.executed = []
        self.commits = 0

    def execute(self, sql, *args):
        self.executed.append(sql)
        if sql.lstrip().upper().startswith("PRAGMA"):
            return [(0, c, "TEXT", 0, None, 0) for c in self.cols]
        if sql.lstrip().upper().startswith("UPDATE"):
            return _Cursor()                   # added_src 值回填：假连接不模拟数据
        if self.grow_on_alter:
            name = self._alter_column(sql)
            if name and name not in self.cols:
                self.cols.append(name)         # 模拟另一个进程抢先把列加上了
        if self.alter_exc:
            raise self.alter_exc
        name = self._alter_column(sql)
        if name and name not in self.cols:
            self.cols.append(name)
        return None

    @staticmethod
    def _alter_column(sql):
        m = re.search(r"ADD\s+COLUMN\s+(\w+)", sql, re.I)
        return m.group(1) if m else None

    def commit(self):
        self.commits += 1


class _Cursor:
    """够用的假游标：只提供 rowcount。"""

    rowcount = 0


# ---------------------------------------------------------------
# 正常路径
# ---------------------------------------------------------------
def test_has_sha1_on_fresh_table(tmp_path):
    p = tmp_path / "m.db"
    c = sqlite3.connect(str(p))
    c.execute("CREATE TABLE works(key TEXT PRIMARY KEY, name TEXT, sha1 TEXT)")

    assert db_bootstrap._has_sha1(c) is True
    c.close()


def test_ensure_columns_adds_missing_column(tmp_path):
    """老库（没有 sha1）要被补上，且补完能真的读该列。"""
    p = tmp_path / "old.db"
    c = sqlite3.connect(str(p))
    c.execute("CREATE TABLE works(key TEXT PRIMARY KEY, name TEXT)")
    c.commit()

    meta_store._ensure_columns(c)

    assert db_bootstrap._has_sha1(c) is True
    c.execute("SELECT sha1 FROM works")        # 补不上这里就会 OperationalError
    c.close()


def test_ensure_columns_is_noop_when_present():
    """已经有列时不该再发 ALTER（重复补列会抛 duplicate column name）。"""
    c = _Conn(["key", "name", "sha1", "added_src"])

    meta_store._ensure_columns(c)

    assert not any("ALTER" in s.upper() for s in c.executed), c.executed


def test_ensure_columns_adds_added_src():
    """added_src（入库时间来源）与 sha1 同级：老库必须补上，否则排序只能靠猜。"""
    c = _Conn(["key", "name", "sha1"])

    meta_store._ensure_columns(c)

    assert "added_src" in c.cols
    assert any("added_src" in s for s in c.executed if "ALTER" in s.upper())


# ---------------------------------------------------------------
# 失败路径：必须发声，且不能静默
# ---------------------------------------------------------------
def test_ensure_columns_raises_and_logs_when_locked(caplog):
    """库被锁时必须抛出 + 留一条 CRITICAL（原来这里是 `except Exception: pass`）。

    抛出是关键：缺列之后每条读写 sha1 的语句都会失败，早炸在建连处才能一眼看到根因；
    只记日志而继续返回连接，等于把故障挪到几十行之外。
    """
    c = _Conn(["key", "name"], alter_exc=sqlite3.OperationalError("database is locked"))

    with caplog.at_level(logging.CRITICAL, logger=meta_store.__name__):
        with pytest.raises(sqlite3.OperationalError) as ei:
            meta_store._ensure_columns(c)

    assert "database is locked" in str(ei.value)
    assert any("sha1" in r.message and r.levelno == logging.CRITICAL
               for r in caplog.records), caplog.records


def test_ensure_columns_tolerates_concurrent_add():
    """并发首启：另一个进程刚好加上了 → 复查确认后当成功，不要把应用判死。"""
    c = _Conn(["key", "name"],
              alter_exc=sqlite3.OperationalError("duplicate column name: sha1"),
              grow_on_alter=True)

    meta_store._ensure_columns(c)              # 不抛

    assert db_bootstrap._has_sha1(c) is True


def test_ensure_columns_raises_on_other_operational_error(caplog):
    """`duplicate column` 之外的操作错误（磁盘满、只读库）不能当成功。"""
    c = _Conn(["key", "name"],
              alter_exc=sqlite3.OperationalError("attempt to write a readonly database"))

    with caplog.at_level(logging.CRITICAL, logger=meta_store.__name__):
        with pytest.raises(sqlite3.OperationalError):
            meta_store._ensure_columns(c)


# ---------------------------------------------------------------
# _connect：失败不缓存连接，下次可重试
# ---------------------------------------------------------------
def test_connect_does_not_cache_a_failed_migration(tmp_path, monkeypatch):
    """迁移失败 → 建连失败、不缓存半成品连接；恢复后再次调用要能正常建起来。"""
    monkeypatch.setattr(meta_store, "DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setattr(meta_store, "_CONN", None)
    monkeypatch.setattr(meta_store, "_OPEN_PATH", None)

    def boom(_c):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(meta_store, "_ensure_columns", boom)
    with pytest.raises(sqlite3.OperationalError):
        meta_store._connect()
    assert meta_store._CONN is None, "失败的连接被缓存了，之后每次调用都会拿到缺列的库"

    monkeypatch.undo()
    monkeypatch.setattr(meta_store, "DB_PATH", str(tmp_path / "m.db"))
    c = meta_store._connect()

    assert c is not None and db_bootstrap._has_sha1(c)
    assert meta_store._CONN is c
    meta_store.close()
