# -*- coding: utf-8 -*-
"""形态 × 改名：真实文库的刁钻命名下做一次改名，不许丢文件。

这是删档事故的**正面回归**：每种形态都做一次「改名」，断言字节总量不变、
文件仍在库里、且守卫没有发现未声明的消失。

为什么不能只靠"补一条 SomeArtist 用例"：那次是大小写，下次可能是全角括号、
繁简混排、或多空格。形态库把这一类一起覆盖掉。
"""
import io
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "tests"))

import app  # noqa: E402
from shapes import SHAPES, shape_id  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


def _zip_bytes(pages=3):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i in range(pages):
            z.writestr("%02d.jpg" % i, JPG)
    return buf.getvalue()


def _total_bytes(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def _count_files(root):
    return sum(len(f) for _dp, _dn, f in os.walk(str(root)))


def _find_by_name(root, name):
    """按文件名精确查找（不能用 rglob：`[A&B]` 里的方括号是 glob 通配符）。"""
    hits = []
    for dirpath, _dirnames, filenames in os.walk(str(root)):
        for f in filenames:
            if f == name:
                hits.append(os.path.join(dirpath, f))
    return hits


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


@pytest.mark.parametrize("shape", SHAPES, ids=shape_id)
def test_rename_keeps_file_under_any_shape(lib_env, library_guard, shape):
    """任何形态下改名：文件数不许少、字节总量不许变。

    **不断言"新名字等于输入"**：改名会做规范化（连续空格合并、尾随空格去掉、
    字形折叠），`[社团  甲] 作品二 .zip` 落盘成 `[社团 甲] 作品二.zip` 是正确行为。
    要守的是不变量——文件还在、字节没少、没发生未声明的消失。
    """
    root = lib_env
    if not shape.can_build(root):
        pytest.skip("本机无法创建该形态：%r" % shape.dir_name)

    _d, src = shape.build(root, _zip_bytes())
    app.get_library(force=True)

    works = [w for g in app.get_library(force=True)["groups"] for w in g["works"]]
    w = next((x for x in works if os.path.normcase(x["path"]) == os.path.normcase(str(src))), None)
    assert w is not None, "扫描没能收录这个形态：%s" % shape.file_name

    before_count, before_bytes = _count_files(root), _total_bytes(root)
    guard = library_guard()
    guard.expect_rename(src)              # 改名：旧名字允许消失

    ok, msg = app._apply_rename(w, shape.renamed)
    assert ok is True, msg

    assert not _find_by_name(root, shape.file_name), "旧名字还在，改名没生效"
    assert _count_files(root) == before_count, "改名后文件数变了：有文件消失（%s）" % msg
    assert _total_bytes(root) == before_bytes, "改名前后字节总量变了：有内容丢失（%s）" % msg
    guard.check()


@pytest.mark.parametrize("shape", SHAPES, ids=shape_id)
def test_scan_roundtrip_under_any_shape(lib_env, shape):
    """形态也能正常入库：扫描两次结果一致（幂等），不会一次一个样。"""
    root = lib_env
    if not shape.can_build(root):
        pytest.skip("本机无法创建该形态：%r" % shape.dir_name)

    _d, src = shape.build(root, _zip_bytes())
    first = [(g["name"], len(g.get("works") or [])) for g in app.get_library(force=True)["groups"]]
    second = [(g["name"], len(g.get("works") or [])) for g in app.get_library(force=True)["groups"]]
    assert first == second, "同一份文件扫两次结果不同：%s" % first
    works = [w for g in app.get_library(force=True)["groups"] for w in g["works"]]
    assert any(os.path.normcase(x["path"]) == os.path.normcase(str(src)) for x in works), \
        "形态 %s 没被收录" % shape.file_name
