package com.biblioteca.reader

import kotlinx.coroutines.launch

/* ================================================================
   版本号展示与面板兼容性检查（3.7.64 从 AppState 拆出：该文件有效代码到 500 行上限）

   3.9.18 起**面板不再派发 APK**：`/api/app-version` 与 `app_releases/` 一起下线，
   安装包一律走 GitHub Releases 独立发布。所以这里只剩两件事：

   * 本机版本号（设置页展示）；
   * 面板 ↔ APP 的接口级兼容检查（`checkCompat`，面板换新版时提示"面板较旧"之类）。
   ================================================================ */

/** 本机版本（code / name）——设置页展示用。 */
internal fun AppState.currentVersionCode(): Int = try {
    val pm = ctx.packageManager
    if (android.os.Build.VERSION.SDK_INT >= 28) pm.getPackageInfo(ctx.packageName, 0).longVersionCode.toInt()
    else @Suppress("DEPRECATION") pm.getPackageInfo(ctx.packageName, 0).versionCode
} catch (_: Exception) { 0 }

internal fun AppState.currentVersionName(): String = try {
    ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: ""
} catch (_: Exception) { "" }

/**
 * 异步跑一次兼容性检查（启动、恢复联网、首页加载成功，三条路都会走到）。
 *
 * 为什么还留三条触发点：`checkCompat()` 自带"只提示一次"的门（`compatShown`），
 * 但启动那次首页请求失败（离线 / 扫描中）就拿不到 `/api/config`——三条路互为兜底。
 * 失败一律静默：离线是常态，弹窗只在真不兼容时出现。
 */
internal fun AppState.checkCompatAsync() {
    if (serverUrl.isEmpty()) return
    scope.launch { checkCompat() }
}
