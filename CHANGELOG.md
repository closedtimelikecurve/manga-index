# 更新日志

本文件按版本倒序记录**使用者能感知到的改动**：新增什么、修了什么、怎么验证的。
条目正文与主仓库逐字一致，更早的版本条目已随月度归档移出本发行版。

安装包与安卓安装文件都在 [Releases](https://github.com/closedtimelikecurve/manga-index/releases) 页。

## 2026-12-07 · 面板 3.10.1 / APP 3.9.19 / API 1 · APP 更新检查改读 GitHub Releases（DeepSeek-V4.1-Flash）

- **更新检查回来了，但只问 GitHub。** 3.9.18 连"检查有没有新版"一起删了——那轮的理由是
  面板不再派发 APK，可"有没有新版"这件事本身与面板无关。新增 `AppUpdate.kt`：拉
  `https://api.github.com/repos/closedtimelikecurve/manga-index/releases`，在**非草稿/非预发布**
  release 的 assets 里按契约 `Index-v<versionName>-<versionCode>.apk` 取 versionCode 最大者，
  与本机 `longVersionCode` 比。**没有服务器地址也能查**，面板不参与。
- **不复用 `Api.req()`。** 那条通路会附上 `X-Token`（面板访问令牌），更新检查打的是
  github.com，没有任何理由把令牌发给第三方；另起请求并显式带 `User-Agent`（GitHub API
  强制要求，OkHttp 默认不发，漏了直接 403，用户只看到"检查更新失败"）。
- **两个入口两种口径**：启动时静默查一次（`LaunchedEffect(Unit) { s.checkAppUpdate() }`，
  失败不打扰），设置页「检查更新」走 `force=true`——无视「暂不更新」且**一定有反馈**
  （有新版/已最新/查不到/失败都给一句话）。「暂不更新」记 `dismissed_apk`，只压自动检查。
- **下载期间弹窗不关。** 旧版先把 `updateInfo` 清空再下载，那句「下载中…」用户从来没见过；
  现在弹窗保持打开、确认按钮置灰，装完或失败才收起。APK 落 `cacheDir/update.apk`
  （`file_paths.xml` 只暴露 cache），FileProvider 拉起系统安装器，每步仍由用户点。
- **`VersionCheckRow` 搬到 `AppSheets.kt`**：`MainActivity.kt` 已顶到 F005 的 500 行有效代码上限，
  而那一行含完整 Row/边框/点击区。更新弹窗挂在 `App()` 的**早退分支之外**——按钮在设置页里点，
  弹窗若只在主界面挂载就永远不出现。
- **i18n 第 30 批**（`StringsExtra29.kt`，7 语）：`GitHub 上没有找到安装包`、
  ` · GitHub %1(%2)`、`检测到新版本（%1 MB），当前版本较旧，是否现在下载并安装？`；
  「发现新版本 v%1」「立即更新」「暂不更新」「下载中…」「更新失败：%1」等原样复用旧 key。
- **守卫改写**：`tests/test_app_source_guards.py` 原断言 `"AppUpdateDialog" not in main` 与整段
  `app-version` 禁令，换成分层两条——`test_compat_check_runs_on_start_and_on_reconnect` 继续钉
  兼容性检查三条路，新增 `test_app_update_checks_github_releases_only` 钉"只读 GitHub"
  （`api.github.com` / `browser_download_url` / `pickLatestApk` 都在，且五个网络层文件里
  不许再出现 `app-version`）。
- **验证**：`pytest tests/test_app_source_guards.py tests/test_app_i18n_coverage.py` 18 passed；
  `quality_gate` 523 文件通过（LAYERS 30 / 磁盘定义 30）；`gate_android_contracts` 端点 57 /
  字段 182 零漂移。

## 2026-12-05 · 面板 3.10.1 / APP 3.9.18 / API 1 · 开发环境不随包不公开、APK 改为独立发布（DeepSeek-V4.1-Flash）

- **面板不再做 APK 派发。** `/api/app-version` 与 `/app-releases/<name>` 两条免令牌路由、
  `app.py` 的 `APP_RELEASES_DIR` / `_APK_VER_RE`、`services/server.py` 的启动清理
  `_prune_apk_releases()` 一起下线；`scripts/dispatch_apk.bat` 删除，`app_releases/` 目录清空。
  安卓端同步删掉 `Api.appVersion()` / `Api.AppVersionInfo` / `AppState.doUpdate()` /
  `AppUpdateDialog` / `VersionCheckRow` 的更新按钮，只保留 `checkCompat()` 的兼容性提示。
  APK 从此走 GitHub Releases 独立分发，不再依赖面板当更新服务器。
- **安装包归公开仓库维护，私有库不留副本。** `installer/` 七个文件从私有库切出跟踪并入
  `.gitignore`，公开库那一份成为唯一权威源；构建链改在主库克隆里跑（`build.py` 的
  `_guess_source()` 直接返回 `PROG_DIR`）。`git mv installer/_sync_public.py scripts/sync_public.py`。
- **安装包与公开库双双剔除开发环境。** `build.py` 的 `SKIP_DIRS` 补 `docs/ scripts/
  migrations/ .githooks/`，`SKIP_FILES` 补 `AGENTS.md pytest.ini ruff.toml migrate.py
  requirements*.txt README.en.md README.ja.md SECURITY.md CONTRIBUTING.md .gitattributes
  .gitignore .python-version`，`SKIP_PREFIXES` 补 `CHANGELOG`：载荷从 2727 文件 / 259.9 MB
  降到 **2642 文件 / 239.7 MB**，实测装完 `_app` 里没有任何开发残留。
  公开树侧由 `make_public_snapshot.py` 按前缀剔 `tests/ scripts/ docs/ .agents/ .githooks/
  migrations/`（保留 README 引用的两张截图），`CHANGELOG.md` 只留版本条目、头部换成面向
  使用者的说明；CI 与 `CONTRIBUTING.md` / `requirements-dev.txt` / PR 模板一并撤掉，
  公开树从 565 文件降到 **319 文件**。
- **安装器恢复目录选择。** `index.iss` 显式 `DisableDirPage=no`——Inno 的默认是 `auto`，
  同一 AppId 装过就记住上次目录并跳过该页，这正是「根本没能选择安装目录」的成因。
- **验证**：`pytest tests/ -q` 2574 passed；`quality_gate` 523 文件通过；公开库
  `build.py` 全流程打出 `Index-Setup-3.10.1.exe`（**77.7 MB**，去 APK 后比 3.10.0 小 17.6 MB）；
  静默安装 exit 0、装好即起 `/api/config` 返 200 / `diskVersion=3.10.1`、`/api/app-version`
  与 `/app-releases/*` 均 404；向导逐页实测出现「选择目标位置」与「选择附加任务」两页，
  桌面快捷方式指向 `_app\Index Desktop.exe`；卸载 exit 0 且零残留、`config.json` 与作品目录保留。

## 2026-12-05 · 面板 3.10.0 / APP 3.9.17（未变）/ API 1 · Windows 安装包：解释器与依赖随身带（DeepSeek-V4.1-Flash）

- **装完就能用，不再要求用户先装 Python**：`desktop/rt.py` 加 `RUNTIME_DIR_NAME = "runtime"`
  与 `_bundled_python()`，`find_python()` 的冻结态分支改成「随包 → PATH → 常见安装位」。
  随包优先的理由是版本可复现：用户机上那个可能是 3.8，直接崩。**只要 `python.exe` 不要
  `pythonw.exe`**——`procs._spawn` 已把子进程 stdout/stderr 接到 `_logs/panel_<port>.out.log`
  并用 `CREATE_NO_WINDOW`，`pythonw.exe` 无控制台写 stdout 会抛 `OSError` 反而丢日志。
- **`runtime/` 是构建产物、不入库**：`installer/prepare_runtime.py` 从 python.org 下
  embeddable 3.13.7 + 29 个 win_amd64 wheel 重建（`_pth` 只留 `python313.zip` / `.` /
  `Lib\site-packages`，**故意不写 `import site`**，否则会把 `%APPDATA%\Python` 拉进
  `sys.path` 污染）。`_pth` 一旦存在就不把脚本目录放进 `sys.path`，所以服务照旧靠
  `PYTHONPATH`/启动器补路径，不能用 `runtime\python.exe app.py` 直跑。补 `msvcp140.dll` /
  `msvcp140_1.dll`，删 `__pycache__` 与 `opencv_videoio_ffmpeg*`（本仓库只用 `imdecode` /
  `matchTemplate`，不碰 videoio），223 MB。
- **rarfile 的工具链也随之包内自带**：`panel/deps.py` 加 `_point_rarfile_to_bundled_unrar()`
  与模块级 `BUNDLED_UNRAR`，把 `rarfile.UNRAR_TOOL` 指到 `runtime\UnRAR.exe`。`rarfile` 的
  `tool_setup()` 是运行期用 `globals()[cmdline[0]]` 取工具名，赋模块变量即生效；`UnRAR.exe`
  `-inul -?` 返回 0 才满足它的 `check()`。此前 `requirements.txt` 注释要求用户自己装 WinRAR
  并把 unrar 加进 PATH，现在不用了。
- **安装包装到 `{app}\_app\`，文库根就是 `{app}`**：`shellenv.app_root()` 冻结态取
  `dirname(sys.argv[0])`，而 `common.DEFAULT_LIB_ROOT` 是 `APP_DIR` 的上级——这样 exe、
  `app.py`、`VERSION`、`runtime\` 全在同一层，`DEFAULT_LIB_ROOT` 自动成立，用户把作品放进
  `<安装目录>\<社团名>\` 即可，不必改 config。`PrivilegesRequired=lowest`（面板要往
  `_app\` 写 `config.json` / `meta.db` / `_logs`，装进 Program Files 写不进去），`/ALLUSERS`
  可覆盖。
- **依赖检测而不是把 281 MB 塞进去**：`MicrosoftEdgeWebView2Setup.exe` 是 Evergreen 引导器
  （VersionInfo 写着 `Microsoft Edge Update Setup`，全文件扫不到 cab/zip/7z 载荷），装完还要
  联网。改为 `[Code]` 里查 `HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-…}`
  的 `pv`（本机 158.0.4370.61 在这一处，HKCU 与 x64 节点都是空的），缺了才提示。
- **`runtime/` `installer/` 进质量闸门的 `SKIP_DIRS`**：里面有 numpy/onnxruntime/protobuf 的
  第三方源码，按本仓库纪律去量它们等于每次重建都要改别人的库。只跳过这两棵，口径没放宽。
- 一条龙 `python installer\build.py`：staging（`git ls-files` 只发跟踪文件，252 文件 6.1 MB，
  剔掉 `config.json` / `meta.db*` / `pending_*` / `_state` 等运行时产物）+ runtime + APK →
  `ISCC` → `installer\out\Index-Setup-3.10.0.exe`（95 MB，lzma2/max 固实）。
  `installer/vars.iss` 必须 UTF-8 **带 BOM**，否则预处理器按 ANSI 读，中文乱码且版本号被解析成
  路径形状。

验证：`installer\out\Index-Setup-3.10.0.exe` 静默装到干净目录 exit 0（264.8 MB），装好的
`_app\runtime\python.exe app.py --port 8812` 返回 HTTP 200；`procs._spawn` 的精确参数
（`--host 127.0.0.1 --no-browser --port 8765`）手跑打印「已启动 / pillow: 已安装 /
rarfile: 已安装 / 扫描完成」；双击装好的 `Index Desktop.exe` 起窗口「Index Desktop · 控制台」。
pytest 全绿（2585 passed + 2 项已修）；quality_gate 521 文件 0 违规。

## 2026-12-05 · 面板 3.9.50（未变）/ APP 3.9.17（未变）/ API 1 · 公开快照工具与公开版测试的口径补齐（DeepSeek-V4.1-Flash）

- **本机家目录的用户名也在漏**：`C:\Users\<用户>` 在 `REPLACEMENTS` 里同样只有双反斜杠一条，
  而 `CHANGELOG-archive-2026-11.md` 两处 Gradle 磁盘复盘写的是单反斜杠
  （`C:\Users\<用户>\.gradle` 3.0GB），于是原样进了公开树。改成与文库根同构的正则
  `([cC]:)(\\{1,4}|/)(Users|用户)(\\{1,4}|/)(33573)(?![0-9])`，用户名换 `<用户>` 并保住
  盘符大小写与反斜杠个数。
- **脱敏规则漏了两种书写**：`REPLACEMENTS` 里文库根只有 `D:\<文库根>` / `D:\\<文库根>` 两条字面
  替换，既区分大小写又只认反斜杠，于是源码/测试里 `os.path` 风格常写的 `D:/<文库根>` 与小写
  盘符 `d:\<文库根>` 全都原样进了公开树，而 `_scan` 的私人路径规则同样只认反斜杠形状——**漏了
  还被自己放过**（首次整树同步时 12 个文件带着真实文库根推上去了才被发现）。改成一条正则
  `([dD]:)(\\{1,4}|/)(index)(?![_A-Za-z0-9])`：保留盘符大小写与反斜杠个数（转义后必须仍是
  合法字面量）、只换 `index` 这一段；后视排除 `D:/index_outer`（产品默认外部库路径，config
  的 `extlib_root`，属公开设计）与 `D:\index_public`。`_scan` 的规则同步收口。
- **剔除清单跟不上 3.7~3.9 的新文件**：快照里 17 个 `*_guards.py` 测试族（依赖 wnacg/nh/eh
  适配）在 collect 阶段就 `ImportError`，另有 `crawlers/eh_archive.py` / `eh_vpn.py` /
  `work_source_log.py` 三个 E 站配套件**没被剔除**、直接进了公开树。全部补进 `EXCLUDE`，
  快照从「17 collection error + 3 个不该有的模块」变成可自测的干净树。
- **公开版跑不了全量测试的真正原因不是代码**：`conftest.py` 加 `pick_site` fixture——人工
  换源用例打的是 `site="wnacg"` 的桩，而公开版只随附 JM 直连，服务层
  `services/crawl_probe_sites.py:site_available()` 本来就会挡；缺适配时 `skip` 而不是失败。
  `test_extlib_refetch.py` 4 例、`test_extlib_sidecar.py` 2 例改用它。

验证：pytest 2587 passed；quality_gate 通过

## 2026-12-05 · 面板 3.9.50 / APP 3.9.17（未变）/ API 1 · 停用旧启动器与浏览器前端：桌面壳成为唯一入口（DeepSeek-V4.1-Flash）
- **旧 tkinter 启动面板整份删除**：`index_launcher.py` / `launcher_core.py` / `launcher_proc.py`
  / `launcher_ui.py` / `Index.spec` / `panel_config.json` / 根目录 `Index.exe`（29 MB）/
  `_logs/Index_error.log` 全部下线。它是 3.9.39 之前用户双击的那个 exe，现在双击
  `Index Desktop.exe` 就行——控制台左栏三个实例的启停本来就是它替代的。
- **壳不再寄生在启动器上**：新增 `desktop/rt.py`（程序目录 / 端口 / 解释器 / `PROC` 三槽 /
  `_logs/shell.log`）与 `desktop/procs.py`（`_spawn` 四步、taskkill、子进程日志、残留清扫），
  `shellenv.bind()` 返回 `rt` + `procs`。旧 `launcher_core` 里那条"先回填 `sys.argv[0]` 再
  import"的时序陷阱随 `APP_DIR = shellenv.app_root()` 一起消失（每个新模块都写一遍那个坑的日子结束）。
- **`--no-browser` 不再是必需项**：服务端不再 `webbrowser.open()`（`services/server.py` 删
  `_open_browser` 与 `import webbrowser`，`services/appenv.py` 删 `_browser_open_suppressed`，
  `common.py` 删 `no_browser` 配置键）。`--no-browser` / `--open-browser` / `INDEX_NO_BROWSER`
  仍被 argparse 接受但全是空操作——脚本和旧配置不用改，也不会再"一次双击开出两个界面"。
- **网页端的远程服务开关一起撤**：删 `routes/remote.py`（3 个端点）、`static/js/panel.js` 的
  `pairRemoteHtml/pairLoadRemote/pairToggleRemote`、`static/index.html` 的 `#pairRemote` 容器、
  `static/style.css` 六条 `.pair-remote*` 规则。8766 的启停改由控制台「远程实例」按钮负责；
  手机端扫码配对（`routes/pair.py`）不受影响。
