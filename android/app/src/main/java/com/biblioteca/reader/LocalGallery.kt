package com.biblioteca.reader

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException

/* ================================================================
   3.7.126 需求③④：本地图库（手机本地、零网络依赖）。
   图片从手机相册导入 app 私有目录，供本地模式的两个槽位选用：
   本地背景（ThemeBackground 的本地分支）与本地横幅（首页 Hero 本地卡）。
   交互与 ThemeGalleryScreen 同一套语言：槽位 chips + 点图选用 + 长按删除。
   ================================================================ */

/** 本地图库存储与槽位动作层；业务失败返回文案、成功返回空串（ThemeActions 同约定）。 */
internal object LocalGallery {
    /** 入库上限（与 ThemeActions/服务端同值 8MB）。 */
    private const val MAX_BYTES = 8 * 1024 * 1024

    fun dir(ctx: Context): File = File(ctx.filesDir, "local_gallery").apply { mkdirs() }

    fun file(ctx: Context, name: String): File = if (name.isEmpty()) File("") else File(dir(ctx), name)

    /** 当前列表（新导入的在前）。 */
    fun list(ctx: Context): List<File> =
        dir(ctx).listFiles()?.filter { it.isFile }?.sortedByDescending { it.lastModified() }
            ?: emptyList()

    /** SAF 选图 → 拷进本地图库目录（流式，8MB 上限）；返回空串 = 成功。 */
    suspend fun import(ctx: Context, uri: Uri): String = withContext(Dispatchers.IO) {
        try {
            val base = queryName(ctx, uri).replace(Regex("[\\\\/:*?\"<>|]"), "_")
                .ifEmpty { "img.jpg" }
            val dest = File(dir(ctx), System.currentTimeMillis().toString() + "-" + base)
            ctx.contentResolver.openInputStream(uri)?.use { input ->
                dest.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    var total = 0
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        total += n
                        if (total > MAX_BYTES) {
                            dest.delete()
                            return@withContext AppI18n.s("图片超过 8MB，请先压缩")
                        }
                        out.write(buf, 0, n)
                    }
                }
            } ?: throw IOException(AppI18n.s("打不开这张图"))
            ""
        } catch (e: Exception) { e.message ?: AppI18n.s("操作失败") }
    }

    /** 删除一张；若正被本地槽位引用，槽位一并清空。 */
    suspend fun remove(ctx: Context, name: String): String = withContext(Dispatchers.IO) {
        try {
            if (!file(ctx, name).delete() && file(ctx, name).exists())
                return@withContext AppI18n.s("删除失败（文件被占用）")
            if (ThemePrefs.localBg == name || ThemePrefs.localHero == name)
                ThemePrefs.saveLocalSlots(ThemeActions.prefs(ctx),
                    bg = if (ThemePrefs.localBg == name) "" else null,
                    hero = if (ThemePrefs.localHero == name) "" else null)
            ""
        } catch (e: Exception) { e.message ?: AppI18n.s("操作失败") }
    }

    /** 点图选用：按当前槽位写本地背景 / 本地横幅（需求③④）。 */
    fun assign(ctx: Context, name: String, slot: String) {
        val prefs = ThemeActions.prefs(ctx)
        if (slot == "hero") ThemePrefs.saveLocalSlots(prefs, hero = name)
        else ThemePrefs.saveLocalSlots(prefs, bg = name)
    }

    private fun queryName(ctx: Context, uri: Uri): String {
        ctx.contentResolver.query(uri, null, null, null, null)?.use { c ->
            val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (i >= 0 && c.moveToFirst()) return c.getString(i) ?: ""
        }
        return ""
    }
}

