# -*- coding: utf-8 -*-
"""原作分区改名 / 别名决策的判据。

`api_originals_rename` 是"零文件操作"的端点——只搬 DB 标签和词条库，所以错了**不会**丢文件，
只会丢"分区本身"：旧分区复活、新分区空着、别名链断掉、封面凭空消失。这几种都在线上
表现为"我明明改过名"。

变异测试存活点集中在三处：
1. 别名三态位（`keep` / `auto` / `requested`）的短路写法；
2. 空分区改名（本质是删掉一个误建的分区）不该留别名；
3. 内置词条仍会产出旧写法时必须强制留别名（否则重扫当场复活）。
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


@pytest.fixture()
def ren_env(lib_env, monkeypatch):
    """改名端点的全套打桩：只记录"做了什么"，不碰真实库/文件。"""
    st = {"config": [], "aliases": [], "scans": [], "moves": 0, "existing": [],
          "loose": {}, "canon": {"set": False, "value": None}, "norm": {}, "covers": []}

    monkeypatch.setattr(meta_store, "snapshot", lambda *a, **k: None)
    monkeypatch.setattr(meta_store, "work_tags_rename",
                        lambda o, n: st["moves"])
    monkeypatch.setattr(meta_store, "original_aliases", lambda: {})
    monkeypatch.setattr(meta_store, "upsert_alias",
                        lambda a, c, t: st["aliases"].append((a, c, t)))
    monkeypatch.setattr(meta_store, "originals_all", lambda: list(st["existing"]))
    monkeypatch.setattr(app, "_originals_config_set",
                        lambda drop=(), add=(): st["config"].append((list(drop), list(add))))
    monkeypatch.setattr(app, "get_library",
                        lambda force=False: st["scans"].append(force))
    monkeypatch.setattr(app, "_region_cover_migrate",
                        lambda scope, o, n, **k: st["covers"].append((scope, o, n)))
    monkeypatch.setattr(app, "_loose_term", lambda s: st["loose"].get(s, s))
    monkeypatch.setattr(app, "_canon_original_name",
                        lambda s: st["canon"]["value"] if st["canon"]["set"] else s)
    monkeypatch.setattr(app.state, "norm_to_canon", st["norm"])
    return st


def test_rename_requires_from(ren_env):
    r = _client().post("/api/originals/rename", json={"to": "新名"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少原分区名" in body["message"], body


def test_rename_requires_to(ren_env):
    r = _client().post("/api/originals/rename", json={"from": "旧名"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "新分区名为空" in body["message"], body


def test_rename_same_name_is_noop(ren_env):
    """名字没变 → merged 必须是 False（否则前端会说"已并入"）。"""
    body = _client().post("/api/originals/rename",
                          json={"from": "原区", "to": "原区"}).get_json()

    assert body["ok"] is True and body["merged"] is False, body
    assert body["moved"] == 0 and "名称未变化" in body["message"], body
    assert ren_env["config"] == [] and ren_env["scans"] == [], ren_env


def test_rename_uses_raw_name_when_no_alias(ren_env):
    """目标名没有登记过别名时，必须原样用用户输入（别名链折叠返回空不能吃掉名字）。"""
    ren_env["canon"].update({"set": True, "value": None})
    ren_env["moves"] = 1

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "全新名"}).get_json()

    assert body["to"] == "全新名", body


def test_rename_real_move_updates_config_and_rescans(ren_env):
    ren_env["moves"] = 3

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区"}).get_json()

    assert body["ok"] is True and body["moved"] == 3 and body["merged"] is False, body
    assert ren_env["config"] == [(["旧区"], ["新区"])], ren_env["config"]
    assert ren_env["scans"] == [True], "改名后没有同步 force 重扫"
    assert ren_env["covers"] == [("original", "旧区", "新区")], ren_env


def test_rename_same_spelling_keeps_alias_but_not_auto(ren_env):
    """写法相同（FateGrandOrder → Fate Grand Order）默认留别名，但**不是**"自动打开"：
    文案要区分"已登记"与"已自动登记"，否则用户分不清是不是系统替他决定的。"""
    ren_env["loose"] = {"FateGrandOrder": "fate", "Fate Grand Order": "fate"}
    ren_env["moves"] = 2

    body = _client().post("/api/originals/rename",
                          json={"from": "FateGrandOrder", "to": "Fate Grand Order"}).get_json()

    assert body["keep_alias"] is True, body
    assert "已登记为别名" in body["message"], body
    assert "已自动登记" not in body["message"], body


def test_rename_spelling_differs_keeps_alias(ren_env):
    """写法不同（宽松串不同）：默认也要留别名——旧写法在文件名里仍会产出。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 1

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区"}).get_json()

    assert body["keep_alias"] is True, body
    assert ren_env["aliases"] == [("旧区", "新区", "original")], ren_env["aliases"]