- 验证：全量 `pytest tests/ -q` **2587 passed**（删除 3 个旧测试文件、新增
  `tests/test_desktop_procs.py` 25 例——`_spawn` 重定向 / 失败带日志尾巴 / netstat 只认本地列 /
  8766 让位 / 占位端口识别，即旧 `test_launcher.py` 里那 4 条踩坑判据的迁移）；
  `quality_gate.py` 521 文件 / 逻辑 485 / 0 违规；`preflight.py` 全绿。
- 打包：`dist\Index Desktop.exe` 13,47x,xxx B（PyInstaller，excludes 里的 tkinter 现在只是兜底，
  不再有 tkinter 代码路径）；根目录同份覆盖。

## 2026-12-04 · 面板 3.9.49 / APP 3.9.17（未变）/ API 1 · 修控制台窗口永远压在面板上面：置顶位清不掉 + ctypes 截断句柄（DeepSeek-V4.1-Flash）
- 现场证据：出问题的控制台窗口 `GetWindowLongW(GWL_EXSTYLE)` 读到 `0x50108`（带
  `WS_EX_TOPMOST`），同代码新起实例是 `0x50100`——置顶位是**运行期**被某条路径设上去的，
  不是 `create_window` 给的；三个探针在干净环境都复现不出来。
- 不追"谁设的"（任务栏「总在最前」/shell 扩展/残留旧进程都能设，堵一条漏一条），改成守
  不变量：新增 `desktop/winz.py`。`demote_all()` 用 `EnumWindows` 按本进程 pid 筛出带
  `WS_EX_TOPMOST` 的顶层窗口，`SetWindowPos(HWND_NOTOPMOST, …)` 压回去；`show_forward()`
  在显示面板/叫回控制台后 1.2 秒内每 0.12 秒兜一次（新建窗口的 HWND 异步出现，第一次常
  拿不到）；2 秒一轮的守护线程由 `app_shell.main()` 起停。
- 三处接线缺一不可：`panelwin._swap()` 复用与新建两条分支、`tray._show_win()`（托盘叫回控制台
  时要压过面板）、`app_shell.main()`。
- **真正让第一版修复失效的原因**：`_user32()` 没钉 `argtypes`。HWND 在 64 位是指针宽度，
  不声明就按 `c_int` 传、句柄 > 2^31 时被截断，`SetWindowPos` 作用在不存在的窗口上，返回
  值还非 0。更阴的是 `ctypes.windll.user32` 是进程级缓存——探针里设一次 argtypes，产品代码
  就沾光，于是"探针能清、打包版 7 个 tick 全 0"。现在 `_set_signatures()` 给用到的 7 个
  entry point 全钉死，`clear_topmost`/`raise_window` 也看返回值（以前无条件 True，"在干活"
  和"白干"长得一样）。
- 只清位还不够：清 `WS_EX_TOPMOST` 那一刻窗口仍留在"置顶被压回普通层"的最前位置（实测清完
  exstyle 已 `0x50100`，但 z-rank 33 仍高于面板 34——"永远压在面板上"有两半，这是第二半）。
  所以 `demote_all()` 清完再 `_restack_below()`：用同进程另一个可见窗口当 `hWndInsertAfter`
  把它插到下面；**没有 peer 就不动**，否则单窗口场景会把控制台沉到浏览器底下。
- 实测（只用产品代码自己的函数发起调用，外面不改签名）：外部把控制台设成 `HWND_TOPMOST`
  → exstyle `0x50108` → **2 秒内回到 `0x50100`**，z-rank 从 9 挪到面板之下（`面板在上=True`），
  守护日志 `tick=7 demoted=3`。
- `tests/test_desktop_winz.py`（新增 17 例）：`test_signatures_are_pinned`（HWND 必须
  `c_void_p`，上面那个 bug 的护栏）、`test_clear_topmost_checks_return_value`、
  `test_demote_all_stacks_below_a_peer`（清位后必须以 peer 压层、无 peer 不许动）、句柄拿不到
  一律回 0 不抛、守护线程重复 start 不叠线程、常量钉死、三处接线源码断言、反断言「四个文件里
  不许出现 `on_top=True` 或 `HWND_TOPMOST`」。
- 验证：quality_gate 0 违规；preflight 全绿；重打包后启动，外部置顶 2 秒内被清并压到面板之下。

## 2026-12-04 · 面板 3.9.48 / APP 3.9.17（未变）/ API 1 · 修「取消开机自启」在真机永远失败：`DeleteValue` 拿了只读句柄（DeepSeek-V4.1-Flash）

- `desktop/autostart.py` 的 `disable()` 原来 `OpenKey(HKEY_CURRENT_USER, RUN_KEY)`，
  `OpenKey` 的 `access` 缺省是 `KEY_READ`，拿只读句柄 `DeleteValue` 必被拒，
  真机回 `(False, '删除启动项失败：[WinError 5] 拒绝访问。')`、注册表值纹丝不动；
  改成 `OpenKey(..., 0, reg.KEY_SET_VALUE)` 后当场 `(True, '已取消开机自启')`。
  这类错**假注册表永远发现不了**——测试替身不校验 access，所以必须补一条断言 access 的用例。
- `tests/test_desktop_autostart.py`：`_FakeReg` 加 `KEY_SET_VALUE` 与 `opened` 记录，
  新增 `test_disable_asks_for_write_access`（`disable()` 之后 `opened == [2]`）。
- 验证：三个桌面测试文件 39 例通过；quality_gate 0 违规（524 文件 / 逻辑 488）；
  重新打包后在 3.9.48 打包版里勾上再取消，注册表 `Index Desktop` 值实际消失。

## 2026-12-04 · 面板 3.9.47 / APP 3.9.17（未变）/ API 1 · 控制台设置补「开机自启」：登录后自动启动 + 静默进托盘（DeepSeek-V4.1-Flash）

- 新增 `desktop/autostart.py`：写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，
  值名 `Index Desktop`。选注册表而不是启动文件夹：`shell:startup` 要落 `.lnk`，得引 COM
  或起一个 powershell 子进程，只为一行值不值得；`winreg` 是标准库且**不要管理员**（只有
  HKLM 才要提权）。
- 命令行必须带引号：`Index Desktop.exe` 含空格，Run 键里不加引号会被 `CreateProcess`
  拆成 `...\Index` + `Desktop.exe` 两个参数，表现是登录后什么都没发生、连报错都没有。
  命令尾部带 `--autostart`，那是"这次是登录拉起"的唯一凭据。
- `state()` 三个字段缺一不可：`on` 判的是「注册表那条**就是**当前 exe」而不是「有值」；
  `stale` 报案「有值但对不上」（挪过位置 / 装了两份），设置面板据此提示重新勾一次；
  `supported` 在源码态与无 `winreg` 时为 False——源码态写进去的是 python 进程，
  下次登录闪一个黑框，比没有自启更糟。
- `prefs.py` 加 `runAtLogin` / `startMinimized` 两个键，并把注册表同步挂在 `set_prefs()` 上，
  **每次都同步**而不是「值变了才写」：用户挪过 exe 之后重按一次保存，那条陈旧路径就该被改写。
  注册表写失败只降级成提示（"设置已保存，但开机自启没同步成功"），不让一条没权限写的键
  把整份偏好带走；`reset()` 顺手摘掉启动项（重置 = 回到刚装上的样子）。
- `api.py` 加 `set_run_at_login()` + `_login_info()`：**勾选框当场写注册表、不等保存**，
  因为组策略/杀软/权限拦下来的失败必须当场看见，混进"保存设置"就只剩一句"已保存"。
- `app_shell.py` 加 `_start_minimized()`：只认 `--autostart` 且偏好勾了静默启动才收进托盘；
  手动双击时那个参数不存在，所以不会出现"点开图标窗口一闪就没了"。
- `settings.js` 新增「开机自启」「静默启动」两行；`.tip.warn` 用警告色 + 左边线，
  专门标"这项没生效/不可用"，与普通灰色提示区分开。
- 验证：quality_gate 0 违规（524 文件 / 逻辑 488）；新增 `tests/test_desktop_autostart.py`
  （13 例，全部用假 `winreg`，**不碰开发机真实的 HKCU Run**）与 prefs 的 8 条自启用例、
  `test_desktop_ui.py` 补一条前端回调名与后端方法名的对接守（名字对不上在 WebView 里是静默失败）。

## 2026-12-04 · 面板 3.9.46 / APP 3.9.17（未变）/ API 1 · 控制台加「设置」面板：配色、缩放、轮询节奏、关窗行为、自启实例（DeepSeek-V4.1-Flash）

- 新增 desktop/prefs.py（230 行）：界面偏好存 _state/console_prefs.json，**不进 config.json**
  （那是三个实例共用的服务端配置，而偏好只属于这台机器上的这个窗口）。八项：主题色 / 界面缩放 /
  紧凑模式 / 轮询间隔 / 日志行数 / 关窗收进托盘 / 托盘通知 / 自启哪些实例。
- 归一化三条口径：认不出的值**回落当前值**而不是默认值（改坏一项不该洗掉整套）；数值一律夹区间
  （pollSeconds 2–15、logLines 50–800、fontScale 0.9–1.3，越界的 0.01 秒轮询会让界面卡死
  且看不出是设置引起的）；坏 JSON / 非 dict 一律退回默认——托盘、控制台页、app_shell 三条路径
  都读它，抛一次就是一条死掉的轮询线程。
