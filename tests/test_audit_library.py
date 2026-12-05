# -*- coding: utf-8 -*-
"""三方对账脚本自身的回归。

对账脚本是用来"发现东西少了"的，它自己误报一次，人就会从此不信它——
所以这里把它判定的四种情形逐一钉死，特别是**大小写差异不许误报丢档**
（那正是删档事故的成因，不能被"报警器"再犯一遍）。
"""
import os
import sys

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "scripts"))

import audit_library as A  # noqa: E402


def _p(*parts):
    return os.path.join("X:", "lib", *parts)


def test_all_consistent_reports_nothing():
    same = _p("社团A", "作品.zip")
    db = {A._norm(same): {"key": "k1", "size": 100, "group": "社团A"}}
    out = A.compare(db, dict(db), {A._norm(same): 100})
    assert out["missing"] == [] and out["orphan"] == [] and out["size_mismatch"] == []


def test_missing_file_is_the_loud_one():
    """有记录、没文件 = 丢档。这是唯一会让脚本以非 0 退出的情形。"""
    gone = _p("SomeArtist", "[AIGenerated] Someartist1.zip")
    db = {A._norm(gone): {"key": "k", "size": 104971714, "group": "SomeArtist"}}
    out = A.compare(db, {}, {})
    assert len(out["missing"]) == 1
    assert out["missing"][0]["size"] == 104971714


def test_orphan_file_is_not_missing():
    """磁盘有、库里没记录 —— 是待入库，不是丢档。两者不能混为一谈。"""
    p = _p("社团B", "还没入库.zip")
    out = A.compare({}, {}, {A._norm(p): 50})
    assert out["orphan"] and not out["missing"]


def test_size_mismatch_detected():
    p = _p("社团C", "被换过的.zip")
    db = {A._norm(p): {"key": "k", "size": 100, "group": "社团C"}}
    out = A.compare(db, dict(db), {A._norm(p): 200})
    assert len(out["size_mismatch"]) == 1
    assert out["size_mismatch"][0]["db"] == 100
    assert out["size_mismatch"][0]["disk"] == 200


def test_index_diff_both_directions():
    a, b = _p("社团D", "只在索引.zip"), _p("社团D", "只在DB.zip")
    db = {A._norm(b): {"key": "kb", "size": 1, "group": "社团D"}}
    idx = {A._norm(a): {"key": "ka", "size": 1}}
    whys = sorted(x["why"] for x in A.compare(db, idx, {})["index_diff"])
    assert whys == ["DB 有、索引无", "索引有、DB 无"]


def test_case_only_difference_is_not_a_loss():
    """DB 记 `SomeArtist`、磁盘是 `Someartist`（同一个目录）→ **不许**报丢档。

    2026-10-30 的删档事故正是"字符串比较把同一个目录当成两个"。报警器要是也这么干，
    满库都会变红，人就不看报告了。
    """
    db = {A._norm(_p("SomeArtist", "a.zip")): {"key": "k", "size": 10, "group": "SomeArtist"}}
    disk = {A._norm(_p("someartist", "A.ZIP")): 10}
    out = A.compare(db, {}, disk)
    assert out["missing"] == [], "大小写/大小写扩展名差异被误报成丢档"
    assert out["orphan"] == []


def test_slash_style_difference_is_not_a_loss():
    """正斜杠与反斜杠指向同一文件，也不许误报。"""
    db = {A._norm("X:/lib/社团/作品.zip"): {"key": "k", "size": 5, "group": "社团"}}
    disk = {A._norm("X:\\lib\\社团\\作品.zip"): 5}
    assert A.compare(db, {}, disk)["missing"] == []
