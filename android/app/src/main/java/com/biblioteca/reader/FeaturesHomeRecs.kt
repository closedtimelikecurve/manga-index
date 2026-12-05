@file:OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)

package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.Image
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridScope
import androidx.compose.foundation.lazy.items as lazyRowItems
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage

/* 3.7.48：首页表头条目（Hero 横幅 + 信息流轮换标签 + 每日推荐），从 FeaturesHome.kt 拆出独立文件，函数拆到 ≤50 行。 */

/** 首页表头条目（3.7.46 从 HomeScreen 拆出）：Hero 横幅 + 信息流轮换标签 + 每日推荐。 */
internal fun LazyGridScope.homeRecsSection(
    lib: Api.Library, feedMode: String, onOpenReader: (String, String) -> Unit,
    onLongPressRecWork: (String, String, IntRect) -> Unit, onCycleFeed: () -> Unit,
    sortMode: String, sortAsc: Boolean, onSort: (String, Boolean) -> Unit,
    feedSort: String, feedSortAsc: Boolean, onFeedSort: (String, Boolean) -> Unit
) {
    item(span = { GridItemSpan(maxLineSpan) }) {
        Column {
            HomeHeroBanner(lib)
            Spacer(Modifier.height(8.dp))
            FeedToggle(feedMode, onCycleFeed)
            Spacer(Modifier.height(8.dp))
            // 3.7.40：三种信息流的排序条统一放这里（此前画师/原作是独立的 grid item，位置不一致）
            if (feedMode == "circles") CircleSortBar(sortMode, sortAsc, onSort)
            else FeedSortBar(feedSort, feedSortAsc, onFeedSort, showCreated = feedMode == "originals")
            Spacer(Modifier.height(10.dp))
            DailyRecsRow(lib, onOpenReader, onLongPressRecWork)
        }
    }
}

/** 首页 Hero 横幅（3.7.116 改双页）：向左滑到「本地模式专属品牌卡」即切换为本地模式。
 *  两张卡各用各的插画：普通卡沿用 R.drawable.hero；本地卡 3.7.126 起可用本地图库
 *  选中的横幅图（需求④），没选就回落内置 R.drawable.hero_local。
 *  切换只发意图，落盘与导航副作用在 AppState.setLocalMode。
 *
 *  3.7.119：**lib 可为 null**。它是唯一能切模式的入口，而 3.7.118 之前它只挂在首页网格的
 *  表头上——断网 / 加载失败 / 本地库为空时首页根本走不到那个分支，用户就被锁在联网模式里，
 *  再也滑不到本地模式。现在三种兜底态也渲染它（统计退化为本地条目数）。 */
@Composable
internal fun HomeHeroBanner(lib: Api.Library?) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val pager = androidx.compose.foundation.pager.rememberPagerState(
        initialPage = if (localMode) 1 else 0) { 2 }
    LaunchedEffect(pager.currentPage) { setLocalMode?.invoke(pager.currentPage == 1) }
    // 3.7.117：模式在别处被改（重启后恢复）时把 Pager 对回那一页，
    // 否则会出现「人已经在本地模式、首屏却停在在线卡」的错位。
    LaunchedEffect(localMode) {
        val target = if (localMode) 1 else 0
        if (pager.currentPage != target) pager.scrollToPage(target)
    }
    androidx.compose.foundation.pager.HorizontalPager(
        state = pager, modifier = Modifier.fillMaxWidth().height(112.dp)) { page ->
        // 3.7.118（用户需求④）：两张卡都去掉标题里的 emoji，副标题统一成"库的统计口径"。
        if (page == 0) HeroCard(null, R.drawable.hero,
            AppI18n.s("禁书目录 Index"), onlineStatText(lib))
        else HeroCard(LocalGallery.file(ctx, ThemePrefs.localHero)
            .takeIf { ThemePrefs.localHero.isNotEmpty() }, R.drawable.hero_local,
            AppI18n.s("本地模式"), localStatText(lib))
    }
}

/** 在线卡副标题（首页没数据时按 0 显示 —— 在线库确实还没加载到）。 */
private fun onlineStatText(lib: Api.Library?): String {
    val groups = lib?.groups.orEmpty()
    return AppI18n.sf("%1 个社团 · %2 部作品 · 个人本地文库",
        groups.size, groups.sumOf { it.workCount })
}

/** 本地卡副标题：lib 为空（断网 / 加载失败）时直接数本地条目 —— 否则离线时本地卡显示"0 部"，
 *  而手机里明明存着作品，比不显示还误导。 */
private fun localStatText(lib: Api.Library?): String {
    val pair = if (lib != null) lib.groups.size to lib.groups.sumOf { it.workCount }
               else LibraryStore.entries().let { es -> es.map { it.group }.distinct().size to es.size }
    return AppI18n.sf("%1 个社团 · %2 部作品 · 已下载到本机", pair.first, pair.second)
}

/** 单张品牌卡：底图（3.7.126 [file] 非空用本地图库文件，否则用 [fallback] 内置资源）
 *  + 统一的暗色渐变 + 左下角两行文案。 */
