# -*- coding: utf-8 -*-
"""主库换源（3.9.31）：解析顺序、scope 传递、换完刷新索引。

用户 2026-11-16：「给主库也接入换源功能」。外部库那条路早就有（3.9.0/3.9.1），
主库要补的是三件容易被忽略的事：
  1. 解析顺序（同一个社团名两边都有时，先给外部库——原有入口行为不能变）；
  2. scope 要一路传到**落地的收尾**（可能几十分钟后才发生，见 services/refswap.py）；
  3. 换完要把索引标记重扫，否则界面还显示旧包的大小与页数。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import extlib_fetch as ef  # noqa: E402
from services import refsettle  # noqa: E402


@pytest.fixture()
def main_work(tmp_path, monkeypatch):
    path = tmp_path / "lib" / "社团A" / "作品一.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    w = {"group": "社团A", "name": "作品一", "path": str(path), "page_files": []}
    monkeypatch.setattr(app, "find_work", lambda g, n: w if (g, n) == ("社团A", "作品一") else None)
    return path, w


def test_extlib_wins_when_both_sides_have_the_name(monkeypatch, main_work):
    """外部库先命中时 scope 必须是 extlib——主库也有同名作品不能抢走原行为。"""
    from routes import extlib as ex
    monkeypatch.setattr(ex, "_resolve", lambda g, w: ("X:/ext/社团A/作品一.zip", "社团A", "作品一"))
    path, g, w, requested, scope = ef._resolve_refetch("社团A", "作品一")
    assert scope == "extlib" and path.startswith("X:/ext"), (path, scope)


def test_main_library_is_the_fallback(monkeypatch, main_work):
    from routes import extlib as ex
    monkeypatch.setattr(ex, "_resolve", lambda g, w: (None, "", ""))
    path, g, w, _requested, scope = ef._resolve_refetch("社团A", "作品一")
    assert scope == "main", scope
    assert os.path.isfile(path) and w == "作品一", (path, w)


def test_unknown_work_is_not_resolved(monkeypatch, main_work):
    from routes import extlib as ex
    monkeypatch.setattr(ex, "_resolve", lambda g, w: (None, "", ""))
    path, _g, _w, _r, scope = ef._resolve_refetch("社团A", "不存在的作品")
    assert path is None and scope == "extlib"


def _stub_after_replace(monkeypatch):
    """把 after_replace 的旁路动作全部打桩，只观察"要不要刷索引"。"""
    touched = []
    monkeypatch.setattr(app, "_lib_touch", lambda: touched.append(1))
    monkeypatch.setattr(app, "_inbox_sync", lambda: None, raising=False)
    from routes import extlib as ex
    monkeypatch.setattr(ex, "_forget_pages", lambda p: None)
    from services import watermark, db_sync
    monkeypatch.setattr(watermark, "submit", lambda paths, why: None)
    monkeypatch.setattr(db_sync, "rename_work_path", lambda a, b: "", raising=False)
    return touched


def test_main_scope_refreshes_the_index(monkeypatch, tmp_path):
    touched = _stub_after_replace(monkeypatch)
    old = str(tmp_path / "a.zip")
    new = str(tmp_path / "b.zip")
    refsettle.after_replace(old, new, "main")
    assert touched, "主库换源后必须让索引重扫（否则界面上还是旧包的大小/页数）"


def test_extlib_scope_does_not_touch_the_index(monkeypatch, tmp_path):
    touched = _stub_after_replace(monkeypatch)
    old = str(tmp_path / "a.zip")
    refsettle.after_replace(old, old)
    assert touched == [], "外部库作品不在 works 里，不该白白触发一次重扫"