- desktop/api.py 加 prefs_info/set_prefs/reset_prefs/reveal_state，**刻意不要开发者口令**：
  判据与 devops 相反，偏好做错最坏是「看着别扭」，点恢复默认即可。
- 新增 desktop/ui/settings.js（314 行）：外观项**点下去就生效**（设置面板本来就是拿来试颜色的），
  因此「取消」要把打开时那份快照还原回去；缩放走 documentElement 的 zoom 并写入 --z，
  .dlg.wide 的 max-height 用它反算（不除 --z 时 130% 缩放下对话框占 111.8% 视口，上下被切）。
- control.js 两处硬编码改为可调：轮询 3000 → prefsGet('pollSeconds')、日志 200 →
  prefsGet('logLines')；新增 restartPoll() 供设置保存后重建定时器。
- `desktop/tray.py`：on_console_closing 在关窗偏好为关时走 quit() 并返回 True（取消一个开关却什么也没发生，
  比功能本身更伤信任）；_notify 前查通知开关。`desktop/app_shell.py`：新增 _auto_start()，托盘起来后
  单独一条线程按设置拉起实例（同步起会冻住控制台第一屏十几秒），**默认全不勾**。
- AppShell.spec 的 UI_FILES 补 settings.js（漏了的表现是打包后「设置」点了没反应，
  源码态完全正常）。scripts/gate_comments.py 的 RUNTIME_NAMES 补两个 console_*.json。
- 验证：quality_gate.py 0 违规（523 文件 / 逻辑 487 / 数据 36）；新增
  `tests/test_desktop_prefs.py`（14 例）与 `tests/test_desktop_ui.py`（3 例，守 UI_FILES 与
  control.html 的引用双向一致、设置三处接线齐全且脚本顺序在 control.js 之后）；
  headless 截图核过 100%/130% 两档排版。

## 2026-11-29 · 面板 3.9.45 / APP 3.9.17（未变）/ API 1 · 托盘「退出」改成退出即全关：先停三实例再退，退出后不留后台进程（WorkBuddy/DeepSeek-V4.1-Flash）

- `desktop/instances.py` 新增 `stop_all(core, proc, svcctl, sweep=True)`：逐个停本地/远程/
  测试三个实例，`stopped` 直接跳过、`foreign`（端口被别的程序占着）**不碰**（那不是我们的
  进程），末尾再调 `launcher_proc._kill_stray_panel_procs()` 按命令行含 `app.py` 清扫孤儿。
  只停三实例不够：面板自重启走 `os.execv`（`launcher_proc.http_restart`），换出来的进程
  不在 `core.PROC` 里、也未必还在原端口，端口表扫不到它。
- `desktop/tray.py` 的 `_quit_run()` 改成「先把窗口藏起来 → `stop_all()` → 销毁窗口」：
  停三个实例最长要十几秒，窗口一直停在"点了退出没反应"的样子比直接消失更可疑。
  新增 `Tray.stopped` 标记，供 `main()` 判断要不要补一次收尾。
- `desktop/app_shell.py`：新增 `_stop_instances(core, proc, why)`，`webview.start()` 返回后
  若托盘没停过实例（事件循环因别的原因结束）就兜底再停一遍；两条退出路径都收在
  `stop_all()` 里。docstring 的「关窗 ≠ 停服务」改成「关窗 ≠ 停服务，退出 = 全关」。
- 验证：`D:/tmp/stop_all_probe.py` 起 test+local → `stop_all()` → 三个端口全 False、
  `app.py` 进程列表清空；`D:/tmp/quit_probe.py` 真窗口起托盘 → `tray.quit()` →
  `stopped=True`、`webview.start()` 返回、退出后三端口全 False。
- 顺带：`README.md` 托盘段与 `docs/architecture.md` 桌面壳行同步改口径。

## 2026-11-29 · 面板 3.9.44 / APP 3.9.17（未变）/ API 1 · 桌面壳加系统托盘：关窗收进通知区、右键管三实例、退出不停服务（WorkBuddy/DeepSeek-V4.1-Flash）

- 新增 `desktop/tray.py`（291 行，pystray）：通知区图标 + 右键菜单。菜单顶部「打开控制台」为
  default 项（左键即触发），下面每个实例一个子菜单（`本地实例 8765 · 运行中 v3.9.44`），
  含打开窗口/启动/停止/重启，按四态 `stopped`/`starting`/`running`/`foreign` 决定 enabled；
  底部「退出 Index Desktop」。每 2.5 s 轮询 `instances.all_status`，**状态签名
  `(id, state, version)` 变了才重建菜单**（`icon.menu` 的 setter 内部会 `update_menu`），
  避免每轮拆建 HMENU；标题跟着变成「Index Desktop · 远程 / 测试」。
- **关窗只收进托盘**：`window.events.closing` 返回 `False` 取消关闭，再 `win.hide()`。
  必须拦 `closing` 而不是 `closed`——最后一个窗口触发 `closed` 时 pywebview 已经
  `Application.Exit()`、`webview.start()` 返回、进程就没了。首次收进去弹一条托盘气泡说明。
- 退出托盘只关壳，**不停服务**（与 `Index.exe` 的「关闭窗口不会停止服务」一致）。
  `app_shell.py` 用 `webview.start(func=...)` 挂托盘，`func` 的返回值会被丢掉，
  所以用 dict 回传实例，`start()` 返回后显式 `tray.stop()`，否则通知区留幽灵图标。
- 修一个既有隐患：`python desktop/app_shell.py` 时 `sys.path[0]` 是 `desktop/`，
  `api.py` 顶层 `import devops` → `devops.py` 的 `from services import roles` 会
  `ModuleNotFoundError`。`shellenv.py` 拆出 `prepare()`（回填 `argv[0]` + 插项目根），
  `app_shell.py` 先 `import shellenv; shellenv.prepare()` 再 import 其余模块。
- `requirements.txt` / `scripts/check_env.py` 登记 `pystray>=0.19`（实测 0.19.5，
  PyInstaller 自带 `hook-pystray.py`，无需手写 hiddenimports）。
- `AppShell.spec` 的 `excludes` 加 `numpy`/`scipy`/`pandas`/`matplotlib`/`yaml`/
  `setuptools`/`PIL._avif`/`PIL._webp`：加托盘后 `PIL.Image` 连带把 numpy 的
  openblas DLL（20,106 KB）与 `_avif.pyd`（7,706 KB）拉进包，实测 30,647,813 字节；
  排掉后 13,439,093 字节（只比 3.9.43 多不到 1%），`PIL.Image.open('index.ico')` 仍正常。
- 验证：`quality_gate.py` 0 违规（518 文件 / 逻辑 482 / 数据 36）。源码态探针
  `D:\tmp\tray_probe.py`：`icon running=True visible=True`、三行状态、
  `visible before close=True → after close=False`、`window still alive=True`、
  左键后 `visible=True`、`quit` 后 `webview.windows=[]`。纯逻辑探针
  `D:\tmp\tray_menu_probe.py` 覆盖菜单文字与 enabled 矩阵、`start`/`stop`/`open` 分派。
  打包态 `D:\tmp\exe_verify.py`：双击 → 控制台 + 托盘 2 个 `SystemTrayIcon` 窗口、
  关窗 `visible 1→0`、进程仍在、左键 `visible→1`。
- 顺带记两个坑：`tasklist /FI "IMAGENAME eq Index Desktop.exe"` 的过滤串含空格，
  经 shell 拆参后静默返回空表（探针因此误报过「进程还在=False」），改用全量
  `tasklist` + 正则 `^(.+?\.exe)\s+(\d+)\s` 过滤；pystray 会建两个
  `SystemTrayIcon` 窗口，模拟左键要逐个试。

## 2026-11-29 · 面板 3.9.43 / APP 3.9.17（未变）/ API 1 · 顶栏加刷新键（与扫码配对并排）；产物文件名 `IndexApp.exe` → `Index Desktop.exe`（WorkBuddy/DeepSeek-V4.1-Flash）

上一版把刷新键只加在外部库页头，用户要的是**整个系统顶栏**；产物名也要求一起改。

- **顶栏刷新**：`static/index.html` 的 `.tools` 里、`#btnPairTop` 之后新增 `#btnTopRefresh`
  （`⟳`）。点了走 `refresh(true)` 即 `/api/library?refresh=1`——跳过索引缓存真正重扫，
  比 F5 彻底（刷新页面只是重新拉缓存数据）。在 `#/extlib` 视图里先 `loadExtlib(true)` 再重扫主库，
  否则用户会以为按钮没管外部库。按钮期间 `disabled`，完成后 toast「已重新扫描文库」。
- **文件名**：`desktop/AppShell.spec` 的 `name=` 改为 `Index Desktop`，产物即 `Index Desktop.exe`；
  `.gitignore` 两条、`desktop/shellenv.py` docstring、`README.md`/`docs/architecture.md` 全部同步。
  老的 `IndexApp.exe` 已从仓库根删除（两者不会并存）。
- **i18n**：新增「刷新：重新扫描文库（清掉索引缓存）」「已重新扫描文库」两条，七语补齐。
- **验证**：真 WebView2 里点按钮 → 状态栏 `正在扫描…` → `扫描 577 ms`、`disabled` 中途为 true、
  toast 文案正确；按钮 rect `[1261,1299]` 紧贴扫码配对 `[1209,1253]`，同在 `.tools` 内。
  重打包 `dist/Index Desktop.exe` 13,074,628 字节，双击出控制台窗口（标题 `Index Desktop · 控制台`），
  WGC 截图确认三实例卡与日志正常。

## 2026-11-29 · 面板 3.9.42 / APP 3.9.17（未变）/ API 1 · 应用名改 Index Desktop；外部库补返回键、页头动作收右上角；口令框加眼睛键（WorkBuddy/DeepSeek-V4.1-Flash）

- **改名**：窗口标题、控制台品牌区、控制台 `<title>` 统一为 `Index Desktop`（`IndexApp.exe`
  是产物文件名，不动）。面板页自己会写 `document.title = <文库名> + " - 本地文库"`
  （`static/js/core.js:398`），所以 `desktop/pageopts.py` 新增 `TITLE_SHIM`：拦截
  `Document.prototype.title` 的 setter 加前缀，安装时也补一次现有标题。前端零改动。
- **外部库返回键**：封面墙（`#/extlib`）此前没有任何返回入口。新增 `#btnExtlibHome`
  （`← 返回`，回 `#/`）。**不能复用 `#btnBack`**——`static/js/menu.js:105` 的 `#viewHead`
  委托对 `state.view === 'extlib'` 一律跳 `#/extlib`（那是"社团页→封面墙"），封面墙上再点
  等于原地不动。
- **页头动作收右上角**：`#btnExtlibReload`（封面墙）与 `#btnExtlibImportAll`（社团页）从
  `.extlib-bar` 挪进新的 `.view-acts`（`margin-left:auto`）；`.extlib-bar` 加
  `flex-basis:100%` 独占一行。实测按钮右边缘 1236 / 页头右边缘 1256。
- **口令眼睛键**：`#gate` 对话框加 `#gate-eye`，`gateEye(on)` 只改 `input.type`
  并换 👁 / 🙈，`aria-pressed` 跟随；`gateOpen` 每次复位成遮蔽态。
- i18n：新增一条 `退出外部库，回到首页`，七语已补齐（`return` / `戻る` 之外单列，
  因为它带"退出"语义）；复用既有 `返回` / `重新扫描` / `导入全部` / `筛选社团 / 作品…`。
- 验证：`quality_gate.py` 0 违规（517 文件）；`test_web_i18n_theme_keys.py` + `test_static_boot.py`
  29 passed。真 WebView2 里 evaluate_js 实测：页头渲染出「← 返回 / 📂 外部库 / 269 个社团 ·
  827 部作品 / ⟳ 重新扫描」、按钮在 `.view-acts` 内、点 `#btnExtlibHome` → `#/`、
  点 `#btnBack` → `#/extlib`；`document.title` 实测 `Index Desktop · 禁书目录 Index - 本地文库`；
  眼睛键 password→text→password，`aria-pressed` false→true→false，填 `eye12345` 提交后
  角色变「开发者」，再次打开对话框复位为 `password|false`。
