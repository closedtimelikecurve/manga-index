package com.biblioteca.reader

import coil.intercept.Interceptor
import coil.request.ImageResult
import java.io.File

/** 3.7.130 内测模式改纯本机：Coil 请求拦截器——开关打开时，所有封面请求
 *  一律改取内置占位图（`safe_cover_placeholder`）：
 *  · 服务端封面 `/cover?...`；
 *  · 探针封面 `/api/crawl/probe/cover?...`；
 *  · 本机封面快照（`covers/<group>/<work>.jpg` 的 File 请求，书架/下载页在用）。
 *  放在加载器层而不是各调用点：封面入口多，漏一处等于没盖住。
 *  逐请求读 Api.safeCovers（Compose State）——开关切换后新请求立即生效。 */
/** 装载带封面拦截器的 ImageLoader（MainActivity.onCreate 首帧前调用）；
 *  顺手把内测开关从本机 prefs 装进 Api（AppState 构造前生效）。 */
internal fun installSafeCoverImageLoader(ctx: android.content.Context) {
    Api.loadSafeCovers(ctx.getSharedPreferences("biblioteca", android.content.Context.MODE_PRIVATE))
    coil.Coil.setImageLoader(coil.ImageLoader.Builder(ctx)
        .components { add(SafeCoverInterceptor()) }.build())
}

internal class SafeCoverInterceptor : Interceptor {
    override suspend fun intercept(chain: Interceptor.Chain): ImageResult {
        val req = chain.request
        val masked = Api.safeCovers && when (val d = req.data) {
            is String -> d.contains("/cover?") || d.contains("/api/crawl/probe/cover")
            is File -> d.absolutePath.split(File.separatorChar).contains("covers")
            else -> false
        }
        if (!masked) return chain.proceed(req)
        val uri = android.net.Uri.parse(
            "android.resource://" + req.context.packageName + "/" + R.drawable.safe_cover_placeholder)
        return chain.proceed(req.newBuilder().data(uri).memoryCacheKey("safe-cover").build())
    }
}
