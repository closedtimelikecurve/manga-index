package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.compose.AsyncImage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/* ================================================================
   平铺选页（3.9.14）

   用户 2026-11-16：「将删除首页功能改为可以指定删除任意页……点击删除功能键后进入
   平铺式图片集，以每行四幅图的大小平铺，选取模式类似于微信的多图片选取，点击图片本体
   可以查看相应页，点击图片右上角圆圈选取」。

   与网页同一套后端（`/api/page-thumb` + `/api/delete-pages`），列数按设备分：网页 7 列
   （宽屏放得下），手机 4 列。删页**不可恢复**（用户明确要求不备份），所以必须二次确认。
   ================================================================ */

private const val PICK_COLS = 4

@Composable
fun PagePickScreen(s: AppState, group: String, work: String, onBack: () -> Unit) {
    var info by remember { mutableStateOf<Api.PagesInfo?>(null) }
    var err by remember { mutableStateOf("") }
    var sel by remember { mutableStateOf(emptySet<Int>()) }
    var view by remember { mutableIntStateOf(-1) }
    var confirm by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current

    LaunchedEffect(group, work) {
        try { info = withContext(Dispatchers.IO) { Api.pages(group, work) } }
        catch (e: Exception) { err = e.message ?: e.toString() }
    }

    BackHandlerOn(onBack)
    Column(Modifier.fillMaxSize()) {
        TopBar("🖼 " + work, onBack, trailing = {
            if (sel.isNotEmpty()) {
                Text(AppI18n.sf("已选 %1 页", sel.size), color = ACCENT2, fontSize = 12.sp)
            }
        })
        PickContent(Modifier.weight(1f), info, err, sel, group, work,
            onView = { view = it },
            onToggle = { i -> sel = if (i in sel) sel - i else sel + i })
        info?.let {
            PickBottomBar(it.total, sel, busy,
                onAll = { sel = if (sel.size >= it.total) emptySet() else (0 until it.total).toSet() },
                onDel = { if (sel.isNotEmpty()) confirm = true })
        }
    }
    val d = info
    if (view >= 0 && d != null) {
        PageViewDialog(group, work, view, d.total, d.ver,
            onClose = { view = -1 }, onMove = { view = it })
    }
    PickDeleteDialog(confirm, sel.size, onDismiss = { confirm = false }, onOk = {
        confirm = false
        busy = true
        deletePicked(scope, ctx, s, group, work, sel.toList(), onBack) { busy = false }
    })
}

/** 三种状态（错误 / 加载 / 网格）收在一处，主函数只管状态流转。 */
@Composable
private fun PickContent(mod: Modifier, info: Api.PagesInfo?, err: String, sel: Set<Int>,
                        group: String, work: String,
                        onView: (Int) -> Unit, onToggle: (Int) -> Unit) {
    if (err.isNotEmpty()) {
        Box(mod, contentAlignment = Alignment.Center) {
            Text(AppI18n.sf("加载失败：%1", err), color = Color(0xFFFF5ED0), fontSize = 13.sp)
        }
        return
    }
    if (info == null) {
        Box(mod, contentAlignment = Alignment.Center) { CircularProgressIndicator(color = ACCENT2) }
        return
    }
    Column(mod) {
        Text(AppI18n.s("点图片查看，点右上角圆圈选中"),
            color = MUTED, fontSize = 12.sp, modifier = Modifier.padding(14.dp, 6.dp))
        LazyVerticalGrid(columns = GridCells.Fixed(PICK_COLS),
            modifier = Modifier.weight(1f),
            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(count = info.total) { i ->
                PickCell(info, group, work, i, i in sel,
                    onView = { onView(i) }, onToggle = { onToggle(i) })
            }
        }
    }
}

