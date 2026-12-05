package com.biblioteca.reader

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import java.io.File

/** 一套预设配色。[id] 是持久化的档位标识，[name] 同时是 i18n key（与网页 THEME_PRESETS 同表同色）。 */
internal data class ThemePreset(
    val id: String, val name: String, val accent: String, val accent2: String
)

/** 一份持久化的色对（3.7.126 本地模式平行主题）：联网/本地各一份，互不覆盖。 */
internal data class ThemeColorPair(val accent: Color, val accent2: Color, val preset: String)

/** 六套预设（3.7.80 抽到偏好层：档位推断与界面渲染共用一份，避免两处表各自漂移）。 */
internal val THEME_PRESETS = listOf(   // i18n:data 预设名是 key，显示处统一 AppI18n.s
    ThemePreset("neon", "霓虹粉", "#ff3df2", "#b06bff"),   // i18n:data key 定义，显示处统一 AppI18n.s
    ThemePreset("cyber", "赛博蓝", "#4dc9ff", "#7f9cff"),   // i18n:data key 定义，显示处统一 AppI18n.s
    ThemePreset("jade", "翡翠绿", "#3dffb8", "#43c6a8"),   // i18n:data key 定义，显示处统一 AppI18n.s
    ThemePreset("amber", "暖橙", "#ffb347", "#ff8a5f"),   // i18n:data key 定义，显示处统一 AppI18n.s
    ThemePreset("crimson", "绯红", "#ff5e7e", "#ff3d6e"),   // i18n:data key 定义，显示处统一 AppI18n.s
    ThemePreset("violet", "紫罗兰", "#b06bff", "#7f5cff"),   // i18n:data key 定义，显示处统一 AppI18n.s
)

/** 主题偏好（3.7.73 建；3.7.74 并入图库语义；3.7.80 加「档位」）。
 *
 *  颜色经 mutableStateOf 暴露——组合期读 ACCENT/ACCENT2 的地方在切换时自动重组。
 *  [preset] 只记"当前是哪一档"（6 个预设之一 / "custom"），**颜色真值仍只有
 *  ACCENT/ACCENT2 一份**：预设档下色行只读，改色一律归入 custom。
 *  背景图两态：default（内置资源）/ panel（从面板主题图库里选用的一张，
 *  字节缓存于 filesDir/theme_bg.img，[bgName] 记住是哪一张、[bgVer] 是破缓存用的版本键）。
 *  持久化 SharedPreferences "biblioteca"：theme_accent / theme_accent2 / theme_preset /
 *  theme_bg / theme_bg_name / theme_bg_ver。 */
/** 背景图默认不透明度——与 3.7.81 起的固定值 0.30 一致（不改变存量观感）。 */
internal const val DEFAULT_BG_ALPHA = 0.30f

object ThemePrefs {
    /** 主色/副色：**唯一状态在 `FeaturesCommon.ACCENT/ACCENT2`**（全 App 五十多个读点都在
     *  那里），这里只做主题域的读写门面。
     *
     *  3.7.74 事故修复：3.7.73 里这里是两份独立的 mutableStateOf，主题页只写自己那份，
     *  全局 ACCENT/ACCENT2 **一次都没被写过**——选完配色，整个 App 纹丝不动，
     *  用户看到的"主题功能在手机上表现非常不理想"正是这个。两份状态 = 改了没生效，
     *  是纪律 §4.3 明令禁止的形态，故改为同源。 */
    var accent: Color
        get() = ACCENT
        set(v) { ACCENT = v }

    var accent2: Color
        get() = ACCENT2
        set(v) { ACCENT2 = v }

    var preset by mutableStateOf("neon")               // 6 个预设 id 之一 / "custom"
    var bgMode by mutableStateOf("default")            // default | panel
    var bgName by mutableStateOf("")                   // 选用中的图库文件名（空 = 默认图）
    var bgVer by mutableStateOf(0L)                    // 背景图版本键（换图后破 Coil 缓存）

