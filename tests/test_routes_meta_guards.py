# -*- coding: utf-8 -*-
"""meta 端点（作品元数据 / 评分 / 收藏集）的 HTTP 语义。

检索、阅读状态、画师与喜爱在 `test_routes_meta_reader_guards.py`
（同一个文件代码行超预算，按职责拆开）。

来由：`routes/meta.py` 首次进变异测试，112 个变异体只杀死 9 个（8%）——`services` 与
`meta_store` 层有测试，但**路由层的参数闸门与回执一个判据都没有**。这里的每一条
"改错了也不会红"都会变成线上的一种表现：

- 评分 `score` 的 `max(0, min(10, ...))` 反过来 → 打分越界落库或永远存 0；
- 收藏集 `action` 的默认值丢掉 → 前端只传 `name` 时直接「缺少 action」，新建收藏集全挂；
- 收藏集的 `delete`/`rename` 把「不存在」当成功 → 界面显示已删除，刷新又回来了；
- `/api/search2` 的 `limit` 夹取反了 → 一次请求返回全库；
- 画师页的 `circle or gname` 写成 `and` → 未归类作品的社团聚合整个消失。
"""
import os
import sys
from urllib.parse import quote

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _client():
    return app.app.test_client()


# ---------------- /api/meta/work ----------------

def test_meta_work_requires_key(env):
    r = _client().get("/api/meta/work")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少 key" in body["message"], body


def test_meta_work_unknown_is_404(env, monkeypatch):
    monkeypatch.setattr(meta_store, "work_meta", lambda k: None)
    monkeypatch.setattr(app, "_find_work_by_key", lambda k: None)

    r = _client().get("/api/meta/work?key=社团A/没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_meta_work_passes_through_meta_row(env, monkeypatch):
    monkeypatch.setattr(meta_store, "work_meta", lambda k: {"key": k, "rating": {"score": 7}})

    body = _client().get("/api/meta/work?key=社团A/作品").get_json()

    assert body["ok"] is True and body["rating"]["score"] == 7, body


def test_meta_work_falls_back_to_scan_result(env, monkeypatch):
    """元数据库还没同步（刚改名）时用扫描结果兜底：默认附加事实必须是"零值"，
    不能因为缺字段让前端拿到 None 去算总分。"""
    monkeypatch.setattr(meta_store, "work_meta", lambda k: None)
    monkeypatch.setattr(app, "_find_work_by_key", lambda k: {
        "name": "作品", "path": "/x.zip", "mtime": 1.0, "pages": 2, "kind": "archive",
        "circle": "社团A", "bare": "", "tags": [("tag", "乙")]})
    monkeypatch.setattr(app, "_work_authors", lambda w: ["甲"])

    body = _client().get("/api/meta/work?key=社团A/作品").get_json()

    assert body["ok"] is True and body["key"] == "社团A/作品", body
    assert body["rating"] == {"score": 0, "favorite": False}, body
    assert body["reading"] == {"last_page": 0, "finished": False, "last_read_at": 0}, body
    assert body["added_at"] == 0, body
    assert body["authors"] == ["甲"] and body["tags"] == [{"type": "tag", "name": "乙"}], body


# ---------------- /api/meta/rating ----------------

def test_rating_requires_key(env):
    r = _client().post("/api/meta/rating", json={"score": 5})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_rating_rejects_non_integer_score(env):
    r = _client().post("/api/meta/rating", json={"key": "a/b", "score": "很好"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "整数" in body["message"], body


@pytest.mark.parametrize("given,stored", [(99, 10), (-5, 0), ("8", 8)])
def test_rating_clamps_score(env, monkeypatch, given, stored):
    """`max(0, min(10, ...))` 两边任何一侧反了都会落一个越界分数。"""
    seen = {}

    def fake(k, s, f):
        seen["args"] = (k, s, f)
        return {"score": s or 0, "favorite": bool(f)}

    monkeypatch.setattr(meta_store, "set_rating", fake)

    body = _client().post("/api/meta/rating", json={"key": "a/b", "score": given}).get_json()

    assert body["ok"] is True, body
    assert seen["args"][1] == stored, seen


def test_rating_favorite_is_coerced_to_bool(env, monkeypatch):
    seen = {}

    def fake(k, s, f):
        seen["f"] = f
        return {"score": 0, "favorite": True}

    monkeypatch.setattr(meta_store, "set_rating", fake)

    _client().post("/api/meta/rating", json={"key": "a/b", "favorite": "yes"})

    assert seen["f"] is True, seen


def test_rating_write_failure_is_500(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("库锁住")

    monkeypatch.setattr(meta_store, "set_rating", boom)

    r = _client().post("/api/meta/rating", json={"key": "a/b", "score": 3})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "写入失败" in body["message"], body


# ---------------- 收藏集 ----------------

def test_favorite_snapshot_failure_is_500(env, monkeypatch):
    """快照失败必须**当场中止**（那是用户唯一的撤销点），不能继续写库。"""
    def boom(*a, **k):
        raise RuntimeError("备份盘满")

    monkeypatch.setattr(meta_store, "snapshot", boom)
    called = []
    monkeypatch.setattr(meta_store, "fav_set", lambda k, key, on: called.append(key) or (True, ""))

    r = _client().post("/api/favorite", json={"kind": "work", "key": "g/w"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert called == [], "快照没成功却把喜爱写了"

