@file:OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class,
    androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.biblioteca.reader

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/* 3.7.48：从 MainActivity.kt 搬出（3.7.46）后二次拆分（首页：搜索栏 + 三种信息流 + 每日推荐）。
 * 原函数 607 行 / cc 72；本批按职责拆成 4 个文件（FeaturesHome / Feeds / Search / Recs），
 * 并把每个函数拆到 ≤50 行，以满足 2026-10-20 用户拍板、本批落地的新阈值（单函数 ≤50 行）。
 * 首页搜索态是 MainActivity.kt 的文件级顶层变量（searchOpen / q / sGroups …），同 package 直接引用。 */

/* 3.7.10：功能抽屉已提升到 App() 层（appDrawerOpen 全局开关）：续读/喜爱页的「⋯」与左滑手势都能
 * 唤出同一个抽屉。下方 onOpenImport/onOpenStats/onOpenInbox/onOpenCrawl/onOpenBlacklist/
 * onOpenMaintenance/onSettings 参数位保留仅为兼容，暂无人使用。 */
@Composable
fun HomeScreen(lib: Api.Library?, error: String, gridState: LazyGridState,
               feedMode: String = "circles", onCycleFeed: () -> Unit = {},
               artists: List<Api.ArtistItem>? = null,
               originals: List<Api.OriginalItem>? = null,
               onOpenArtist: (String) -> Unit = {}, onOpenOriginal: (String) -> Unit = {},
               onAddOriginal: () -> Unit = {},
               onLongPressOriginal: (String, IntRect) -> Unit = { _, _ -> },
               onFeedRetry: () -> Unit = {},
               feedSort: String = "created", feedSortAsc: Boolean = false,
               onFeedSort: (String, Boolean) -> Unit = { _, _ -> },
               sortMode: String, sortAsc: Boolean, onSort: (String, Boolean) -> Unit,
               onLoad: (Boolean) -> Unit,
               homeTick: Int = 0,   // 3.7.67 下拉刷新收尾完成拍：loadHome 每轮必 bump
               onOpen: (String) -> Unit, onOpenReader: (String, String) -> Unit,
               onSettings: () -> Unit,
               onOpenShelf: () -> Unit = {},
               onOpenStats: () -> Unit = {},
               onOpenInbox: () -> Unit = {},
               onOpenImport: () -> Unit, onOpenCrawl: () -> Unit,
               onOpenBlacklist: () -> Unit,
               onOpenMaintenance: () -> Unit = {},
               onLongPressCircle: (String, IntRect) -> Unit,
               onLongPressArtist: (String, IntRect) -> Unit = { _, _ -> },
               onLongPressRecWork: (String, String, IntRect) -> Unit = { _, _, _ -> },
               onLongPressWork: (String, String, IntRect) -> Unit = { _, _, _ -> }) {
    // 3.7.67：refreshing 收归本域（3.7.66 经包装函数 Boolean 返回、普通局部变量接住——包装函数内
    // 复位只重组包装函数自己，isRefreshing 翻不了、箭头收不起来）；收箭头挂 homeTick 完成拍
    HomeFirstLoad(lib, onLoad); var refreshing by remember { mutableStateOf(false) }
    LaunchedEffect(homeTick) { if (homeTick > 0) refreshing = false }
    HomeSearchEffect()
    BackHandler(enabled = searchOpen) { searchOpen = false; q = "" }
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize()) {
            // 3.7.120：原来的离线黄色横幅已撤（它插入时会顶动整页，打断左右滑英雄卡的手感），
            // 断网状态改由底部功能栏右侧的断网徽标表达，见 AppBars.kt 的 OfflineBadge。
            // 下拉刷新：列表顶部下拉触发重新加载
            PullToRefreshBox(isRefreshing = refreshing, onRefresh = { refreshing = true; onLoad(true) },
                modifier = Modifier.fillMaxSize()) {
                HomeBody(lib, error, gridState, feedMode, onCycleFeed, artists, originals,
                    onOpenArtist, onOpenOriginal, onAddOriginal, onLongPressOriginal,
                    onFeedRetry, feedSort, feedSortAsc, onFeedSort, sortMode, sortAsc, onSort,
                    onOpen, onOpenReader, onLongPressCircle, onLongPressArtist, onLongPressRecWork,
                    onLongPressWork, onLoad)
            }
        }
    }
}

