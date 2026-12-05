# -*- coding: utf-8 -*-
"""工具栏下载图标的相位语义（APP 3.9.10 / 面板 3.9.13）。

来源是两次用户报障：
1. 「明明下载任务还在进行中，我点击后退出就消失了」——图标在任务进行中被点一次就永久
   收起，用户再也找不到进度入口；
2. 「你给的图标接口里根本没有监控面板」——换源任务点图标时借用了搜索任务的回跳参数
   （只有搜索任务才更新它），结果跳进一张**空白搜索页**：既没有换源看板，也不知道换到
   哪一步了。

Kotlin 侧没有单测框架，这里守的是"语义写死在源码里的那几行"：改坏了这几句，
两条报障都会原样复发。
"""
import os

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KT_DIR = os.path.join(PROG_DIR, "android", "app", "src", "main", "java",
                      "com", "biblioteca", "reader")


def _kt(name):
    return open(os.path.join(KT_DIR, name + ".kt"), encoding="utf-8").read()


def test_badge_stays_visible_while_downloading():
    """进行中常驻可见；"点开即收起"只属于完成态。

    旧写法 `(running || finished) && !seen` 把两者混在一起：`markSeen()` 一置 seen，
    正在下载的图标也一并消失，而 `apply()` 只在新任务开始时复位——整轮下载都看不到入口。
    """
    src = _kt("DownloadHub")
    assert "val visible: Boolean get() = running || (finished && !seen)" in src, \
        "进行中的图标必须一直可见，不能因为点过一次就收起"
    assert "fun markSeen() {\n        if (running) return" in src, \
        "任务在跑时 markSeen() 必须直接返回，否则进度入口被点掉"


def test_refetch_badge_opens_that_work_not_a_blank_search_page():
    """换源图标跳的是"这一部"的换源页（rg/rw 都要带），不是空白搜索页。"""
    src = _kt("DownloadHub")
    assert "refetchRoute" in src, "换源需要自己的回跳参数"
    assert 'Screen.Probe("author", it.term, "wnacg", it.group, it.work, monitorOnly = true)' in src, \
        "回跳必须带 rg/rw：不带就只剩一张没有看板的搜索页"
    assert "DownloadHub.Kind.REFETCH ->" in src and "refetchRoute" in src.split(
        "DownloadHub.Kind.REFETCH ->")[1][:200], "点图标要按 REFETCH 分支走 refetchRoute"


def test_refetch_snapshot_carries_group_and_work():
    """快照不带 group/work 就没法构造回跳地址（服务端一直有这三个字段）。"""
    src = _kt("ApiExtLib")
    assert "val group: String = \"\", val work: String = \"\", val term: String = \"\"" in src
    assert 'j.optString("group"), j.optString("work"), j.optString("term")' in src


def test_probe_page_resumes_the_running_refetch():
    """从图标跳到换源页时要把服务端那一轮任务接上看板（否则页面空着）。"""
    src = _kt("ProbeReplace")
    assert "internal suspend fun probeReplaceResume" in src
    assert "if (st.group != s.rg) return" in src, "服务端只有一个任务槽，要确认是这一部"


def test_badge_target_page_has_no_search_bar():
    """**报障正题**：从下载图标进来的是纯监控页，不该摆搜索栏。

    用户是来看这一轮跑到哪一步的，搜索框只会让人以为"还要再搜一次"。
    看板要留（否则又变成"没有监控面板"），站点 chips / 词条框 / 底栏动作都收掉。
    """
    src = _kt("DownloadHub")
    assert "monitorOnly = true" in src, "图标跳转要声明这是纯监控页"
    scr = _kt("ProbeScreen")
    assert "monitorOnly: Boolean = false" in scr
    assert "if (!monitorOnly)" in scr, "搜索栏与底栏都要受监控模式控制"
    assert "if (ps.rg.isNotEmpty()) ProbeReplaceBanner(ps, onBack)" in scr, \
        "换源看板要在搜索栏外面，监控模式下仍然显示"
