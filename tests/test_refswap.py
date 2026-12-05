# -*- coding: utf-8 -*-
"""换源替换的「延后交换」队列（3.9.12）。

守的事：**旧包被阅读器打开着时，替换不能失败、也不能丢新包。**
Windows 上开着的压缩包句柄会挡住 `shutil.move(old, bak)`（WinError 32），而阅读页
恰恰长期握着句柄（`panel/archive._archive_handles` 的 LRU）。旧实现直接抛异常，
用户白下载几十 MB；现在的语义是：新包入暂存区排队，旧包原地继续可读，
等占用释放（退出阅读 / 句柄被挤出 / 进程退出）后自动完成交换。
"""
import json
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

from services import refswap  # noqa: E402


@pytest.fixture()
def q(tmp_path, monkeypatch):
    """队列根与两个包都放 tmp：绝不能碰真实的 `_state/refswap` 与 `_rescue`。"""
    monkeypatch.setattr(refswap, "ROOT", str(tmp_path / "q"))
    old = tmp_path / "作品.zip"
    new = tmp_path / "新包.zip"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    return {"old": str(old), "new": str(new), "rescue": str(tmp_path / "rescue"),
            "tmp": tmp_path}


def _read(p):
    with open(p, "rb") as f:
        return f.read()


def test_swaps_immediately_when_free(q):
    """没人占用时行为与旧实现一致：旧包进备份、新包占位、队列为空。"""
    bak, pending = refswap.swap_or_queue(q["old"], q["new"], q["rescue"])
    assert pending is False
    assert _read(q["old"]) == b"new"
    assert _read(bak) == b"old"
    assert refswap.count() == 0


@pytest.mark.skipif(os.name != "nt", reason="文件占用是 Windows 语义：POSIX 允许重命名已打开的文件")
def test_locked_target_is_queued_then_lands(q):
    """**报障正题**：旧包被打开 → 不抛异常、旧包照常可读、新包进暂存区；释放后自动落地。"""
    fh = open(q["old"], "rb")
    try:
        bak, pending = refswap.swap_or_queue(q["old"], q["new"], q["rescue"])
        assert pending is True, "被占用时必须走延后交换，不能把整条任务弄失败"
        assert _read(q["old"]) == b"old", "旧包必须原地继续可读（用户还在看这一本）"
        assert refswap.count() == 1
        assert not os.path.exists(q["new"]), "新包要进暂存区，别留在缓存目录里被清掉"
    finally:
        fh.close()
    got = []
    assert refswap.try_all(lambda p, d=None, s=None: got.append(p)) == 1, "占用释放后应该自动落地"
    assert _read(q["old"]) == b"new"
    assert refswap.count() == 0
    assert got == [q["old"]], "落地后要回调收尾（清页缓存 / 水印重测 / 收件箱同步）"


@pytest.mark.skipif(os.name != "nt", reason="同上：只有 Windows 才有文件占用")
def test_queue_record_has_everything_needed_after_restart(q):
    """队列要落盘：面板重启后靠 item.json 接着等（旧包/新包/备份位置都在里面）。"""
    fh = open(q["old"], "rb")
    try:
        refswap.swap_or_queue(q["old"], q["new"], q["rescue"], group="社团A", work="作品")
    finally:
        fh.close()
    items = refswap._items()
    assert len(items) == 1
    item, folder = items[0]
    assert item["old"] == q["old"] and item["group"] == "社团A" and item["work"] == "作品"
    assert os.path.exists(item["new"]), "暂存区里的新包必须真的在"
    assert item["bak"].startswith(q["rescue"]), "备份位置要预先定好（落地时才建目录）"
    assert os.path.isdir(folder)


def test_broken_record_does_not_block_the_rest(q, monkeypatch):
    """一条坏记录（手改坏的 json）不能把整个队列卡死。"""
    bad = q["tmp"] / "q" / "20260101-000000-deadbe"
    bad.mkdir(parents=True)
    (bad / "item.json").write_text("{ 不是 json", encoding="utf-8")
    assert refswap._items() == []
    assert refswap.try_all() == 0


def test_swap_can_land_on_a_new_name(q):
    """改名替换（3.9.13）：新包落到新名字上，旧名字不再存在。"""
    dest = str(q["tmp"] / "[社团A (画师甲)] 夏天的记忆 完全版 [無修正].zip")
    bak, pending = refswap.swap_or_queue(q["old"], q["new"], q["rescue"], dest=dest)
    assert pending is False
    assert not os.path.exists(q["old"]), "改名后旧文件必须消失，否则同目录会变成两部作品"
    assert _read(dest) == b"new"
    assert _read(bak) == b"old"


def test_swap_to_a_taken_name_never_overwrites_the_other_work(q):
    """新名字撞上同目录另一部作品时顺延 (2)，绝不覆盖别人的包。"""
    other = q["tmp"] / "别部作品.zip"
    other.write_bytes(b"keep")
    refswap.swap_or_queue(q["old"], q["new"], q["rescue"], dest=str(other))
    assert _read(str(other)) == b"keep", "同目录另一部作品不能被覆盖"
    assert _read(str(q["tmp"] / "别部作品 (2).zip")) == b"new"


@pytest.mark.skipif(os.name != "nt", reason="同上：只有 Windows 才有文件占用")
def test_queued_swap_remembers_the_new_name(q):
    """延后落地也要记着落点：等半天换回来还是旧名字就白等了。"""
    dest = str(q["tmp"] / "新作品名.zip")
    fh = open(q["old"], "rb")
    try:
        refswap.swap_or_queue(q["old"], q["new"], q["rescue"], dest=dest)
    finally:
        fh.close()
    item, _folder = refswap._items()[0]
    assert item["dest"] == dest
    got = []
    assert refswap.try_all(lambda p, d=None, s=None: got.append((p, d))) == 1
    assert not os.path.exists(q["old"])
    assert _read(dest) == b"new"
    assert got == [(q["old"], dest)], "回调要给 (旧路径, 新路径)：收尾要清的是新路径"
