# AGENTS.md —— 模型/agent 入口地图

> **这份文件的存在理由是省 token。** 它回答"我该读哪一份、跑哪一条命令"，
> 而不是重述内容。正文超过 2,000 token 就是失败——要加细节，去改它指向的那份文档。
>
> 项目：禁书目录 Index（Flask 本地同人志文库 + Android 客户端）。
> 规模：约 300 个 `.py`（6.4 万行 / 4 万有效代码行）、34 个前端 js、118 个 Kotlin 文件、
> 181 个测试文件 / 2,527 个用例。

## 一、开工三条命令（30 秒内跑完，先看现状再动手）

```bat
python scripts\check_env.py                      :: 解释器/依赖对不对（换机必跑）
python scripts\bump_version.py --check           :: 三轴版号是否一致
python scripts\quality_gate.py --report          :: 预算/契约全量体检（3.5 秒，不判定只报告）
```

改完的验证是另一条，别混：

```bat
python scripts\preflight.py                      :: 版号+纪律+全量（一条命令，失败会给出 next:）
python scripts\preflight.py --quick              :: 只跑改动文件反推出的测试子集
python scripts\affected_tests.py --rev HEAD      :: 只想知道该跑哪些，不执行
```

## 二、先读哪份文档（按需，**不要通读**）

| 你要做的事 | 读什么 | 怎么读 |
|---|---|---|
| 不知道该改哪个文件 | `docs/architecture.md` §二 目录地图 + `docs/STATS.md` | 先只看 `grep -n "^## "`，跳到对应节 |
| 动手前的规矩（六步流程 / 上限 / 版本三轴） | `docs/engineering-discipline.md` §二 §三 | 只读 §二 和 §3.5，别一次拉全文 |
| "这个功能是不是被故意去掉过" | `.workbuddy/memory/MEMORY.md` | `grep` 关键词，197 行，**别整份读** |
| 历史上为什么这么改 | `python scripts\changelog_tool.py titles [YYYY-MM]` | 只打标题行，先定位再读那一条 |
| 上个 agent 断在哪 | `CHANGELOG.md` 最新 1 条 | `sed -n '1,40p'` 就够 |

`CHANGELOG.md` 只留最近 15 条（≈1.2 万 token），更早的按月落在
`CHANGELOG-archive-*.md`（合计 ≈33 万 token）。**归档文件不是必读**——真要查历史，
用 `titles 2026-10` 定位条目再 `read` 那几十行。

### 按场景加载的 skill（`.agents/skills/`，合计约 3.1k token，只在加载时进上下文）

| 场景 | skill |
|---|---|
| 改完要验证，不确定跑多少测试 | `index-verify` |
| 要提交了 | `index-submit` |
| 加端点 / 加爬虫站点 / 加语言 | `index-add-endpoint` |
| quality_gate 报 F001/F002 超额 | `index-budget-split` |
| 做设计决策前（有被否掉的做法清单） | `index-history-traps` |

提要求的方式与这套东西的设计理由见 `docs/agent-prompting-2026-11-21.md`。

## 三、找代码：搜，不要读

- 端点 → `routes/`（14 个域，每个文件末尾有 `ROUTES` 表）；业务 → `services/`；
  基础设施 → `panel/`；顶层 `app.py` 只剩注册与常量。
- 定位用 `grep`，一次拿到文件:行号，比逐个文件 `read` 便宜一个数量级：
  `grep -rn "def scan_groups" --include=*.py .`
- **不要为了理解而读整份大文件**。`services/index_cache.py`、`routes/library.py`
  这类 400+ 行的文件，按函数名 grep 出来读那 30 行。

## 四、硬约束速查（机器会拦，违反必红）

| 维度 | 上限 | 判定 |
|---|---:|---|
| 文件物理行 / 有效代码行 | `.py` `.js` 800 / 400；`.kt` 700 / 500 | F001 / F005 |
| 数据表（语言包 / `Strings*.kt`） | 1200（只判物理行） | F001 |
| 单函数 | 50 行 / 圈复杂度 15 | F002 / F003 |
| `except: pass` | 只降不升 | F004 |
| `android/` 总量 | 640 MB | F008 |

**版本三轴（§3.5）——别手改，用脚本：**

```bat
python scripts\bump_version.py panel 3.9.35   :: VERSION + app.py + index.html 的 35 处 ?v=
python scripts\bump_version.py app   3.9.18   :: build.gradle.kts 的 versionName
python scripts\bump_version.py api   2        :: app.py 的 SERVER_API_LEVEL
```

`versionCode` 是 `yyMMddHH` 自动时间码，**不要手写**。

## 五、提交前清单

1. `python scripts\preflight.py` 全绿（版号三轴 + quality_gate + 全量 pytest，一条命令）；
   日常只改三五个文件时可以 `preflight.py --quick` 只跑反推出的那批测试；
2. 手动复核 `python scripts\quality_gate.py` 无输出（preflight 已含，但提交前再看一眼）；
3. `bump_version.py panel X.Y.Z` 已跑（改过代码就要升面板号，别手改三处）；
4. `CHANGELOG.md` 追加**一条**（抬头 `日期 · 面板 x / APP y / API n · 标题（署名）`），
   **≤30 行，只写结论与关键数字**，长篇复盘另建 `docs/`；
5. 运行时产物（`_state/` `_logs/` `_inbox/` `config.json` `meta.db` `_cache/`）不入库；
6. 一个提交一个意图。

