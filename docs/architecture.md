# 系统结构地图 · 架构评估 · 重构路线图

> 面向后续维护者（人 / agent）。目的：**改一处只需读一个文件**。
> 最近更新：2026-10-18（结构重构 Stage 1~7 完成：状态对象化 → 路由分层 → 业务下沉）。
> 历史审计：`docs/code-audit-2026-10-15.md`（那份报告的数字已被本次重构改写，见 §七）。
> 规则（怎么改、预算、豁免）在 **`docs/engineering-discipline.md`**，本文只说"现在长什么样、为什么这样切"。

---

## 一、总览（数据流）

```
作品文件（文库根 D:\<文库根>：社团/作品.zip 或 作品名/图片…）
        │
        │  djc_parse.py（纯解析：文件名 → 社团/画师/标题/原作/汉化…）
        ▼
services/scan.py（扫描 → make_work 作品 → scan_groups 社团）
        │        ▲ 增量签名命中 library_index.json，不重复开包
        ▼
services/index_cache.py（_state/library_index.json 缓存 + SWR 后台重扫）
        │        └─ 3.6.246 起整轮 LIB 另存 _state/library_snapshot.json（跨重启快速启动）
        │
        ▼
meta_store.py（SQLite `_app/meta.db`：works/tags/author/reading/follows…）
        ▲ 落库 sync_scan（双护栏：_scan_ctx 快照校验 + 骤减闸门）
        │
routes/*.py（薄层，端点数见 docs/STATS.md）──► static/（网页面板）  +  安卓 APP（同一套 API）
```

分层（自下而上，**依赖只能向下**）：

| 层 | 文件 | 性质 | 说明 |
|---|---|---|---|
| 解析层 | `djc_parse.py` | 纯函数 | 文件名 → 结构化词条。无 I/O、无状态。 |
| 工具层 | `common.py`、`panel/{deps,paths,audio,pages}.py` | 纯/无状态 | 路径、配置、媒体名、LRC、页序。 |
| 规则层 | `panel/naming.py` | **纯函数** | 字段 → 规范文件名（用户可见的命名契约）。 |
| 资源层 | `panel/{archive,images}.py` | 有缓存状态 | 压缩包句柄池、页缓存、缩略图、低带宽转码。 |
| 状态层 | `panel/state.py` | **唯一可变状态** | `LibraryState`（`app.state` 唯一实例）。 |
| 数据层 | `meta_store.py` | 有 DB 状态 | SQLite 唯一事实源 + 连接/迁移；扫描落库、检索、收件箱、首启迁移、备份、原作分区、画师档案已拆出七条支线（`services/*`，经 PEP 562 惰性再导出） |
| 服务层 | `services/*.py` | 业务实现 | 扫描、索引、查询、改名、收件箱、身份归一、封面、启动器… |
| 路由层 | `routes/*.py` | 薄层 | 87 端点按域拆 14 份；跨域取值一律**函数内 `import app`** + `app.xxx`（模块级 import 会成环）。 |
| 装配层 | `app.py` | — | 常量 + Flask 实例 + 请求钩子 + 再导出命名面 + `main()` 调用。 |
| 外壳 | `index_launcher.py` + `launcher_{core,proc,ui}.py` | 独立进程 | tkinter 启动器：入口 58 行，配置/进程/视图三分（13 项烟测）。 |
| 桌面壳 | `desktop/` | 独立进程 | 3.9.39 起：pywebview + 系统 WebView2 出原生窗口（`Index Desktop.exe`，约 13 MB），复用 `launcher_proc` 起停服务。3.9.40 起主窗口是**实例控制台**（本地/远程/测试三实例起停 + 日志），文库页面在按需打开的第二个窗口里。3.9.41 起控制台分用户/开发者两级：控制台侧只是防误触（守卫在 `desktop/api.py` 的 `_need`），手机侧是真边界（`services/role_gate.py` 按设备令牌角色回 403）。3.9.42 起应用名统一为 **Index Desktop**（窗口标题经 `pageopts.TITLE_SHIM` 给页面自写的 `document.title` 加前缀）；3.9.43 起产物文件名也改为 `Index Desktop.exe`（`AppShell.spec` 的 `name=`）。3.9.44 起有**系统托盘**（`desktop/tray.py`，pystray）：关窗收进通知区、右键管三实例；3.9.45 起托盘「退出」先停三实例（含清扫 app.py 孤儿）再退出。与 tkinter 壳并存，互不替换。 |
| 爬虫域 | `crawlers/` | 本进程线程 | 3.7.58 起由 `services/crawl_run.py` 调度（先锁定作品 → 再集中爬取），不再拉子进程；`crawlers/*.py` 仍可单独 `python` 运行。3.7.59 起对外区分为**清单爬虫**（#/crawl，五任务按清单跑）与**分区爬虫**（#/probe，按作者/社团/同人名勾选），两边任务槽完全独立。 |
| 前端 | `static/js/*.js`（31 片） | 全局脚本 | classic script 顺序加载、共享全局词法环境；按视图切片，最长的 `probe.js` 463 行（计时器另拆 `probeclock.js`）。其中 8 片是语言包（7 语言各一片 + `i18n_langs.js` 收尾），属**数据**、走 `data_lines` 预算（`scripts/gate_data.py`）；全局状态唯一持有者是 `window.App.state`（`core.js`，3.6.244）。 |

