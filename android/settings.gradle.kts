pluginManagement {
    repositories {
        // 只在"缓存里没有该依赖"时才会被访问；构建命令仍然是 --offline（见
        // docs/engineering-discipline.md），日常出包不产生任何网络请求。
        // 加它是因为本机基线仓库此刻不可达：plugins.gradle.org 走 Clash 时 TLS 握手
        // 被中断（Remote host terminated the handshake），直连又解析不了 maven central
        // 的域名（2026-11-20 实测），只有镜像站两条路都通。
        maven("https://maven.aliyun.com/repository/gradle-plugin")
        maven("https://maven.aliyun.com/repository/google")
        maven("https://maven.aliyun.com/repository/public")
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        maven("https://maven.aliyun.com/repository/google")
        maven("https://maven.aliyun.com/repository/public")
        google()
        mavenCentral()
    }
}
rootProject.name = "BibliotecaReader"
include(":app")
