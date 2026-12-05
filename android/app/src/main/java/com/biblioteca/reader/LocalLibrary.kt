package com.biblioteca.reader

/**
 * 3.7.117 本地模式的「文库投影」。
 *
 * 3.7.116 的本地模式首页是本地书架列表，与联网模式的首页（品牌卡 + 三种信息流 +
 * 每日推荐 + 排序 + 内联搜索）完全不同构；续读页读的又是服务端续读区，本地作品
 * 反而被 `resumeVisible` 排除，本地模式下的续读页几乎是空的。
 *
 * 用户 2026-11-06 要求：① 本地模式首页的 UI 布局与功能同联网模式；② 续读页显示
 * 本地作品的内容。做法**不是复制一套界面**，而是把本地书架条目
 * （[LibraryStore.Entry]）投影成联网模式早就在用的那套模型
 * （[Api.Library] / [Api.Group] / [Api.Work] / [Api.ResumeItem] / [Api.ArtistPage] …），
 * 于是 `HomeScreen` / `CircleScreen` / `ArtistScreen` / `TagWorksScreen` / `ResumeScreen`
 * 原样复用，两端的长相与操作天然一致。
 *
 * 纯函数：只吃 entries，不读磁盘、不联网（封面文件由 `Api.coverUrl` 单独分叉）。
 */
internal object LocalLibrary {

    /** 首页「全部社团」流：按社团目录聚合，封面取该社团下第一部有封面快照的作品。 */
    fun groups(entries: List<LibraryStore.Entry>): List<Api.Group> =
        entries.groupBy { it.group }.map { (name, list) -> group(name, list) }
            .sortedBy { SortName.of(it.name) }   // 3.8.1：名称键与网页同口径

    private fun group(name: String, list: List<LibraryStore.Entry>): Api.Group {
        val cover = list.firstOrNull { it.cover }
        return Api.Group(
            name = name, workCount = list.size, hasCover = cover != null,
            coverWork = cover?.work ?: "", coverMtime = cover?.mtime ?: 0L, coverVer = "",
            createdAt = (list.minOfOrNull { it.downloadedAt } ?: 0L).toDouble(),
            updatedAt = (list.maxOfOrNull { it.downloadedAt } ?: 0L).toDouble(),
            totalBytes = list.sumOf { it.size }, coverGroup = name)
    }

    /** 首页整体数据：社团流 + 每日推荐（本地取最近下载的 8 部，不随机——重进页面顺序稳定）。 */
    fun library(entries: List<LibraryStore.Entry>): Api.Library = Api.Library(
        groups = groups(entries),
        recs = entries.sortedByDescending { it.downloadedAt }.take(8)
            .map { Api.Rec(it.group, it.work, it.pages) },
        tags = emptyMap())

    /** 社团页：作品（新下载在前）+ 画师聚合 + 封面（无快照时 null 组件，页面不渲染横幅）。 */
    fun circle(entries: List<LibraryStore.Entry>, name: String):
        Triple<List<Api.Work>, List<Api.TagItem>, Api.CircleCover> {
        val list = entries.filter { it.group == name }
        val cover = list.firstOrNull { it.cover }
        return Triple(
            list.sortedByDescending { it.downloadedAt }.map { it.toWork() },
            authorsOf(list),
            if (cover == null) Api.CircleCover(null, null, "")
            else Api.CircleCover(cover.group, cover.work, ""))
    }

    private fun authorsOf(list: List<LibraryStore.Entry>): List<Api.TagItem> =
        list.flatMap { it.personals }.groupingBy { it }.eachCount()
            .map { (n, c) -> Api.TagItem(n, c) }.sortedByDescending { it.count }

    /** 续读页（用户需求②）：本地进度优先，按最近阅读倒序；读完的也留着（可回看末页）。 */
    fun resume(entries: List<LibraryStore.Entry>): List<Api.ResumeItem> = entries
        .filter { it.lastReadAt > 0 || it.lastPage > 0 || it.finished }
        .sortedByDescending { it.lastReadAt }
        .map { e ->
            Api.ResumeItem(
                key = e.key, lastPage = e.lastPage, finished = e.finished, lastReadAt = e.lastReadAt,
                group = e.group, work = e.work, pages = e.pages,
                circle = e.circle.ifEmpty { e.group }, personals = e.personals,
                originals = originalsOf(e))
        }

