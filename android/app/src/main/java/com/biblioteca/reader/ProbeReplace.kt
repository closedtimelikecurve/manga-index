package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/* ==========================================================================
   3.9.1「换源替换」在搜索下载器里的那一层（单列成文件：ProbeScreen 已到有效代码
   上限，而这里是一整条独立流程：补词条 → 用户挑源 → 下载替换 → 二次确认）。

   与网页 proberefetch.js 同一套语义：
     * 词条由 jpBareTitle 在跳转时就填好，term 接口只补"当前包规格"；
     * 服务端只负责下载→校验→替换，质量不如原包时先问一句（needForce），
       损坏包（读不出页）永远不放行；
     * 3.9.3：替换过程画与搜索下载器同款的任务看板（阶段 / 进度条 / 统计 / 封面卡），
       页数不再拦——只在统计里写"原包 N 页 · 新包 M 页"。
   ========================================================================== */

/** 头部横幅：换哪一部、当前包什么规格、任务看板、阶段文案。 */
@Composable
internal fun ProbeReplaceBanner(s: ProbeState, onBack: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(12.dp, 8.dp, 12.dp, 0.dp)
        .clip(RoundedCornerShape(12.dp)).background(CARD_BG)
        .border(1.dp, ACCENT, RoundedCornerShape(12.dp))
        .padding(horizontal = 12.dp, vertical = 8.dp)) {
        Text("🔄 " + AppI18n.s("换源替换") + "：" + s.rg + " / " + s.rw,
            color = TXT, fontSize = 12.sp)
        Text(if (s.targetInfo.isEmpty()) AppI18n.s("读取中…")
            else AppI18n.sf("当前包：%1", s.targetInfo),
            color = MUTED, fontSize = 10.sp, modifier = Modifier.padding(top = 3.dp))
        s.replaceJob?.let { ProbeReplaceJobBox(it) }
        // 还没有任务快照时（刚点下按钮）先显示这句，有看板后以下面的 message 为准
        if (s.replaceJob == null && s.replaceMsg.isNotEmpty()) {
            Text(s.replaceMsg, color = ACCENT2, fontSize = 11.sp, lineHeight = 15.sp,
                modifier = Modifier.padding(top = 4.dp))
        }
        // 3.9.13：换完之后给一条明确出路，而不是替用户决定跳回去
        if (s.replaceDone) {
            Text("↩ " + AppI18n.s("返回外部库"),
                color = ACCENT, fontSize = 12.sp,
                modifier = Modifier.padding(top = 7.dp)
                    .clip(RoundedCornerShape(999.dp)).border(1.dp, ACCENT, RoundedCornerShape(999.dp))
                    .clickable { onBack() }
                    .padding(horizontal = 12.dp, vertical = 6.dp))
        }
    }
}

