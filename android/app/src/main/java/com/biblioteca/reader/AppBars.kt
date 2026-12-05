@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class, androidx.compose.foundation.ExperimentalFoundationApi::class)
package com.biblioteca.reader

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandHorizontally
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkHorizontally
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items as lazyRowItems
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.TextButton
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import coil.Coil
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.CoroutineScope

/** 排序条（3.7.140 改胶囊切换式）：一个凹槽 + 滑动指示器，档位关系一眼可见。
 *
 *  旧形态是"一排各自独立的圆角按钮"——每格自带边框与底色，看着像一串可点链接，
 *  而不是"同一组的几档"；窄屏还会和方向键挤（用户报过"按键被挤坏"）。
 *  现在照喜爱页层级胶囊 / 底部功能栏的规格（999 圆角凹槽 + ACCENT2 指示器 + spring），
 *  社团 / 分区 / 作品列表三处共用本函数，改一处全生效。
 *
 *  保留项（别因为换了外观就丢）：
 *  * 档位行仍可横滑（4 档 + 长译文在窄屏会溢出），**方向键固定在右侧不跟着滚**
 *    ——这是 3.7.41 用户明确要求的。
 *  * 格宽固定：指示器靠 offset 平移，宽度不一就没法用同一个位移表达；
 *    72dp 是按最长的「最近入库 / 文件大小」（11sp × 4 字）量的。 */
private val SORT_SEG_W = 72.dp
private val SORT_SEG_H = 30.dp

