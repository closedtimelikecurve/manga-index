package com.biblioteca.reader

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.activity.BackEventCompat
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.pager.PagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlin.math.abs

/**
 * 手势接线（3.7.99 建立，3.6.152 按用户修正重划边界）。
 *
 * 3.6.152 第一稿把整幅屏幕横滑**全删**了（用户当时说"中央屏幕手势不实用"）；
 * 随后用户修正：「那个将抽屉收回的中央手势值得保留，那个唤起抽屉的中央手势不必留了」。
 * 于是现在的边界是：
 * * **唤起抽屉**：没有手势，只走顶栏「⋯」——屏幕中间的左滑不再被拦；
 * * **收回抽屉**：保留。抽屉开着时向右滑 = 把抽屉推回去，与抽屉从右侧滑出的方向一致。
 *
 * 实现上仍由 `MainActivity.dispatchTouchEvent` 在子树之前拿 MotionEvent（Compose 父层
 * 抢不过 `LazyVerticalGrid` 的滚动与 `PullToRefreshBox` 的嵌套滚动，3.7.95~3.7.97 三次实测），
 * 但**只在抽屉开着时**（[closeArmed]）才跟踪，其余时间一律透传，不跟任何子节点抢触摸。
 *
 * 系统返回另走一条路：[BackSwipeBridge] 用 `BackEventCompat.swipeEdge` 判方向——
 * 右边缘开抽屉、左边缘返回、一级页退出。
 */
object SwipeNav {
    /** 抽屉是否开着。**只有**此时 Activity 层才跟踪横滑（其余界面直接透传）。 */
    @Volatile
    var closeArmed: Boolean = false

    /** 抽屉开着时向右滑 → 收回抽屉。 */
    @Volatile
    var onSwipeRightClose: () -> Unit = {}

    /** 触发阈值：48dp。远大于系统 touch slop，竖滑不会误触。 */
    const val THRESHOLD_DP: Float = 48f

    /** 抢位阈值：14dp（3.7.141）。比子层横向 slop（~8dp）大：
     *  大到不会去抢推荐区/横滚行的横向滚动，小到赶在竖向滚动起手之前把横向意图定下来。 */
    const val CLAIM_DP: Float = 14f

    /** 横向意图的倾斜容差（3.7.142）：|dx| 只要压过 |dy| 的 0.6 倍就算横向。
     *  3.7.140/3.7.141 是 1.2（要"横得比竖多两成"），斜着划常常翻不动——用户要求放宽。 */
    const val TILT: Float = 0.6f

    /** 甩的速度阈值：px/ms。600px 屏宽 160ms 划完约 3.75，0.8 约等于"0.8 屏宽/秒"。 */
    const val FLING_PX_PER_MS: Float = 0.8f

    /** 最近一次返回来自哪条边（由 [BackSwipeBridge] 写入，`handleOnBackPressed` 消费）。 */
    const val EDGE_UNKNOWN = 0
    const val EDGE_LEFT = 1
    const val EDGE_RIGHT = 2
    @Volatile
    var backEdge: Int = EDGE_UNKNOWN
}

/**
 * 返回手势/返回键的桥接：区分左右边缘。
 *
 * * **右边缘左滑**（`EDGE_RIGHT`）→ 开抽屉（用户明确要这个方向）；
 * * **左边缘右滑**（`EDGE_LEFT`）→ 就是系统的"返回"：有上一级就回去，一级页**直接退出应用**
 *   （用户 3.7.100 明确要求：一级界面左边缘右滑应当退出，而不是什么都不做——
 *   这正是 Android 的标准语义，先前为了防误触改成"不动作"，反而让返回手势失灵）；
 * * **拿不到方向**（硬件/导航栏返回键、或 Android 13 以下没有 predictive back）→ 开抽屉，
 *   与 3.7.99 行为一致（按键返回开抽屉是用户已接受的行为，不跟着边缘一起退出）。
 *
 * 注意注册时机：[DisposableEffect] 在 `content()` 之前执行，所以 `AppDrawer` 里那个
 * `BackHandler(enabled = appDrawerOpen)` 会后注册、优先级更高——抽屉开着时返回先关抽屉。
 */
@Composable
internal fun BackSwipeBridge(s: AppState, enabled: Boolean) {
    val owner = LocalOnBackPressedDispatcherOwner.current ?: return
    val activity = LocalContext.current.findActivity()
    val cb = remember(owner, activity) {
        object : OnBackPressedCallback(false) {
            override fun handleOnBackStarted(backEvent: BackEventCompat) {
                SwipeNav.backEdge = when (backEvent.swipeEdge) {
                    BackEventCompat.EDGE_LEFT -> SwipeNav.EDGE_LEFT
                    BackEventCompat.EDGE_RIGHT -> SwipeNav.EDGE_RIGHT
                    else -> SwipeNav.EDGE_UNKNOWN
                }
            }

            override fun handleOnBackPressed() {
                val edge = SwipeNav.backEdge
                SwipeNav.backEdge = SwipeNav.EDGE_UNKNOWN
                if (edge == SwipeNav.EDGE_LEFT) {
                    // 左边缘右滑 = 系统"返回"：有上一级就回去，一级页退出应用
                    if (s.navStack.size > 1) s.back() else activity?.finish()
                } else {
                    appDrawerOpen = true                   // 右边缘 / 返回键：开抽屉
                }
            }
        }
    }
    SideEffect { cb.isEnabled = enabled }
    DisposableEffect(owner) {
        owner.onBackPressedDispatcher.addCallback(cb)
        onDispose { cb.remove() }
    }
}

