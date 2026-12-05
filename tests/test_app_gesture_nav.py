# -*- coding: utf-8 -*-
"""APP 手势边界（定稿返回分流；重划横滑边界）。

## 历史
* ~三版 Compose 父层手势全部实测失败（子节点 consume 后父层等不到 slop）。
* 改到 `MainActivity.dispatchTouchEvent`，但停用信号被一长串 UI 状态连坐。
* 稳定，但**左边缘右滑也开抽屉**（两侧系统返回被一刀切）；用
  `BackEventCompat.swipeEdge` 分流修好。
* ****：用户先说「中央屏幕手势不实用，删掉」，随即修正——
  「那个将抽屉收回的中央手势值得保留，那个唤起抽屉的中央手势不必留了」。

## 现在的三条边界
1. **唤起抽屉没有手势**：整幅屏幕的左滑不再被拦，入口只有顶栏「⋯」（`onSwipeLeft` 不存在）。
2. **收回抽屉保留手势**：抽屉开着时右滑 → 收回。只在这个状态下拦 MotionEvent
   （`SwipeNav.closeArmed`），其余界面一律透传，绝不与 `LazyVerticalGrid` /
   `PullToRefreshBox` 抢触摸。
3. **返回分流不变**：右边缘开抽屉、左边缘返回、一级页退出；predictive back 必须开启。
"""
import os
import re

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KT_DIR = os.path.join(PROG_DIR, "android", "app", "src", "main", "java", "com", "biblioteca", "reader")


def _kt_code(name):
    with open(os.path.join(KT_DIR, name + ".kt"), encoding="utf-8") as f:
        src = f.read()
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)//[^\n]*$", "", src)


def _dispatch_body(main):
    """截出 dispatchTouchEvent 的函数体。"""
    body = main[main.index("override fun dispatchTouchEvent("):]
    return body[:body.index("\n    }")]


def test_open_drawer_center_swipe_is_gone():
    """用户 唤起抽屉的中央手势不必留——连开关都不该存在。"""
    nav = _kt_code("GestureNav")
    assert "onSwipeLeft" not in nav, "SwipeNav 还留着「左滑唤起抽屉」的回调"
    main = _kt_code("MainActivity")
    assert "SwipeNav.onSwipeLeft" not in main, "Activity 层还在把左滑接到唤起抽屉上"
    body = _dispatch_body(main)
    assert "appDrawerOpen = true" not in body, "横滑还在开抽屉（用户明确只要「收回」这一条）"
    assert "detectHorizontalDragGestures" not in nav, "又回到 Compose 手势检测（会被子节点吞）"


def test_close_drawer_swipe_is_kept_and_only_armed_when_open():
    """收回抽屉的手势保留：只在抽屉开着时拦触摸，且只认「向右滑」。"""
    main = _kt_code("MainActivity")
    body = _dispatch_body(main)
    head = body[:body.index("when (")]
    assert "if (!SwipeNav.closeArmed) return super.dispatchTouchEvent(ev)" in head, \
        "横滑没有按「抽屉是否开着」收窄，会跟子节点抢触摸"
    assert "SwipeNav.onSwipeRightClose()" in body, "抽屉右滑收回没有接线"
    assert "ACTION_CANCEL" in body and body.index("ACTION_CANCEL") < body.index("onSwipeRightClose"), \
        "触发收回前必须先给子层发 CANCEL（否则滑完顺手点到底下的卡）"
    assert "dx >= limit" in body and "* 1.5" in body, "缺少「向右 + 横向占优」判定"
    assert "SwipeNav.THRESHOLD_DP" in body, "缺少触发阈值"
    frame = main[main.index("fun AppGestureFrame"):]
    frame = frame[:frame.index("Box(Modifier.fillMaxSize())")]
    assert "SwipeNav.closeArmed = appDrawerOpen" in frame, "没有把抽屉开合状态同步给 SwipeNav"
    assert "SwipeNav.onSwipeRightClose = { appDrawerOpen = false }" in frame, "右滑收回的目标不是关抽屉"


