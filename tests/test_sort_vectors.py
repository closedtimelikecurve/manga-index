# -*- coding: utf-8 -*-
"""排序金标准向量（第 5 步契约 · 方案 B）。

`tests/fixtures/sort_vectors.json` 是两端口 + 服务端**共同的判据**：
同样一份输入，网页、APP、服务端必须给出同一个顺序。三份代码各自演化时，
分叉会在这里立刻红，而不是等用户报"排序又乱了"。

本文件负责其中两件事：

1. **服务端**：`sort_groups()` 对向量里的社团必须排成 `expect`；
   `panel/paths.sort_name` 对向量里的名字必须排出 `names` 给的序列（含明确的成对不变量）。
2. **APP 侧不跑向量，只钉源码形状**：本机没有 Android 测试基础设施（`src/test` 不存在、
   gradle 缓存里没有 junit），所以 `SortName.kt` 的三步归一、`.lowercase()`、补零宽度 12、
   两处原名兜底都用工信（读源码断言）钉住；真正的向量校验交给网页端（node 真跑 core.js）
   与服务端（本文件）。

网页端的真实校验在 `tests/js/sort_vectors_check.mjs`（node 里真跑 `sortGroups` /
`sortWorks`），由 `tests/test_sort_vectors_web.py` 拉起。
"""
import json
import os
import sys
from functools import cmp_to_key

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402

VECTORS = os.path.join(PROG_DIR, "tests", "fixtures", "sort_vectors.json")


@pytest.fixture(scope="module")
def vectors():
    with open(VECTORS, encoding="utf-8") as f:
        return json.load(f)


# ---- 服务端：名称键 ----------------------------------------------------------

def _name_key(name):
    """契约：先比 sortName，再比**原名**（两者都按码位）。"""
    return (app.sort_name(name), name)


def test_names_vector_is_sorted_by_the_contract(vectors):
    """`names` 必须是按 (sortName, 原名) 升序的序列——它是两端排序键的判据。"""
    got = sorted(vectors["names"], key=_name_key)
    assert got == vectors["names"], (
        "names 向量自身不是按 (sortName, 原名) 升序的：\n"
        f"  期望 {vectors['names']}\n  实际 {got}")


def test_name_invariants_hold(vectors):
    """成对不变量：人一眼能判对错的那几条，单独钉住。"""
    order = {n: i for i, n in enumerate(vectors["names"])}
    for a, b in vectors["nameInvariants"]:
        assert order[a] < order[b], f"{a!r} 应排在 {b!r} 之前（{order[a]} vs {order[b]}）"


def test_natural_key_agrees_with_sort_name(vectors):
    """老的自然序（natural_key，数字段转 int）与 sortName 必须同序。

    这条是给"服务端内部还有地方用 natural_key 建初始序"兜底的：两个键一旦分叉，
    服务端自己排的初始序就会和两端显示的顺序对不上。
    """
    by_natural = sorted(vectors["names"], key=app.natural_key)
    assert by_natural == vectors["names"], (
        f"natural_key 与 sort_name 分叉：{by_natural} vs {vectors['names']}")


# ---- 服务端：社团排序 --------------------------------------------------------

def test_group_vectors_match_sort_groups(vectors):
    """`sort_groups()` 对每组向量必须排成 expect（case 之间互不影响，逐个深拷贝）。"""
    for i, v in enumerate(vectors["groups"]):
        groups = [{
            "name": it["name"],
            "updated_at": it.get("updatedAt", 0),
            "created_at": it.get("createdAt", 0),
            "works": [{"name": f"{it['name']}/{k}"} for k in range(it.get("workCount", 0))],
        } for it in v["items"]]
        got = [g["name"] for g in app.sort_groups(groups, v["mode"], "asc" if v["asc"] else "desc")]
        assert got == v["expect"], (
            f"社团向量 #{i}（mode={v['mode']} asc={v['asc']}）分叉：\n"
            f"  期望 {v['expect']}\n  实际 {got}")


# ---- 两端口：作品排序（参考实现，网页/APP 各有一份真跑）------------------------