/** 单格：缩略图 + 页码 + 右上角圆圈（视频页没有可缩略的帧，给 🎬 占位）。 */
@Composable
private fun PickCell(info: Api.PagesInfo, group: String, work: String, i: Int,
                     selected: Boolean, onView: () -> Unit, onToggle: () -> Unit) {
    Box(Modifier.fillMaxWidth().aspectRatio(0.75f).clip(RoundedCornerShape(8.dp))
        .background(CARD_BG2).clickable { onView() }) {
        if (info.kinds.getOrElse(i) { "image" } == "video") {
            Text("🎬", fontSize = 22.sp, modifier = Modifier.align(Alignment.Center))
        } else {
            AsyncImage(model = Api.pageThumbUrl(group, work, i, info.ver),
                contentDescription = null,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        }
        Text("${i + 1}", color = Color.White, fontSize = 10.sp,
            modifier = Modifier.align(Alignment.BottomStart).padding(4.dp)
                .clip(RoundedCornerShape(6.dp)).background(Color(0x8C000000))
                .padding(horizontal = 5.dp))
        Box(Modifier.align(Alignment.TopEnd).padding(5.dp).size(22.dp).clip(CircleShape)
            .background(if (selected) ACCENT2 else Color(0x59000000))
            .border(2.dp, Color(0xE6FFFFFF), CircleShape)
            .clickable { onToggle() }, contentAlignment = Alignment.Center) {
            if (selected) Text("✓", color = Color.White, fontSize = 12.sp)
        }
    }
}

@Composable
private fun PickBottomBar(total: Int, sel: Set<Int>, busy: Boolean,
                          onAll: () -> Unit, onDel: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = onAll, enabled = total > 0) {
            Text(if (sel.size >= total && total > 0) AppI18n.s("取消全选") else AppI18n.s("全选"))
        }
        Button(onClick = onDel, enabled = sel.isNotEmpty() && !busy,
            modifier = Modifier.weight(1f)) {
            Text(if (sel.isEmpty()) AppI18n.s("删除所选")
                 else if (busy) AppI18n.s("删除中…")
                 else AppI18n.sf("删除所选（%1）", sel.size))
        }
    }
}

/** 看图：全屏大图 + 左右翻页；点任意处关闭。 */
@Composable
private fun PageViewDialog(group: String, work: String, i: Int, total: Int, ver: String,
                           onClose: () -> Unit, onMove: (Int) -> Unit) {
    Dialog(onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color(0xF2000000)).clickable { onClose() }) {
            AsyncImage(model = Api.pageUrl(group, work, i, ver), contentDescription = null,
                contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
            Row(Modifier.align(Alignment.BottomCenter).padding(bottom = 22.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                TextButton(onClick = { if (i > 0) onMove(i - 1) }) { Text("‹", color = Color.White) }
                Text("${i + 1} / $total", color = Color(0xFFCFC4E8), fontSize = 12.sp)
                TextButton(onClick = { if (i < total - 1) onMove(i + 1) }) { Text("›", color = Color.White) }
            }
        }
    }
}

@Composable
private fun PickDeleteDialog(show: Boolean, count: Int, onDismiss: () -> Unit, onOk: () -> Unit) {
    if (!show) return
    AlertDialog(onDismissRequest = onDismiss,
        title = { Text(AppI18n.s("删除所选页？")) },
        text = { Text(AppI18n.sf("将从压缩包内物理移除 %1 页，不可恢复。", count)) },
        confirmButton = {
            TextButton(onClick = onOk) { Text(AppI18n.s("删除"), color = Color(0xFFFF6B8B)) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(AppI18n.s("取消")) } })
}

/** 删页：提交 → 刷新索引/社团页 → 退出本页。失败只提示，不再改界面状态。 */
private fun deletePicked(scope: CoroutineScope, ctx: android.content.Context, s: AppState,
                         group: String, work: String, pages: List<Int>,
                         onBack: () -> Unit, onFail: () -> Unit) {
    scope.launch {
        try {
            val msg = withContext(Dispatchers.IO) { Api.deletePages(group, work, pages) }
            try { withContext(Dispatchers.IO) { Api.library(refresh = true) } } catch (_: Exception) { }
            try { withContext(Dispatchers.IO) { Api.circle(group) } } catch (_: Exception) { }
            s.invalidateCircle(group); s.invalidateRegions(); s.screenReload++
            android.widget.Toast.makeText(ctx, msg, android.widget.Toast.LENGTH_SHORT).show()
            onBack()
        } catch (e: Exception) {
            android.widget.Toast.makeText(ctx, AppI18n.sf("删除失败：%1", e.message),
                android.widget.Toast.LENGTH_SHORT).show()
            onFail()
        }
    }
}
