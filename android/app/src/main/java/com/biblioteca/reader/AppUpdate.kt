package com.biblioteca.reader

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Request
import org.json.JSONArray
import java.io.File

/* ================================================================
   3.9.19 APP 自动更新：**只读 GitHub Releases**

   背景（3.9.18 / 面板 3.10.1）：`/api/app-version` 与 `app_releases/` 一起下线，
   面板不再派发 APK——对非开发者用户，那只是多一层依赖。安装包改为随 GitHub
   Releases 独立发布，文件名契约 `Index-v<versionName>-<versionCode>.apk`。

   判定口径：拉 `https://api.github.com/repos/<repo>/releases`，在全部
   **非草稿、非预发布** release 的 assets 里找符合契约的文件名，取 versionCode
   最大者，与本机 `longVersionCode` 比。只多不少地说：面板完全不参与这件事，
   没配服务器地址也能查到新版本。

   两个踩过的坑，写在这里免得下次重踩：

   1. **不能走 `Api.req()`**。那个函数会给请求加上 `X-Token`（面板访问令牌）。
       更新检查打的是 github.com，没有任何理由把面板令牌发给第三方。
   2. GitHub API 强制要求 `User-Agent`（OkHttp 默认不发）——漏了直接 403，
       用户看到的就是"检查更新永远失败"，而错误信息只有一句 HTTP 403。
   ================================================================ */

/** GitHub 上的一个 APK 资产；版本两半都来自文件名，不与任何服务端字段耦合。 */
internal data class RemoteApk(
    val versionName: String, val versionCode: Int, val url: String, val size: Long
)

/** 更新检查的可观察状态。
 *
 *  放独立对象而不是塞进 `AppState`：后者已顶到 F005 的文件行数上限（3.7.64 起
 *  一路往外拆函数就是这个原因），而且这些字段与面板连接状态毫无关系。 */
internal object AppUpdate {
    var info by mutableStateOf<RemoteApk?>(null)
    /** 非空 = 正在下载（弹窗正文改显示它，按钮置灰）。 */
    var msg by mutableStateOf("")
    var checking by mutableStateOf(false)
}

private const val REPO = "closedtimelikecurve/manga-index"
private const val RELEASES_URL = "https://api.github.com/repos/$REPO/releases?per_page=20"
private const val UA = "Index-App"

/** APK 文件名契约：`Index-v<versionName>-<versionCode>.apk`（见 docs/engineering-discipline.md）。 */
private val APK_NAME = Regex("""^Index-v(.+)-(\d+)\.apk$""")

/** 从 `/releases` 的 JSON 里挑 versionCode 最大的 APK；没有符合契约的资产返回 null。 */
internal fun pickLatestApk(releases: JSONArray): RemoteApk? {
    var best: RemoteApk? = null
    for (i in 0 until releases.length()) {
        val rel = releases.optJSONObject(i) ?: continue
        if (rel.optBoolean("draft") || rel.optBoolean("prerelease")) continue
        val assets = rel.optJSONArray("assets") ?: continue
        for (j in 0 until assets.length()) {
            val a = assets.optJSONObject(j) ?: continue
            val m = APK_NAME.find(a.optString("name")) ?: continue
            val code = m.groupValues[2].toIntOrNull() ?: continue
            if (best != null && code <= best.versionCode) continue
            best = RemoteApk(m.groupValues[1], code, a.optString("browser_download_url"), a.optLong("size"))
        }
    }
    return best
}

/** 拉一次 releases 并解析；网络/HTTP 异常直接抛给调用方决定是否提示。 */
private fun fetchLatestApk(): RemoteApk? {
    val req = Request.Builder().url(RELEASES_URL)
        .header("User-Agent", UA)
        .header("Accept", "application/vnd.github+json")
        .build()
    val resp = Api.http.newCall(req).execute()
    resp.use {
        if (!it.isSuccessful) throw ApiException("HTTP ${it.code}")
        return pickLatestApk(JSONArray(it.body?.string() ?: "[]"))
    }
}

