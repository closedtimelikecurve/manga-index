package com.biblioteca.reader

/** 3.9.6 语言包批次二十五：作品卡封面左下角「含水印」标签 + 临时同人分区名。
 *  同一个词两处用：卡片角标（`WmBadge`）与 `/api/originals` 里置顶的那个分区名。
 *  译文与网页 `i18n_lang_*.js` 的「含水印」一致，两端看起来是同一个东西。
 *  每键一行 `"key" to "value"`：覆盖率收集器只认这种单行写法。 */
internal val I18N_EXTRA24: Map<String, Map<String, String>> = mapOf(
    "zh-Hant" to mapOf(
        "含水印" to "含水印",
    ),
    "en" to mapOf(
        "含水印" to "Watermark",
    ),
    "ja" to mapOf(
        "含水印" to "透かし入り",
    ),
    "ko" to mapOf(
        "含水印" to "워터마크 있음",
    ),
    "ru" to mapOf(
        "含水印" to "С водяным знаком",
    ),
    "th" to mapOf(
        "含水印" to "มีลายน้ำ",
    ),
    "vi" to mapOf(
        "含水印" to "Có watermark",
    ),
)
