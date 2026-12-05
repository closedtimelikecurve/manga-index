# -*- coding: utf-8 -*-
"""meta 端点（检索 / 阅读状态 / 统计 / 画师与喜爱）的 HTTP 语义。

与 `test_routes_meta_guards.py` 同批拆出（单文件代码行超 400 的预算）。
这里的每一条"改错了也不会红"都会变成线上的一种表现：

- `/api/search2` 的 `limit` 夹取反了 → 一次请求返回全库（手机直接卡死）；
- 查询词的别名归一写成短路 → 按别名搜画师直接 500；
- 画师页的 `circle or gname` 写成 `and` → 未归类作品的社团聚合整个消失；
- 喜爱清单的封面 `cover_by.get(...) or {}` 写成 `and` → 封面全空。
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
from routes import meta as rm  # noqa: E402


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


# ---------------- /api/search2 ----------------

@pytest.mark.parametrize("given,expected", [("2000", 500), ("0", 1), ("坏", 200), ("", 200)])
def test_search2_clamps_limit(env, monkeypatch, given, expected):
    """`max(1, min(500, ...))` 反了 → 一次请求把全库拉回来（手机上直接卡死）。"""
    seen = {}

    def fake(q, n):
        seen["limit"] = n
        return []

    monkeypatch.setattr(meta_store, "search2", fake)

    body = _client().get("/api/search2?q=x&limit=" + given).get_json()

    assert body["ok"] is True, body
    assert seen["limit"] == expected, seen


def test_search2_normalizes_aliases(env, monkeypatch):
    """按别名搜画师也要命中正名：查询词必须逐个过一遍别名归一。"""
    seen = {}
    monkeypatch.setattr(app, "_canon_author", lambda t: "hiten" if t == "飞天御姐流" else None)

    def fake(q, n):
        seen["q"] = q
        return []

    monkeypatch.setattr(meta_store, "search2", fake)

    body = _client().get("/api/search2?q=" + quote("飞天御姐流 hiten")).get_json()

    assert body["q"] == "hiten hiten", body
    assert seen["q"] == "hiten hiten", seen


def test_search2_failure_is_500(env, monkeypatch):
    def boom(q, n):
        raise RuntimeError("FTS 表损坏")

    monkeypatch.setattr(meta_store, "search2", boom)

    r = _client().get("/api/search2?q=x")

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "检索失败" in body["message"], body


# ---------------- 阅读状态 ----------------

def test_reading_state_get_requires_key(env):
    r = _client().get("/api/reading/state")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_reading_state_get_ok(env, monkeypatch):
    monkeypatch.setattr(meta_store, "reading_get",
                        lambda k: {"last_page": 3, "finished": False, "last_read_at": 9})

    body = _client().get("/api/reading/state?key=g/w").get_json()

    assert body["ok"] is True and body["last_page"] == 3, body


@pytest.mark.parametrize("given,expected", [(None, 0), (-4, 0), ("5", 5)])
def test_reading_state_post_clamps_page(env, monkeypatch, given, expected):
    seen = {}

    def fake(k, p, f):
        seen["p"] = p
        return {"last_page": p, "finished": False}

    monkeypatch.setattr(meta_store, "reading_set", fake)

    payload = {"key": "g/w"}
    if given is not None:
        payload["last_page"] = given

    body = _client().post("/api/reading/state", json=payload).get_json()

    assert body["ok"] is True, body
    assert seen["p"] == expected, seen


def test_reading_state_post_rejects_bad_page(env):
    r = _client().post("/api/reading/state", json={"key": "g/w", "last_page": "很后面"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "整数" in body["message"], body


def test_reading_state_post_finished_none_when_absent(env, monkeypatch):
    """没传 finished 时必须写 None（"别动这个字段"），不能强转成 False 把已读完的标回在读。"""
    seen = {}

    def fake(k, p, f):
        seen["f"] = f
        return {"last_page": p}

    monkeypatch.setattr(meta_store, "reading_set", fake)

    _client().post("/api/reading/state", json={"key": "g/w", "last_page": 1})

    assert seen["f"] is None, seen


def test_reading_state_post_write_failure_is_500(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("库锁住")

    monkeypatch.setattr(meta_store, "reading_set", boom)

    r = _client().post("/api/reading/state", json={"key": "g/w", "last_page": 1})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)


@pytest.mark.parametrize("given,expected", [("500", 100), ("0", 1), ("坏", 10), ("", 10)])
def test_reading_resume_clamps_limit(env, monkeypatch, given, expected):
    seen = {}

    def fake(n):
        seen["limit"] = n
        return []

    monkeypatch.setattr(meta_store, "reading_resume", fake)

    body = _client().get("/api/reading/resume?limit=" + given).get_json()

    assert body["ok"] is True, body
    assert seen["limit"] == expected, seen


def test_reading_mark_seen_without_body(env, monkeypatch):
    """不带 body 也要能记"整体最后访问时间"（网页入口就是这么调的）。"""
    seen = {}
    monkeypatch.setattr(meta_store, "mark_seen", lambda k: seen.setdefault("k", k) or 111)

    body = _client().post("/api/reading/mark-seen").get_json()

    assert body["ok"] is True and body["previous"] == 111, body
    assert seen["k"] is None, seen


def test_reading_mark_seen_with_key(env, monkeypatch):
    seen = {}
    monkeypatch.setattr(meta_store, "mark_seen", lambda k: seen.setdefault("k", k) or 0)

    _client().post("/api/reading/mark-seen", json={"key": "g/w"})

    assert seen["k"] == "g/w", seen


def test_stats_overview_passthrough(env, monkeypatch):
    monkeypatch.setattr(meta_store, "stats_overview", lambda: {"total": 12})

    body = _client().get("/api/stats/overview").get_json()

    assert body["ok"] is True and body["total"] == 12, body


@pytest.mark.parametrize("given,expected", [("坏", 0.0), ("", 0.0), ("123.5", 123.5)])
def test_reading_summary_since(env, monkeypatch, given, expected):
    seen = []
    monkeypatch.setattr(meta_store, "reading_all", lambda: [("g/w", 3, 1)])
    monkeypatch.setattr(meta_store, "works_keys_added_since",
                        lambda s: seen.append(s) or [])

    body = _client().get("/api/reading/summary?since=" + given).get_json()

    assert body["ok"] is True, body
    assert seen == [expected], seen


def test_reading_summary_maps_states(env, monkeypatch):
    """states 的 `f` 必须是**布尔**（APP 直接拿来渲染"读完"角标）。"""
    monkeypatch.setattr(meta_store, "reading_all", lambda: [("g/w", 4, 1), ("g/x", 0, 0)])
    monkeypatch.setattr(meta_store, "works_keys_added_since", lambda s: ["g/new"])

    body = _client().get("/api/reading/summary?since=1").get_json()

    assert body["states"] == {"g/w": {"p": 4, "f": True}, "g/x": {"p": 0, "f": False}}, body
    assert body["new_keys"] == ["g/new"], body


# ---------------- 画师 ----------------

def test_artists_marks_followed(env, monkeypatch):
    covered = []
    monkeypatch.setattr(meta_store, "follows_list", lambda: [{"author": "甲"}])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [{"name": "甲"}, {"name": "乙"}])
    monkeypatch.setattr(app, "_apply_artist_cover",
                        lambda rec, name: covered.append(name))

    body = _client().get("/api/artists").get_json()

    assert body["ok"] is True, body
    assert [a["followed"] for a in body["artists"]] == [True, False], body
    assert covered == ["甲", "乙"], covered


def test_artist_page_aggregates_circles(env, monkeypatch):
    """社团聚合：circle 为空（未归类）时回退目录名；排序按数量降序、同名升序。"""
    monkeypatch.setattr(app, "_canon_author", lambda n: n)
    monkeypatch.setattr(meta_store, "works_by_author", lambda c: [
        ("g1/w1", "g1", "w1", 10, "archive", 1, 1.0, "", 5),
        ("g2/w2", "g2", "w2", 20, "archive", 2, 2.0, "", 6),
        ("g3/w3", "g3", "w3", 30, "archive", 3, 3.0, "圈子A", 7)])
    monkeypatch.setattr(meta_store, "authors_of", lambda k: [])
    monkeypatch.setattr(meta_store, "originals_of", lambda k: [])
    monkeypatch.setattr(meta_store, "follows_list", lambda: [])
    monkeypatch.setattr(meta_store, "aliases_of", lambda c: [])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/artist/" + quote("甲")).get_json()

    assert body["ok"] is True and body["total"] == 3, body
    assert body["circles"] == [{"name": "g1", "count": 1}, {"name": "g2", "count": 1},
                               {"name": "圈子A", "count": 1}], body
    assert [w["key"] for w in body["works"]] == ["g1/w1", "g2/w2", "g3/w3"], body
    assert body["works"][0]["size"] == 5, body


def test_artist_page_touches_follow(env, monkeypatch):
    """已关注的画师访问档案页要盖 last_seen_at（新作品计数清零基准）。"""
    touched = []
    monkeypatch.setattr(app, "_canon_author", lambda n: n)
    monkeypatch.setattr(meta_store, "works_by_author", lambda c: [])
    monkeypatch.setattr(meta_store, "follows_list", lambda: [{"author": "甲"}])
    monkeypatch.setattr(meta_store, "follow_touch", lambda a, t: touched.append(a))
    monkeypatch.setattr(meta_store, "aliases_of", lambda c: ["别名"])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/artist/" + quote("甲")).get_json()

    assert body["is_following"] is True and touched == ["甲"], (body, touched)
    assert body["aliases"] == ["别名"], body


def test_artist_page_does_not_touch_when_not_following(env, monkeypatch):
    touched = []
    monkeypatch.setattr(app, "_canon_author", lambda n: n)
    monkeypatch.setattr(meta_store, "works_by_author", lambda c: [])
    monkeypatch.setattr(meta_store, "follows_list", lambda: [])
    monkeypatch.setattr(meta_store, "follow_touch", lambda a, t: touched.append(a))
    monkeypatch.setattr(meta_store, "aliases_of", lambda c: [])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/artist/" + quote("甲")).get_json()

    assert body["is_following"] is False and touched == [], (body, touched)


def test_favorites_list_artist_sorts_by_new_then_works(env, monkeypatch):
    """画师级喜爱清单排序：新作品多的在前，其次作品总数多的在前（follows 同源）。"""
    monkeypatch.setattr(meta_store, "follows_list", lambda: [
        {"author": "甲", "created_at": 1, "last_seen_at": 0},
        {"author": "乙", "created_at": 1, "last_seen_at": 0},
        {"author": "丙", "created_at": 1, "last_seen_at": 0}])
    monkeypatch.setattr(meta_store, "works_count_by_author",
                        lambda a, t: {"甲": (10, 0), "乙": (2, 5), "丙": (3, 5)}[a])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/favorites/list?kind=artist").get_json()

    assert body["ok"] is True, body
    assert [f["key"] for f in body["items"]] == ["丙", "乙", "甲"], body
    assert body["total"] == 3, body


def test_favorite_artist_requires_key(env, monkeypatch):
    monkeypatch.setattr(app, "_canon_author", lambda n: "")

    r = _client().post("/api/favorite", json={"kind": "artist", "key": " "})

    assert r.status_code == 400 and r.get_json()["ok"] is False, r.data


def test_favorite_artist_add_and_already_there(env, monkeypatch):
    monkeypatch.setattr(app, "_canon_author", lambda n: "甲")
    monkeypatch.setattr(meta_store, "follow_add", lambda a: True)
    first = _client().post("/api/favorite",
                           json={"kind": "artist", "key": "甲"}).get_json()
    assert first["ok"] is True and "已喜爱" in first["message"], first
    monkeypatch.setattr(meta_store, "follow_add", lambda a: False)
    second = _client().post("/api/favorite",
                            json={"kind": "artist", "key": "甲"}).get_json()
    assert second["ok"] is True and "已在喜爱" in second["message"], second


def test_favorite_artist_remove_missing_is_404(env, monkeypatch):
    monkeypatch.setattr(app, "_canon_author", lambda n: "甲")
    monkeypatch.setattr(meta_store, "follow_remove", lambda a: False)

    r = _client().post("/api/favorite", json={"kind": "artist", "key": "甲", "on": False})

    assert r.status_code == 404 and r.get_json()["ok"] is False, r.data


def test_favorite_artist_remove_ok(env, monkeypatch):
    monkeypatch.setattr(app, "_canon_author", lambda n: "甲")
    monkeypatch.setattr(meta_store, "follow_remove", lambda a: True)

    body = _client().post("/api/favorite",
                          json={"kind": "artist", "key": "甲", "on": False}).get_json()

    assert body["ok"] is True and "已取消喜爱" in body["message"], body


def test_favorite_unknown_kind_is_400(env):
    r = _client().post("/api/favorite", json={"kind": "nope", "key": "x"})
    assert r.status_code == 400, r.data


def test_favorites_keys_covers_all_kinds(env, monkeypatch):
    """卡片小爱心的点亮判定一次取齐四层级。"""
    monkeypatch.setattr(meta_store, "fav_all_keys",
                        lambda: {"work": ["g/w"], "circle": [], "artist": ["甲"],
                                 "original": ["O"]})
    body = _client().get("/api/favorites").get_json()
    assert body["ok"] is True and body["work"] == ["g/w"] and body["artist"] == ["甲"], body


def test_artist_cover_comes_from_matching_artist(env, monkeypatch):
    """画师封面取的是**这位**画师的派生封面；匹配写反会取到别人家的封面。"""
    monkeypatch.setattr(app, "_canon_author", lambda n: n)
    monkeypatch.setattr(meta_store, "works_by_author", lambda c: [])
    monkeypatch.setattr(meta_store, "follows_list", lambda: [])
    monkeypatch.setattr(meta_store, "aliases_of", lambda c: [])
    monkeypatch.setattr(meta_store, "artists_all", lambda: [
        {"name": "乙", "cover_group": "bg", "cover_work": "bw",
         "cover_mtime": 2.0, "cover_pages": 9},
        {"name": "甲", "cover_group": "ag", "cover_work": "aw",
         "cover_mtime": 1.0, "cover_pages": 3}])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/artist/" + quote("甲")).get_json()

    assert body["cover_group"] == "ag" and body["cover_work"] == "aw", body


def test_favorites_list_artist_uses_artist_cover(env, monkeypatch):
    """喜爱清单的封面来自 artists_all 的派生结果（`or {}` 写成 `and` 会让封面全空）。"""
    monkeypatch.setattr(meta_store, "follows_list", lambda: [
        {"author": "甲", "created_at": 1, "last_seen_at": 0}])
    monkeypatch.setattr(meta_store, "works_count_by_author", lambda a, t: (1, 0))
    monkeypatch.setattr(meta_store, "artists_all", lambda: [
        {"name": "甲", "cover_group": "g1", "cover_work": "w1",
         "cover_mtime": 2.0, "cover_pages": 5}])
    monkeypatch.setattr(app, "_apply_artist_cover", lambda rec, name: None)

    body = _client().get("/api/favorites/list?kind=artist").get_json()

    rec = body["items"][0]
    assert rec["cover_group"] == "g1" and rec["cover_work"] == "w1", rec


# ---------------- ROUTES ----------------

def test_routes_are_read_only(env):
    """元数据端点全部只读（写库由 services 的锁管），不持扫描锁。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rm.ROUTES}

    assert set(flags.values()) == {False}, flags
    assert len(flags) == 11, flags
