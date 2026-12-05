# -*- coding: utf-8 -*-
"""文库只认压缩包（3.7.124 起文件夹作品下线）。

## 为什么需要它

3.7.124 把"目录里放散图 = 一部作品"整条分支删掉了（`_prepare_folder`、"含图即作品"
判定、`page_source` 的散图源、封面/音频的目录分支）。当时删了 20 个只测 folder 的用例，
但**没有一条测试断言"散图目录不再产作品"**——也就是说，如果将来有人不小心把那条分支
加回来（或某个重构顺手恢复了"含图即作品"），测试会全绿，而库里会突然多出一批
重复作品（同一个目录被当作品，其内的压缩包又被当作品）。

所以这里守三条契约：
  1. 只有散图的目录**不产作品**，目录只当容器；
  2. 目录里的压缩包（哪怕埋得很深）**仍然是作品**；
  3. `make_work` 签名里**没有 kind 参数**——它是"只剩一种形态"的结构标志。
"""
import inspect
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from services.scan import make_work  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


def _make_zip(path, tag=b"A"):
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("001.jpg", JPG + tag)


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    yield root
    app.state.index_keys.clear()


def _work_names():
    return [w["name"] for g in app.get_library()["groups"] for w in g["works"]]


def test_image_only_folder_is_not_a_work(lib_env):
    """目录里只放散图 → 不产作品；同目录里的压缩包照常是作品。"""
    folder = lib_env / "社团甲" / "散图作品"
    folder.mkdir(parents=True)
    (folder / "001.jpg").write_bytes(JPG + b"1")
    (folder / "002.jpg").write_bytes(JPG + b"2")
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] 真作品.zip")

    app.get_library(force=True)
    names = _work_names()
    assert names == ["[社团甲 (hiten)] 真作品"], names


def test_loose_images_in_circle_dir_are_not_works(lib_env):
    """社团目录下直接散落的图片同样不算作品（最容易误判的一种残留形态）。"""
    (lib_env / "社团甲").mkdir()
    (lib_env / "社团甲" / "随手放的图.jpg").write_bytes(JPG)
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1.zip")

    app.get_library(force=True)
    assert _work_names() == ["[社团甲 (hiten)] W1"]


def test_archive_nested_deep_is_still_found(lib_env):
    """目录只当容器——压缩包埋在多层子目录里也要被找到（"不产作品"不等于"不递归"）。"""
    deep = lib_env / "社团甲" / "章节A" / "更深一层"
    deep.mkdir(parents=True)
    _make_zip(deep / "[社团甲 (hiten)] 深层作品.zip")

    app.get_library(force=True)
    assert _work_names() == ["[社团甲 (hiten)] 深层作品"]


def test_make_work_has_no_kind_parameter():
    """结构守卫：`kind` 已经从签名里消失，恢复它就等于恢复两套形态分叉。"""
    params = list(inspect.signature(make_work).parameters)
    assert params == ["name", "path"], params


def test_works_reports_archive_kind(lib_env):
    """对外载荷里的 kind 只有 archive 一种（前端据此不再分支）。"""
    (lib_env / "社团甲").mkdir()
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1.zip")
    app.get_library(force=True)

    works = [w for g in app.get_library()["groups"] for w in g["works"]]
    assert works and all(w.get("kind") == "archive" for w in works), [w.get("kind") for w in works]
