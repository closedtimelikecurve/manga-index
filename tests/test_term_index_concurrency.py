# -*- coding: utf-8 -*-
"""词条索引的 DB 查询必须与 `meta_store.close()` 互斥（3.9.14）。

`meta._connect()` 返回的是**全局单例** sqlite 连接（check_same_thread=False），
`close()` 直接把它关掉。词条索引跑在后台重扫线程里；修复前三条 SELECT 在锁外执行，
恰好撞上测试/恢复快照那边的 `close()`，SQLite C 层就是 use-after-close →
`Windows fatal exception: access violation`（pytest 全量偶发崩溃两次，栈顶都是
`term_index.py:97`）。修法是把整段查询纳入 `meta._LOCK`（close 自己也持这把锁）。

这里用一条会卡住的假连接，把"查询进行中"这个窗口撑开，验证 close 真的会等。
"""
import os
import sys
import threading

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import meta_store as meta                     # noqa: E402
from services import term_index              # noqa: E402


class _BlockingCursor:
    def __init__(self, started, release):
        self.started, self.release = started, release

    def __iter__(self):
        self.started.set()
        self.release.wait(5)                  # 兜底超时：断言失败也不会把测试挂死
        return iter(())


class _Conn:
    """第一次 execute 卡住，其余返回空集（三条查询都能跑完）。"""

    def __init__(self, started, release):
        self.started, self.release, self.n = started, release, 0

    def execute(self, _sql):
        self.n += 1
        if self.n == 1:
            return _BlockingCursor(self.started, self.release)
        return iter(())


def test_close_waits_for_term_index_query(monkeypatch):
    started, release, closed = threading.Event(), threading.Event(), threading.Event()
    monkeypatch.setattr(meta, "_connect", lambda: _Conn(started, release))
    monkeypatch.setattr(meta, "_CONN", None)         # close() 不必真关连接，只验证互斥
    monkeypatch.setattr(meta, "_OPEN_PATH", None)
    monkeypatch.setattr(meta, "_invalidate", lambda: None)
    got = {}

    def query():
        got["value"] = term_index._terms_from_db()

    def do_close():
        meta.close()
        closed.set()

    tq = threading.Thread(target=query, daemon=True)
    tc = threading.Thread(target=do_close, daemon=True)
    tq.start()
    try:
        assert started.wait(3), "词条索引没有进入查询"
        tc.start()
        assert not closed.wait(0.3), "close() 没等查询结束：SQLite 句柄会在查询中被关掉"
    finally:
        release.set()                                 # 无论断言成败都放线程走
    tq.join(3)
    tc.join(3)
    assert closed.wait(3), "查询结束后 close() 应该立刻完成"
    assert not tq.is_alive() and not tc.is_alive()
    assert got["value"] == ({}, {}, {})