def test_back_gesture_edge_is_distinguished():
    """左边缘右滑是系统「返回」，一级界面应当退出应用；右边缘仍开抽屉。"""
    nav = _kt_code("GestureNav")
    assert "BackEventCompat" in nav, "拿不到返回手势的方向（swipeEdge）"
    assert "handleOnBackStarted" in nav, "没有在返回手势开始时记录方向"
    assert "BackEventCompat.EDGE_LEFT" in nav and "BackEventCompat.EDGE_RIGHT" in nav, \
        "没有区分左右边缘"
    body = nav.split("override fun handleOnBackPressed()")[1]
    left = body.split("if (edge == SwipeNav.EDGE_LEFT)")[1].split("} else {")[0]
    assert "s.back()" in left, "左边缘右滑在有上一级时没有返回"
    assert "finish()" in left, "一级界面左边缘右滑没有退出应用（用户明确要求退出）"
    assert "appDrawerOpen" not in left, "左边缘右滑还在开抽屉（用户明确说这是坏消息）"
    right = body.split("} else {")[1]
    assert "appDrawerOpen = true" in right, "右边缘左滑没有开抽屉"
    assert "OnBackPressedCallback" in nav, "没有自己注册返回回调（Compose 的 BackHandler 拿不到 edge）"


def test_back_key_still_opens_drawer_and_never_exits():
    """返回键（拿不到方向，EDGE_UNKNOWN）仍是开抽屉——只有边缘手势才退出。"""
    main = _kt_code("MainActivity")
    nav = _kt_code("GestureNav")
    assert "backArmed" not in main, "又回到\"第二次返回退出\"（用户明确不要）"
    body = nav.split("override fun handleOnBackPressed()")[1]
    key_path = body.split("} else {")[1]
    assert "appDrawerOpen = true" in key_path, "返回键没有开抽屉"
    assert "finish()" not in key_path, "返回键把应用退掉了（不该和边缘手势一起退）"
    frame = main.split("fun AppGestureFrame")[1].split("fun AppContent")[0]
    assert "BackSwipeBridge(s," in frame, "返回手势没有接到分流桥上"


def test_manifest_enables_predictive_back():
    """`handleOnBackStarted` 只在 predictive back 启用时回调，否则左右分流退化成「两侧都开抽屉」。"""
    xml = open(os.path.join(PROG_DIR, "android", "app", "src", "main", "AndroidManifest.xml"),
               encoding="utf-8").read()
    assert 'android:enableOnBackInvokedCallback="true"' in xml, \
        "清单里没有开启 predictive back（拿不到 swipeEdge）"

# ---------------- 3.7.142：一级三屏跟手翻页（pager 驱动 + 顶栏固定） ----------------

def _gesture_src():
    return _kt_code("GestureNav")


def _pager_src():
    """3.7.142：pager 与顶栏接线从 MainActivity 拆到 Level1Pager.kt（原文件超 500 行预算）。"""
    return _kt_code("Level1Pager")


def test_level_swipe_claims_before_child_slop():
    """抢位判据仍在，且子层让路排在抢位之前——否则推荐区/横滚行会被抢走。

    3.7.142 只是把手势的落点从"落位动效"换成"喂 pager"，这条边界不能丢。
    """
    nav = _gesture_src()
    claim = float(re.search(r"const val CLAIM_DP: Float = ([\d.]+)f", nav).group(1))
    body = nav[nav.index("fun Modifier.levelSwipe("):]
    assert claim > 8, f"抢位阈值 {claim}dp 必须大于子层 slop(~8dp)"
    assert "if (ch.isConsumed) break" in body, "子层已消费时没有让路（推荐区会滑不动）"
    assert body.index("if (ch.isConsumed) break") < body.index("claimed = !appDrawerOpen"),         "让路判定排在抢位之后，推荐区/横滚行会被抢走"
    assert "ch.consume()" in body, "抢到之后没有 consume，内层滚动仍会起手"
    assert "abs(dx) >= claim" in body, "抢位判据里没有横向位移门槛"
    assert "abs(dy) * SwipeNav.TILT" in body, "抢位判据里没有倾斜容差"


def test_tilt_is_loosened():
    """用户需求①：增大允许横向翻页的倾斜度 —— |dx| 只需压过 |dy| 的 TILT 倍。

    3.7.140/3.7.141 是 1.2（横得比竖多两成才算），斜着划翻不动；现在必须明显放宽。
    """
    nav = _gesture_src()
    tilt = float(re.search(r"const val TILT: Float = ([\d.]+)f", nav).group(1))
    assert 0.3 <= tilt <= 0.8, f"倾斜容差 {tilt} 没有放宽到斜着划也能翻的程度"
    assert "abs(dy) * SwipeNav.TILT" in nav, "TILT 常量没被抢位判据用上（改了也没生效）"


def test_level_swipe_feeds_pager_and_settles():
    """跟手翻页：位移要实时喂给 pager（不是松手后才播动画），松手再落位。"""
    nav = _gesture_src()
    body = nav[nav.index("fun Modifier.levelSwipe("):]
    assert "pager.dispatchRawDelta(-step)" in body, "没有把手指位移实时喂给 pager（等于不跟手）"
    assert "settleTarget(pager, vx)" in body, "松手后没有算落点"
    assert "pager.animateScrollToPage(target)" in body, "落位没有走 pager 自己的翻页动画"
    settle = nav[nav.index("private fun settleTarget("):]
    assert "coerceIn(0," in settle, "落点没有夹在首页/末页之间（到边界会越界）"
    assert "FLING_PX_PER_MS" in settle, "落点没有认甩的速度"