/** 从 Compose 的 Context 找宿主 Activity（中间可能套着 ContextThemeWrapper 等，要逐层剥）。 */
private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

/**
 * 一级三屏跟手翻页（3.7.142 重做；前身是 3.7.140/3.7.141 的"落位动效"）。
 *
 * ## 为什么手势不交给 pager 自己的 scrollable
 *
 * 一级屏里到处是竖向 `LazyGrid`、横向 `LazyRow` 与 `horizontalScroll` 行。让 pager 用
 * 自己的 scrollable 接手势时，横向 slop 与内层竖向列表的 slop 是同一尺寸在赛跑：
 * 拇指带一点上下抖动，列表先过它的 8dp 竖向 slop 就把滑动 consume 了，pager 再也拿不到
 * （3.7.140 的"子层消费过就让路"就是这么失效的，真机日志里第 1 个 MOVE 就 taken=true）。
 *
 * 所以 pager 用 `userScrollEnabled = false`，由本函数判意图、把位移喂给它：
 * * **抢位**：横向占优（[SwipeNav.TILT]）且过 [SwipeNav.CLAIM_DP] 就先 consume，
 *   内层滚动因此起不来；
 * * **让路**：抢位之前只要子层已经消费（横滚行 / 品牌卡 / 竖滚），一律放弃——
 *   "避开推荐区"靠的仍是这条，不按坐标猜区域；
 * * **喂位移**：`dispatchRawDelta` 直接驱动 pager，两页并排跟手移动；
 * * **落位**：松手时先看甩的速度、再看已经拖出去多少，交给 `animateScrollToPage`。
 *
 * 倾斜容差从 1.2 降到 0.6（用户需求①）：斜着划也能翻，只要横向分量还占优势。
 */
fun Modifier.levelSwipe(pager: PagerState, scope: CoroutineScope,
                        onSettled: (Int) -> Unit): Modifier =
    this.pointerInput(pager) {
    val claim = SwipeNav.CLAIM_DP.dp.toPx()
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        var claimed = false
        var dropJump = false                          // 抢到手势那一帧：掐掉正在跑的程序跳页动画
        var dx = 0f
        var lastX = down.position.x
        var lastT = down.uptimeMillis
        var vx = 0f                                   // px/ms，正 = 手指向右
        do {
            val ev = awaitPointerEvent()
            val ch = ev.changes.firstOrNull { it.id == down.id } ?: break
            dx = ch.position.x - down.position.x
            val dy = ch.position.y - down.position.y
            if (!claimed) {
                // 子层先起手（推荐区横滚 / 品牌卡 / 竖向列表）→ 让路
                if (ch.isConsumed) break
                claimed = !appDrawerOpen && abs(dx) >= claim && abs(dx) > abs(dy) * SwipeNav.TILT
                dropJump = claimed
            }
            if (dropJump) {
                // 3.7.146：点胶囊触发的 animateScrollToPage 可能还在跑，与手势位移叠加会停在缝里。
                // pager.scroll{} 以同优先级接管 mutator，会把那个动画取消掉（只做一次）。
                dropJump = false
                scope.launch { pager.scroll { } }
            }
            if (claimed) {
                val step = ch.position.x - lastX
                if (step != 0f) {
                    pager.dispatchRawDelta(-step)     // 手指左移 = 页面前进
                    val dt = (ch.uptimeMillis - lastT).coerceAtLeast(1L)
                    vx = vx * 0.7f + (step / dt) * 0.3f
                }
                ch.consume()                          // 压住内层，竖向滚动不再起手
                lastX = ch.position.x
                lastT = ch.uptimeMillis
            }
        } while (ch.pressed)
        if (claimed) {
            val target = settleTarget(pager, vx)
            // 落定后才回调（拖动途中 pager 会途经中间页，不能当作用户意图）
            scope.launch { pager.animateScrollToPage(target); onSettled(pager.currentPage) }
        }
    }
}

/**
 * 松手落点：先认"甩"（速度过阈值就按方向翻），再认"拖到哪"（过半才翻），都不是就回弹。
 * [PagerState.currentPageOffsetFraction] 为正表示已越过当前页中线、朝下一页偏。
 * 只算目标、不动画——动画与"写回状态"由调用方按顺序做（3.7.146 单向数据流）。
 */
private fun settleTarget(pager: PagerState, vx: Float): Int {
    val frac = pager.currentPageOffsetFraction
    val dir = when {
        abs(vx) > SwipeNav.FLING_PX_PER_MS -> if (vx < 0) 1 else -1
        frac > 0.16f -> 1
        frac < -0.16f -> -1
        else -> 0
    }
    return (pager.currentPage + dir).coerceIn(0, (pager.pageCount - 1).coerceAtLeast(0))
}
