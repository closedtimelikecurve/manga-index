package com.biblioteca.reader

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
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
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.round
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/* ================================================================
   外部库（APP 3.8.0，与网页 `#/extlib` 对齐）
   另一个磁盘目录（结构与主库一致：社团/作品.zip），**先看封面**：
   社团封面墙 → 社团内的作品封面墙 → 点封面直接读，长按才谈导入。
   与主库的差别只有数据源：走 /api/extlib 下的端点，没有元数据行，也不记阅读进度。
   ================================================================ */

/** 两个屏共用的取数状态（列表 / 加载中 / 错误一起管，避免各写一份）。 */
private class ExtLibUi<T>(initial: T?) {
    var data by mutableStateOf(initial)
    var loading by mutableStateOf(initial == null)
    var error by mutableStateOf("")
}

/** 后台取数：成功换数据、失败留旧数据只记错误（重进不闪空态）。 */
private fun <T> loadExtLib(scope: CoroutineScope, ui: ExtLibUi<T>, fetch: () -> T, onDone: () -> Unit = {}) {
    ui.loading = ui.data == null
    scope.launch {
        try {
            val d = withContext(Dispatchers.IO) { fetch() }
            ui.data = d; ui.error = ""
        } catch (e: Exception) {
            ui.error = e.message ?: e.javaClass.simpleName
        } finally { ui.loading = false; onDone() }
    }
}

/** 导入一次（单部或整个社团）：conf 先把后果说清，成功/失败都回吐消息。 */
private fun importExtLib(scope: CoroutineScope, ctx: android.content.Context,
                         group: String, work: String, onDone: () -> Unit) {
    scope.launch {
        val (ok, msg) = withContext(Dispatchers.IO) {
            try { ApiExtLib.import(group, work) } catch (e: Exception) {
                false to (e.message ?: e.javaClass.simpleName)
            }
        }
        toast(ctx, if (ok) msg.ifEmpty { AppI18n.s("已导入") } else AppI18n.sf("导入失败：%1", msg))
        onDone()
    }
}

/** 删除确认文案（键里带换行，集中在这里定义；与 StringsExtra21.kt 的键逐字一致）。 */
private const val MSG_DEL_CIRCLE =
    "删除外部库里的整个社团「%1」？\n\n该社团下的全部作品将被直接删除，不可还原。"
private const val MSG_DEL_WORK =
    "从外部库删除「%1」？\n\n社团：%2\n（文件直接删除，不可还原；主库里的同名作品不受影响）"

/** 长按菜单的目标：卡片矩形（菜单贴着卡片弹出，与主库同一个组件）+ 社团/作品名。
 *  work 为空 = 这是社团卡（菜单项是「导入全部 / 删除社团」）。 */
private class ExtLibMenuTarget(val rect: IntRect, val group: String, val work: String)

/** 删除一次（不可还原，确认框在调用前弹）。成功/失败都回吐消息。 */
private fun deleteExtLib(scope: CoroutineScope, ctx: android.content.Context,
                         group: String, work: String, onDone: () -> Unit) {
    scope.launch {
        val (ok, msg) = withContext(Dispatchers.IO) {
            try { ApiExtLib.delete(group, work) } catch (e: Exception) {
                false to (e.message ?: e.javaClass.simpleName)
            }
        }
        toast(ctx, if (ok) msg.ifEmpty { AppI18n.s("已删除") } else AppI18n.sf("删除失败：%1", msg))
        onDone()
    }
}

private fun normalizeExtLib(scope: CoroutineScope, ctx: android.content.Context,
                          group: String, work: String, onDone: () -> Unit) {
    scope.launch {
        val (ok, msg) = withContext(Dispatchers.IO) {
            try { ApiExtLib.normalize(group, work) } catch (e: Exception) {
                false to (e.message ?: e.javaClass.simpleName)
            }
        }
        toast(ctx, if (ok) msg.ifEmpty { AppI18n.s("已规范化") } else AppI18n.sf("规范化失败：%1", msg))
        onDone()
    }
}