@Composable
internal fun SortBar(modes: List<Pair<String, String>>, mode: String, asc: Boolean,
                     onSort: (String, Boolean) -> Unit, dirLabel: String, onDir: () -> Unit,
                     modifier: Modifier = Modifier) {
    val idx = modes.indexOfFirst { it.first == mode }.coerceAtLeast(0)
    val indicatorX by androidx.compose.animation.core.animateDpAsState(
        targetValue = SORT_SEG_W * idx,
        animationSpec = androidx.compose.animation.core.spring(
            dampingRatio = androidx.compose.animation.core.Spring.DampingRatioMediumBouncy,
            stiffness = androidx.compose.animation.core.Spring.StiffnessMediumLow),
        label = "sortIndicator")
    Row(modifier.fillMaxWidth().padding(horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.clip(RoundedCornerShape(999.dp))
                .background(Color(0xF2140F22))
                .border(1.dp, ACCENT.copy(alpha = 0x33 / 255f), RoundedCornerShape(999.dp))
                .padding(3.dp)) {
                // 指示器在文字层之下：切换档位时它 spring 滑过去，文字颜色随之翻转
                Box(Modifier.offset(x = indicatorX).width(SORT_SEG_W).height(SORT_SEG_H)
                    .clip(RoundedCornerShape(999.dp)).background(ACCENT2))
                Row {
                    modes.forEach { (m, label) ->
                        val on = mode == m
                        Box(Modifier.width(SORT_SEG_W).height(SORT_SEG_H)
                            .clickable { onSort(m, asc) },
                            contentAlignment = Alignment.Center) {
                            Text(label, color = if (on) Color(0xFF1C1433) else MUTED,
                                fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
            }
        }
        Text(dirLabel, color = ACCENT_TINT, fontSize = 11.sp, maxLines = 1,
            modifier = Modifier.padding(start = 6.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(ACCENT_TINT.copy(alpha = 0x22 / 255f))
                .border(1.dp, ACCENT_TINT, RoundedCornerShape(999.dp))
                .clickable { onDir() }
                .padding(horizontal = 8.dp, vertical = 6.dp))
    }
}

/* ================================================================
   3.7.145 全 App 顶栏统一壳（用户需求①："所有顶栏全部统一样式"）
   —— 底色 / 内边距 / 内容行高都只在这里定义一次。

   统一前的账（同一个 App 里四套顶栏）：
   * 一级三屏：barTint 0.22 渐变 + 10/4 内边距 + 56dp 搜索药丸；
   * 二级页（社团/画师/分区/收件箱/统计/下载）：**无底色** + 16/12 内边距 + 18sp 标题；
   * 本地书架：barTint 0.16 渐变 + 10/4 + 搜索药丸；
   * 设置页：不是顶栏（整页滚动），不参与统一。
   现在统一起点 = 一级三屏那条：底色 barTint 0.22、内边距 10/4、内容行 56dp
   （标题型的页面用 heightIn 补齐，视觉上与搜索药丸那条齐平）。
   ================================================================ */

/** 顶栏内容行高：与一级页搜索药丸同高（56dp），标题型顶栏靠它补齐。 */
internal val TOP_BAR_CONTENT_H = 56.dp

/** 顶栏外壳：底色 + 内边距 + 最小行高。所有页面顶栏都必须套它。 */
@Composable
internal fun AppTopBarShell(content: @Composable RowScope.() -> Unit) {
    Row(Modifier.fillMaxWidth()
        .background(Brush.horizontalGradient(listOf(barTint(ACCENT_TINT), barTint(ACCENT2_TINT))))
        .padding(horizontal = 10.dp, vertical = 4.dp)
        .heightIn(min = TOP_BAR_CONTENT_H),
        verticalAlignment = Alignment.CenterVertically, content = content)
}

/** 二级页标准顶栏：← + 标题 + 右侧挂件（各页原来各自拼的 ⇦+标题行全部收敛到这里）。 */
@Composable
internal fun PageTopBar(title: String, onBack: () -> Unit,
                        trailing: (@Composable RowScope.() -> Unit)? = null) {
    AppTopBarShell {
        Text("←", color = TXT, fontSize = 20.sp,
            modifier = Modifier.clickable { onBack() }.padding(end = 10.dp))
        Text(title, color = TXT, fontSize = 18.sp, maxLines = 1,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        trailing?.invoke(this)
    }
}

/** 页面右上角的胶囊按钮（3.6.152）：分区页「＋ 添加」的规格，现也用于「⛏ 联网获取」。
 *  字色 ACCENT / 13sp、底色 ACCENT 22% 扁透明、999 圆角、10×4 内边距——两个入口同一套。 */
@Composable
internal fun TopChip(label: String, onClick: () -> Unit) {
    Text(label, color = ACCENT, fontSize = 13.sp, maxLines = 1,
        modifier = Modifier.clip(RoundedCornerShape(999.dp))
            .background(ACCENT.copy(alpha = 0x33 / 255f))
            .clickable { onClick() }
            .padding(horizontal = 10.dp, vertical = 4.dp))
}

/** 画师/原作分区排序条（保留原函数名，调用点不变）。 */
@Composable
internal fun FeedSortBar(mode: String, asc: Boolean, onSort: (String, Boolean) -> Unit,
                        showCreated: Boolean = false) {
    // 画师视图没有"创建次序"档；此时默认态 created 按"作品数量"高亮，行为也一致
    val eff = if (!showCreated && mode == "created") "works" else mode
    // 3.6.152：与社团排序条同口径——箭头固定朝下，只有文字随"维度 + 方向"变。
    // 旧版这里是 ↑/↓ 翻转，且 created/latest 共用"由少到多"一句（维度名与方向说明打架）。
    val dirLabel = if (eff == "works") {
        if (asc) AppI18n.s("↓ 由少到多") else AppI18n.s("↓ 由多到少")
    } else {
        if (asc) AppI18n.s("↓ 由旧到新") else AppI18n.s("↓ 由新到旧")
    }
    val modes = buildList {
        if (showCreated) add("created" to AppI18n.s("创建次序"))
        add("works" to AppI18n.s("作品数量"))
        add("latest" to AppI18n.s("最新入库"))
    }
    // 方向键只翻方向、不换维度：传 eff 而不是 raw mode，画师视图点方向键不会顺手切档
    SortBar(modes, eff, asc, onSort, dirLabel, onDir = { onSort(eff, !asc) })
}

/** 社团排序条：最近入库 / 创建时间 / 作品数量 + 方向键。
 *  3.6.166：**去掉「文件大小」档**——用户要求大小排序只在分区内部按作品排，
 *  社团层面不需要。存量偏好存着 size 的，AppState 里已回落成 updated。 */
@Composable
internal fun CircleSortBar(mode: String, asc: Boolean, onSort: (String, Boolean) -> Unit) {
    val modes = listOf("updated" to AppI18n.s("最近入库"), "created" to AppI18n.s("创建时间"),
                       "count" to AppI18n.s("作品数量"))
    // 3.6.151：**箭头固定朝下**（表示列表从上到下的方向），只有文字随正/倒序变。
    // 用户明确要求：箭头跟着翻转会让人误以为排序维度变了，实际只是顺序反过来。
    val dirLabel = when {
        mode == "count" -> if (asc) AppI18n.s("↓ 由少到多") else AppI18n.s("↓ 由多到少")
        else -> if (asc) AppI18n.s("↓ 由旧到新") else AppI18n.s("↓ 由新到旧")
    }
    SortBar(modes, mode, asc, onSort, dirLabel, onDir = { onSort(mode, !asc) })
}


/* ---- 一级界面切换胶囊（对齐官方 wnacg 底部导航形态）：滑动指示器 + spring 物理回弹 ----
   指示器是一枚独立滑块，切换时以 spring 动画滑到目标 tab（官方同款"丝滑"手感）。
   3.7.116：普通模式去掉「本地」tab（改由品牌卡左滑切换模式）。
   3.7.118：书架降为二级页 —— 本地模式的首页就是本地库，再给一格等于同一库的第二份入口。
   3.7.119：本地模式再去掉「喜爱」（服务端关注表，本地无对应物）。 */

/** tab 元数据：路由 key → (名称, emoji)——名称走 AppI18n.s（3.7.73 多语言）。 */
internal val TAB_LABELS = listOf(   // i18n:data 名称是 key，显示处统一 AppI18n.s
    Triple("home", "书库", "📚"),   // i18n:data key 定义，显示处统一 AppI18n.s
    Triple("resume", "续读", "📖"),   // i18n:data key 定义，显示处统一 AppI18n.s
    Triple("favorites", "喜爱", "❤"),   // i18n:data key 定义，显示处统一 AppI18n.s
)

/** 单格宽度（3.7.76：66dp 放不下俄语等长译文、下行被裁半，放宽到 76dp + maxLines=1 兜底）。 */
private val CAPSULE_TAB_W = 76.dp

@Composable
fun BottomCapsule(active: String, onHome: () -> Unit, onResume: () -> Unit,
                  onFavorites: () -> Unit = {}, modifier: Modifier = Modifier) {
    // 3.7.122：三格结构固定，「喜爱」在本地模式里是**横向缩回**而不是瞬间消失 ——
    // 与工具栏断网图标同一套 fadeIn/expandHorizontally（用户点名的动效）。
    // 指示器索引只在当前模式可见的格里找，切到本地模式时不会指向已被收掉的那一格。
    val shown = if (localMode) TAB_LABELS.dropLast(1) else TAB_LABELS
    val activeIdx = shown.indexOfFirst { it.first == active }.coerceAtLeast(0)
    // spring 物理动画：MediumBouncy 阻尼 = 官方那种带一点回弹的丝滑滑动
    val indicatorX by androidx.compose.animation.core.animateDpAsState(
        targetValue = CAPSULE_TAB_W * activeIdx,
        animationSpec = androidx.compose.animation.core.spring(
            dampingRatio = androidx.compose.animation.core.Spring.DampingRatioMediumBouncy,
            stiffness = androidx.compose.animation.core.Spring.StiffnessMediumLow),
        label = "capsuleIndicator")
    Box(modifier.clip(RoundedCornerShape(999.dp))
        .background(Color(0xF2140F22))
        .border(1.dp, ACCENT.copy(alpha = 0x33 / 255f), RoundedCornerShape(999.dp))
        .padding(4.dp)) {
        // 滑动指示器（在 tab 内容层之下）
        Box(Modifier.offset(x = indicatorX).width(CAPSULE_TAB_W).height(36.dp)
            .clip(RoundedCornerShape(999.dp)).background(ACCENT2))
        Row {
            CapsuleCell("home", active, onHome)
            CapsuleCell("resume", active, onResume)
            // 3.7.122：末尾这格按模式展开/缩回，胶囊整体宽度随之平滑变化（居中，两侧一起收）
            AnimatedVisibility(visible = !localMode,
                enter = fadeIn() + expandHorizontally(expandFrom = Alignment.Start),
                exit = fadeOut() + shrinkHorizontally(shrinkTowards = Alignment.Start)) {
                CapsuleCell("favorites", active, onFavorites)
            }
        }
    }
}

/** 单个 tab 格（3.7.122 从 BottomCapsule 抽出：加了展开动画后主体逼近 50 行预算）。 */
@Composable
private fun CapsuleCell(key: String, active: String, onClick: () -> Unit) {
    val on = key == active
    val tab = TAB_LABELS.firstOrNull { it.first == key }
    Box(Modifier.width(CAPSULE_TAB_W).height(36.dp).clickable { onClick() },
        contentAlignment = Alignment.Center) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            // 3.7.73：文案走 AppI18n.s（tab 名/图标查表，随语言切换即时重组）
            Text(tab?.third ?: "", fontSize = 13.sp,
                color = if (on) Color(0xFF1C1433) else Color(0xFF9A8FB8))
            // 3.7.76：maxLines=1 —— 修复长译文折成两行、下行被胶囊裁一半
            Text(AppI18n.s(tab?.second ?: ""),
                color = if (on) Color(0xFF1C1433) else Color(0xFF9A8FB8), fontSize = 12.sp,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

// 抽屉里的整行菜单条目（仿侧边栏样式，整行可点）
@Composable
fun DrawerRow(text: String, onClick: () -> Unit) {
    Text(text, color = Color(0xFFF2EEFA), fontSize = 15.sp,
        modifier = Modifier.fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 20.dp, vertical = 14.dp))
}

/* 3.7.110 内测模式：抽屉里的开关行。
   整行可点（不是只有开关能点）——手机上 15sp 的文字比开关本体好按。
   配色显式指定：抽屉是固定深底（0xFF140F22），Material 默认的 secondaryContainer
   在这个底色上几乎看不见，与 DrawerRow 的显式 0xFFF2EEFA 同理。 */
@Composable
fun DrawerSwitchRow(text: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth()
        .clickable { onChange(!checked) }
        .padding(horizontal = 20.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(text, color = Color(0xFFF2EEFA), fontSize = 15.sp)
        Spacer(Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Color(0xFFFFFFFF),
                checkedTrackColor = ThemePrefs.accent,
                uncheckedThumbColor = Color(0xFFB9AFD0),
                uncheckedTrackColor = Color(0xFF2A2340)))
    }
}

/* ---- 3.7.121 断网图标（对齐 Windows 任务栏 / Edge 工具栏那颗插件图标）----
   用户要求放在**顶部搜索工具栏里、与收件箱并列**，断网时从工具栏里挤出来，点一下给提示。
   3.7.120 曾把它挂在底部功能栏右上方，位置不对（用户：那是右下角，不是右上角）。
   尺寸与收件箱 📮 同规格（15sp + 6dp 横距），所以两者视觉上是一条线上的两个图标。 */
@Composable
fun OfflineBadge() {
    val ctx = LocalContext.current
    Text("📵", fontSize = 15.sp, color = Color(0xFFFFC86B),
        modifier = Modifier.clickable {
            toast(ctx, AppI18n.s("当前联网模式不可用"))
        }.padding(horizontal = 6.dp))
}

/** 工具栏里可收放的挂件槽位（3.7.123）：收件箱与断网图标共用同一套进出动画 ——
 *  切模式 / 断网 / 恢复时它们横向挤出或缩回，而不是瞬间出现消失（用户要求两者动效一致）。 */
@Composable
fun ToolbarSlot(visible: Boolean, content: @Composable () -> Unit) {
    AnimatedVisibility(visible = visible,
        enter = fadeIn() + expandHorizontally(expandFrom = Alignment.Start),
        exit = fadeOut() + shrinkHorizontally(shrinkTowards = Alignment.Start)) {
        content()
    }
}

/** 收件箱入口（与断网图标同规格：16sp + 6dp 横距，工具条上一条线）。 */
@Composable
fun InboxButton(onClick: () -> Unit) {
    Text("📮", color = Color(0xFFF2EEFA), fontSize = 16.sp,
        modifier = Modifier.clickable { onClick() }.padding(horizontal = 6.dp))
}

/** 断网图标槽位：本地模式下与收件箱一起收起。 */
@Composable
fun OfflineBadgeSlot() {
    ToolbarSlot(!localMode && appOnline == false) { OfflineBadge() }
}

/* ---- 3.5.0 作品卡阅读角标（与网页 makeWorkCard 同款语义，双端对称）----
   右上：✓已读（绿）/ 读n（上次读到第 n+1 页）；左上：新（基线后新入库）。
   联网那份未加载（离线/首次）时整体静默，不占位。
   3.7.117：本地模式改读本地书架进度镜像（本地作品不上报服务端），「新」角标只属于联网口径。 */
@Composable
fun BoxScope.ReadingBadges(group: String, work: String, wm: Boolean = false) {
    if (wm) WmBadge(true)          // 3.9.6：水印是事实，与阅读进度无关，始终显示
    val rd = if (localMode) ReadingHub.localRdOf("$group/$work")
             else if (ReadingHub.loaded) ReadingHub.rdOf(group, work) else null
    if (rd != null) {
        Text(if (rd.f) AppI18n.s("✓ 已读") else AppI18n.sf("读%1", rd.p + 1),
            color = if (rd.f) Color(0xFF7FD4A8) else Color(0xFFCFC4E8),
            fontSize = 9.sp, maxLines = 1,
            modifier = Modifier.align(Alignment.TopEnd).padding(4.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(Color(0xB3060411)).padding(horizontal = 6.dp, vertical = 2.dp))
    }
    if (!localMode && ReadingHub.isNew(group, work)) {
        Text(AppI18n.s("新"), color = Color(0xFF1C1433), fontSize = 9.sp,
            modifier = Modifier.align(Alignment.TopStart).padding(4.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(ACCENT2).padding(horizontal = 6.dp, vertical = 2.dp))
    }
}

/** 3.9.6：封面左下角「含水印」标签（与网页 .wm-badge 同一位置与配色）。
 *  只表示"内页底部有站点水印"，不是错误——点进阅读器照样能看。 */
@Composable
fun BoxScope.WmBadge(on: Boolean) {
    if (!on) return
    Text(AppI18n.s("含水印"), color = Color(0xFFE8C886), fontSize = 9.sp, maxLines = 1,
        modifier = Modifier.align(Alignment.BottomStart).padding(4.dp)
            .clip(RoundedCornerShape(999.dp))
            .background(Color(0xA8000000)).padding(horizontal = 6.dp, vertical = 2.dp))
}

// 长按卡片弹出的操作菜单：面板与卡片左右边缘对齐（卡片过窄时居中放宽）、底边贴卡片底边，
// 完全位于卡片上方淡入；点空白遮罩关闭

/** 抽屉里只能联网成立的一组入口（导入 / 统计 / 两个下载器 / 黑名单 / 别名登记）。
 *  3.7.119 拆出来是为了让本地模式用一个 if 整块隐去，而不是给每行加判断（AppDrawerPanel 有 50 行预算）。 */
@Composable
internal fun DrawerOnlineRows(s: AppState) {
    DrawerRow("📥 " + AppI18n.s("导入文件")) { appDrawerOpen = false; s.requireOnline { s.nav(Screen.Import) } }
    DrawerRow("📊 " + AppI18n.s("统计")) { appDrawerOpen = false; s.requireOnline { s.nav(Screen.Stats) } }
    DrawerRow("🕷 " + AppI18n.s("清单下载器")) { appDrawerOpen = false; s.requireOnline { s.nav(Screen.Crawl) } }
    // 3.7.59：新爬虫独立入口（与清单爬虫各跑各的；分区页右上角也是同一个入口）
    DrawerRow("⛏ " + AppI18n.s("搜索下载器")) {
        appDrawerOpen = false; s.requireOnline { s.nav(Screen.Probe("author", "")) }
    }
    // 3.9.13：改名「词条名单」——里面已经不止黑名单（汉化组关键词 / 黑名单 / 豁免三份）
    DrawerRow("🚫 " + AppI18n.s("词条名单")) { appDrawerOpen = false; s.requireOnline { s.nav(Screen.Blacklist) } }
    // 3.8.0：外部库（另一个磁盘目录）——与网页右上角「📂 外部库」同一入口，只能联网用
    DrawerRow("📂 " + AppI18n.s("外部库")) {
        appDrawerOpen = false; s.requireOnline { s.nav(Screen.ExtLib) }
    }
    DrawerRow("🏷 " + AppI18n.s("别名登记")) { appDrawerOpen = false; s.requireOnline { s.nav(Screen.Aliases) } }
}