/** 任务看板：与 ProbeJobBox 同一套外壳（阶段行 + 进度条 + 统计 + MonitorWorkCard）。 */
@Composable
private fun ProbeReplaceJobBox(j: ApiExtLib.Refetch) {
    val state = exrfState(j)
    Column(Modifier.fillMaxWidth().padding(top = 8.dp).clip(RoundedCornerShape(12.dp))
        .background(CARD_BG2).border(1.dp, ACCENT.copy(alpha = 0x33 / 255f), RoundedCornerShape(12.dp))
        .padding(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(exrfPhaseText(j), color = TXT, fontSize = 12.sp, maxLines = 1)
            Text("　" + listOf(probeSiteLabel(j.site.ifEmpty { "wnacg" }), "aid ${j.aid}",
                AppI18n.sf("耗时 %1", probeElapsedText(j.elapsed)))
                    .joinToString(" · "),
                color = MUTED, fontSize = 10.sp, maxLines = 1,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        }
        Box(Modifier.fillMaxWidth().padding(top = 7.dp).height(5.dp)
            .clip(RoundedCornerShape(999.dp)).background(CARD_BG)) {
            Box(Modifier.fillMaxWidth(exrfPct(j) / 100f).height(5.dp).background(ACCENT))
        }
        Text(exrfStatsText(j), color = MUTED, fontSize = 10.sp, lineHeight = 15.sp,
            modifier = Modifier.padding(top = 6.dp, bottom = 7.dp))
        MonitorWorkCard(j.titleNew.ifEmpty { "aid ${j.aid}" }, j.cover, state,
            exrfStateLabel(state), exrfNoteText(j), Modifier.fillMaxWidth())
    }
}

/** 卡片徽标文案：替换阶段别复用爬虫的"入库中"（这里根本没有入库动作）。 */
private fun exrfStateLabel(state: String): String = when (state) {
    "downloading" -> AppI18n.s("下载中")
    "importing" -> AppI18n.s("替换中")
    "ok" -> AppI18n.s("完成")
    else -> AppI18n.s("失败")
}

private fun exrfState(j: ApiExtLib.Refetch): String = when {
    j.running && j.phase == "download" -> "downloading"
    j.running -> "importing"
    j.ok -> "ok"
    else -> "fail"
}

private fun exrfPhaseText(j: ApiExtLib.Refetch): String = when {
    !j.ok && !j.running -> "⚠ " + AppI18n.s("重新获取失败")
    !j.running -> "✅ " + AppI18n.s("已重新获取")
    j.phase == "download" -> "⬇ " + AppI18n.s("下载中")
    j.phase == "verify" -> "🔍 " + AppI18n.s("校验中")
    j.phase == "replace" -> "📦 " + AppI18n.s("替换中")
    else -> "🔄 " + AppI18n.s("处理中…")
}

/** 下载占 8~80%（按字节），校验 84%，替换 94%，完成 100%。与网页 exrfPct 同口径。 */
private fun exrfPct(j: ApiExtLib.Refetch): Int {
    if (!j.running) return if (j.ok) 100 else 84
    return when (j.phase) {
        "replace" -> 94
        "verify" -> 84
        "download" -> if (j.bytes > 0 && j.bytesTotal > 0)
            (8 + j.bytes * 72 / j.bytesTotal).toInt().coerceIn(8, 80) else 8
        else -> 4
    }
}

private fun exrfBytesText(j: ApiExtLib.Refetch): String {
    if (j.bytes <= 0) return ""
    val total = if (j.bytesTotal > 0) " / " + probeBytesText(j.bytesTotal) else ""
    val pct = if (j.bytesTotal > 0) " · " + (j.bytes * 100 / j.bytesTotal).coerceIn(0, 100) + "%" else ""
    return probeBytesText(j.bytes) + total + pct
}

private fun exrfStatsText(j: ApiExtLib.Refetch): String {
    val bits = mutableListOf<String>()
    if (j.pagesOld > 0) bits.add(AppI18n.sf("原包 %1 页", j.pagesOld))
    if (j.pagesNew > 0) bits.add(AppI18n.sf("新包 %1 页", j.pagesNew))
    if (j.sizeNew > 0) bits.add(probeBytesText(j.sizeNew))
    exrfBytesText(j).takeIf { it.isNotEmpty() }?.let { bits.add(it) }
    return bits.joinToString(" · ")
}

private fun exrfNoteText(j: ApiExtLib.Refetch): String =
    if (j.running && j.phase == "download") exrfBytesText(j).ifEmpty { j.message } else j.message

/** 补日文裸标题与当前包规格。只补一次：用户改过的词条不能被覆盖。 */
internal fun probeReplaceInit(scope: CoroutineScope, s: ProbeState) {
    if (s.rg.isEmpty() || s.termLoaded) return
    s.termLoaded = true
    scope.launch {
        val t = withContext(Dispatchers.IO) {
            runCatching { ApiExtLib.refetchTerm(s.rg, s.rw) }.getOrNull()
        }
        if (t == null) {
            // 词条已经在进页面前由 jpBareTitle 填好，这里只是拿不到"当前包规格"
            s.targetInfo = AppI18n.s("当前包规格读取失败（面板可能还是旧进程，重启后可见）")
            return@launch
        }
        // 服务端与本地是同一套规则，通常一致；不一致且用户没动过才覆盖
        val cur = s.term.trim()
        if (t.term.isNotEmpty() && (cur.isEmpty() || cur == jpBareTitle(s.rw))) s.term = t.term
        s.targetInfo = listOf(
            if (t.whW > 0) "${t.whW}×${t.whH}" else "",
            if (t.pages > 0) AppI18n.sf("%1 页", t.pages) else "",
            if (t.size > 0) probeBytesText(t.size) else "",
        ).filter { it.isNotEmpty() }.joinToString(" · ")
    }
}

/** 从作品名取「日文裸标题」。
 *
 *  与网页 `jpBareTitle`、服务端 `services/extlib_refetch.search_term` **同一套规则**
 *  （三处一致，改一处必须改三处；样例见 `tests/test_extlib_refetch.py`）：
 *  去 `[社团]` `【汉化组】` `(作者/原作)` 与压缩包后缀 → 按 `｜ / 、 , :` 切段 →
 *  纯日文/纯中文原样，混排只取含假名那段。解析放在本地是有意的：进页面第一帧就有词条，
 *  不等接口（面板若是旧进程，term 端点还是 404）。
 */
internal fun jpBareTitle(work: String): String {
    val raw = work.replace(Regex("(?i)\\.(zip|cbz|rar|cbr|7z)$"), "")
    val stripped = raw.replace(Regex("\\[[^\\]]*\\]|【[^】]*】|（[^）]*）|\\([^)]*\\)"), " ")
        .replace(Regex("\\s+"), " ").trim()
    val s = stripped.ifEmpty { raw.trim() }
    if (s.isEmpty()) return s
    val parts = s.split(Regex("[｜|/／、,，:：]+")).map { it.trim() }.filter { it.isNotEmpty() }
    if (parts.isEmpty()) return s
    val kana = parts.filter { p -> p.any { it in 'ぁ'..'ゖ' || it in 'ァ'..'ヺ' || it == 'ー' } }
    return if (kana.isEmpty() || kana.size == parts.size) s else kana.maxBy { it.length }
}

/** 用当前勾选的那一部源替换原包；`force` 只在用户确认"质量差也换"时为 true。 */
internal fun probeReplaceStart(scope: CoroutineScope, s: ProbeState, force: Boolean = false) {
    if (s.replaceDone) {          // 3.9.13：名字可能已经换过了，旧名字再发一次只会 404
        s.err = AppI18n.s("这一部已经换好了，返回外部库看看")
        return
    }
    val w = s.picked().firstOrNull()
    if (w == null) {
        s.err = AppI18n.s("先勾选要替换的源")
        return
    }
    s.err = ""
    s.replaceMsg = AppI18n.s("正在下载…")
    scope.launch {
        val r = withContext(Dispatchers.IO) {
            runCatching {
                ApiExtLib.refetchPick(s.rg, s.rw, s.site, w.aid, w.title, w.token, w.cover, force)
            }.getOrElse { false to (it.message ?: it.javaClass.simpleName) }
        }
        if (!r.first) {
            s.replaceMsg = ""
            s.err = AppI18n.sf("启动失败：%1", r.second)
        }
    }
}

/** 从别处（工具栏下载图标）进到换源页时，把服务端那一轮任务接上看板。
 *
 *  没有这一步，"点图标看进度"就是一张空白搜索页：看板数据只由 `ProbeReplaceWatcher`
 *  在 `replacing=true` 时轮询，而进页面时它是 false——服务端在跑什么这里完全不知道。
 *  服务端只有一个任务槽，所以要用 group 确认这确实是**这一部**的任务。 */
internal suspend fun probeReplaceResume(s: ProbeState, onActive: (Boolean) -> Unit) {
    if (s.rg.isEmpty() || s.replaceJob != null) return
    val st = withContext(Dispatchers.IO) {
        runCatching { ApiExtLib.refetchStatus() }.getOrNull()
    } ?: return
    if (st.group != s.rg) return
    s.replaceJob = st
    s.replaceMsg = st.message
    when {
        st.running -> onActive(true)      // 还在跑：接着每 1.2s 刷进度
        st.ok -> s.replaceDone = true     // 已跑完：按钮停手（名字可能已经换了）
    }
}

/** 轮询替换进度：running 变 false 时回调一次，由调用方决定提示/返回/二次确认。 */
@Composable
internal fun ProbeReplaceWatcher(active: Boolean, onJob: (ApiExtLib.Refetch?) -> Unit,
                                 onDone: (ApiExtLib.Refetch) -> Unit) {
    LaunchedEffect(active) {
        if (!active) return@LaunchedEffect
        while (true) {
            delay(1200)
            val st = withContext(Dispatchers.IO) {
                runCatching { ApiExtLib.refetchStatus() }.getOrNull()
            } ?: continue
            onJob(st)
            if (!st.running) { onDone(st); break }
        }
    }
}

/** 校验没过（新源画质不如原包）时的确认框：正文就是服务端给的那句原因。 */
@Composable
internal fun ProbeReplaceForceDialog(message: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(AppI18n.s("仍要替换吗？")) },
        text = { if (message.isNotEmpty()) Text(message) },
        confirmButton = { TextButton(onClick = onConfirm) { Text(AppI18n.s("下载并替换")) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(AppI18n.s("取消")) } })
}