def test_pager_only_exists_on_level1():
    """pager 只在"一级 + 空返回栈"时存在：二级页（阅读器翻页等）永远抢不到横向手势。"""
    main = _kt_code("MainActivity")
    content = main[main.index("fun AppContent("):]
    content = content[:content.index("AppBottomCapsule(")]
    assert "if (s.navStack.size <= 1 && idx >= 0) Level1Pager(s, tabs, idx) else AppScreenHost(s)"         in content, "pager 没有卡在一级空返回栈"
    pager = _pager_src()
    assert "userScrollEnabled = false" in pager,         "pager 自己接手势会与内层竖向列表抢 slop（斜滑翻不动），必须关掉"
    assert "levelSwipe(pager, scope" in pager, "自定义手势没接到 pager 上"
    assert "if (localMode) listOf(Screen.Home, Screen.Resume)" in pager,         "本地模式没有收缩成两页（会多出一页空喜爱）"


def test_top_bar_is_outside_pager():
    """用户需求③：切一级界面时搜索栏不跟着切，只换占位描述；📮 仍走既有收放动效。"""
    pager = _pager_src()
    pager = pager[:1500]      # 只看 Level1Pager 本体
    assert "Level1TopBar(" in pager and "HorizontalPager(" in pager, "顶栏与 pager 没在同一层"
    assert pager.index("Level1TopBar(") < pager.index("HorizontalPager("), \
        "顶栏被塞进 pager 里了（会跟着翻页一起平移）"

    bar = _kt_code("RegionSearchBar")
    tb = bar[bar.index("internal fun Level1TopBar("):]
    assert '"resume" ->' in tb and '"favorites" ->' in tb, "占位描述没有按 tab 切换"
    assert "ToolbarSlot(!localMode) { InboxButton(onOpenInbox) }" in tb,         "收件箱没走 3.7.123 的 ToolbarSlot（APP 内既有收放动效）"

    # 三屏自己不许再画搜索栏（否则又会跟着翻页走）
    for f in ("FeaturesHome", "ResumeScreen", "FavoritesScreen"):
        src = _kt_code(f)
        assert "HomeSearchBar(" not in src and "RegionSearchBar(" not in src,             f"{f}.kt 里还留着自己的搜索栏"


def test_tab_switch_clears_search():
    """翻页落定后清掉上一页的搜索词：否则从首页搜完切到续读，续读会被过滤空。"""
    pager = _pager_src()
    assert "level1ClearSearch()" in pager, "切页没有清搜索词"
    assert "s.goTab(sc)" in pager, "pager 落定没有回写导航状态"


def test_pager_state_has_no_feedback_loop():
    """3.7.146 真机 bug 回归守卫：state 与 pager 只许单向。

    现象（用户报）：从喜爱页点底部胶囊到书库，会卡在中间的续读页或两页之间的缝里。
    成因：旧实现用 `snapshotFlow { pager.currentPage }` 把"pager 翻到哪页"回写 state。
    跨两页的程序跳转（喜爱→书库要途经续读）会把途经的中间页当成用户意图、state 被改成
    续读；另一条 effect 又因为 isScrollInProgress / 已对齐而跳过纠正，两条协程互相取消，
    于是停在续读或半页处。旧版真机 6 次里复现 2 次，改成单向流后 6/6 精确落位。
    """
    pager = _pager_src()
    assert "snapshotFlow" not in pager, "pager 又在回写 state（会重新引入互相打断）"
    assert "pager.settledPage) {" not in pager or "collect" not in pager, \
        "还有从 pager 收集页号回写 state 的路径"
    # 对齐判据必须看"页号 + 偏移"，只看页号会漏掉停在半页的情形
    assert "abs(pager.currentPageOffsetFraction) < 0.01f" in pager, \
        "对齐判据没有考虑偏移（停在缝里会被当成已对齐，不再纠正）"

    nav = _gesture_src()
    body = nav[nav.index("fun Modifier.levelSwipe("):]
    assert "onSettled" in body, "手势落定没有回调（state 就没人写回了）"
    assert body.index("animateScrollToPage(target)") < body.index("onSettled(pager.currentPage)"), \
        "回调排在动画之前（拖动还没落定就写 state，等于把中间页当意图）"
