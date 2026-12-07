package com.biblioteca.reader

/** 3.9.19 语言包批次三十：APP 更新改读 GitHub Releases。
 *
 *  用户 2026-12-07：「把只读 GitHub Releases 的更新检查加上去」。面板 3.10.1 起
 *  不再派发 APK，`/api/app-version` 已下线，所以界面文案里不能再出现"服务器派发"。
 *  「发现新版本 v%1」「立即更新」「暂不更新」「检查更新失败：%1」「已是最新 · 本机 %1(%2)」
 *  「下载中…」「更新失败：%1」等既有 key 原样复用（7 语言已在旧批次里翻好），
 *  这里只补三句"来源变成 GitHub"之后才需要的新话。
 *
 *  每键一行 `"key" to "value"`：覆盖率收集器只认这种单行写法。 */
internal val I18N_EXTRA29: Map<String, Map<String, String>> = mapOf(
    "zh-Hant" to mapOf(
        "GitHub 上没有找到安装包" to "GitHub 上沒有找到安裝包",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "偵測到新版本（%1 MB），目前版本較舊，是否現在下載並安裝？",
    ),
    "en" to mapOf(
        "GitHub 上没有找到安装包" to "No APK found on GitHub",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "New version found (%1 MB); this build is older. Download and install now?",
    ),
    "ja" to mapOf(
        "GitHub 上没有找到安装包" to "GitHub にインストーラーが見つかりません",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "新しいバージョン（%1 MB）が見つかりました。現在の版は古いものです。今すぐダウンロードしてインストールしますか？",
    ),
    "ko" to mapOf(
        "GitHub 上没有找到安装包" to "GitHub에서 설치 패키지를 찾지 못했습니다",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "새 버전(%1 MB)을 찾았습니다. 현재 버전이 오래되었습니다. 지금 다운로드하여 설치할까요?",
    ),
    "ru" to mapOf(
        "GitHub 上没有找到安装包" to "На GitHub не найден установочный пакет",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "Найдена новая версия (%1 МБ), текущая устарела. Скачать и установить сейчас?",
    ),
    "th" to mapOf(
        "GitHub 上没有找到安装包" to "ไม่พบไฟล์ติดตั้งบน GitHub",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "พบเวอร์ชันใหม่ (%1 MB) เวอร์ชันปัจจุบันเก่ากว่า ดาวน์โหลดและติดตั้งตอนนี้ไหม",
    ),
    "vi" to mapOf(
        "GitHub 上没有找到安装包" to "Không tìm thấy tệp cài đặt trên GitHub",
        " · GitHub %1(%2)" to " · GitHub %1(%2)",
        "检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？" to "Đã có phiên bản mới (%1 MB), bản hiện tại đã cũ. Tải về và cài đặt ngay?",
    ),
)
