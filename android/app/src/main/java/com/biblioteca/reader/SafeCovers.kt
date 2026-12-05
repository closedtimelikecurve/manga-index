package com.biblioteca.reader

/* 3.7.110 内测模式（所有封面换占位图）——AppState 的状态同步与切换。
   3.7.130 改**纯本机**：开关落在手机 SharedPreferences（"safe_covers"），封面替换由
   MainActivity 装的 SafeCoverInterceptor 在加载器层完成，**不再读写服务端 config**——
   双实例共享 config.json 的回滚隐患随之消失，本地模式同样可用。
   状态字段 `safeCovers` 必须留在 AppState 里（mutableStateOf 的宿主），这里只做扩展。 */

/** 切开关（纯本机）：写内存镜像 + 落盘，即时生效（拦截器逐请求读 Api.safeCovers）。 */
internal fun AppState.toggleSafeCovers(on: Boolean) {
    Api.safeCovers = on
    prefs.edit().putBoolean("safe_covers", on).apply()
    safeCovers = on
}
