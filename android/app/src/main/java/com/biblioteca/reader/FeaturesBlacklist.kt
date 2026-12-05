package com.biblioteca.reader

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/* ================================================================
   词条名单页（3.9.13，原「词条黑名单」，3.7.43 起在 FeaturesInfo.kt）

   三份名单都是**用户数据**（与网页 3.9.30 同源）：汉化组关键词 / 黑名单 / 豁免。
   以前是硬编码常量、界面只能往两份名单里追加"每行一条"的文本，遇到真实社团名
   （`Lithiumの個人サークル`）撞上噪声词只能在网页上改代码。现在照别名页的手感做块化：
   点条目就地改、✕ 删、回车或 ＋ 加，空格/逗号可一次贴一批。
   豁免优先于上面两份，判定顺序在服务端（panel/terms.py），APP 只负责编辑。
   ================================================================ */

/** 编辑目标：哪一份名单的第几项（index=-1 可留作将来"新增"用）。 */
private data class TermEdit(val list: Int, val index: Int, val text: String)

private const val L_GROUP = 0
private const val L_BLACK = 1
private const val L_EXEMPT = 2

/** 一组名单的静态描述：序号决定改/删/加写回哪一份（标题与说明随语言变，所以组合期取值）。 */
private data class TermSectionDef(val which: Int, val title: String, val hint: String)

@Composable
fun BlacklistScreen(onBack: () -> Unit, onSaved: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    // 三份名单同构（0 汉化组关键词 / 1 黑名单 / 2 豁免），共用一个 state：
    // 分开存会让"删/改/加"在三个地方各写一遍 when。
    var lists by remember { mutableStateOf(List(3) { emptyList<String>() }) }
    var edit by remember { mutableStateOf<TermEdit?>(null) }
    fun put(which: Int, xs: List<String>) {
        lists = lists.toMutableList().also { it[which] = xs }
    }

    LaunchedEffect(Unit) {
        try {
            val t = withContext(Dispatchers.IO) { Api.blacklistGet() }
            lists = listOf(t.group, t.blacklist, t.exempt)
        } catch (e: Exception) {
            error = e.message ?: e.toString()
        }
        loading = false
    }

    BackHandlerOn(onBack)
    Column(Modifier.fillMaxSize()) {
        TopBar("🚫 " + AppI18n.s("词条名单"), onBack)
        if (!TermLoadBox(loading, error)) {
            BlacklistBody(lists, saving, onEdit = { edit = it }, onReplace = ::put,
                onSave = { saveTermLists(scope, ctx, lists, { saving = it }, onSaved) })
        }
    }
    edit?.let { t ->
        TermEditDialog(t, onDismiss = { edit = null }, onOk = { v ->
            val w = v.trim()
            if (w.isNotEmpty()) put(t.list, replaceAt(lists[t.list], t.index, w))
            edit = null
        })
    }
}

/** 加载中 / 加载失败的整屏占位。返回 true 表示已接管画面，主体不必再画。 */
@Composable
private fun TermLoadBox(loading: Boolean, error: String): Boolean {
    if (loading) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = ACCENT2)
        }
        return true
    }
    if (error.isNotEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text(AppI18n.sf("加载失败：%1", error), color = Color(0xFFFF5ED0), fontSize = 13.sp)
        }
        return true
    }
    return false
}

/** 主体：三组名单 + 保存。状态全在 Screen 里，这里只接回调（函数预算 50 行）。 */
@Composable
private fun BlacklistBody(lists: List<List<String>>, saving: Boolean,
                          onEdit: (TermEdit) -> Unit,
                          onReplace: (Int, List<String>) -> Unit, onSave: () -> Unit) {
    val sections = listOf(
        TermSectionDef(L_GROUP, AppI18n.s("汉化组关键词"),
            AppI18n.s("含这些词的括号视为汉化组，不作社团/作者")),
        TermSectionDef(L_BLACK, AppI18n.s("黑名单"),
            AppI18n.s("命中即不视为社团名/作者名/待定词条")),
        TermSectionDef(L_EXEMPT, AppI18n.s("豁免名单"),
            AppI18n.s("命中则照常采纳，优先于上面两份")))
    Column(Modifier.fillMaxSize()
        .verticalScroll(rememberScrollState())
        .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(AppI18n.s("点条目可改，✕ 删除；回车或 ＋ 添加（空格/逗号可贴一批）"),
            color = MUTED, fontSize = 12.sp)
        sections.forEach { s ->
            val words = lists.getOrElse(s.which) { emptyList() }
            TermSection(s.title, s.hint, words,
                onEdit = { i -> onEdit(TermEdit(s.which, i, words[i])) },
                onDel = { i -> onReplace(s.which, words.filterIndexed { k, _ -> k != i }) },
                onAdd = { w -> onReplace(s.which, mergeWords(words, w)) })
        }
        Button(onClick = onSave, enabled = !saving, modifier = Modifier.fillMaxWidth()) {
            Text(if (saving) AppI18n.s("保存中…") else AppI18n.s("保存（保存后自动重扫生效）"))
        }
    }
}

