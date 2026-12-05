# -*- coding: utf-8 -*-
"""`panel/paths.py`（路径 / 文件枚举 / 体积）的判据。

来由：基线 **32%（8/25）**。这个模块是扫描与阅读的共同底座——
  1. 目录枚举**不跟随符号链接**（跟随就会把链接目标的整棵外部目录吸进文库，甚至顺着链接绕圈）。
  2. `list_rar_images` 的三条过滤决定"哪些条目算页"：目录条目、非媒体、0 字节都不算。
     写错的表现是阅读器里冒出空白页或"第 3 页打不开"。
  3. `_is_root_loose` 决定待定词条印证时**要不要锚回原归档名**——判错会让作品 key 跳变，
     阅读进度和收藏一起丢。
  4. `_cached_size` 只有旧索引（无 size 字段）会跑，体积算错会让「按大小排序」查重失效。
"""
import os
import sys

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import panel.paths as P  # noqa: E402
from common import CFG  # noqa: E402


class FakeEntry:
    """scandir 条目替身：记录每次判定用的 follow_symlinks，并可按名字给出真假。"""

    def __init__(self, name, is_dir=False, size=10, fail_stat=False):
        self.name = name
        self.path = os.path.join("X:", name)
        self._is_dir = is_dir
        self._size = size
        self._fail = fail_stat
        self.calls = []

    def is_dir(self, **kw):
        self.calls.append(("is_dir", kw.get("follow_symlinks")))
        return self._is_dir

    def is_file(self, **kw):
        self.calls.append(("is_file", kw.get("follow_symlinks")))
        return not self._is_dir

    def stat(self, **kw):
        self.calls.append(("stat", kw.get("follow_symlinks")))
        if self._fail:
            raise OSError("stat 失败")
        return type("S", (), {"st_size": self._size})()


class FakeScandir:
    def __init__(self, entries):
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *a):
        return False


def _patch_scandir(monkeypatch, entries):
    monkeypatch.setattr(P.os, "scandir", lambda _p: FakeScandir(entries))


def test_scan_dir_entries_does_not_follow_symlinks(monkeypatch):
    """`follow_symlinks=False` 写成 True：符号链接会被当成本体枚举，
    外部目录整棵吸进文库，链接成环时直接无限递归。

    3.7.124：目录枚举已收到 `services.scan._scan_dir_entries`（paths 的
    `scan_images_and_archives` 随文件夹作品一起删除），这里改打新家。
    """
    import services.scan as scan

    d = FakeEntry("链接到别处", is_dir=True)
    f = FakeEntry("作品.zip")
    _patch_scandir(monkeypatch, [d, f])

    scan._scan_dir_entries("X:")

    flags = [kw for _n, kw in d.calls + f.calls]
    assert flags and all(k is False for k in flags), "有判定没传 follow_symlinks=False：%s" % flags


class FakeInfo:
    def __init__(self, filename, size=10):
        self.filename = filename
        self.file_size = size


class FakeRar:
    def __init__(self, infos):
        self._infos = infos

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def infolist(self):
        return self._infos


def test_list_rar_images_filters_and_needs_rarfile(monkeypatch):
    """三条过滤各对应一个变异点：目录条目（末尾 `/`）、非媒体、0 字节。
    另外 `if not RAR_AVAILABLE` 去掉 not 后，装好 rarfile 的机器反而永远返回空。"""
    monkeypatch.setattr(P, "RAR_AVAILABLE", False)
    assert P.list_rar_images("x.rar") == [], "没装 rarfile 时返回空"

    monkeypatch.setattr(P, "RAR_AVAILABLE", True)
    infos = [FakeInfo("sub/"), FakeInfo("a.txt"), FakeInfo("b.jpg", 0),
             FakeInfo("10.jpg"), FakeInfo("2.jpg")]
    monkeypatch.setattr(P, "rarfile", type("R", (), {"RarFile": staticmethod(lambda _p: FakeRar(infos))}))

    assert P.list_rar_images("x.rar") == ["2.jpg", "10.jpg"], "自然排序 + 过滤三条都要生效"


def test_is_root_loose_cases(tmp_path, monkeypatch):
    """散包判定：root 与 path 任一为空都必须回 False；只有"直接躺在文库根"才是 True。"""
    monkeypatch.setitem(CFG, "root", str(tmp_path))
    direct = tmp_path / "[社团] 散包.zip"
    direct.write_bytes(b"x")
    inside = tmp_path / "社团" / "包.zip"
    inside.parent.mkdir()
    inside.write_bytes(b"x")

    assert P._is_root_loose(str(direct)) is True
    assert P._is_root_loose(str(inside)) is False
    assert P._is_root_loose("") is False
    # root 为空时必须**早退 False**：否则会拿 abspath("") = 当前工作目录去比，
    # 于是"正好放在 _app 里的包"被判成散包（`or` 写 `and` 时这条会翻成 True）。
    monkeypatch.setitem(CFG, "root", "")
    assert P._is_root_loose(str(direct)) is False
    assert P._is_root_loose(os.path.join(os.getcwd(), "散包.zip")) is False


def test_cached_size_archive(tmp_path):
    """体积口径：压缩包按文件大小；读不到按 0（3.7.124 起只剩压缩包，folder 求和分支已删）。"""
    z = tmp_path / "a.zip"
    z.write_bytes(b"x" * 50)
    assert P._cached_size(str(z)) == 50
    assert P._cached_size(str(tmp_path / "没有.zip")) == 0