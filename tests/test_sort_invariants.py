# -*- coding: utf-8 -*-
"""排序键的**数据级不变量**：跑完一轮真实扫描后，库里的排序键必须是这个样子。

为什么单独立一份：`test_sort_contract.py` 钉的是"代码形状"（函数怎么写、字段发不发），
`test_group_arrival.py` 钉的是"某次操作后位次对不对"。但用户报的"排序总是出错"，多半是
**数据**被某个流程写坏了，而函数和单次操作都单独正确——2,000 多个测试里没有一个会说
话。这份测试把"排序键必须是事实、且三处口径一致"写成可断言的数据形状。

六条不变量（每条都有真实的翻车记录）：

1. 每部作品 `added_at > 0` 且 `added_src ∈ {first_seen, backfill}`——2026-10 那 37 部
   `added_at = 0` 在网页端被 `|| 0` 沉底，就是这条失守；
2. `arrivals` 与 `works` 一一对应（不多不少），`src` 与 `works.added_src` 一致——
   镜像漏一条，那个社团的「最近入库」就冻在旧值上（G10）；
3. 社团 `updated_at` 恒等于该社团 `MAX(arrivals.at)`——这是"最近入库"的唯一定义，
   任何"另有其源"的实现都会让同一份数据排出两个序；
4. 下发的 `createdAt` / `updatedAt` 是整秒，且 desc 排出来的序列单调不增——
   排序用的值和下发的值不能是两个数（SAKURAYA 曾比前一项大 0.2 秒却排后面）；
5. 同一份库连扫两次，顺序完全一致——顺序随扫描顺序抖是"刷新一次变一个样"的直接成因；
6. 同一秒并列时按 `(sortName, 原名)` 升序——两端与这里同一把键，同秒才不会换端就变序。
"""
import os
import sqlite3
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    """三个社团、六部作品（含 2 与 10 的数字序、全角与半角、同秒并列的那一组）。"""
    root = tmp_path / "lib"
    root.mkdir()
    layout = {
        "甲社": ["作品1.zip", "作品10.zip", "作品2.zip"],
        "乙社": ["ａｂｃ.zip", "abc.zip"],          # NFKC 后同名 → 靠原名兜底定先后
        "丙社": ["単品.zip"],
    }
    for circle, works in layout.items():
        d = root / circle
        d.mkdir()
        for name in works:
            with zipfile.ZipFile(str(d / name), "w") as z:
                z.writestr("01.jpg", b"\xff\xd8 fake")
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.get_library(force=True)
    yield root
    app.state.index_keys.clear()


def _db():
    return sqlite3.connect(meta_store.DB_PATH)


def _served(mode="updated", order="desc"):
    c = app.app.test_client()
    return c.get("/api/library?sort=%s&order=%s" % (mode, order)).get_json()["groups"]


def test_added_at_is_a_fact_with_a_source(lib):
    """① 每部作品都有正的入库时间，且写明这个数从哪来。"""
    with _db() as db:
        rows = db.execute("SELECT key, added_at, added_src FROM works").fetchall()
    assert rows, "扫描没写入任何作品"
    bad = [k for k, at, _src in rows if not at or at <= 0]
    assert not bad, "这些作品的 added_at 不是正数（网页端会 || 0 沉底）：%s" % bad[:5]
    srcs = {src for _k, _at, src in rows}
    assert srcs <= {"first_seen", "backfill"}, "added_src 出现意外的值：%s" % srcs


def test_arrivals_mirror_works_one_to_one(lib):
    """② 事件表是 works 的镜像：不多、不少、来源一致。"""
    with _db() as db:
        works = {(g, k): (at, src) for g, k, at, src in db.execute(
            "SELECT group_name, key, added_at, IFNULL(added_src,'backfill')"
            "  FROM works WHERE IFNULL(group_name,'') <> '' AND IFNULL(added_at,0) > 0")}
        events = {(c, w): (at, src) for c, w, at, src in db.execute(
            "SELECT circle, work, at, src FROM arrivals")}
    missing = sorted(set(works) - set(events))
    extra = sorted(set(events) - set(works))
    assert not missing, "有 added_at 却没有入库事件（社团位置会冻住）：%s" % missing[:5]
    assert not extra, "事件表里有 works 已经没有的条目：%s" % extra[:5]
    drift = [(k, works[k], events[k]) for k in works if works[k][0] != events[k][0]]
    assert not drift, "事件时间与作品入库时间不一致：%s" % drift[:5]


def test_updated_at_is_max_arrival(lib):
    """③ 社团「最近入库」恒等于该社团事件表的最大值——没有第二个来源。"""
    with _db() as db:
        truth = {c: at for c, at in db.execute(
            "SELECT circle, MAX(at) FROM arrivals GROUP BY circle")}
    for g in _served("updated", "desc"):
        assert g["updatedAt"] == truth[g["name"]], \
            "%s 的 updatedAt=%r 与事件表 MAX(at)=%r 不一致" % (
                g["name"], g["updatedAt"], truth.get(g["name"]))


def test_served_times_are_int_and_desc_is_monotonic(lib):
    """④ 下发的时间是整秒，且三种维度 desc 出来的序列单调不增。"""
    for mode, key in (("updated", "updatedAt"), ("created", "createdAt"),
                      ("count", "workCount")):
        vals = [g[key] for g in _served(mode, "desc")]
        assert all(isinstance(v, int) for v in vals), "%s 档下发了非整数：%r" % (mode, vals)
        assert vals == sorted(vals, reverse=True), "%s 档 desc 不单调：%r" % (mode, vals)


def test_two_scans_give_the_same_order(lib):
    """⑤ 连扫两次，顺序一模一样（顺序不许随扫描顺序抖）。"""
    first = [g["name"] for g in _served("updated", "desc")]
    app.get_library(force=True)
    second = [g["name"] for g in _served("updated", "desc")]
    assert first == second, "同一份库两次扫描顺序不同：%r → %r" % (first, second)
    # 作品档同理（分区内「新→旧」与「名称」）
    for mode in ("time", "name"):
        assert ([w["name"] for w in _served_works(mode)] ==
                [w["name"] for w in _served_works(mode)]), mode


def _served_works(mode="name"):
    c = app.app.test_client()
    return c.get("/api/circle/乙社?sort=%s" % mode).get_json()["works"]


def test_ties_break_by_sort_name_then_raw_name(lib):
    """⑥ 同秒并列按 `(sortName, 原名)` 升序：`ａｂｃ` 与 `abc` 归一后同名，靠原名定先后。

    作品名是**去掉扩展名**的显示名（`abc.zip` → `abc`），所以这里按显示名比。"""
    names = [w["name"] for w in _served_works("name")]
    assert names == ["abc", "ａｂｃ"], "并列补位不是 (sortName, 原名)：%r" % names


def test_digit_order_is_numeric_not_lexicographic(lib):
    """作品「名称」档：`作品2` 必须排在 `作品10` 前面（自然序，不是字典序）。"""
    c = app.app.test_client()
    works = c.get("/api/circle/甲社").get_json()["works"]
    order = [w["name"] for w in works]
    assert order == ["作品1", "作品2", "作品10"], \
        "自然序没生效（2 应排在 10 前面）：%r" % order