@Composable
internal fun LocalGalleryScreen(onBack: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var slot by remember { mutableStateOf("bg") }      // bg = 本地背景；hero = 本地横幅
    var delTarget by remember { mutableStateOf<String?>(null) }
    var tick by remember { mutableStateOf(0) }         // 导入/删除后重读目录
    BackHandlerOn(onBack)
    val items = remember(tick) { LocalGallery.list(ctx) }

    val pick = rememberLauncherForActivityResult(
        ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) scope.launch {
            val m = LocalGallery.import(ctx, uri)
            if (m.isEmpty()) {
                toast(ctx, AppI18n.s("已导入本地图库"))
                tick++
            } else toast(ctx, m)
        }
    }

    Column(Modifier.fillMaxSize()) {
        TopBar("🖼 " + AppI18n.s("本地图库"), onBack)
        LocalHead(items.size, slot, onSlot = { slot = it }, onAdd = { pick.launch("image/*") })
        LocalGrid(ctx, items, slot,
            onClick = { name ->
                LocalGallery.assign(ctx, name, slot)
                toast(ctx, if (slot == "hero") AppI18n.s("已设为本地横幅")
                           else AppI18n.s("已设为本地背景"))
            },
            onAskDelete = { delTarget = it })
    }
    delTarget?.let { name ->
        AlertDialog(onDismissRequest = { delTarget = null },
            title = { Text(AppI18n.s("删除图片")) },
            text = { Text(AppI18n.s("要从本地图库删掉这张图吗？") + "\n" + name) },
            confirmButton = { TextButton(onClick = {
                delTarget = null
                scope.launch {
                    val m = LocalGallery.remove(ctx, name)
                    if (m.isEmpty()) toast(ctx, AppI18n.s("完成")) else toast(ctx, m)
                    tick++
                }
            }) { Text(AppI18n.s("删除"), color = ERR) } },
            dismissButton = { TextButton(onClick = { delTarget = null }) { Text(AppI18n.s("取消")) } })
    }
}

/** 顶栏下操作行：槽位 chips（本地背景 / 本地横幅）+ 计数 + 「导入图片」。 */
@Composable
private fun LocalHead(count: Int, slot: String, onSlot: (String) -> Unit, onAdd: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        GallerySlotChip(AppI18n.s("本地背景"), slot == "bg") { onSlot("bg") }
        GallerySlotChip(AppI18n.s("本地横幅"), slot == "hero") { onSlot("hero") }
        Text(AppI18n.s("点击图片设为当前槽位（本地模式专用）") + "（" + count + "）",
            color = MUTED, fontSize = 11.sp, maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f).padding(start = 8.dp))
        Text("＋ " + AppI18n.s("导入图片"), color = ACCENT, fontSize = 12.sp,
            modifier = Modifier.clip(RoundedCornerShape(999.dp))
                .background(ACCENT.copy(alpha = 0.15f))
                .clickable { onAdd() }
                .padding(horizontal = 12.dp, vertical = 6.dp))
    }
}

/** 网格区块：空态 / 图片网格（点击=选入当前槽位，长按=删除，使用中角标按槽位高亮）。 */
@Composable
private fun LocalGrid(ctx: Context, items: List<File>, slot: String,
                      onClick: (String) -> Unit, onAskDelete: (String) -> Unit) {
    if (items.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text(AppI18n.s("本地图库还是空的：点「导入图片」从手机里加几张"),
                color = MUTED, fontSize = 12.sp)
        }
        return
    }
    LazyVerticalGrid(
        columns = GridCells.Adaptive(104.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(14.dp),
        modifier = Modifier.fillMaxSize()) {
        items(items.size) { i ->
            val f = items[i]
            val active = f.name == (if (slot == "hero") ThemePrefs.localHero
                                    else ThemePrefs.localBg)
            LocalGalleryCell(f, active, onClick = { onClick(f.name) },
                onLongPress = { onAskDelete(f.name) })
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun LocalGalleryCell(f: File, active: Boolean, onClick: () -> Unit,
                             onLongPress: () -> Unit) {
    Box(Modifier.aspectRatio(0.7f).clip(RoundedCornerShape(10.dp))
        .border(2.dp, if (active) ACCENT else CARD_BG2, RoundedCornerShape(10.dp))
        .combinedClickable(onClick = onClick, onLongClick = onLongPress)) {
        AsyncImage(model = f, contentDescription = f.name,
            contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        if (active) Text(AppI18n.s("使用中"), color = TXT, fontSize = 10.sp,
            modifier = Modifier.align(Alignment.BottomStart).padding(4.dp)
                .background(Color(0xCC1C1433), RoundedCornerShape(6.dp))
                .padding(horizontal = 5.dp, vertical = 2.dp))
    }
}
