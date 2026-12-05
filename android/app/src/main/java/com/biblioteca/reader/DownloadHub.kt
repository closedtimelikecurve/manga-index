package com.biblioteca.reader

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/* ==========================================================================
   3.9.11 下载图标（工具栏，与断网图标同槽位、同进出动效）

   用户要求：「所有的下载任务都要有一个下载图标，不管是换源替换还是搜索下载还是
   清单下载，弹出方式跟联网失败图标相同；有任务时图标处于动态状态表示正在下载，
   下载完成时变色，点击进入查看后退出消失」。

   四类任务分属两个世界：
     * 本机作品下载 —— [DownloadManager] 的进程内队列（`items`）；
     * 清单下载 / 搜索下载 / 换源替换 —— 服务端线程在跑，APP 只是观察者
       （`/api/crawl/job?all=1`、`/api/crawl/pick/status`、`/api/extlib/refetch/status`）。
   这里做一层聚合：[downloadHubTick] 采样三路服务端状态，与本机队列一起折成
   「在跑 / 刚跑完且没人看过」两个相位，工具栏只认这两个相位，于是四类任务共用一枚图标。

   为什么"看过"要单独记（[DownloadHub.seen]）：任务结束不是立即消失，而是变色等用户来点；
   点进对应页面后收起，且**任务还在跑时点过就不再顶出来**——否则每一轮采样都会把图标
   重新亮起，用户会觉得点不掉。
   ========================================================================== */

object DownloadHub {
    /** 任务来源：决定点图标进哪一页。 */
    enum class Kind { NONE, LOCAL, CRAWL, PROBE, REFETCH }

    var running by mutableStateOf(false)
        private set
    var finished by mutableStateOf(false)
        private set
    var seen by mutableStateOf(true)
        private set
    var done by mutableStateOf(0)
        private set
    var failed by mutableStateOf(0)
        private set
    var kind by mutableStateOf(Kind.NONE)
        private set

    /** 搜索下载器的回跳参数（点图标能回到同一个词条/站点，而不是空白搜索页）。 */
    internal var probeRoute by mutableStateOf<Screen.Probe?>(null)

    /** 换源替换的回跳参数：**必须带 rg/rw**，否则进去的是一张空白搜索页，没有监控面板。 */
    internal var refetchRoute by mutableStateOf<Screen.Probe?>(null)

    /** 刚从图标跳进某个任务页（页面据此决定"要不要把这个已结束的任务摆出来"）。 */
    internal var jumpPending by mutableStateOf(false)

    private var wasRunning = false

    /** 工具栏该不该显示这枚图标。
     *
     *  3.9.14：**任务在跑时永远显示**（用户报障：任务还在下载，点一下图标进去看，
     *  退出来图标就再也没了）。"点开即收起"只属于完成态——那时用户已经看过结果了。
     */
    val visible: Boolean get() = running || (finished && !seen)

    /** 折叠一次采样。只有"开始"与"结束"两个边沿会改变可见性，中间的进度不打扰布局。 */
    fun apply(isRunning: Boolean, d: Int, f: Int, k: Kind, viewing: Boolean) {
        if (isRunning && !wasRunning) seen = false           // 新任务：重新亮起来
        if (isRunning) {
            finished = false
            kind = k
            done = d
            failed = f
        } else if (wasRunning) {
            // 结束这一轮也要收下最终成败：完成色靠 failed 区分"干净跑完"与"有失败"
            finished = true
            done = d
            failed = f
            seen = viewing                                      // 正在看对应页面就算看过
        }
        running = isRunning
        wasRunning = isRunning
    }

    /** 本机下载入队时就亮起来：等服务端那一轮采样（最长 8s）太迟钝。 */
    fun onLocalStart() {
        kind = Kind.LOCAL
        if (!wasRunning) {
            seen = false
            finished = false
        }
        running = true
        wasRunning = true
    }

    /** 点过就收起。**只在任务已经结束时生效**：还在下载就收起等于把进度面板的入口弄丢了。 */
    fun markSeen() {
        if (running) return
        seen = true
        finished = false
    }

    /** 页面消费一次"这次是从图标跳进来的"标记（只生效一次）。 */
    fun consumeJump(): Boolean = jumpPending.also { jumpPending = false }
}

/** 点图标去哪：按当前任务来源选页面；搜索下载/换源回到原词条那一页。 */
internal fun openDownloadTarget() {
    val k = DownloadHub.kind
    DownloadHub.markSeen()
    // 先打标记再导航：页面重组可能发生在 invoke 返回之前，反了就消费不到
    DownloadHub.jumpPending = k == DownloadHub.Kind.PROBE || k == DownloadHub.Kind.REFETCH
    when (k) {
        DownloadHub.Kind.CRAWL -> appNav?.invoke(Screen.Crawl)
        // 3.9.14：换源以前借用 probeRoute（只有搜索任务才更新它），结果跳进的是一张
        // **空白搜索页**——既没有换源看板，也看不出替换到哪一步了。
        DownloadHub.Kind.REFETCH ->
            appNav?.invoke(DownloadHub.refetchRoute ?: Screen.Probe("author", "", monitorOnly = true))
        DownloadHub.Kind.PROBE -> appNav?.invoke(DownloadHub.probeRoute ?: Screen.Probe("wnacg", "", monitorOnly = true))
        else -> appNav?.invoke(Screen.Downloads)
    }
}

