# -*- coding: utf-8 -*-
"""收件箱提案的「实时性」守卫。

两个现象出自 2026-11-15 的同一个现场：
  1. 疑似重复的对方**删掉之后**，列表还挂着「⚠ 疑似重复」，一键入库也一直跳过它；
  2. `[Lithiumの個人サークル (Lithium)] …` 的社团名识别不出来（解析成空、掉进待定词条）。

根因同源：`proposal` 是登记那一刻的快照，之后不再重算——`inbox_upsert` 见 mtime
没变就直接返回，于是"解析规则修好了"和"对方被删了"这两件事都不会反映到存量行上。
本文件钉住三条出口：
  * `_inbox_proposal_live` 按当前状态复核 dup（对方没了就置 None）；
  * `_proposal_stale` 认得出旧版规则算的提案；
  * `_inbox_sync` 会重算旧版提案并把结果**写回**（不重新哈希文件）。
"""
import json
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store as meta  # noqa: E402
from services import inbox  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"
_ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)


def _make_zip(path, tag=b"A"):
    with zipfile.ZipFile(str(path), "w") as z:
        for i in (1, 2):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_ZIP_DATE_TIME),
                       JPG + tag + bytes([i]))
    return path


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _put(name, tag=b"A", proposal=None):
    """落一个真实 zip 到（临时）收件箱并登记，返回登记行。"""
    p = os.path.join(app._inbox_dir(), name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _make_zip(p, tag)
    sha1 = app._sha1_file(p)
    if proposal is None:
        proposal = {"v": inbox._proposal_ver(), "kind": "archive", "circle": "社团甲",
                    "bare": "", "new_name": name, "action": "", "confidence": "high",
                    "dup": None}
    app.meta.inbox_upsert(os.path.abspath(p), name, os.path.getsize(p),
                          int(os.path.getmtime(p)), sha1,
                          json.dumps(proposal, ensure_ascii=False))
    return next(i for i in app.meta.inbox_list() if i["src"] == os.path.abspath(p))


# ---------------- 疑似重复：快照必须按当前状态复核 ----------------

def test_live_dup_cleared_after_other_side_deleted(lib_env):
    """对方删掉之后不能再挂着「疑似重复」。

    这就是用户报的那一幕：快照里写着"与「X」同内容"，X 早被删了，界面照旧提示，
    一键入库照旧跳过它——只有逐条确认（走实时 `_inbox_dup_blocked`）才过得去。
    """
    a = _put("甲.zip", tag=b"A",
             proposal={"v": inbox._proposal_ver(), "kind": "archive", "circle": "社团甲",
                       "bare": "", "new_name": "甲.zip", "action": "", "confidence": "high",
                       "dup": {"scope": "inbox", "name": "乙.zip"}})
    b = _put("乙.zip", tag=b"A")            # 同内容 → 同 sha1
    assert app._inbox_proposal_live(a)["dup"] is not None   # 乙还在，提示成立

    app.meta.inbox_delete(b["id"])

    assert app._inbox_proposal_live(a)["dup"] is None, "对方已删除，dup 必须失效"


def test_live_dup_kept_while_other_side_exists(lib_env):
    """反向：对方还在时必须保留提示，不能一律清空（那就再也发现不了重复了）。"""
    a = _put("甲.zip", tag=b"A",
             proposal={"v": inbox._proposal_ver(), "kind": "archive", "circle": "社团甲",
                       "bare": "", "new_name": "甲.zip", "action": "", "confidence": "high",
                       "dup": {"scope": "inbox", "name": "乙.zip"}})
    _put("乙.zip", tag=b"A")

    dup = app._inbox_proposal_live(a)["dup"]

    assert dup and dup["scope"] == "inbox" and dup["name"] == "乙.zip"


def test_live_proposal_without_dup_untouched(lib_env):
    """快照为空的不做任何查询（列表接口会被频繁调用，不能每次都全库找一遍）。"""
    a = _put("丙.zip", tag=b"C")

    assert app._inbox_proposal_live(a)["dup"] is None


# ---------------- 规则版本：旧提案要能被识别出来 ----------------

def test_proposal_stale_detects_old_and_broken(lib_env):
    assert inbox._proposal_stale({"proposal": json.dumps({"v": inbox._proposal_ver()})}) is False
    assert inbox._proposal_stale({"proposal": json.dumps({})}) is True        # v1 没有 v 字段
    assert inbox._proposal_stale({"proposal": "不是 json"}) is True
    assert inbox._proposal_stale({"proposal": ""}) is True


def test_sync_recomputes_stale_proposal_without_rehash(lib_env, monkeypatch):
    """名单变化后同步要重算提案并写回；文件没变就**不能**再哈希一次。

    `[Lithiumの個人サークル (Lithium)]` 含「個人」，默认被判汉化组 → circle=""。
    用户把它加进**豁免名单**之后，存量提案必须跟着变——提案不重算就永远是空的
    （3.9.30 之前只能改代码，用户明确不要那种做法）。
    """
    name = "[Lithiumの個人サークル (Lithium)] 田中くん [神箭刺蜂汉化].zip"
    it = _put(name, tag=b"L",
              proposal={"kind": "archive", "circle": "", "bare": "", "new_name": name,
                        "action": "", "confidence": "low", "dup": None})   # 无 v = 旧提案
    saved = list(app.CFG.get("term_whitelist") or [])
    app.CFG["term_whitelist"] = saved + ["Lithiumの個人サークル"]
    app._apply_term_lists()
    hashed = []
    monkeypatch.setattr(app, "_sha1_file", lambda p: hashed.append(p) or "不该被调用")
    try:
        inbox._inbox_sync()
        # 断言必须放在还原名单**之前**：版本号里含名单指纹，还原后算出来就是另一个值
        row = app.meta.inbox_get(it["id"])
        p = json.loads(row["proposal"])
        assert p["v"] == inbox._proposal_ver(), p
        assert p["circle"] == "Lithiumの個人サークル", p
        assert p["confidence"] == "high", p
    finally:
        app.CFG["term_whitelist"] = saved
        app._apply_term_lists()

    assert hashed == [], hashed
