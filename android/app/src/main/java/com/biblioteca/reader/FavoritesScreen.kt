package com.biblioteca.reader

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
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

/* ================================================================
   喜爱页（3.7.133 四层级：作品/社团/画师/同人）。
   · 标题行下方一颗循环胶囊（切换逻辑与首页信息流同款）：作品→社团→画师→同人；
   · 每层一张卡片墙（/api/favorites/list 统一载荷）；点卡片按层级导航；
   · 卡片上的「❤ 取消喜爱」即层级内取消；卡片浏览页的小爱心负责点亮。
   ================================================================ */

/** 喜爱层级定义：kind（服务端参数）/ 标签（i18n key）/ 空态文案。 */
private data class FavLevel(val kind: String, val label: String, val empty: String)

private val FAV_LEVELS = listOf(
    FavLevel("work", "作品", "还没有喜爱的作品——在社团页/画师页\n点亮卡片右下角的小爱心吧"),
    FavLevel("circle", "社团", "还没有喜爱的社团——在首页\n点亮社团卡右下角的小爱心吧"),
    FavLevel("artist", "画师", "还没有喜爱的画师——去首页「全部画师」\n点亮右下角的爱心吧"),
    FavLevel("original", "同人", "还没有喜爱的同人分区——在首页同人分区\n点亮卡片右下角的小爱心吧"),
)