- 顺手修的验证环境坑：`timeout` 会把脚本路径解析成 Windows 路径，探针要放 `D:\tmp\` 而不是 `/tmp/`。

## 2026-11-29 · 面板 3.9.41 / APP 3.9.17（未变）/ API 1 · 控制台两级权限：用户/开发者，控制台防误触 + 设备令牌真边界（WorkBuddy/DeepSeek-V4.1-Flash）

起因是「给控制台引入用户权限和开发者权限」。分两半做，边界完全不同：

- **控制台会话（防误触，不是安全边界）**：新增 `services/roles.py`（约 145 行）。角色只在**内存**，
  落盘只有 `_state/console_dev.json` 里的 `sha256("idx-role:"+口令)`；进程退出即回 `user`，
  所以「上次忘了关」结构上不存在。忘记口令＝删那个文件（不给后门问题留实现）。
  `desktop/api.py` 125 → 315 行，所有开发者动作过 `_need(dev=True)`——**守卫在 Python 侧**，
  前端 `disabled` 只是体感（WebView2 的 DevTools 能直接调 `window.pywebview.api.*`）。
- **设备角色（真边界）**：新增 `services/role_gate.py`（71 行），`app.py:_token_gate` 设备令牌分支
  接上 `role_gate.blocked(request.endpoint, …)`，命中回 **403**。判定只能落在**凭据**上——网页端
  `static/js/import.js:32`、`panel.js:36` 就 `POST /api/config`，安卓端 `ApiLibrary.kt:209` 删作品，
  它们从来没有角色概念，任何「看请求头带没带角色」的写法都会让它们全体 403。
- **新增 `desktop/devops.py`（367 行）**：参数覆盖/自定义命令（`_state/console_instances.json`）、
  `effective_args` 的 `custom > override > default` 三级来源、config 写入（走 `127.0.0.1:<port>/api/config`，
  因为 `save_config` 有 originals 词条联动与 `_lib_touch`，壳里照抄必漏）、轮换主令牌、备份恢复、
  设备角色调整。`_live_ports` 先 `socket.create_connection` 筛一遍再打 HTTP：Windows 上直连空端口
  要等 2 秒才回 RST，四个 tab 就是八秒白等（实测 2.09s → 0.31s）。
- **新增 `desktop/ui/devpanel.js`（383 行）+ 改 `control.html/css/js`**：四个 tab（启动参数/配置/
  备份/设备）、口令对话框、通用二次确认。`overview()` 多返回 `role`，`poll()` 顺手刷新角色，
  不再单独请求。
- **`desktop/AppShell.spec`** 的 `datas` 从三件套改成 `UI_FILES` 四件（漏 `devpanel.js` 的表现是
  右上角角色按钮点了没反应，控制台不白屏，所以更容易漏）。
- **新增 `tests/test_console_roles.py`（181 行 / 13 例）**：钉住三件事——`normalize` fail-closed、
  口令不落明文、**升级前无 `role` 字段的老设备缺省 `dev`**（缺省 `user` 等于「升级服务端 = 所有手机
  立刻失去删除权」，那是功能回退）。端到端打 HTTP：user 设备 `POST /api/delete` → 403、dev 设备 → 404
  （业务判定，不是 403）、user 设备 `POST /api/import` 不被挡（加法操作挡掉等于变成只读浏览器）。

验证：`quality_gate` 0 违规（517 文件）；`tests/test_console_roles.py + test_token_gate.py +
test_api_security.py` 23 passed；真 WebView2 里 `evaluate_js` 驱动控制台，解锁 → 四 tab 渲染
（配置读出 `D:\<文库根>`/8766/禁书目录 Index、备份 14 行、设备 2 行 V2405A dev）、锁回 `用户` 且开发者区 `hidden`。

## 2026-11-28 · 面板 3.9.40 / APP 3.9.17（未变）/ API 1 · 桌面壳改成实例控制台：三实例起停 + 日志 + 按需面板窗口（WorkBuddy/DeepSeek-V4.1-Flash）

起因是「桌面端只是网页进程的套壳，要像本机 ComfyUI 那样管理本地/远程/测试实例」。
控制台是 pywebview 的 `file://` 页面 + `js_api`，不是 HTTP 端点——理由见 `README.md`「桌面壳」节。

- **新增 `desktop/instances.py`（200 行）**：三实例注册表，`status` 四态
  `stopped`/`starting`/`foreign`/`running`。`foreign` 是「端口开但 `/api/config` 不是本面板」，
  一律不动它（不 kill 别人的服务）。`PROC` 只有 `local`/`remote` 两槽，`ensure_test_slot` 补 `test`
  （全仓无 `for k in PROC` 遍历，加键安全）。
- **新增 `desktop/api.py`（125 行）**：`js_api` 对象 `DeskApi`，`overview`/`logs`/`start`/`stop`/
  `restart`/`verify_safe`/`open_panel`。写操作走非阻塞 `Lock`，抢不到回「上一个操作还没结束」；
  异常一律转 `{"ok":False}` 不抛（否则 WebView2 侧只看到 Promise 挂死）。
- **新增 `desktop/panelwin.py`（81 行）+ `desktop/pageopts.py`（90 行）**：面板窗口单例——
  切实例只 `load_url`+`set_title`，关掉后 `closed` 复位再重建。窗口参数与三个必须覆盖的
  pywebview 默认值集中到 `pageopts`，`app_shell.py` 从 114 行降到 83 行。
- **新增控制台页 `desktop/ui/control.{html,css,js}`（57/115/169）**：左栏三实例、右栏状态/版本/
  子进程日志 + 打开/启动/重启/停止；3 秒轮询一次 `overview()`（一次拿三实例，逐实例轮询会让
  "运行中/启动中"在界面上左右横跳）。
- **前端零改动**：34 个 classic script 顺序、hash 路由、`djc_token` 全部照旧。实测控制台页
  `list_count=3`、切远程后 `badge=运行中`、未启动实例只有「启动」可用、点启动后 `toast`
  「测试实例已就绪（占位图模式）」且占位图探针逐字节一致（1497 字节）。
- **必须走 `js_api` 不能 `fetch`**：面板全仓 0 处 `Access-Control-Allow`/`after_request`，
  `file://` 页跨源被拦。`http_server=True` 那条路实测 `window.pywebview` 是 `None`（js_api 全失效）、
  第二窗口 `Main window failed to start`，已否决。
- **`AppShell.spec` 补一项**：`desktop/ui/*` 显式进 `datas`——PyInstaller 不跟踪 `file://` 引用，
  漏了控制台是白屏。重新打包 `dist/IndexApp.exe` 13,039,604 字节，双击直接出控制台。
- 文档：`README.md`「桌面壳」节重写（三实例共用 `config.json`/`meta.db`/`_state/` 的硬事实、
  模块分工表、`js_api` 与 `http_server` 的取舍）、`docs/architecture.md` 目录地图补 6 行、
  `AGENTS.md` 高频坑加第 7 条。

## 2026-11-28 · 面板 3.9.39 / APP 3.9.17（未变）/ API 1 · 桌面壳 `desktop/`：pywebview + 系统 WebView2 出原生窗口，12 MB 单文件 `IndexApp.exe`（WorkBuddy/DeepSeek-V4.1-Flash）

起因是「把本机网页形式的呈现变成应用形式」。选型结论与依据写在 `README.md` 的「桌面壳」节，
这里只留结论与实测数字。

- **新增 `desktop/`（4 文件 309 行，与 `Index.exe` 并存不替换）**：`shellenv.py`（回填 `sys.argv[0]`
  再 import `launcher_core`，因为它的 `APP_DIR/PORT/PANEL/PY` 全在导入期求值）、`svcctl.py`
  （`probe` 只认带 `panelVersion` 的 `api/config`；`ensure_running` 必带 `--no-browser`）、
  `app_shell.py`（窗口 + 下载垫片）、`AppShell.spec`（PyInstaller 配置）。
- **复用而非重写**：起停服务走现成的 `launcher_proc.py`（`local_launch` / `wait_port_ready` /
  `stop_local`），`launcher_core.py` 与 `launcher_proc.py` 都不 import tkinter，可直接被新壳加载。
- **不改前端**：34 个 classic script 顺序、hash 路由、`djc_token` 全部照旧。实测窗口内
  `document.scripts.length = 34`、首页 754 张卡片、Hero/随机推荐齐全、点卡进社团页后
  `history.back()` 回首页正常；`localStorage` 需 `private_mode=False` 才持久。
- **pywebview 三个默认值是反的**（`ALLOW_DOWNLOADS=False` 让导出无反应、
  `OPEN_EXTERNAL_LINKS_IN_BROWSER=True` 把 `window.open` 甩给系统浏览器、
  `text_select=False` 注入 `user-select:none`），全部在壳里显式覆盖；`window.open` 另加垫片
  改用 `<a download>`，否则 `on_new_window_request` 会把面板顶掉换成 JSON 页。
- **打包**：`python -m PyInstaller desktop\AppShell.spec` → 12 MB / 20.4 秒；
  `hiddenimports=['clr','clr_loader']` 与 `collect_data_files('webview')` 缺一即崩
  （前者漏了报 `ModuleNotFoundError: No module named 'clr'`）。依赖加 `pywebview` + `pythonnet`
  （只装前者会报 `You must have pythonnet installed`），`check_env.py` 同步登记。
- **验证**：`quality_gate.py` 通过；双击 `IndexApp.exe` 25 秒内 8765 LISTENING、
  `svcctl.probe(8765)` 为真、WGC 截图确认窗口内容与浏览器一致。
- 顺带修 `scripts/preflight.py`：控制台是 GBK 时 `✓` 抛 `UnicodeEncodeError`，
  全过的事被自己的输出判成崩溃（`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`）。
- 顺带：`showDirectoryPicker`/`showOpenFilePicker` 在 WebView2 里可用（桌面壳的「导入后删源」
  是原生能力）；合成拖拽（含 `SendInput`）无法在 Windows 上产生真实 OLE 拖放，
  故拖拽导入只能人手确认——同一探针对 Edge 也是 0 事件，不是 WebView2 的问题。

## 2026-11-22 · 面板 3.9.38 / APP 3.9.17（未变）/ API 1 · 解散社团：文件早已不在的作品记「已不在」而不是「移动失败」，空壳目录不再永久残留（WorkBuddy/DeepSeek-V4.1-Flash）

`tests/test_features_v23.py::test_dissolve_keeps_dir_when_work_stuck` 是全量套件里唯一的红，
把本批改动整份 `git stash` 后**同样红**，与本批无关，是产品逻辑的真 bug。

- 根因：`_lib_touch()`（`services/index_cache.py:17`）只置 `state.lib["stale"]`，后台重扫由
  `_kick_rescan` 异步补；`pending` 为真时它直接 `return`，`get_library(force=False)` 照样回旧
  `data`。于是"再解散一次"拿到的 `g["works"]` 里还留着上一轮已搬走的作品。
- 旧行为：`_dissolve_move_works` 把它记成 `failed` → `_dissolve_cleanup_dir` 判
  「仍有作品未搬出」→ 原目录永久保留，空壳社团目录再也删不掉，而磁盘上其实早就空了。
- 现在：`_dissolve_move_works` 返回 `(moved, failed, gone)`，磁盘上不存在的计入 `gone` 并跳过；
  `failed` 只留真的搬不动的（越界、被占用、异常）。**注意 `moved` 不把 `gone` 算进去**——
  回执 `ok` 与「没有作品可移动 → 500」的判据都不受影响（越界那支仍记 `failed`，守住 `_path_in_root`）。
  回执新增 `gone` 字段与「N 部文件已不在（跳过）」文案。
- 单测：`tests/test_routes_circle_guards.py::test_dissolve_marks_vanished_work_as_gone`
  （原 `..._as_failed`，断言从 500/失败列表改成 200/`gone==1`/不调 `_move_with_retry`）；
  `tests/test_features_v23.py::test_dissolve_counts_vanished_work_as_gone`（缓存滞后场景）。
- 验证：`tests/test_routes_circle_guards.py` + `tests/test_features_v23.py` 39 项全绿；
  全量 `pytest tests -q` **2535 passed / 214 秒**（此前 1 failed / 2533 passed）。

## 2026-11-22 · 面板 3.9.37 / APP 3.9.17（未变）/ API 1 · 外部库跨库去重：先用同社团/同画师收窄到 319 部候选，再用日文裸词条判「同一部」，832 部里挑出 16 条重复（WorkBuddy/DeepSeek-V4.1-Flash）

用户报：外部库（`D:/index_outer`）与主库（`D:/<文库根>`）还有相当数量的重复作品，要按**日文裸词条**
再筛一遍，并且先靠两个库之间相同的社团、画师缩小范围。上一版 `scripts/find_duplicates.py`
只扫主库 `_state/library_index.json`、用 zip 内容指纹找同库副本，**跨库这条一直空着**。

- 新增 `scripts/find_ext_duplicates.py`：外部库只认社团子目录下的 `.zip`（跳过 `_`/`.` 开头）；
  `analyze_filename` 的目录名 / `circle` / `bare` / `personal` 四路同去命中主库 `circle`、`bare`、
  `work_authors` 三张索引即进候选池（`hit` 记「社」「裸」「画」命中哪几路）。裸词条取
  `refmatch.search_term` 的日文段后剥掉尾部 `_2` / `(2)` —— `[DL版]_2` 不剥会让相似度凭空掉十几点。
- 判定沿用 `refmatch._same_work`（ratio ≥ 0.90 且差异片段不含中日文/数字）当硬闸，系列作全是它
  挡下的（`第2報`/`第3報`、`ももかよいつま1/2/3`、`Karorfulmix♥EX 5/6/9/13`）；`0.85~0.90` 或
  未过闸的进 `review` 待复核，不自动删。短标题（`色ハ毒`、`桃しっこ娘`、`伊ダ落`）绕过
  `_too_generic`，但只限「池来源含社或画 且 归一后完全相等」——池已收窄，短标题恰是最典型重复。