    // ---- 3.7.126 本地模式平行主题：联网/本地各存一份色对，切换模式时渐变过渡 ----
    // ACCENT/ACCENT2 仍是**唯一渲染真源**（FeaturesCommon 全局），两份色对只是
    // 持久化的"目标值"；生效时机只有两个：切模式（带渐变）与启动（按存档模式直取）。
    private val CYBER = ThemeColorPair(Color(0xFF4DC9FF), Color(0xFF7F9CFF), "cyber")
    internal var onlinePair by mutableStateOf(ThemeColorPair(Color(0xFFFF3DF2), Color(0xFFB06BFF), "neon"))
    internal var localPair by mutableStateOf(CYBER)             // 本地档默认赛博蓝（与联网档一眼可辨）
    internal var localBg by mutableStateOf("")                  // 本地图库选中的背景文件名（空=跟随联网选择）
    internal var localHero by mutableStateOf("")                // 本地图库选中的横幅文件名（空=内置 hero_local）

    /** 目标模式的持久化色对。 */
    internal fun pairFor(local: Boolean): ThemeColorPair = if (local) localPair else onlinePair

    /** 保存某模式色对；改的是**当前模式**时立即写全局（取色器实时生效），另一份只落盘。 */
    internal fun savePair(prefs: SharedPreferences, local: Boolean, pair: ThemeColorPair) {
        if (local) localPair = pair else onlinePair = pair
        val p = if (local) "local_theme_accent" else "theme_accent"
        val p2 = if (local) "local_theme_accent2" else "theme_accent2"
        val pp = if (local) "local_theme_preset" else "theme_preset"
        prefs.edit().putString(p, hexOf(pair.accent)).putString(p2, hexOf(pair.accent2))
            .putString(pp, pair.preset).apply()
        if (local == localMode) {
            ACCENT = pair.accent; ACCENT2 = pair.accent2; preset = pair.preset
            ACCENT_TINT = pair.accent; ACCENT2_TINT = pair.accent2   // 取色器即时生效
        }
    }

    /** 保存本地图库槽位（需求③④：背景 / 横幅；空串 = 取消选用）。 */
    internal fun saveLocalSlots(prefs: SharedPreferences, bg: String? = null, hero: String? = null) {
        if (bg != null) localBg = bg
        if (hero != null) localHero = hero
        prefs.edit().putString("local_bg", localBg).putString("local_hero", localHero).apply()
    }

    /** 首页横幅槽位（3.7.94）：hero 是**全局单份**（网页首页在用），APP 只记服务端
     *  当前启用的图库文件名做「使用中」角标——APP 不渲染横幅，无需本地字节。 */
    var galleryHero by mutableStateOf("")
    /** 背景图不透明度 0..1（3.7.85 用户需求：主题里用滑条实时调）。
     *  是 snapshot 状态——拖动时 `ThemeBackground` 直接重组重绘，所见即所得。 */
    var bgAlpha by mutableStateOf(DEFAULT_BG_ALPHA)
    var gallery by mutableStateOf<List<ThemeGalleryItem>>(emptyList())

    fun bgPath(ctx: Context): File = File(ctx.filesDir, "theme_bg.img")

    fun load(prefs: SharedPreferences) {
        // 3.7.126：联网/本地两份色对各自读档；全局 ACCENT/ACCENT2 按**存档模式**直取
        // （启动不渐变；存档模式读 local_mode 键，与 AppState.init 的恢复同源同值）。
        val a1 = parseHexColor(prefs.getString("theme_accent", "")) ?: Color(0xFFFF3DF2)
        val a2 = parseHexColor(prefs.getString("theme_accent2", "")) ?: Color(0xFFB06BFF)
        val p1 = prefs.getString("theme_preset", "")?.takeIf { it.isNotEmpty() }
            ?: inferPreset(a1, a2)
        onlinePair = ThemeColorPair(a1, a2, p1)
        val l1 = parseHexColor(prefs.getString("local_theme_accent", "")) ?: CYBER.accent
        val l2 = parseHexColor(prefs.getString("local_theme_accent2", "")) ?: CYBER.accent2
        val lp = prefs.getString("local_theme_preset", "")?.takeIf { it.isNotEmpty() }
            ?: inferPreset(l1, l2)
        localPair = ThemeColorPair(l1, l2, lp)
        localBg = prefs.getString("local_bg", "") ?: ""
        localHero = prefs.getString("local_hero", "") ?: ""
        val start = pairFor(prefs.getBoolean("local_mode", false))
        accent = start.accent
        accent2 = start.accent2
        ACCENT_TINT = start.accent; ACCENT2_TINT = start.accent2
        preset = start.preset
        // 3.7.74：历史值 "custom"（相册直选）并入 "panel"——相册图现在先进图库再选用，
        // 已下载的那张仍留在 theme_bg.img 里，照常铺底。
        bgMode = if (prefs.getString("theme_bg", "default") == "default") "default" else "panel"
        bgName = prefs.getString("theme_bg_name", "") ?: ""
        bgVer = prefs.getLong("theme_bg_ver", 0L)
        bgAlpha = prefs.getFloat("theme_bg_alpha", DEFAULT_BG_ALPHA).coerceIn(0f, 1f)
    }