/** 首页无缓存首拉（3.7.48 从 HomeScreen 抽出）。3.7.66 前身 rememberHomeRefresh 还经手
 *  refreshing 并以 Boolean 返回——见 HomeScreen 内 3.7.67 注释，refreshing 已收归本域。 */
@Composable
private fun HomeFirstLoad(lib: Api.Library?, onLoad: (Boolean) -> Unit) {
    LaunchedEffect(Unit) { if (lib == null) onLoad(false) }
}

/** 首页内联搜索的防抖拉取（3.7.48：从 HomeScreen 抽出的 LaunchedEffect）。 */
@Composable
private fun HomeSearchEffect() {
    LaunchedEffect(q) {
        if (q.isNotBlank()) {
            delay(300)   // 防抖
            searching = true; searchError = ""
            try {
                // 3.7.117：本地模式走本地条目投影（同形三段结果），其余照旧打服务端。
                val (gs, ws, au) = withContext(Dispatchers.IO) { LocalLibrary.searchForMode(q.trim()) }
                sGroups = gs; sWorks = ws; sAuthors = au
            } catch (e: Exception) { searchError = e.message ?: e.toString() }
            searching = false
        }
    }
}

/** 首页内容分发（3.7.48：从 HomeScreen 抽出的 when 分支）。 */
@Composable
private fun HomeBody(lib: Api.Library?, error: String, gridState: LazyGridState,
                    feedMode: String, onCycleFeed: () -> Unit,
                    artists: List<Api.ArtistItem>?, originals: List<Api.OriginalItem>?,
                    onOpenArtist: (String) -> Unit, onOpenOriginal: (String) -> Unit,
                    onAddOriginal: () -> Unit, onLongPressOriginal: (String, IntRect) -> Unit,
                    onFeedRetry: () -> Unit,
                    feedSort: String, feedSortAsc: Boolean, onFeedSort: (String, Boolean) -> Unit,
                    sortMode: String, sortAsc: Boolean, onSort: (String, Boolean) -> Unit,
                    onOpen: (String) -> Unit, onOpenReader: (String, String) -> Unit,
                    onLongPressCircle: (String, IntRect) -> Unit,
                    onLongPressArtist: (String, IntRect) -> Unit,
                    onLongPressRecWork: (String, String, IntRect) -> Unit,
                    onLongPressWork: (String, String, IntRect) -> Unit, onLoad: (Boolean) -> Unit) {
    when {
        // 内联搜索结果：输入非空时直接替换主页内容（有关闭键，不是死路）
        searchOpen && q.isNotBlank() -> HomeSearchResults(onOpen, onOpenArtist, onOpenReader,
            onLongPressCircle, onLongPressArtist, onLongPressWork)
        error.isNotEmpty() -> HomeFallback(lib) { HomeErrorState(error, onLoad) }
        lib == null -> HomeFallback(lib) { HomeLoadingState() }
        lib!!.groups.isEmpty() -> HomeFallback(lib) { HomeEmptyState() }
        else -> HomeGrid(lib, gridState, feedMode, onCycleFeed, artists, originals, onOpenArtist,
            onOpenOriginal, onAddOriginal, onLongPressOriginal, onFeedRetry,
            feedSort, feedSortAsc, onFeedSort, sortMode, sortAsc, onSort, onOpen, onOpenReader,
            onLongPressCircle, onLongPressRecWork)
    }
}

/** 首页兜底态（加载中 / 加载失败 / 空库）的外壳：**首项永远是 Hero 横幅**。
 *
 *  3.7.119 实测事故：断网时首页只走得到「加载失败」分支，而 Hero 原本只挂在正常网格的表头上，
 *  于是横幅根本不渲染 —— 用户失去了切进本地模式的唯一入口，被锁在一个连不上服务器的界面里。
 *  兜底态不滚动，所以这里用固定 Column 而不是 Lazy 表头。 */
@Composable
private fun HomeFallback(lib: Api.Library?, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().padding(horizontal = 10.dp)) {
        HomeHeroBanner(lib)
        Box(Modifier.fillMaxWidth().weight(1f)) { content() }
    }
}

/** 加载失败态（3.7.48 抽出；3.7.119 改居中以适配兜底外壳）。 */
@Composable
private fun HomeErrorState(error: String, onLoad: (Boolean) -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(AppI18n.sf("加载失败：%1", error), color = Color(0xFFFF5ED0), fontSize = 13.sp)
            Text("⟳ " + AppI18n.s("重试"), color = Color(0xFF9A8FB8), fontSize = 14.sp,
                modifier = Modifier.padding(top = 18.dp).clickable { onLoad(true) })
        }
    }
}

