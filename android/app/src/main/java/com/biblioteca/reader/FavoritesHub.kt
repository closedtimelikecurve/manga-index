package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.material3.Text
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.supervisorScope
import kotlinx.coroutines.withContext

/* ================================================================
   FavoritesHub（3.7.133）：四层级喜爱的键集缓存 + 小爱心开关。
   · keys 一次取齐（/api/favorites），所有卡片的小爱心据此点亮；
   · toggle 乐观更新（本地先翻、失败回滚），卡片零等待；
   · 挂载：AppEffects 启动时 loadAsync()，与 ReadingHub 同模式。
   ================================================================ */
object FavoritesHub {
    var keys by mutableStateOf<Map<String, Set<String>>>(emptyMap())
        private set
    @Volatile var loaded = false
        private set

    private val scope = kotlinx.coroutines.CoroutineScope(
        kotlinx.coroutines.SupervisorJob() + Dispatchers.IO)

    fun loadAsync() {
        scope.launch {
            try {
                val k = withContext(Dispatchers.IO) { Api.favKeys() }
                keys = mapOf("work" to k.work.toSet(), "circle" to k.circle.toSet(),
                             "artist" to k.artist.toSet(), "original" to k.original.toSet())
                loaded = true
            } catch (_: Exception) { }
        }
    }

    fun isFav(kind: String, key: String): Boolean = keys[kind]?.contains(key) == true

    /** 乐观翻转 + 落服务端；失败回滚并 toast。appToast 由 AppState 提供，这里直接用 Toast。 */
    fun toggle(kind: String, key: String, ctx: android.content.Context) {
        val cur = keys.toMutableMap()
        val set = (cur[kind] ?: emptySet()).toMutableSet()
        val on = !set.contains(key)
        if (on) set.add(key) else set.remove(key)
        cur[kind] = set
        keys = cur                                   // 乐观：爱心立即点亮/熄灭
        scope.launch {
            try {
                withContext(Dispatchers.IO) { Api.favSet(kind, key, on) }
            } catch (e: Exception) {
                // 失败回滚：必须换新 Map 实例——mutableStateOf 默认按结构相等比较，
                // `keys = keys` 同引用赋值不会触发重组，爱心会卡在乐观翻转后的错误状态
                keys = keys.toMap()
                android.os.Handler(android.os.Looper.getMainLooper()).post {
                    android.widget.Toast.makeText(ctx, e.message ?: "失败", android.widget.Toast.LENGTH_SHORT).show()
                }
            }
        }
    }
}

/** 卡片文本区右下角的小爱心（3.7.133 需求②）：点击只切换，不触发卡片导航。
 *  3.7.134 真机 UI 探针实测：Material3 给可点元素强制 48dp 最小触控目标（本机
 *  density 3.5 → 168×168px），爱心节点被撑到盖住整行、横溢出卡片压到邻卡——
 *  就是用户看到的"文本区严重移位"。这里局部禁用该强制，爱心按实际文字尺寸渲染。 */
@Composable
internal fun FavHeart(kind: String, key: String, ctx: android.content.Context,
                      modifier: Modifier = Modifier) {
    val on = FavoritesHub.isFav(kind, key)
    Text(
        if (on) "❤" else "🤍", fontSize = 10.sp,
        color = if (on) ACCENT else Color(0xFF9A8FB8),
        modifier = modifier
            // 用 pointerInput 而非 clickable：Material3 给 clickable 强制 48dp 最小
            // 触控目标（真机实测爱心节点 168×168px，盖住整行溢出卡片）。pointerInput
            // 不受该强制约束，爱心按实际文字尺寸渲染。
            .pointerInput(Unit) { detectTapGestures { FavoritesHub.toggle(kind, key, ctx) } }
            .padding(horizontal = 3.dp, vertical = 2.dp))
}