/* ---------------- 屏一：社团封面墙 ---------------- */
@Composable
fun ExtLibScreen(onOpenGroup: (String) -> Unit, onBack: () -> Unit,
                 gridState: LazyGridState = rememberLazyGridState()) {
    BackHandler { onBack() }
    val scope = rememberCoroutineScope()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val ui = remember { ExtLibUi<ApiExtLib.Listing>(null) }
    var reloadKey by remember { mutableIntStateOf(0) }
    var menu by remember { mutableStateOf<ExtLibMenuTarget?>(null) }
    var askDel by remember { mutableStateOf<ExtLibMenuTarget?>(null) }
    var askAll by remember { mutableStateOf("") }        // 非空 = 待确认导入整个社团
    LaunchedEffect(reloadKey) { loadExtLib(scope, ui, { ApiExtLib.list() }) }

    Column(Modifier.fillMaxSize()) {
        PageTopBar("📂 " + AppI18n.s("外部库"), onBack) {
            TopChip(AppI18n.s("重新扫描")) { reloadKey++ }
        }
        Text(AppI18n.s("另一个磁盘目录：点封面直接阅读，长按可导入或删除"),
            color = Color(0xFF9A8FB8), fontSize = 11.sp,
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 2.dp))
        ExtLibWallBody(ui, gridState, onOpenGroup, onLongPress = { menu = it })
    }
    // 社团卡菜单：与主库同一个 CardActionPopup（贴卡片弹出、危险项同一套颜色）
    menu?.let { m ->
        CardActionPopup(card = m.rect, showInfo = false, onDismiss = { menu = null },
            onInfo = {}, onDelCover = null,
            onImport = { menu = null; askAll = m.group },
            // 3.9.34：整个社团的文件名一起归位
            onNormalize = { val g = m.group; menu = null
                normalizeExtLib(scope, ctx, g, "") { reloadKey++ } },
            onDelete = { menu = null; askDel = m })
    }
    ExtLibImportDialog(askAll, "", askAll.isNotEmpty(),
        onDismiss = { askAll = "" },
        onConfirm = {
            // 3.9.12：对话框回传的是「作品名」，整社团导入时它恒为空串——曾经把它当社团名，
            // 于是请求体成了 {"group": ""}，服务端只能回「缺少 group」。社团名自己记着（askAll）。
            val g = askAll
            askAll = ""
            importExtLib(scope, ctx, g, "") { reloadKey++ }
        })
    ExtLibDeleteDialog(askDel, onDismiss = { askDel = null },
        onConfirm = { t -> askDel = null; deleteExtLib(scope, ctx, t.group, t.work) { reloadKey++ } })
}