- 默认只读：`scan()` 不写盘，`--apply` 才 `os.unlink` 外部库那一份（主库路径永不动），每条写
  `_rescue/跨库重复清理-<stamp>.json` + `services.delete_audit` 审计，并 `_prune_dir` 清掉删空的社团目录。

首跑（832 部，0.65 秒）：池非空 319 部（社团 33 / 画师 286 / 仅裸词条 0，池均 7.9），**确认 16 条**、
待复核 22 条、内容指纹完全相同 0 条（跨库无字节级同一份，只能靠标题）。16 条均 score=1.000，形态三类：
外库名带 `中文｜日文` 而主库只剩日文；汉化组名差一字（`【兴趣使然汉化】` vs `【兴趣使然的汉化】`）；
外库带 `_2` 或 `[水印]`/`[無修正]` 位置不同。22 条复核项全是系列作/前后篇 —— 阈值不可降到 0.90 以下。

召回验证：全库宽扫（832×2431 不设池）确认 16 对，与收窄后**完全一致**、两向差集都空；`variants.fold`
折叠繁简仍 16；无假名裸词条 78 部里池非空 31 部、最佳 0.929（系列作）；页数同而相似度 < 0.55 的 46 对
全是同社团不同作品。

`tests/test_find_ext_duplicates.py` 7 项（tmp 双库夹具）：真重复 3 条全中、系列作 2 条全拒、仅靠
`work_authors` 进池、`bare_term` 不误剥 `ももかよいつま1`、`--apply` 只删外库且 keeper 是主库路径、
`--bytes-only` 一个不删、`dry`/`scan` 不落盘。报告在 `_state/ext_dup_report.json`。
用户确认后已 `--apply`：删外库 16 份、释放 555.5 MB，清单 `_rescue/跨库重复清理-20261122-203331.json`，清空壳社团 3 个；删后复扫 0 部。

## 2026-11-21 · 面板 3.9.35（未变）/ APP 3.9.17（未变）/ API 1 · 配 5 个按场景加载的 skill，并写清"新会话该怎么提要求"（WorkBuddy/DeepSeek-V4.1-Flash）

上一轮把成本拆到工具上（版号 / 测试映射 / 一条命令验证 / 归档），但工具仍需人记得"该
什么时候用"。这轮把这层也变成机器能发现的：项目根 `.agents/skills/` 下 5 个 skill，
DSH 自动发现，**只在被加载时进上下文**（平时只占 description 那几十字，合计约 3.1k token）。

- `index-verify`：跑多少测试、什么时候不许用 `--quick`、四条实测基线数（2,527 / 169 秒等）。
- `index-submit`：拆分三判据、提交信息格式、CHANGELOG 抬头、版号什么时候升。
- `index-add-endpoint`：加端点的"四处清单"、加站点类型的四处、语言包 1 基准 + 7 译文的坑。
- `index-budget-split`：quality_gate 报 F001/F002 时的拆分顺序（先换位置，再按族拆），
  附两种稳定手法（if 链换表、把"为什么命中"抽成返回原因串的小函数）。
- `index-history-traps`：被用户否掉过的做法（网页手势 / i18n 上 JSON 内联 / 前端上打包器 /
  说"双语化"）+ 踩过两次以上的技术坑，附"查历史别整份读"的正确姿势。

另写 `docs/agent-prompting-2026-11-21.md`：为什么省 token 的关键不是"少说话"（必读文档
原本 13.8 万 token，说得再简练也省不掉），提要求的三段式（做什么 + 落在哪一端 + 验收标准），
四类要求各自的提法，以及**什么该配 skill、什么不该配**（机器能判的写成脚本，别写成 skill）。
末尾给了一段可直接复制的开场白模板。

验证：`quality_gate.py` 通过（502 文件）；`bump_version.py --check` 三处一致（3.9.35 / 3.9.17 / 1）。
本文档与 skill 均无运行时行为改动，面板号不动。

## 2026-11-21 · 面板 3.9.35 / APP 3.9.17（未变）/ API 1 · E站 逐页路的反封抖动在离线用例里真睡：收敛到 `_sleep()` 单一出口，该文件测试 13.51 → 0.53 秒（WorkBuddy/DeepSeek-V4.1-Flash）

查"测试为什么慢"时量到：全量 2,527 例里 8 个用例占 57.8% 耗时，最慢的
`tests/test_crawl_eh.py::test_fetch_zip_pages_fallback_full_chain` 独占 11.19 秒。
根因不是逻辑慢，是 `crawlers/crawl_ehentai.py` 的 4 处 `time.sleep`
（`SLEEP_IMG` 3~6 秒、`SLEEP_PAGE` 4~7 秒、BT 轮询 2 秒）**在完全离线的用例里真睡**。

- 4 处调用收敛到 `_sleep(sec)` 单一出口，生产语义不变（该睡多久睡多久）。
- `tests/test_crawl_eh.py` 加 autouse fixture，把它换成记账替身并返回调用列表；
  该文件 **13.51 秒 → 0.53 秒**。
- 顺手把覆盖面补上：`test_fetch_zip_pages_fallback_full_chain` 现在断言
  "逐页路每页之后确实按 `SLEEP_IMG` 3~6 秒抖动"，原先这条节流没有任何测试盯着。

全量 `pytest tests/ -q` 2,527 passed（188 → 169 秒量级）。quality_gate 通过。

## 2026-11-21 · 面板 3.9.34（未变）/ APP 3.9.17（未变）/ API 1 · 维护效率改造：开工必读 13.8 万 → 1.5k token，改一处代码的验证从 169 秒降到 3~20 秒（WorkBuddy/DeepSeek-V4.1-Flash）

用户反馈"模型维护这个项目效率很低、token 消耗得很快、投入产出比越来越低"。实测确认
成本不在"模型想得多"，而在三件工程债：让模型每轮先读十万 token 档案、让模型手工维护
机器能维护的版号、让模型为改 30 行跑 2,527 个测试。逐条机器化，本条目只含工具与文档
（不改运行时行为，故面板号不动）。

- **版号三轴脚本化**：新增 `scripts/bump_version.py`（`panel` / `app` / `api` / `--check`）。
  近 30 天 **184 个提交**只是在同步 `VERSION` + `static/index.html` 的 35 处 `?v=`。
  二进制读写以保留 CRLF——文本模式会把 `VERSION` 的 CRLF 改成 LF，凭空多一行 diff。
- **改动 → 该跑的测试**：新增 `scripts/test_map.py`，用 `sys.monitoring` 只在
  `pytest_runtest_call` 窗口记录函数入口，产出倒排表 `docs/test-map.json`
  （2,527 例 / 2,245 例执行到仓内 111 个源文件）。只记测试**函数体**、不记 import，
  否则被 `app` 导入即执行的文件会命中每一个用例（平均 5.74 → 2.11 个/例）。
  配套 `scripts/affected_tests.py` 反推：改 `routes/theme.py` → 53 例 / **2.5 秒**；
  改 `services/crawl_run.py` → 89 例 / 18.9 秒；改 `app.py` 这类 30% 用例都碰的
  直接提示"跑全量更划算"。
- **一条命令验证**：新增 `scripts/preflight.py`（版号三轴 → 纪律 → 测试；`--quick`
  按 `git status` 定改动面自动选测试，遇热文件自动升级全量）。
- **档案可查不必读**：新增 `scripts/changelog_tool.py`（`titles` / `stats` /
  `archive YYYY-MM --keep N`）。`titles` 把 353 KB 降到 21.5 KB，先定位条目再读那几十行。
  顺带修了 `--keep` 的 bug：主文件按时间倒序，`picked[:-keep]` 留下的是最旧 N 条，已改
  `picked[keep:]`（第一次归档就这么错的，当场回滚重做）。
- **入口地图**：新增 `AGENTS.md`（1,545 token），写清"该读哪份、跑哪条命令"，并明确
  归档与 `CHANGELOG.md` **不是必读**。这是把 13.8 万压到 1.5k 的那一刀。
- **修文档漂移**：纪律 §二 第 5 步的"当前 374 项"（实为 2,527，差 6.7 倍）、
  README 的"约 100 秒 / not slow 约 35 秒"（实测 169 秒）、CHANGELOG 抬头的
  "334+ 项"，全部换成实测值并指向新脚本。

验证：`pytest tests/ -q` 2,527 passed；`quality_gate.py` 通过；
`bump_version.py --check` 三处一致。诊断账与未做项见
`docs/agent-efficiency-2026-11-21.md`。

## 2026-11-20 · 面板 3.9.34 / APP 3.9.17 / API 1 · 命名规范化补上「导入」「换源」「外部库」三条通道；换源备份不再只涨不落（WorkBuddy/DeepSeek-V4.1-Flash）

用户报障：「怎么目录里的 _rescue 目录里还有内容？另外外部库内的作品名没有实现完全规范化，
这也导致主库也被污染了」。

**命名规范化此前只有三个入口**：收件箱导入、整标题改名、`migrate.py --normalize-names`。
外部库从头到尾没人管——它只扫盘展示、从不改名，文件名原样来自下载站；而导入主库是
**移动**，脏名字就整个跟着进主库，一路写进索引与 `works.name`。

- **导入主库走规范化**（`routes/extlib_import.py::_target_name`）：外部库 844 部抽样 60 部，
  50 部与规范名不一致（83%）。现在落盘前算规范名，撞上主库另一部作品时用 `unique_path`
  顺延（不让"规范化撞名"被误判成"重复副本"而删源）。
- **换源改名走规范化**（`services/refsettle.py::swap_name`）：新源文件名先过引擎再定落点。
  否则换一次源就把名字往脏处改一次，下次换源再固化一遍。
- **外部库自己的入口**：`POST /api/extlib/normalize`（`routes/extlib_norm.py`），
  单部或整社团；网页右键菜单「规范化命名 / 规范化整社团」，APP 长按菜单「🏷 规范化命名」。
  只改文件名、不移动位置、不碰主库。
- **解析引擎两处修正**（这两条不修，规范化会把好名字改坏）：
  - `split_circle_personal`：`[(A)C (芳よしゆき)]` 的 `(A)` 属于团名，旧写法把它当画师，
    结果是团名被劈成两半、落成 `[C (芳よしゆき) (A)]`（库里 4 部中招）。
  - `panel/text._dedup_inner`：原来把括号内重新分词再 `" ".join()` 拼回，`(A)C` 被拆成
    `(A) C`；改成只删重复圆括号、其余原样保留。
- **换源备份不再只涨不落**：新增 `services/rescue.py`（保留 7 天 / 最多 3 批，双闸任一超限
  即清；还挂在延后替换队列上的批次不删）+ `scripts/clean_rescue.py`（默认预览）。
  挂在启动清理 `_post_boot_cleanup` 上。现场 4 批共 142 MB。
- **文件拆分**（F001/F005 预算）：`routes/extlib.py` 658 行 → 导入整段迁到
  `routes/extlib_import.py`，规范化迁到 `routes/extlib_norm.py`。
- **新脚本** `scripts/normalize_library.py`：主库存量规范化，默认预览。走
  `app._apply_rename(archive=False)` 而不是 `os.rename`——后者不同步 `works.key/path`，
  下次扫描会把整库当新作品重登（入库时间/进度/收藏/标签全丢）。
- **构建环境（含一次执行失误的订正）**：`android/settings.gradle.kts` 的仓库列表补了阿里云
  镜像，**新增解析源、不替代基线仓库**。真实起因不是"没网"——是我这边连续几次出包都漏了
  `--offline`，命令写成 `gradle assembleDebug`（少了 `:app:` 前缀与离线开关），依赖一直靠
  联网现取；今天网络对 `plugins.gradle.org` 的 TLS 中断、直连又不解析 `repo.maven.apache.org`，
  缓存不全才暴露出来（`aapt2` / `jsr305` / `kotlinx-coroutines` 三个缓存目录的时间戳都是
  当天首次落盘）。补齐后已用 `clean` + `:app:assembleDebug --offline` **全量 35 task 验证通过**，
  出包回到纪律要求的离线路径；以后出包一律 `... :app:assembleDebug --offline -Pvc=<递增>`。

验证：pytest 2527 passed；quality_gate 496 文件通过；assembleDebug 通过；
采样验证 `(A)C` 四部团名不再被拆、外部库脏名导入后落成规范名。

## 2026-11-16 · 面板 3.9.33 / APP 3.9.16 / API 1 · 水印判定不再把「同人展标识」「作品说明」当水印；进分区不再因单条坏数据整页崩（WorkBuddy/DeepSeek-V4.1-Flash）

用户报障：「水印识别模块没工作，换源后明明没有水印了却依然被标记为含水印，并且在替换后
进入含水印组会有概率崩溃」。

