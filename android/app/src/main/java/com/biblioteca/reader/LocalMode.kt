package com.biblioteca.reader

import kotlinx.coroutines.launch

/**
 * 3.7.116 本地模式：状态本身在 AppShared.localMode（文件级唯一真源），
 * 这里只放「落盘 + 副作用」与「未联网守卫」两个 AppState 扩展。
 * 拆出来是因为 AppState.kt 已顶到 500 有效代码行上限（F005），再加必有债务。
 *
 * 3.7.117：本地模式改为「同一套首页、换一套数据源」后，三条数据入口（首页 / 社团 /
 * 分区流）的本地分支也放这里 —— AppState 里只留一行 `if (localXxx()) return`，
 * 不占它的行数预算。
 */

/* 3.7.118：在线文库快照。切到本地模式时 homeLib 会被本地投影覆盖，切回来靠它瞬时恢复 ——
   切换模式于是变成纯内存动作：0 请求、不闪加载态、不重建整页（用户 2026-11-06 反馈
   「左右切换会刷新首页，空耗性能」）。服务器侧真的变了由 syncFromServer 的 rev 检测兜底重拉。 */
private var onlineLib: Api.Library? = null
private var onlineArtists: List<Api.ArtistItem>? = null
private var onlineOriginals: List<Api.OriginalItem>? = null

/** 品牌卡左滑/右滑后落盘。3.7.131 改两段式换页：数据换血（重活，一帧 ~120ms）挪到
 *  旧内容完全滑出之后的 midpoint 执行——冻结落在滑空区，全程有运动（实测方案，
 *  真机 atrace：换血帧落在旧内容上时动画整体冻结，是用户感知的卡顿主源）。 */
fun AppState.setLocalMode(on: Boolean) {
    if (localMode == on) return
    if (on) {
        onlineLib = homeLib          // 进本地模式前先留一份在线文库
        onlineArtists = homeArtists
        onlineOriginals = homeOriginals
    }
    HomeFx.transition(on) {
        localMode = on
        // 3.7.132：滑动卡片内部的 ACCENT 徽标瞬切（渐变由 TINT 对接管，见 HomeFx）——
        // 卡片正在滑动中，内部徽标换色注意不到；而它们是逐帧重组的大头。
        val target = ThemePrefs.pairFor(on)
        ACCENT = target.accent; ACCENT2 = target.accent2
        ThemePrefs.preset = target.preset
        prefs.edit().putBoolean("local_mode", on).apply()
        if (screen is Screen.Shelf || screen is Screen.Favorites) goTab(Screen.Home)
        scope.launch { refreshShelf() }  // 非关键路径：书架镜像慢一拍无感，不挡切换首帧
        // 两种模式的数据不同源，社团容器必须作废（但不动 gridState：滚动位置要保留）；
        // 半开的卡片长按菜单也属于上一个模式，不清掉切回来会「自己」弹出来。
        circleWorks.clear(); circleAuthors.clear(); circleCovers.clear(); circleErrors.clear()
        delWork = null; delCircle = null; delArtist = null; origMenu = null
        if (on) {
            localHome()                                  // 同步投影：纯内存，首页不闪加载态
        } else {
            homeError = ""
            homeLib = onlineLib; homeArtists = onlineArtists; homeOriginals = onlineOriginals
            if (onlineLib == null) loadHome()            // 只有「从没联网成功过」才真去拉
            loadFeedRegion()                             // 画师/同人流只有联网侧有（circles 模式下是空操作）
        }
    }
}

/** 需求④：未联网时点击需联网的功能键只提示、不执行。
 *  白名单（清缓存 / 设置 / 语言 / 主题 / 内测模式）不调用本函数。 */
fun AppState.requireOnline(block: () -> Unit) {
    if (online == false) appToast(AppI18n.s("未联网")) else block()
}

/**
 * 3.7.117 本地模式首页：把本地书架条目投影成联网模式那套模型后填进同一批状态字段。
 * 返回 true = 已处理，调用方（`loadHome`）不再走网络分支。
 */
internal fun AppState.localHome(): Boolean {
    if (!localMode) return false
    val entries = LibraryStore.entries()
    homeError = ""
    homeLib = LocalLibrary.library(entries)
    homeArtists = LocalLibrary.artists(entries)     // 画师流
    homeOriginals = LocalLibrary.originals(entries) // 同人流
    homeLoadTick++                                  // 收起下拉刷新箭头
    return true
}

/** 3.7.117 本地模式社团页：作品表 / 画师聚合 / 封面全部来自本地条目。 */
internal fun AppState.localCircle(name: String) {
    val (works, authors, cover) = LocalLibrary.circle(LibraryStore.entries(), name)
    circleErrors[name] = ""
    circleWorks[name] = works
    circleAuthors[name] = authors
    circleCovers[name] = cover
    circleLoadTicks[name] = (circleLoadTicks[name] ?: 0) + 1
}