@Composable
private fun ExtLibWallBody(ui: ExtLibUi<ApiExtLib.Listing>, gridState: LazyGridState,
                           onOpenGroup: (String) -> Unit,
                           onLongPress: (ExtLibMenuTarget) -> Unit) {
    val d = ui.data
    when {
        ui.error.isNotEmpty() && d == null ->
            ExtLibHint(AppI18n.sf("读取外部库失败：%1", ui.error), true)
        d == null -> ExtLibHint(AppI18n.s("读取中…"), false)
        d.groups.isEmpty() -> ExtLibHint(AppI18n.s("外部库里没有作品"), false)
        else -> LazyVerticalGrid(
            state = gridState, columns = GridCells.Adaptive(110.dp),
            contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 6.dp, bottom = 96.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.fillMaxSize()
        ) {
            item(span = { androidx.compose.foundation.lazy.grid.GridItemSpan(maxLineSpan) }) {
                Text(AppI18n.sf("%1 个社团 · %2 部作品", d.groups.size, d.total),
                    color = ACCENT2, fontSize = 11.sp, modifier = Modifier.padding(4.dp))
            }
            items(d.groups, key = { it.name }) { g ->
                ExtLibGroupCard(g, onOpen = { onOpenGroup(g.name) },
                    onLongPress = { r -> onLongPress(ExtLibMenuTarget(r, g.name, "")) })
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ExtLibGroupCard(g: ApiExtLib.Group, onOpen: () -> Unit,
                            onLongPress: (IntRect) -> Unit) {
    val ver = "${g.mtime}-${g.works.size}"
    var rect by remember { mutableStateOf(IntRect(0, 0, 0, 0)) }
    Column(Modifier.clip(RoundedCornerShape(10.dp))
        .background(Color(0xFF140F22))
        .onGloballyPositioned { p -> rect = IntRect(p.positionInRoot().round(), p.size) }
        .combinedClickable(onClick = onOpen, onLongClick = { onLongPress(rect) })) {
        Box(Modifier.fillMaxWidth().aspectRatio(3f / 4f).background(Color(0xFF1C1433)),
            contentAlignment = Alignment.Center) {
            if (g.cover.isEmpty()) Text("📦", fontSize = 30.sp)
            else AsyncImage(model = ApiExtLib.coverUrl(g.name, g.cover, ver), contentDescription = g.name,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            if (g.pending > 0) ExtLibFlag(AppI18n.sf("待导入 %1", g.pending), right = true)
        }
        Column(Modifier.padding(8.dp)) {
            Text(g.name, color = TXT, fontSize = 12.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(AppI18n.sf("%1 部作品 · 待导入 %2", g.works.size, g.pending),
                color = Color(0xFF9A8FB8), fontSize = 10.sp, modifier = Modifier.padding(top = 3.dp))
        }
    }
}

/* ---------------- 屏二：社团内作品封面墙 ---------------- */
@Composable
fun ExtLibGroupScreen(name: String, onOpenReader: (String, String) -> Unit,
                      onReplace: (String, String) -> Unit,
                      onBack: () -> Unit,
                      gridState: LazyGridState = rememberLazyGridState()) {
    BackHandler { onBack() }
    val scope = rememberCoroutineScope()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val ui = remember(name) { ExtLibUi<ApiExtLib.Group>(null) }
    var reloadKey by remember { mutableIntStateOf(0) }
    var askImport by remember { mutableStateOf("") }   // 非空 = 待确认导入的作品名
    var askAll by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf<ExtLibMenuTarget?>(null) }
    var askDel by remember { mutableStateOf<ExtLibMenuTarget?>(null) }
    LaunchedEffect(name, reloadKey) { loadExtLib(scope, ui, { ApiExtLib.group(name) }) }

    Column(Modifier.fillMaxSize()) {
        PageTopBar("🏢 $name", onBack) {
            TopChip(AppI18n.s("导入全部")) { askAll = true }
        }
        ExtLibWorkBody(ui, name, gridState,
            onOpen = { w -> onOpenReader(name, w) },
            onLongPress = { w, r -> menu = ExtLibMenuTarget(r, name, w) })
    }
    menu?.let { m ->
        CardActionPopup(card = m.rect, showInfo = false, onDismiss = { menu = null },
            onInfo = {}, onDelCover = null,
            onImport = { menu = null; askImport = m.work },
            // 3.9.1：不再在这里起后台任务——跳进搜索下载器，用户自己选站点和源
            onRefetch = { val w = m.work; menu = null; onReplace(name, w) },
            // 3.9.34：外部库名字直接来自下载站，给一个人工归位入口
            onNormalize = { val w = m.work; menu = null
                normalizeExtLib(scope, ctx, name, w) { reloadKey++ } },
            onDelete = { menu = null; askDel = m })
    }
    ExtLibImportDialog(name, askImport, askAll,
        onDismiss = { askImport = ""; askAll = false },
        onConfirm = { w ->
            askImport = ""; askAll = false
            importExtLib(scope, ctx, name, w) { reloadKey++ }
        })
    ExtLibDeleteDialog(askDel, onDismiss = { askDel = null },
        onConfirm = { t -> askDel = null; deleteExtLib(scope, ctx, t.group, t.work) { reloadKey++ } })
}

@Composable
private fun ExtLibWorkBody(ui: ExtLibUi<ApiExtLib.Group>, name: String, gridState: LazyGridState,
                           onOpen: (String) -> Unit, onLongPress: (String, IntRect) -> Unit) {
    val g = ui.data
    when {
        ui.error.isNotEmpty() && g == null ->
            ExtLibHint(AppI18n.sf("读取外部库失败：%1", ui.error), true)
        g == null -> ExtLibHint(AppI18n.s("读取中…"), false)
        g.works.isEmpty() -> ExtLibHint(AppI18n.s("外部库里没有作品"), false)
        else -> LazyVerticalGrid(
            state = gridState, columns = GridCells.Adaptive(110.dp),
            contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 6.dp, bottom = 96.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.fillMaxSize()
        ) {
            items(g.works, key = { it.name }) { w ->
                ExtLibWorkCard(name, w, onOpen = { onOpen(w.name) },
                    onLongPress = { r -> onLongPress(w.name, r) })
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ExtLibWorkCard(group: String, w: ApiExtLib.Work,
                           onOpen: () -> Unit, onLongPress: (IntRect) -> Unit) {
    val ver = "${w.mtime}-${w.pages}"
    var rect by remember { mutableStateOf(IntRect(0, 0, 0, 0)) }
    Column(Modifier.clip(RoundedCornerShape(10.dp))
        .background(Color(0xFF140F22))
        .onGloballyPositioned { p -> rect = IntRect(p.positionInRoot().round(), p.size) }
        .combinedClickable(onClick = onOpen, onLongClick = { onLongPress(rect) })) {
        Box(Modifier.fillMaxWidth().aspectRatio(3f / 4f).background(Color(0xFF1C1433)),
            contentAlignment = Alignment.Center) {
            if (!w.hasCover) Text("🖼", fontSize = 30.sp)
            else AsyncImage(model = ApiExtLib.coverUrl(group, w.name, ver), contentDescription = w.name,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            if (w.exists) ExtLibFlag(AppI18n.s("已在主库"))
            WmBadge(w.wm)                 // 3.9.6：内页带站点水印（左下角，与「已在主库」不冲突）
        }
        Text(w.name, color = TXT, fontSize = 12.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(start = 8.dp, end = 8.dp, top = 8.dp))
        Row(Modifier.fillMaxWidth().padding(start = 8.dp, end = 8.dp, top = 3.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text(if (w.pages > 0) AppI18n.sf("%1 页", w.pages) else fmtBytesShort(w.size),
                color = Color(0xFF9A8FB8), fontSize = 10.sp, modifier = Modifier.weight(1f))
        }
    }
}

/* ---------------- 共用零件 ---------------- */
/** 封面左上/右上角的小胶囊（待导入 / 已在主库）。 */
@Composable
private fun ExtLibFlag(text: String, right: Boolean = false) {
    Box(Modifier.fillMaxWidth().padding(6.dp), contentAlignment = if (right) Alignment.TopEnd else Alignment.TopStart) {
        Text(text, color = Color(0xFF0C2019), fontSize = 9.sp, maxLines = 1,
            modifier = Modifier.clip(RoundedCornerShape(999.dp))
                .background(Color(0xEB43C6A8))
                .padding(horizontal = 6.dp, vertical = 1.dp))
    }
}

@Composable
private fun ExtLibHint(text: String, isError: Boolean) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text(text, color = if (isError) Color(0xFFFF8FA3) else Color(0xFF9A8FB8), fontSize = 13.sp)
    }
}

/** 导入确认：单部与整社团共用一套弹窗（askAll=true 时确认的是整个社团）。 */
@Composable
private fun ExtLibImportDialog(group: String, work: String, askAll: Boolean,
                               onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    if (work.isEmpty() && !askAll) return
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(AppI18n.s("导入主库")) },
        text = {
            Text(if (askAll) AppI18n.sf("把社团「%1」里还没入库的作品全部导入主库？", group)
                 else AppI18n.sf("把「%1」导入主库？", work) + "\n" + AppI18n.sf("社团：%1", group))
        },
        confirmButton = { TextButton(onClick = { onConfirm(if (askAll) "" else work) }) {
            Text(AppI18n.s("导入主库")) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(AppI18n.s("取消")) } })
}

/** 删除确认：与主库删除同口径（文件直接删除、不进回收站），所以文案必须把后果说完。 */
@Composable
private fun ExtLibDeleteDialog(target: ExtLibMenuTarget?, onDismiss: () -> Unit,
                               onConfirm: (ExtLibMenuTarget) -> Unit) {
    val t = target ?: return
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(AppI18n.s("删除")) },
        text = {
            Text(
                if (t.work.isEmpty()) AppI18n.sf(MSG_DEL_CIRCLE, t.group)
                else AppI18n.sf(MSG_DEL_WORK, t.work, t.group))
        },
        confirmButton = { TextButton(onClick = { onConfirm(t) }) { Text(AppI18n.s("删除")) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(AppI18n.s("取消")) } })
}