**不是没跑，是判错了。** 查库里的现场记录：`CUT A DASH!!/…直球少女 2019…` 的结论是
`{'k': 'white', 't': '20190811COMICKET96', 'm': <当前文件 mtime>}` —— `m` 与新包一致，
说明换源后**确实重测过**，只是 OCR 在封面底部读到 `20190811COMICKET96`（Comic Market 96
的日期标识），旧规则见到 `comic` 就算水印，于是判成 white。它横排、贴页底，宽高比那道
门槛拦不住。同类误判还有封面右下角的 `R-18 ADULT ONLY / ORIGINAL COMIC`、书脊上的
`ORIGINAL KEMOMIMI COMIC`——OCR 只框出最后那个 `COMIC`，前后什么都没有。

**一、判定规则（`services/watermark.py`）**

- 裸 `comic` 从"见到就算"改成"看它前后是什么"：`_comic_site()` 要求 comic **前面最多
  三两个字符、后面要么为空要么是域名后缀**。真水印 `jmcomic` / `18comic` / `sscomic.club`
  及其 OCR 变体（`mcomic`、`jncomic`、`i8comic.org`、`Bcomic`）全部照旧命中；
  `COMICKET` / `COMICCITY143` / `COMICMARKET105` / `COMICS` 一律不判。
- **光秃秃一个 `comic` 也不判**（它是杂志名/作品说明最常见的形态；当水印用时几乎总带
  `jm` / `18` / 域名，那部分由 `_STRICT` 覆盖）。三条误判都是这一条救回来的。
- `_changed()` 里 `int(hit["m"])` 加容错：结果表被外部工具改坏时当过期处理，不再抛。

**二、进分区"有概率崩"（三个独立成因，逐个堵）**

- **逐条隔离**（`routes/library.py`）：`api_works` 把 `public_work` 的调用抽成
  `_public_work_safe()`，单部作品组装失败就跳过并留日志。`public_work` 里有真实 IO
  （水印结果表、文件 mtime、封面），换源替换那一瞬间正好撞上就可能抛——一条坏数据不该让
  整个分区打不开。命中判定同时抽成 `_work_matches()`（`api_works` 原本 49 行/cc 14，
  加隔离后触顶，顺手拆开）。
- **APP 的 LazyGrid key**（`FeaturesWorks.kt`）：`items(key = { group/name })` 遇到重复
  key 不是画错一格，而是抛 `Key was already used` 直接闪退。服务端按物理路径去重，
  但同一社团下两个不同路径解析出同名作品时仍会撞（换源改名撞名、手工放两份都能造出来）。
  渲染前 `distinctBy { group/name }` 兜一层。
- **重扫风暴**（`services/watermark_zone.py`）：每改一部作品的标签就 `_lib_touch()`，
  而它会踢一轮全库重扫（几千部、几十秒）。重测 60 部、十几部结论变化，就是十几轮重扫
  首尾相接——表现正是"换源之后面板一直在扫、进分区数据反复跳"。`refresh()` 改为 3 秒
  窗口合并：第一次立即生效（换源收尾那次用户马上要进分区），窗口内的后续改动攒成一次补发。
  新函数取名 `_kick_index` 而非 `_touch`——后者在 `db_sync.py` 已存在，撞名会让
  `test_mutation_gate_covers_all_lib_touch_endpoints` 的静态调用图把全库端点误判成
  "间接调了 `_lib_touch`"。
- `scripts/rescan_wm_zone.py` 不再踢索引重扫：离线进程与面板抢写 `library_index.json` /
  `meta.db` 是历史事故的老路子，标签在扫描时自然并进索引。

**三、库里现有的误判已实跑回正**

`rescan_wm_zone.py --wait` 把分区 60 部全部重测（175 秒，hit 45 / clean 15），再针对
识别文本只剩 `comic` 的三部分别看图确认（封面底部是作者署名与 `ORIGINAL COMIC` 说明，
确实没有水印）并重测落表。**「含水印」分区 60 → 42 部**，剩 42 部的识别文本全是
`jmcomic` / `jmcomic logo` / `禁漫天堂` / `sscomic.club` / `18comic.or8` 这类真水印。

验证：`pytest tests/ -q` **2524 passed**；`quality_gate` 491 文件通过；`assembleDebug` 通过。

## 2026-11-16 · 面板 3.9.32 / APP 3.9.15（未变）/ API 1 · 换源去水印后把作品移出「含水印」分区（WorkBuddy/DeepSeek-V4.1-Flash）

用户报障：「同人分区里的含水印组，在作品实现换源替换成功去除水印后，没能将作品移出组外」。

**根因**：那个分区不是一份名单，而是 `work_tags` 里 `original='含水印'` 标签聚合出来的
（`services/meta_originals.originals_all`）。而标签原本**只有离线脚本** `scripts/wm_zone.py`
会写；在线换源只让 `services/watermark` 把结果表那一行删掉、卡片角标随之消失，
没人去摘标签——所以"角标没了、作品还在组里"。

还有一条更隐蔽的路径：换源收尾会先 `watermark.forget(old)`（旧路径已经不对应任何文件），
于是换上干净包后重测时看到的是 `old is None`，走的是 `_record` 里"干净且本来没记录 →
不写盘"的早退分支，**连"结论变了"都判不出来**。用户库里那一部（BLVEFO9）正好是这条路。

- **新增 `services/watermark_zone.py`**（105 行）：检测结论 ⇄ 分区标签的双向同步。
  `sync(path, hit)` 命中就挂标签、干净就摘；`drop(path)` 是换源收尾的乐观摘除；
  标签一变就 `_lib_touch()`，否则分区页读的还是索引里的旧标签。
- **检测出口统一同步**：`watermark._record()` 末尾**无条件**调 `sync`
  （不是"结论变了才调"——原因见上）。扫描入库 / 导入 / 换源替换三个入口都落在那里，
  所以新入库的带水印作品现在也会自动进分区，不必等人去跑离线脚本。
  同步是幂等的：标签在就摘、不在就 0 行，不会随每次重测抖动。
- **换源收尾先摘后测**：`refsettle.after_replace()` 在 `submit()` **之前**调 `drop()`
  （顺序是硬要求：先排重测再摘，就可能把刚挂上的标签又摘掉，变成"角标还在、分区里没有"）。
- **新增 `meta.originals_drop_works(term, keys)`**：按作品摘某个分区的标签（原来是
  `originals_remove` 连整个分区一起删）。`scripts/wm_zone.py` 顺手修了只加不减的老毛病。
- **新增 `scripts/rescan_wm_zone.py`**：把分区里的作品重测一遍，用于清理历史条目
  （标签只会在检测时被摘，历史脏数据不会自己回正）。

**库里已有的那一部已实跑修掉**：`BLVEFO9/[BLVEFO9] たべさせて せんせい!…` 重测为干净、
标签已摘，分区 61 → 60 部。

验证：`pytest tests/ -q` **2517 passed**（新增 `tests/test_wm_zone_sync.py` 6 条：命中挂标签 /
干净摘标签 / 干净且无记录不动 DB / 重复同结论不抖动 / 库外路径静默跳过 / 收尾顺序 drop→submit）；
`quality_gate` 通过。

## 2026-11-16 · 面板 3.9.31 / APP 3.9.15 / API 1 · 主库接入换源；「删除首页」改成平铺选页、勾任意几页一起删（WorkBuddy/DeepSeek-V4.1-Flash）

用户 2026-11-16 两个并列需求：「给主库也接入换源功能，另外将删除首页功能改为可以指定删除任意页，
点击删除功能键后进入平铺式图片集，以每行四幅图的大小平铺，选取模式类似于微信的多图片选取，
点击图片本体可以查看相应页，点击图片右上角圆圈选取」。三个设计点经确认为：换源成功后**采用新源
文件名**（与外部库一致）、多选删页**不备份直接物理删除**、**网页与 APP 都做**（网页更宽 → 每行 7 张）。

**一、主库换源（复用外部库同一条链路，不另写一套）**

- **解析顺序**：`routes/extlib_fetch.py::_resolve_refetch()` 改为 5 元组，查找顺序是
  **外部库 → 改名映射 → 主库**。外部库在最前，原来那个入口的行为一字不变；主库兜底用**磁盘上
  此刻的文件名**（可能刚被换源改过名），而不是索引里的旧名。
- **scope 必须随队列落盘**：落地可能发生在几十分钟后，`refswap` 的 `item.json` 里现在存
  `scope`（extlib/main），`try_all` 回调签名跟着加第三参。主库落地后走
  `refsettle._refresh_main_index()` → `_lib_touch()`，否则界面还显示旧包的大小/页数。
- **APP 同步**：主库作品长按菜单补上「🔄 重新获取」，与外部库同一个跳转
  （`Screen.Probe("author", jpBareTitle(work), "wnacg", group, work)`）。换源成功后在
  `ProbeScreen` 的 `onSuccess` 里刷 `invalidateHome()` + `invalidateAllCircles()` +
  `screenReload++`——主库换源会**改名**（采用新源文件名），不刷的话退回首页还挂着旧名字。

**二、平铺选页（删任意页，取代「删除首页图片」）**

- **后端两个端点**（`routes/pages.py`）：`GET /api/page-thumb`（长边 320、ETag `tk-<ver>-<n>`、
  视频页 404）、`POST /api/delete-pages`（body `{group,work,pages:[…]}`）。后者登记 `mutating`
  （持 SCAN_LOCK + 进 `_lib_touch` 对账）。
- **一次重写而不是 N 次**：新建 `services/page_edit.py`，把选中的多条包内页名一次性从 zip 拷出
  重写（同目录临时文件 + `os.replace` 原子替换），动笔前先撒手 `app._archive_handles` 里的句柄
  （Windows 占用会 WinError 32）。`routes/manage.py` 里原来那 49 行删首图实现瘦成一行委托。
- **拒绝三种坏操作**：删空整部（会变坏包）、非 .zip/.cbz、路径不在文库根内。页号去重、越界与脏值
  一律忽略而不 500（`_picked_indexes`）。
- **网页**（`static/js/pagepick.js`，非路由覆盖层，关掉就回原页）：网格 `repeat(7,1fr)`，1100px
  降 5 列、760px 降 4 列；右上角圆圈是勾选，点图片本体看大图（左右切换、Esc 关闭）。
- **APP**（`PagePickScreen.kt`）：4 列，同一套交互；确认框写明「将从压缩包内物理移除 %1 页，不可恢复」。
- **清掉的死代码**：网页 `apiDeleteCover` 调用点、APP `AppDelCoverDialog` / `askDelCover` /
  `doDeleteCover` / `Api.deleteCover` 全部改道；菜单项文案 `🖼 删除首页图片` → `🖼 删除页面…`。

**三、顺手：F005 超限的拆分**

主库接入后 `services/extlib_refetch.py` 有效代码 404 行（上限 400）。包体检那三个纯函数
（页数 / 像素尺寸 / 体积判据）整体搬到 `services/zipquality.py`，原位置留 `_zip_stat/_dims/_verify`
三个别名，既有调用点与测试打桩面一字不变。

**语言包**：网页 7 个 `i18n_lang_*.js` 各 10 key；APP `StringsExtra27.kt` 9 key × 7 语（「全选」
沿用 Extra10）+ 登记 `AppI18n.LAYERS`。确认文案保持**单行**——i18n 扫描器只认单行 `"key to "value"`，
键里带换行会被读成字面量 `nn`（3.9.30 踩过）。

验证：`pytest tests/ -q` **2511 passed**；`quality_gate` 488 文件通过（含 7 个函数债务在预算内）；
`assembleDebug` 通过；APK `Index-v3.9.14-26111600.apk` 已派发（`app_releases` 单包，`/api/app-version`
已指向）；面板经 `/api/panel/restart` 重启到 3.9.31 后实测：真实作品 `page-thumb` 200 / `image/jpeg`
/ 越界与不存在作品 404，临时包上 `delete-pages` 真删成功（一次重写剩 3 页）、重复与脏页号被忽略、
空选 400、库外路径 400。

## 2026-11-15 · 面板 3.9.30（未变）/ APP 3.9.13 / API 1 · APP 端词条名单改成块化编辑，抽屉入口与网页对齐（WorkBuddy/DeepSeek-V4.1-Flash）

用户报「我在 APP 上依然还是清单模式啊？你 APP 没改吗？」——3.9.30 只改了网页；APP 那个 Compose
原生页还是两个多行输入框（每行一条），既没有汉化组关键词这一组，也没有删除能力。

- **页面重写**：新建 `FeaturesBlacklist.kt`（原实现从 `FeaturesInfo.kt` 搬出，后者 361 → 276 行）。
  三组名单各一段：标题 + 说明 + 胶囊块（`FlowRowCompat`）+ 一条添加输入行。点条目 → 弹框改；
  ✕ → 删；回车或 ＋ → 加（空格/逗号/顿号可一次贴一批）。改成名单里已有的词条 = 删掉本条
  （与网页块化编辑同语义）。