---

## 二、目录地图

`D:\<文库根>\_app\`：

| 路径 | 行数 | 职责 |
|---|---:|---|
| `app.py` | 646（代码 259） | **装配层**：常量 / Flask 实例 / `@app.before_request` 门禁 / 全局错误兜底 / `services.*` 再导出 / `main()` 入口 |
| `common.py` | 241 | `APP_DIR`/`CONFIG_FILE`、config 读写、`LOG_DIR`/`STATE_DIR`/`CACHE_DIR`、`unique_path`、`clean_term` |
| `djc_parse.py` | 527 | 命名解析（纯函数） |
| `meta_store.py` | 516 | 元数据层：连接 / 表结构 / 评分阅读 / 收藏集 / 迁移入口 |
| `services/db_sync.py` | 279 | 扫描落库五阶段（sync_scan） |
| `services/search.py` | 133 | 全文检索（FTS + LIKE） |
| `services/inbox_db.py` | 108 | 收件箱登记 + 内容哈希去重 |
| `services/db_bootstrap.py` | 75 | 首启 config→DB 迁移 |
| `index_launcher.py` | 58 | 启动器入口：再导出 + `main()` |
| `launcher_core.py` | 301 | 面板配置/常量/日志/全局状态（ST/PROC/PORT） |
| `launcher_proc.py` | 420 | netstat/端口探测、Tailscale、Popen 启停与重启 |
| `launcher_ui.py` | 471 | tkinter 画布：品牌区、功能卡、事件、状态轮询 |
| `desktop/shellenv.py` | 65 | 桌面壳根目录探测 + 回填 `sys.argv[0]` 后 import `launcher_core`（其常量全在导入期求值） |
| `desktop/svcctl.py` | 73 | 服务探测/拉起/停止：`probe` 只认带 `panelVersion` 的 `/api/config`，`ensure_running` 必带 `--no-browser` |
| `desktop/instances.py` | 220 | 三实例注册表（本地 8765 / 远程 8766 / 测试 8767）：四态 `status`、起停重启、日志尾、占位图探针 |
| `desktop/api.py` | 315 | `js_api` 对象 `DeskApi`：控制台页的全部动作入口；实例动作、`role_info`/`unlock`/`lock`、开发者操作转发（转发到 `desktop/devops.py`）。异常统一转 `{ok:false}` 不抛 |
| `desktop/devops.py` | 367 | 开发者专属操作：启动参数覆盖/自定义命令、config 写入（走本机 HTTP）、轮换主令牌、备份恢复、设备角色。不 import webview，可脱离窗口测 |
| `desktop/tray.py` | 291 | 系统托盘（pystray）：`run_detached` 起图标线程、每 2.5 s 轮询三实例、状态签名变了才重建菜单、`closing` 回 `False` 把关窗变成收进托盘 |
| `desktop/panelwin.py` | 82 | 面板窗口单例复用：切实例只换 URL，关掉后 `closed` 复位 |
| `desktop/pageopts.py` | 118 | 窗口尺寸/`file://` URL/三个必须覆盖的 pywebview 默认值/`window.open` 与 `document.title` 两个垫片 |
| `desktop/app_shell.py` | 115 | 入口：建控制台窗口（`js_api=DeskApi`）→ `webview.start(func=...)` 里挂托盘 → 退出先 `tray.stop()`；托盘那条退出路径已停过实例，事件循环莫名结束时兜底再 `instances.stop_all()` |
| `desktop/ui/control.*` | 480 | 控制台页（`control.html` 106 / `control.css` 202 / `control.js` 172；`.css`/`.html` 不计行数） |
| `desktop/ui/devpanel.js` | 403 | 开发者面板：启动参数/配置/备份/设备四 tab、口令对话框、通用二次确认 |
| `services/roles.py` | 约 145 | 两级角色的存储与校验：口令只存 `sha256("idx-role:"+口令)`，角色只存在内存 |
| `services/role_gate.py` | 71 | 按**设备令牌角色**挡破坏性端点（端点名白名单），被 `app.py:_token_gate` 调用 |
| `desktop/AppShell.spec` | 81 | PyInstaller 配置 → `dist/Index Desktop.exe`（`hiddenimports=['clr','clr_loader']` + `collect_data_files('webview')` + `desktop/ui` 进 datas + `excludes` 排掉 numpy/PIL 的 avif·webp 解码器） |
| `migrations/` | 712 | 一次性迁移/规范化 CLI（base 112 / migrator 227 / modes 373；`migrate.py` 只剩 80 行入口） |
| `panel/` | ~1180 | 服务端子包（§三） |
| `routes/` | — | 路由层，按域拆分（域数与端点见 [STATS.md](STATS.md)） |
| `services/` | 3100 | 业务实现（§五） |
| `crawlers/` | 3165 | 五任务爬虫 + 维护脚本；wnacg 一族已拆 `wnacg_{base,net,match,download,text,search}` + `nh_api`（`python crawlers/x.py` 与 `from crawlers import x` 都成立）；`wnacg_search` 只解析搜索结果（供分区爬取勾选，不做相似度裁决）；`eh_archive` 是 E站 官方存档路（整包一次 HTTP，需 cookie + GP，`_fetch_zip` 里排在种子路之前）；`eh_vpn` 经 Clash 控制接口切出口节点，**只给 E站 搜索用**（下载不走：archiver 要 cookie，出口跨区跳变是账号风控特征） |
| `static/` | — | `index.html` / `js/`（按域拆的 classic script，片数见 STATS.md） / `style.css` |
| `scripts/` | — | `quality_gate.py`（工程闸门）、`gate_android_contracts.py`（F009 双端静态契约，零依赖）、`scan_watermark.py`（水印扫描）、`deref_watermark.py`（含水印作品换源）、`wm_zone.py`（把仍带水印的归入临时分区）、`find_duplicates.py`（主库内去重，页内容指纹）、`find_ext_duplicates.py`（跨库重复筛查：社团/画师收窄 → 日文裸词条同一部判定）、事故恢复脚本、`dispatch_apk.bat` |
| `tests/` | 53 文件 / **444 项** | pytest；`conftest.py` 负责隔离 |
| `docs/` | — | 本文 + `engineering-discipline.md` + `quality-budget.json` + 历史审计 |