    /** 首页「全部画师」流：按 personals 聚合；关注状态无本地对应，恒为未关注。 */
    fun artists(entries: List<LibraryStore.Entry>): List<Api.ArtistItem> =
        entries.flatMap { e -> e.personals.map { it to e } }
            .groupBy({ it.first }, { it.second })
            .map { (name, list) ->
                val cover = list.lastOrNull { it.cover }
                Api.ArtistItem(name, list.size, list.maxOf { it.downloadedAt },
                    cover?.group, cover?.work, "", false)
            }
            .sortedByDescending { it.works }

    /** 首页「同人分区」流：按 original 标签聚合。 */
    fun originals(entries: List<LibraryStore.Entry>): List<Api.OriginalItem> =
        entries.flatMap { e -> originalsOf(e).map { it to e } }
            .groupBy({ it.first }, { it.second })
            .map { (name, list) ->
                val cover = list.lastOrNull { it.cover }
                Api.OriginalItem(name, list.size, list.maxOf { it.downloadedAt },
                    cover?.group, cover?.work, "")
            }
            .sortedByDescending { it.works }

    /** 分区页（原作 / 画师 / 社团）：与 `Api.tagWorks` 同语义，只是数据源换成本地条目。 */
    fun tagWorks(entries: List<LibraryStore.Entry>, type: String, tag: String): List<Api.WorkHit> =
        entries.filter { e ->
            when (type) {
                "original" -> originalsOf(e).contains(tag)
                "personal" -> e.personals.contains(tag)
                else -> e.group == tag
            }
        }.map { Api.WorkHit(it.group, it.toWork()) }.sortedByDescending { it.work.addedAt }

    /** 画师页：本地没有别名与关注，别名空表、关注恒 false（联网才写服务端）。 */
    fun artistPage(entries: List<LibraryStore.Entry>, name: String): Api.ArtistPage? {
        val list = entries.filter { it.personals.contains(name) }
        if (list.isEmpty()) return null
        val cover = list.lastOrNull { it.cover }
        val circles = list.groupingBy { it.group }.eachCount().map { it.key to it.value }
            .sortedByDescending { it.second }
        return Api.ArtistPage(
            author = name, isFollowing = false, aliases = emptyList(), circles = circles,
            works = list.sortedByDescending { it.downloadedAt }.map { e ->
                Api.ArtistWork(key = e.key, group = e.group, work = e.work, pages = e.pages,
                    addedAt = e.downloadedAt, circle = e.circle.ifEmpty { e.group },
                    personals = e.personals, mtime = e.mtime / 1000, originals = originalsOf(e),
                    size = e.size)
            },
            coverGroup = cover?.group, coverWork = cover?.work,
            coverMtime = cover?.mtime ?: 0L, coverVer = "")
    }

    /** 首页内联搜索：与 `Api.search` 同形（社团 / 作品 / 画师三段）。 */
    fun search(entries: List<LibraryStore.Entry>, query: String):
        Triple<List<Api.Group>, List<Api.WorkHit>, List<Api.TagItem>> {
        val q = query.trim()
        if (q.isEmpty()) return Triple(emptyList(), emptyList(), emptyList())
        fun hit(s: String) = s.contains(q, ignoreCase = true)
        val works = entries.filter { e ->
            hit(e.work) || hit(e.group) || hit(e.circle) ||
                e.personals.any { hit(it) } || e.tags.any { (_, n) -> hit(n) }
        }
        val authors = entries.flatMap { it.personals }.filter { hit(it) }
            .groupingBy { it }.eachCount().map { (n, c) -> Api.TagItem(n, c) }
        return Triple(groups(entries.filter { hit(it.group) || hit(it.circle) }),
            works.map { Api.WorkHit(it.group, it.toWork()) }, authors)
    }

    /** 本地模式的统一搜索入口：本地模式走内存投影，否则照旧打服务端。 */
    fun searchForMode(q: String): Triple<List<Api.Group>, List<Api.WorkHit>, List<Api.TagItem>> =
        if (localMode) search(LibraryStore.entries(), q) else Api.search(q)

    private fun originalsOf(e: LibraryStore.Entry): List<String> =
        e.tags.filter { it.first == "original" }.map { it.second }

    private fun LibraryStore.Entry.toWork(): Api.Work = Api.Work(
        name = work, pages = pages, hasCover = cover,
        personal = personals.firstOrNull() ?: "", bare = work.dispWorkName(), ver = "",
        personals = personals, circle = circle.ifEmpty { group }, tags = tags,
        mtime = mtime / 1000.0, addedAt = downloadedAt.toDouble(), size = size)
}