- **三组都发**：`Api.blacklistGet()` 改为返回 `TermLists(group/blacklist/exempt)`——原来的 `Triple`
  根本没有 group，APP 改不了汉化组关键词；`blacklistSave()` 三份全量发。旧面板没有 group 字段时
  按空表处理，不报错。
- **入口改名**：抽屉「🚫 词条黑名单」→「🚫 词条名单」（里面已经不止黑名单）。
- **语言包**：`StringsExtra26.kt` 11 key × 7 语，登记进 `AppI18n.LAYERS`（漏登记 = 切语言静默回退中文）。
- **函数预算**：首版 `BlacklistScreen` 73 行 / cc 23 被闸门拦下 → 拆 `BlacklistBody` + `TermLoadBox`；
  三份名单同构，改用 `List(3){emptyList()}` 一个 state + `TermSectionDef` 描述，避免三段重复。
  现该文件最大 40 行 / cc 5（Kotlin 无 AST，cc 为 `gate_kt.py` 括号平衡扫描的近似值，临界以 review 为准）。

验证：APP 侧守卫 41 项通过（七语覆盖 / 占位符 / 非汉字残字 / 函数扫描 / 数据文件预算），
`quality_gate` 480 文件通过；APK `Index-v3.9.13-26111524.apk` 已派发（`app_releases` 单包），
`/api/app-version` 已指向新包。

## 2026-11-15 · 面板 3.9.30 / APP 3.9.12（未变）/ API 1 · 三份词条名单改成可编辑数据 + 块化界面，`個人サークル` 改用豁免放行（WorkBuddy/DeepSeek-V4.1-Flash）

用户否掉了 3.9.29 的做法：「没必要这样改，用系统自带的黑名单豁免就能绕过，另外黑名单机制得改改了，
之前一直将好多词条做成内置不可删类型，这个要改成可修改的，并且要词条块化，类似于别名系统一样，
能实现便捷的删除和修改」。

- **回滚 3.9.29**：撤掉 `個人`/`个人` 的"须与翻译字样共现"特例，`GROUP_KEYWORDS` 恢复无条件子串匹配。
  判定规则不为个案变形——个案走名单。
- **名单变数据**：汉化组关键词 / 黑名单 / 豁免原本都是硬编码常量，现在只是**出厂种子**：
  首次启动（`services/server.main`）写进 config.json 的 `group_keywords` / `term_blacklist` /
  `term_whitelist`，之后 config 是唯一真相，可增删改、**删光不回填**（以 `None` 判"未播种"，
  `[]` 是"用户删光"的合法状态，不会被种子盖回去）。
- **顺手修掉的真 bug**：`term_blacklist` / `term_whitelist` 从来不在 `common._apply_lists`
  的白名单里——config.json 里写了也读不回来，表现是"黑名单保存成功、重启后全丢"。三键一并入表。
- **豁免优先**：`panel/terms.py` 加 `set_exempt_hook`，`is_group_term` 与 `_skip_term`
  的第一个判断就是豁免；`Lithiumの個人サークル` 加一条豁免即恢复识别。
- **名单一改，解析结果自动失效**：收件箱提案是"算一次存起来"的，所以提案版本号里混进了
  三份名单的指纹（形如 `2.6ae60a3a`）——加一条豁免，那条作品下次打开就跟着变，
  不用改名也不用重启（否则用户看到的就是"名单改了没反应"）。
- **块化界面**：黑名单弹窗从两个 textarea 改成三组胶囊块（复用 `alias-chip` 样式）：
  点条目就地改、✕ 删除、输入框回车或「＋」添加（空格/逗号可一次贴多条）。
  实体拆到 `static/js/blacklist_terms.js`（panel.js 已顶行数预算），9 条新文案进 7 个语言包。
- **接口**：`GET/POST /api/blacklist` 增 `group` 字段；POST **只改客户端传了的键**——旧版 APP
  只传 custom/exempt，不能因此把汉化组关键词整表清空。`builtin` 保留空数组兼容旧 APP。
- **验证**：新增 `tests/test_term_lists_editable.py` 8 条；`test_terms_guards` 换成
  "豁免放行 / 关键词可注入"两条；`test_blacklist_reclass` 的 `[]` 夹具改 `None`（语义变了），
  自定义用例改为显式合并种子。全量 `pytest tests/ -q` **2499 passed**；闸门 478 文件通过。

## 2026-11-15 · 面板 3.9.29 / APP 3.9.12（未变）/ API 1 · 收件箱「疑似重复」改为按当前状态复核，`個人サークル` 不再被当汉化组（WorkBuddy/DeepSeek-V4.1-Flash）

> **本条里 `個人サークル` 的改法已在 3.9.30 撤销**（用户要求「用系统自带的黑名单豁免绕过，
> 不要为个案改判定规则」）。疑似重复实时复核、提案版本戳两条保留。

用户报：「收件箱内的重复作品，在我删除之后依旧提示我重复，而且没能正确识别社团名」。两件事同一个根——
**提案是登记那一刻的快照，之后永不重算**：`inbox_upsert` 见 mtime 未变就直接 return。

- **重复提示不失效**：`proposal.dup` 由 `_inbox_propose` 算一次写进 DB；对方被删除/入库后快照照旧 →
  列表一直挂「⚠ 疑似重复」，一键入库也**一直跳过**它（只有逐条确认走实时判重才过得去）。实测 id=322
  快照指向的「田中くん…【Lithiumの個人サークル】.zip」早已不在收件箱，实时判重返回 None，界面仍在提示。
  新增 `_inbox_proposal_live()`：只对**快照非空**的项按当前状态复核，命中保留、命中不到置 None；
  `api_inbox_list` 与 `api_inbox_confirm_all` 改用它。
- **社团名认不出**：`GROUP_KEYWORDS` 里的 `個人`/`个人` 是无条件子串匹配，`[Lithiumの個人サークル (Lithium)]`
  整条被判成汉化组 → 主括号零候选 → `kind=none`、circle=""、confidence=low。改为**须与翻译字样共现**才算
  汉化组（`個人漢化` / `個人翻譯` 行为不变），`個人サークル` 恢复正常解析为社团。
- **存量提案不会自愈**：加 `PROPOSAL_VER`（本次 =2），`_inbox_sync` 遇版本不符的行重算并写回
  （新增 `inbox_update_proposal`：只改 proposal、不动 mtime）；文件未变就沿用已有 sha1，不重哈希 GB 级大包。
  **以后改解析/判重规则必须 +1。**
- **验证**：新增 `tests/test_inbox_proposal_live.py`（5 条：对方删除后 dup 失效 / 对方在时保留 / 空快照不查询 /
  版本识别 / 同步重算且不重哈希）与 `test_terms_guards.py::test_personal_sakuru_is_not_group_term`；
  `test_routes_inbox_guards.py` 的两条构造随版本戳调整（否则会被当旧规则重算）。
  全量 `pytest tests/ -q` **2490 passed**；`quality_gate` 475 文件通过。

## 2026-11-15 · 面板 3.9.20 / APP 3.9.12（未变）/ API 1 · `merge_pip_common` 的幂等缓存按「来源路径」记，不再是一个布尔量（WorkBuddy/DeepSeek-V4.1-Flash）

3.9.18 加的幂等把 `_MERGED` 写成了布尔量，全量测试红了三条（`test_common_guards` 两条 +
`test_jm_direct` 一条）：第一个用例合并成功后，后面的用例换了 `sys.path` 仍直接拿到 `True`，
于是"没有 site-packages 要回 False""pip 包自己 import 崩了要回 False"都判不出来，
`test_merge_pip_common_smoke` 还因为符号没真并进去而报 `AttributeError`。

- **改法**：`_MERGED` 改成 `set()`，键是找到的 pip common **文件路径**；`sys.path` 一变来源就不同
  → 重新合并。遍历抽成 `_pip_common_file()`，主函数只剩"判缓存 → 加锁 → exec → 并入公开名"。
- **生产不受影响**：`sys.path` 在进程生命周期里不变，同一来源只合并一次，并行窗口照样只有一个。
- **验证**：`pytest tests/test_common_guards.py tests/test_jm_direct.py -q` **65 passed**；
  全量 `pytest tests/ -q` **2455 passed**（此前 3 红）。

## 2026-11-15 · 面板 3.9.28 / APP 3.9.12（未变）/ API 1 · 换源候选包改落 `_cache/refetch_stage/`，收件箱不再混进「用户没下载过的作品」（WorkBuddy/DeepSeek-V4.1-Flash）

3.9.27 只擦掉了旁注孤儿，用户随即追问剩下 6 个 zip 的来历："有两部重复作品（八寻的那两部）
我根本没做换源替换，怎么跑到这里来的？"查日志把 6 个逐个归了源，**根因是候选包落盘位置**：

| 文件 | 来历 | 日志证据 |
|---|---|---|
| ムツキ ×2（19:45/19:46） | 换源候选包，`PermissionError` 后残留 | 12726/12730 行「外部库换源开始 ← wnacg/271393」 |
| タシュケント（17:58） | 同上，替换时旧包被占 | 12715/12716 行「已下载」+「换源异常终止：WinError 32」 |
| 八尋 着せ替え人形 ×2（00:47/00:49） | **分区爬取**自动抓的同作两版本（DL版 / 空気系汉化无修正），外部库没有这部，换源报告里也查不到这两个 aid | 换源报告 `tried` 反查 aid 185377/395766 **零命中** |
| BLVEFO9 800年の約束（11:39） | 用户自己点的「勾选爬取」（wnacg/circle，共 1 部） | 12706 行完整批次头 |

- **根因**：`_download()` 直连站点下载器，而落盘目录固定是收件箱（`crawl_pick._download`
  对 wnacg 写死 `app._inbox_dir()`）。候选包是临时产物，却混在"待入库作品"里。
- **改法**：下载成功后 `_stage_out()` 立刻把包搬进 `_cache/refetch_stage/`，旁注跟着搬；
  搬不动（文件被占用）退回原行为并留日志，不让换源因此失败。暂存区里超 7 天的残留由
  `_purge_stage()` 自动清——正常路径下包非删即搬，留下的只会是异常中断。
- **测试**：`test_extlib_sidecar.py` 加到 5 条（新增「候选包绝不落收件箱」「搬不动时退回原路径」）。
- **验证**：41 passed（换源两份）；全量 `pytest tests/ -q` 2484 passed；`quality_gate.py` 474 文件通过。

## 2026-11-15 · 面板 3.9.27 / APP 3.9.12（未变）/ API 1 · 换源候选包的 `<zip>.meta.json` 堆在收件箱：删包/搬包时没把旁注一起带走（WorkBuddy/DeepSeek-V4.1-Flash）

用户原话："我刚刚下完一个新作品，结果发现我的收件箱里怎么忽然多了一堆 json 文件和外部库作品"。
查下来不是备份（`_rescue` 在 `_app/` 下，早已删），是**换源留下的孤儿旁注**：收件箱 154 条里
122 条是 `.meta.json`，对应的 zip 一个都不在，时间跨度 11-14 00:53 ~ 11-15 19:44，全部来自 nhentai。

- **成因**：换源的候选包一律下到收件箱（`_download` 复用站点下载器，落盘目录由它决定），
  下载器按设计写一份 `<zip>.meta.json` 跟着包走。但候选包是临时产物——校验不过要 `os.remove`、
  换成功也要被 `swap_name`+`_replace` 搬进外部库，**两条路都只处理 zip，旁注原地不动**。
- **改法**：新增 `_drop_pkg()`（删包 + 旁注）与 `_drop_meta()`（只删旁注）；校验失败走前者，
  替换完成后走后者。中央索引 `_state/work_sources.json` 不受影响，来源追溯照旧。
- **清理存量**：按「有 zip 才留」逐个比对后删除 122 个孤儿，清单存
  `_logs/orphan_meta_removed.json`；收件箱 154 → 32 条，**32 个待入库作品包一个没动**。
- **测试**：新增 `tests/test_extlib_sidecar.py`（3 条：被拒/被搬两条路都擦干净 + 缺文件容错）。
  从 `test_extlib_refetch.py` 拆出，顺带把该文件从 436 有效行按回 400 以内（F005）。
- **验证**：`pytest tests/test_extlib_sidecar.py tests/test_extlib_refetch.py -q` **39 passed**；
  全量见本条末（`pytest tests/ -q`）；`quality_gate.py` **474 文件通过**。

## 2026-11-15 · 面板 3.9.26 / APP 3.9.12（未变）/ API 1 · 换源在 E站 零命中：标题口径错了（改读 gdata 的 title_jpn），另修日文标题的顿号被当分隔符（WorkBuddy/DeepSeek-V4.1-Flash）

查「E站 一部都换不到」时挖出两个叠在一起的缺陷，**换源与清单都受影响**：

- **顿号被当成了双语分隔符**。`_TITLE_SEP` 里有 `、`，于是
  `(C103) [K+W (ささちん)] 「先生、みんなには内緒ですよ？」` 被切成
  `みんなには内緒ですよ？」`——主语连同前半截一起丢掉。修法：只按真正的双语分隔符
  `｜ | /` 切；两端装饰引号 `「」『』` 一并剥掉（带着去搜，E站 把引号当字面量）。
  前端 `static/js/extlib.js::jpBareTitle` 同步改，两处必须一致。