def _works_expected(items, mode, asc):
    """按 docs/ordering.md 的规则排出期望顺序。

    网页的 `sortWorks` / APP 的 `sortWorksList` 是**真跑**的（见
    tests/js/sort_vectors_check.mjs；APP 侧无测试设施，只钉源码形状）；
    这里这份只是把规则写成 Python，用来独立复核向量文件本身没有写错。
    """
    def name_cmp(a, b):
        ka, kb = _name_key(a["name"]), _name_key(b["name"])
        return (ka > kb) - (ka < kb)

    if mode == "name":
        out = sorted(items, key=lambda it: _name_key(it["name"]))
        return [it["name"] for it in (out if asc else reversed(out))]

    def primary(it):
        if mode == "size":
            return it.get("size", 0)
        added = it.get("added_at", 0)
        return added if isinstance(added, (int, float)) and added > 0 else 0

    def cmp(a, b):
        pa, pb = primary(a), primary(b)
        if pa != pb:
            r = (pa > pb) - (pa < pb)
            return r if asc else -r
        # 并列永远按名称升序（方向只翻主键，不翻补位）
        return name_cmp(a, b)

    return [it["name"] for it in sorted(items, key=cmp_to_key(cmp))]


def test_work_vectors_are_self_consistent(vectors):
    for i, v in enumerate(vectors["works"]):
        got = _works_expected(v["items"], v["mode"], v["asc"])
        assert got == v["expect"], (
            f"作品向量 #{i}（mode={v['mode']} asc={v['asc']}）与规则不符：\n"
            f"  期望 {v['expect']}\n  实际 {got}")


def test_missing_added_at_sinks_in_both_directions(vectors):
    """缺键（added_at<=0）在两端口都按 0 沉底：升序在最前、倒序在最后。"""
    cases = {}
    for v in vectors["works"]:
        if v["mode"] != "time" or not any(it.get("added_at", 0) <= 0 for it in v["items"]):
            continue
        cases["asc" if v["asc"] else "desc"] = v
    desc, asc = cases["desc"], cases["asc"]
    assert desc["expect"][-1] == "c", "added_at=0 的作品在倒序里应垫底"
    assert asc["expect"][0] == "c", "added_at=0 的作品在升序里应在最前"


# ---- APP 侧：同一个键 + 同一种补位（源码契约）---------------------------------
#
# APP 目前**没有可运行的测试基础设施**（`android/app/src/test/` 不存在，本机 gradle
# 缓存里也没有 junit，装依赖要联网），所以向量没法在手机上真跑一遍。这里退一步钉住
# "APP 用的就是这把键、这个补位"——键相同 + 补位相同，排出来的序就必然相同。

def _read(rel):
    with open(os.path.join(PROG_DIR, rel), encoding="utf-8") as f:
        return f.read()


def test_sort_name_kt_implements_the_same_three_steps():
    src = _read("android/app/src/main/java/com/biblioteca/reader/SortName.kt")
    for needle in ('Normalizer.Form.NFKC', '.lowercase()', "padStart(WIDTH, '0')",
                   'const val WIDTH = 12'):
        assert needle in src, f"SortName.kt 缺少归一规则：{needle}"
    assert 'fun compare(' in src, "SortName.kt 必须有 compare()（键 + 原名兜底）"
    assert src.count('compareTo(b ?: "")') == 1, (
        "compare() 里的原名兜底必须存在，否则归一后同名的两项在两端顺序不同")


def test_android_group_sort_falls_back_to_raw_name():
    """社团排序的补位必须是「先 nameSortKey、再原名」，与服务端 (sortName, name) 同序。"""
    src = _read("android/app/src/main/java/com/biblioteca/reader/ApiLibrary.kt")
    assert "a.nameSortKey.compareTo(b.nameSortKey)" in src
    assert "a.name.compareTo(b.name)" in src, (
        "ApiLibrary.sortCircles 的补位少了原名兜底：归一后同名的两个社团会按输入顺序漂")
    i = src.index("a.nameSortKey.compareTo(b.nameSortKey)")
    tail = src[i:i + 400]
    assert "a.name.compareTo(b.name)" in tail, (
        "原名兜底必须紧跟在 nameSortKey 比较之后（`r != 0` 时才比）")


def test_android_work_sort_falls_back_to_raw_name():
    src = _read("android/app/src/main/java/com/biblioteca/reader/FeaturesCommon.kt")
    assert "nameOf(a).compareTo(nameOf(b))" in src, (
        "sortWorksList 的补位少了原名兜底（与网页 byName 的第二个 key 不对应）")