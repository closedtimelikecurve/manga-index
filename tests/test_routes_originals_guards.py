# -*- coding: utf-8 -*-
"""原作分区端点（列表 / 搜索 / 新建 / 手动加作品 / 移除）的 HTTP 语义。

来由：`routes/originals.py` 首次进变异测试，85 个变异体存活 36 个（58%）——改名那半边
此前有专门测试，**增删查这半边几乎没有判据**。这里的每一条都在防一种"看不出来"：

- `ok: False` 翻成 `True`：词条为空/未选作品也回成功，前端把空操作当完成；
- `cur = [... for x in (CFG.get("originals") or []) ...]` 的 `or` 写成 `and`：
  config 没有 originals 键时直接迭代 `None` → 500（新装/清过配置的库第一次加分区就崩）；
- 解析不到的作品 key 被塞成空串进 `skipped`：前端数出来的"未匹配"个数对、内容全丢；
- `requested > added` 写成 `<=`：明明有一半已在分区里，提示却说"全部添加成功"。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402
from routes import originals as ro  # noqa: E402
from _originals_helpers import lib_env  # noqa: E402,F401


def _client():
    return app.app.test_client()


def _quiet(monkeypatch):
    """把端点里的「重扫/落盘/封面」副作用全部接住。"""
    calls = {}

    def touch(name):
        def rec(*a, **k):
            calls.setdefault(name, []).append((a, k))
        return rec

    monkeypatch.setattr(app, "get_library", touch("get_library"))
    monkeypatch.setattr(app, "save_config", touch("save_config"))
    monkeypatch.setattr(app, "_reload_originals", touch("_reload_originals"))
    monkeypatch.setattr(app, "_region_cover_set", touch("_region_cover_set"))
    monkeypatch.setattr(app, "_region_cover_migrate", touch("_region_cover_migrate"))
    monkeypatch.setattr(app, "_apply_original_cover", lambda rec, name: None)
    return calls


# ---------------- /api/originals 列表 ----------------

def test_originals_list_ok(lib_env, monkeypatch):
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {})
    monkeypatch.setitem(app.CFG, "originals", [])

    body = _client().get("/api/originals").get_json()

    assert body["ok"] is True and body["originals"] == [], body


def test_originals_list_merges_config_only_zone(lib_env, monkeypatch):
    """只在词条库落名、库内还没有作品的分区也要出现（0 部）——用户建的空分区不能消失。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {})
    monkeypatch.setitem(app.CFG, "originals", ["新区"])

    body = _client().get("/api/originals").get_json()

    assert [z["name"] for z in body["originals"]] == ["新区"], body
    assert body["originals"][0]["works"] == 0, body


def test_originals_list_does_not_revive_alias(lib_env, monkeypatch):
    """已登记为别名的旧写法不能以「空分区」复活（别名不是规范名）。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {"旧写法": "规范名"})
    monkeypatch.setitem(app.CFG, "originals", ["旧写法"])

    body = _client().get("/api/originals").get_json()

    assert body["originals"] == [], body


def test_originals_list_puts_new_empty_zone_on_top(lib_env, monkeypatch):
    """新建的空分区排在有作品的分区之前（更新原则）。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [
        {"name": "老区", "works": 3, "first_added": 100,
         "cover_group": None, "cover_work": None, "cover_mtime": 0, "cover_pages": 0}])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {})
    monkeypatch.setitem(app.CFG, "originals", ["新区"])

    body = _client().get("/api/originals").get_json()

    assert [z["name"] for z in body["originals"]] == ["新区", "老区"], body


def test_originals_list_empty_zone_order_follows_config(lib_env, monkeypatch):
    """两个空分区之间按词条库里的位置倒序（越晚创建越靠前）。
    去重写成 `or` 会让同名取到**最后**一个位置，次序整个反过来。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {})
    monkeypatch.setitem(app.CFG, "originals", ["甲区", "乙区", "甲区"])

    body = _client().get("/api/originals").get_json()

    assert [z["name"] for z in body["originals"]] == ["乙区", "甲区"], body


# ---------------- /api/originals/search ----------------

def test_search_requires_term(lib_env, monkeypatch):
    _quiet(monkeypatch)

    r = _client().get("/api/originals/search")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "词条为空" in body["message"], body


def test_search_reports_similar_zone(lib_env, monkeypatch):
    """宽松串相同的既有分区要提示「将并入」，别让用户以为会新建。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_search", lambda t: [{"key": "g/w"}])
    monkeypatch.setattr(meta_store, "originals_all",
                        lambda: [{"name": "FateGrand Order", "works": 4}])
    monkeypatch.setattr(app, "_loose_term", lambda s: s.replace(" ", "").lower())

    body = _client().get("/api/originals/search?term=Fate Grand Order").get_json()

    assert body["ok"] is True and body["works"] == [{"key": "g/w"}], body
    assert body["similar"] == [{"name": "FateGrand Order", "works": 4}], body