@OptIn(ExperimentalFoundationApi::class,
    androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun FavoritesScreen(s: AppState,
                    onOpenArtist: (String) -> Unit = {},
                    onOpenCircle: (String) -> Unit = {},
                    onOpenOriginal: (String) -> Unit = {},
                    onOpenReader: (String, String) -> Unit = { _, _ -> },
                    // 3.7.10 喜爱页同样挂全局菜单抽屉（除本地书架外的一级页都要有菜单）
                    onOpenMenu: () -> Unit = {},
                    // 3.6.9 收件箱入口（一级页右上角）
                    onOpenInbox: () -> Unit = {},
                    gridState: LazyGridState = LazyGridState()) {
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    // 3.7.138「原路返回」：层级/快照/搜索词都在 AppState（进二级页返回后原样恢复）；
    // refreshing/loadError 是瞬时态，留在本页 remember。
    val level = s.favoritesLevel
    val items = s.favoritesSnap
    // 3.7.142：搜索词提升为一级页共享（q）——顶栏固定在 pager 之外，翻页不跟着走
    val query = q
    var refreshing by remember { mutableStateOf(false) }
    // 3.7.134：加载失败不再静默吞掉（纪律 §4.4）——错误显示在空态区供用户重试/报障
    var loadError by remember { mutableStateOf("") }
    fun load(keep: Boolean = false) = loadFavList(s, scope, keep,
        onError = { loadError = it }, onDone = { refreshing = false })
    // 返回重进（快照非空）= 旧数据占位 + 后台刷新（3.7.124 收件箱同款）；为空 = 首次/切层后的加载态
    LaunchedEffect(s.favoritesLevel) { load(keep = s.favoritesSnap != null) }
    // 3.7.137：展示列表单点计算（搜索过滤 + FavoritesHub 乐观键集过滤）——点爱心取消后
    // 卡片当场离场、标题/搜索栏计数跟着变，不必等手动下拉刷新。favKeys 为 null
    // （键集尚未加载/加载失败）时不过滤，避免误清整页。
    val favKeys = FavoritesHub.keys[FAV_LEVELS[level].kind]
    val shown = items?.filter {
        it.title.contains(query, ignoreCase = true) && favKeys?.contains(it.key) != false
    }
    // 3.7.142：命中数写回一级顶栏（顶栏在 pager 之外，拿不到本页数据）
    val counter = if (query.isNotBlank() && shown != null) AppI18n.sf("%1 项", shown.size) else ""
    SideEffect { if (level1Counters["favorites"] != counter) level1Counters["favorites"] = counter }
    Column(Modifier.fillMaxSize()) {
        FavoritesBody(level, items, shown, query, gridState, ctx, refreshing, loadError,
            onRefresh = { refreshing = true; load(keep = true) },
            // 切层：清快照（旧层列表对新层是错数据）+ 回顶（只由用户点胶囊触发，
            // 不放 LaunchedEffect——重进页面会把持久化滚动位置清掉）
            onLevel = { s.favoritesSnap = null; s.favoritesLevel = it; q = ""
                scope.launch { gridState.scrollToItem(0) } },
            onRetry = { load() },
            onOpenArtist = onOpenArtist, onOpenCircle = onOpenCircle,
            onOpenOriginal = onOpenOriginal, onOpenReader = onOpenReader)
    }
}

/** 拉取喜爱列表并写回 AppState 快照（3.7.138 抽出还行预算）。
 *  keep=true（重进占位刷新 / 下拉刷新）失败时**保留旧快照**、toast 报错（复用既有
 *  key「加载失败：%1」，compose 坑 #6：不得把旧数据覆写成空列表）；
 *  keep=false（首次/切层）失败走空态报错（onError → FavoritesEmpty）。 */
private fun loadFavList(s: AppState, scope: kotlinx.coroutines.CoroutineScope, keep: Boolean,
                        onError: (String) -> Unit, onDone: () -> Unit) {
    scope.launch {
        if (!keep) { s.favoritesSnap = null; onError("") }
        try {
            s.favoritesSnap = withContext(Dispatchers.IO) {
                Api.favList(FAV_LEVELS[s.favoritesLevel].kind) }
        } catch (e: Exception) {
            if (keep) s.appToast(AppI18n.sf("加载失败：%1", e.message ?: e.toString()))
            else s.favoritesSnap = emptyList()
            onError(e.message ?: e.toString())
        }
        onDone()
    }
}

/** 喜爱页正文（3.7.134 抽出：FavoritesScreen 超函数预算）。 */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun FavoritesBody(levelIdx: Int, items: List<FavItem>?, shown: List<FavItem>?,
                          query: String, gridState: LazyGridState, ctx: android.content.Context,
                          refreshing: Boolean, loadError: String, onRefresh: () -> Unit,
                          onLevel: (Int) -> Unit, onRetry: () -> Unit,
                          onOpenArtist: (String) -> Unit, onOpenCircle: (String) -> Unit,
                          onOpenOriginal: (String) -> Unit,
                          onOpenReader: (String, String) -> Unit) {
    androidx.compose.material3.pulltorefresh.PullToRefreshBox(
        isRefreshing = refreshing, onRefresh = onRefresh,
        modifier = Modifier.fillMaxSize()
    ) {
        val level = FAV_LEVELS[levelIdx]
        FavoritesGrid(level, items, shown, query, gridState, ctx, onRetry = onRetry,
            header = { FavoritesTitle(level, shown, onLevel) },
            onOpenArtist = onOpenArtist, onOpenCircle = onOpenCircle,
            onOpenOriginal = onOpenOriginal, onOpenReader = onOpenReader)
    }
}

/* 3.7.142：FavoritesTopBar 已撤 —— 搜索栏并入 pager 之外的 Level1TopBar（RegionSearchBar.kt）。 */

/** 标题行 + 层级分段胶囊（3.7.134 需求①：改用底部功能栏同款的**切换式**胶囊——
 *  四格并排、点亮格滑色，替代 3.7.133 的单循环胶囊，用户拍板"单胶囊太丑"）。 */
@Composable
private fun FavoritesTitle(level: FavLevel, shown: List<FavItem>?,
                           onLevel: (Int) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(16.dp, 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("❤ " + AppI18n.s("喜爱"), color = Color(0xFFF2EEFA), fontSize = 18.sp,
                modifier = Modifier.weight(1f))
            Text(if (shown == null) "" else AppI18n.sf("%1 项", shown.size),
                color = Color(0xFF9A8FB8), fontSize = 11.sp)
        }
        FavLevelCapsule(FAV_LEVELS.indexOf(level), onLevel,
            modifier = Modifier.padding(top = 10.dp))
    }
}

/** 四格层级胶囊：容器/指示器样式照抄底部功能栏（999 圆角 + ACCENT2 滑色指示器 +
 *  spring 回弹）。3.7.137 规格对齐 BottomCapsule：格宽 76dp、格高 36dp（此前 64/32
 *  与"照抄"的底部功能栏不一致）。 */
@Composable
private fun FavLevelCapsule(active: Int, onLevel: (Int) -> Unit, modifier: Modifier = Modifier) {
    val tabW = 76.dp
    val indicatorX by androidx.compose.animation.core.animateDpAsState(
        targetValue = tabW * active,
        animationSpec = androidx.compose.animation.core.spring(
            dampingRatio = androidx.compose.animation.core.Spring.DampingRatioMediumBouncy,
            stiffness = androidx.compose.animation.core.Spring.StiffnessMediumLow),
        label = "favLevelIndicator")
    Box(modifier
        .clip(RoundedCornerShape(999.dp))
        .background(Color(0xF2140F22))
        .border(1.dp, ACCENT.copy(alpha = 0x33 / 255f), RoundedCornerShape(999.dp))
        .padding(4.dp)) {
        Box(Modifier.offset(x = indicatorX).width(tabW).height(36.dp)
            .clip(RoundedCornerShape(999.dp)).background(ACCENT2))
        Row {
            FAV_LEVELS.forEachIndexed { i, lv ->
                Box(Modifier.width(tabW).height(36.dp).clickable { onLevel(i) },
                    contentAlignment = Alignment.Center) {
                    Text(AppI18n.s(lv.label),
                        color = if (i == active) Color(0xFF1C1433) else Color(0xFF9A8FB8),
                        fontSize = 12.sp, maxLines = 1)
                }
            }
        }
    }
}

