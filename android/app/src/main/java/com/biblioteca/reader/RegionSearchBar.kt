package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/* ================================================================
   APP 3.7.10：一级界面通用「区域内搜索栏」
   —— 与首页同款药丸交互（点开原地变输入框、✕ 清空），
   搜索范围仅限本页已加载内容（作品/画师/社团本地过滤，不打全库接口）。
   onMenu 传 null 时不渲染「⋯」按钮（本地书架按需求没有菜单）。

   3.7.43 从 Screens31.kt 拆出（与各屏幕同级）：折叠态 pill / 展开态输入框
   是两个独立交互态，各自成函数；右侧 counter/📮/⋯ 挂件随 bar 走。
   ================================================================ */
@Composable
fun RegionSearchBar(query: String, onQueryChange: (String) -> Unit,
                    placeholder: String, onMenu: (() -> Unit)? = null,
                    counter: String = "",
                    // 3.6.9 收件箱入口从抽屉移到一级页右上角（原「未分类」位置）：菜单按钮左侧
                    onOpenInbox: (() -> Unit)? = null,
                    // 3.7.118：二级页形态（本地书架）在搜索栏左侧补返回键，不另起一行页头
                    onBack: (() -> Unit)? = null) {
    var open by remember { mutableStateOf(false) }
    // 3.7.83（用户需求①）：本栏此前没有底色，背景图直接透上来，像"功能栏有透明度"。
    // 3.7.84：改成 `barTint()` —— 主副色压进不透明底色再画渐变，既有颜色又不透背景
    // （比例比首页略低，因为它紧贴在实色 TopBar 下面，太重会像两条不同的带子）。
    Row(Modifier.fillMaxWidth()
        .background(Brush.horizontalGradient(listOf(barTint(ACCENT_TINT), barTint(ACCENT2_TINT))))
        .padding(horizontal = 10.dp, vertical = 4.dp)
        .heightIn(min = TOP_BAR_CONTENT_H),
        verticalAlignment = Alignment.CenterVertically) {
        if (onBack != null) {
            Text("←", color = Color(0xFFF2EEFA), fontSize = 20.sp,
                modifier = Modifier.clickable { onBack() }.padding(end = 6.dp))
        }
        if (!open) {
            SearchPillCollapsed(Modifier.weight(1f), placeholder) { open = true }
        } else {
            SearchPillInput(Modifier.weight(1f), query, placeholder, onQueryChange) { onQueryChange("") }
        }
        if (counter.isNotEmpty()) {
            Text(counter, color = Color(0xFF9A8FB8), fontSize = 11.sp,
                modifier = Modifier.padding(start = 8.dp))
        }
        // 3.7.116 需求③：本地模式取消收件箱入口（其余页面照旧）；
        // 3.7.123：改走 ToolbarSlot，切模式时横向收放（与断网图标同一套）
        if (onOpenInbox != null) ToolbarSlot(!localMode) { InboxButton(onOpenInbox) }
        // 3.9.11：下载图标（📮 右、📵 左）：有任务才挤出，跑完变色等查看
        DownloadBadgeSlot()
        // 3.7.121：断网图标与收件箱并列，顺序与首页一致（📮 在左、📵 在右、⋯ 在最右）
        OfflineBadgeSlot()
        if (onMenu != null) {
            IconButton(onClick = onMenu) { Text("⋯", color = Color(0xFFF2EEFA), fontSize = 20.sp) }
        }
    }
}