# ---------------- /api/originals/add ----------------

def test_add_requires_term(lib_env, monkeypatch):
    _quiet(monkeypatch)

    r = _client().post("/api/originals/add", json={"term": " "})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "分区名不能为空" in body["message"], body


def test_add_creates_zone_without_normalizing_name(lib_env, monkeypatch):
    """用户输入什么就建什么：不做宽松归一，也不撞库自动并区。"""
    calls = _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setattr(meta_store, "originals_search", lambda t: [])
    monkeypatch.setattr(meta_store, "originals_add", lambda canon, keys: 0)
    monkeypatch.setitem(app.CFG, "originals", [])

    body = _client().post("/api/originals/add", json={"term": "  某 原作  "}).get_json()

    assert body["ok"] is True and body["canon"] == "某 原作", body
    assert body["existed"] is False, body
    assert app.CFG["originals"] == ["某 原作"], app.CFG["originals"]
    assert calls.get("save_config") and calls.get("_reload_originals"), calls


def test_add_existed_when_zone_already_there(lib_env, monkeypatch):
    """同名（字面）已有分区 → existed=True（前端据此提示"将并入"）。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [{"name": "某原作", "works": 2}])
    monkeypatch.setattr(meta_store, "originals_search", lambda t: [{"key": "g/w"}])
    monkeypatch.setattr(meta_store, "originals_add", lambda canon, keys: 1)
    monkeypatch.setitem(app.CFG, "originals", [])

    body = _client().post("/api/originals/add", json={"term": "某原作"}).get_json()

    assert body["existed"] is True and body["added"] == 1, body


def test_add_empty_zone_skips_search_and_tagging(lib_env, monkeypatch):
    """空分区：只落词条库，不搜作品、不写标签。"""
    calls = _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "originals_all", lambda: [])
    monkeypatch.setitem(app.CFG, "originals", [])
    called = []
    monkeypatch.setattr(meta_store, "originals_search", lambda t: called.append(t) or [])
    monkeypatch.setattr(meta_store, "originals_add", lambda c, k: called.append("add") or 0)

    body = _client().post("/api/originals/add",
                          json={"term": "空区", "empty": True}).get_json()

    assert body["ok"] is True and body["empty"] is True, body
    assert body["hits"] == 0 and body["added"] == 0, body
    assert called == [], called
    assert app.CFG["originals"] == ["空区"], app.CFG["originals"]


# ---------------- /api/originals/add-works ----------------

def test_add_works_requires_zone(lib_env, monkeypatch):
    _quiet(monkeypatch)

    r = _client().post("/api/originals/add-works", json={"keys": ["g/w"]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "分区名不能为空" in body["message"], body


def test_add_works_requires_keys(lib_env, monkeypatch):
    _quiet(monkeypatch)

    r = _client().post("/api/originals/add-works", json={"zone": "某区", "keys": ["  "]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "未选择作品" in body["message"], body


def test_add_works_reports_unmatched_as_404(lib_env, monkeypatch):
    """一个都解析不到 → 404 并说明未匹配数（回 200 会让前端以为加进去了）。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "resolve_work_key", lambda g, w: None)
    monkeypatch.setitem(app.CFG, "originals", ["某区"])

    r = _client().post("/api/originals/add-works",
                       json={"zone": "某区", "keys": ["甲/乙", "丙/丁"]})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert body["skipped"] == 2, body
    assert "未匹配" in body["message"], body


def test_add_works_keeps_original_key_for_skipped(lib_env, monkeypatch):
    """解析不到的 key 要原样记进 skipped（写成空串的话前端只数得出个数、内容全丢）。"""
    _quiet(monkeypatch)
    seen = {}

    def resolve(g, w):
        return {"甲/乙": "社团A/作品甲乙"}.get(g + "/" + w)

    monkeypatch.setattr(meta_store, "resolve_work_key", resolve)
    def fake_add(z, keys):
        seen["keys"] = keys
        return 1

    monkeypatch.setattr(meta_store, "originals_add", fake_add)
    monkeypatch.setitem(app.CFG, "originals", ["某区"])

    body = _client().post("/api/originals/add-works",
                          json={"zone": "某区", "keys": ["甲/乙", "丙/丁"]}).get_json()

    assert body["ok"] is True and seen["keys"] == ["社团A/作品甲乙"], (body, seen)


