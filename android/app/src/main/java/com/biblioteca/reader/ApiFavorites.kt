package com.biblioteca.reader

import org.json.JSONObject

/* 喜爱（3.7.133 四层级：作品/社团/画师/同人）的 API 层。
 * 取代旧的画师专用 follow 三端点与从未接线的收藏（collections）机制。
 * 卡片载荷统一为 {key, title, sub, count, new, cover_*}，喜爱页四层共用一套渲染。 */

data class FavKeys(
    val work: List<String> = emptyList(),
    val circle: List<String> = emptyList(),
    val artist: List<String> = emptyList(),
    val original: List<String> = emptyList(),
)

data class FavItem(
    val key: String, val title: String, val sub: String, val count: Int,
    val new: Int = 0,
    val coverGroup: String? = null, val coverWork: String? = null, val coverVer: String = "",
    // 3.7.138：作品级真标签（🏢 sub=所属社团 + 👤 合作画师 + 🎴 原作，随有随显）；
    // 其余层级服务端不下发、恒为空
    val personals: List<String> = emptyList(),
    val originals: List<String> = emptyList(),
)

/** 喜爱四层级（喜爱页胶囊循环顺序，与需求一致）。 */
val FAV_KINDS = listOf("work", "circle", "artist", "original")

internal fun Api.favKeys(): FavKeys {
    val o = getJson("/api/favorites")
    fun keys(k: String): List<String> =
        o.optJSONArray(k)?.let { arr -> (0 until arr.length()).map { arr.optString(it) } } ?: emptyList()
    return FavKeys(keys("work"), keys("circle"), keys("artist"), keys("original"))
}

internal fun Api.favList(kind: String): List<FavItem> {
    val o = getJson("/api/favorites/list?kind=${enc(kind)}")
    val arr = o.optJSONArray("items") ?: return emptyList()
    fun strings(o0: org.json.JSONObject, k: String): List<String> =
        o0.optJSONArray(k)?.let { a -> (0 until a.length()).map { a.optString(it) } } ?: emptyList()
    val out = mutableListOf<FavItem>()
    for (i in 0 until arr.length()) {
        val it0 = arr.getJSONObject(i)
        out.add(FavItem(
            it0.optString("key"), it0.optString("title"), it0.optString("sub"),
            it0.optInt("count"), it0.optInt("new"),
            if (it0.isNull("cover_group")) null else it0.optString("cover_group"),
            if (it0.isNull("cover_work")) null else it0.optString("cover_work"),
            it0.optString("cover_ver"),
            strings(it0, "personals"), strings(it0, "originals")))
    }
    return out
}

/** 置/取消喜爱。返回服务端提示（已喜爱：xxx / 已取消喜爱：xxx）。 */
internal fun Api.favSet(kind: String, key: String, on: Boolean): String =
    postJson("/api/favorite", JSONObject().put("kind", kind).put("key", key).put("on", on))
        .optString("message", AppI18n.s("完成"))
