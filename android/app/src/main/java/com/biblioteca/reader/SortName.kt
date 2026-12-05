package com.biblioteca.reader

/* 名称排序键（网页与 APP 统一口径，3.8.1）。
 *
 * 为什么需要它：服务端 natural_key 是"列表 + 数字段转 int"，网页曾用
 * localeCompare('zh-Hans-CN')（拼音，随 ICU 变），APP 用 String.compareTo（UTF-16 码位）
 * ——三套口径，同一批并列时间戳（批量导入必然同秒）的社团/作品在两端排出不同顺序。
 * 现在服务端 `public_group` / `public_work` 下发 `sortName`，两端只准**按码位**比它。
 *
 * 规则与 panel/paths.sort_name 逐条一致：
 *   1. NFKC 归一（全角/半角、兼容汉字：Ａ → A、① → 1）；
 *   2. lowercase（不用 casefold：ß 在 casefold 下变 ss，与 JS toLowerCase 不一致）；
 *   3. 数字段补零到 12 位：2 → 000000000002 < 000000000010，字符串序 == 自然序。
 *
 * 服务端字段缺失（老面板）时用 local 版重算，行为不塌。
 */
internal object SortName {
    private const val WIDTH = 12
    private val DIGITS = Regex("""\d+""")

    /** 归一后的排序键：纯字符串，按码位比较即得自然序。 */
    fun of(s: String?): String {
        if (s.isNullOrEmpty()) return ""
        val n = java.text.Normalizer.normalize(s, java.text.Normalizer.Form.NFKC).lowercase()
        return DIGITS.replace(n) { m -> m.value.padStart(WIDTH, '0') }
    }

    /** 比较两个名字：先比归一键，同名（归一后相同）再按原字符串兜底，保证确定性。 */
    fun compare(a: String?, b: String?): Int {
        val ka = of(a)
        val kb = of(b)
        if (ka != kb) return ka.compareTo(kb)
        return (a ?: "").compareTo(b ?: "")
    }
}

/** 社团的名称排序键：优先用服务端下发的 sortName。 */
internal val Api.Group.nameSortKey: String
    get() = if (sortName.isNotEmpty()) sortName else SortName.of(name)

/** 作品的名称排序键：优先用服务端下发的 sortName。 */
internal val Api.Work.nameSortKey: String
    get() = if (sortName.isNotEmpty()) sortName else SortName.of(name)