/** 喜爱网格：**单一常驻 LazyVerticalGrid**，加载/错误/空态都是跨满 item。
 *  3.7.137 动效修复（用户报"动效丢失"）：旧写法在 shown 为空时整个换成分支 Column，
 *  header（含层级胶囊）的组合槽位随之销毁重建，FavLevelCapsule 里的 animateDpAsState
 *  重新挂载直接跳到目标值——切层时 spring 回弹从未真正播放过。现在网格常驻、
 *  header 槽位稳定，胶囊指示器随层级切换真实滑动画 spring。
 *  顺带兑现"旧数据占位"原则（compose 坑清单 #6）：加载态不再整页替换。
 *  shown 由 FavoritesScreen 单点计算（搜索 + hub 键集过滤），计数与卡片墙永远一致。 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun FavoritesGrid(level: FavLevel, items: List<FavItem>?, shown: List<FavItem>?,
                          query: String, gridState: LazyGridState, ctx: android.content.Context,
                          onRetry: () -> Unit, loadError: String = "", header: @Composable () -> Unit,
                          onOpenArtist: (String) -> Unit, onOpenCircle: (String) -> Unit,
                          onOpenOriginal: (String) -> Unit,
                          onOpenReader: (String, String) -> Unit) {
    LazyVerticalGrid(
        state = gridState,
        columns = GridCells.Adaptive(110.dp),
        contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 4.dp, bottom = 96.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) { header() }
        if (shown == null) {
            item(span = { GridItemSpan(maxLineSpan) }) { FavoritesLoading() }
        } else if (shown.isEmpty()) {
            // query 为空且被过滤光 = 本层已无喜爱（含"最后一项被取消"），给层级空态文案
            item(span = { GridItemSpan(maxLineSpan) }) {
                FavoritesEmpty(items, items.isNullOrEmpty() || query.isBlank(), query, onRetry, level, loadError)
            }
        } else {
            items(shown, key = { it.key }) { f ->
                FavCard(level, f, ctx, onOpenArtist, onOpenCircle, onOpenOriginal, onOpenReader)
            }
        }
    }
}

/** 喜爱页加载态（3.7.137 从整页分支改为网格内跨满 item）。 */
@Composable
private fun FavoritesLoading() {
    Box(Modifier.fillMaxWidth().padding(top = 80.dp), contentAlignment = Alignment.Center) {
        CircularProgressIndicator(color = ACCENT2)
    }
}

/** 喜爱页空体三态（加载失败 / 本层还没喜爱 / 搜索无命中）。 */
@Composable
private fun FavoritesEmpty(items: List<FavItem>?, noFavorites: Boolean,
                           query: String, onRetry: () -> Unit, level: FavLevel,
                           loadError: String = "") {
    Column(Modifier.fillMaxWidth().padding(top = 80.dp),
        horizontalAlignment = Alignment.CenterHorizontally) {
        when {
            loadError.isNotEmpty() -> {
                Text(AppI18n.sf("加载失败：%1", loadError), color = Color(0xFFFF5ED0),
                    fontSize = 12.sp, textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                    modifier = Modifier.padding(horizontal = 20.dp))
                Text("⟳ " + AppI18n.s("点此重试"), color = ACCENT2, fontSize = 12.sp,
                    modifier = Modifier.padding(top = 10.dp).clickable { onRetry() })
            }
            noFavorites -> {
                Text("🤍", fontSize = 34.sp)
                Text(AppI18n.s(level.empty), color = Color(0xFF9A8FB8),
                    fontSize = 12.sp, lineHeight = 18.sp,
                    modifier = Modifier.padding(top = 10.dp))
                Text("⟳ " + AppI18n.s("点此重试"), color = ACCENT2, fontSize = 12.sp,
                    modifier = Modifier.padding(top = 10.dp).clickable { onRetry() })
            }
            else -> Text(AppI18n.sf("没有匹配「%1」的内容", query),
                color = Color(0xFF9A8FB8), fontSize = 12.sp)
        }
    }
}

