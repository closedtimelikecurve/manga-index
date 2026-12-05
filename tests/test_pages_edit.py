# -*- coding: utf-8 -*-
"""平铺选页的批量删页（3.9.31）。

用户 2026-11-16 的需求：「将删除首页功能改为可以指定删除任意页」。原来只能删封面这一页，
现在要能勾任意几页一起删——且**不备份**（用户明确要求直接物理删除，所以更要守住边界：
不能删空整部、不能删到别人的文件、不能把包写坏）。
"""
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import pages as rp  # noqa: E402
from services import page_edit  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"
_DATE = (2020, 1, 1, 0, 0, 0)


def _zip(path, pages=5):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_DATE), JPG + bytes([i]))
    return path


def _names(path):
    with zipfile.ZipFile(str(path)) as z:
        return z.namelist()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    path = _zip(root / "社团A" / "作品一.zip", 5)
    work = {"group": "社团A", "name": "作品一", "path": str(path), "personal": False,
            "tags": [], "page_files": [{"z": str(path), "n": "%03d.jpg" % i} for i in range(1, 6)]}
    monkeypatch.setattr(app, "find_work", lambda g, w: work if (g, w) == ("社团A", "作品一") else None)
    monkeypatch.setattr(app, "_lib_touch", lambda: 1)      # 索引刷新与本用例无关
    yield {"root": root, "path": path, "work": work}
    app.state.known.clear()


def _client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


def test_rewrite_without_removes_several_pages(env):
    err, status = page_edit.rewrite_without(str(env["path"]), ["002.jpg", "004.jpg"])
    assert (err, status) == ("", 0), err
    assert _names(env["path"]) == ["001.jpg", "003.jpg", "005.jpg"]


def test_rewrite_without_is_idempotent_but_not_silent(env):
    """已经删掉的条目再删一次：不报错地跳过；**一条都没删**时要说清楚。"""
    assert page_edit.rewrite_without(str(env["path"]), ["002.jpg"]) == ("", 0)
    err, status = page_edit.rewrite_without(str(env["path"]), ["002.jpg"])
    assert status == 400 and "不存在" in err, err


def test_delete_pages_endpoint_removes_selected(env):
    d = _client().post("/api/delete-pages",
                       json={"group": "社团A", "work": "作品一", "pages": [0, 2, 2, 9, "x"]}).get_json()
    assert d["ok"] is True, d
    assert (d["removed"], d["left"]) == (2, 3), d          # 重复页号与越界值被忽略
    assert _names(env["path"]) == ["002.jpg", "004.jpg", "005.jpg"]


def test_delete_pages_refuses_to_empty_the_work(env):
    d = _client().post("/api/delete-pages",
                       json={"group": "社团A", "work": "作品一", "pages": [0, 1, 2, 3, 4]}).get_json()
    assert d["ok"] is False and "空包" in d["message"], d
    assert len(_names(env["path"])) == 5, "被拒时不能动文件"


def test_delete_pages_refuses_path_outside_root(env, monkeypatch):
    outside = _zip(env["root"].parent / "outside.zip", 3)
    bad = dict(env["work"], path=str(outside),
               page_files=[{"z": str(outside), "n": "%03d.jpg" % i} for i in (1, 2, 3)])
    monkeypatch.setattr(app, "find_work", lambda g, w: bad)
    d = _client().post("/api/delete-pages",
                       json={"group": "社团A", "work": "作品一", "pages": [0]}).get_json()
    assert d["ok"] is False and "根目录" in d["message"], d
    assert len(_names(outside)) == 3


def test_delete_pages_refuses_non_zip(env, monkeypatch):
    rar = env["root"] / "社团A" / "旧作.rar"
    rar.write_bytes(b"Rar!\x1a\x07\x00")
    bad = dict(env["work"], path=str(rar), page_files=[{"r": str(rar), "n": "001.jpg"}])
    monkeypatch.setattr(app, "find_work", lambda g, w: bad)
    d = _client().post("/api/delete-pages",
                       json={"group": "社团A", "work": "作品一", "pages": [0]}).get_json()
    assert d["ok"] is False and ".zip" in d["message"], d


def test_page_thumb_returns_404_for_video_page(env, monkeypatch):
    monkeypatch.setattr(app, "page_source", lambda w, n: ("file", "x.webm", "video/webm"))
    r = _client().get("/api/page-thumb?group=社团A&work=作品一&n=0")
    assert r.status_code == 404