/**
 * 替换模式的整套接线：轮询进度 → 成功/失败回调 → 画质不如原包时问一句再强换。
 *
 * 抽出来不只是为可读：把这段留在 ProbeScreen 会让那个 @Composable 超过 50 行、
 * 整文件超过 500 有效代码行（3.9.1 首版实测 53 行 / 506 行）。
 */
@Composable
internal fun ProbeReplaceHost(s: ProbeState, scope: CoroutineScope, active: Boolean,
                              onActive: (Boolean) -> Unit,
                              onSuccess: (String) -> Unit, onFail: (String) -> Unit) {
    var askForce by remember { mutableStateOf(false) }
    ProbeReplaceWatcher(active && s.rg.isNotEmpty(),
        onJob = { j -> if (j != null) { s.replaceJob = j; s.replaceMsg = j.message } },
        onDone = { j ->
            s.replaceJob = j
            onActive(false)
            when {
                j.ok -> { s.replaceDone = true; onSuccess(j.message) }   // 名字可能已换，别再发第二次
                j.needForce -> { s.replaceMsg = j.message; askForce = true }
                else -> { s.replaceMsg = ""; onFail(j.message) }
            }
        })
    if (askForce) {
        ProbeReplaceForceDialog(s.replaceMsg,
            onDismiss = { askForce = false; s.replaceMsg = "" },
            onConfirm = {
                askForce = false
                onActive(true)
                probeReplaceStart(scope, s, force = true)
            })
    }
}
