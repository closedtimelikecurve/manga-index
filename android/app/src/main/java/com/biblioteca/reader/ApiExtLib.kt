package com.biblioteca.reader

/**
 * 外部库（APP 3.8.0）
 * ================
 * 面板的「外部库」= 另一个磁盘目录，结构与主库一致（社团/作品.zip）。它没有 works 行，
 * 因此**不复用 /api/pages、/cover**，走 /api/extlib 下的一组端点：
 *   list  → 社团墙（每个社团带封面作品与待导入数）
 *   group → 单个社团的作品（带页数、是否已在主库）
 *   pages/page/cover → 阅读与封面（页地址由 [extlibPageUrl] 拼装）
 *   import → 挑着搬进主库（work 为空 = 整个社团）
 *
 * 不写阅读进度：key 是「社团/作品」，与主库同名作品会撞车（服务端也拒绝记）。
 */
object ApiExtLib {

    /** 一部外部库作品：size/mtime 用于排序与缓存键，exists = 主库已有同名文件。 */
    data class Work(
        val name: String, val size: Long, val mtime: Long,
        val exists: Boolean = false,
        val pages: Int = 0,              // 只有 /group 会算（要开压缩包），/list 恒为 0
        val hasCover: Boolean = true,
        val wm: Boolean = false,         // 3.9.6：内页带站点水印（_scan_group 下发）
    )

    /** 一个社团：cover 是"用来当封面的那部作品名"（服务端取最近改动的一部）。 */
    data class Group(
        val name: String, val cover: String, val size: Long, val mtime: Long,
        val pending: Int, val works: List<Work>,
    )

    data class Listing(val root: String, val groups: List<Group>, val total: Int)

    /** 封面地址。ver 用 mtime+页数：内容一变 URL 就变，Coil 缓存自然失效。 */
    fun coverUrl(group: String, work: String, ver: String = ""): String {
        if (Api.safeCovers) return ""                    // 内测模式：真实封面不出本机
        return Api.url("/api/extlib/cover?group=${Api.enc(group)}&work=${Api.enc(work)}" +
            (if (ver.isNotEmpty()) "&v=${Api.enc(ver)}" else "") +
            "&token=${Api.enc(Api.token)}")
    }

    /** 第 n 页地址：与主库同样带 img=（远程低带宽）与 v=（缓存键）。 */
    fun pageUrl(group: String, work: String, n: Int, ver: String = ""): String =
        Api.url("/api/extlib/page?group=${Api.enc(group)}&work=${Api.enc(work)}&n=$n" +
            (if (ver.isNotEmpty()) "&v=${Api.enc(ver)}" else "") +
            Api.imgParam() + "&token=${Api.enc(Api.token)}")

    private fun work(o: org.json.JSONObject): Work = Work(
        name = o.optString("name"), size = o.optLong("size"), mtime = o.optLong("mtime"),
        exists = o.optBoolean("exists"), pages = o.optInt("pages"),
        hasCover = o.optBoolean("hasCover", true), wm = o.optBoolean("wm"))

    private fun group(o: org.json.JSONObject): Group {
        val works = mutableListOf<Work>()
        val arr = o.optJSONArray("works")
        for (i in 0 until (arr?.length() ?: 0)) works.add(work(arr!!.getJSONObject(i)))
        return Group(o.optString("name"), o.optString("cover"), o.optLong("size"),
            o.optLong("mtime"), o.optInt("pending"), works)
    }

    /** 社团墙 + 未识别散包（_未识别 目录里的）。未识别也当作一个"社团"返回，来源标记为 name。 */
    fun list(): Listing {
        val o = Api.getJson("/api/extlib/list")
        val groups = mutableListOf<Group>()
        val arr = o.optJSONArray("groups")
        for (i in 0 until (arr?.length() ?: 0)) groups.add(group(arr!!.getJSONObject(i)))
        val unk = o.optJSONArray("unidentified")
        if (unk != null && unk.length() > 0) {
            val works = (0 until unk.length()).map { work(unk.getJSONObject(it)) }
            groups.add(Group("_未识别", works.firstOrNull()?.name ?: "", 0L,   // i18n:data 磁盘目录名，不译
                works.maxOfOrNull { it.mtime } ?: 0L, works.size, works))
        }
        return Listing(o.optString("root"), groups, o.optInt("total"))
    }

    /** 单个社团的作品（带页数）。 */
    fun group(name: String): Group =
        group(Api.getJson("/api/extlib/group?name=${Api.enc(name)}").getJSONObject("group"))

    /** 阅读器元信息：总页数 + 每页媒体类型 + 内容版本键。 */
    fun pages(group: String, work: String): Api.PagesInfo {
        val o = Api.getJson("/api/extlib/pages?group=${Api.enc(group)}&work=${Api.enc(work)}")
        val kinds = mutableListOf<String>()
        val arr = o.optJSONArray("kinds")
        for (i in 0 until (arr?.length() ?: 0)) kinds.add(arr?.getString(i) ?: "image")
        return Api.PagesInfo(o.optInt("total"), kinds, o.optString("ver"), emptyList())
    }

