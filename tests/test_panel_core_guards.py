# -*- coding: utf-8 -*-
"""`panel/` 底层四个小模块的判据：依赖探测 / 封面替身 / 多版本页 / 进程状态。

这四个文件都只有几十行，但都是"错了看不出来"的基础件：依赖探测错了整条图片链降级、
封面替身少了 conditional 每次全量重传、多版本检测错了 RJ 包只显示一半、状态容器默认值
错了会让"首次启动"被当成"已加载"。

基线：`deps` 0/4、`pages` 0/7、`state` 0/9。（`safecover` 已随内测模式改纯本机于 3.7.130 删除）
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from panel import deps, pages, state as pstate  # noqa: E402


def _client():
    return app.app.test_client()


# ---------------- deps：依赖探测 ----------------

def test_pil_flag_matches_import():
    """`PIL_OK` 必须与"到底有没有 PILImage"一致。

    初值写成 True（没装上却报有）→ 后面 `PILImage.open` 对 None 调用，所有封面 500；
    import 成功后还写成 False（装上了却报没有）→ 整条图片链静默降级成原字节。
    """
    assert deps.PIL_OK is (deps.PILImage is not None), (deps.PIL_OK, deps.PILImage)


def test_rar_flag_matches_import():
    assert deps.RAR_AVAILABLE is (deps.rarfile is not None), (deps.RAR_AVAILABLE, deps.rarfile)


# ---------------- pages：多版本作品检测 ----------------

def _dir_pages(root, name, count):
    return [{"p": "%s/%s/%03d.jpg" % (root, name, i)} for i in range(count)]


def test_page_versions_detects_two_dirs():
    """两个子目录各 ≥5 页 → 两个版本（RJ 包常态：日文版 + 汉化版）。"""
    root = "D:/lib/作品"
    w = {"path": root, "page_files": _dir_pages(root, "日文", 5) + _dir_pages(root, "汉化（png）", 6)}

    vers = pages._page_versions(w)

    assert [v["name"] for v in vers] == ["日文", "汉化"], vers
    assert len(vers[0]["idx"]) == 5 and len(vers[1]["idx"]) == 6, vers


def test_page_versions_ignores_root_level_pages():
    """根级散页（封面/宣传图）不参与分组。"""
    root = "D:/lib/作品"
    w = {"path": root, "page_files": ([{"p": root + "/cover.jpg"}]
                                      + _dir_pages(root, "日文", 5)
                                      + _dir_pages(root, "汉化", 5))}

    vers = pages._page_versions(w)

    assert len(vers) == 2 and sum(len(v["idx"]) for v in vers) == 10, vers


def test_page_versions_needs_two_groups_of_five():
    """一组不够 5 页、或只有一个组 → 不是多版本。"""
    root = "D:/lib/作品"
    assert pages._page_versions({"path": root, "page_files":
                                 _dir_pages(root, "日文", 5) + _dir_pages(root, "汉化", 3)}) == []
    assert pages._page_versions({"path": root, "page_files":
                                 _dir_pages(root, "日文", 9)}) == []


def test_page_versions_handles_zip_entries():
    """压缩包内的页走 `n` 字段（`"z" in pg or "r" in pg` 写成 `and` 会让整包只剩单版本）。"""
    w = {"path": "", "page_files": [{"z": "a.zip", "n": "日文/%03d.jpg" % i} for i in range(5)]
         + [{"r": "a.rar", "n": "汉化/%03d.jpg" % i} for i in range(5)]}

    vers = pages._page_versions(w)

    assert [v["name"] for v in vers] == ["日文", "汉化"], vers


def test_page_versions_empty_without_pages():
    assert pages._page_versions({}) == []
    assert pages._page_versions({"page_files": None}) == []


# ---------------- state：进程状态容器 ----------------

def test_new_state_defaults():
    """新容器必须是"未加载、未扫描、词条表未就绪"——初值写成 True 会让首启动跳过建索引。"""
    s = pstate.LibraryState()

    assert s.index_loaded is False, s.index_loaded
    assert s.scan_state["running"] is False, s.scan_state
    assert s.known["ready"] is False, s.known
    assert s.rescan["pending"] is False and s.reconcile["pending"] is False


def test_new_state_index_shape():
    s = pstate.LibraryState()

    assert s.index["v"] == pstate.INDEX_SCHEMA_V, s.index
    assert s.index["works"] == {} and s.index["norm_v"] == pstate.NORM_LOGIC_VERSION, s.index
    assert s.index["arrival_v"], "arrival_v 必须在新建时就写上（否则每次重启都重算 groups）"


def test_index_works_tolerates_missing_key():
    """索引里还没有 `works` 键时返回空字典（`or {}` 写成 `and` 会返回 None）。"""
    s = pstate.LibraryState()
    s.index = {}

    assert s.index_works() == {}, s.index_works()


def test_snapshot_tolerates_missing_keys():
    s = pstate.LibraryState()
    s.index = {"v": 3}

    snap = s.snapshot()

    assert snap["works"] == 0 and snap["groups"] == 0, snap
    assert snap["schema"] == 3, snap


def test_reset_index_keeps_loaded_flag():
    """`reset_index` 只重置索引，**不动** index_loaded（是否已载入由调用方决定）。"""
    s = pstate.LibraryState()
    s.index_loaded = True
    s.index["works"]["a/b"] = {}

    s.reset_index()

    assert s.index_loaded is True, "把 loaded 标志一起清了"
    assert s.index["works"] == {}, s.index
