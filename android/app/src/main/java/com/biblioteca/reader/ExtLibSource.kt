package com.biblioteca.reader

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * 外部库作品的阅读源（APP 3.8.0）。
 *
 * 与 [RemoteSource] 的差别只有两处：页/封面走 `/api/extlib` 下的端点；**不记阅读进度**
 * （外部库作品没有 works 行，进度键「社团/作品」会与主库同名作品撞车）。
 * 其余（总页数、页媒体类型、视频页、退出清理）与在线作品一致。
 */
class ExtLibSource(private val group: String, private val work: String) : ReaderSource {
    private var ver: String = ""

    override val key: String get() = "$group/$work"

    override val displayTitle: String get() = work.dispWorkName()

    override suspend fun loadMeta(): ReaderMeta {
        val p = ApiExtLib.pages(group, work)
        ver = p.ver
        return ReaderMeta(p.total, p.kinds, emptyList())   // 外部库不解多版本（RJ 包那种分组靠元数据）
    }

    /** 不续读：没有服务端进度可读。 */
    override suspend fun resumePage(total: Int): Int = 0

    override fun pageModel(n: Int): Any = ApiExtLib.pageUrl(group, work, n, ver)

    override suspend fun videoUri(n: Int): String = pageModel(n) as String

    /** 外部库没有元数据，作者名留空 → 阅读器按标题正则兜底。 */
    override suspend fun authorName(): String = ""

    /** 阅读进度不落库（理由见类注释）。 */
    override suspend fun reportProgress(page: Int, finished: Boolean?) = Unit

    /** 3.9.12：外部库作品**正是换源替换的对象**——退出阅读必须撒手句柄，
     *  否则替换那一步的改名会撞 Windows 的文件占用。 */
    override fun releaseHandle() {
        CoroutineScope(Dispatchers.IO).launch {
            try { Api.readerClose(group, work, true) } catch (_: Exception) { }
        }
    }

    override suspend fun audioTracks(): List<Api.AudioTrack> = emptyList()

    override suspend fun audioUri(n: Int): String = ""
}