/** 静默流式下载到 cacheDir（FileProvider 只暴露了 cache，见 res/xml/file_paths.xml）。 */
private fun downloadApk(url: String, dest: File) {
    val req = Request.Builder().url(url).header("User-Agent", UA).build()
    val resp = Api.http.newCall(req).execute()
    resp.use {
        if (!it.isSuccessful) throw ApiException("HTTP ${it.code}")
        val ins = it.body?.byteStream() ?: throw ApiException(AppI18n.s("空响应"))
        dest.outputStream().use { outs -> ins.copyTo(outs) }
    }
}

/** 用户点过「暂不更新」的 versionCode：自动检查不再打扰同一版，手动检查无视它。 */
private fun AppState.dismissedApk(): Int = prefs.getInt("dismissed_apk", 0)

/** 记下"这版先不装"并收起弹窗（自动检查不再为同一版打扰）。 */
internal fun AppState.dismissApk(a: RemoteApk) {
    prefs.edit().putInt("dismissed_apk", a.versionCode).apply()
    AppUpdate.info = null
}

/**
 * 查一次有没有新版。
 *
 * @param force 用户主动点的「检查更新」：无视「暂不更新」、且**一定有反馈**
 *              （有新版/已最新/查不到/失败都会给一句话）；自动检查只在真有新版时弹窗。
 */
internal fun AppState.checkAppUpdate(force: Boolean = false) {
    if (!force && (AppUpdate.checking || AppUpdate.info != null)) return
    AppUpdate.checking = true
    scope.launch {
        try {
            applyUpdateCheck(withContext(Dispatchers.IO) { fetchLatestApk() }, force)
        } catch (e: Exception) {
            if (force) appToast(AppI18n.sf("检查更新失败：%1", e.message))
        } finally {
            AppUpdate.checking = false
        }
    }
}

/** 拿到远端版本后的判定（与 3.7 那版同构，只是来源从面板换成了 GitHub）。 */
private fun AppState.applyUpdateCheck(a: RemoteApk?, force: Boolean) {
    val cur = currentVersionCode()
    if (a == null) {
        if (force) appToast(AppI18n.s("GitHub 上没有找到安装包"))
        return
    }
    if (a.versionCode > cur && (force || a.versionCode > dismissedApk())) {
        AppUpdate.info = a
        if (force) appToast(AppI18n.sf("发现新版本 v%1", a.versionName))
        return
    }
    if (force) {
        appToast(AppI18n.sf("已是最新 · 本机 %1(%2)", currentVersionName(), cur) +
            AppI18n.sf(" · GitHub %1(%2)", a.versionName, a.versionCode))
    }
}

/**
 * 下载并拉起系统安装器。
 *
 * 弹窗**在下载期间保持打开**（`AppUpdate.msg` 显示「下载中…」、按钮置灰），
 * 装完/失败才收起——旧版是先把 `info` 清掉再下载，那句「下载中…」用户从来没见过。
 * 安装本身仍要系统确认：`REQUEST_INSTALL_PACKAGES` 给了权限，但每一步都由用户点。
 */
internal fun AppState.installApk(a: RemoteApk) {
    AppUpdate.msg = AppI18n.s("下载中…")
    scope.launch {
        try {
            val apk = File(ctx.cacheDir, "update.apk")
            withContext(Dispatchers.IO) { downloadApk(a.url, apk) }
            val uri = androidx.core.content.FileProvider.getUriForFile(ctx, ctx.packageName + ".fileprovider", apk)
            val intent = android.content.Intent(android.content.Intent.ACTION_VIEW)
                .setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
            AppUpdate.info = null
            ctx.startActivity(intent)
        } catch (e: Exception) {
            appToast(AppI18n.sf("更新失败：%1", e.message))
        } finally {
            AppUpdate.msg = ""
        }
    }
}