@Composable
private fun HeroCard(file: java.io.File?, fallback: Int,
                     title: String, subtitle: String) {
    Box(Modifier.fillMaxWidth().height(112.dp).clip(RoundedCornerShape(14.dp))) {
        if (file != null && file.exists()) {
            coil.compose.AsyncImage(model = coil.request.ImageRequest.Builder(
                    androidx.compose.ui.platform.LocalContext.current).data(file)
                    .memoryCacheKey("local-hero-" + file.lastModified()).build(),
                contentDescription = null, contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize())
        } else {
            Image(painter = painterResource(fallback), contentDescription = null,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        }
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(ACCENT.copy(alpha = 0x22 / 255f), Color(0xF20A0817)))))
        Column(Modifier.align(Alignment.BottomStart).padding(14.dp)) {
            Text(title, color = Color(0xFFFFFFFF), fontSize = 18.sp)
            Text(subtitle, color = Color(0xFFCFC4E8), fontSize = 11.sp)
        }
    }
}

/** 信息流三态轮换标签（3.7.48 从 homeRecsSection 抽出）。 */
@Composable
private fun FeedToggle(feedMode: String, onCycleFeed: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        val feedLabel = when (feedMode) {
            "artists" -> AppI18n.s("全部画师")
            "originals" -> AppI18n.s("同人分区")
            else -> AppI18n.s("全部社团")
        }
        Text(feedLabel, color = Color(0xFFF2EEFA), fontSize = 13.sp,
            modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(ACCENT.copy(alpha = 0x33 / 255f))
                .border(1.dp, ACCENT2, RoundedCornerShape(999.dp))
                .clickable { onCycleFeed() }.padding(horizontal = 14.dp, vertical = 7.dp))
        Text(AppI18n.s("点击切换（社团 → 画师 → 同人）"), color = Color(0xFF6E6787), fontSize = 10.sp, modifier = Modifier.padding(start = 10.dp))
    }
}

/** 每日推荐横滑行（3.7.48 从 homeRecsSection 抽出）。
 *  3.7.128 需求①：整行随模式切换**上下滑入**——进本地从下、回联网从上；调度同 HomeFx
 *  （setLocalMode 换数据前打入场侧，这里 LaunchedEffect(tick) 收回落位；位移走
 *  graphicsLayer 绘制层，逐帧零重组）。
 *  3.7.129（用户需求）：滑入改「隐形线」式——外层 Box `clipToBounds` 把行槽位当成
 *  裁剪框，卡片只有越过槽位边界才逐渐显露，不再整行浮出压住英雄区/下方卡片。 */
@Composable
private fun DailyRecsRow(lib: Api.Library, onOpenReader: (String, String) -> Unit, onLongPressRecWork: (String, String, IntRect) -> Unit) {
    if (lib.recs.isEmpty()) return
    Box(Modifier.clipToBounds()) {
        // 3.7.131：纵向换页位移绑 HomeFx.recs（单例），编排归 HomeFx；绘制层读值零重组
        Column(Modifier.graphicsLayer { translationY = size.height * HomeFx.recs.value }) {
        Text("🎲 " + AppI18n.s("每日推荐"), color = Color(0xFF9A8FB8), fontSize = 12.sp, modifier = Modifier.padding(horizontal = 2.dp))
        Spacer(Modifier.height(6.dp))
        LazyRow(contentPadding = PaddingValues(horizontal = 2.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        lazyRowItems(lib.recs, key = { it.work }) { r ->
            var recRect by remember { mutableStateOf(IntRect.Zero) }
            Column(Modifier.onGloballyPositioned { p ->
                recRect = IntRect(p.positionInRoot().x.toInt(), p.positionInRoot().y.toInt(),
                    (p.positionInRoot().x + p.size.width).toInt(), (p.positionInRoot().y + p.size.height).toInt())
            }.width(120.dp).clip(RoundedCornerShape(10.dp)).background(Color(0xFF140F22))
                .combinedClickable(onClick = { onOpenReader(r.group, r.work) })) {
                Box(Modifier.fillMaxWidth().height(150.dp).background(Color(0xFF1C1433))
                    .combinedClickable(onClick = { onOpenReader(r.group, r.work) },
                        // 3.6.5 推荐卡更小 → 菜单 compact 等比缩小
                        onLongClick = { onLongPressRecWork(r.group, r.work, recRect) }), contentAlignment = Alignment.Center) {
                    AsyncImage(model = Api.coverUrl(r.group, r.work), contentDescription = r.work, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                }
                // 3.7.137 统一规格：标题与其他作品卡同为 12sp（此前 11sp 独小一号）
                Text(r.work, color = Color(0xFFF2EEFA), fontSize = 12.sp, maxLines = 2,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 6.dp))
                // 3.7.134 统一规格：末行左页数/右爱心
                Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 4.dp, bottom = 4.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text(AppI18n.sf("%1 页", r.pages), color = Color(0xFF9A8FB8), fontSize = 10.sp,
                        modifier = Modifier.weight(1f))
                    FavHeart("work", "${r.group}/${r.work}", LocalContext.current)
                }
            }
        }
        }
    }
    }
    Spacer(Modifier.height(4.dp))
}
