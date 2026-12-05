---
name: index-add-endpoint
description: 给这个项目加 HTTP 端点、加爬虫站点类型、或改双端共用的功能时，四处要一起改的清单（后端路由/前端/APP/语言包）。改到 API 或爬虫时用它，避免只改一端。
whenToUse: 要新增或修改 HTTP 端点、新增爬虫站点种类、或一个功能面板和 APP 都要有
---

# 加一条通道 = 四个地方 + 七种语言

## 一、先看要动哪几处（§4.6 双端三问）

开工前自问三次，答案写进 CHANGELOG 再动手：

1. 只动了一端吗？
2. 另一端有同质能力 / 同质视图吗？
3. 不同步的理由成立吗？——**只有"离线模式/本地下载"这类单端能力可以豁免**。

**触控类需求（左右滑动、长按、下拉刷新、双指缩放）默认落在 APP**，网页端不主动补同类手势；
要动网页手势必须先拿到用户明确指令（2026-11-09 反例：整批回滚重做）。

## 二、HTTP 端点的四处

| 处 | 文件 | 注意 |
|---|---|---|
| ① 领域路由 | `routes/<domain>.py` | 末尾必须补 `ROUTES` 表一行 `('get', '/api/…', fn, False)`，`register()` 自动挂载 |
| ② 面板前端 | `static/js/*.js` | 新文件要加进 `static/index.html` 的 `<script>` 列表，**顺序有语义**，只能追加在既有依赖之后 |
| ③ 版号 | — | 跑 `python scripts\bump_version.py panel X.Y.Z`，别手改 35 处 `?v=` |
| ④ APP | `android/app/src/main/java/…` | 若 APP 要用：`Features.kt` 声明 + 对应 Screen |

`routes/*` 里**模块级 `import app` 会循环导入**——只能写在函数体内，且必须按名取值
（`app.find_work(...)`），不能把函数对象存进模块名，否则 `monkeypatch` 静默失效。

## 三、爬虫站点类型的额外两处

新增一种站点（`kind`）要同时改：`services/crawl.py` 的 `_CRAWL_KINDS` + 清单文件名、
`services/crawl_fetch.py` 的 `DOWNLOADERS`、`services/crawl_lock.py` 的 `LOCKERS`、
`services/crawl_run.py` 的 `KINDS`。少一处测试就会红在 `tests/test_crawl_eh.py` 那类断言上。

## 四、语言包（1 基准 + 7 译文，不是"双语"）

简体中文原文就是 key 本身，译文是 `zh-Hant / en / ja / ko / ru / th / vi` 七套。

- 网页：`static/js/i18n_lang_<code>.js`，**一个语言一个文件**，表名必须与 `t()` 查表的 code
  逐字相同（`I18N_PACKS['zh-Hant']`，写成 `zh_hant` 就是死数据：键在、查不到、界面静默回退）。
- APP：`Strings*.kt`，新批次用 `I18N_EXTRA<n>` 一个文件装 7 语，老的四件套不要再追加。
- `%1..%9` 占位集合必须与中文 key 一致（语序可换）；emoji 不进 key；磁盘文件名不译。
- **报"已七语化"之前先跑** `python scripts\i18n_gap_report.py --quiet`，别凭印象。

## 五、验证

```bat
python scripts\affected_tests.py --rev HEAD
python scripts\preflight.py --quick
```

前端改动必须亲眼实测，且**只准对 127.0.0.1:8767 测试模式截图**
（`python scripts\test_panel.py start`）；对完整模式面板截图会让会话被内容审查截断。
不测就在 CHANGELOG 里如实写"未实测"，虚报视同违反 §4.4。
