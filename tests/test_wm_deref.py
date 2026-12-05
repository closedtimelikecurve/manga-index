# -*- coding: utf-8 -*-
"""换源判据与「含水印」临时分区的守卫。

这两件事都容易"看起来做了、实际没生效"：
  * 换源若只按相似度挑第一个候选，会换回同一份带水印的包（实测 2 例体积精确一致）；
  * 临时分区若只写标签不做排序特判，用户切一次排序档它就沉底了。
"""
import os
import sys

import pytest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)
sys.path.insert(0, os.path.join(APP_DIR, "scripts"))

import deref_watermark as dw                                  # noqa: E402
from services import extlib_refetch as ref                    # noqa: E402
from services import watermark as wm                          # noqa: E402


# ---------------- 汉化判据 ----------------

def test_hanhua_accepts_translated_releases_only():
    assert dw.is_hanhua("(C102) [社团] 作品名 [中国翻訳]")
    assert dw.is_hanhua("【禁漫漢化組】[社团] 作品名")
    assert dw.is_hanhua("[白楊漢化組] 作品名")
    assert dw.is_hanhua("Work title [Chinese]")
    # 日文原版 / DL版不是汉化版：用户要的是"无水印的汉化"
    assert not dw.is_hanhua("[ぽぽちち] その着せ替え人形はHをする3 [DL版]")
    assert not dw.is_hanhua("[社团] 作品名")


# ---------------- 质量判据 ----------------

def _item(tmp_path, pages=28, size=10 * 1048576):
    p = tmp_path / "old.zip"
    p.write_bytes(b"\0" * 64)
    return {"path": str(p), "key": "g/w", "group": "g", "work": "w",
            "pages": pages, "size": size}


def test_check_rejects_fewer_pages(tmp_path, monkeypatch):
    """3.9.3 为人工换源取消了页数限制，但批量自动换源必须拦回来——少页就是丢内容。"""
    it = _item(tmp_path, pages=28)
    monkeypatch.setattr(ref, "_zip_stat", lambda p: (25, 1048576))
    monkeypatch.setattr(ref, "_dims", lambda p: (1200, 1695))
    monkeypatch.setattr(ref, "_verify", lambda *a: (True, "ok", False))
    monkeypatch.setattr(wm, "probe_zip", lambda p: ("", ""))
    ok, why = dw._check(it, "new.zip")
    assert ok is False and "少于原包" in why


def test_check_rejects_watermarked_source(tmp_path, monkeypatch):
    """换回一份仍带水印的包等于白换——这是本轮的核心判据。"""
    it = _item(tmp_path, pages=28)
    monkeypatch.setattr(ref, "_zip_stat", lambda p: (28, 12 * 1048576))
    monkeypatch.setattr(ref, "_dims", lambda p: (1200, 1695))
    monkeypatch.setattr(ref, "_verify", lambda *a: (True, "ok", False))
    monkeypatch.setattr(wm, "probe_zip", lambda p: ("banner", "分享@禁漫天堂"))
    ok, why = dw._check(it, "new.zip")
    assert ok is False and "水印" in why


def test_check_accepts_clean_hanhua(tmp_path, monkeypatch):
    it = _item(tmp_path, pages=28)
    monkeypatch.setattr(ref, "_zip_stat", lambda p: (28, 13 * 1048576))
    monkeypatch.setattr(ref, "_dims", lambda p: (2400, 3389))
    monkeypatch.setattr(ref, "_verify", lambda *a: (True, "2400×3389", False))
    monkeypatch.setattr(wm, "probe_zip", lambda p: ("", ""))
    ok, why = dw._check(it, "new.zip")
    assert ok is True and "2400" in why


def test_check_rejects_corrupt_package(tmp_path, monkeypatch):
    it = _item(tmp_path)
    monkeypatch.setattr(ref, "_zip_stat", lambda p: (0, 0))
    ok, why = dw._check(it, "new.zip")
    assert ok is False and "读不出页" in why


# ---------------- 临时分区置顶 ----------------

def _zone(name, works=1, first=100.0, pinned=False):
    return {"name": name, "works": works, "latest": first, "first_added": first,
            "cover_group": None, "cover_work": None, "cover_mtime": 0, "cover_pages": 0,
            "pinned": pinned}


def test_api_originals_pins_watermark_zone_first(monkeypatch):
    """「含水印」必须第一——哪怕它的作品数最少、创建时间最早。"""
    import routes.originals as ro
    import meta_store as meta
    import app as appmod
    rows = [_zone("東方的旧分区", works=80, first=9e9),      # 最新、最多
            _zone(wm.ZONE, works=24, first=1.0),            # 最少、最早
            _zone("另一个", works=3, first=5e9)]
    monkeypatch.setattr(meta, "originals_all", lambda: [dict(r) for r in rows])
    monkeypatch.setattr(meta, "original_aliases", lambda: {})
    monkeypatch.setattr(appmod, "_apply_original_cover", lambda o, n: None)
    monkeypatch.setattr(appmod, "CFG", {"originals": []})
    with appmod.app.test_request_context():
        d = ro.api_originals().get_json()
    names = [o["name"] for o in d["originals"]]
    assert names[0] == wm.ZONE, names
    assert d["originals"][0]["pinned"] is True
    assert not any(o["pinned"] for o in d["originals"][1:])


def test_zone_name_is_shared_by_backend_and_scripts():
    """前后端认的是同一个分区名——脚本写标签、路由做特判，名字漂了就全断。"""
    assert wm.ZONE == "含水印"
    assert dw.__dict__.get("ZONE") is None or dw.ZONE == wm.ZONE


# ---------------- APP 端源码守卫 ----------------

def _kt(name):
    p = os.path.join(APP_DIR, "android", "app", "src", "main", "java",
                     "com", "biblioteca", "reader", name + ".kt")
    return open(p, encoding="utf-8").read()


def test_app_parses_wm_in_every_work_payload():
    assert 'optBoolean("wm")' in _kt("ApiLibrary")      # 主库作品（社团/搜索/分区）
    assert 'optBoolean("wm")' in _kt("ApiSync")         # 续读 / 画师页
    assert 'optBoolean("wm")' in _kt("ApiExtLib")       # 外部库
    assert 'optBoolean("pinned")' in _kt("ApiSync")     # 同人分区置顶


def test_app_cards_render_the_badge():
    assert "ReadingBadges(name, w.name, w.wm)" in _kt("FeaturesCircle")
    assert "WmBadge(r.wm)" in _kt("ResumeScreen")
    assert "WmBadge(w.wm)" in _kt("ArtistScreen")
    assert "WmBadge(w.wm)" in _kt("ExtLibScreen")
    assert "ReadingBadges(h.group, h.work.name, h.work.wm)" in _kt("FeaturesWorks")


def test_app_pinned_zone_sorts_first():
    src = _kt("FeaturesHomeFeeds")
    assert "pinnedFirst(" in src
    assert "it.pinned" in src