def test_add_works_registers_zone_and_rescans(lib_env, monkeypatch):
    """新分区顺带落词条库，并且**同步** force 重扫（否者前端立刻刷新看不到新卡片）。"""
    calls = _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "resolve_work_key", lambda g, w: "社团A/作品")
    monkeypatch.setattr(meta_store, "originals_add", lambda z, keys: 1)
    monkeypatch.setitem(app.CFG, "originals", [])

    body = _client().post("/api/originals/add-works",
                          json={"zone": "某区", "keys": ["甲/乙"]}).get_json()

    assert body["ok"] is True and app.CFG["originals"] == ["某区"], body
    scans = calls.get("get_library") or []
    assert scans and scans[0][1].get("force") is True, scans


def test_add_works_works_without_originals_key_in_config(lib_env, monkeypatch):
    """config 里根本没有 originals 键（新装/清过）时不能崩。"""
    _quiet(monkeypatch)
    monkeypatch.setattr(meta_store, "resolve_work_key", lambda g, w: "社团A/作品")
    monkeypatch.setattr(meta_store, "originals_add", lambda z, keys: 1)
    monkeypatch.delitem(app.CFG, "originals", raising=False)

    body = _client().post("/api/originals/add-works",
                          json={"zone": "某区", "keys": ["甲/乙"]}).get_json()

    assert body["ok"] is True and app.CFG["originals"] == ["某区"], body


@pytest.mark.parametrize("added,requested,skipped,want", [
    (2, 2, 0, ["已添加 2 部"]),
    (1, 3, 0, ["2 部已在本区"]),
    (1, 2, 1, ["1 部已在本区", "1 部未匹配"]),
])
def test_add_works_message_counts(added, requested, skipped, want):
    """文案要分别说清"已在本区"和"未匹配"——`requested > added` 写反就永远不提示。"""
    msg = ro._zone_added_message(added, requested, skipped)

    for part in want:
        assert part in msg, msg


# ---------------- /api/originals/remove ----------------

def test_remove_requires_term(lib_env, monkeypatch):
    _quiet(monkeypatch)

    r = _client().post("/api/originals/remove", json={"term": ""})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "词条为空" in body["message"], body


def test_remove_clears_all_variants_and_cover(lib_env, monkeypatch):
    """按宽松归一清掉所有变体名 + 清掉封面覆盖 + 词条库删词条。"""
    calls = _quiet(monkeypatch)
    removed = []
    configs = []
    monkeypatch.setattr(app, "_loose_term", lambda s: s.replace(" ", "").lower())
    monkeypatch.setattr(meta_store, "originals_all", lambda: [
        {"name": "Fate Grand Order", "works": 2}, {"name": "别的区", "works": 1}])
    monkeypatch.setattr(meta_store, "originals_remove",
                        lambda n: removed.append(n) or 2)
    monkeypatch.setattr(app, "_originals_config_set",
                        lambda drop=(), add=(): configs.append(set(drop)))

    body = _client().post("/api/originals/remove",
                          json={"term": "FateGrandOrder"}).get_json()

    assert body["ok"] is True and body["removed"] == 4, body
    assert set(removed) == {"FateGrandOrder", "Fate Grand Order"}, removed
    assert configs == [{"FateGrandOrder", "Fate Grand Order"}], configs
    covers = [c[0][1] for c in calls.get("_region_cover_set") or []]
    assert set(covers) == {"FateGrandOrder", "Fate Grand Order"}, covers


# ---------------- 无 body：一律回 JSON ----------------

@pytest.mark.parametrize("path,message", [
    ("/api/originals/add", "分区名不能为空"),
    ("/api/originals/add-works", "分区名不能为空"),
    ("/api/originals/remove", "词条为空"),
    ("/api/originals/rename", "缺少原分区名"),
])
def test_post_without_body_returns_json(lib_env, monkeypatch, path, message):
    """去掉 `get_json(silent=True)` 的 silent：无 body 的 POST 抛 415 的 HTML 页，
    前端 `r.json()` 当场解析失败。"""
    _quiet(monkeypatch)

    r = _client().post(path)

    body = r.get_json()
    assert body is not None and body["ok"] is False, (path, r.status_code, r.data[:80])
    assert message in body["message"], body


# ---------------- ROUTES ----------------

def test_routes_are_read_only(lib_env):
    """分区端点全部只读锁语义（写库由 services 的锁管）。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in ro.ROUTES}

    assert flags == {
        ("get", "/api/originals"): False,
        ("get", "/api/originals/search"): False,
        ("post", "/api/originals/add"): False,
        ("post", "/api/originals/add-works"): False,
        ("post", "/api/originals/remove"): False,
        ("post", "/api/originals/rename"): False,
    }, flags
