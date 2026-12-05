package com.biblioteca.reader

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import kotlin.math.abs

/* 3.7.142 从 MainActivity.kt 拆出（那里有效代码 523 行，超 500 上限 23 行）。
 * 一级三屏的 pager 与顶栏接线自成一块，与 App() 根组合无耦合。 */

/** 一级三屏序列（本地模式没有「喜爱」格，同 3.7.119）。 */
internal fun level1Tabs(): List<Screen> =
    if (localMode) listOf(Screen.Home, Screen.Resume)
    else listOf(Screen.Home, Screen.Resume, Screen.Favorites)

/**
 * 一级三屏 pager（3.7.142）。
 *
 * ## 为什么换成 pager
 *
 * 3.7.141 是"松手后把新页从侧边滑进来"的落位动效，用户判"不够连贯，要微信那种翻页"——
 * 微信的连贯来自**跟手**：手指拖到哪，两页就并排挪到哪。这件事自己拼不正，交给
 * [HorizontalPager] 做：它自带双页同屏、边界回弹、翻页落位动画。
 *
 * 手势不走 pager 自己的 scrollable（`userScrollEnabled = false`）：那条路的横向 slop
 * 与内层竖向列表的 slop 是同尺寸竞争，斜着滑会被列表先抢走。改由 [levelSwipe] 判定
 * 横向意图后把位移喂给 pager，倾斜容差因此可以放宽（用户需求①）。
 *
 * ## 顶栏为什么在 pager 外面
 *
 * 用户需求③：切换一级界面时搜索栏不该跟着切。搜索栏（含 📮/📵/⋯）放 pager 之上的
 * [Level1TopBar]，只随当前 tab 换占位描述；📮 的出现/消失仍走 3.7.123 的 ToolbarSlot
 * （fadeIn + expandHorizontally，APP 内既有动效）。
 */
@Composable
internal fun Level1Pager(s: AppState, tabs: List<Screen>, idx: Int) {
    val pager = rememberPagerState(initialPage = idx) { tabs.size }
    val scope = rememberCoroutineScope()
    // 3.7.146 修「点击跨两页后卡在中间页/中缝」——改成**单向数据流**，不再双向回写：
    //
    //   * 状态只由三个来源改：点底部胶囊、从二级页返回、手势翻页落定（levelSwipe 的 onSettled）；
    //   * pager 只是跟随者：idx 一变就滚过去，不做"pager 落定 → 回写 state"。
    //
    // 原来的写法读 pager.currentPage/settledPage 回写 state：跨两页跳转（喜爱→书库要经过续读）
    // 时途经的中间页会被当成"用户翻到了续读"，state 被改成续读；另一条 effect 又因为
    // isScrollInProgress/已对齐而跳过纠正，两条协程互相取消，最后停在续读页或两页之间的缝里。
    LaunchedEffect(idx, tabs.size) {
        val aligned = pager.currentPage == idx && abs(pager.currentPageOffsetFraction) < 0.01f
        if (!aligned) pager.animateScrollToPage(idx)
    }
    Column(Modifier.fillMaxSize()) {
        Level1TopBar(level1Key(tabs[idx])) { s.requireOnline { s.nav(Screen.Inbox) } }
        HorizontalPager(state = pager, userScrollEnabled = false, beyondViewportPageCount = 1,
            key = { page -> level1Key(tabs[page]) },
            modifier = Modifier.fillMaxSize().levelSwipe(pager, scope, onSettled = { page ->
                // 手势翻页落定后才写回状态（拖动途中 pager 会途经中间页，不能当作用户意图）
                val sc = tabs.getOrNull(page) ?: return@levelSwipe
                if (s.navStack.size <= 1 && s.screen != sc) { level1ClearSearch(); s.goTab(sc) }
            })) { page ->
            Level1Page(s, tabs[page])
        }
    }
}

