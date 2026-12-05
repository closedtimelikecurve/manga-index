# -*- coding: utf-8 -*-
"""别名端点（笔名 / 社团 / 原作别名）的 HTTP 语义。

来由：`routes/authors.py` 首次进变异测试，40 个变异体存活 22 个（45%）。
`meta_store` 层的别名 CRUD 有测试，**路由层的参数闸门与回执没有**——别名登记是
"一次错、长期错"的操作：错了不是刷新一下，而是重扫后整批作品挂到错误的名字下。

存活点集中在四处：
1. `if not alias or not canonical` 写 `and`：只填一个也能提交，空别名进库；
2. 三处"别名与正名相同"的 `ok: False` 翻 `True`：界面显示已登记，实际什么也没写；
3. `in_db = False` 的初值翻 `True`：删一个不存在的别名回"已删除"；
4. `k != alias` 写 `==`：清理 config 遗留时**把要留的全删了、把要删的留下**。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402
from routes import authors as ra  # noqa: E402


def _client():
    return app.app.test_client()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "author_aliases", {})
    monkeypatch.setitem(app.CFG, "circle_aliases", {})
    monkeypatch.setitem(app.CFG, "original_aliases", {})
    st = {"scans": [], "saved": [], "reloads": [], "aliases": [], "deleted": []}

    monkeypatch.setattr(app, "get_library", lambda force=False: st["scans"].append(force))
    monkeypatch.setattr(app, "save_config", lambda cfg: st["saved"].append(True))
    monkeypatch.setattr(app, "_reload_originals", lambda: st["reloads"].append(True))
    monkeypatch.setattr(app, "_author_aliases", lambda: {"甲": "甲正"})
    monkeypatch.setattr(app, "_circle_aliases", lambda: {"旧社": "新社"})
    monkeypatch.setattr(app, "_original_aliases", lambda: {"旧分区": "新分区"})
    monkeypatch.setattr(app, "_canon_circle", lambda s: s.strip())
    monkeypatch.setattr(app, "_canon_author", lambda s: s.strip())
    monkeypatch.setattr(app, "_canon_circle_name", lambda s: "CIRCLE:" + s.strip())
    monkeypatch.setattr(app, "_canon_original", lambda s: s.strip())
    monkeypatch.setattr(app, "_canon_original_name", lambda s: s.strip())
    monkeypatch.setattr(meta_store, "upsert_alias",
                        lambda a, c, k: st["aliases"].append((a, c, k)))
    monkeypatch.setattr(meta_store, "delete_alias",
                        lambda a, k: st["deleted"].append((a, k)) or False)
    monkeypatch.setattr(meta_store, "originals_merge", lambda c, names: 0)
    return st


# ---------------- GET /api/author-aliases ----------------

def test_aliases_get_default_kind_is_author(env):
    body = _client().get("/api/author-aliases").get_json()

    assert body["ok"] is True and body["kind"] == "author", body
    assert body["aliases"] == {"甲": "甲正"}, body
    assert body["canonicals"] == {"甲正": ["甲"]}, body


@pytest.mark.parametrize("kind,want", [("circle", {"旧社": "新社"}),
                                       ("original", {"旧分区": "新分区"})])
def test_aliases_get_selects_table_by_kind(env, kind, want):
    body = _client().get("/api/author-aliases?kind=" + kind).get_json()

    assert body["kind"] == kind and body["aliases"] == want, body


def test_aliases_get_unknown_kind_falls_back_to_author(env):
    """kind 只认三个值；瞎传按 author 处理，不能回空表或 500。"""
    body = _client().get("/api/author-aliases?kind=瞎写").get_json()

    assert body["kind"] == "author" and body["aliases"] == {"甲": "甲正"}, body


# ---------------- POST /api/author-aliases ----------------

@pytest.mark.parametrize("payload", [
    {"alias": "别名"},                       # 缺正名
    {"canonical": "正名"},                   # 缺别名
    {"alias": "  ", "canonical": "正名"},     # 空白
])
def test_alias_post_requires_both_sides(env, payload):
    """两个字段是**与**关系：只填一个也必须 400（写成 `and` 后只填一个就能入库）。"""
    r = _client().post("/api/author-aliases", json=payload)

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "都必须非空" in body["message"], body


def test_alias_post_rejects_same_name(env):
    r = _client().post("/api/author-aliases", json={"alias": "甲", "canonical": "甲"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "相同" in body["message"], body


def test_alias_post_rejects_same_name_after_canon(env):
    """清洗后相同也算相同（否则库里多一条 A→A 的死别名）。"""
    r = _client().post("/api/author-aliases",
                       json={"alias": " 甲 ", "canonical": "甲"})

    assert r.status_code == 400 and r.get_json()["ok"] is False, r.get_json()


def test_alias_post_original_same_name_is_400(env, monkeypatch):
    monkeypatch.setattr(app, "_canon_original", lambda s: s.strip())

    r = _client().post("/api/author-aliases",
                       json={"alias": "分区", "canonical": "分区", "kind": "original"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_alias_post_folds_canonical_through_chain(env, monkeypatch):
    """原作别名先折叠到词条库规范名再判重：否则「A B」与「AB」会分裂成两个分区。"""
    monkeypatch.setattr(app, "_canon_original_name", lambda s: "规范名")

    body = _client().post("/api/author-aliases",
                          json={"alias": "写法乙", "canonical": "写法甲",
                                "kind": "original"}).get_json()

    assert body["ok"] is True, body
    assert env["aliases"] == [("写法乙", "规范名", "original")], env["aliases"]


def test_alias_post_circle_uses_circle_chain(env):
    """社团走 `_canon_circle_name`（沿别名链取终点）；走成笔名那条会制造环。"""
    body = _client().post("/api/author-aliases",
                          json={"alias": "旧社", "canonical": "新社",
                                "kind": "circle"}).get_json()

    assert body["ok"] is True, body
    assert env["aliases"] == [("旧社", "CIRCLE:新社", "circle")], env["aliases"]


def test_alias_post_author_message_and_rescan(env):
    body = _client().post("/api/author-aliases",
                          json={"alias": "别名甲", "canonical": "正名"}).get_json()

    assert body["ok"] is True and "笔名别名" in body["message"], body
    assert env["scans"] == [True], "登记别名后没有强制重扫"


def test_alias_post_original_merges_zone(env, monkeypatch):
    monkeypatch.setattr(meta_store, "originals_merge", lambda c, n: 3)

    body = _client().post("/api/author-aliases",
                          json={"alias": "旧分区", "canonical": "新分区",
                                "kind": "original"}).get_json()

    assert body["ok"] is True and "同人别名" in body["message"], body
    assert "3 部作品已并入" in body["message"], body
    assert env["reloads"] == [True], "原作别名登记后没重载词条库"


def test_alias_post_original_collapse_collides_with_alias(env, monkeypatch):
    """折叠**之后**才撞上别名也要拒：用户填的写法与规范名其实是同一个分区。"""
    monkeypatch.setattr(app, "_canon_original_name", lambda s: "规范名")

    r = _client().post("/api/author-aliases",
                       json={"alias": "规范名", "canonical": "写法甲",
                             "kind": "original"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "相同" in body["message"], body


def test_alias_kind_tolerates_non_dict_body(env):
    """`_alias_kind` 直接收到非 dict 时按"没有 body"处理（`body and isinstance(...)`
    写成 `or` 会拿 list 去 `.get`）。"""
    with app.app.test_request_context("/api/author-aliases?kind=circle"):
        assert ra._alias_kind(["不是字典"]) == "circle"


def test_alias_post_write_failure_is_500(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("库锁住")

    monkeypatch.setattr(meta_store, "upsert_alias", boom)

    r = _client().post("/api/author-aliases",
                       json={"alias": "别名甲", "canonical": "正名"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "写入失败" in body["message"], body
    assert env["scans"] == [], "写库失败还去重扫了"


def test_alias_post_ignores_non_object_body(env):
    """body 是数组时不能按 dict 用（`body and isinstance(...)` 写成 `or` 会崩在 .get）。"""
    r = _client().post("/api/author-aliases", json=["不是字典"])

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_alias_post_without_body_returns_json(env):
    r = _client().post("/api/author-aliases")

    body = r.get_json()
    assert body is not None and body["ok"] is False, (r.status_code, r.data[:80])


# ---------------- POST /api/author-aliases/delete ----------------

def test_alias_delete_unknown_is_404(env):
    """库和 config 里都没有 → 404。`in_db` 初值若为 True，会回"已删除"骗人。"""
    r = _client().post("/api/author-aliases/delete", json={"alias": "没有"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "不存在" in body["message"], body


def test_alias_delete_by_db(env, monkeypatch):
    """只有 DB 里有（config 无）时也要删成功——`not in_db and not in_cfg` 里
    任何一个 `not` 被去掉都会把它判成"不存在"。"""
    monkeypatch.setattr(meta_store, "delete_alias", lambda a, k: True)

    body = _client().post("/api/author-aliases/delete",
                          json={"alias": "别名甲"}).get_json()

    assert body["ok"] is True, body
    assert env["scans"] == [True], "删除别名后没有强制重扫"


def test_alias_delete_clears_config_leftover(env, monkeypatch):
    """config 迁移遗留要一并清掉，且**只清目标那条**（`k != alias` 写反就全删了）。"""
    monkeypatch.setitem(app.CFG, "author_aliases", {"别名甲": "正名", "别的": "别的正名"})

    body = _client().post("/api/author-aliases/delete",
                          json={"alias": "别名甲"}).get_json()

    assert body["ok"] is True, body
    assert app.CFG["author_aliases"] == {"别的": "别的正名"}, app.CFG["author_aliases"]
    assert env["saved"] == [True], env["saved"]


def test_alias_delete_original_reloads(env, monkeypatch):
    monkeypatch.setattr(meta_store, "delete_alias", lambda a, k: True)
    monkeypatch.setitem(app.CFG, "original_aliases", {"旧分区": "新分区"})

    body = _client().post("/api/author-aliases/delete",
                          json={"alias": "旧分区", "kind": "original"}).get_json()

    assert body["ok"] is True, body
    assert env["reloads"] == [True], "删原作别名后没重载词条库"
    assert app.CFG["original_aliases"] == {}, app.CFG["original_aliases"]


def test_alias_delete_circle_does_not_touch_author_table(env, monkeypatch):
    """删社团别名不能动笔名那张表（cfg_key 选错会清错地方）。"""
    monkeypatch.setattr(meta_store, "delete_alias", lambda a, k: True)
    monkeypatch.setitem(app.CFG, "author_aliases", {"甲": "甲正"})
    monkeypatch.setitem(app.CFG, "circle_aliases", {"旧社": "新社"})

    _client().post("/api/author-aliases/delete",
                   json={"alias": "旧社", "kind": "circle"})

    assert app.CFG["author_aliases"] == {"甲": "甲正"}, app.CFG["author_aliases"]
    assert app.CFG["circle_aliases"] == {}, app.CFG["circle_aliases"]


def test_alias_delete_failure_is_500(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("库锁住")

    monkeypatch.setattr(meta_store, "delete_alias", boom)

    r = _client().post("/api/author-aliases/delete", json={"alias": "别名甲"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "删除失败" in body["message"], body


def test_alias_delete_without_body_returns_json(env):
    r = _client().post("/api/author-aliases/delete")

    body = r.get_json()
    assert body is not None and body["ok"] is False, (r.status_code, r.data[:80])


# ---------------- ROUTES ----------------

def test_routes_are_read_only(env):
    """别名端点不持扫描锁（写库由 meta_store 的锁管，重扫在函数内显式触发）。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in ra.ROUTES}

    assert flags == {
        ("get", "/api/author-aliases"): False,
        ("post", "/api/author-aliases"): False,
        ("post", "/api/author-aliases/delete"): False,
    }, flags