### 运行时产物目录

程序根目录只放**代码与用户配置**；其余归入 `_` 前缀功能目录（均已 `.gitignore`）：

| 目录 | 内容 | 可删？ |
|---|---|---|
| `_logs/` | `panel.log`、`crawl_log*.txt`、`Index_error.log` | 是 |
| `_state/` | `library_index.json`、`region_covers.json`、`crawl_state*.json` | 是（删 → 重扫） |
| `_cache/` | `thumb/`、`low/`、`upload/`、`jm_tmp/`、`nh_tmp/` | 是 |
| `_inbox/` | 收件箱作品实体（**不是缓存**） | 否 |
| `_rescue/` | 大批量文件操作的 sha1 清单留档（`<操作>-<日期>.json`，几 KB，**不含作品副本**） | 是（只是历史凭据） |

### 文库目录结构（`D:\<文库根>`）与归档落位

文库根**不归仓库管**（`config.json` 的 `root`），但目录形态是用户可见的契约，故记在这里。
一部作品的档案夹**只由文件名方括号里的社团词条决定**（`services/manage.py::_resolve_archive_term`），
落位 `<root>\<词条>\<作品文件>`：

| 文件名形态 | 现在的落位 | 备注 |
|---|---|---|
| `[A (b)] 标题` | `A\` | 单画师 |
| `[B (b)] 标题`（B 即画师本人） | `B\` | 个人社团，与上一行同形 |
| `[A,B (c,d)] 标题` | `A,B\` | **社团层面**合作：合成目录整串照抄（3.6.187 起）。作品仍交叉出现在 A 与 B 两个社团页里，合成目录只是存储位置 |
| `[A (b,c)] 标题` | `A\b,c\` | **社团内**多画师合作：社团目录下再一层画师子目录（3.6.186 起） |

**合作社团合成目录（3.6.187，用户 2026-10-31 拍板）**：`[A,B]` 落 `A,B\`，分隔符统一成
半角逗号（磁盘上已有 `A、B` 写法的沿用）。判定只此一处：`services/coop.py::_archive_dir_name`，
入库与改名共用。**与 3.7.4 的旧口径相反**（旧口径"摊进主社团 A\"，其 `_coop_primary` 已删除）。

- 展示层不变：作品仍交叉出现在 A 与 B 两页，合成名**不**作为额外社团出现在列表里
  （`_prune_composite_groups` 摘的是列表里的壳，不删磁盘目录）。
- 键（`works.key`）仍锚在一个子社团名下（历史上就是如此），所以迁目录不会动阅读进度/收藏。

**画师子目录（3.6.186，用户 2026-10-31 拍板）**：方括号里社团词条**不含**合作分隔符、
且画师 ≥2 时，落位多套一层 `A\b,c\`。判定只此一处：
`services/coop.py::_archive_subdir`，入库（`services/scan.py::_archive_dest_dir`）与改名
（`services/manage.py::_apply_rename`）共用——两处各写一份必然分裂成"入库分了层、改名又摊平"。

- 子目录名 = 画师**排序后**用半角逗号连接，逐个过 Windows 非法字符清洗。
  排序而不是照抄署名顺序：同一对画师两种写法都在库里（`(kino,konomi)` / `(konomi, kino)`），
  照抄会把一个合作对劈成两个目录，重新入库还会换位置。署名顺序留给文件名。
- 单画师、合作社团、无画师情形都不分层；`[B (b)]` 仍按个人社团走 `B\`。
- 扫描侧无需特判：`_bucket_by_circle` 按作品自己的 circle 分桶，子目录不会变成社团。
- 存量迁移：画师子目录 68 部（`_rescue/画师子目录迁移-20261031.json`）、
  合成目录 9 部（`_rescue/合成目录迁移-20261031.json`），均 sha1 校验一致（§五 口径）。

---

## 三、`panel/` 包（基础设施，无业务决策）

`app.py` 用 `from panel.X import ...` **再导出**，`app.natural_key`、`app._archive_read` 等命名面不变
（大量测试依赖）。`_WATCH_FILES` 自动纳入 `panel/*.py`（改动触发"代码改过没重启"检测）。

| 模块 | 职责 | 打桩点（测试直接改这些名字） |
|---|---|---|
| `panel/deps.py` | 可选依赖探测 `PIL_OK`/`RAR_AVAILABLE` | — |
| `panel/paths.py` | 路径/媒体名工具与常量 | `list_zip_images` |
| `panel/archive.py` | 压缩包句柄池、页缓存、视频临时文件 | `PAGE_CACHE_MAX_BYTES`、`_archive_read` |
| `panel/images.py` | 封面 LRU、缩略图、低带宽转码、Tailscale 判路 | `LOW_DIR`、`_tailnet_direct_map` |
| `panel/audio.py` / `panel/pages.py` | 音频页与页序/版本分组 | — |
| `panel/naming.py` | 规范文件名（纯函数，7 个具名步骤） | — |
| `panel/state.py` | `LibraryState`（唯一可变状态） | 全部经 `app.state.*` |
| `panel/http.py` | `@mutating` + 登记表（app 与 routes 共用同一 set） | `_MUTATING_ENDPOINTS` |
| `panel/host.py` | `h()`：取"当前真正在跑的 app 模块"。3.6.243 起**无业务调用点**，只留做契约守护与外部兼容 | `tests/test_module_alias.py` |

---

## 四、`routes/`（端点与域数见 [STATS.md](STATS.md)）

> 端点数与域数**不再手抄**（3.6.245 起）：`python scripts/quality_gate.py --doc-stats`
> 会重新生成 `docs/STATS.md`。手抄必漂——本节曾写「87 端点 / 12 个域」，
> 而 2026-11-03 实测已是 102 / 14，且 `theme`/`probe`/`pair`/`remote` 四个域一直没登记进下表。

| 模块 | 端点数 | 内容 |
|---|---:|---|
| `routes/library.py` | 10 | 首页壳、`/api/config`、library(+meta)、circle、works、parse-info、增补信息/整标题、search |
| `routes/media.py` | 6 | pages / page / cover / audio(+manifest) / open |
| `routes/meta.py` | 17 | 作品元数据、评分、收藏夹、阅读进度/续读/统计、画师、关注、search2 |
| `routes/manage.py` | 7 | 删作品/封面、社团改名、画师改名、解散、黑名单 |
| `routes/manage_circle.py` | 3 | 区域封面读写（社团/画师/原作分区共用） |
| `routes/admin.py` | 12 | 面板重启、导入、上传分块/合并、备份/恢复/导出、APP 版本派发、配置保存 |
| `routes/inbox.py` | 5 | 收件箱列表/确认/清理半成品/删除/一键入库 |
| `routes/crawl.py` | 6 | 爬虫状态/启停/任务快照(`/api/crawl/job`)/清单读写 |
| `routes/originals.py` | 6 | 原作分区列表/检索/新增/加作品/移除/改名 |
| `routes/extlib.py` | 9 | 外部库（另一个磁盘目录）：`list`（社团墙+封面作品）/`group`（含页数）/`cover`/`pages`/`page`（可直接阅读）/`import`（移动而非复制）/`delete`（作品或整社团）/`refetch` + `refetch/status`（跨站换源重下并替换原包，3.9.0 自动档，保留给旧版客户端）。阅读不写元数据库、不记进度；换源逻辑在 `services/extlib_refetch.py` |
| `routes/extlib_fetch.py` | 2 | 外部库换源在「搜索下载器」里的接线（3.9.1）：`refetch/term`（日文裸标题 + 当前包页数/体积/首中尾尺寸）/`refetch/pick`（按用户选定的源下载并替换原包，`force` 只在确认"画质差也换"时给）。路径守卫复用 `routes/extlib._resolve` |
| `routes/authors.py` | 3 | 作者别名增删查 |
| `routes/probe.py` | 5 | 分区爬取：搜索 / 封面 / 勾选下载 / 进度 / 取消 |
| `routes/theme.py` | 11 | 主题背景图（按端槽位）：`/api/theme/bg` GET/POST/DELETE（`?client=web\|app`，缺省 app）+ hero 四端点 + 本机图库（列表/入库/取图/删除，内置图禁删）；两处取图端点是 `PUBLIC_ENDPOINTS`（`<img>` 带不了 X-Token） |
| `routes/pair.py` | 4 | 扫码配对（3.6.144 改一次性票据）：`/api/pair/info` 给 `{canPair, url, ticketTtl, reason, tunnels, candidates}`，**不再返回主令牌**；`/api/pair/qr` 返回 `{ok, svg, expiresIn}`，码内 `{"i","p"}`（票据 120 秒）；`POST /api/pair/claim` 票据换设备令牌（410 过期 / 409 已用 / 400 无效，**公开端点**——新手机还没有令牌）；地址由 `services/pair_target.py` 探测，没有可达地址时 409 |

**铁律**：`routes/*.py` 与 `services/*.py` 一律**函数内 `import app` + `app.xxx`**，两条禁令：
**不得按值捕获**（`from app import find_work` 会让 `monkeypatch.setattr(app, "find_work")` 静默失效；
`test_crawl_parallel` 打的是 `app.subprocess.Popen`，失效会真的拉起爬虫进程）、
**不得模块级 `import app`**（routes/services 都是 app.py 执行到一半时被导入的 → 循环导入，见 §6.1）。

3.6.241 之前这条纪律写作"一律 `h().xxx` 按名解析"——那时 `python app.py` 本模块是 `__main__`，
`import app` 会二次执行出第二个 Flask 实例。3.6.241 用 `sys.modules` 别名修掉根因，
3.6.242~3.6.243 把 routes 343 处 + services 608 处 + `panel/safecover.py` 1 处 `h().xxx`
全部改成显式取值；`h()` 仅作兼容层保留，新代码不要再写。

---

## 五、`services/`（业务实现）

| 模块 | 行数 | 内容 | 关键约束 |
|---|---:|---|---|
| `scan.py` | 564 | 扫描与分组：`collect_works_in_dir`/`make_work`/`scan_groups`/合作社团/别名合并/排序（身份计算 3.6.243 拆到 `work_identity.py`） | 只读，不改文件；由 4 项快照测试兜底 |
| `work_identity.py` | 93 | 文件名 → 身份字段：`_normalize_identity`/`_identity_personals`/`_identity_circles`/`_resolve_bare_identity`（3.6.243 从 `scan.py` 拆出） | **只依赖 app 侧原语，不反向 import `scan.py`**；名字从 `scan` 再导出 |
| `inbox.py` | 348 | 收件箱 + 导入流水线（`_inbox_sync`/`_import_process`/`_inbox_confirm_one`） | **所有调用含组内互调走 `app.xxx`**：`_inbox_dir` 被 conftest 打桩 |
| `identity.py` | 498 | 词条身份归一、别名体系、已解散、裸词条反查与词条救援（词条键/索引/名单 3.6.243 拆到 `term_index.py`） | 组内互调可直呼（名字都是本模块函数） |
| `term_index.py` | 190 | 词条比较键 / 印证索引（TTL 缓存）/ 画师→社团 / 黑名单与豁免名单（3.6.243 从 `identity.py` 拆出） | **只依赖 app.state、DB、config，不反向 import `identity.py`**；名字从 `identity` 再导出 |
| `manage.py` | 550 | 删除/改名/合并/归档决策/路径守卫/空目录清理 | 组内互调**必须**走 `app.xxx`：测试打桩 `app._delete`、`app._path_in_root` |
| `index_cache.py` | 583 | `library_index.json` 读写、作品级缓存、`_lib_touch`、SWR + 单飞重扫 | `_lib_touch` 是变更门禁的调用图根 |
| `boot_cache.py` | 273 | 跨重启 LIB 快照：`_state/library_snapshot.json` 保存/恢复 + 文库树指纹校验（3.6.246 快速启动） | 六项失效判据任一漂移必须丢弃；指纹排除 `IGNORE_DIRS` 与程序目录，否则 `_index_save` 会让快照永不命中 |
| `queries.py` | 211 | `find_group/find_work`、`public_*`、`tags_index`、`search_authors`、每日推荐 | 只读 |
| `server.py` | 437 | `main()`：参数解析/端口绑定/启动横幅/恢复 LIB 快照/后台首扫/主循环 | docstring 顶部三条铁律必须遵守；快照恢复必须先于第一个 `/api/library` |
| `covers.py` | 137 | 区域封面覆盖（三角色桶、改名交接） | — |
| `crawl.py` | 288 | 爬虫任务：进程句柄、五任务清单、断点计数、日志、`crawl_script_path` | 3.7.58 起只作存储层（不再拉进程） |
| `crawl_run.py` | 537 | 两段式任务引擎：锁定 → **准备封面（阻塞）** → 集中爬取、任务快照、取消、清单回写 | 五任务各一槽位；封面预算 90s/5 并发 |
| `crawl_lock.py` | 217 | 锁定阶段：词条 → 具体作品（aid / 标题 / 封面），五种任务各一个解析器 | 只用 `crawlers.*`，不出网下载 |
| `crawl_fetch.py` | 280 | 集中爬取：wnacg 直链 / JM 整本 / N站 ZIP，统一落收件箱 | 订阅字节回调供面板显示 |
| `crawl_dup.py` | 176 | 搜索结果的「疑似重复」预判：**只比当前分区**（画师/社团/同人）+ 裸名称相近 + 页数相近（系列新作放行） | 分区索引缓存 60s |
| `originals.py` | 99 | 原作归一/候选选名/词条库增删 | — |
| `crawl_probe.py` | 381 | 分区爬取探测：站点搜索 + 封面转码缓存（域名白名单防 SSRF，含 JM 图床） | — |
| `crawl_probe_sites.py` | 291 | 多站点适配：JM `search_site` / N站 v2 search / 两站整本下载 | 搜索 30s 守护线程上限 |
| `crawl_pick.py` | 260 | 勾选下载 → 收件箱 → 自动入库归区（后台线程，入库持 SCAN_LOCK；进度快照含站点/字节/当前项/版本号） | `_JOB` 单任务槽 |
| `panel_admin.py` | 120 | 自重启与"代码已更新"检测 | `_schedule_exec`/`_validate_fresh_code` 为打桩点 |
| `pair_target.py` | 310 | 配对二维码的远程地址探测：进程白名单（Tailscale/ZeroTier/EasyTier/frp/ngrok…）+ 本机非回环 IPv4 分类（CGNAT `100.64/10` 归 Tailscale）+ **端口 TCP 探测**（本地 8765 只绑回环，绝不能编进码里）+ 决策（config `pair_url` > 页面 host > 隧道进程）；无地址/无监听时 `ok=False`，**绝不回落到 127.0.0.1** | **纯函数、无 Flask**；`interfaces`/`procs`/`probe` 可注入，测试不碰真机环境 |
| `pair_tickets.py` | 162 | 一次性配对票据：签发 / 消费 / 清理。默认 120 秒（`pair_ticket_ttl` 可调，夹 30~600）；**一次性用独占标记文件**（`O_CREAT\|O_EXCL`）实现跨进程原子；落 `_state/` 以便 8765/8766 双实例都能验；来源 IP 只记录不校验（网页在电脑、APP 在手机，源 IP 天然不同） | **纯函数、无 Flask**；目录由调用方传入 |
| `pair_devices.py` | 274 | 设备令牌：`dev-` + 32 hex，**只存 sha256**；按文件 mtime 缓存哈希表（每个请求都会查）；支持单台吊销与"最近使用"5 分钟节流写盘 | **纯函数、无 Flask**；与主令牌并列，见 `app._token_gate` |
| `theme_store.py` | 228 | 主题槽位/图库原语：白名单、魔数、槽位副本、按端 active、内置图注册表、旧全局槽位迁移 | **纯函数、无 Flask**；路径由 `routes/theme.py` 传入（那里才是打桩面） |
| `opener.py` | 76 | 系统默认程序打开作品/封面 | — |
| `appenv.py` | 90 | 日志、`config_payload`、启动行为开关 | — |
| `extlib_refetch.py` | 474 | 外部库换源：跨站搜索 → 打分 → 下载 → 校验 → 替换（自动 `start` / 人工 `start_pick`） | 只动外部库目录，不写元数据库 |
| `refmatch.py` | 136 | **纯函数**：换源的标题匹配（裸标题、日文段提取、相似度、`_same_work` 同作判定、泛词下限） | **不 import `extlib_refetch`**，只被它 import；名字在那边再导出 |
| `refsettle.py` | 150 | 换源结算：新包该叫什么名字、替换后旧路径的事实（水印结论 / works 行）搬向新路径 | — |
| `refswap.py` | 176 | 替换落地队列：旧包被阅读器占用时新包入队，占用释放后自动交换（落 `_state/refswap/`） | Windows 句柄占用是它的存在理由 |

**再导出规则**：上面每个模块都在 `app.py` 里有一行 `from services.X import (...)`，
让 `app.find_work`、`app.scan_groups` 等命名面继续成立（测试与 routes 都靠它）。
**不要删这些再导出块**，除非同步改掉所有 `app.X` 引用与测试打桩点。

---

## 六、搬迁手册（搬代码前必读）

### 6.1 为什么用 `h()`，以及 3.6.241 之后为什么可以 `import app`

`python app.py` 时本模块是 `__main__`。在 3.6.241 之前，任何 `import app` 都会
**再执行一遍** app.py，得到第二个 Flask 实例和两份状态；所以全仓统一走
`panel/host.py::h()` 去 `sys.modules` 里按名抓取。

3.6.241（Stage A「解环」）在 app.py **最顶部**（docstring 之后、第一个业务 import 之前）加了两行：

```python
if __name__ == "__main__":
    sys.modules.setdefault("app", sys.modules["__main__"])
```

此后 `import app` 命中 `sys.modules` 缓存、返回同一个模块对象，**双实例根因消除**
（契约由 `tests/test_module_alias.py` 用子进程守护）。`h()` 内部也改成显式 `import app`——
语义一字不变（每次调用重新解析、`monkeypatch.setattr(app, ...)` 仍生效）。

**3.6.243 起写法已统一**：`routes/*`、`services/*`、`panel/*` 全部写成**函数内
`import app` + `app.xxx`**，`h().xxx` 已清零（计数命令见 CHANGELOG 3.6.243 条）。
规矩只剩两条：**不能按值捕获**、**不能模块级 import**。

`h()` 仍留在 `panel/host.py`，用途只有两个：`tests/test_module_alias.py` 用它守护
"不二次执行 + 每次按名解析"这条契约，以及不打断外部脚本/旧分支里的 `from panel.host import h`。
它已经没有业务调用点，**不要在新代码里再用**——那是一层没有价值的间接。

### 6.2 几个已踩过的坑（每个都真实炸过）

1. **局部变量不能叫 `h`**：`for h in (fd, tmp)` 会让整个函数里的 `h()` 变成未绑定局部变量 → `UnboundLocalError`。
2. **lambda 形参不是"局部名"**：`key=lambda g: g.get(...)` 的 `g` 若在改写集合里会变成 `lambda h().g:`（语法错）。
   提取器的局部名集合必须包含 `Lambda` 的形参。
3. **`global` 标量不能跟着函数走**：`global _INBOX_STATE_FIXED` 搬走后会变成新模块自己的全局。
   做法：`app._INBOX_STATE_FIXED = True`（读写都从 `app` 取），删掉 `global`。
4. **try/except 里定义的常量不算顶层 Assign**：`_WAITRESS_OK`、`_waitress_create` 会漏改，需手工补 `h().`。
5. **新模块必须自带 import**：`tempfile`/`logging`/`RotatingFileHandler` 这类"原文件已导入"的名字，
   提取器会当作已满足 → 只在调用时 `NameError`。**导入期看不出来，必须跑该域全量测试**。
6. **按名打桩会静默打空**：`monkeypatch.setattr(app, "ORIGINALS", x)` 在改名后不报错、只是不生效。
   迁移时同时 grep `app.X` 与 `setattr(app, "X"` 两种形态。

Stage B（3.6.242~3.6.243 清 `h()`）新踩的四个：

7. **每函数一行 `import app` 会顶破行数预算**：`identity.py` 398 → 419、`scan.py` 395 → 418，
   双双越过 400 行上限（F005）。**不要靠删注释/压空行糊过去**，也不必提额登记债务——
   拆出一个只被单向依赖的底座模块：`services/term_index.py`（词条键/印证索引/名单）、
   `services/work_identity.py`（文件名 → 身份字段）。判据只有一条：**新模块不能反过来
   import 原模块**，否则成环。
8. **删 `from panel.host import h` 那行会留下 3 行连续空行** → F104。改写脚本顺手把
   `\n{4,}` 压回 `\n\n\n`（函数间 2 行），别等门禁报。
9. **搬移必须逐字，不能凭印象重写**：这次凭记忆重写 `_term_whitelist` / `_term_blacklist` /
   `_term_blacklisted`，丢了 `_TERM_BLACKLIST_BUILTIN` 内置词表与 `try/except + log.exception`，
   7 条黑名单用例当场红。正确做法是按行区间脚本切（`lines[a-1:b]` 原样搬），
   搬完用 `git show HEAD:旧文件` 对照。
10. **跨模块拆分后，同模块内的互调不再经过打桩面**：`term_index._term_blacklisted` 调的是
    本模块的 `_term_blacklist`，测试 `setattr(app, "_term_blacklist", ...)` 打不到它。
    所以 `_term_whitelist/_term_blacklist` 内部一律读 `app.CFG` / `app._TERM_BLACKLIST_*`
    （打 `CFG["term_blacklist"]` 仍有效）；真需要打函数本身时，把调用处写成 `app.xxx()`。

### 6.3 标准流程

1. `tests/` 里先有覆盖（没有就先补快照：固定输入 → 断言输出结构）；
2. AST 找目标函数与装饰器 → tokenize 只重写 **NAME token**（正则会把字符串里 `"index"` 改成 `"h().index"`）；
3. 新模块结构：docstring（为什么切、依赖方向）→ imports → 函数 → `ROUTES`+`register(app)`（仅 routes）；
4. 从 app.py 删段 → 在再导出区加 `from services.X import (...)`；
5. `pytest tests/ -q` → `python scripts/quality_gate.py --prune` → 独立提交；
6. 改了 `app.py` 必须重启面板（网页顶部会提示）。

---

## 七、体检（2026-10-18，AST 实测）

| 指标 | 10-15 审计 | 重构前 | 现在 |
|---|---:|---:|---:|
| `app.py` 行数（总 / 代码） | 6233 / — | 5413 / — | **643 / 314** |
| `app.py` 顶层函数 | 264 | 202 | **13** |
| 路由定义在 `app.py` | 74 | 74 | **0**（74 全在 `routes/`） |
| 模块级可变状态容器 | 16 | 16 | **0**（1 个 `state`） |
| `global` 声明 | 9 | 9 | **3**（标量开关） |
| `services/` 模块数 | 1 | 1 | **13** |
| 测试 | 255 | 337 | **341** |
| 函数债务（超 80 行 / cc15） | — | 80 | **29** |
| 静默异常 `except: pass` | 43 | 45 | **43** |
| 最高 cc | `api_supplement_info` 90 | `scan_groups` 46 | `migrate.reorganize_dirs` 37 / `crawl_wnacg.download_one` 36（仅剩一次性 CLI 与爬虫脚本） |

---

## 八、剩余债务与阻塞理由（下一批从这里继续）

**当前账本（2026-10-19，`docs/quality-budget.json` 为准）**：
函数债务 **18** 项 / 超限文件 **6** 个（判据：物理行 >800 **或** 有效代码行 >400）/ 静默异常 **41** 处。

### 8.1 一条硬约束：**"到顶"的文件里不能原地拆函数**

`scripts/quality_gate.py` 的棘轮把每个超标文件的 cap 冻结在"当时的值"。拆一个函数必然
多出几行（函数签名 + 空行），于是**在已到顶的文件里原地拆函数 = 文件立刻超限**。
实测两次：`meta_store.search2`（cc 26）拆完 1626 → 1648；在此之后 `_scan_*` 拆分又撞过一次。

**规则**：在这些文件里降函数复杂度，必须**同时把一个簇搬出去**（照 `scan.py` 拆 `coop.py`、
`meta_store` 拆 `search/inbox_db/db_sync/bootstrap` 的做法），用搬走的行数支付拆分的开销。
否则只是把红灯从"函数"格子挪到"文件"格子。

**搬出去之后怎么保持调用面不变**：`meta_store` 用的是 **PEP 562 `__getattr__` 惰性再导出**
（见 `_LAZY_MODULES`）。这样 `meta.inbox_list()` / `from meta_store import sync_scan` /
`monkeypatch.setattr(meta_store, "DB_PATH", ...)` 全部照旧；被迁模块导入期反向引用 `meta_store`
也不会撞"半初始化模块"的 ImportError。

| 曾经的"到顶"文件 | 行数（拆分前 → 现在） | 处理方式 |
|---|---|---:|
| `static/app.js` | 3103 → **0**（13 片，最长 339） | 3.6.84 按顶层区块切 classic script |
| `index_launcher.py` | 1094 → **58**（+core/proc/ui 共 1192） | 3.6.84 先补 13 项烟测再拆包 |
| `crawlers/crawl_wnacg.py` | 965 → **309**（+5 个模块） | 3.6.84 按 base/net/match/download/nh_api 拆 |
| `meta_store.py` | 1235 → **516**（+3 条支线） | 3.6.84 拆备份/原作/画师 |
| ~~`tests/test_originals_manual.py`~~ | 902 → 445 | 3.6.83 按主题拆两文件 |
| ~~`migrate.py`~~ | **80** | 3.6.78 拆成 `migrations/` 包 |
| ~~`app.py`~~ | 643 / **259** | 3.6.79 起持续瘦身 |

### 8.2 债务现状（3.6.84 收口）

| 维度 | 数量 | 说明 |
|---|---:|---|
| 文件债（物理行 / 有效代码行） | **0** | 全项目再无文件越过各自语言上限（py/js 800·400，kt 700·500）；最长的业务文件是 `services/scan.py` 586 / 392 |
| 生产代码函数债 | **0** | 全部 ≤ 80 行、cc ≤ 15 |
| 测试函数债 | 10 | 断言密集的多段式用例（`test_meta_store` 3、`test_originals_manual` 2 等）。**刻意保留**：拆开不改变覆盖，只会把"一条完整场景"切碎；这些条目留在 `docs/quality-budget.json` 作为棘轮上限，只降不升 |
| 静默吞异常 | 41 | 冻结额度，只降不升（新文件默认 0，靠 `--prune` 重建时按实测记账） |

**为什么不再拆测试**：它们的复杂度来自"断言多"而不是"分支多"——一个用例顺序验证 5 条
因果关系，拆成 5 个函数后每个都要重建同一套前置状态，覆盖不变、可读性更差。
纪律文件允许这种保留，前提是记账并写清理由（本节即理由）。

**后续新增代码的硬约束**：任何超过 400 行有效代码的新文件，必须在同一个提交里拆开；
不允许用 `--raise` 提额（只在"搬迁中"临时用，且必须带 `--why`）。