    /** 拖滑条：立即改内存状态（背景实时变），并把值落盘（拖动中也会写，值很小）。 */
    fun setBgAlpha(prefs: SharedPreferences, v: Float) {
        bgAlpha = v.coerceIn(0f, 1f)
        prefs.edit().putFloat("theme_bg_alpha", bgAlpha).apply()
    }

    /** 3.7.126 兼容门面：把当前全局色写回**当前模式**的持久化色对
     *  （旧调用点 ThemeScreen 的"自定义取色"走这里；改非当前模式请用 savePair）。 */
    fun saveColors(prefs: SharedPreferences) {
        savePair(prefs, localMode, ThemeColorPair(accent, accent2, preset))
    }

    /** 记档位（与 saveColors 分开：写色不等于换档，换档也不等于改色）。 */
    fun savePreset(prefs: SharedPreferences, id: String) {
        preset = id
        saveColors(prefs)
    }

    /** 颜色对撞上哪个预设；都不像 → custom（用户以前手动调过的颜色不会被误判成预设）。 */
    fun inferPreset(a: Color, a2: Color): String {
        val h1 = hexOf(a).lowercase()
        val h2 = hexOf(a2).lowercase()
        val hit = THEME_PRESETS.firstOrNull {
            it.accent.removePrefix("#").lowercase() == h1 &&
                it.accent2.removePrefix("#").lowercase() == h2
        }
        return hit?.id ?: "custom"
    }

    /** 记录"当前背景是哪一张"：三件事必须同时落盘，否则重启后版本键与图对不上。 */
    fun saveBg(prefs: SharedPreferences, mode: String, name: String, ver: Long) {
        bgMode = mode
        bgName = name
        bgVer = ver
        prefs.edit().putString("theme_bg", mode).putString("theme_bg_name", name)
            .putLong("theme_bg_ver", ver).apply()
    }
}

/**
 * 十六进制颜色解析（6 位 RGB 或 8 位 ARGB）——**必须补上 alpha**。
 *
 * 3.7.74 事故修复：3.7.73 的预设/自定义色走的是 `Color(hex.toLong(16).toInt())`，
 * 6 位值 `0xFF3DF2` 的 alpha 段是 0，于是选完颜色 ACCENT/ACCENT2 全变**全透明**：
 * 抽屉里选中的语言胶囊（字色 = ACCENT）看不见、主题预设圆点（底色 = ACCENT2）整排消失、
 * 底部胶囊高亮 tab 的深色字压在透明指示条上 → 用户报的"各个功能键都不显示字 / 黑底黑字"。
 * 解析失败返回 null（调用方回退默认色），绝不把坏值写进状态。
 */
internal fun parseHexColor(s: String?): Color? {
    val h = (s ?: "").trim().removePrefix("#").removePrefix("0x").removePrefix("0X")
    if (h.length != 6 && h.length != 8) return null
    val v = h.toLongOrNull(16) ?: return null
    val argb = if (h.length == 6) (0xFF000000L or v) else v
    return Color(argb.toInt())
}

/** Color → 6 位 RGB 十六进制（丢掉 alpha 段；配色表与偏好都用这个写法）。 */
internal fun hexOf(c: Color): String =
    Integer.toHexString(c.toArgb()).let { if (it.length == 8) it else it.padStart(8, '0') }
        .substring(2)