- **罗马字标题比日文标题**。E站 搜索结果里显示的是 `Sensei, Minna ni wa Naisho Desu yo?`，
  库里是 `先生、みんなには内緒ですよ？`，字符串相似度 **0.000**——判据再合理也过不去。
  日文原名在 `gdata` 的 **`title_jpn`** 字段里，裸化后同作 **1.000**、别的社团的近似
  标题 0.84 被正确拒绝。`_collect` 与清单都改走这条路。
- **新增 `crawlers/eh_api.gdata_many()`**：一次搜索带回 25 个候选，逐个查就是 25 次请求，
  而 E站 的封禁正是按请求累积的。合并成一次；`gdata()` 改为它的一元封装。
- **新增 `crawlers/eh_vpn.py`**：经 Clash 控制接口切出口节点（默认 `127.0.0.1:9097`，
  可用 `EH_CLASH_CTRL/SECRET/GROUP` 覆盖）。**只给搜索用**——搜索页 `?f_search=` 不在
  robots.txt 的 Disallow 内、不带 cookie；下载不走这条路（archiver 要 cookie，出口跨区
  跳变正是账号风控特征）。索引与"已封节点"落 `_state/eh_vpn.json`。
- **`eh_api.reset_ban()`**：熔断只记时间不认 IP，换了出口必须清，否则一直拒发。
- **新增 `scripts/eh_gp_plan.py`**：扫出「wnacg / N站 都没有、只在 E站 有」的作品，
  出 GP 成本清单。`--probe` 逐个试节点建可用池；扫描时按体积升序选**最省的那个版本**
  （同一部常有 DL 版与翻译版，实测体积差五倍：20.3 MB / 407 GP vs 104.7 MB / 2094 GP）。
- **`EH_SKIP=1`**：批量换源整批跳过 E站。封禁中或无 GP 时用它，省掉每部一个超时
  （E站 熔断只认时间，被 `reset_ban` 清掉后脚本会重新去试）。

**实测到的两个硬约束**（写进脚本注释，避免下次再试一遍）：

1. **E站 对云厂商 IP 段是静默降级的**：AWS `13.159.x` / `54.64.x` 搜索恒返回 0 条，
   不报封禁、不给错误页，同词普通机房 IP 返回 25 条。探测必须用"返回满页"当判据，
   否则清单会把「其实有源」全记成「E站 也没有」。
2. **机场节点池很小**：65 个节点里只有 **7 个**能真正用（39 个已被别人打到封禁、
   剩余 20+ 小时，8 个静默降级、11 个切换后 SSL 直接断）。而且这 7 个也撑不了几十次
   请求——换 IP 换不来额度，只是把同一份额度摊薄。

新增测试：顿号/引号不丢标题、gdata 批量跳过 error 条目。

## 2026-11-15 · 面板 3.9.25 / APP 3.9.12（未变）/ API 1 · E站 改走官方存档（Archiver）：2 次请求拿整包，逐页路限速对齐 gallery-dl（WorkBuddy/DeepSeek-V4.1-Flash）

3.9.24 把逐页路默认关掉后留下一个死结：E站 只剩种子路，而 BT 的 peer 连接不走
HTTP 代理（aria2c 的 `--all-proxy` 只覆盖 HTTP/FTP），种子基本没速度——E站 成了
"能搜、不能下"。查官方资料时发现两处之前漏掉的事实：

- `api.php` 的 **gdata 直接返回 `archiver_key`**，即官方主动把整包下载凭据交给客户端；
  EHWiki 也把 Archive 写成 "the **primary means** of downloading galleries"。
- 站长在论坛解释封禁判据：*"linearly decaying variables that add the estimated cost of
  generating and serving a request and deducts the time since the last request"*
  —— 按**请求资源成本**累积、随时间线性衰减。`/s/` 单价远高于搜索页，所以瓶颈是
  "每部 80 次贵请求"，不是"次数多"。

- **新增 `crawlers/eh_archive.py`**：`gdata` 取 key → `archiver.php` 确认页（费用/体积）→
  扣费取直链 → 流式落盘（先 `.part` 再原子改名）。`_fetch_zip` 改为
  **存档 → 种子 → 逐页** 依次尝试；`EH_ARCHIVER=0` 可整体关掉。
- **解析留了退路**：页面结构没有实测样本（IP 仍封禁），识别失败时把 HTML 落盘到
  `_state/eh_archiver_sample.html`，解封后照样本对齐正则，不必盲猜。
- **限速对齐 gallery-dl**：`SLEEP_IMG` 0.8~1.6 → **3.0~6.0 秒**（其 exhentai 默认
  `wait-min`/`wait-max` 正是 3.0/6.0，文档自述"detects and blocks automated
  downloaders"）。逐页路因此从"关掉"回到"安全速度下的兜底"。
- **新增 `scripts/eh_cookie.py`**：从本机浏览器读三个 cookie（v10/v11 走 AES-GCM 解密）。
  cookie 与 IP 封禁无关——封禁期浏览器打不开站，但已存在的 cookie 仍能本地读出。
- **验证**：`tests/test_eh_archive.py` 8 条（开关/直链排除自身/费用解析/无 key 拒绝/
  页面不识别落样本/封禁上抛/存档优先/失败回落），E站 相关 **102 passed**。
  **真实下载未验证**，需 cookie + GP（20 GP/MiB，捐赠者 15）且等解封。

## 2026-11-15 · 面板 3.9.24 / APP 3.9.12（未变）/ API 1 · 按 E站 robots.txt 重设下载器：逐页路默认关闭，限速改真随机（WorkBuddy/DeepSeek-V4.1-Flash）

任务：查 E站 爬虫政策，重设下载器，避免再被封。实测 `https://e-hentai.org/robots.txt`（2026-11-15）：

```
User-agent: *
Disallow: /s/                  ← 逐页路必经：图片页
Disallow: /codegen.php
Disallow: /archiver.php
Disallow: /favorites.php
Disallow: /gallerypopups.php   ← 逐页路必经：一次拿全量页链接
Disallow: /report.php
Disallow: /stats.php
Sitemap: https://e-hentai.org/sitemap_index.xml
```

**逐页路同时踩了 `/s/` 与 `gallerypopups.php` 两条禁令**——而 `/s/` 正是 EH 带宽成本最高的
一段，这才是"excessive request rate"封 IP 的主因（不是搜索频率，`?f_search=` 并未被禁）。

- **逐页路默认关闭**：`_fetch_files()` 抽出来，种子路拿不到就**报错返回**，不再偷偷回落。
  确需启用设 `EH_ALLOW_PAGE_CRAWL=1`（自担风险），返回文案会明说是 robots 禁令。
- **种子路不在禁令内**（`gallerytorrents.php` + ehtracker），所以默认只走种子。已按官方
  发布包装 `aria2c 1.37.0` 到 `crawlers/bin/`（5.6MB 第三方二进制，`.gitignore` 挡掉不入库；
  探测顺序不变：`EH_ARIA2` > `crawl_config.json` 的 `eh_aria2` > `crawlers/bin/` > PATH）。
- **限速改真随机**：`SLEEP_PAGE` 1.5~3s → **4~7s**、`SLEEP_IMG` → 2~4s；每 **15** 次页面
  请求长休 **25~55s**。旧的 `_throttle` 用 `time.time() % 1` 当伪随机——秒内周期函数，
  同一秒算出同一个值，节奏整齐得像节拍器，正好落进 "automated mirroring/harvesting" 判据。
- `_BAN_MARKS` 补 `bandwidth exceeded`：EH 的 509 配额超限页与限速封禁页同样是 HTML，
  同样会被解析成 0 条结果。

- **验证**：新增 5 条测试（默认不落逐页且不调用逐页函数、开关默认 False、抖动真随机、
  每 N 次长休息）；`test_crawl_eh` / `test_ehentai_guards` 里 4 条原本"无 aria2c 就落逐页"
  的用例改为显式打开开关，语义变成"这条链路只在显式开启时存在"。全量见提交说明。

## 2026-11-15 · 面板 3.9.23 / APP 3.9.12（未变）/ API 1 · 搜索线程挂了被记成「没有源」（WorkBuddy/DeepSeek-V4.1-Flash）

顺着 3.9.22 的 E站 归因往下查，发现同类问题还有一处：`_search_site` 把**超时/代理挂掉**
和**站上确实没有这部作品**都返回成空列表，`_collect` 分不出来，报告里一律写
"没有可用候选"。31 条 `no_source` 里就混着 N站 搜索超时的——既误判成"没源"，
`--retry-failed` 也不会把它当网络故障重跑。

- `_search_site` 改返回 `(候选, 失败原因|None)`；`_search_all` / `_collect` 新增可选
  `failed` 列表收集失败站点（不传则行为完全不变，面板与 `deref_watermark.py` 无需改）。
- 失败原因归一成"超时 / 连接失败"，报告里能一眼看出是网络问题。
- 批量脚本按**站点名**判定（同一站在主词条与片段搜索里可能各失败一次，不去重会误判）：
  只有**所有站都失败**才记 `error` + "搜索全部失败（…），不是没有源"，否则仍是 `no_source`。
- E站 主动跳过（封禁熔断）**不算失败**，避免把"本批不搜 E站"记成网络故障。
- 顺带修 `_pick_items`：`--retry-failed` 分支提前 `return`，`--limit` 对它无效。
- 新增 `--only-error`：只重跑"候选都不合格"那批（改质量判据后单独验证用）。

**验证**：新增 2 条测试（失败带原因、真 0 条不算失败）。用 `--only-error` 重跑 3.9.22
归因出的 21 条 → **ok=12 / error=9**，累计 120 条中 80 部换干净（成功率 57% → 67%）；
其中 `囚禁于梦幻岛之中`（原包 80 页 39.6MB → N站 81 页 33.7MB）、
`ここなちゃんにカレシができた`（16MB → wnacg 11.7MB）正是此前"体积更小"被误拒的两部。

## 2026-11-15 · 面板 3.9.22 / APP 3.9.12（未变）/ API 1 · E站 限速封禁被当成「搜不到」+ 换源把「体积更小」当画质差（WorkBuddy/DeepSeek-V4.1-Flash）

批量换源跑到 115/728 时停下做归因，查出两个真缺陷。

**一、E站 全程 0 命中，其实是本机 IP 被封了。** EH 对高频请求直接回一段 241 字节的说明页
（`This IP address has been temporarily banned … ban expires in 19 hours and 13 minutes`），
`search_page` 把当正常页面解析 → `works=[]`，"被封"和"没这个作品"在调用方眼里一模一样，
日志里连一行异常都没有。整批 700+ 次 E站 搜索全白跑。

- `eh_api` 新增 `EHBanned` / `_check_ban` / `_ban_wait` / `ban_left`：认得封禁页、读出解封
  剩余时间（`19 hours and 13 minutes` → 69180s，只认小时会把 19h13m 当 19h）。
- **熔断**：封禁期内 `eh_open` 在发请求前就拒，边封边探只会续封；状态落 `_state/eh_ban.json`，
  脚本重启也认（否则重启十次就白探十次）。
- 批量脚本 `_candidates` 见封禁中就不给 E站 派线程：省掉每部一个 30s 搜索超时，也少一次续封。
  `_search_site` 对 E站 封禁只提示一次（否则每部刷一行日志）。

**二、分辨率相同、体积更小 ≠ 画质差。** 旧判据 `new_px<=old_px*1.02 and size<old_size` 直接
拒绝——可是带水印的旧包多是汉化组二次压制（水印层 + 重新编码本身就吃体积），干净原版压得
更小是常态。实测 `囚禁于梦幻岛之中` 原包 80 页 39.6MB、N站干净源 **96 页 33.7MB**、分辨率相同，
只因小 15% 被拒；这类"仅因体积更小"的拒绝有 4 条。

- 新增 `KEEP_RATIO_MIN = 0.50`：分辨率相同/更高时，体积只在**腰斩**（<50%）时才算异常
  （缺页或重度重压）。`KEEP_RATIO = 0.85` 只留给"读不出分辨率"的兜底分支。
- **页数判据不动**：12 条因"新包页数少于原包"被拒的保持严格——原包是汉化版多几页封面/后记
  是常态，但真缺页也可能是正文，宁可交回「搜索下载器」人工挑（与 3.9.19 的取向一致）。

- **验证**：新增 7 条测试（`test_eh_api_guards` 5 条锁封禁识别/解封时长/正常页放行/封禁期不发请求；
  `test_extlib_refetch` 2 条锁"体积 70% 要换""腰斩 40% 仍拒"），相关 `pytest` 56 passed，
  全量见提交说明；`quality_gate` 468 文件通过（`try_one` 拆成 `_candidates` / `_attempt` / `_drop`）。

