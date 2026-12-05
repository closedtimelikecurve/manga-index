package com.biblioteca.reader

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch

/* ================================================================
   3.7.131 模式切换的两段式换页动效（真机 atrace 实测驱动的设计）：
   切换时的内容换血是一帧 ~120ms 的大重组（未追踪的重组 + 首次 measure/draw），
   若在旧内容还挂着时换血，动画会在那一帧整体冻结（用户感知的"顿挫"）。
   现在改为：旧内容先滑出屏（纯 graphicsLayer 绘制层，零重组）→ **换血帧落在
   已滑空的区域**（冻结无人看见）→ 新内容从另一侧滑入。全程有运动、无冻结。

   grid / recs 是单例 Animatable：HomeGrid 的每个条目与每日推荐行在 graphicsLayer
   的绘制 lambda 里读它们——动画逐帧只走绘制层，零重组。
   scope 由 App() 注入（rememberCoroutineScope 带组合帧时钟；自建 scope 没有时钟，
   animateTo 会挂死——3.7.126 踩过）。
   ================================================================ */
internal object HomeFx {
    val grid = Animatable(0f)   // 分区流横向位移（屏宽比例，0=落位）
    val recs = Animatable(0f)   // 每日推荐纵向位移（行高比例）

    /** App() 注入带帧时钟的组合作用域。 */
    var scope: CoroutineScope? = null

    /** 两段式换页：滑出（180ms）→ midpoint（数据换血，重活落在滑空区）→ 滑入（450ms）。 */
    fun transition(toLocal: Boolean, midpoint: () -> Unit) {
        val sc = scope ?: run { midpoint(); return }
        val outX = if (toLocal) -1f else 1f     // 旧内容滑出方向与英雄卡滑动同向
        val inX = if (toLocal) 1f else -1f
        val outY = if (toLocal) -1f else 1f     // 推荐行纵向：进本地向上出、向下入
        val inY = if (toLocal) 1f else -1f
        sc.launch {
            try {
                joinAll(
                    sc.launchTo(grid, outX, 180),
                    sc.launchTo(recs, outY, 180),
                )
                midpoint()
                grid.snapTo(inX)
                recs.snapTo(inY)
                joinAll(
                    sc.launchTo(grid, 0f, 450),
                    sc.launchTo(recs, 0f, 450),
                )
            } catch (e: Exception) {
                grid.snapTo(0f); recs.snapTo(0f)   // 动画链任何异常都复位位移，内容不许悬空
            }
        }
    }

    /** 3.7.132 镶边色渐变（App() 调用）：动 TINT 对——排序条/每日推荐/顶栏/英雄卡/
     *  底部胶囊等全部可见镶边逐帧连续变色；唯一瞬切的是滑动中的网格卡片内部徽标。 */
    @androidx.compose.runtime.Composable
    fun TintTransition(localMode: Boolean) {
        androidx.compose.runtime.LaunchedEffect(localMode) {
            val target = ThemePrefs.pairFor(localMode)
            val s1 = ACCENT_TINT; val s2 = ACCENT2_TINT
            androidx.compose.animation.core.animate(
                initialValue = 0f, targetValue = 1f,
                animationSpec = androidx.compose.animation.core.tween(
                    600, easing = FastOutSlowInEasing)) { v, _ ->
                ACCENT_TINT = androidx.compose.ui.graphics.lerp(s1, target.accent, v)
                ACCENT2_TINT = androidx.compose.ui.graphics.lerp(s2, target.accent2, v)
            }
        }
    }

    private fun CoroutineScope.launchTo(
        anim: Animatable<Float, androidx.compose.animation.core.AnimationVector1D>,
        target: Float, ms: Int
    ) = launch {
        anim.animateTo(target, tween(ms, easing = FastOutSlowInEasing))
    }
}
