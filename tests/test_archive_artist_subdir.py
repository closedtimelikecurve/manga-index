# -*- coding: utf-8 -*-
"""社团内多画师合作的落位：`[A (b,c)]` → `A\\b,c\\`。

用户 2026-10-31 拍板的规则（原始要求：「[A(b,c)] 归档到 D:\\<文库根>\\A\\b,c\\，
[B(b)] 按个人社团分类来划分」）：

    [A (b,c)] → <root>\\A\\b,c\\     社团内多画师合作，单独一层
    [A (b)]   → <root>\\A\\          单画师，不建子目录
    [A,B (c,d)] → <root>\\A\\        合作社团归主社团，同样不按画师分层

判定的唯一实现是 `services/coop.py::_archive_subdir`，入库（`_archive_dest_dir`）与
改名（`_apply_rename`）两条路共用它——两处各写一份就会出现"入库分好、改名又摊平"的分裂。
"""
import os
import zipfile

import pytest

import app  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.state.terms.update({"at": 0.0, "circles": {}, "authors": {}, "ac": {}, "main": {}})
    yield root


def _zip(path, pages=2):
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr("%03d.jpg" % i, JPG)


def test_subdir_only_for_multi_artist_inside_one_circle():
    """三种不该分层的形态都返回空串：单画师 / 合作社团 / 词条本身不是社团。"""
    assert app._archive_subdir("社团甲", "[社团甲 (画师一,画师二)] 作品.zip") == "画师一,画师二"
    assert app._archive_subdir("社团甲", "[社团甲 (画师一)] 作品.zip") == ""
    assert app._archive_subdir("社团甲,社团乙", "[社团甲,社团乙 (画师一,画师二)] 作品.zip") == ""
    assert app._archive_subdir("", "[社团甲 (画师一,画师二)] 作品.zip") == ""


def test_subdir_name_is_order_independent():
    """同一对画师的两种署名顺序落同一个目录——照抄原文会把一个合作对劈成两个目录。

    实测来源：`[きのこのみ (kino,konomi)]` 与 `[きのこのみ (konomi, kino)]` 两种写法都在库里。
    """
    a = app._archive_subdir("社团甲", "[社团甲 (画师一,画师二)] 作品.zip")
    b = app._archive_subdir("社团甲", "[社团甲 (画师二, 画师一)] 作品.zip")
    assert a == b == "画师一,画师二"


def test_archive_dest_dir_puts_multi_artist_under_subdir(lib_env, monkeypatch):
    monkeypatch.setitem(app.CFG, "root", str(lib_env))
    base = app._archive_dest_dir("社团甲")
    assert os.path.basename(base) == "社团甲"
    dest = app._archive_dest_dir("社团甲", "[社团甲 (画师一,画师二)] 作品.zip")
    assert os.path.basename(dest) == "画师一,画师二"
    assert os.path.dirname(dest) == base


def test_rename_moves_multi_artist_work_into_subdir(lib_env):
    """改名/归档那条路：作品从 `A\\` 搬进 `A\\b,c\\`，且提示里报的是相对路径。"""
    circ = lib_env / "社团甲"
    circ.mkdir()
    name = "[社团甲 (画师一,画师二)] 作品.zip"
    _zip(circ / name)
    lib = app.get_library(force=True)
    g = next(x for x in lib["groups"] if x["name"] == "社团甲")
    w = next(x for x in g["works"] if "作品" in x["name"])
    ok, msg = app._apply_rename(w, name)
    assert ok, msg
    assert (circ / "画师一,画师二" / name).exists()
    assert not (circ / name).exists()
    assert "社团甲" in msg and "画师一,画师二" in msg      # 不许把画师子目录当社团名报


def test_scan_keeps_one_group_after_subdir_move(lib_env):
    """子目录不该变成社团：扫描后仍是「社团甲」一个组，作品 key 仍是 社团甲/作品名。"""
    circ = lib_env / "社团甲"
    sub = circ / "画师一,画师二"
    sub.mkdir(parents=True)
    _zip(sub / "[社团甲 (画师一,画师二)] 作品.zip")
    lib = app.get_library(force=True)
    names = [x["name"] for x in lib["groups"]]
    assert "社团甲" in names
    assert "画师一,画师二" not in names
    g = next(x for x in lib["groups"] if x["name"] == "社团甲")
    assert any("作品" in w["name"] for w in g["works"])


def test_junk_author_is_neither_artist_nor_subdir(lib_env, monkeypatch):
    """作者位里的「他」是"他者"占位词，不是人名。

    来源：`[とらいあんぐる! (あゆま紗由, 三上ミカ,キチロク, 他)]` 被收成 4 个画师，
    归档子目录就成了 `あゆま紗由,キチロク,三上ミカ,他` —— 目录名里带着一个"其他"。
    """
    monkeypatch.setitem(app.CFG, "circle_aliases", {})
    name = "[社团甲 (画师一,画师二, 他)] 作品.zip"
    parsed = app.parse_filename(name, app.state.originals, app.state.norm_to_canon)
    _c, personals, _b, _cs, _l = app._normalize_identity(name, parsed, "")
    assert personals == ["画师一", "画师二"], personals
    assert app._archive_subdir("社团甲", name) == "画师一,画师二"


def test_circle_alias_applies_to_identity(lib_env, monkeypatch):
    """`circle_aliases` 必须作用到 circle 字段本身。

    从前只有 `_canon_circle_name` 查别名，而 `_normalize_identity` 走的是
    `_canon_circle_resolved`（回填库内写法），于是别名形同虚设：
    `[矢印キ→ …]`、`[Fanbox (MANA)]` 这类错字/平台名每次重扫都由文件名重新长出来，
    物理目录永远归不到位。
    """
    monkeypatch.setitem(app.CFG, "circle_aliases", {"平台名": "真社团"})
    name = "[平台名 (画师一)] 作品.zip"
    parsed = app.parse_filename(name, app.state.originals, app.state.norm_to_canon)
    circle, _ps, _b, _cs, _l = app._normalize_identity(name, parsed, "")
    assert circle == "真社团", circle