    /** 导入主库：work 为空 = 整个社团。返回服务端消息（含跳过/失败统计）。 */
    fun import(group: String, work: String = ""): Pair<Boolean, String> {
        val body = org.json.JSONObject().put("group", group)
        if (work.isNotEmpty()) body.put("work", work)
        val o = Api.postJsonRaw("/api/extlib/import", body)
        return Pair(o.first in 200..299, o.second.optString("message"))
    }

    /** 删除外部库里的作品；work 为空 = 整个社团。**不可还原**，调用方必须先确认。 */
    fun delete(group: String, work: String = ""): Pair<Boolean, String> {
        val body = org.json.JSONObject().put("group", group)
        if (work.isNotEmpty()) body.put("work", work)
        val o = Api.postJsonRaw("/api/extlib/delete", body)
        return Pair(o.first in 200..299, o.second.optString("message"))
    }

    /**
     * 规范化外部库文件名；work 为空 = 整个社团（3.9.34）。
     * 只改名字、不移动位置——外部库此前从不改名，脏名字会跟着导入动作进主库。
     */
    fun normalize(group: String, work: String = ""): Pair<Boolean, String> {
        val body = org.json.JSONObject().put("group", group)
        if (work.isNotEmpty()) body.put("work", work)
        val o = Api.postJsonRaw("/api/extlib/normalize", body)
        return Pair(o.first in 200..299, o.second.optString("message"))
    }

    /**
     * 重新获取（APP 3.9.0 旧接口，保留给旧版面板）：按裸标题自动跨站找同名作品。
     * 3.9.1 起 APP 改走「搜索下载器」由用户自己挑源，见 [refetchTerm] / [refetchPick]。
     */
    fun refetch(group: String, work: String): Pair<Boolean, String> {
        val body = org.json.JSONObject().put("group", group).put("work", work)
        val o = Api.postJsonRaw("/api/extlib/refetch", body)
        return Pair(o.first in 200..299, o.second.optString("message"))
    }

    /** 换源替换的目标信息：日文裸标题 + 当前包的页数/体积/首中尾页尺寸。 */
    data class RefetchTerm(val term: String, val pages: Int, val size: Long, val whW: Int, val whH: Int)

    fun refetchTerm(group: String, work: String): RefetchTerm? {
        val o = Api.getJson("/api/extlib/refetch/term?group=" + Api.enc(group) + "&work=" + Api.enc(work))
        if (!o.optBoolean("ok")) return null
        val wh = o.optJSONArray("wh")
        return RefetchTerm(o.optString("term"), o.optInt("pages"), o.optLong("size"),
            if (wh != null && wh.length() >= 2) wh.optInt(0) else 0,
            if (wh != null && wh.length() >= 2) wh.optInt(1) else 0)
    }

    /**
     * 用用户选定的源替换原包（后台任务，进度看 [refetchStatus]）。
     * `force` = 校验说"画质不如原包"但用户确认仍要换；损坏包在服务端永远不放行。
     * `cover` 只给监视面板画封面卡用（与搜索下载器同一张卡）。
     */
    fun refetchPick(group: String, work: String, site: String, aid: Int, title: String,
                    token: String, cover: String, force: Boolean): Pair<Boolean, String> {
        val body = org.json.JSONObject().put("group", group).put("work", work)
            .put("site", site).put("aid", aid).put("title", title).put("token", token)
            .put("cover", cover).put("force", force)
        val o = Api.postJsonRaw("/api/extlib/refetch/pick", body)
        return Pair(o.first in 200..299, o.second.optString("message"))
    }

    /** 重新获取的进度快照（单任务）。phase：search / pick / download / verify / replace。
     *  3.9.14：带上 group/work/term——工具栏的下载图标要靠它把用户带回**这一部**的
     *  换源页（否则只能给一张空白搜索页，看不到任何监控面板）。 */
    data class Refetch(
        val running: Boolean, val phase: String, val message: String, val ok: Boolean,
        val site: String, val score: Double, val pagesOld: Int, val pagesNew: Int,
        val needForce: Boolean = false, val bytes: Long = 0, val bytesTotal: Long = 0,
        val cover: String = "", val titleNew: String = "", val aid: Int = 0,
        val sizeNew: Long = 0, val elapsed: Int = 0,
        val group: String = "", val work: String = "", val term: String = "",
    )

    fun refetchStatus(): Refetch? {
        val j = Api.getJson("/api/extlib/refetch/status").optJSONObject("job") ?: return null
        return Refetch(j.optBoolean("running"), j.optString("phase"), j.optString("message"),
            j.optBoolean("ok"), j.optString("site"), j.optDouble("score", 0.0),
            j.optInt("pagesOld"), j.optInt("pagesNew"), j.optBoolean("needForce"),
            j.optLong("bytes"), j.optLong("bytes_total"), j.optString("cover"),
            j.optString("titleNew"), j.optInt("aid"), j.optLong("sizeNew"), j.optInt("elapsed"),
            j.optString("group"), j.optString("work"), j.optString("term"))
    }
}