/** 一组名单：标题 + 说明 + 胶囊块 + 一条添加输入行。 */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun TermSection(title: String, hint: String, words: List<String>,
                        onEdit: (Int) -> Unit, onDel: (Int) -> Unit, onAdd: (String) -> Unit) {
    var draft by remember { mutableStateOf("") }
    Text(title, color = TXT, fontSize = 14.sp)
    Text(hint, color = MUTED, fontSize = 12.sp)
    if (words.isEmpty()) {
        Text(AppI18n.s("（空）"), color = Color(0xFF6B5F8A), fontSize = 12.sp)
    } else {
        FlowRowCompat(horizontalArrangement = Arrangement.spacedBy(8.dp),
                      verticalArrangement = Arrangement.spacedBy(8.dp)) {
            words.forEachIndexed { i, w -> TermChip(w, { onEdit(i) }, { onDel(i) }) }
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(draft, { draft = it }, singleLine = true,
            colors = appFieldColors(),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { onAdd(draft); draft = "" }),
            placeholder = { Text(AppI18n.s("添加词条"), color = Color(0xFF6B5F8A)) },
            modifier = Modifier.weight(1f))
        TextButton(onClick = { onAdd(draft); draft = "" }) { Text("＋", fontSize = 18.sp) }
    }
}

/** 单个词条胶囊：点文字改，点 ✕ 删（内层 clickable 优先，不会连带触发编辑）。 */
@Composable
private fun TermChip(text: String, onEdit: () -> Unit, onDel: () -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(999.dp))
        .background(Color(0x24FFFFFF))
        .clickable { onEdit() }
        .padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(text, color = TXT, fontSize = 12.sp, maxLines = 1)
        Text("✕", color = MUTED, fontSize = 11.sp,
            modifier = Modifier.clickable { onDel() }
                .padding(horizontal = 8.dp, vertical = 2.dp))
    }
}

@Composable
private fun TermEditDialog(t: TermEdit, onDismiss: () -> Unit, onOk: (String) -> Unit) {
    var v by remember(t) { mutableStateOf(t.text) }
    AlertDialog(onDismissRequest = onDismiss,
        title = { Text(AppI18n.s("编辑词条")) },
        text = {
            OutlinedTextField(v, { v = it }, singleLine = true, colors = appFieldColors(),
                modifier = Modifier.fillMaxWidth())
        },
        confirmButton = { TextButton(onClick = { onOk(v) }) { Text(AppI18n.s("确定")) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(AppI18n.s("取消")) } })
}

/** 输入串按空格/逗号/顿号拆开，逐条并入（已有的词条不重复添加；不区分大小写）。 */
private fun mergeWords(words: List<String>, raw: String): List<String> {
    val add = raw.split(' ', ',', '，', '、', '\n', '\t')
        .map { it.trim() }.filter { it.isNotEmpty() }
    if (add.isEmpty()) return words
    val out = words.toMutableList()
    for (w in add) if (out.none { it.equals(w, true) }) out.add(w)
    return out
}

/** 把第 i 条改成 v；改成名单里已有的词条 = 删掉本条（与网页块化编辑同语义）。 */
private fun replaceAt(words: List<String>, i: Int, v: String): List<String> {
    if (i !in words.indices) return words
    val rest = words.filterIndexed { k, _ -> k != i }
    if (rest.any { it.equals(v, true) }) return rest
    val out = rest.toMutableList()
    out.add(i.coerceAtMost(out.size), v)
    return out
}

private fun saveTermLists(scope: CoroutineScope, ctx: Context, lists: List<List<String>>,
                          onSaving: (Boolean) -> Unit, onSaved: () -> Unit) {
    onSaving(true)
    scope.launch {
        try {
            val msg = withContext(Dispatchers.IO) {
                Api.blacklistSave(lists[L_GROUP], lists[L_BLACK], lists[L_EXEMPT])
            }
            android.widget.Toast.makeText(ctx, msg, android.widget.Toast.LENGTH_SHORT).show()
            onSaved()
        } catch (e: Exception) {
            android.widget.Toast.makeText(ctx, AppI18n.sf("保存失败：%1", e.message),
                android.widget.Toast.LENGTH_SHORT).show()
        }
        onSaving(false)
    }
}
