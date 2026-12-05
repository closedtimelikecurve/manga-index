# -*- coding: utf-8 -*-
"""喜爱四层级的**卡片载荷**（3.7.133 四层级 / 3.7.138 作品卡带真实标签）。

## 为什么单独一个文件

`fav_set` / `fav_keys` 的 CRUD 在 `test_meta_store.py`，画师层（含 new 计数）在
`test_artist_follow.py`，但**其余三层的卡片载荷**此前零覆盖：
`list_works` / `list_circles` / `list_originals` / `fav_list` / `fav_count_all`
在 `tests/` 里一次都没被调用过——而 3.7.138 恰恰改的就是 `list_works` 的字段
（补 personals / originals）。字段一漂，双端喜爱页就是一片"有卡片、无标签"。

## 这里守的两条契约

1. **层与层之间的字段形态不同，但前端共用一套渲染**：作品卡带 `personals`/`originals`，
   社团卡 `sub` 恒为「社团」、同人卡恒为「同人分区」；`count` 在各层分别表示
   页数 / 作品数 / 分区作品数。
2. **`total` 与 `items` 不保证相等**：`total` 来自喜爱记录条数，`items` 只含"库里还找得到的"。
   作品被删/改名后记录仍在（用户能自己取消），此时 `len(items) < total` 是**正常态**，
   不是 bug——前端用它显示计数。
"""
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from services import meta_favorites as favs  # noqa: E402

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


def test_work_card_carries_personals_and_originals(lib_env):
    """3.7.138 的核心：作品卡撤了层级标签，但必须带真实标签（社团/画师/原作）。"""
    (lib_env / "社团甲").mkdir()
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1 (FateGrand Order).zip")
    app.get_library(force=True)
    key = "社团甲/[社团甲 (hiten)] W1 (FateGrand Order)"
    favs.fav_set("work", key, True)

    items, total = favs.fav_list("work")
    assert total == 1 and len(items) == 1
    c = items[0]
    assert c["key"] == key
    assert c["sub"] == "社团甲"                   # 🏢 所属社团
    assert c["personals"] == ["hiten"]            # 👤 合作画师
    assert c["originals"] == ["FateGrand Order"]  # 🎴 原作
    assert c["count"] == 1                        # 作品层 count = 页数
    assert c["cover_group"] == "社团甲" and c["cover_work"]


def test_work_card_skips_removed_work_but_total_keeps_count(lib_env):
    """库里找不到的作品不产出空壳卡；但 `total` 按喜爱记录算（用户仍能取消）。"""
    (lib_env / "社团甲").mkdir()
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1.zip")
    app.get_library(force=True)
    favs.fav_set("work", "社团甲/[社团甲 (hiten)] W1", True)
    favs.fav_set("work", "社团甲/已经不存在的作品", True)

    items, total = favs.fav_list("work")
    assert total == 2, "喜爱总数按记录算，与能不能渲染无关"
    assert len(items) == 1, "库里找不到的作品不该混进卡片列表"
    assert items[0]["key"] == "社团甲/[社团甲 (hiten)] W1"


def test_circle_card_counts_works_and_skips_missing(lib_env):
    """社团层：count 是该社团作品数，sub 恒为「社团」。"""
    (lib_env / "社团甲").mkdir()
    for tag in (b"1", b"2"):
        _make_zip(lib_env / "社团甲" / ("[社团甲 (hiten)] W%s.zip" % tag.decode()), tag=tag)
    app.get_library(force=True)
    favs.fav_set("circle", "社团甲", True)
    favs.fav_set("circle", "不存在的社团", True)

    items, total = favs.fav_list("circle")
    assert total == 2 and len(items) == 1
    c = items[0]
    assert c["title"] == "社团甲" and c["key"] == "社团甲"
    assert c["sub"] == "社团"
    assert c["count"] == 2, "社团层 count 是作品数，不是页数"


def test_original_card_counts_zone_works(lib_env):
    """同人层：count 是分区内作品数（跨社团累计），sub 恒为「同人分区」。"""
    (lib_env / "社团甲").mkdir()
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1 (FateGrand Order).zip", tag=b"1")
    _make_zip(lib_env / "社团甲" / "[社团甲 (kizuki)] W2 (FateGrand Order).zip", tag=b"2")
    app.get_library(force=True)
    favs.fav_set("original", "FateGrand Order", True)

    items, _total = favs.fav_list("original")
    zones = {x["key"]: x for x in items}
    assert "FateGrand Order" in zones, items
    z = zones["FateGrand Order"]
    assert z["count"] == 2 and z["sub"] == "同人分区"
    # 未喜爱的分区不出现（哪怕 originals_all 里有）
    assert set(zones) == {"FateGrand Order"}


def test_fav_list_unknown_kind_is_empty(lib_env):
    """未知层级不该抛异常，也不该把别的层的数据兜出来。"""
    favs.fav_set("work", "社团甲/任一", True)
    items, total = favs.fav_list("nonsense")
    assert items == [] and total == 0


def test_fav_count_all_sums_favorites_and_follows(lib_env):
    """统计卡总数：favorites 表三级 + follows 表画师级。"""
    favs.fav_set("work", "A/1", True)
    favs.fav_set("circle", "B", True)
    favs.fav_set("original", "C", True)
    favs.fav_set("artist", "画师丙", True)
    assert favs.fav_count_all() == 4, "画师级在 follows 表，也要计入"
    favs.fav_set("work", "A/1", False)
    assert favs.fav_count_all() == 3
    favs.fav_set("artist", "画师丙", False)
    assert favs.fav_count_all() == 2


def test_each_layer_only_returns_its_own_records(lib_env):
    """四层混存时，各层清单互不串味（key 空间重叠也不串：'社团甲' 同时是社团名与分区名）。"""
    (lib_env / "社团甲").mkdir()
    _make_zip(lib_env / "社团甲" / "[社团甲 (hiten)] W1.zip")
    app.get_library(force=True)
    favs.fav_set("circle", "社团甲", True)
    favs.fav_set("work", "社团甲/[社团甲 (hiten)] W1", True)

    works, _ = favs.fav_list("work")
    circles, _ = favs.fav_list("circle")
    assert [c["key"] for c in works] == ["社团甲/[社团甲 (hiten)] W1"]
    assert [c["key"] for c in circles] == ["社团甲"]