## 六、十一个高频坑（每条都有事故来源）

1. **`routes/*` 里模块级 `import app` 会循环导入**——只能写在函数体内，且要按名取值
   （`app.find_work(...)`），不能把函数对象存进模块名，否则 `monkeypatch` 静默失效。
2. **测试夹具不许用"当前时间"**，本项目已踩两次（`MEMORY.md` §测试夹具纪律）。
3. **`Kotlin` 局部函数不前向可见**；按"族"拆文件时必查两条（`MEMORY.md`）。
4. **`?v=` 漏一个就白屏**——`test_static_boot.py::test_index_assets_cache_busted` 会拦，
   但改的时候请直接用 `bump_version.py`。
5. **`static/index.html` 的 34 个 `<script>` 顺序有语义**（共享全局词法环境），
   不要重排、不要并行化。
6. **桌面壳（`desktop/`）的 pywebview 三个默认值是反的**：`ALLOW_DOWNLOADS=False` 会让导出无反应、
   `OPEN_EXTERNAL_LINKS_IN_BROWSER=True` 会把 `window.open` 甩给系统浏览器、`text_select=False`
   会注入 `user-select:none` 让文案选不中。
7. **控制台页只能走 `js_api`，不能 `fetch` 也不能 `http_server=True`**：面板全仓无 CORS 头，
   `file://` 页 fetch 回环端口被拦；`http_server=True` 下 `window.pywebview` 整个是 `None`。
   另：`desktop/ui/*` 必须显式进 `AppShell.spec` 的 `datas`，PyInstaller 不跟踪 `file://` 引用。
8. **两级权限的守卫必须写在 Python 侧**（`desktop/api.py` 的 `_need(dev=True)`），前端 `disabled`
   只是体感——WebView2 的 DevTools 能直接调 `window.pywebview.api.*`，靠样式藏按钮等于没锁。
   同理，HTTP 侧的角色判定**只能落在凭据上**（`services/role_gate.py` 看设备令牌的 `role`），
   网页端与安卓端从来没有角色概念（`import.js:32` 就 `POST /api/config`），任何"看请求头带没带
   角色"的写法会让它们全体 403。设备缺省角色是 `dev`，降成 `user` 才是显式动作。
9. **`desktop/devops.py` 打本机 HTTP 前先 `socket.create_connection` 筛端口**：Windows 上直连
   一个没人听的端口要等满超时（实测 2 秒才回 RST），`_live_ports` 一次探两个端口就是 4 秒，
   开发者面板四个 tab 轮一遍八秒白等。
10. **面板页的窗口标题由页面自己写，壳只能垫一层 shim**：`static/js/core.js:398` 会
    `document.title = <文库名> + " - 本地文库"`，直接改壳里的 `create_window(title=…)`
    只会被页面覆盖掉。`desktop/pageopts.py` 的 `TITLE_SHIM` 拦 `Document.prototype.title`
    的 setter 加前缀，并在安装时补一次现有标题（否则要等下一次导航才生效）。
    同理，外部库封面墙的返回键不能复用 `#btnBack`：`static/js/menu.js:105` 对
    `state.view === 'extlib'` 一律跳 `#/extlib`，在封面墙上点等于原地不动。
    另：桌面壳产物名叫 `Index Desktop.exe`（`AppShell.spec` 的 `name=`，3.9.43 起），
    含空格——批处理 / shell 里 `copy`、`start`、`taskkill /IM` 的参数都要加引号。
    改名前残留的 `IndexApp.exe` 进程会占住文件（`cp` 报 `Device or resource busy`），
    先 `tasklist | grep -i "index desktop"` 确认，再关窗或 `taskkill /F /IM`。
11. **托盘（`desktop/tray.py`）的两个必踩点**：①`pystray.Icon.run()` 要求主线程且阻塞，
    在 `webview.start(func=...)` 的回调里只能用 `run_detached()`（内部自己起线程），否则
    图标永远 `_running=False`；②「关窗收进托盘」靠 `window.events.closing` 返回 `False`
    （pywebview 的 `closing` 是同步可取消事件），而 `closed` 里拦不住——最后一个窗口关掉
    就会 `Application.Exit()`，`webview.start()` 返回、进程退出。跑起来以后托盘会建**两个**
    `SystemTrayIcon` 类窗口，用 `PostMessage(WM_NOTIFY, WM_LBUTTONUP)` 模拟左键时要逐个试。
    另：加 `PIL.Image` 会连带把 numpy 的 openblas DLL（约 20 MB）与 `PIL._avif`（7.7 MB）
    打进包（实测 13 MB → 30 MB），`AppShell.spec` 的 `excludes` 必须排掉。
    ③「退出即全关」不能只循环 `stop()` 三个实例：面板自重启走 `os.execv`，新进程不在
    `core.PROC` 里、未必还在原端口，必须靠 `instances.stop_all()` 末尾那段按命令行含
    `app.py` 的清扫（`_kill_stray_panel_procs`）才收得干净。`foreign` 端口仍不许杀。

## 七、实测/截图只准测试模式（§4.8b）

```bat
python scripts\test_panel.py start    :: 127.0.0.1:8767，占位图，逐字节自检通过才算就绪
python scripts\test_panel.py status
python scripts\test_panel.py stop
```

在跑的 8765/8766 面板按**完整模式**对待，不得截图。