/** 文库加载中态（3.7.48 抽出）。 */
@Composable
private fun HomeLoadingState() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        CircularProgressIndicator(color = ACCENT)
    }
}

/** 空库态（3.7.119 从 HomeBody 的 when 分支提出来，好让它也能带 Hero）。 */
@Composable
private fun HomeEmptyState() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        // 本地模式的空库是「还没下载过」，复用书架空态的同一句提示（七语已有）。
        Text(if (localMode) AppI18n.s("在首页/社团页长按作品，选择「下载到本地」")
             else AppI18n.s("文库为空"), color = Color(0xFF9A8FB8))
    }
}

/** 首页主网格：表头推荐 + 三种信息流（3.7.48 从 HomeScreen 抽出）。 */
@Composable
private fun HomeGrid(lib: Api.Library, gridState: LazyGridState, feedMode: String,
                    onCycleFeed: () -> Unit, artists: List<Api.ArtistItem>?,
                    originals: List<Api.OriginalItem>?, onOpenArtist: (String) -> Unit,
                    onOpenOriginal: (String) -> Unit, onAddOriginal: () -> Unit,
                    onLongPressOriginal: (String, IntRect) -> Unit,
                    onFeedRetry: () -> Unit,
                    feedSort: String, feedSortAsc: Boolean, onFeedSort: (String, Boolean) -> Unit,
                    sortMode: String, sortAsc: Boolean, onSort: (String, Boolean) -> Unit,
                    onOpen: (String) -> Unit, onOpenReader: (String, String) -> Unit,
                    onLongPressCircle: (String, IntRect) -> Unit,
                    onLongPressRecWork: (String, String, IntRect) -> Unit) {
    // 社团排序：最近入库 / 创建时间 / 作品数量（+ 倒序）——本地排序，切换即时生效。
    // 3.7.131：remember 缓存——首页任何重组（如切模式的镶边渐变）都不再重排 745 个社团。
    val shownGroups = remember(lib.groups, sortMode, sortAsc) {
        Api.sortCircles(lib.groups, sortMode, sortAsc)
    }
    // 3.7.131：分区条目的横向换页位移直接绑 HomeFx.grid（单例 Animatable）——
    // 位移只在 graphicsLayer 绘制 lambda 里读，动画逐帧零重组；滑出/滑入编排归 HomeFx。
    // 3.7.132 修"滑一半就消失"：位移基准必须用**网格全宽**——此前误用条目自身宽度
    // （~一张卡），旧内容只挪一张卡就被换掉、新内容也从半程冒出来（用户实测报障）。
    val gridW = remember { mutableIntStateOf(0) }
    val fx: () -> Modifier = { Modifier.graphicsLayer { translationX = gridW.intValue * HomeFx.grid.value } }
    LazyVerticalGrid(
        state = gridState,
        columns = GridCells.Adaptive(110.dp),
        contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 10.dp, bottom = 96.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
        modifier = Modifier.fillMaxSize().onSizeChanged { gridW.intValue = it.width }
    ) {
        // 横幅与每日推荐作为表头条目：随内容一起滚出屏幕
        homeRecsSection(lib, feedMode, onOpenReader, onLongPressRecWork, onCycleFeed,
            sortMode, sortAsc, onSort, feedSort, feedSortAsc, onFeedSort)
        // 3.3.0 按信息流模式分流:全部社团 / 全部画师 / 原作分区
        when (feedMode) {
            "artists" -> homeArtistFeed(artists, feedSort, feedSortAsc, onFeedRetry, onOpenArtist, fx)
            "originals" -> homeOriginalFeed(originals, feedSort, feedSortAsc, onFeedRetry, onAddOriginal, onOpenOriginal, onLongPressOriginal, fx)
            else -> homeGroupFeed(shownGroups, onOpen, onLongPressCircle, fx)
        }
    }
}

/* 3.7.142：首页自己的搜索栏（HomeSearchBar / homeCloseSearch）已撤——
   搜索栏与 📮/📵/⋯ 三件套提到 pager 之外的 Level1TopBar（RegionSearchBar.kt），
   翻页时顶栏不动、只换占位描述（用户需求③）。首页的搜索态仍由文件级 searchOpen / q 驱动。 */