/** 折叠态：🔍 + 占位文字的药丸，点一下原地展开。 */
@Composable
internal fun SearchPillCollapsed(modifier: Modifier, placeholder: String, onOpen: () -> Unit) {
    Row(modifier
        .clip(RoundedCornerShape(20.dp))
        .background(CARD_BG2)
        .clickable { onOpen() }
        .padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text("🔍", fontSize = 13.sp)
        Text(" $placeholder", color = Color(0xFF9A8FB8), fontSize = 13.sp,
            maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

/** 展开态：自动对焦的输入框 + 占位提示 + ✕ 清空。 */
@Composable
internal fun SearchPillInput(modifier: Modifier, query: String, placeholder: String,
                             onQueryChange: (String) -> Unit, onClear: () -> Unit) {
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    Row(modifier
        .clip(RoundedCornerShape(20.dp))
        .background(CARD_BG2)
        .padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text("🔍", fontSize = 13.sp)
        BasicTextField(
            value = query, onValueChange = onQueryChange, singleLine = true,
            textStyle = TextStyle(color = Color(0xFFF2EEFA), fontSize = 13.sp),
            cursorBrush = SolidColor(ACCENT),
            modifier = Modifier.weight(1f).padding(start = 6.dp).focusRequester(focus),
            decorationBox = { inner ->
                Box {
                    if (query.isEmpty()) Text(" $placeholder",
                        color = Color(0xFF9A8FB8), fontSize = 13.sp,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    inner()
                }
            })
        Text("✕", color = Color(0xFF9A8FB8), fontSize = 13.sp,
            modifier = Modifier.clickable { onClear() }.padding(start = 8.dp))
    }
}

/* ================================================================
   3.7.142 一级三屏共用顶栏（用户需求③）
   —— 搜索栏**固定在顶部，不随翻页平移**；翻页只动下面的内容，
   这里只把占位描述换成当前 tab 的说法（首页全库搜索 / 续读续读内筛选 / 喜爱层级内筛选）。
   3.7.141 之前搜索栏画在各自页内，pager 一动整条跟着走，看着像"整个界面被拖着换页"。

   底色沿用各自原来的强度（首页是实色带、续读/喜爱是 0.16 淡带），
   所以"固定"没有把三页观感强行拉平；📮/📵/⋯ 三件套与首页原顺序一致（📮 在左、📵 在右、⋯ 最右）。
   ================================================================ */
@Composable
internal fun Level1TopBar(active: String, onOpenInbox: () -> Unit) {
    val placeholder = when (active) {
        "resume" -> AppI18n.s("搜索在读的作品 / 社团")
        "favorites" -> AppI18n.s("筛选喜爱的内容")
        else -> AppI18n.s("搜索社团 / 作品 / 画师 / 标签")
    }
    // 3.7.144（用户裁定）：三屏顶栏必须是**同一条**——高度按续读/喜爱的 4dp，
    // 颜色按首页的 barTint 默认浓度（0.22）。别再按 tab 分叉。
    // 历史：合并前首页是 8dp + 0.22、续读/喜爱是 4dp + 0.16，两套外观在各自页里都能自洽，
    // 3.7.142 合并后并排放在 pager 上就露馅了（用户："首页的更宽，其他一级页的更窄"）。
    AppTopBarShell {
        if (!searchOpen) {
            SearchPillCollapsed(Modifier.weight(1f), placeholder) { searchOpen = true }
        } else {
            SearchPillInput(Modifier.weight(1f), q, placeholder, { q = it }) { level1ClearSearch() }
        }
        val counter = level1Counters[active].orEmpty()
        if (counter.isNotEmpty()) {
            Text(counter, color = Color(0xFF9A8FB8), fontSize = 11.sp,
                modifier = Modifier.padding(start = 8.dp))
        }
        // 3.7.123 的收放动效原样保留（与断网图标同一套 fadeIn/expandHorizontally）
        ToolbarSlot(!localMode) { InboxButton(onOpenInbox) }
        DownloadBadgeSlot()      // 3.9.11：下载图标，与断网图标同一套进出动效
        OfflineBadgeSlot()
        IconButton(onClick = { appDrawerOpen = true }) {
            Text("⋯", color = Color(0xFFF2EEFA), fontSize = 20.sp)
        }
    }
}

/** 关掉搜索并清空（一级页共用）。切 tab 也走这里：上一页的词不该把下一页直接过滤空。 */
internal fun level1ClearSearch() {
    searchOpen = false
    q = ""
    sGroups = emptyList(); sWorks = emptyList(); sAuthors = emptyList()
}