/** 喜爱卡封面：占位图标/服务端封面 + 新作品角标。 */
@Composable
private fun FavCover(level: FavLevel, f: FavItem) {
    Box(Modifier.fillMaxWidth().aspectRatio(3f / 4f)
        .background(Color(0xFF1C1433)), contentAlignment = Alignment.Center) {
        val ph = when (level.kind) {
            "artist" -> "👤"; "circle" -> "📦"; "original" -> "🎴"; else -> "📄"
        }
        Text(ph, fontSize = 30.sp)
        if (f.coverGroup != null && f.coverWork != null) {
            AsyncImage(model = Api.coverUrl(f.coverGroup!!, f.coverWork!!, f.coverVer),
                contentDescription = f.title, contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize())
        }
        if (f.new > 0) {
            Text(AppI18n.sf("新 %1", f.new), color = Color(0xFF1C1433), fontSize = 9.sp,
                maxLines = 1, modifier = Modifier.align(Alignment.TopEnd).padding(4.dp)
                    .clip(RoundedCornerShape(999.dp)).background(ACCENT2)
                    .padding(horizontal = 6.dp, vertical = 2.dp))
        }
    }
}

/** 喜爱卡（四层统一渲染）：封面 + 标题 ≤2 行 + 末行（左计数/右爱心）。
 *  3.7.138（用户裁决）：层级标签（作品/社团/画师/同人）整行撤掉；作品级带**真实标签**
 *  （🏢 所属社团 + 👤 合作画师 + 🎴 原作，随有随显）——与其他页作品卡同规格。
 *  点卡片按层级导航；点末行爱心即取消（FavoritesHub.toggle 乐观翻转，
 *  键集一变卡片当场离场——3.7.137 起不必再手动下拉刷新）。 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun FavCard(level: FavLevel, f: FavItem, ctx: android.content.Context,
                    onOpenArtist: (String) -> Unit, onOpenCircle: (String) -> Unit,
                    onOpenOriginal: (String) -> Unit,
                    onOpenReader: (String, String) -> Unit) {
    Column(Modifier
        .clip(RoundedCornerShape(10.dp))
        .background(Color(0xFF140F22))
        .clickable {
            when (level.kind) {
                "work" -> onOpenReader(f.key.substringBefore('/'), f.key.substringAfter('/'))
                "circle" -> onOpenCircle(f.key)
                "artist" -> onOpenArtist(f.key)
                "original" -> onOpenOriginal(f.key)
            }
        }) {
        FavCover(level, f)
        Column(Modifier.padding(8.dp)) {
            Text(f.title, color = Color(0xFFF2EEFA), fontSize = 12.sp,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (level.kind == "work") FavWorkTags(f, onOpenCircle, onOpenArtist, onOpenOriginal)
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(AppI18n.sf(if (level.kind == "work") "%1 页" else "%1 部", f.count),
                    color = Color(0xFF9A8FB8), fontSize = 10.sp,
                    modifier = Modifier.weight(1f))
                // 点爱心即取消喜爱（浏览页点爱心是加入，此处同位反向）
                FavHeart(level.kind, f.key, ctx)
            }
        }
    }
}

/** 喜爱页作品卡的真标签行（3.7.138）：社团 + 合作画师 + 原作，一行滑轨、随有随显。 */
@Composable
private fun FavWorkTags(f: FavItem, onOpenCircle: (String) -> Unit,
                        onOpenArtist: (String) -> Unit, onOpenOriginal: (String) -> Unit) {
    if (f.sub.isEmpty() && f.personals.isEmpty() && f.originals.isEmpty()) return
    Row(Modifier.padding(top = 3.dp).horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        if (f.sub.isNotEmpty()) {
            Text("🏢 " + f.sub, color = ACCENT2, fontSize = 10.sp, maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.clip(RoundedCornerShape(999.dp))
                    .background(Color(0x1AFFFFFF))
                    .tagClickable(f.sub) { onOpenCircle(f.sub) }
                    .padding(horizontal = 8.dp, vertical = 2.dp))
        }
        f.personals.forEach { a ->
            Text("👤 " + a, color = ACCENT2, fontSize = 10.sp, maxLines = 1,
                modifier = Modifier.clip(RoundedCornerShape(999.dp))
                    .background(Color(0x1AFFFFFF))
                    .tagClickable(a) { onOpenArtist(a) }
                    .padding(horizontal = 8.dp, vertical = 2.dp))
        }
        WorkOriginalsRow(f.originals, onOpenOriginal)
    }
}
