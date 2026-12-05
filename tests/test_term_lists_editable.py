# -*- coding: utf-8 -*-
"""三份词条名单是**用户数据**，不是"内置不可删的规则"（3.9.30）。

来由（用户 2026-11-15）：「之前一直将好多词条做成内置不可删类型，这个要改成可修改的，
并且要词条块化」。在此之前：
  * `GROUP_KEYWORDS`（汉化组）+ `_TERM_BLACKLIST_BUILTIN`（黑名单）+ 豁免，三份都是
    硬编码常量，界面只把内置项渲染成一段只读文字；
  * 而且 `term_blacklist` / `term_whitelist` 根本不在 `_apply_lists` 白名单里 →
    config.json 写了也读不回来，"保存成功、重启全丢"。

现在：首次启动把出厂种子写进 config（**只在字段缺席时**），之后 config 是唯一真相，
删光也不回填；保存接口只改**客户端传了的**字段（旧版 APP 只传 custom/exempt，
不能因此把汉化组关键词整表清空）。
"""
import app
import pytest

from services import term_index

_LIST_KEYS = ("term_blacklist", "term_whitelist", "group_keywords")


@pytest.fixture()
def cfg_terms(monkeypatch):
    """把三份名单回滚成"未播种"（None），用例结束后还原并重新推给解析层。"""
    saved = {k: app.CFG.get(k) for k in _LIST_KEYS}
    for k in _LIST_KEYS:
        monkeypatch.setitem(app.CFG, k, None)
    yield
    for k, v in saved.items():
        app.CFG[k] = v
    app._apply_term_lists()


# ---------------- 名单读取：缺席用种子，空列表就是"用户删光了" ----------------

def test_absent_key_falls_back_to_seed(cfg_terms):
    assert term_index._term_blacklist() == app._TERM_BLACKLIST_BUILTIN
    assert term_index._term_whitelist() == app._TERM_BLACKLIST_EXEMPT


def test_empty_list_means_user_deleted_everything(cfg_terms, monkeypatch):
    """把 `or []` 写成兜底种子，用户就永远删不掉任何一条。"""
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "term_whitelist", [])
    assert term_index._term_blacklist() == []
    assert term_index._term_whitelist() == []


# ---------------- 播种：只在缺席时写一次 ----------------

def test_seed_only_when_key_absent(cfg_terms):
    assert app._seed_term_lists() is True
    assert app.CFG["term_blacklist"] == app._TERM_BLACKLIST_BUILTIN
    assert app.CFG["term_whitelist"] == app._TERM_BLACKLIST_EXEMPT
    assert app.CFG["group_keywords"], "关键词表也要播种，否则解析层没有汉化组可用"
    assert app._seed_term_lists() is False, "已经写过就不该再落盘一次"


def test_seed_never_overrides_user_emptied_lists(cfg_terms, monkeypatch):
    """用户删光后 config 里是 `[]`：这是合法状态，种子不能把它盖回去。"""
    for k in _LIST_KEYS:
        monkeypatch.setitem(app.CFG, k, [])
    assert app._seed_term_lists() is False
    for k in _LIST_KEYS:
        assert app.CFG[k] == []


# ---------------- 保存接口：只改传了的字段，且立刻生效 ----------------

def test_api_post_only_touches_given_fields(cfg_terms, monkeypatch):
    """旧版 APP 只传 custom/exempt —— 没传 group 时不能把关键词表清空。"""
    monkeypatch.setitem(app.CFG, "group_keywords", ["汉化"])
    app._apply_term_lists()
    r = app.app.test_client().post("/api/blacklist", json={"custom": ["某词"]})
    body = r.get_json()
    assert body["ok"] is True, body
    assert app.CFG["term_blacklist"] == ["某词"]
    assert app.CFG["group_keywords"] == ["汉化"], "没传的字段被动过了"


def test_api_post_applies_immediately(cfg_terms, monkeypatch):
    """解析层拿的是模块级变量：不推一次就要重启才生效。"""
    monkeypatch.setitem(app.CFG, "group_keywords", ["汉化"])
    app._apply_term_lists()
    assert app._dp.is_group_term("個人サークル") is False

    app.app.test_client().post("/api/blacklist", json={"group": ["個人"]})

    assert app._dp.is_group_term("個人サークル") is True


def test_api_post_rejects_non_list(cfg_terms):
    r = app.app.test_client().post("/api/blacklist", json={"group": "不是数组"})
    assert r.status_code == 400 and r.get_json()["ok"] is False


def test_api_get_returns_three_editable_lists(cfg_terms, monkeypatch):
    """`builtin` 只为兼容旧 APP 保留空数组：内置项已并入 custom，不再单列。"""
    for k in _LIST_KEYS:
        monkeypatch.setitem(app.CFG, k, None)
    body = app.app.test_client().get("/api/blacklist").get_json()
    assert body["ok"] is True
    assert body["custom"] == app._TERM_BLACKLIST_BUILTIN
    assert body["exempt"] == app._TERM_BLACKLIST_EXEMPT
    assert body["group"], body
    assert body["builtin"] == []
