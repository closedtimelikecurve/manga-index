# -*- coding: utf-8 -*-
"""「水印检测结论 → 含水印分区标签」同步的回归测试（3.9.16 报障）。

用户原话：「同人分区里的含水印组，在作品实现换源替换成功去除水印后，没能将作品移出组外」。

根因：分区是 `work_tags` 里 `original='含水印'` 标签聚合出来的，而标签原本只有离线脚本
`scripts/wm_zone.py` 会写。在线换源只让 `services/watermark` 摘掉了卡片角标
（结果表里那行被删），标签没人动，作品就一直留在分区里。

本文件钉住四件事：
  1. 检出命中 → 标签挂上；2. 结论变成干净 → 标签摘掉；
  3. 干净且本来没记录 → 不碰 DB（增量路径别制造无谓写入）；
  4. 换源收尾（after_replace）会**先摘标签**，不等后台重测。
"""
import os
import time

from services import refsettle
from services import watermark as wm
from services import watermark_zone as wz

from _originals_helpers import KEY, _has_original, _seed, lib_env  # noqa: F401  (fixture)


def _work_path(root):
    """`_seed` 那部作品的磁盘路径（works.path 里存的就是它）。"""
    return os.path.join(str(root), "社团A (画师甲)",
                        "[社团A (画师甲)] 某作品 (Fate_Grand_Order).zip")


def _iso(tmp_path, monkeypatch):
    """结果表隔离 + 不让 `refresh()` 去踢真实重扫（它只影响界面缓存，与本测无关）。"""
    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "watermark.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0, "gen": 0, "mt": {}})
    monkeypatch.setattr(wz, "refresh", lambda: None)


def test_hit_attaches_zone_label(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """检出带水印 → 作品挂进「含水印」分区（以前只有离线脚本会做，现在入库即挂）。"""
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    assert not _has_original(KEY, wm.ZONE)
    wm._record(_work_path(lib_env), "white", "jmcomic")
    assert _has_original(KEY, wm.ZONE), "检出带水印却没有挂进分区"


def test_clean_detach_zone_label(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """结论从"有"变"没有"→ 标签必须跟着摘（换源换成干净包的核心路径）。"""
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    path = _work_path(lib_env)
    wm._record(path, "white", "jmcomic")
    assert _has_original(KEY, wm.ZONE)
    wm._record(path, "", "")                       # 换成干净包后的重测结论
    assert not _has_original(KEY, wm.ZONE), "已换干净却仍留在「含水印」分区"
    assert wm.has(path) is False


def test_clean_without_record_leaves_db_alone(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """干净且表里本来没记录 → 不写结果表、也不碰分区（避免每部新作品都动一次 DB）。"""
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    wm._record(_work_path(lib_env), "", "")
    assert not _has_original(KEY, wm.ZONE)
    assert not os.path.exists(str(tmp_path / "watermark.json")), "干净作品不该产生结果表"


def test_same_verdict_twice_does_not_toggle(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """重复检出同一个结论：标签不该被摘了又挂（否则分区会随每次重测抖动）。"""
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    path = _work_path(lib_env)
    wm._record(path, "white", "jmcomic")
    wm._record(path, "banner", "18comic")          # 换了一种水印，仍是"有"
    assert _has_original(KEY, wm.ZONE), "仍带水印却被摘出分区"


def test_path_outside_library_is_ignored(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """外部库 / 收件箱的包不在 works 表里 —— 检测照常，挂标签时静默跳过。"""
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    outsider = str(tmp_path / "extlib" / "外部库作品.zip")
    assert wz.sync(outsider, True) == ""
    assert not _has_original(KEY, wm.ZONE)


def test_refresh_throttles_rescan_storm(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """连着改几十部标签 → 索引失效要**合并**，不能一部踢一轮全库重扫。

    `_lib_touch()` 会踢一轮全库重扫（几千部、几十秒）。重测 60 部、其中十几部结论
    由"有"变"没有"，旧实现就是十几轮重扫首尾相接——用户看到的是"换源之后面板一直在
    扫、进分区数据反复跳"。窗口内的改动攒成一次补发。
    """
    # 不用 `_iso`：它会把 `refresh` 整个打桩掉，而这个用例测的正是 refresh 本身
    monkeypatch.setattr(wm, "STATE_FILE", str(tmp_path / "watermark.json"))
    monkeypatch.setattr(wm, "_CACHE", {"stamp": 0.0, "map": {}, "checked": 0.0, "gen": 0, "mt": {}})
    monkeypatch.setattr(wz, "_TH", {"at": 0.0, "timer": None, "dirty": False})
    monkeypatch.setattr(wz, "_THROTTLE", 0.15)
    calls = []
    monkeypatch.setattr(wz, "_kick_index", lambda: calls.append(1))
    for _ in range(20):
        wz.refresh()
    assert len(calls) == 1, "20 次改动只该踢 1 次（第一次立即，其余合并）"
    time.sleep(0.5)
    assert len(calls) == 2, "窗口内攒下的改动要在窗口结束时补一次"


def test_after_replace_drops_label_before_rescan(lib_env, tmp_path, monkeypatch):  # noqa: F811
    """换源收尾：**先摘标签**再排重测。

    顺序是硬要求——先 submit 后摘的话，重测命中把标签刚挂上就可能被这一下摘掉，
    结果是"角标还在、分区里却没有"。
    """
    _seed(lib_env)
    _iso(tmp_path, monkeypatch)
    path = _work_path(lib_env)
    wm._record(path, "white", "jmcomic")
    assert _has_original(KEY, wm.ZONE)

    order = []
    monkeypatch.setattr(wz, "drop", lambda p: order.append("drop") or "")
    monkeypatch.setattr(wm, "submit", lambda paths, reason="": order.append("submit") or 0)
    monkeypatch.setattr(refsettle, "_move_old_facts", lambda old, new: None)
    monkeypatch.setattr(refsettle, "_refresh_main_index", lambda new: None)
    refsettle.after_replace(path, path, "main")

    assert order[:2] == ["drop", "submit"], "替换收尾必须先摘分区标签、后排水印重测"