def test_rename_explicit_false_still_keeps_alias_when_spelling_differs(ren_env):
    """用户显式说"别留别名"，但新旧写法只是同一串的变体 → 必须强制留，
    否则重扫按文件名写回旧名，旧分区当场复活。"""
    ren_env["loose"] = {"FateGrandOrder": "fate", "Fate Grand Order": "fate"}
    ren_env["moves"] = 2

    body = _client().post("/api/originals/rename",
                          json={"from": "FateGrandOrder", "to": "Fate Grand Order",
                                "keep_alias": False}).get_json()

    assert body["keep_alias"] is True, body
    assert "已自动登记" in body["message"], body


def test_rename_explicit_false_and_same_spelling_stays_false(ren_env):
    """显式 keep_alias=false 且宽松串完全不同 → 尊重用户，不留别名。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 1

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区", "keep_alias": False}).get_json()

    assert body["keep_alias"] is False, body
    assert ren_env["aliases"] == [], ren_env["aliases"]


def test_rename_empty_zone_drops_zone_without_alias(ren_env):
    """空分区改名 = 删掉一个误建的分区：没有文件写法要兜底，不该凭空多一条别名。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 0

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区"}).get_json()

    assert body["keep_alias"] is False, body
    assert "已移除空分区" in body["message"], body
    assert ren_env["aliases"] == [], ren_env["aliases"]
    assert ren_env["config"] == [(["旧区"], [])], ren_env["config"]


def test_rename_merges_into_existing_zone(ren_env):
    """目标分区已存在（字面同名）→ merged=True，文案说"已并入"。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 2
    ren_env["existing"] = [{"name": "新区", "works": 5}]

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区"}).get_json()

    assert body["merged"] is True and "已并入" in body["message"], body


def test_rename_keeps_alias_when_builtin_still_produces_old(ren_env):
    """旧名仍会由**内置词条**产出（不随词条库删除）→ 必须强制留别名，
    否则重扫把旧写法重新产出来，刚并走的旧分区复活。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 2
    ren_env["norm"].update({app._dp._norm("旧区"): "旧区"})

    body = _client().post("/api/originals/rename",
                          json={"from": "旧区", "to": "新区", "keep_alias": False}).get_json()

    assert body["keep_alias"] is True, body
    assert ren_env["aliases"] == [("旧区", "新区", "original")], ren_env["aliases"]


def test_rename_relinks_aliases_pointing_at_old(ren_env, monkeypatch):
    """old 若是别的别名的正名（A → old），必须改指向 new；否则 A 的写法重扫又回旧名。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 1
    monkeypatch.setattr(meta_store, "original_aliases",
                        lambda: {"别名甲": "旧区", "别名乙": "别处"})

    _client().post("/api/originals/rename", json={"from": "旧区", "to": "新区"})

    assert ("别名甲", "新区", "original") in ren_env["aliases"], ren_env["aliases"]
    assert ("别名乙", "新区", "original") not in ren_env["aliases"], ren_env["aliases"]


def test_rename_adds_new_zone_when_tags_moved(ren_env):
    """有作品搬过去时，新名必须进词条库（否则重扫产不出同名标签，新分区是空的）。"""
    ren_env["loose"] = {"旧区": "a", "新区": "b"}
    ren_env["moves"] = 4

    _client().post("/api/originals/rename",
                   json={"from": "旧区", "to": "新区", "keep_alias": False})

    assert ren_env["config"] == [(["旧区"], ["新区"])], ren_env["config"]


# ---------------- 宽松串比较（纯函数） ----------------

def test_spelling_differs_true_for_same_loose(monkeypatch):
    monkeypatch.setattr(app, "_loose_term", lambda s: "same")
    assert ro._originals_spelling_differs("A B", "ab") is True


def test_spelling_differs_false_for_different_loose(monkeypatch):
    monkeypatch.setattr(app, "_loose_term", lambda s: s)
    assert ro._originals_spelling_differs("甲", "乙") is False


def test_spelling_differs_false_when_old_is_blank(monkeypatch):
    """旧名宽松串为空（纯符号/空白）时不能判成"写法相同"——那会强制留一条空别名。"""
    monkeypatch.setattr(app, "_loose_term", lambda s: "")
    assert ro._originals_spelling_differs("...", "...") is False