/** 一轮采样：本机队列 + 三路服务端任务，折成 [DownloadHub] 的一个相位。 */
internal suspend fun downloadHubTick(s: AppState) {
    val local = DownloadManager.items
    val localActive = local.count { it.active }
    val (crawlN, crawlDone, crawlFailed) = runCatching {
        withContext(Dispatchers.IO) { Api.crawlRunningSummary() }
    }.getOrDefault(Triple(0, 0, 0))
    val ref = runCatching { withContext(Dispatchers.IO) { ApiExtLib.refetchStatus() } }.getOrNull()
    val pj = s.probeWatch.job
    pj?.takeIf { it.running }?.let { DownloadHub.probeRoute = Screen.Probe(it.kind, it.term, it.site, monitorOnly = true) }
    // 换源任务结束之后快照还留着（服务端保存上一轮结果），所以这里不判 running：
    // 图标变绿时点进去也要能落在**这一部**的换源页上，看到"已换成什么名字"。
    ref?.takeIf { it.group.isNotEmpty() }?.let {
        DownloadHub.refetchRoute = Screen.Probe("author", it.term, "wnacg", it.group, it.work, monitorOnly = true)
    }
    val running = localActive > 0 || crawlN > 0 || pj?.running == true || ref?.running == true
    val k = hubKind(localActive, crawlN, pj, ref)
    // 结束那一轮 k 已经回到 NONE，但计数还要按"刚结束的那一类"算（成败决定完成色）
    val shown = if (k == DownloadHub.Kind.NONE) DownloadHub.kind else k
    val (d, f) = hubCounts(shown, local, crawlDone, crawlFailed, pj, ref)
    DownloadHub.apply(running, d, f, k, hubViewing(s, shown))
}

/** 只看"当前该显示哪一类"：同时跑多个任务时按本机 > 清单 > 搜索 > 换源取一个。 */
private fun hubKind(localActive: Int, crawlN: Int, pj: ProbeJob?,
                    ref: ApiExtLib.Refetch?): DownloadHub.Kind = when {
    localActive > 0 -> DownloadHub.Kind.LOCAL
    crawlN > 0 -> DownloadHub.Kind.CRAWL
    pj?.running == true -> DownloadHub.Kind.PROBE
    ref?.running == true -> DownloadHub.Kind.REFETCH
    else -> DownloadHub.Kind.NONE
}

/** (完成数, 失败数)：只用于"完成时变色"的判据，口径取当前那一类任务。 */
private fun hubCounts(k: DownloadHub.Kind, local: List<DlItem>, crawlDone: Int, crawlFailed: Int,
                      pj: ProbeJob?, ref: ApiExtLib.Refetch?): Pair<Int, Int> = when (k) {
    // 本机队列的 FAILED 是**跨任务累计**（用户不清就一直留在列表里），拿它判"这一轮有失败"
    // 会让图标永远停在琥珀色；本机失败本来就有 toast + 下载页横幅，图标只表示"跑完了"。
    DownloadHub.Kind.LOCAL -> local.count { it.state == DlState.DONE } to 0
    DownloadHub.Kind.CRAWL -> crawlDone to crawlFailed
    DownloadHub.Kind.PROBE -> (pj?.done ?: 0) to (pj?.failed ?: 0)
    DownloadHub.Kind.REFETCH -> when {
        ref == null || ref.running -> 0 to 0        // 单任务：跑着时还看不出一成一败
        ref.ok -> 1 to 0
        else -> 0 to 1
    }
    else -> 0 to 0
}

/** 用户此刻是不是正看着这类任务的页面（任务在这页结束时不该再冒图标）。 */
private fun hubViewing(s: AppState, k: DownloadHub.Kind): Boolean = when (k) {
    DownloadHub.Kind.LOCAL -> s.screen is Screen.Downloads
    DownloadHub.Kind.CRAWL -> s.screen is Screen.Crawl
    DownloadHub.Kind.PROBE, DownloadHub.Kind.REFETCH -> s.screen is Screen.Probe
    else -> false
}

/** 工具栏挂件槽位：与收件箱 📮、断网 📵 同一套淡入 + 横向挤出（[ToolbarSlot]）。 */
@Composable
fun DownloadBadgeSlot() {
    ToolbarSlot(DownloadHub.visible) { DownloadBadge() }
}

/** 图标本体：在跑时箭头转圈（动态），跑完变绿；有失败时转琥珀色提醒看一眼。 */
@Composable
private fun DownloadBadge() {
    val spin = rememberInfiniteTransition(label = "dlBadge")
    val angle by spin.animateFloat(0f, 360f,
        infiniteRepeatable(tween(1200, easing = LinearEasing), RepeatMode.Restart),
        label = "dlBadgeAngle")
    val color = when {
        DownloadHub.running -> ACCENT
        DownloadHub.failed > 0 -> Color(0xFFFFC86B)
        else -> Color(0xFF7FD4A8)
    }
    Text("⬇", fontSize = 15.sp, color = color, maxLines = 1,
        modifier = Modifier.rotate(if (DownloadHub.running) angle else 0f)
            .clickable { openDownloadTarget() }
            .padding(horizontal = 6.dp))
}
