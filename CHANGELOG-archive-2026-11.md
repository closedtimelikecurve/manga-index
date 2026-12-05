# 更新日志归档 · 2026-11

> 从 CHANGELOG.md 整体切出，正文逐字未改。索引见 CHANGELOG.md 顶部表格。

## 2026-11-15 · 面板 3.9.21 / APP 3.9.12（未变）/ API 1 · 外部库「带水印作品」批量换源脚本（WorkBuddy/DeepSeek-V4.1-Flash）

任务：把外部库里仍带水印的作品批量换到干净源，目标站 wnacg / N站 / E站。

- **为什么不复用 `scripts/deref_watermark.py`**：它读 `works` 表——外部库作品不在表里；
  按 key 回写 pages/size 也没有对应行；而且只收"标题带汉化"的候选，这批以同人志为主，
  收紧后大量 0 候选。
- **判据**沿用主库那套（下载 → 验无水印 → 页数不减少 → 分辨率不降低），另外：候选按
  「汉化优先、再按相似度」排序；`--hanhua-only` 可收紧；换完**同步**摘掉水印结论；
  改名走 `refsettle.swap_name` 并记入改名映射；每部落 `_state/wm_ext_refetch.json`（断点续跑），
  `_state/wm_ext_refetch.lock` 防两份同时跑。
- **默认跳过 JM**：水印就是它加的，从那儿下回来必然还带水印；三站（wnacg / N站 / E站）照搜。
- **用法**：`--dry-run` 只验不换、`--limit N` 先跑一小批、`--retry-failed` 只重跑失败/无源的、
  `--only 社团` 限定目录、`--force` 忽略残留锁。`main()` 按职责拆成 `_pick_items` /
  `_run_items` / `_result_line`（原先 65 行 / cc 24 越预算）。
- **验证**：干跑 2 部（1 部从 N站 拿到干净源，1 部三个候选均不合格）；实跑 6 部 →
  **ok=4 / no_source=2**，逐部核验新包无水印、旧包在 `_rescue/extlib-replace-*`、改名映射已落盘。
  4 部里 1 部是系列作错换，已回滚并单独修判据（见 3.9.19）。

## 2026-11-15 · 面板 3.9.19 / APP 3.9.12（未变）/ API 1 · 换源会把系列作的另一篇当成同一部换掉（WorkBuddy/DeepSeek-V4.1-Flash）

外部库批量换源实跑 6 部就撞上：`(C102) … 閑話 -ふわふわドーム編` 被换成
`(C103) … 閑話 -ハンドメイドの章-`——同一社团同一系列的另一篇，页数还都是 19 页。

- **根因**：`MIN_SCORE = 0.55` 只看整串编辑相似度。系列作的共同前缀能占掉大半个串，
  实测 `similarity = 0.667` 一路放行；`_verify` 只管"页数不低于原包 / 分辨率不降低"，
  两条都过，于是把作品换成了别的内容——比带水印更糟。
- **改法**：`services/refmatch.py::_same_work` 做硬判定——相似度 ≥ **0.90**，且两次
  归一化标题的**差异片段不含中日文或数字**（只放行 `DL`/`Chinese` 这类纯拉丁版本标记）。
  `_collect` 改用它过滤；社团名加分退回去只作排序，不再当成"同一部"的证据。
- **数据修正先于代码**：先回滚误换的那部（删错换包 → 旧包从 `_rescue` 移回原位 →
  重建水印结论 → 清报告条目与改名映射），再动判据，顺序不能反。
- **验证**：`pytest tests/test_extlib_refetch.py -q` **30 passed**（新增
  `test_series_volume_is_not_the_same_work`）；`quality_gate` 468 文件通过。
- **代价**：标题写法差异较大但确实是同一部的，会判成 no_source（回「搜索下载器」人工挑）。
  这是刻意取舍：漏换只是白跑一趟，错换是把作品换没了。

## 2026-11-15 · 面板 3.9.18（未变）/ APP 3.9.12（未变）/ API 1 · 换源的标题匹配纯函数搬到 `services/refmatch.py`（纯搬移）（WorkBuddy/DeepSeek-V4.1-Flash）

`services/extlib_refetch.py` 在 3.9.18 加上并发热身之后顶到有效代码 412 行（上限 400），
而其中一块是纯字符串函数——没有网络、没有文件、没有状态，正是每次调阈值都要挤行数的地方。

- **搬走**：`_norm` / `_CJK` / `_KANA` / `_BRACKET` / `_TITLE_SEP` / `_bare_name` /
  `search_term` / `_fragments` / `similarity` / `_too_generic` / `_alt_terms` 与
  `MIN_SCORE` / `MIN_TITLE_LEN` / `MIN_TITLE_CJK`，逐字搬（按行区间切，未改写、未提参）。
- **命名面不变**：`extlib_refetch` 以同名再导出，`ref.search_term` / `ref.similarity` /
  `ref.MIN_SCORE` 这些调用点（含 `tests/test_extlib_refetch.py`）一处没改；
  依赖方向单向——`refmatch` 不 import `extlib_refetch`。
- **结果**：`extlib_refetch` 412 → **339** 行代码（474 物理行），`refmatch` 63 行代码；
  `pytest tests/test_extlib_refetch.py tests/test_extlib.py -q` **56 passed**；
  `quality_gate` 468 文件通过。`docs/architecture.md` 的 `services/` 表补上
  `refmatch` / `refsettle` / `refswap` / `extlib_refetch` 四行（此前一直没登记）。

## 2026-11-15 · 面板 3.9.18 / APP 3.9.12（未变）/ API 1 · 四站并行搜索时 JM 抢 `sys.modules['common']`，另三站全挂（WorkBuddy/DeepSeek-V4.1-Flash）

外部库批量换源一上来就复现：四站并行搜同一词条，只有偶尔一路回结果，另三站全搜不到。

- **根因**：`common.merge_pip_common()` 合并期间把 `sys.modules['common']` 临时指向 pip 版
  （jmcomic 自带一个同名工具包），窗口期内别的线程 `from common import crawl_log` 拿到 pip 版
  并抛 ImportError。四站并行 = 三条线程正好落在窗口里。
- **改法**：`merge_pip_common()` 加锁 + 幂等（`_MERGED`），合并成功一次后直接返回；
  `services/extlib_refetch._search_all` 在**开线程之前**先热身调用一次——单线程窗口里没有
  并发 import，之后的调用是幂等直返。
- **验证**：批量换源实跑 6 部，wnacg / N站 / E站三站都有命中（此前只剩偶尔一路）；
  `pytest tests/test_extlib_refetch.py -q` **29 passed**。

## 2026-11-15 · 面板 3.9.17（未变）/ APP 3.9.12 / API 1 · APP 封面墙「导入主库」把空作品名当社团名，请求体成了 `{"group": ""}`（DeepSeek-V4.1-Flash）

用户报障：「这次依然弹缺少 group，不过区别是后面跟了个『请传社团名』」——后半句把方向定死了：
服务端**收到了**请求，只是 group 是个空串（真·没传参不会附带这句提示）。

- 现场证据（`_logs/panel.log`，3.9.17 加的 warning，三条同一形状）：
  `Content-Type='application/json; charset=utf-8' 查询串={} 表单键=[] 体前 120 字节=b'{"group":""}'`。
  `charset=utf-8` 是 OkHttp 的 `Api.JSON_MEDIA` 签名 → 发请求的是 APP，不是网页（网页 fetch 不带 charset）。
- 根因：`ExtLibScreen.kt::ExtLibImportDialog(group, work, askAll, …, onConfirm: (String) -> Unit)`
  的确认按钮回传 `if (askAll) "" else work`——那是**作品名**，整社团导入时恒为空串。
  封面墙那处调用把回传值当社团名用：`onConfirm = { g -> … importExtLib(scope, ctx, g, "") }`，
  于是 `{"group": ""}`。真社团名其实就在手边（`askAll = m.group`），却在同一个 lambda 里被清掉了。
- 改法：`ExtLibScreen.kt:146-153` 先 `val g = askAll` 再清空，用捕获到的社团名发请求；社团页那处
  调用本来就用外层的 `name`，未动。
- 影响面：**APP 封面墙长按社团卡 →「导入主库」从 3.8.0 起就没成功过**，每次都只弹一句"缺少 group"；
  社团页内的单部/整社团导入一直是好的（用户此前报的"失败"里混着两个独立病因：面板侧是句柄锁文件
  `WinError 32`（3.9.16 已修），APP 侧是这里）。
- 验证：`gradle :app:assembleDebug --offline -Pvc=26111501` 出包，`aapt2 dump badging` 核对
  `versionName='3.9.12' versionCode='26111501'`，按纪律派发到 `app_releases/`（旧包同时删掉）。
  行为侧只能靠装包后长按社团卡复验——请求体现在会带上真社团名，面板日志里那条 warning 应当消失。
- 服务端不用动：`/api/extlib/import` 收到空 group 回 400 是正确行为，3.9.17 的文案也照旧适用。

## 2026-11-15 · 面板 3.9.17 / APP 3.9.11（未变）/ API 1 · 导入端点认三种传法，并把「没收到 group」与「名字不合法」拆开（DeepSeek-V4.1-Flash）

用户报障：「现在直接导入整个社团依然会报错缺少 group」。全仓只有 `routes/extlib.py` 的
`api_extlib_import` 会回这句话，而它同时罩住两种完全不同的病因：请求里**根本没有** group，
以及 group 被 `_safe_seg` 判为不合法（含 `/` `\` `:`）——后者被说成"没传参"，等于把线索藏起来。

- `routes/extlib.py::_import_arg(body, key)`：group/work 从 **JSON 体 → 表单 → 查询串** 三处都认
  （APP 走 JSON、`curl -d` 走表单、手工调接口常塞查询串）；group 不是字符串（如 `123`）归到
  「名字不合法」那一支，不为它单开一条文案。
- `panel/http.py::json_body()`：请求体归一。Werkzeug 的 `get_json(silent=True)` 只认
  `application/json`，手机端某个 fetch 封装或中转把类型改成 `text/plain` 就返回 None，端点便当成
  "调用方没传参"——**这是用户那次 400 的最可能成因**：请求里明明带着社团名。现在声明不对也按
  JSON 解，`test_import_reads_json_body_with_wrong_content_type` 盯着这条路。
- 没收到 group 时 `log.warning` 打出 method / path / Content-Type / 查询串 / 表单键 / 体前 120 字节，
  下次复现能从 `_logs/panel.log` 直接认出是谁发的请求（此前该端点零日志，只有一句"缺少 group"）。
- 验证：`PYTHONDONTWRITEBYTECODE=1 pytest tests/test_extlib.py -q` **26 项全通过**；新增
  `test_import_accepts_form_and_query`、`test_import_without_group_says_what_is_missing`；
  全量 `pytest -q` 2450 passed（余下 2 红均与本次改动无关：`test_mutate_tool` 那条是我自己设了
  `PYTHONDONTWRITEBYTECODE=1` 导致没有 pyc，去掉即过；`test_every_budget_debt_has_a_target`
  是下面那条债务缺 target，补上即过）。另有 `.tmp_probe/verify_args.py` 进程内覆盖六种情形。
- 附带 1：`test_import_whole_group_skips_existing` 里 `_lib_touch` 的替身引用了未定义的 `touched`，
  异常被 `_after_import` 的兜底吞掉才没红，改成 `lambda *a, **k: None`。
- 附带 2：`routes/extlib.py` 有效代码 408 行、超 400 上限 8 行，按纪律 §3.2 在
  `docs/quality-budget.json` 登记 `cap_code: 408` + `why`，并写 `target: 400`——拆分目标是把
  导入那一段搬到 `services/extlib_import.py`（届时额度收回）。

## 2026-11-14 · 面板 3.9.16 / APP 3.9.11（未变）/ API 1 · 外部库「导入全部」整社团失败：压缩包句柄没撒手（WorkBuddy/DeepSeek-V4.1-Flash）

用户报障：「解决从外部库直接导入一整个社团作品时失败的问题」。复现路径很固定——先进社团
看一眼封面墙（每部封面都要解压取首图），再点「导入全部」：`done=0`，被看过封面的那几部
全部报 `移动失败：[WinError 32] 另一个程序正在使用此文件，进程无法访问。`

- **根因**：`panel/archive.py::_archive_handle` 把打开过的 ZipFile 缓存在
  `_archive_handles`（上限 8 个，不主动关闭）。Windows 上打开的 zipfile 句柄不带
  FILE_SHARE_DELETE，`routes/extlib.py::_import_one` 里那行裸 `shutil.move` 直接撞
  WinError 32。库里其它所有移动（`services/manage.py` 的 `_delete`、
  `services/inbox.py`、`services/refswap.py` 的换包）都是「先
  `app._archive_quiesce([...])` 撒手 + `app._move_with_retry(...)` 带重试」，
  只有外部库导入这条路漏了——于是"浏览过几张封面，就有几部导不进去"，
  而 `ok: not failed` 让整次操作显示为失败。
- **改法**：新增 `routes/extlib.py::_move_into_lib(src, dst)`——先
  `app._archive_quiesce([src])` 撒手句柄，再 `app._move_with_retry(src, dst)`，
  成功时 `_forget_pages(src)` 清掉源路径的页名缓存；`_import_one` 改调它（原因照旧
  回给用户）。`routes/extlib.py` 里的 `shutil` 随之无人使用，一并删掉。
- **验证**：新增 `tests/test_extlib.py::test_import_whole_group_after_browsing_covers`
  （先请求 `/api/extlib/cover` 让句柄进缓存，再整社团导入，断言 `failed == []`、
  `done == 1`、`_archive_quiesce` / `_move_with_retry` 都真的被走到）。同一个夹具下
  另跑了一份等价脚本作对照：被缓存句柄的 zip 走裸 `shutil.move` 仍报
  `[WinError 32]`，走修复后的路径移动成功、主库文件就位、外部库那份消失。
  本机沙箱里 pytest 的 `tmp_path` 建不出来（`PermissionError: [WinError 5]`），
  全量未能在本会话跑完，需在有正常临时目录的机器上补一次 `pytest tests/test_extlib.py`。

## 2026-11-14 · 面板 3.9.15 / APP 3.9.11（未变）/ API 1 · 换源监控面板初始化不了（WorkBuddy/HY4）

用户报障：「替换下载的监控面板无法实现初始化了」。3.9.13 之后两个回归叠在一起，
实测那部刚改名的作品用**旧名**调 term 是 404、用新名才 200。

- **看板唯一的数据来源被守卫跳过**：3.9.13 起替换成功不再自动跳走，同一目标重进会
  复用 `probe.replace`（`loaded=true`），而 `probeRefetchResume`（看板数据来源）只挂在
  `probeRefetchInit` 里，后者直接 return → 看板永远空白。resume 挪到 `renderProbe`，
  每次进页面都调，不受 loaded 影响。
- **改名后旧名字失效**：换源把作品名一起换掉，但任务快照 `work`、APP 回跳参数仍是
  发起时的旧名。新增 `workNow` 下发"磁盘上此刻的名字"；`term` / `pick` 按
  「旧名 → 现名」映射兜底；网页 resume 对 `work` / `workNow` / `nameNew` 三个名字都认。
  映射落在 `_state/refetch_names.json`——**发布新版必然重启，而 `_JOB` 只在内存里**，
  不落盘的话旧链接在重启后会重新变回 404。`pick` 的任务名仍用前端发起时的名字，
  否则刷新时 `probeRefetchResume` 又对不上。
- 历史任务的 `ok=true` 不再在 resume 里锁死 `r.done`——用户重新点「重新获取」就是想
  再换一次；只有本页自己跑完的任务由 `exrfDone` 停手。

APP 未改：服务端兜底让旧 `rw` 也能取到规格，从下载图标进的监控页同步恢复。
线上那部 22:33 已改名的作品趁旧进程还在补写了映射，重启后旧链接仍然有效。

验证：pytest 全量 **2449 passed**（新增 7 项：status 带 workNow / 旧名兜底 / 越权仍拒绝 /
改名映射跨重启 / 空映射不放行 / 看板每次初始化 / resume 不锁 done）；
`quality_gate` 466 文件通过。

## 2026-11-14 · 面板 3.9.14 / APP 3.9.11（未变）/ API 1 · 收尾：全量测试偶发的原生崩溃（WorkBuddy/HY4）

`pytest tests/ -q` 偶发 `Windows fatal exception: access violation`，重跑又是全绿；
两次崩溃栈顶都是 `services/term_index.py:97`（`_terms_from_db` 的 SELECT）。

- 根因：`meta._connect()` 是**全局单例**连接（`check_same_thread=False`），`close()` 直接
  把它关掉；词条索引跑在后台重扫线程里，三条 SELECT 却在 `meta._LOCK` 之外执行。
  测试/恢复快照那边的 `close()` 恰好撞上查询 → SQLite C 层 use-after-close。
  生产上「恢复快照、切库」撞上后台扫描是同一条路径。
- 修法：整段查询（含 `_pick_main_circles` 迭代 cursor）纳入 `meta._LOCK`，与 `close()`
  互斥；`_LOCK` 是 RLock 可重入，不与后续 `sync_scan` 死锁，查询语义零变化。
- 顺带修一条陈旧守卫：`test_static_boot` 的 `if (running)` 锚点原本指向 `ProbeScreen.kt`
  的搜索按钮，3.9.11 搜索栏整块搬到 `ProbeSearchBar.kt` 后它就恒假了。改成跨文件查
  「运行态按钮显示获取中且不可点」+「结果列表运行中照常渲染」的真实语义，APP 源码不动。
- 验证：新增 `tests/test_term_index_concurrency.py`——用假连接把查询卡住，断言 `close()`
  会等它结束；全量测试连跑两轮均无 `Windows fatal`（此前两轮各崩一次），最终
  **2442 passed**；`quality_gate` 465 文件通过。

收尾核查：面板已重启到 3.9.14（`needsRestart=false`）；APP 3.9.11 的 APK 与
`/api/app-version` 下发一致；`scripts/disable_windows_update.ps1` 是用户自己的未跟踪文件，
本次没有改动它。

## 2026-11-14 · 面板 3.9.13（未变）/ APP 3.9.11 / API 1 · 下载图标的监控页去掉搜索栏（WorkBuddy/DeepSeek-V4.1-Flash）

用户补充：「接口内部不应该有搜索栏」——从下载图标进来是**看进度**，不是来搜索的。

- 新增 `Screen.Probe.monitorOnly`，图标跳转一律带 `monitorOnly = true`。
- `ProbeScreen` 把"看板"与"搜索栏"拆成两件事：换源横幅（含看板）移到搜索栏外面，
  监控模式下照常显示；站点 chips / 词条框 / 底栏动作整体收掉，空态引导也不再出现。
  否则点进去先看到一个搜索框，用户会以为"还要再搜一次"。
- 搜索栏整块搬到 `ProbeSearchBar.kt`（`ProbeScreen.kt` 因此回到 476 行，F005 上限 500）。

（承接上一条 3.9.10：图标进行中常驻、换源跳转带回跳参数。）

## 2026-11-14 · 面板 3.9.13（未变）/ APP 3.9.10 / API 1 · 下载图标：进行中常驻；换源点进去要有看板（WorkBuddy/DeepSeek-V4.1-Flash）

用户两条反馈：图标点进去根本没有监控面板；任务明明还在下载，点一下退出后图标就消失了。

**① 进行中常驻**
`visible = (running || finished) && !seen` 把"在跑"和"跑完待看"混成一条：`markSeen()`
一置 `seen`，正在下载的图标也一起收起来，而 `apply()` 只在新任务开始时复位——整轮下载
都没有入口。现在 `visible = running || (finished && !seen)`，`markSeen()` 在 running 时
直接返回；"点开即收起"只属于完成态。

**② 换源图标落到一张空白搜索页**
`openDownloadTarget` 原来把 PROBE 与 REFETCH 并成一支、都用 `probeRoute`，而
`probeRoute` 只在**搜索任务**运行时更新。换源任务点图标 → 回跳参数为 null 或上一次
搜索的 → 落在 `rg` 为空的搜索页：`ProbeReplaceBanner` 不渲染，看板自然"根本没有"。
- `ApiExtLib.Refetch` 补 `group/work/term`（服务端本来就下发）；`downloadHubTick` 用它
  构造 `Screen.Probe("author", term, "wnacg", group, work)` 存进新的 `refetchRoute`，
  REFETCH 单独一支。
- 新增 `probeReplaceResume`：进换源页时拉一次快照，确认是这一部（`st.group == s.rg`）
  就接上看板；还在跑就继续 1.2s 轮询，已跑完则按钮停手。
- 顺带：从图标跳进任何任务页都算"我要看它"（`jumpPending`），已结束的任务也摆出来，
  不再因为"本次进页面没见它跑过"（`sawRunning`）被藏掉。

验证：`:app:compileDebugKotlin` 通过；pytest 新增 4 项源码守卫（进行中可见 / 换源回跳
带 rg·rw / 快照带 group·work·term / 换源页能接上任务）；APK 3.9.10（26111424）已派发。

## 2026-11-14 · 面板 3.9.13 / APP 3.9.9 / API 1 · 换源不再替用户退出界面；换包时名字一起换（WorkBuddy/DeepSeek-V4.1-Flash）

两条用户反馈：替换成功后界面被强制退出；新源与旧源常有小差异（汉化组 / 修正与无修正），
作品名要跟着一起换。

**① 不再自动跳走**
- 网页 `exrfDone` 原来 1.2s 后 `location.hash = '#/extlib/<社团>'`，APP `onSuccess` 直接
  `onBack()`——两头都替用户做了决定，结果（尤其"改成了什么名字"）没看清就被踢走。
- 现在：完成只 toast + 看板留在原地，横幅里挂「返回外部库」由用户自己点（七语齐备）。
  刷新后 `probeRefetchResume` 也会把已完成的结果与按钮补出来。

**② 换源即改名**
- 新名字取**新源自己的文件名**（wnacg 的 `FILE_NAME`、JM/EH/NH 的 compose 名）：汉化组、
  修正状态、DL版、页数版本这些差异本来就写在文件名里，沿用旧名等于让作品名撒谎。
- 落点由 `services/refsettle.swap_name` 决定：同名（含只差大小写）就地覆盖；撞上同目录
  另一部 → `(2)` 顺延；站点只给 `aid123`/`42` 这类占位名 → **不改名**（只换包）；扩展名
  一律沿用旧包（外部库扫描只认 `.zip`，换成 `.cbz` 会让这部凭空消失）。
- 改名连带迁移：`refswap` 支持 `dest`（延后落地也记着落点，回调给 `(旧, 新)`）；水印表里
  旧路径的记录删掉、按新路径重测；新增 `db_sync.rename_work_path` 把 works 行与派生表
  （阅读进度/收藏/标签/arrivals）迁到新 key——外部库作品不在表里，这段现在是空操作，
  留着是为了主库作品将来也能走换源。
- 名字可能已经变了，所以完成后再点「下载并替换」会停手（旧名 404）：网页 `r.done`、
  APP `replaceDone`，按钮变灰显示「已完成」。

模块拆分：命名策略与收尾迁移落到 `services/refsettle.py`（`extlib_refetch` 已贴着
400 行有效代码上限，F005）。

验证：pytest 全量 2435 passed（新增 8 项：改名落地/旧名消失/占位名不改/撞名顺延/延后
落地记着新名/回调给新旧两路径/works 行与进度迁移/外部库空操作）；quality_gate 通过
（462 文件）；APK 3.9.9 已派发。

## 2026-11-14 · 面板 3.9.12 / APP 3.9.8 / API 1 · 换源替换不再被"文件正被占用"打断（WorkBuddy/DeepSeek-V4.1-Flash）

用户报障：换源替换会因为原文件被其它进程占用而终止；要求退出阅读时及时关闭那个
打开进程，并给替换加缓冲——新包下载成功即算数，旧包被占用就先不删，等进程结束再删。

**根因**：`extlib_refetch._replace` 直接 `shutil.move(old, bak)`。而阅读页的压缩包句柄
是 LRU 缓存的（`panel/archive._archive_handles`，8 个槽），句柄没放干净时 Windows 拒绝
改名（WinError 32）→ 整个任务抛异常，几十 MB 白下载。讽刺的是 `panel/archive.py` 早就
备好了 `_archive_quiesce` / `_move_with_retry`，只是这条路径没用上。

**改动**：

- 新增 `services/refswap.py`：替换分两段。校验通过 = "已确定要换"（界面算成功）；
  落地时先撒手句柄、再带重试交换；仍被占用就把新包放进 `_state/refswap/<id>/`
  （`new.zip` + `item.json`）排队，**旧包原地继续可读**。占用结束（退出阅读 / 句柄被
  LRU 挤出 / 进程退出）后自动完成，落地后回调 `_after_replace`（清页缓存 + 收件箱 +
  水印重测）。
- **退出阅读即撒手**：新增 `POST /api/reader/close`。网页 `closeReader()` 发；APP 侧
  在 `ReaderSource` 加 `releaseHandle()`，`RemoteSource` / `ExtLibSource`（外部库正是
  换源对象）实现，`ReaderScreen` 的 `DisposableEffect` 退出时调用。服务端同步关句柄，
  后台排空在读线程并把积压的替换推一把。
- 面板启动续跑积压（`services/server._resume_refswap`）：重启不会让队列永远停着。

界面：旧包被占用时任务仍显示成功，文案写明"原文件正被阅读器占用，退出阅读后自动完成
替换"，进度按 100% 收尾——不再是一屏红色失败。

验证：pytest 新增 6 项（立即交换 / 被占用入队后释放即落地 / 记录可重启续用 / 坏记录
不卡队列 / 换源 pending 算成功 / close 端点幂等）；`:app:compileDebugKotlin` 通过；
APK 3.9.8 已派发到 `app_releases/`。

补一条自查：`pendingSwap` 只往 `_JOB` 里加键、`_reset()` 不覆盖它，上一部"等占用释放"
之后下一次正常替换也会带着 True。初始值进 `_JOB` 与 `_reset`，并加回归断言。

## 2026-11-14 · 面板 3.9.10（未变）/ APP 3.9.7 / API 1 · 工具栏下载图标：四类下载合并成一枚（WorkBuddy/DeepSeek-V4.1-Flash）

用户：「所有的下载任务都要有一个下载图标，不管是换源替换还是搜索下载还是清单下载，
弹出方式跟联网失败图标相同；有任务时图标动态表示正在下载，完成时变色，点击进入查看后退出消失」。

四类任务分属两个世界，先做聚合再谈显示：

- 本机作品下载在 `DownloadManager.items`（进程内队列）；
- 清单下载 / 搜索下载 / 换源替换都跑在服务端，APP 只是观察者
  （`/api/crawl/job?all=1`、`/api/crawl/pick/status`、`/api/extlib/refetch/status`）。
  新增 `DownloadHub.kt`：`downloadHubTick` 采样三路服务端状态 + 本机队列，折成
  「在跑 / 刚跑完且没人看过」两个相位，工具栏只认这两个相位，于是四类共用一枚图标。
- 位置与动效照抄断网图标：`ToolbarSlot`（fadeIn + expandHorizontally）插在 📮 与 📵 之间，
  两个工具栏（`RegionSearchBar` / `Level1TopBar`）都挂。
- 在跑 → 箭头转圈 + 主题色；跑完 → 变绿（有失败转琥珀）。点一下进对应页面
  （本机→下载管理、清单→清单页、搜索/换源→原词条那一页，参数存在 `probeRoute`）。
  点过即收起；任务仍在跑也不会被下一轮采样重新顶出来（`seen` 只在新任务开始时复位）。
- 采样节奏：在跑 2s、空闲 8s；本机下载入队/继续时 `onLocalStart()` 立刻点亮，不等采样。
  清单侧新增 `Api.crawlRunningSummary()`——一次 `?all=1` 就够（每个 job 本来就带 done/failed），
  不再为两个数字拉单个任务的响应（那份带全部逐部卡片）。
- 工具栏是深层组件、拿不到 AppState，按 `setLocalMode` 的路子注入 `appNav`。

验证：`:app:compileDebugKotlin` 通过；`assembleDebug` 出包 → `app_releases/Index-v3.9.7-26111421.apk`
（versionCode 26111421），`/api/app-version` 已下发。

## 2026-11-14 · 面板 3.9.10 / APP 3.9.6（未变）/ API 1 · 换掉的包不能沿用旧的水印结论（WorkBuddy/DeepSeek-V4.1-Flash）

用户：「外部库的作品，明明在替换之后没有水印了，水印标签却没有撤下来」。

实测那部（`(A)C/…タシュケント…`）现在 `probe_zip` 判干净，表里却还挂着 `white/imcomic`——
是 50MB 原包的检测结论。两个原因叠在一起：

- **结论没有身份**：记录里只有 kind/text，没有"这条是对哪份文件的判断"。文件在同一路径上
  被换掉（换源替换就是原地覆盖），旧结论继续生效。
- **替换那一刻的老进程不检测**：19:30 那次替换跑的是 02:00 启动的 3.9.6，`_after_replace`
  里还没有水印重测（3.9.9 才加）。队列只在内存里，进程一重启就没了——靠排队"事后补上"
  本来就不可靠。

**做法：让每条结论都记住它对的是哪份文件。**

- `_record` 写入带 `m`（检测那一刻的 mtime）；`kind_of` 比对不上就当**结论过期**：
  立刻不返回命中（角标当场撤），再排队补测。检测前后 mtime 变了的结果直接作废。
- 老表（805 条没有 `m`）用整表 `generated` 兜底：文件比表还新 = 检测之后才换进来的，同样不算数。
  实测全库只有**那 1 条**命中这个判据，其余 804 条结论都还对得上。
- 补测限流 20 部/分钟（一次渲染会摸上千部，全塞进 OCR 队列要跑一个多小时还抢 CPU）；
  没排上的下次打开页面再触发。
- `submit()` 顺手 `invalidate()` 掉该路径的 mtime 缓存——否则那 5 秒缓存会让角标在
  "刚换完刷新页面"这个时刻多挂几秒。

数据修复：该作品重测确认干净，记录已摘除；其余 804 条老记录用
`scripts/watermark_stamp_m.py` 补上当前 mtime（`generated` 会被任何一次检测推新，
光靠它兜底会漏判"先换 A 部、随后检测 B 部"这种情况）。外部库带角标 744 → **743**，
正好少了被撤的那一部；「含水印」分区 61 部复查仍全部带水印。
结构变化：`items[*]` 多一个 `m` 字段（旧表照读）。

验证：pytest 全量 2420 passed（新增 4 项：记录带 mtime、文件换了角标撤、文件没动不误撤、
老表按表龄兜底）；`quality_gate` 通过（456 文件）。

## 2026-11-14 · 面板 3.9.9 / APP 3.9.6（未变）/ API 1 · 水印检测接入入库流水线（WorkBuddy/DeepSeek-V4.1-Flash）

用户：「将水印检测模块接入系统，每当有新作品入库（包括作品替换）时都要有一个检测动作」。

在此之前检测只有**离线脚本**（`scripts/scan_watermark.py`），得自己记得跑；两次扫描之间
入库的作品卡片一直是干净的——3.9.5~3.9.8 那些"明明带水印却没标"全是这么漏的。

**做法：一条后台单线程队列，入队即返回。**

- `submit(paths, reason)` / `pending()` / `counts()` + daemon worker（`services/watermark.py`）。
  单线程是刻意的：检测靠 OCR，多线程只会和引擎抢 CPU；排队本身不阻塞任何请求。
  同一部作品在队列里只排一次（`_QUEUED` 按 norm 路径去重）。
- 落表规则：命中 → 写一条（卡片立刻出角标）；**未命中且表里有旧记录 → 删除**
  （换源换成干净包时角标要跟着消失，否则"换干净了还一直标着"）。
- **三个入口**：
  - 扫描 `services/db_sync.sync_scan`：新 INSERT 的、或 mtime 变了的包（后者正是换源替换的形状）；
  - 导入 `routes/extlib._import_one`：刚移进主库的包；
  - 换源替换 `services/extlib_refetch._after_replace`：重测一次——换来的包是不是真干净、
    有没有换成另一版照样带水印的，只有重测知道。
- 离线工具（`scripts/deref_watermark.py`）用**同步**的 `forget()` 摘记录，不进队列：
  daemon 线程会随脚本进程退出一起消失，异步排队在离线工具里是不可靠的。
- 顺带修掉 `save()` 的缓存 bug：原来只清 `stamp` 不清 5 秒 TTL，写完读到的还是旧表——
  在自动检测里表现成"标了但没角标"。

实测节奏：命中 logo 约 **0.5 秒/部**（边缘模板先跑，命中就不再 OCR），要走 OCR 的干净包
约 6 秒/部。端到端验证：带描边 logo 的那部 0.5s 命中写表；干净包 6.2s 判干净，并把预置的
假记录摘掉。

验证：pytest 全量 2415 passed（新增 5 项：写入并摘除、增量不覆盖他人条目、写完立刻可见、
提交去重且不阻塞、封面抽样）；`quality_gate` 通过（456 文件）。

## 2026-11-14 · 面板 3.9.8 / APP 3.9.6（未变）/ API 1 · 换源替换不该算进「最近入库」（WorkBuddy/DeepSeek-V4.1-Flash）

用户：「源文件替换不能被算入入库排序的，最近从外部库导入的那两个社团应该在最前面的呀」。
上一版把入库并列拆开了，但社团顺序仍不对——根因是另一件事。

**替补本身不碰 `added_at`**（`deref_watermark._swap` 按原 key 更新 pages/size/mtime）。
动手的是**替换之后那次扫描**：盘上文件名只差大小写写法——`(C107)` → `(c107)`、
`[BLVEFO9 …]` → `[blvefo9 …]`、`@MTコミック` → `@mtコミック`、`COMIC1☆13` → `comic1☆13`，
5 部一批全中。Windows 文件系统不区分大小写，SQLite 的 `path = ?` 区分，于是
`_adopt_work_path` 认领落空 → 当"新作品"INSERT → `added_at` 盖成替换那一刻 →
那 5 个社团一起顶到最前。

- `_adopt_work_path` 改用 `path = ? COLLATE NOCASE`：同一个物理文件、只换了个写法，
  不算改名，整行连同阅读进度/收藏/标签和事件一起迁到新 key（`added_at` 原样跟着走）。
- 历史数据：新增 `scripts/repair_replace_added.py`（默认最近 30 天）。依据是事件表
  「永不删除」——认领失败只是多出一条"今天入库"的假事件，**旧的那条还在**：同社团 +
  名字归一（去空白/连字符、忽略大小写）相同 + `at` 更早，就把它写回 `works.added_at`
  和该作品自己的事件行。实测精确命中那 5 部，无旁伤。
- 还原后再跑一次 `repair_added_ties.py` 拆开 BLVEFO9 / Be HighTension 的 15:24:21 并列。

现在 `/api/library?sort=updated&order=desc` 的前三位：
**Be HighTension↑↑↑**（11-12 15:24:22）→ **BLVEFO9**（15:24:21）→ 南浜屋（01:27）——
正是用户要的那两个社团。

验证：pytest 全量 2411 passed（新增 `test_case_only_path_change_keeps_added_at`）；
`quality_gate` 通过（456 文件）；`check_sort_integrity.py` 无 P0。

## 2026-11-14 · 面板 3.9.7 / APP 3.9.6（未变）/ API 1 · 水印漏检：封面上那枚描边 logo；同秒入库并列（WorkBuddy/DeepSeek-V4.1-Flash）

用户报两件事：从外部库新导入的三部里有两部明明带水印却没检出来；「最近入库」的顺序又乱了。

**漏检有两个原因，都不是「阈值放宽一点」能解决的：**

1. 那一版水印是**空心描边的 `jmc⊕mic` logo**（白描边、中间一个小眼睛），OCR 对它完全无解。
   raw / CLAHE / top-hat / 白掩膜填实 / 2× 放大五种预处理逐个试过，最好只认出 `jmicon`、
   `mcon` 这类残片。按残片做模糊匹配也不行：汉化组「欶澜 ShoreKline」的灯塔水印会被认成
   `jmicon`（实测假阳性）。
   注意这跟 3.9.5 里否掉的「模板匹配」不是同一个对象：那次的模板是**横幅文字**（正负样本
   0.53 vs 0.50，完全重叠，无阈值可用）；这次是**固定图形 + 固定位置**的描边 logo，
   边缘图上正样本 0.58~0.98、负样本 ≤0.22，阈值 0.45 间隔足够。
   做法：`services/watermark_logo.png`（47×205 边缘模板）+ `probe_logo()`，只在页底 15% 的
   **右半**搜索，15 档尺度（实测差 5% 分数就从 0.98 掉到 0.23，档位必须密）。
2. 抽样页不含封面。`SAMPLE` 原来是 (0.35, 0.75) 只抽内页，而 JM 的水印常常只压在封面和
   个别跨页上（其中一部的 logo 就只在封面）。改成 (0.0, 0.35, 0.75)。
   `probe_zip` 先跑 logo（十几毫秒）再跑 OCR（几百毫秒），命中即整部返回。

全库重扫（3262 部 / 12 线程 / 50 分钟）：命中 554 → **805**（logo 342 / banner 235 / white 228），
旧表 554 条**零丢失**。分库：主库 35 → **61**、外部库 526 → **744**。抽查 4 部 logo 命中
逐个裁图看图，全是真水印。「含水印」分区经 `scripts/wm_zone.py` 从 28 部更新到 **61 部**。

**排序：3.8.4 只修了一半。** 那次给「从外部库导入」加了同秒顺延（`_stamp_added`），但
**扫描写入口**（`services/db_sync._collect_group_works`）仍在用裸 `int(time.time())`。
这次一批 5 部同时入库，5 行 added_at 全落在同一秒，「最近入库」只能退化成名称补位——
用户看到的顺序与他操作时看到的毫无关系。

- 规则收进 `services/db_sync.next_added_at()`，两条写入口共用；批量调用方自己在返回值上 +1
  （只在**真 INSERT** 时消耗一个号，被认领/被 UPDATE 的行不占号）。放 db_sync 而不是
  meta_store：后者有效行已顶到 400 预算。
- 历史数据：新增 `scripts/repair_added_ties.py`（默认只拆最近 30 天，`--since-days 0` 全库）。
  已跑一次拆开最近 12 组 90 部，全库 2418 部现在两两不同时。它顺带把 `arrivals` 里落后的
  事件时间对齐（`--sync-arrivals`）——`arrivals.work` 存的是**完整 key** 不是作品名，
  按作品名 UPDATE 会静默改 0 行，留下 G4「记账落后于 DB（新作品没顶上）」。

验证：pytest 全量 2410 passed（新增 4 项：logo 模板随服务发布、干净页/噪声页/纯色页不误报、
抽样页必须含封面、批量入库不同秒）；`quality_gate` 通过（455 文件）；`check_sort_integrity.py`
结论 OK（无 P0）。

## 2026-11-13 · 面板 3.9.6 / APP 3.9.6 / API 1 · 含水印作品换源、临时分区、APP 端角标（WorkBuddy/DeepSeek-V4.1-Flash）

用户定了处理原则：从其他站找**不含水印的汉化版** → 找到就替换；找不到的卡片标「含水印」，
并把它们收进一个**临时同人分区、固定排第一、不受排序档影响**。

**换源（`scripts/deref_watermark.py`）的判据是靠实测逼出来的**。最初以为"换个站下同名"就行，
实测两例发现不是：`ぷちやじ3`（12 页 / 6.7 MB）与 `ダレニモミエナイ`（152 页 / 25.2 MB）从 wnacg
下回来**体积精确一致、水印原封不动**——那只是同一份包被搬运。真正的规律是：

- 同名作品的搜索结果里**带水印的和干净的混在一起**。同一部 `その着せ替え人形はHをする3` 的 4 个候选：
  28 页 / 13.3 MB（空気系☆漢化）**无水印、可换**；26 页 / 15.2 MB（`[DL版]`）无水印但**是日文原版**；
  另外两个同页数候选下载超时。**只看第一个候选必然误判**，所以改成逐个下载、逐个验。
- `jmcomic` 直接跳过：水印本来就是它加的，从那儿下回来必然带水印，纯浪费时间。

每个候选要过四关：检测不到水印（`services.watermark` 页底 10% OCR）、标题带汉化标记、
页数不少于原包、分辨率不降低且像素相同时不更小。**页数这一关是特意在脚本层加回来的**——
3.9.3 按用户要求给人工换源取消了页数限制，但批量自动换源少页等于悄悄丢内容。
原包一律进 `_rescue/wm-deref-<时间>/`，替换后同步 `works` 的 `pages/size/mtime`（封面 ETag 随
`_work_ver` 变，自动刷新）。

**临时分区**：给换不掉的作品挂 `original` 标签「含水印」（`scripts/wm_zone.py` 先复查再打标，
顺手把换干净的条目从 `_state/watermark.json` 里删掉，免得角标一直挂着）。**不写进 config 的
`originals` 词条库**——那份是"用户显式维护的空分区"，写进去这批换干净后分区会空着不走；
只靠标签聚合，作品清空即分区消失，正好是"临时"。置顶由 `api_originals` 按名字特判，
并下发 `pinned` 字段；网页 `home.js` 与 APP `pinnedFirst()` 在用户切排序档后**再提一次**
（切档时是前端重排的，服务端顺序会被覆盖）。

**APP 端角标**（3.9.5 只做了网页）：`Api.Work`/`ResumeItem`/`ArtistWork`/`ApiExtLib.Work` 四类载荷
都解析 `wm`，`BoxScope.WmBadge` 统一画左下角小标签（与网页 `.wm-badge` 同位置同配色）；
覆盖社团作品卡、搜索命中卡、续读卡、画师页卡、外部库卡五处。水印角标并进 `ReadingBadges` 的
可选参数，避免四个 50 行的卡片函数各超一行。画师页的 `wm` 由 `author_work_paths` 一次查 path
再逐条带入（不动 `works_by_author` 的返回元组，那个有测试打桩）。

换源实测结果：7 / 35 部换成了无水印汉化版，其余（含 8 部 `[AI Generated]`
图集——别处根本没有）进入临时分区。

验证：`pytest` 全量 2406 passed（新增 `tests/test_wm_deref.py` 10 项：汉化判据、页数/水印/
损坏包三种拒绝、干净源放行、分区置顶、双端载荷解析与卡片渲染的源码守卫）；`quality_gate` 通过；
Kotlin `assembleDebug` 通过，包 `app_releases/Index-v3.9.6-26111401.apk`。

## 2026-11-13 · 面板 3.9.5 / APP 3.9.5 / API 1 · 水印检测与卡片标注（WorkBuddy/DeepSeek-V4.1-Flash）

用户两件事：统计主库有多少部作品带水印；主库与外部库的卡片封面左下角标上「含水印」。

**检测只能靠 OCR**。水印是文字（`jmcomic` 半透明白字 / 禁漫天堂 `18comic` 彩色横幅），先试的
两条"看图像特征"的路子都不可用，实测数据都记在 `services/watermark.py` 顶部：

| 方法 | 召回 | 误报 | 说明 |
|---|---:|---:|---|
| 规则法（低饱和亮块 + 贴底 + 尺寸约束） | 50% | 23% | 白色对话框、皮肤高光全被当成水印 |
| 模板匹配（裁出横幅做 matchTemplate） | 30% | 8% | 正负样本分数中位 0.53 vs 0.50，完全重叠 |
| OCR（RapidOCR / PP-OCR onnx） | 78% | 见下 | 逐张看图核对"误报"，全部是真水印 |

判定口径：页底 10% 条带**原分辨率**送识别（缩到 900 宽后 20~30px 的淡字全糊掉，一条也认不出），
抽 2 页（35% / 75%）任一命中即算；严格字样（`jmcomic`/`18comic`/`禁漫`/`jmc`/`meomic`…）直接算，
裸 `comic` 还要窄长（宽高比 > 2.6）才认 —— 画面里印的 `COMIC LO` 杂志名不算。

性能调了三轮：Windows 多进程 3.9s/部（起子进程要重载模型，比串行还慢）→ 每线程一份引擎
0.79s/部 → **进程内共享一份引擎 + 12 线程 0.9s/部**，全库 3262 部 50 分钟。

**结果**（2026-11-13 全量扫描）：主库 **35 / 2418** 部、外部库 **526 / 844** 部含水印。
此前外部库那次 OCR 扫描记的 173 部是**严重漏检**（抽查它的"负样本"逐张看图，多数底部明明有
`jmcomic`）。

标注：`public_work` 增 `wm`（主库所有作品接口共用），外部库 `_scan_group` 增 `wm`，续读接口逐条补查；
网页三处卡片（`makeWorkCard` 覆盖社团/标签/画师/搜索、续读卡、外部库作品卡）封面左下角渲染
`.wm-badge`（中性暖色小标签，与 `.rd-badge` 同处左下角时自动上移一层），七语文案齐备。
结果表 `_state/watermark.json` 按路径归一化存，5 秒内复用缓存（卡片列表一次要查几千次）。

**局限（免得当成 bug）**：白字水印印在白底页上本来就看不见，这类页识别不到，抽 2 页又可能正好
抽到白底页 → 少量作品会漏标。标注表达的是"这张卡片的内页上看得见水印"，与"文件里写进了水印"
是两件事。

验证：pytest 全量 2396 passed；`quality_gate` 通过；Playwright 分别截主库社团页与外部库社团页，
确认角标位置（左下、不与已读徽标重叠）；`scripts/scan_watermark.py` 支持 `--only-new` 增量补扫。

## 2026-11-13 · 面板 3.9.4 / APP 3.9.4 / API 1 · 换源失败不再把 urllib 异常原文弹给用户（WorkBuddy/DeepSeek-V4.1-Flash）

用户反馈：「最近一次下载替换失败了，弹窗提醒是个很长的代码」。

查日志（`_logs/panel_8766.out.log` 14:44~14:45）：那次是 **wnacg 站点整条链路不通**，跟替换
逻辑无关——直连 `[WinError 10054] 远程主机强迫关闭了一个现有的连接`，代理
`SSL: UNEXPECTED_EOF_WHILE_READING`；同一部作品 14:19 从 JM（542589）是能下来的。事后 14:50
复测仍不通（首页经代理 200 能开，下载页两条通道全断、6 个镜像域名仅 `wnacg01/02.link` 通）。

**真正的 bug 是提示**：`crawl_pick._download` 与 `crawl_probe_sites` 把 `f"{类型} {异常}"`
当失败原因返回，`_try_one` 又原样塞进 `job.message`，前端 toast / 看板直接显示——用户看到的
就是那串 `URLError <urlopen error [SSL: ...] EOF occurred in violation of protocol>`。

- 新增 `common.humanize_net_error()`：15 条映射（TLS 中断 / 超时 / 连接重置 / 拒绝 / 域名解析 /
  证书 / 404 / 403 / 5xx / 代理），认不出的错误截到 44 字加省略号；原始文本照旧进
  `_logs/crawl_log.txt`。**特意不匹配裸 `proxy`**——JM 的 CDN 主机名 `cdn-msp2.jmapiproxy2.cc`
  会误命中
- 三处接入：`extlib_refetch._try_one` 及 `_run` / `_run_pick` 的异常分支、`crawl_pick._download`
  异常分支、`crawl_probe_sites` 的 JM / N站 / E站下载失败（搜索下载器"联网获取"同样受益）
- 失败消息补站点名（`wnacg：站点连接被中断（TLS 握手失败），稍后重试或换一个站点`）——看板只有
  一条 message，不写站点就不知道换谁没成
- `needForce`（校验没过、等用户确认强换）补日志：此前只有弹窗、日志里无痕迹，事后查不出
  "停在哪一步"

验证：pytest 全量 2392 passed；`quality_gate` 通过（447 文件）；实测 wnacg 两条通道与 6 个镜像
域名的当前可达性（结论见上）；Kotlin `assembleDebug` 通过，包
`app_releases/Index-v3.9.4-26111318.apk`。

## 2026-11-13 · 面板 3.9.3 / APP 3.9.3 / API 1 · 换源取消页数限制，并补上同款任务看板（WorkBuddy/DeepSeek-V4.1-Flash）

用户两条要求：取消换源替换的页数限制；换源也要有和搜索下载器一样的监视面板。

**页数不再拦**（`_verify`）：3.9.0 起"新包页数少于原包 → 拒绝"是防残本策略，但同一部作品在
不同站点常被拆卷/合卷，页数少不等于缺页。现在只在说明里写"原包 N 页"，替换照常进行；
唯一的硬伤只剩"包读不出页（损坏）"——那不是取舍，是换上去就废。既有的画质判据
（分辨率更低 / 像素相同体积更小）仍会先问一句，确认后可强换。

**任务看板**：换源横幅里加了与搜索下载器同一套 `.cj-head / .cj-bar / .cj-stats / .cj-grid`
外壳（APP 复用 `MonitorWorkCard`）：
- 阶段行：`⬇ 下载中` → `🔍 校验中` → `📦 替换中` → `✅ 已重新获取`，右侧是站点 · aid · 耗时；
- 进度条：下载按字节走 8~80%，校验 84%，替换 94%，完成 100%；
- 统计行：`原包 50 页 · 新包 47 页 · 11.3 MB`（字节进度只在下下载阶段出现，免得结束后
  还挂着一个旧百分比）；
- 卡片：源作品封面 + 完整标题 + 阶段徽标 + 服务端消息。

服务端为此补了 `bytes / bytes_total / cover / elapsed` 字段与 `phase=verify` 阶段，
`_download(cand, on_progress)` 把站点下载器的字节回调透上来（0.3s 节流——面板 1.2s 轮询一次，
更密没人看）；`start_pick` 收前端传来的封面地址。

顺带修：横幅原本会与标题挤在同一行（flex 里被塞到右侧、把标题顶到下一行），
改 `flex-basis:100%` 独占一行；看板内 `.cj-grid` 单列占满、去掉重复外框。

验证：pytest 全量 2390 passed；`quality_gate` 通过（448 文件）；Playwright 用伪造任务快照跑完四个阶段
（27% 下载 → 94% 替换 → 100% 完成，徽标/统计随阶段变，无 console 报错）；
Kotlin `assembleDebug` 通过，包 `app_releases/Index-v3.9.3-26111317.apk`。

## 2026-11-13 · 面板 3.9.2 / APP 3.9.2 / API 1 · 换源入口进入搜索下载器时就把日文裸标题填好（WorkBuddy/DeepSeek-V4.1-Flash）

用户反馈：「换源替换没做好，最起码得进入搜索下载器时把相应的日文裸标题填入搜索栏吧」。
3.9.1 的填词条确实做了，但有两条硬伤，实际用起来就是"搜索框是空的/标题不对"：

1. **只靠异步接口填**：跳过去之后才请求 `/api/extlib/refetch/term`。面板进程还停在旧代码时
   这个新端点直接 404，用户看到的就是空搜索框 + 一个转瞬即逝的报错 toast；
2. **服务端词条被 `djc_parse` 截断**：3.9.1 用的是 `analyze_filename().title`，它会把编号与
   副标题一起清掉 —— `IRIS33 熱対策は難しい!` 只剩 `熱対策は難しい!`、`男の娘とこいぬの
   乱れた性活 2日目` 只剩前半截。真实库抽 160 个作品名，19 个词条是残的。

修法（两端同时）：

- **跳转时就把词条写进 hash**：网页新增 `jpBareTitle(work)`（extlib.js），APP 新增同规则
  `jpBareTitle`（ProbeReplace.kt）。进页面第一帧输入框就有值，**完全不依赖接口**；
- **服务端换成同一套规则**（`services/extlib_refetch.search_term`）：剥 `[社团]`/`【汉化组】`/
  `(作者/原作)` 与压缩包后缀 → 按 `｜ / 、 , :` 切段 → 纯日文/纯中文原样、中日混排取含假名那段。
  不再用 `djc_parse` 的 title；自动档 `start()` 的词条也统一到这套口径；
- 网页/APP 的 term 接口降级为"补当前包规格"：拿不到时不再弹错，只在横幅写
  「当前包规格读取失败（面板可能还是旧进程，重启后可见）」，词条照常可用。

验证：真实库 160 个作品名，网页解析 vs 服务端接口 **0 差异**（改前 19 处）；
Playwright 两种情况都实测 —— 接口正常 / 强制 404 时，进入页面**第一帧**输入框都是
`同志ちゃんはタシュケントとえっちなことしたいの？`，404 时横幅正确提示；
pytest 全量 2389 passed（闸门那条先被构建产物撑爆，prune 后通过）；`quality_gate` 通过（447 文件）；
Kotlin `assembleDebug` 通过，包 `app_releases/Index-v3.9.2-26111315.apk`。

> 三处同规则（网页 JS / APP Kotlin / 服务端 Python）是跨语言必然的重复，改动必须三处同步，
> 样例锁在 `tests/test_extlib_refetch.py::test_search_term_keeps_issue_numbers_and_subtitles`。

## 2026-11-13 · 面板 3.9.1 / APP 3.9.1 / API 1 · 外部库「重新获取」改成进搜索下载器自己挑源（WorkBuddy/DeepSeek-V4.1-Flash）

用户否掉了 3.9.0 的交互，原话：「点击后能进入搜索下载器，词条自动填入作品的日文裸标题，
我能够自由选择目标网站进行搜索选取合适的源来替换」。3.9.0 那版是后台自动搜、自动挑、
自动换，把"该由人拍板"的一步替用户做了。这一版按原话改：

- 点「重新获取」不再起后台任务，直接跳 `#/probe`（搜索下载器），用 `rg/rw` 标明换哪一部；
- 词条由服务端按**日文裸标题**填好：取 `djc_parse` 的 title（已去 `[社团][汉化组][DL版]`），
  中日双语标题只取含假名那段（`小小的新娘 小さな花嫁` → `小さな花嫁`），纯日文/纯中文原样给；
- 站点自己切（wnacg / JM / N站 / E站）；结果里**单选**一部源，按钮变「↓ 下载并替换」；
- 页面顶部横幅写明"换哪一部 + 当前包什么规格"（`1280×1807 · 50 页 · 48.4 MB`），
  免得在别的作品上勾了源还不知道要替换谁。

服务端（`services/extlib_refetch.py` 新增 `search_term` / `info` / `start_pick` / `_run_pick`）：
- `GET /api/extlib/refetch/term`：日文裸标题 + 当前包页数/体积/首中尾尺寸；
- `POST /api/extlib/refetch/pick`：按选定源下载并替换（新路由文件 `routes/extlib_fetch.py`，
  复用 `routes/extlib._resolve` 的路径守卫，不另写一份）；
- 校验分两类：**硬伤**（读不出页 / 缺页）永远不换；**画质不如原包**回 `needForce`，
  用户确认后带 `force` 再下一次 —— 人已经看过卡片，有权拍板，不再替他拒绝；
- 3.9.0 的后台自动档 `/api/extlib/refetch` 保留（旧版 APP 仍能调），网页/APP 不再使用。

网页：新增分片 `proberefetch.js`（横幅 / 启动 / 轮询 / 二次确认），`probe.js` 只加分支；
顺手修掉搜索下载器一个老 bug —— 卡片是 `<label>` 包 checkbox，点击时"手动 toggle + 原生转发"
互相抵消，点卡片后按钮一直是灰的（实测点第二张反而清空勾选）。

APP：`Screen.Probe` 加 `rg/rw`，`ProbeScreen` 进替换模式（横幅 / 单选 / 按钮 / 进度），
整套流程抽到 `ProbeReplace.kt`（首版塞回 ProbeScreen 当场顶破 500 行 / 函数 53 行）；
外部库作品菜单改为跳转；`StringsExtra23.kt` 补七语文案；删掉 3.9.0 的自动换源对话框与轮询
（`ExtLibScreen.kt` 少 50 行）。

验证：pytest 全量 2389 passed；`quality_gate` 通过（451 文件，清理构建产物后 android 719 MB）；
网页用 Edge 实测：外部库作品右键 →「重新获取」→ 跳 `#/probe`，词条已填
`同志ちゃんはタシュケントとえっちなことしたいの？`、横幅显示 `1280×1807 · 50 页 · 48.4 MB`、
搜索命中 2 部、点第二部后仍只选 1 部、按钮「↓ 下载并替换」；普通模式多选 / 全选 /「联网获取」
未受影响；真实库抽样 4 部双语标题均正确取到日文段。Kotlin `assembleDebug` 通过，
包 `app_releases/Index-v3.9.1-26111314.apk`。

## 2026-11-12 · 面板 3.9.0 / APP 3.9.0 / API 1 · 外部库「重新获取」：跨站换源重下并替换原包（WorkBuddy/DeepSeek-V4.1-Flash）

用户：部分作品图集质量不高，要从其他站点取更高清的版本。作品长按/右键新增「重新获取」：
按裸标题跨站（E站 → N站 → wnacg → JM）自动找同名，下载后**替换原包**，原包进
`_rescue/extlib-replace-<时间>/`，可回滚。

判据是**分辨率**不是体积：同一部作品在不同站点常是同一批原图重新压缩，体积差 20% 观感一样
（实测 `あまいちご` 那部：JM 同源 10.1 MB vs 原包 62.1 MB、像素完全相同 → 拒绝替换，
否则是"越换越糊"）。页数少于原包直接拒绝。

三条防错配（都是实测踩出来的）：
- **信息量门槛**：`OMAKEBON`（附赠本）这类通用词直接拒绝自动匹配——`C94 Omakebon` 与它的
  字符串相似度能算到 0.74，光看标题必然错配，把选择权交回搜索下载器；
- **片段分不再通吃**：双语标题（`小小的新娘 小さな花嫁`）靠片段命中托到 0.64~0.7，
  只在目标由多段组成时生效，单段标题不再享受这条；
- **最多试 3 个候选**，同分按站点画质排序（E站/N站原图 > wnacg 转载 > JM 重压缩）。

性能：四站搜索改并行、总预算 45 s（串行实测"正在搜索…"挂 80~105 s）。

边界：只动外部库目录与 `_rescue`；主库同名副本不受影响、不写元数据库、不记阅读进度。
APP 端用与主库同一个 `CardActionPopup`，进度弹窗轮询 `refetch/status`。

验证：pytest 2383 passed（新增 9 项：替换+备份、页数不足拒绝、分辨率更高才换、
分辨率更低拒绝、通用词拒绝、路径守卫、片段分上限）；quality_gate 通过（443 文件）；
真实库端到端：`わたくび` 那部命中 wnacg 同名（0.71）但像素相同体积更小 → 正确拒绝；
`あまいちご` 那部命中 JM 同源（1.0）→ 同样拒绝；网页菜单四项（阅读/重新获取/导入主库/删除）。
包 `app_releases/Index-v3.9.0-26111223.apk`。

## 2026-11-12 · 面板 3.8.4 / APP 3.8.2 / API 1 · 外部库可删可移，导入不再留副本（WorkBuddy/DeepSeek-V4.1-Flash）

用户三条：导入的两个社团排序不对、外部库要能删、导入必须是移动不是复制。

**排序：同一秒并列是真凶。** 那两个社团（BLVEFO9 / Be HighTension↑↑↑）的 `added_at`
都是 `15:24:21`——「导入全部」一次插多部，`int(time.time())` 让它们撞在同一秒，
「最近入库」只能靠名称补位，而补位口径在 3.8.1 之前三端各一套（服务端自然序 /
网页 `localeCompare` 拼音 / APP 码点），所以同一份数据在网页与 APP 上顺序相反。

| 改动 | 内容 |
|---|---|
| `routes/extlib.py::_stamp_added` | 入库时间取整秒，且**同秒已有记录时顺延 1 秒**：批量导入的先后从此可区分，不再退化成名称序 |
| 网页/APP 补位 | 随 3.8.3 的 `sortName` 一起统一（服务端下发、两端按码位比），同秒项顺序两端一致 |

真库体检（`scripts/check_sort_integrity.py`）顺手抓到旧记账的分叉：南浜屋 记账第 3 /
真实第 114（那部 11-12 01:27 的作品已不在它名下），プリーツたいむ 记账第 13 / 真实第 446。
`arrivals` 事件表上线后重扫即自动纠正，旧的 `library_index.json` 记账不再是排序依据。

**导入 / 删除（网页 + APP）**

- 导入是**移动**：`shutil.move` 之后源目录空了就删掉空壳社团；主库已有**同名同体积**
  副本时把这份重复删掉（旧实现当"跳过"，用户看到"导入成功、外部库还在"）；
  同名不同体积视为冲突，保留源文件并明确报错。
- 新增 `POST /api/extlib/delete`（`work` 为空 = 整个社团）：路径守卫同 `_resolve`，
  删除走 `app._delete`（审计 + 关句柄 + 占用重试），并清掉该包的页名缓存。
- 网页：作品右键菜单加「删除」；社团卡新增菜单「导入全部 / 删除社团」。
- APP：外部库卡片改用**与主库同一个** `CardActionPopup`（贴卡片弹出、危险项同色），
  作品 → 导入主库 / 删除，社团 → 导入全部 / 删除；删除前统一二次确认。
- 新增文案 3 键 × 7 语（网页）+ 4 键 × 7 语（`StringsExtra21.kt`，已登记 LAYERS）。

验证：`pytest tests/ -q` → 2374 passed（`tests/test_extlib.py` 新增 6 项：入库时间单调、
同体积副本删源、不同体积拒绝、搬空清目录、删作品/删社团、越界拒绝）；`quality_gate` 通过；
两实例重启到 3.8.4 后实测顺序与外部库操作。

## 2026-11-12 · 面板 3.8.3 / APP 3.8.1（未变）/ API 1 · 排序从"信得过"变成"每提交都验"（DeepSeek-V4.1-Flash）

3.8.0~3.8.2 把排序键修成了事实（`arrivals` 事件表 + `added_src`）、把口径收成一把键
（`sortName`）、把规则写成了数据（`sort_vectors.json`）。但**这些守卫本身没人守**：
判据文件被清空、体检脚本被改名、`G10`（事件缺失）从 P0 里被摘掉，`pytest` 照样全绿——
少跑几条用例而已，而"排序这下稳了"这个结论已经不成立了。这一版补齐数据级不变量，并把
守卫焊进闸门。

| 改动 | 内容 |
|---|---|
| `tests/test_sort_invariants.py`（新，7 例） | 真跑一次扫描后断言五条**数据级**不变量：①每部 `added_at > 0` 且 `added_src ∈ {first_seen, backfill}`；②`arrivals` 与 `works` 一一对应、时间一致；③社团 `updatedAt == MAX(arrivals.at)`；④下发的三档时间都是 int 且 desc 单调不增；⑤连扫两次顺序完全一致 |
| `tests/test_sort_integrity_gate.py`（新，5 例） | 体检脚本自身的行为测试：干净库 exit 0；`added_at=0` → exit 1 且 `W1` 在 P0；删一条事件 → `G10`；清空事件表 → `G11`；生产库存在时**只读**跑一遍并要求 P0 为空（0.5 秒） |
| `scripts/gate_sort.py` + `tests/test_gate_sort.py`（新，F010） | 守卫的守卫：判据文件必须存在且四段不空、必须被三处消费、体检脚本的 P0 必须含 `G10/G11/W1`、必须支持 `--no-mirror`、且必须被测试真的调用。五条反例（删判据/清空 `names`/删脚本/摘 P0 一行/删 gate 测试）逐条注入验证会报出来 |
| 体检脚本 `--no-mirror` / `--snapshot` | 原来 `check_index_cache` 硬读生产快照，CI 里跑临时库会读出生产数据得到假告警；现在镜像类检查（W6/G3/G4/G5/G6/G7/G8/T1）在无镜像时标 `{"skipped": true}` 并说明原因——**跳过就写跳过，不假装通过** |
| P0 扩容 | `G10`（作品有 `added_at` 却无事件）、`G11`（事件表为空）进 P0：事件表是「最近入库」的唯一依据，缺一条就是错序。`G11` 只在"库里有作品而事件表空"时算缺陷，空库不算 |

验证：`pytest tests/ -q -p no:randomly` → **2368 passed**；`python scripts/quality_gate.py`
→ 439 个文件 / 7 项函数债务在预算内（含新接线的 F010）；真库
`python scripts/check_sort_integrity.py` → 结论 OK（无 P0），G10/G11 均为 0；
两个面板实例（8765 本地 / 8766 远程）重启后实测三档 × 正倒序共 6 组「下发值单调、全为整数」。

运维注记：两个实例都必须用**系统 Python** 启动，不能用 `.venv\Scripts\pythonw.exe`——
该 venv 里没有装 Flask（`ModuleNotFoundError: No module named 'werkzeug'`），进程会立刻退出，
表现就是"重启成功但端口没人听"。正确命令：
`pythonw.exe D:\<文库根>\_app\app.py --port 8765 --host 127.0.0.1` 与
`pythonw.exe D:\<文库根>\_app\app.py --port 8766 --host 0.0.0.0 --no-browser`。

## 2026-11-12 · 面板 3.8.2 / APP 3.8.1 / API 1 · 同一份排序向量，三处代码一起校验（DeepSeek-V4.1-Flash）

上一版把名称口径收敛成一把键，但"三处代码都按这把键排"这件事只靠人守：谁改一处归一细节
（补零位数、`lower()` 换成别的、并列时忘了原名兜底），顺序就悄悄分叉，而单端测试全是绿的。
这一版把规则写成**数据**，再让三处代码各自对着它跑。

| 改动 | 内容 |
|---|---|
| `tests/fixtures/sort_vectors.json` | 唯一判据：19 个刁钻名字的升序序列（全角/半角、`①`、`2.zip` vs `10.zip`、NFD `が` vs NFC `が`、BMP 之外的 📕 与 𠮷）、6 条成对不变量、5 组社团向量（三种维度 × 正倒序，含同秒并列）、7 组作品向量（时间/大小/名称 × 正倒序，含缺 `added_at` 沉底与名称档倒序） |
| `tests/test_sort_vectors.py` | 服务端侧：`sort_groups()` 与 `sort_name()` 对着向量跑；另附 APP 的源码契约（`SortName.kt` 三步归一、两处原名兜底） |
| `tests/js/sort_vectors_check.mjs` + `tests/test_sort_vectors_web.py` | 网页侧：node 的 `vm` 沙箱加载**真的** `core.js`（不是抄一份实现），跑 `sortGroups` / `sortWorks`；没有 node 时 skip 而不是假装通过。已实测有牙：故意交换向量里两个名字，`exit=1` 并打印期望/实际 |
| 并列补位统一成 `(sortName, 原名)` 两段 | `sort_groups` 与 `scan.py` 的初始序原来只比 `sortName`——归一后同名的两项（`ＡＢＣ` / `abc`）分不出先后，同一秒并列时服务端与两端会排反。现在三处都是"先键、后原名"，`ApiLibrary.kt` 的社团补位一并补上原名兜底 |
| `panel/paths.py::natural_key` 崩溃 | 顺带抓到：`"①".isdigit()` 为真但 `int("①")` 抛 `ValueError`，同人志文件名里 ① ② ③ 极常见，这一路能把整次扫描打断。改为先 `NFKC` 归一 + `lower()` 再分段，`①` 与 `1` 同键、`ＡＢＣ` 与 `abc` 同键 |
| 下发的社团时间改成整秒 | 真库首查时"编辑序看着不单调"：SAKURAYA 的 `updatedAt` 是 `1788704370.205`（`circles.created_at` 的亚秒小数透传），而排序键是 `int(round(...))` —— 它比前一项大 0.2 秒却排在后面。现在 `group_arrival` 与 `public_group` 都取整，**排序用的值和下发的值是同一个数**（`test_served_times_match_the_sort_key`） |

验证：`pytest tests/ -q -p no:randomly` → **2349 passed**（新增 11 条向量/契约用例）；
`node tests/js/sort_vectors_check.mjs` → `ok`；真库三种维度 desc 实测"下发的时间单调不增、
全为整数"（746 个社团、`pytest` 与体检脚本双绿）。规则说明见
[`docs/ordering.md`](docs/ordering.md) §金标准向量。

## 2026-11-12 · 面板 3.8.1 / APP 3.8.0（未变）/ API 1 · 名称口径收敛成一个 `sortName`（DeepSeek-V4.1-Flash）

排序键修好之后，剩下的分叉在**补位**：批量导入的时间戳必然同秒（真库 23 个社团内部秒级
并列，ココアホリック 52 部里 46 部同秒），并列时谁来决定顺序？三处实现各有一套——服务端
`natural_key`（数字分段转 int）、网页 `localeCompare('zh-Hans-CN')`（拼音，随 ICU 版本变）、
APP `String.compareTo`（UTF-16 码位）。于是同一份数据，服务端与两端排出三个序。

| 改动 | 内容 |
|---|---|
| `panel/paths.py::sort_name` | 把名字压成**一个纯字符串**：`NFKC` 归一 → `lower()`（不用 casefold：`ß` 会变 `ss`，与 JS/Kotlin 不一致）→ 数字段补零到 12 位。字符串的码位序因此**等价于自然序**（`2.zip` < `10.zip`） |
| 序列化 | `public_group` / `public_work` 下发 `sortName`；`scan.py` 的分区内数组顺序、`sort_groups` 的原始序也改用同一个键 |
| 网页 | `core.js` 新增 `sortKeyOf()` / `cmpStr()`，社团与作品的并列补位改按码位比 `sortName`；`home.js` 的信息流补位同步；作品「名称」倒序由 `reverse()` 改成比较器取反（`reverse()` 会把归一后同名的并列项一起翻转） |
| APP | 新增 `SortName.kt`（`of` / `compare` + `Api.Group.nameSortKey` / `Api.Work.nameSortKey`）；`Api.sortCircles`、`sortWorksList`、首页两条信息流、本地库排序全部走它；老面板没有该字段时本地重算，行为不塌 |

真库验证（746 个社团，desc）：`updatedAt` 单调不增；不同时间值 581 个（原来 292 个）；
同秒组内按 `sortName` 升序（两端由此**必然**同序）；asc 与 desc 不互为反序——并列项在两个
方向上都保持名称升序，这是刻意的（`test_group_sort_ties_on_whole_seconds_then_name` 钉的死约定）。

### 同一版附带：端口不再各自兜底缺键

补位口径统一之后，还有一处"同一部作品在两端位置不同"：缺 `added_at` 时网页 `added_at || 0`
（沉底）、APP `if (addedAt > 0) addedAt else mtime`（按 mtime 插在中间）。现在**两端都不兜底**
（`core.js` 的 `addedKey`、Kotlin 的 `addedSortKey`），统一按 0 沉底；真正的保证在服务端——
每次扫描 `_repair_missing_added_at` 按 mtime 回填并写 `added_src`。

顺着这条线抓到一处更隐蔽的读取错误：`_stamp_added_at` 只按 `(社团目录 + 名字)` 拼的 key 去
DB 里找 `added_at`，**改过社团名的作品 key 就对不上**（真库实测 14 部在序列化层丢掉入库时间，
而体检 W1 只看 DB、全是 0，看不出来）。现在先按**物理路径**认领、再退回 key；
`works_added_at()` 一并返回 `path` 与 `added_src`，`/api/circle` 的作品多一个
`addedSrc` 字段（`first_seen` / `backfill` / `unknown`，只作排障提示，**不参与排序**）。
回归测试 `test_stamp_matches_by_path_when_key_changed`。

验证：`pytest tests/ -q -p no:randomly` → **2336 passed**（新增 3 条契约测试：自然序等价、
字段已下发、两端都不许再比原始名字）；`/api/library` 与 `/api/circle` 实测都带 `sortName`。

## 2026-11-12 · 面板 3.8.0 / APP 3.8.0（未变）/ API 1 · 排序键从"累加器的账"改成事实与事件（DeepSeek-V4.1-Flash）

用户报障的根子不在比较器，在**排序键不是事实**：社团「最近入库」是 `_state/library_index.json`
里一份按社团名记账的累加器（`groups{name:{n,at}}`，只在作品数增加时前进），作品「入库时间」
则是用 `added_at == mtime` 这条**形状猜测**去判"有没有独立见证"。于是：改名/换归属查不到账
→ 顶到榜首；账本 `n` 与 DB 对不上（林檎のなる木 6 vs 10）→ 停在旧值（实测 5 个社团落后
25~47 天，OrangeMaru 落后 25 天、23.4ド 47 天）；补了历史 `added_at` 之后账本追不上；
整库复制时 `circles.created_at` 同批写入 → born 兜底把 577 个社团压成极少数值 → 与「创建时间」
排出同一个序（正是 10-27「742/742 同序」那次病）。

| 改动 | 内容 |
|---|---|
| `arrivals` 事件表 | `arrivals(circle, work, at, src)`，`updated_at = MAX(at)`；[services/db_sync.py](services/db_sync.py) 的 `_scan_sync_arrivals` 以 works 为唯一事实源整体对齐（works 有四处写入方，逐条写必漏）；`group_arrival` 降级为**纯派生**，删掉 `n > prev.n` 门控 |
| `works.added_src` | `first_seen`（扫描时盖章、有独立见证）/ `backfill`（抄自文件 mtime）/ NULL；迁移一次性把旧的"猜"写成事实，`_arrival_seed` 只认这一列，不再比形状 |
| born 兜底收窄 | 必须同时满足"晚于整库 `MIN(created_at)`"且"同一天登记 ≤3 个"（[services/group_order.py](services/group_order.py) `_born_is_late`）；保留 10-29 手工新建分区的行为，砍掉批量噪声 |
| 改名认领 | `_adopt_work_fingerprint`：同社团 + 同 size + 同 mtime 秒 + 旧文件已不在 + **候选唯一**才认领；`_move_work_row` 一并搬 `arrivals` |
| 写穿守卫 | 测试进程会把 `_state/library_snapshot.json` 写成临时库（11-11 23:57 曾写成 3 分区/6 部）；[services/boot_cache.py](services/boot_cache.py) `_temp_lib_writes_real_state` 直接拒写并留栈 |
| 体检脚本 | [scripts/check_sort_integrity.py](scripts/check_sort_integrity.py)（只读，15 项检查，`P0` 命中即退出码 1）新增 G10/G11（事件缺失 / 事件表为空） |

真库（2414 部 / 783 社团 / 746 记账）前后对比：

| 指标 | 之前 | 现在 |
|---|---:|---:|
| `added_at <= 0`（网页沉底） | 37 | 0 |
| 记账落后于事实（G4） | 5 社（最 47 天） | 0 |
| at 与 created_at 相等（G5） | 577 | 135 |
| 「最近入库」里不同的时间值 | 292 | 582 |
| 记账序 vs 真实入库序 Top-20 重合 | 18/20（个体漂移最大 698 位） | 19/20（最大 434 位，且只剩 3 个手工新建分区与南浜屋） |

验证：`pytest tests/ -q -p no:randomly` → **2333 passed**；面板已用新代码重启（746 社团），
`python scripts/check_sort_integrity.py` → **结论 OK（无 P0）**。改前备份
`backups/manual-20261112-001617-pre-arrivals.db`。语义说明见新文档 [docs/ordering.md](docs/ordering.md)。

## 2026-11-11 · 面板 3.7.2 / APP 3.8.0（未变）/ API 1 · 外部库阅读对齐主库流水线（页缓存 / 视频 Range / 清单 gzip）（WorkBuddy/DeepSeek-V4.1-Flash）

用户反馈：手机上读外部库明显不如主库顺。逐项对比后，服务端**单请求**其实一样快
（同页本地 9~25ms，与主库同量级），差的是"外部库这条路上少了几样主库早就有的东西"：

| 差距 | 后果 | 现在 |
|---|---|---|
| 没有内存页缓存 | 翻回去看 / 滚动模式来回看，每次都重新解压 zip | 复用 `_page_cache`（与 `/page` 同一条流水线），命中直接发字节 |
| webm 页整包进内存 | 没有 Range、播放器要等整个文件下完 | 落临时文件后 `send_file(conditional=True)`，可流式播放、可拖进度条 |
| 页名缓存满了整表清空（64 个包） | 连着看几个社团就反复重开包列目录 | 改成淘汰最旧一条，上限 256 |
| 清单 320 KB 裸 JSON | 手机上首屏要先下完才出封面墙 | 按需 gzip：**328,695 → 50,786 字节（6.5×）**，OkHttp/浏览器自动解压 |
| 封面解码无并发闸 | 滑封面墙时几十个请求抢 8 个工作线程，翻页排在后面 | `Semaphore(3)` 只挡"真要解码"的请求（命中磁盘缓存的几乎不耗 CPU） |
| 没有 `X-Img-Mode` 响应头 | 分不清手机拿的是原图还是低带宽图 | 与主库同名头，`orig` / `low` 可查 |

**同批数据修正**（走现有的「增补信息」流程，无代码改动）：N7747 那部作品的社团从
`N7747,ますく堂` 归位到 `ますく堂`，新名 `[無修正] [ますく堂 (いせぽん,Masco)] 壞壞時間
悪い子の時間 (碧藍檔案) [中国翻訳] [DL版].zip`，落在 `ますく堂\Masco,いせぽん\`；
`added_at` 保持 09-06，假社团 `N7747` 消失（社团 747→746、作品 2428→2427 ——
原来这部在合作社团的两个壳里各算一次）。

**验证**：`pytest tests/ -q` → 2321 passed（新增 3 项：第二次读命中页缓存不再解压、
`X-Img-Mode` 头、清单按需 gzip）；`quality_gate` 通过（430 文件）。
实测：`--compressed` 后清单 50,786 字节；35 张封面并发时单页请求不再被长时间堵住。

## 2026-11-11 · 面板 3.7.1 / APP 3.8.0（未变）/ API 1 · 修「搬目录把入库时间重置」导致社团跳到序列顶端（WorkBuddy/DeepSeek-V4.1-Flash）

用户报：N7747 社团突然排到首页最前，并指出「这部不是今天才导入的」。查证属实 ——
`backups/meta_20261109004212.db` 里它已经在库，`added_at` 是 2026-09-06，文件至今未被改写。

**根因（两层）**
1. **搬目录 → 入库时间被重置**：11-10 17:46 这部作品从 `ますく堂\` 归位到合作社团目录
   `N7747,ますく堂\`，**key 与 path 同时变化**。落库时 `_adopt_work_path` 只按 path 认领，
   两边都对不上 → 当新作品 INSERT，`added_at` 被盖成扫描那一刻（11-11 19:16）。
   该社团是首次出现，「最近入库」的种子直接取到这个新时间 → 顶到最前。
2. **浏览外部库会把排序记账写坏**（同一晚、我上一批引入）：`routes/extlib.py::_lib_root()`
   图省事调了 `app.get_library()`，它会触发 SWR 重扫并 `_index_save()` ——
   `_state/library_index.json`（每个社团的「最近入库」记账）被写成一条**测试库**的社团，
   747 个社团的记账等于清零。改成直接读 `CFG["root"]`；并把 `INDEX_FILE` 纳入 conftest 隔离
   （此前只隔离了 `SNAPSHOT_FILE`，任何触发扫描的用例都会写穿真实 `_state/`）。

**代码**（`services/db_sync.py`）
- 新增 `_adopt_work_name`：同名 + **旧文件已不在磁盘** + 候选唯一，三条同时成立才认领；
  与 `_adopt_work_path` 一起收进 `_adopt` 排序调用。认领走 `_move_work_row`，
  整行与派生表（进度/收藏/评分/作者/标签/FTS）一起迁，**`added_at` 原地不动**。

**数据修复**
- `scripts/repair_added_at.py`（新增，dry-run 默认，带 `--list-suspects`）：
  该作品 `added_at` 恢复成 1788704359（09-06 22:19，与备份一致）。
- 触发一次重扫重建记账：`index.groups` 747 条、`works` 缓存 2414、快照 root 回到 `D:\<文库根>`。
- 修复后榜首是 11-10 10:33 的「妄想體驗コミック@MTコミック」（真实最新入库），
  N7747 落回 09-06；社团 747 / 作品 2428 与修复前一致。

**验证**：`pytest tests/ -q` → 2318 passed（新增 4 项：搬目录保入库时间、同名副本不误认、
候选不唯一放弃认领、浏览外部库不写主库索引）；`quality_gate` 通过（430 文件，版本 3.7.1）。

## 2026-11-11 · 面板 3.7.0（未变）/ APP 3.8.0 / API 1 · APP 支持外部库：社团封面墙 → 作品封面墙 → 直接读（WorkBuddy/DeepSeek-V4.1-Flash）

用户要求②：手机也得能进外部库。此前 APP 里根本没有这个入口。

- **入口**：抽屉「📂 外部库」（与网页右上角同一个），只能联网用（`requireOnline`）。
- **两级封面墙**：社团卡（封面 + 「待导入 N」角标）→ 社团内作品卡（页数 / 「已在主库」角标，
  已入库的淡出）。点封面直接进阅读器；**长按**弹确认框（单部 / 整个社团两种文案）。
- **阅读源** `ExtLibSource`：实现现成的 `ReaderSource`，页与封面走 `/api/extlib/*`，
  `reportProgress` 空实现——**不记进度**（外部库没有 works 行，进度键会与主库同名作品撞车）。
  `Screen.Reader` 加 `ext=true` 分支，导航栈/返回手势照常。
- 新增 `ApiExtLib.kt`（6 个端点 + 封面/页 URL）、`ExtLibScreen.kt`（两屏 + 共用零件）、
  `StringsExtra20.kt`（17 键 × 7 语言，已登记进 `AppI18n.LAYERS`）。
- 顺手两处结构整理（都是行预算逼出来的）：`fmtJobBytes` → `FeaturesCommon.fmtBytesShort`
  （爬取任务条与外部库卡片共用一处定义）；`DrawerOnlineRows` 从 `MainActivity.kt` 搬到
  `AppBars.kt`（加外部库这一行让 MainActivity 有效代码行顶到 501 / 上限 500）。
- 版本：APP 3.7.146 → **3.8.0**（二档：新增功能），`versionCode` 26111180，
  包 `app_releases/Index-v3.8.0-26111180.apk`。

**验证**：`assembleDebug --offline` 通过；`pytest tests/ -q` → 2314 passed（含 F009 双端契约：
6 个新端点/字段两侧都在）；`quality_gate` 通过（429 文件）；`prune_android` 后 719 MB。
**未真机实测**：`adb devices` 为空（没接设备），本轮只过编译与静态契约，实机封面墙与
阅读手感待设备接回后补测。

## 2026-11-11 · 面板 3.7.0 / APP 3.7.146（未变）/ API 1 · 外部库改封面墙：可直接看封面、直接读，挑着导入（WorkBuddy/DeepSeek-V4.1-Flash）

用户两条要求：①外部库界面要像主库那样能看封面、能读；②APP 也要能进外部库。
这一批做**面板 + 网页**，APP 见下一条。

**原来长什么样**：一个可折叠目录树，每行只有文件名 + 「导入全部」按钮——想判断某部是什么，
只能先导入主库再看，进错了还得删。

**现在**（`#/extlib`，与主库同一套卡片语言）
- 一级：**社团封面墙**（`.circle-card`，封面 = 该社团最近改动的那部作品），角标是「待导入 N」；
- 二级：社团里的**作品封面墙**（`.card`，角标「N 页」/「已在主库」，已入库的自动淡出）；
- 点封面**直接读**（阅读器走 extlib 专用端点，不需要先导入）；长按 / 右键才谈导入
  ——菜单挂在 `ctxmenu.js`（那里末尾无条件 `ctxMenu.hide()`，放别处会被立刻收掉，实测过）；
- 页头有筛选框（社团/作品名即时过滤），「重新扫描」清掉本轮缓存重扫。

**后端**（`routes/extlib.py` 重写，6 端点）：`list` / `group`（带页数，只开这一组的包）/
`cover`（复用 `panel/images` 的缩略图磁盘缓存）/`pages` / `page`（远程中继时按需转小图）/
`import`。三件必须记住的事：
1. **路径守卫**：`group`/`work` 来自查询参数，只认单层名字（拒绝 `..`/斜杠/盘符），否则等于
   把整个磁盘交出去；
2. **不写元数据库、不记阅读进度**：外部库作品没有 works 行，进度键「社团/作品」会和主库同名
   作品撞车（`reportReading` 与 `/api/reading/state` 两处都跳过）；
3. `--safe-images` 测试模式下封面与页一律占位图（与 `/cover` 同口径，纪律 §4.8b）。

**i18n**：新增 28 个界面键 × 7 语言（外部库/待导入/已在主库/导入全部…），
`i18n_gap_report.py` 现在报「已接线 628 个，0 个查不到」。

**验证**：`pytest tests/ -q` → 2314 passed（新增 `tests/test_extlib.py` 13 项：结构/页数/封面
真字节/越界参数/测试模式/导入单部与整社团）；`quality_gate` 通过（429 文件）。
**实测**（`scripts/test_panel.py`，占位图，无头 Chrome 读 DOM 而非截图）：社团墙 280 张卡
（279 社团 + 未识别）· 858 部；`Angel Bless` 6 部 6 封面、页数角标 26 页；点封面进阅读器
`reader.ext=true / total=26 / 页地址 /api/extlib/page`；阅读前后 `readingHub` 键数 373→373
（进度确实没写）；右键出「阅读 / 导入主库」；筛选 6→1；返回回封面墙。

## 2026-11-11 · 面板 3.6.254（未变）/ APP 3.7.146（未变）/ API 1 · 工作区遗留的静默异常改为留痕（WorkBuddy/DeepSeek-V4.1-Flash）

上一批提交未落地，工作区里留着三处 `except: pass` 与一个超预算的一次性脚本，`quality_gate`
因此红了 8 项，**任何提交都会被 pre-commit 拦下**。这批只做"让闸门归零"，不含功能改动：

- `crawlers/work_source_log.py`（来源日志）与两个调用点（E 站 / N 站 `_fetch_zip`）：
  写盘失败由静默改为 `log.warning`。失败后果是"作品下载成功但少了 gid 记录"，
  用户看不见、事后也查不到，属于纪律 §4.4 的"业务失败不得静默"。
- `crawlers/crawl_{ehentai,nh_direct}.py` 各自补 `logging` 与模块级 `log`。
- `scripts/retitle_bilingual.py`（一次性改名脚本）：`main` 51 行 / cc 11 → 拆出
  `apply_one()`，行为不变（仍是 跳过/失败 计数 + 作废扫描索引）。
- `android/` 工具链 841 MB 超预算 → `scripts/prune_android.py --apply` 清掉与 compileSdk
  不匹配的 `platforms/android-37.2`（122 MB），现 719 MB。

**验证**：`pytest tests/ -q` → 2314 passed；`quality_gate` 通过（424 文件）。

## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.146 / API 1 · 修一级页跨页点击卡在中间页/中缝（WorkBuddy/DeepSeek-V4.1-Flash）

用户报：从喜爱页点底部胶囊回首页，会卡在中间的续读页或两页之间的缝里。

**成因**：state 与 pager 是**双向**回写的。旧实现用 `snapshotFlow { pager.currentPage }` 把
"pager 翻到哪页"写回 state；而程序跳页跨两页时（喜爱→书库要途经续读）pager 的页号会
途经中间页，于是 state 被改成续读；另一条 effect 又因为 `isScrollInProgress` / "已对齐"
跳过纠正，两条协程互相取消，最终停在续读页，或停在半页处。

**改法：单向数据流**（`Level1Pager.kt` / `GestureNav.levelSwipe`）
- state 只由三处改：点胶囊、二级页返回、**手势落定**（`onSettled`，在
  `animateScrollToPage` 之后回调）；
- pager 只做跟随者：idx 一变就滚过去，判据改成"页号 + 偏移"
  （`abs(currentPageOffsetFraction) < 0.01f`），停在缝里不会再被当成已对齐；
- 手势抢位那一帧用 `pager.scroll { }` 接管 mutator，掐掉可能仍在跑的程序跳页动画。

**真机 A/B（vivo V2405A，每条路径连点 3 次，抓帧比对三页基准的列剖面差）**
- 旧版 3.7.145：`书库→喜爱` 3 次里 **2 次坏**——#1 停在续读（差 0.58）、#2 停在缝里
  （续读 4.55 / 首页 15.85）、#3 压根没动；`喜爱→书库` 3 次正常。
- 新版 3.7.146：两条路径 **6/6 与目标页差 0.00**（精确落位）。
- 手势翻页（左右各两次）、连点 3 次、续读页爱心（🤍×2 + ❤×1）均正常。

**验证**：`pytest tests/ -q` → 2301 passed（新增"单向数据流"守卫：不许再出现
`snapshotFlow` 回写、对齐判据必须看偏移、回调必须排在动画之后）；
`quality_gate` 通过（420 文件）。APK `Index-v3.7.146-26110972.apk`。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.145 / API 1 · 顶栏全 App 统一 + 续读卡补爱心（WorkBuddy/DeepSeek-V4.1-Flash）

用户两条：①所有顶栏全部统一样式 ②续读页里的作品没有爱心。

**① 顶栏收成一条**（`AppBars.kt` 新增 `AppTopBarShell` / `PageTopBar`）
统一前同一个 App 里有四套：一级三屏 `barTint` 0.22 + 10/4 内边距 + 56dp 搜索药丸；
社团／画师／分区／收件箱／统计／下载六页**无底色** + 16/12 + 18sp 标题；本地书架 0.16 +
10/4；设置页不是顶栏。现在底色（`barTint` 默认 0.22 渐变）、内边距（10/4）、内容行高
（56dp）只在 `AppTopBarShell` 里定义一次，九处顶栏全部套壳；标题型页面用
`heightIn(min = 56.dp)` 与搜索药丸那条齐平。阅读器顶栏是沉浸浮层（自动隐藏），
不属于"页面顶栏"，保持原样。

**② 续读卡补爱心**：`ResumeCard` 末行改为"读到 n 页 + 🤍/❤"，与社团／画师／首页卡片
同一套 `FavHeart` 规格（`pointerInput` 不吃 48dp 强制触控），key 用 `group/work`；
点爱心只切收藏、不触发卡片导航。

**验证**：`pytest tests/ -q` → 2300 passed（新增 2 条：顶栏统一外壳、续读卡爱心）；
`quality_gate` 通过（420 文件）。APK `Index-v3.7.145-26110970.apk`。
**真机未复验**：装包时 USB 设备掉线（`adb devices` 为空），本轮只过了静态断言与编译，
顶栏齐平与爱心的实机效果待设备接回后补测。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.144 / API 1 · 一级顶栏统一成一条（高度取 4dp，颜色取首页 0.22）（WorkBuddy/DeepSeek-V4.1-Flash）

用户报「首页和其他一级页的顶栏宽度/上下长度不一致，首页更宽」——**属实，而且是老账**：
3.7.142 之前的两个独立实现本来就不同（首页 8dp 内边距 + `barTint` 0.22，续读/喜爱 4dp +
0.16）。各自在单页里都自洽，3.7.142 把它们合并成 `Level1TopBar` 后并排放在同一个 pager
上，差异才显形；我合并时按"逐字照抄"保留了分叉，等于把老账带进了新结构。

用户裁定：**尺寸按其他一级页（4dp），颜色统一用首页（0.22）**。

- `padding(horizontal = 10.dp, vertical = 4.dp)` 写死，删掉 `if (home) 8.dp` 分支；
- 底色一条：`barTint(ACCENT_TINT)` / `barTint(ACCENT2_TINT)`（默认 0.22），删掉 0.16 分支；
- 二级页的 `RegionSearchBar`（本地书架等）不动，仍是 4dp + 0.16。

**真机验收**：三屏顶栏逐项量过、完全重合——🔍 x=84..141、搜索文字起点 x=141、
📮 x=917..1057、⋯ x=1106..1177，y 全部 203..287（改前首页是 217..301，另外两屏 203..287）；
`x=10 / 630 / 1250` 三点采样底色三屏全等 (66,28,77) / (27,20,49) / (51,36,80)。

**验证**：`pytest tests/ -q` → 2298 passed（顶栏一致性断言重写：守 4dp、守 0.22、
禁止 `if (home)` 分叉）；`quality_gate` 通过（420 文件）。APK `Index-v3.7.144-26110963.apk`。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.143 / API 1 · 修首页顶栏被写成满浓度主色（WorkBuddy/DeepSeek-V4.1-Flash）

用户报「首页上方搜索栏颜色忽然变了、规格也稍有不同」。查证：**是 3.7.142 的错**。

**原因**：需求③把首页搜索栏换成共用 `Level1TopBar` 时，底色写成
`barTint(色, if (home) 1f else 0.16f)`。而 `barTint(color, ratio = 0.22f)` 的默认浓度是
**0.22**，`1f` 是**满浓度主色**——顶栏从"22% 主色压进深底的淡紫实色带"变成亮粉紫实心
（左端色值 0.22 时 (72,25,80)，1f 时 (255,61,242)）。续读/喜爱传的 0.16 与原值一致，
所以只有首页那一屏变了。

**改法**：底色逐字照抄两个旧实现、不再"统一参数"——首页 `barTint(ACCENT_TINT)`（默认
0.22），续读/喜爱 `barTint(ACCENT_TINT, 0.16f)`。补回归测试守住三种浓度、禁止再出现 `1f`。

**规格：量过，没变**。`uiautomator` 与 3.7.140 的记录逐项对齐：🔍 x=84..141、搜索文字
x=141..772、📮 x=917..1057、⋯ x=1106..1177，y 全为 217..301（药丸 175..343）——与旧版
逐字相同；padding（8dp / 10dp）、药丸（20 圆角 + CARD_BG2 + 14/9 内边距）、图标顺序都
未动。观感差异来自亮底改变了药丸与底色的对比关系。

**验证**：真机采样顶栏渐变 左端 (66,28,77) → 右端 (51,36,80)，与 barTint(0.22) 理论值
(72,25,80)→(54,35,83) 相符（改前会是 (255,61,242)）；`pytest tests/ -q` → 2298 passed；
`quality_gate` 通过（420 文件）。APK `Index-v3.7.143-26110962.apk`。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.142 / API 1 · 一级三屏改跟手翻页 + 搜索栏固定 + 倾斜容差放宽（WorkBuddy/DeepSeek-V4.1-Flash）

三条用户需求：①加大横向翻页的手势倾斜容差 ②动效要"微信那种翻页"而非落位淡入
③切一级界面时搜索栏不该跟着切，描述可以换。

**② 跟手翻页**（新增 `Level1Pager.kt`，`GestureNav.levelSwipe` 重写）
- 一级三屏改用 `HorizontalPager`：拖动时两页并排移动；松手由 `animateScrollToPage`
  落位——甩过速度阈值按方向、拖过半按位移、都不够就回弹。3.7.141 的 `TabFx` 随之删除。
- pager 关掉 `userScrollEnabled`：它自带的 scrollable 与内层竖向列表是同尺寸 slop 赛跑，
  斜滑必被列表先抢走；改由 `levelSwipe` 判横向意图、`dispatchRawDelta` 喂位移给 pager。

**① 倾斜容差**：`|dx| > |dy| * 1.2` → `> |dy| * 0.6`（常量 `SwipeNav.TILT`）。
抢位仍 14dp、让路仍排在抢位之前（子层先消费就放弃），推荐区横滚／品牌卡／竖滚不受影响。

**③ 搜索栏固定**（`RegionSearchBar.kt` 的 `Level1TopBar`）
- 顶栏搬出 pager，只随 tab 换占位描述；页内三条搜索栏（`HomeSearchBar` /
  `ResumeTopBar` / `FavoritesTopBar`）删除，搜索词统一到文件级 `q`，
  命中计数由各屏写回 `level1Counters`（顶栏拿不到屏内数据）。
- 切页时清词（`level1ClearSearch`）：否则首页搜完切到续读，续读会被过滤空。
- 📮 的出现/消失仍走 3.7.123 的 `ToolbarSlot`（fadeIn + expandHorizontally），未另造动效。

**真机验收（vivo V2405A / 1260×2800）**：斜滑 dy=80 能翻；四向逐格可切；本地模式只有
两页、末页再滑回弹；短拖 60px 回弹、260px/90ms 甩动翻页、400px/400ms 过半翻页；
推荐区横滑／网格竖滚／品牌卡横滑／二级页横滑均不翻页。拖动中途连抓 6 帧：接缝
130→240px 单调推移、拼接误差 4.0（纯首页 12.9）＝两页并排跟手；同批帧顶栏区与首页帧
差 0.00、与续读帧差 39.65＝顶栏确实没跟着动。（抓帧只算像素统计，未看图。）

**验证**：`pytest tests/ -q` → 2297 passed（手势 6 条重写、2 条结构断言跟进；TILT 回退
1.2 与删 `dispatchRawDelta` 两个变异均被杀灭）；`quality_gate` 通过（420 文件）；
APK `Index-v3.7.142-26110961.apk`。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.141 / API 1 · 修中央横滑真机失效 + 配套切页动效（WorkBuddy/DeepSeek-V4.1-Flash）

用户报「中央手势没能生效」，并要求切页配滑动动效。

**根因（真机日志，不是推测）**：3.7.140 的判据是"子层消费过就放弃"。竖向 `LazyGrid`
的 touch slop 约 8dp，远早于 48dp 判位阈值——拇指带一点上下抖动，网格先把手势抢走并
consume，父层再没机会。设备内日志显示同一手势压在网格空白处 `taken=false`（能切页）、
压在卡片/推荐行上第 1 个 MOVE 就 `taken=true`，于是"大多数地方滑不动"。

**改法：抢位 → 判位两级**（`GestureNav.levelSwipe`）
- 抢位 14dp：横向占优且过 14dp 就先 `consume()`，竖向滚动因此起不来；判位仍 48dp。
- 让路仍优先：`isConsumed` 判定排在抢位之前，推荐区 `LazyRow`／卡片里的
  `horizontalScroll` 行（slop 8dp < 14dp）照旧先消费、"避开推荐区"的边界不变。
- 二级页、抽屉打开时不抢也不判（`canClaim` / `tabTarget` 各卡一次）。

**动效 `TabFx`**：松手那一帧把新内容挪到滑动方向另一侧（32% 屏宽、alpha 0.4），
260ms 滑回原位、220ms 淡入；左滑下一屏从右进，右滑上一屏从左进。位移与透明度只在
`graphicsLayer` 的 lambda 里读，逐帧零重组（换页那帧有 ~120ms 大重组，重组里驱动动画会冻住）。

**真机验收（vivo V2405A / 1260×2800）**：书库⇄续读⇄喜爱 四向逐格可切；带 dy=60 的
斜滑也能切（旧版必失败）；推荐区横滑只滚行、网格竖滚只滚列表、品牌卡横滑只切模式，
三者都不切页；二级页内横滑不切页。动效：动画放慢 10 倍后连抓 8 帧，搜索框峰位
465→444→407→374→落位 272、亮度 96→122，确认"从右滑入 + 淡入"在跑
（抓帧只算像素统计，未看图）。

**验证**：`pytest tests/ -q` → 2295 passed（新增 4 条手势/动效断言，两条变异均被杀灭）；
`quality_gate` 通过（419 文件 / 7 项债务）；`prune_android --apply` 后 719 MB。
APK `Index-v3.7.141-26110956.apk`（versionCode 26110956 > 上版 26110950，可覆盖安装）。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.140 / API 1 · 一级界面横滑切换 + 排序改胶囊（触控类需求归 APP）（WorkBuddy/DeepSeek-V4.1-Flash）

两个需求：一级界面中间左右滑动切换（避开推荐区）、排序依据改胶囊切换式。

**先纠正一次误判**：我第一版把这两条做进了网页端（新增 `static/js/swipe.js` + 改
`core.js`/`home.js`/`style.css`，共 8 个文件），用户判「判断完全错误，这个改动纯粹是
针对 APP 的」——整批回滚，重做在 Compose 侧。判断依据不能只看"网页里有没有现成结构"，
要看"滑动/触控"这个动作属于哪一端。已写进纪律 §4.6：**涉及触控的设计一律按 APP 改动处理**。

### APP · 一级界面横滑切换（`GestureNav.kt` 的 `Modifier.levelSwipe`）

书库 ⇄ 续读 ⇄ 喜爱，左滑下一屏、右滑上一屏，到边界不循环；挂在 `AppContent` 内容层。

- **只在三屏生效**：二级页各有各的横向含义（阅读器翻页等），`navStack` 深于一级时不接管——
  否则从二级页横滑会丢掉返回栈。
- **子层消费就让路**：首页推荐区是 `LazyRow`、网格是竖向 `LazyGrid`，它们消费手势后
  `isConsumed` 为真即放弃。**"避开推荐区"就是这么实现的**——按坐标猜区域在深色/横屏/
  不同 DPI 下都会错，而"谁消费了谁优先"是 Compose 自己的规则。
- **竖直优先**：`|dx|` 不到 `|dy|` 的 1.2 倍不算水平意图；阈值 48dp（与本文件抽屉手势同规格）。
- 本地模式没有「喜爱」格（3.7.119），滑动序列同步收缩，不会滑进一个没有数据的页面。
- 历史说明：3.6.152 曾把整屏中央横滑全删（用户当时说"不实用"）。这次范围窄得多——
  只在一级三屏之间，且这三屏本来就有底部胶囊在并列，滑动是同一件事的第二种输入方式。

### APP · 排序条改胶囊切换（`AppBars.kt` 的 `SortBar`）

社团 / 分区 / 作品列表三处共用 `SortBar`，**改一处全生效**。

- 旧形态是"一排各自独立的圆角按钮"：每格自带边框与底色，看着像一串可点链接，而不是
  "同一组的几档"。现在是一个凹槽 + `ACCENT2` 滑动指示器 + spring 回弹，
  规格照抄喜爱页层级胶囊 / 底部功能栏（999 圆角、36dp 格高、`DampingRatioMediumBouncy`）。
- 保留两条既有约束：档位行仍可横滑（4 档 + 长译文在窄屏会溢出）；
  **方向键固定在右侧不跟着滚**（3.7.41 用户明确要求）。
- 格宽固定 72dp：指示器靠 `offset` 平移，宽度不一就没法用同一个位移表达。

### 构建 · versionCode 改单调递增

上一版产物是 `26110949`——"49 时"不存在，说明它不是 `yyMMddHH` 公式的产物。
按公式算出的 `26110920` **小于**它，Android 会当降级、**拒绝覆盖安装**，
用户表现就是"点了更新没反应"。现在取"时间码"与"`app_releases` 里已有 APK 最大
versionCode + 1"的较大者：时间码正常时就是时间码，一旦出现异常大值就沿它继续递增、不再回落。

### 顺带清理

- 删除 `panel/safecover.py`：内测模式改纯本机（3.7.130）时删光了调用点，只剩文件。
- 从 `config.json` 移除已无读者的 `"safe_covers"`（`config.example.json` 里也没有）。

### 验证

- `pytest tests/ -q` → 2291 passed；`quality_gate` 通过（419 文件 / 7 项债务）。
- `assembleDebug --offline` 成功；APK `Index-v3.7.140-26110950.apk`
  （versionCode **26110950 > 上版 26110949**，可覆盖安装）。
- **未上真机**（本机无模拟器/真机）：横滑阈值、胶囊观感、spring 手感需实机确认。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.139（未变）/ API 1 · 补齐近期功能的配套测试：喜爱四层卡片载荷 + 只剩压缩包契约（WorkBuddy/DeepSeek-V4.1-Flash）

近几版功能更新（3.7.133 喜爱四层级 / 3.7.138 作品卡带真实标签 / 3.7.139 只剩压缩包）
各自带了实现，测试只跟上了一部分。这一版**只加测试，面板与 APP 代码零改动**，故不升版本。

**先扫描再补**：99 个端点在 `tests/` 里都有路径引用（端点级零空白），但**函数级有空洞**——
`list_works` / `list_circles` / `list_originals` / `fav_list` / `fav_count_all` 在测试里
一次都没被调用过；`services/scan.py` 那条"散图目录不再算作品"的新契约也没有任何断言。

**`tests/test_favorites_layers.py`（7 条）**
- 作品卡带 `personals` / `originals`——3.7.138 改的就是这两个字段，漂了双端就"有卡片、无标签"；
- `total` 与 `items` 的契约：作品被删后喜爱记录仍在，`len(items) < total` 是正常态不是 bug；
- 社团层 `count`=作品数、`sub`="社团"；同人层 `count`=分区作品数、`sub`="同人分区"；
- 未知 kind 返回空，不兜别的层；`fav_count_all` = favorites 三级 + follows 画师级；
- 四层混存、key 空间重叠（"社团甲"既是社团名又是分区名）也不串味。

**`tests/test_archive_only.py`（5 条）**
- 只放散图的目录不产作品、社团目录下散图也不算作品；
- 压缩包埋在多层子目录里仍算作品（"不产作品"≠"不递归"）；
- `make_work` 签名没有 `kind`（结构守卫：恢复它就等于恢复两套形态分叉）；
- 对外 `kind` 只有 archive 一种。

**用变异验证判据不是空转**（两条都杀灭）：删掉 `list_works` 的 personals/originals →
喜爱卡测试失败；让 `_works_from_subdirs` 重新产出目录作品 → 压缩包契约 2 条失败。

**发现两处功能移除后的残留（未动，供裁决）**：`panel/safecover.py` 已零引用
（内测模式改纯本机后调用点全删、文件留下）；`config.json` 里仍有 `"safe_covers"`，
服务端已不读它（`config.example.json` 已无此键）。

**验证**：`pytest tests/ -q` → 2291 passed；`quality_gate` 通过（419 文件 / 7 项债务）。


## 2026-11-09 · 面板 3.6.254（未变）/ APP 3.7.139 / API 1 · 全面放弃文件夹作品：只剩压缩包（WorkBuddy/DeepSeek-V4.1-Flash）

* 用户裁决：文库全面只支持压缩包，文件夹作品退役；今后进收件箱的文件夹也自动转 zip。
* 扫描层（services/scan.py）：`make_work` 去掉 kind 参数，`_prepare_folder` /
  `_works_from_subdirs` 的"含图即作品"分支删除；目录只当容器往下找压缩包。
  `work_mtime` / `_pick_cover` / `_cached_size` 一并收成压缩包单一路径。
* 读取层：`page_source` 删 {"p":…} 散图分支；封面 `cover_payload` 删 "file" 源；
  音频与 LRC 删 os.walk 目录分支 —— 页面/封面/音频三类描述的形态收敛为
  {"z"/"r": 包路径, "n": 包内页名} 与 ("zip"/"rar", 包, 条目)。
* 收件箱（services/inbox.py）：新增 `_inbox_zip_dirs` / `_zip_inbox_dir`，
  同步时把一级目录打包成 `<目录名>.zip` 再删除原目录（打包失败保留原目录并记错误，
  空目录不产出空包）；伪作品 kind 恒为 archive。
* 导出/搬移/改名/删除首页图/打开器：所有 kind 分叉删除（manifest 一律 downloadable，
  delete-cover 改按扩展名判 .zip/.cbz）。
* APP：`DownloadManager` 与 `ShelfScreen` 的"文件夹作品不可导出"分支删除，
  孤儿文案同步移除。
* 测试：删除 20 个只测 folder 的用例（音频/封面/媒体路由/路径守卫等），
  夹具从散图目录改为压缩包；新增收件箱「目录转 zip」「空目录不打包」两条。
* 验证：pytest 全绿 + quality_gate 通过；assembleDebug --offline 通过并派发
  APK 3.7.139。未上真机（本机无模拟器/真机）。


## 2026-11-09 · 面板 3.6.254 / APP 3.7.138 / API 1 · 喜爱卡去层级标签：作品卡带真实标签（GLM-5.3-Flash）

* 用户裁决②：喜爱区卡片无需带（社团/画师/同人/作品）这类层级标签，但作品该有的
  标签还是得有。
* 服务端：list_works 载荷补 personals（meta.authors_of）与 originals（meta.originals_of）
  ——纯新增字段不升 API 级；面板轴 3.6.253 → 3.6.254（VERSION/app.py/index.html ?v=
  三处同步）。
* APP：FavCard 撤"🏷 层级"行；作品级新增 FavWorkTags 一行滑轨（🏢 所属社团 +
  👤 合作画师 + 🎴 原作，随有随显、chip 可点跳转，与 WorkHitCard 同规格）；其余
  层级标题下直接接末行（计数/爱心）。
* 验证：pytest 2300 项全绿 + quality_gate 通过（契约闸门词汇表含新字段，无 F009
  漂移）；本轮按用户要求未上真机（如实标注）。

## 2026-11-09 · 面板 3.6.253（未变）/ APP 3.7.138 / API 1 · 喜爱页原路返回：层级/快照/搜索词挂状态层（GLM-5.3-Flash）

* 用户报"喜爱区内没能实现原路返回"：FavoritesScreen 的层级/列表/搜索词是页面局部
  remember，而 AppScreenHost 按 navStack 顶屏单渲染——进画师/社团/阅读器后喜爱页
  离屏即丢，返回时回到作品层顶部（gridState 虽持久但内容已换层，滚动跟着错位）。
* 修复：favoritesLevel/favoritesSnap/favoritesQuery 挂 AppState（3.7.124 收件箱
  inboxSnap 同款）；返回重进时快照占位 + 后台刷新、不闪加载态；只有切层才清快照
  并回顶。刷新失败保留旧快照 + toast 报错（复用既有 key「加载失败：%1」，compose
  坑 #6：不得把旧数据覆写成空列表）；首次/切层失败才走空态报错。
* 验证：pytest 2300 项全绿 + quality_gate 通过；本轮按用户要求未上真机（如实标注）。

## 2026-11-09 · 面板 3.6.253（未变）/ APP 3.7.137 / API 1 · 喜爱页动效修复：胶囊 spring 真正播放 + 取消喜爱卡片当场离场（GLM-5.3-Flash）

* 用户报"喜爱界面动效丢失"。根因：四格胶囊的 spring 指示器**从未真正播放过**——
  切层时 items 置 null 使网格分支↔空态分支翻转，header（含胶囊）组合槽位销毁
  重建，animateDpAsState 重新挂载直接跳到目标值。修复：FavoritesGrid 重构为单一
  常驻 LazyVerticalGrid，加载/错误/空态都是跨满 item（顺带兑现 compose 坑清单
  #6"不许先清空再等数据"），header 槽位稳定 → 指示器随切层真实滑动画 spring。
* 胶囊规格对齐 BottomCapsule：格宽 64→76dp、格高 32→36dp（"样式照抄底部功能栏"
  但尺寸没照抄，用户报"规格不统一"）。
* 取消喜爱交互补全：点末行爱心后卡片**当场离场**、标题/搜索栏计数同步（shown 由
  FavoritesScreen 单点计算：搜索过滤 + hub 乐观键集过滤，键集未加载时不过滤防误清）
  ——此前要手动下拉刷新才消失、计数也不动。清理死链 onUnfav（3.7.136 删"❤ 取消
  喜爱"文字行后参数已无人调用，且带静默吞异常）。
* 修复 FavoritesHub.toggle 失败回滚：`keys = keys` 同引用赋值不触发重组（结构
  相等策略），爱心会卡在乐观翻转后的错误状态——改为 `keys.toMap()` 新实例。
* 切层后回顶（onLevel 回调里 scrollToItem(0)，不放 LaunchedEffect——重进页面会
  清掉持久化滚动位置）。
* 验证：pytest 2300 项全绿 + quality_gate 通过；真机（vivo）UI 几何探针实测（uiautomator
  dump，不截图）：胶囊格距 266px=76dp、加载/空态在网格内渲染、作品级全链路
  加喜爱→落库→卡片+计数→点爱心→卡片离场+计数归 0+空态→服务端清空，净数据
  变化为零；spring 滑动为帧间动效，静态探针无法取证，结构成因已消除（如实标注）。

## 2026-11-09 · 面板 3.6.253（未变）/ APP 3.7.137 / API 1 · 作品卡统一规格收尾：上批遗留 5 处差异清偿（GLM-5.3-Flash）

* 用户指出上一窗口"统一作品卡片规格"未完成。盘点全部 8 类卡片后清偿 5 处遗留：
  ① 社团页作品卡——标题 11sp→12sp、末行（左页数/右爱心）从标签行**之前**归位到
  末尾、删掉末尾重复的一行"页数"，标签合并一行滑轨（画师+原作）；
  ② 首页社团卡——爱心从封面右下挪回文本区末行（3.7.134 全卡片挪位漏了这一处）；
  ③ 首页内联搜索作品卡——补末行（左页数/右爱心），社团 chip 色 MUTED→ACCENT2；
  ④ 搜索页作品卡——社团标签由纯文本改为可点 chip 跳社团页（接线 onOpenCircle）
  并补末行，全卡片里此前唯一没有末行的作品卡；⑤ 每日推荐卡标题 11sp→12sp。
* 搜索/标签/原作分区作品卡（WorkHitCard）的标签由"社团独占一行 + 画师/原作一行"
  合并为**一行滑轨**；全部 tag chip 内边距归一 8/2（含 WorkOriginalsRow 公共组件）。
* 验证：pytest 2300 项全绿 + quality_gate 通过；真机（vivo）UI 几何探针实测
  （uiautomator dump，不截图）：每日推荐卡与喜爱页画师卡均为"标题/标签行/末行
  左计数+右爱心"结构，爱心节点未再横溢卡片。

## 2026-11-09 · 面板 3.6.253（未变）/ APP 3.7.136 / API 1 · 喜爱卡统一规格 + 同人分区社团标签修复（GLM-5.3-Flash）

* 真机在线迭代（UI 探针实测驱动）：① 爱心 tap 无反应确诊——Material3 给 clickable
  强制 48dp 最小触控目标（本机 density 3.5 → 168×168px），爱心节点被撑到盖住整行、
  横溢出卡片压到邻卡（正是用户看到的"文本区严重移位"）。改用 pointerInput
  手势绕开强制约束后，爱心节点缩到 45×84px；真机点爱心全链路验证：❤ 点亮 →
  服务端 /api/favorites 同步 → 再点复原 → 服务端移除。
* ② 标签行"挤到第二行/被省略"——三处卡片的画师/原作标签行加 horizontalScroll
  滑轨（SortBar 同款模式），挤不下时横滑不再折行。
* ③ 原作分区作品卡社团标签此前是纯文本（点了没反应、样式不统一）→ 改为可点 chip
  跳社团页，样式与画师/原作标签一致（WorkHitCard/WorksHitGrid/TagWorksBody 链路
  补 onOpenCircle 形参）。
* ④ 喜爱页 FavCard 同步统一规格：标题 ≤2 行 + 层级标签行 + 末行（左计数/右爱心，
  点爱心即取消）；加载失败不再静默吞掉——错误显示在空态区（纪律 §4.4）。
* 验证：pytest 2300 项全绿 + quality_gate 通过；真机装机实测四层喜爱页/爱心全链路
  正常；`assembleDebug --offline -Pvc=26110826` 通过并派发（versionCode 必须高于
  同日的 26110825——先前 26110824 曾低于已派发值，已按单调递增重出）。

## 2026-11-09 · 面板 3.6.253（未变）/ APP 3.7.136 / API 1 · 喜爱卡统一规格 + 同人分区社团标签修复（GLM-5.3-Flash）

* 用户真机反馈四条：① 切到画师分区（有作品时）顶部功能键/标题移位——待真机连回
  复现定位（3.7.134 的卡片文本行改动只影响卡内布局，顶部区域的代码路径未变，
  如实标注"未定位"）；② 社团分区卡片未改 + 画师/同人的"· N"行严重移位 + 擅自
  加文本——本批统一规格后一并消除；③ **卡片文本区统一规格**（全卡片 8 类）：
  标题 ≤2 行 + 一行标签（画师/原作 chip）+ 末行（左页数或部数 / 右**同字号**
  素面爱心 10sp，去圆底）；④ 同人分区作品卡的社团标签此前是纯文本（点了没反应
  且样式不统一）→ 改为可点 chip 跳社团页，样式与画师/原作标签一致。
* 喜爱页 FavCard 同步统一规格：标题 ≤2 行 + 层级标签行 + 末行（左计数/右爱心，
  点爱心即取消）——删除"❤ 取消喜爱"文字行与"· %2"层级后缀。
* 验证：pytest 2300 项全绿 + quality_gate 通过（android 预算 720MB 内）；
  `assembleDebug --offline -Pvc=26110824` 通过并派发。真机未连，未复测（如实标注）。

## 2026-11-08 · 面板 3.6.253（未变）/ APP 3.7.134 / API 1 · 喜爱页胶囊改切换式 + 爱心归位文本区 + 升版三档纪律（GLM-5.3-Flash）

* 用户真机实测三条反馈：① 单循环胶囊太丑——改**四格分段胶囊**（底部功能栏同款交互：
  四格并排、点亮格 ACCENT2 滑色 + spring 回弹，样式照抄 BottomCapsule）；② "以前的喜爱
  画师去哪了"——数据没丢：画师级仍读 follows 表，3.7.133 烟测时 14 位在列；**面板未
  重启到 3.6.253** 时 /api/favorites/list 不存在 → 喜爱页空。重启面板即恢复；
  ③ 爱心位置：全部卡片的小爱心从封面区挪到**文本区右下**（卡片文本行末尾对齐，
  7 处：首页三类卡/社团页/画师页/每日推荐/搜索与原作分区作品卡）。
* **升版纪律**（用户定稿写入 `docs/engineering-discipline.md` §3.5）：三档规则——
  新架构升第一位（本地库系统属此）、新增小功能升第二位（特效属此）、修复优化升
  第三位（本批属此）；面板轴与 APP 轴独立判档，versionCode 不受影响。
* 验证：pytest 2300 项全绿 + quality_gate 通过；`assembleDebug --offline
  -Pvc=26110821` 通过并派发。真机中途断开，未复测（如实标注）。

## 2026-11-08 · 面板 3.6.251（未变）/ APP 3.7.132 / API 1 · 换页动效真机迭代二：滑距修复 + 镶边渐变扩面（GLM-5.3-Flash）

* 用户真机实测反馈两条：① 分区滑出一半就消失、新分区从半程冒出——**滑距 bug**：
  每条目位移基准误用条目自身宽度（~一张卡），改为网格全宽（onSizeChanged 采集）；
  ② "取消渐变太可惜"——按裁决把 TINT 镶边渐变的覆盖面扩大：**排序条、每日推荐、
  顶栏搜索条、英雄卡、底部胶囊**全部逐帧连续变色；唯一瞬切的是滑动中的网格卡片
  内部徽标（卡片滑动中根本注意不到，而它们是全树逐帧重组的大头）。
* 真机 atrace 复测（同协议）：全屏 ACCENT 渐变（上一迭代实验）过渡期 >22.2ms 帧
  15~18 个、animation 每帧 36~67ms；扩面 TINT 后 >22.2ms 仅 2 个（唯一大帧仍是
  藏在滑空区的内容换血帧 106~139ms），其余超预算帧都在 11~22ms 轻度区间。
* 验证：pytest 2322 项全绿 + quality_gate 通过 + i18n 缺口 0；真机装机实测切换正常；
  `assembleDebug --offline -Pvc=26110815` 通过并派发。

## 2026-11-08 · 面板 3.6.251（未变）/ APP 3.7.131 / API 1 · 真机实测驱动：切模式卡顿治理（GLM-5.3-Flash）

* 用户报"动效明显卡顿"并提供真机（vivo V2405A，90Hz/帧预算 11.1ms）。atrace 实测
  （gfxinfo 在该 ROM 恒报 0，改用 systrace 手工配对 doFrame）定位两个卡顿源：
  ① **颜色渐变期整树逐帧重组**——切模式后 ~800ms 内连续帧 30~111ms（>22ms 9 帧）；
  ② **内容换血帧 ~120ms**（未追踪的整页重组 + 首次 measure/draw）落在滑入动画开头，
  把动画整体冻住。
* 修法：① 拆色对——内容侧 ACCENT 瞬切（滑入动画遮住换血），镶边（顶栏/英雄卡/胶囊等
  个位数读取点）走新增的 `ACCENT_TINT/ACCENT2_TINT` 逐帧渐变，每帧重组 <2ms；
  ② **两段式换页**（`HomeFx.transition`）：旧内容先 180ms 滑出（纯 graphicsLayer，零重组）
  → 换血帧落在已滑空的区域 → 新内容 450ms 滑入——全程有运动，冻结无人看见；
  ③ `sortCircles` remember 缓存（745 社团不再随任何重组重排）。
* 实测对比（同一真机同一协议）：>22.2ms 重帧 9 → 2，最大 111 → 106ms 且唯一大帧
  落在滑空区；>11.1ms 帧余 ~25/次，集中在 11~22ms（手势拖拽的 Compose 基线成本，
  A/B 验证与镶边渐变无关）。
* 验证：pytest 2322 项全绿 + quality_gate 通过；真机装机实测模式切换功能正常、无崩溃；
  `assembleDebug --offline -Pvc=26110811` 通过并派发。

## 2026-11-08 · 面板 3.6.251 / APP 3.7.130 / API 1 · 内测模式改纯本机，服务端机制整体移除（GLM-5.3-Flash）

* 用户裁决：内测模式"完全基于服务端进程的设计没必要"，改为**完全本地式**——开关与封面
  替换都在各自客户端完成，双实例回滚隐患从根上消失（3.6.250 的 save_config 防互踩补丁
  随机制一并移除）。
* APP：开关落本机 SharedPreferences（启动时装载）；Coil 加载器装 `SafeCoverInterceptor`
  （`/cover`、探针封面、本机 `covers/` 快照三类请求一律改取内置占位图
  `safe_cover_placeholder`，逐请求读开关、零漏点）；`coverUrl` 不再拼 `&sc=1`；
  抽屉开关不再按模式隐去——**本地模式同样可用**（连本机封面快照一起盖）。
* 网页：开关落 localStorage（`djc_safe_covers`），`coverUrl/safeCoverUrl` 打开时直接回
  `/static/img/placeholder.png`——真实封面字节不进浏览器；切换不再打 `/api/config`。
* 服务端移除：`panel/safecover.py` 整个模块、`/cover` 与探针封面的替换钩子、
  config 的 `safe_covers` 键（默认值/白名单/归一函数/`config_payload` 三个字段/
  `_apply_safe_covers` 开关）。`--safe-images` 测试模式不受影响（占位图路径改为
  各路由自持）。存量 config.json 里的旧键在下次保存时自然消失。
* 验证：pytest 2322 项全绿（移除 `test_safe_covers*` 两文件及各守卫文件的机制测试，
  其余全部通过）+ quality_gate 通过 + i18n 缺口 0；`assembleDebug --offline
  -Pvc=26110804` 通过并派发。未真机实测（如实标注）。

## 2026-11-08 · 面板 3.6.250 / APP 3.7.129（未变）/ API 1 · 内测模式开关被双实例写回冲掉（GLM-5.3-Flash）

* 报障：手机端内测模式失效。排查：APP 开关链路（抽屉 → POST /api/config scope=app →
  `/cover` 按 X-Client 换图）完好，`config.json` 里 `safe_covers.app` 却是 False——
  根因是 **8765/8766 两个面板进程共享同一份 config.json、各持内存 CFG**：手机把 app
  端切开后，另一实例随后任何一次"整份写回"（设置保存/词条落库等）都带着自己的旧值，
  把开关悄悄冲掉。
* 修法（common.py）：`_SAFE_COVERS_DIRTY` 脏标记，只有 `_apply_safe_covers`（唯一
  写入点）置脏；`save_config` 在**非脏**时写盘前现读盘上 `safe_covers` 并值——另一
  实例的切换不再被回滚，本进程主动切换（脏）照常以内存为准，落盘后复位。
  曾试过"内存 == 启动快照则采用盘值"的等值判定，被
  `test_toggle_via_config_post` 当场证伪（切回启动值会被误判为没动过），弃用。
* 线上即时修复：两个运行中实例都经 API 把 app 端切回 True 并核验落盘
  （`{web: false, app: true}`）；手机端重开 APP 或开一次抽屉即恢复占位封面。
* 验证：pytest 2351 项全绿（新增双实例防互踩回归：未动过的保存尊重盘上现值、
  主动切换照常生效）+ quality_gate 通过。

## 2026-11-08 · 面板 3.6.249（未变）/ APP 3.7.129 / API 1 · 每日推荐滑入改「隐形线」式（GLM-5.3-Flash）

* 用户反馈：3.7.128 的推荐行上下滑入是**整行浮移**，滑入途中会压住英雄区/下方卡片。
* 改法：外层加 `clipToBounds` 把行槽位当裁剪框——内容在槽位内平移，越过槽位边界的
  部分被裁掉，卡片只有越过那条"隐形线"才逐渐显露；位移仍是 graphicsLayer 绘制层，
  零重组调度不变。
* 验证：pytest 2350 项全绿 + quality_gate 通过；`assembleDebug --offline
  -Pvc=26110802` 通过并派发。未真机实测（如实标注）。

## 2026-11-08 · 面板 3.6.249（未变）/ APP 3.7.128 / API 1 · 首页内容切换动效 + 动画零重组（GLM-5.3-Flash）

* 需求①：切模式时首页下方内容不再原地弹出——**分区流左右滑入**（进本地从右、回联网
  从左，与英雄卡滑动同向）、**每日推荐行上下滑入**（进本地从下、回联网从上），450ms
  FastOutSlowIn。调度器 `HomeFx`：`setLocalMode` 在换数据**之前** `prime()` 打好入场侧
  并 bump tick——换数据引发的重组首帧内容就已带位移（无闪帧）；`seenTick` 保证回首页
  重组不重放动画。
* 需求②（调度）：滑入位移只在 `graphicsLayer` 的绘制 lambda 里读 Animatable——动画
  逐帧走**绘制层，零重组**，与内容大重建、颜色渐变错峰后互不抢主线程。上一批已把
  颜色渐变挪到重内容帧之后（组合帧时钟），本批内容动效同样不占重组。
* 验证：pytest 2350 项全绿 + quality_gate 通过；`assembleDebug --offline
  -Pvc=26110801` 通过并派发。未真机实测（如实标注），动效节奏请真机确认。

## 2026-11-08 · 面板 3.6.249 / APP 3.7.127 / API 1 · 图库瘦身 + 颜色过渡修复 + 切模式流畅度（GLM-5.3-Flash）

* 【个人库改动】内置图库只留原装默认图三件套（b01 默认背景图 / b02 默认横幅 /
  b09 默认背景图（手机），即少女撑伞图系），删除 b00 纯黑与 unsplash×3、手绘×3
  共 7 张（历史版本 git 可找回）；`BUILTIN_ITEMS` 注册表与 `CREDITS.md` 同步。
  两端当前启用槽位（app=b09 / web=用户导入图）均不受影响。
* 颜色过渡"没有过渡"的根因（3.7.126 实测）：`App()` 里 `AppI18n/ThemePrefs.load`
  裸调，模式切换引发的重组会把 ACCENT/ACCENT2 **瞬间重置成目标色**，动画被当场
  覆盖；且动画协程在 setLocalMode 里起，与数据大重建抢主线程，帧被吞。修法：
  ① `load` 收敛进 `remember`（只跑一次）；② 渐变移到 App 根部
  `LaunchedEffect(localMode)`——本轮重内容帧提交后才启动、用组合帧时钟逐帧推进
  600ms FastOutSlowIn。
* 切模式流畅度：`refreshShelf`（书架镜像+角标同步）挪出切换关键路径（launch 慢一拍）。
* 验证：pytest 2349 项全绿 + quality_gate 通过；`assembleDebug --offline
  -Pvc=26110800` 通过并派发。未真机实测（如实标注），过渡手感受真机确认。

## 2026-11-07 · 面板 3.6.248 / APP 3.7.126 / API 1 · 阅读进度随迁 + 本地模式平行主题与本地图片库（GLM-5.3-Flash）

* 需求① 进度随迁（双段）：服务端「确认入库」时把 `收件箱/<id>` 的 reading 行
  `rename_work_key` 迁到 `<社团>/<规范名>`（同名同内容清原件的重复路径同样迁）；
  前置补齐——收件箱「增补信息」改名后登记行**原位重绑**（新 `meta.inbox_rebind`，
  id 不变、sha1/size 沿用、提案按新名重算），否则改名换 id 会把进度断在半路。
  APP 侧下载完成（`finishDownload`）拉一次 `/api/reading/state` 写进本地书架镜像，
  本地续读从上次联网那页接着读。
* 需求② 平行主题：联网/本地各存一份色对（本地档新键 `local_theme_*`，默认赛博蓝），
  `ACCENT/ACCENT2` 仍是唯一渲染真源；`setLocalMode` 切换时对全局色做 600ms lerp
  渐变（凡读主副色的组合逐帧重组，整屏连续变色）。主题页拆双区
  （「主题色」= 联网档 / 「本地模式主题色」= 本地档），各自 6 预设 + 自定义取色。
* 需求③④ 本地图库：新 `LocalGallery.kt`（`filesDir/local_gallery/`，SAF 导入 8MB 上限、
  长按删除、槽位 chips）；本地模式背景优先用本地图库选中图（`ThemeBackground` 本地分支），
  首页 Hero 本地卡同样可用（没选回落内置 hero_local）。入口在主题页（离线可用）。
* i18n：APP 新批次 `StringsExtra18`（12 key ×7 语）挂进 `LAYERS`。
* 验证：pytest 2350 项全绿（新增 4 项：入库迁移进度 ×2、改名保 id、双签 修桩）+
  quality_gate 通过；`assembleDebug --offline -Pvc=26110723` 通过并派发。Kotlin 侧
  无 UI 自动化、本机无模拟器环境，未真机实测，如实标注；行为以代码走查 + 编译为准。

## 2026-11-07 · 面板 3.6.247 / APP 3.7.125 / API 1 · 收件箱增补信息与归档分离（GLM-5.3-Flash）

* 用户裁决：收件箱里的「增补信息」只负责补词条、规范化文件名，**不再顺便归档**；
  归档是收件箱列表里「确认入库」的事。社团作品的增补信息行为不变（改名+按解析社团归档）。
* 服务端：`_apply_rename` 加 `archive` 开关（False=只改名不搬移，`_rename_outcome`
  回话"已规范化（仍在收件箱）——归档请用「确认入库」"），两个 supplement 端点按
  `group==收件箱` 分流；目标目录计算拆 `_archive_dest_of`。改名后的收件项由下一轮
  `_inbox_sync` 按新名重出提案（识别出社团即高置信），确认入库直接用。
* 双端文案分流：网页 `detail.js` 与 APP `FeaturesInfo.kt` 在收件箱语境下按钮改
  「保存/填写完成」、提示语去掉"归档"改说留在收件箱；新 key 双端各 2 条 ×7 语言
  （网页 4 条进 `i18n_lang_*.js`，APP 进 `StringsExtra17` 批次）。
* 验证：pytest 2348 项全绿 + quality_gate 通过 + `i18n_gap_report` 未接线 0 条；
  收件箱/社团 × 逐字段/整标题四种语境在 8767 测试实例上 DOM 探针实测通过（只读，
  未点保存）；`assembleDebug --offline -Pvc=26110722` 通过，APK 3.7.125 已派发。
* 顺手记录（未修，另批）：收件箱「先读后入库」的阅读进度在确认入库后不迁移
  （伪社团 key 无人认领），补信息改名的项同理——与本次改动无关的既有行为。

## 2026-11-07 · 面板 3.6.246（未变）/ APP 3.7.124 / API 1 · 收件箱重进/归档后列表不清空、滚动位置保留（GLM-5.3-Flash）

* 根因（两问同源）：收件箱列表数据是 `InboxScreen` 的局部 `remember`，离开屏幕即丢弃——
  ① 阅读返回后重组瞬间列表为空，`inboxListState` 被空列表钳回顶部（3.7.12 只提了
  listState、数据没保住，等于白提）；② 增补信息归档回来自动 reload，而该 reload 排在
  归档触发的后台重扫后面（`/api/inbox/list` 是 mutating 端点，要过 SCAN_LOCK），
  期间一直显示空态，请求失败还会把列表**覆写成空**。
* 修法与 3.7.71 首页/社团页「旧数据占位」同构：快照挂 `AppState.inboxSnap`，重进先显
  旧数据（不闪加载态、滚动不丢）；reload **失败保留旧列表**，成功才换数据并回写状态层。
  本地状态打包成 `InboxUiState`（`InboxScreen` 函数 57 行超预算，拆出后过线）。
* 服务端实测不变量收进 `tests/test_inbox_archive_reload.py`：归档一条后立即拉
  `/api/inbox/list`，剩余项必须原样在列（排查期间实证服务端确定性路径无恙）。
* 验证：`assembleDebug --offline -Pvc=26110721` 通过，APK 3.7.124 / 26110721 已派发；
  全量 pytest 2345 项通过 + `quality_gate.py` 通过。未做浏览器/真机实测（Kotlin 侧
  无自动化 UI 测试），行为以代码走查 + 编译为准，如实标注。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.123 / API 1 · 工具栏收件箱同步收放 + 阅读器底部统一底色（WorkBuddy/DeepSeek-V4.1-Flash）

* 工具栏抽 `ToolbarSlot`：收件箱（📮）与断网图标（📵）改用同一个可收放槽位，切模式时两者
  一起 `fadeOut/shrinkHorizontally` 收起、切回来一起展开。此前只有断网图标有动效，收件箱
  是瞬间消失（用户：动态效果只出现在断连图标上）。
* 阅读器底部统一底色：底部滑轨栏原先是**完全透明**（图片直接透上来），现在铺与顶栏同一个
  `0x99060411`（60% 深色）；音声面板由 `0xF20E0B1B`（95%）同步改为该色，上下三处一套。
  滑轨上下 padding 保持 2dp —— 音声面板在它上方留了 36dp，撑高会贴到一起。
* 验证：`assembleDebug --offline -Pvc=26110720` 通过，APK 3.7.123 / 26110720 已派发；
  `quality_gate.py` 通过；全量 pytest 全绿（本批无新增文案）。
* **未实测**：无模拟器 / 真机；阅读器底部是新铺的底色，需真机看字幕可读性与滑轨对比度。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.122 / API 1 · 胶囊栏切模式的收放动效（WorkBuddy/DeepSeek-V4.1-Flash）

* 底部胶囊固定成三格结构：本地模式下的「喜爱」不再是瞬间消失，而是与工具栏断网图标同一套
  动效——收起走 `fadeOut + shrinkHorizontally(shrinkTowards = Start)`，展开走
  `fadeIn + expandHorizontally(expandFrom = Start)`；胶囊整体宽度随之平滑变化，居中位置两侧同步收放。
* 指示器索引改为「只在当前模式可见的格里找」，切到本地模式时不会指向已被收掉的那一格。
* `CapsuleCell`（单格渲染）从 `BottomCapsule` 抽出，主体仍在 50 行预算内；`capsuleTabs()` 删除。
* 验证：`assembleDebug --offline -Pvc=26110710` 通过，APK 3.7.122 / 26110710 已派发；
  `quality_gate.py` 通过；全量 pytest 全绿（本批无新增文案）。
* **未实测**：无模拟器 / 真机，收放动效只过了编译 + 静态走查。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.121 / API 1 · 断网图标移到顶部工具栏（WorkBuddy/DeepSeek-V4.1-Flash）

* 3.7.120 把断网徽标放在了底部胶囊右上方——那是**右下角**，用户要的是顶部搜索工具栏里、
  与收件箱并列（类比 Edge 工具栏上的插件图标）。本批移到位：`HomeSearchBar` 与
  `RegionSearchBar` 各插一个槽位，顺序 `搜索框 → 📮 → 📵 → ⋯`；断网时 `expandHorizontally`
  横向挤出、连回来缩回，📵 与 📮 同规格（15sp / 6dp 横距），视觉上是同一条线上的两个图标。
* 抽出 `OfflineBadgeSlot()` 给两处共用（同时把 `HomeSearchBar` 压在 50 行预算内）。
* `online` 提到文件级：新增 `appOnline`（Compose 可观察、唯一存储），`AppState.online` 变成它的
  读写代理——工具栏是深层组件，拿不到 AppState 实例，逐层传参又会污染四个页面的签名。
* 验证：`assembleDebug --offline -Pvc=26110700` 通过，APK 3.7.121 / 26110700 已派发；
  `quality_gate.py` 通过；i18n 0 缺口；全量 pytest 全绿。
* **未实测**：无模拟器 / 真机，图标位置与挤出动画只过了编译 + 静态走查。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.120 / API 1 · 断网提示改为功能栏徽标（WorkBuddy/DeepSeek-V4.1-Flash）

* 撤掉四个一级界面的离线黄色横幅（`OfflineBanner` 整个删除）：它是**插入式**的——一断网整页
  内容被顶下去、连回来又弹回原处，用户实测「左右滑英雄卡时手感被打断」。离线是状态，不该
  每次变化都重排一次布局。
* 改为底部功能栏右上方自动滑出的断网徽标（`OfflineBadge`，对齐 Windows 任务栏那个断网图标）：
  不占布局、不挡手势，点一下才提示「当前联网模式不可用」；本地模式不显示（那边不联网也照常用）。
* 连带撤掉「重试连接」按钮与 `AppState.retryOnline`：探活循环离线时每 3 秒自己重试，手动按钮
  只是让人反复点。首页 / 续读 / 喜爱 / 书架四处页头的 `offline`、`onRetryOnline` 参数一并清理
  （书架页的 `offline` 保留：它还控制「⬇ 下载」入口的显隐）。
* 验证：`assembleDebug --offline -Pvc=26110650` 通过，APK 3.7.120 / 26110650 已派发；
  `quality_gate.py` 通过；i18n 0 缺口（新增 1 条 key 已七语）；全量 pytest 全绿。
* **未实测**：无模拟器 / 真机，徽标的滑出动画与位置只过了编译 + 静态走查。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.119 / API 1 · 本地模式收口：喜爱页、抽屉、断网入口（WorkBuddy/DeepSeek-V4.1-Flash）

* 本地模式胶囊只留 书库 / 续读：关注是服务端数据（`/api/follows`），本地库没有对应物，
  留一格只会让人点进去看空态。
* 抽屉按模式收敛：本地模式整块隐去只能联网成立的六项（导入 / 统计 / 清单下载器 / 搜索下载器 /
  词条黑名单 / 别名登记）和内测模式开关（状态在服务端 `config.json`）；保留 本地书架 / 清图片缓存 /
  设置 / 语言 / 主题（主题里的图库仍单独走 `requireOnline`）。原先它们只是「点了提示未联网」，
  摆在那里等于一排按不动的按钮。
* **断网入口修复（用户实测事故）**：Hero 横幅原先只挂在首页正常网格的表头上，而断网时首页走的是
  「加载失败」分支——横幅根本不渲染，用户因此失去切进本地模式的唯一入口。现在加载中 / 加载失败 /
  空库三种兜底态都以 Hero 为首项；`HomeHeroBanner` 接受 `lib == null`，本地卡统计退化为直接数
  本地条目（否则离线时会显示「0 部作品」，比不显示更误导）。
* 验证：`assembleDebug --offline -Pvc=26110640` 通过，APK 3.7.119 / 26110640 已派发；
  `quality_gate.py` 通过；i18n 0 缺口（本批未新增 key）；全量 pytest 全绿。
* **未实测**：无模拟器 / 真机，界面仍只做编译 + 闸门 + 静态走查。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.118 / API 1 · 本地模式：去掉切换刷新、去掉冗余一级界面（WorkBuddy/DeepSeek-V4.1-Flash）

* 切模式不再刷新首页：进本地模式前把在线文库（lib / 画师流 / 同人流）留一份快照，切回来直接
  恢复；两边都改成**同步**投影，于是切换是纯内存动作——0 请求、不闪加载态、不重建整页。
  原先回在线模式先 `homeLib = null` 再走一遍 `/api/library`，一次切换白拉一整份文库。
* 撤销「本地」一级界面：联网模式下载即本地库入库，本地模式首页本身就是本地库，再给一格
  等于同一个库的第二份入口。胶囊两模式统一为 书库/续读/喜爱；书架降为二级页（抽屉
  「📚 本地书架」进，搜索栏左侧与系统返回键都能退回），页顶品牌卡撤掉（首页 Hero 已有同一张）。
  本地库唯一的清理手段改为卡片长按「删除本地作品」确认框。
* 本地模式首页隐藏收件箱 📮（联网数据库独有模块）。
* 英雄卡文案：两张卡标题都去掉 emoji；本地卡副标题由「左滑进入 / 右滑返回」的手势说明改成
  与在线卡对齐的统计口径「%1 个社团 · %2 部作品 · 已下载到本机」（七语）。
* 验证：`assembleDebug --offline -Pvc=26110630` 通过，APK 3.7.118 / 26110630 已派发；
  `quality_gate.py` 通过（410 文件，删掉 `LocalModeBrand.kt`）；i18n 0 缺口；全量 pytest 全绿。
* **未实测**：无模拟器 / 真机，界面仍只做编译 + 闸门 + 静态走查。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.117 / API 1 · 本地模式与联网模式同构：首页同一套、续读读本地（WorkBuddy/DeepSeek-V4.1-Flash）

* 首页不再分叉：本地模式也渲染 `HomeScreen`（品牌卡双页 / 三种信息流 / 每日推荐 / 排序 /
  内联搜索），撤销 3.7.116「本地模式首页 = 书架页」；书架改由胶囊第三格进入
  （本地模式 `home / resume / shelf`），否则下载的作品彻底没有入口。
* 新增 `LocalLibrary.kt`（纯函数）：把 `LibraryStore.Entry` 投影成 `Api.Library` / `Group` /
  `Work` / `ResumeItem` / `ArtistItem` / `OriginalItem` / `ArtistPage` / 搜索三段，五个界面
  原样复用，不复制第二套 UI。首页 / 社团 / 分区流 / 搜索的本地分支写在 `LocalMode.kt`，
  避免 `AppState.kt`（494/500 行）越过 F005。
* 续读页（用户需求②）：本地模式数据源换成书架本地进度（按 `lastReadAt` 倒序），不再拉
  `/api/reading/resume`、不再按「已下载」把本地条目排除；空态文案改本地口径（已七语）。
* 封面 / 角标：`Api.coverUrl` 本地模式返回本机封面快照的 `file://` URI（无快照回落占位，
  内测模式仍占位）；`ReadingBadges` 本地模式读 `ReadingHub.localStates`，不再因联网角标
  未加载而整片静默。
* 写操作守卫：本地模式隐藏「⛏ 联网获取」/「＋ 添加」/ 画师「喜爱」/ 信息流爱心；四张卡片的
  长按菜单（删作品 / 改名 / 解散 / 设封面 / 下载全部）不弹；收件箱与添加同人走 `requireOnline`。
  切模式时清空半开菜单与社团缓存，避免回在线模式后「自己」弹出旧菜单。
* 打开作品统一折算本地 key（`AppScreenReader`）：首页 / 社团 / 搜索 / 推荐 / 续读都只传
  group+work，本地模式自动命中 `LocalSource`，不必逐个调用点改签名。
* 验证：`assembleDebug --offline -Pvc=26110622` 通过，APK 3.7.117 / 26110622 已派发；
  `quality_gate.py` 通过（411 文件 / 10 项函数债务）、`i18n_gap_report.py` 0 缺口、
  全量 pytest **2345 项全绿**；`prune_android.py --apply` 后 android/ 582 MB（预算 640）。
* **未实测**：本机无模拟器/真机，本地模式界面只做了编译 + 闸门 + 静态走查，未截图验证。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.116 / API 1 · 本地模式大升级：本地数据库 + 品牌卡左滑切换（WorkBuddy/claude-opus-6）

* 书架元数据由 `meta/library.json` 迁到 SQLite（`LibraryDb.kt`，字段级拆表 + 事务写入）；
  旧 JSON 首次启动全量导入后改名留档，库损坏仍按 `works/` 磁盘重建，用户作品不丢。
* 新增 `AppShared.localMode`（跨重启保留）：在线首页品牌卡改双页，**左滑**到本地模式专属卡
  即切换；本地书架页顶部补同一张专属卡，**右滑**返回。插画固定 `hero_local.jpg`（用户指定），
  普通卡仍用原 `hero.jpg` —— 否则切进本地模式后品牌卡消失，用户再也滑不回来。
* 本地模式下「首页」即本地数据库书架（自带本地搜索栏），胶囊只留首页 / 续读、收件箱入口
  取消；普通模式胶囊去掉「本地」tab，留书库 / 续读 / 喜爱。
* 菜单除清缓存 / 设置 / 语言 / 主题 / 内测模式外，抽屉六个功能键与主题内「打开图库」
  未联网时点击只提示「未联网」；本地模式隐藏离线黄条等自动提示（主动点击提示保留）。
* 7 语文案仍挂 `I18N_EXTRA17`，LAYERS 与 F009 契约不变；`setLocalMode` / `requireOnline`
  拆到 `LocalMode.kt`，避免 `AppState.kt` 顶破 F005 预算。
* 验证：`assembleDebug --offline` 通过；`quality_gate.py` / F009 通过；全量 pytest 通过；
  `/api/app-version` 实测 3.7.116 / 26110620，APK 已派发到 `app_releases/`。

## 2026-11-06 · 面板 3.6.246（未变）/ APP 3.7.115（未变）/ API 1 · 更新日志按月折叠归档 + 新增写作纪律（WorkBuddy/claude-opus-6）

* 9/10 月共 341 条逐字搬入 `CHANGELOG-archive-2026-09.md` / `-2026-10.md`；主文件留
  11 月 47 条 + 归档索引，**12,692 → 2,630 行**。正文、署名、日期一律未改。
* 改按月而非「近 2 个 minor」：285 个面板版本里 3.6 段占 296 次提及，按 minor 切等于
  没切；10 月单月 8,711 行（68.7%）才是体积大头。
* `docs/engineering-discipline.md` §4.12 新增「CHANGELOG 力求简洁」：单条默认 ≤30 行、
  验证段只留结论与关键数字、长篇复盘另建 `docs/` 文档并链接、一条只讲一个意图；
  人工纪律，不进机器闸门。
* `scripts/make_public_snapshot.py` 同步归档文件进公开树；`optimization-plan` 待执行状态更新。
* 验证：归档前后条目数 / 行数 / 字节逐字比对一致；`quality_gate.py` 通过；全量 pytest 全绿。

## 2026-11-06 · 面板 3.6.246 / APP 3.7.115（未变）/ API 1 · 快速启动：跨重启 LIB 快照，冷启动 21.5s → 0.35s（WorkBuddy/claude-opus-6）

### 问题

系统跑在个人 PC 上，关停再开是常态，但运行期的 SWR 只覆盖「进程内」：一重启
`state.lib["data"]` 归零，后台首扫必须完整跑 `scan_groups → sync_scan → 派生计算
→ 23MB 索引写盘`，期间 `/api/library` 只回「扫描中 x/y」。`_logs/panel.log` 实测
11-06 18:32:11 启动 → 18:32:33 首扫结束，**21.5 秒 / 744 个社团 ≈ 35 个/秒**。
本地 8765 与远程 8766 是两个独立进程，各自扫一遍，慢是双份的。

### 方案：把 SWR 延伸到跨重启

* 新增 `services/boot_cache.py`（273 行）：整轮扫描结果落盘
  `_app/_state/library_snapshot.json`（本机 31.8 MB）。启动时 `main()` 在 serve 前
  同步恢复（实测 0.312s，含 23MB 索引与词条库就位），后台只用 0.034s 重算一次
  文库树指纹；**指纹一致就完全跳过扫描、DB 同步与索引写盘**，不一致才
  `_kick_rescan()` 后台刷新 —— 此时用户已在用旧数据，页面不阻塞。
* 六项失效判据（`v` / `root` / `norm_v` / `arrival_v` / `originals_hash` / `tree`）
  任一漂移即丢弃快照，静默回退原全量扫描路径；快照损坏、结构不完整同样安全。
* 树指纹递归 stat 磁盘上每个目录与文件的 `(名字, mtime_ns, size)`，不打开压缩包
  （12.5 万页几乎都在包内，磁盘上只有 2408 个文件，实测 0.045s）。**排除
  `IGNORE_DIRS` 与程序目录**：`_index_save` 每次在 `_state/` 建临时文件再 replace，
  算进去会让「每次扫描后指纹都变」，快照永远命中不了。
* 自查修掉一处漏检：初版只 stat 目录 + 压缩包，Windows 上往文件夹作品加一张散图时
  父目录 mtime 可能尚未刷新 → 指纹不变、`page_files` 却是旧的。改为全量 stat 后
  由 `test_fingerprint_detects_nested_folder_change` 钉住。
* `services/server.py`：`main()` 新增 `_boot_restore()`；`_initial_scan` 拆出快路径，
  缓存清理 / 收件箱同步排在 LIB 可用之后；启动横幅不再写「10~60 秒」。
* `services/index_cache.py`：`_do_scan` 末尾保存快照，`_scan_ctx()` 增加 `snap` 字段，
  让后台线程与 `meta.db` / `library_index.json` 一样受防写穿护栏保护。
* 测试隔离：`tests/conftest.py` 的 `_stub_lib_root` 把 `SNAPSHOT_FILE` 重定向到
  tmp_path 并 `boot_cache.reset()`；新增 `tests/test_boot_snapshot.py` 22 条（往返、
  六类失效、指纹漏检、原子写重试、启动调度三种分支）。

### 版本与验证

* 面板轴 3.6.245 → **3.6.246**（`VERSION` / `PANEL_VERSION` / `static/index.html`
  31 处 `?v=` 同步，`test_static_boot` 守）；APP 3.7.115 与 API 1 未动，无需出包。
* `pytest tests/ -q` → **2345 passed**（原 2323 + 22）；`quality_gate.py` 通过
  （407 文件 / 10 个函数债务在预算内）；`--doc-stats` 已重生成 `docs/STATS.md`。
* 真实库实测：预热扫描 1.233s / 744 社团 2421 部；模拟重启 restore 0.312s +
  verify 0.034s = **0.346s**（基线 21.5s）；两个独立进程分别 0.464s / 0.327s
  恢复成功，指纹均命中。
* **已预生成首份快照**（31.8 MB，仅新增 `_state/library_snapshot.json`）：预热时把
  `sync_scan` / `_index_save` / 自动归位三处置空，`meta.db` 与 `library_index.json`
  未被改动。快照按 `.gitignore` 不入库，可随时删除、下次启动自动重建。
  **当前运行的旧进程不受影响，重启服务后生效**（不必等两次重启才秒开）。
* 既有现象（非本次引入）：`test_circle_merge.py` 单跑就有 15s teardown 等待，
  全量里共 6 处，属既有后台重扫状态残留；已二分确认，本次未动。


## 2026-11-06 · 面板 3.6.245（未变）/ APP 3.7.115 / API 1 · 清掉本机路径导入的最后一截死代码，F009 缺口清零（WorkBuddy/claude-opus-6）

接上一条：F009 巡检查出的 2 端点 / 3 字段存量漂移，本次按棘轮纪律**清零**，而不是继续挂在豁免清单里。

### 做了什么

* APP 侧删 3 处死代码：`ApiTransfer.kt` 的 `importPath` / `importCommit` 两个函数、
  `Api.kt` 的 `ImportPathResult` 数据类。本机路径导入 `/api/import-path` +
  `/api/import-commit` 在 3.5.4 就从后端整体下线（`tests/test_import_only_mode.py`
  断言 404），APP 侧一直留着且**全仓确认无调用点**；`source_dir` / `source_count` /
  `stash_id` 三个字段随这两个函数一起消失。网页、面板 `?v=` 与接口级别都没动。
* `scripts/gate_android_contracts.py` 的 `KNOWN_ENDPOINT_GAPS` / `KNOWN_FIELD_GAPS`
  两组清单清空并锁死在零：以后出现新漂移一律直接修，不许再登记豁免。
  `tests/test_gate_android_contracts.py` 的两条守卫改写为「真实仓库端点/字段漂移必须为 0」
  与「注入假漂移验证过滤机制仍生效」——清单没了，机制还在（14 条不变）。
* `android/app/build.gradle.kts` 的 `versionName` 3.7.114 → **3.7.115**，按版本三轴只升
  APP 轴；`-Pvc=26110617`（上一包 26110111）保证手机端整数比较能识别更新。
* **顺带修掉 `--prune` 的一个真缺陷**：`_prune_budget()` 用 `dict(LIMITS)` 重建
  `limits`，而 Stage D/E 加的 `data_lines` 只写在预算表 JSON 里、没进 `LIMITS` 常量，
  于是每跑一次 `--prune` 就把 `limits.data_lines` 抹掉，
  `tests/test_gate_data_budget.py::test_budget_table_declares_the_same_data_lines`
  随即 KeyError（本次全量首跑 1 failed 才暴露）。改法是让 `LIMITS` 引用
  `gate_data.DATA_LINES` 同源，重建后键值自动回来；`quality_gate.py` 仍是 399 / 400
  有效代码行，没顶破预算。
* 文档同步 `engineering-discipline.md` §3.1 的 F009 说明与
  `optimization-plan-2026-11-03.md` Stage F 落地核实段；`--prune` 重建债务表、
  `--doc-stats` 重生成 `docs/STATS.md`。

### 派发

`assembleDebug --offline` 出 debug 包（`aapt dump badging` 实测包内
`versionName=3.7.115 / versionCode=26110617`），改名 `Index-v3.7.115-26110617.apk`
后由 `dispatch_apk.bat` 清旧包、放新包，`app_releases/` 仍只留 1 个 APK。
真实请求 `/api/app-version` 返回 `3.7.115 / 26110617`，APP 端 `UpdateActions.kt` 按
`versionCode > 本机` 判定，更新提示自动生效，无需改任何配置。出包后
`prune_android.py --apply` 清掉 `app/build`（135.6 MB）等产物，`android/` 582 MB /
预算 640 MB，F008 保持通过。

### 验证

* `python scripts/gate_android_contracts.py` → 通过：网络层 9 文件 / APP 字段 173（原 178）/
  端点 51（原 53）/ 后端 85 端点 · 2935 字面量 / LAYERS 18=18 / 接口级别 1=1≥1；
  **剩余漂移：端点 0 · 字段 0**。
* `python scripts/quality_gate.py` → 通过（405 文件：逻辑 380 / 数据 25，10 个函数债务在预算内）；
  全量 `pytest tests/ -q` → 2323 passed。
* 圈复杂度：本次改动的 4 个 Python/Kotlin 文件全部达标（cc≤15、行≤50），超阈值 0 个；
  Kotlin 是 `gate_kt.py` 括号扫描的**近似值**，`ApiTransfer.kt` 最大 cc 15 属临界，以 review 为准。


## 2026-11-06 · 面板 3.6.245（未变）/ APP 3.7.114（未变）/ API 1 · Stage F 改道：双端静态契约守门 F009（WorkBuddy/claude-opus-6）

`docs/optimization-plan-2026-11-03.md` 的 Stage F 原本写「安卓补最小测试：build.gradle 加
junit → ./gradlew test」。逐条核实后发现那行有四处与仓库实际不符，且**只加 JUnit 跑不通**：

* 构建文件是 `app/build.gradle.kts`（Kotlin DSL），仓库里**没有 gradlew / wrapper**；
* `Api*.kt` 用的是 `org.json`（Android framework 类），纯 JVM 单测跑 AGP 生成的
  mockable android.jar 会抛 `Method ... not mocked`，要补 `org.json:json` 并解决类冲突，或上 Robolectric；
* `AliasTree.kt` 全是 `@Composable`、`AppState.kt` 是 Compose UI + `Context`，
  不是计划里写的「纯数据结构 / 状态推导」；
* `AppI18n.kt` 的 `s()` / `sf()` 倒是纯 JVM 可跑，但真正想守的两件事
  （后端字段改名 → APP 静默拿到空值；译文写进包 → 界面查不到）在**源码层**就能判，不需要 JVM。

于是把 Stage F 改道为**零新增依赖的静态契约守门**：不装任何包、不联网、不碰安卓工具链，
直接接进现有 `pytest` + `quality_gate`。

### 做了什么

* 新增 `scripts/gate_android_contracts.py`（F009），四条契约：
  ① APP 网络层出现的 `/api/...` 必须在 `routes/*/ROUTES` 注册；
  ② APP 读写（`optXxx` / `isNull` / `put`）的字段名必须在后端生产模块的字面量里有出处；
  ③ 多语言框架的 `LAYERS` 必须与磁盘上的 `I18N_*` 定义完全对齐（含重复项检查）；
  ④ `APP_API_LEVEL` 必须等于 `SERVER_API_LEVEL` 且不低于 `MIN_APP_API`。
  判定口径刻意保守：端点按前缀匹配（Flask `<name>` 参数段与 APP 拼接用的尾斜杠都归一），
  字段只取调用的第一个字符串参数（默认值不算字段），后端词汇表不含 tests / scripts。
  可单独跑 `python scripts/gate_android_contracts.py`，有漂移退出码 1。
* `scripts/quality_gate.py` 只加 **1 行有效代码**（`check()` 里分派 F009）与 import 行补模块名。
  该文件原本 398 / 400 有效代码行，现 399 / 400，没顶破预算。
* 新增 `tests/test_gate_android_contracts.py`（14 条）：正例、四类反例、棘轮守卫，
  以及**防自欺**——正则失效扫成 0 时差集为空会假绿，故断言扫描规模下限
  （与语言包分片守卫曾经认不出死键同型）。全仓扫描结果用 `lru_cache` 在同一测试进程内复用。
* 文档：`docs/engineering-discipline.md` §3.1 表格与 F009 说明、
  `docs/architecture.md` 的 `scripts/` 行、`docs/optimization-plan-2026-11-03.md` Stage F 追加落地核实，
  `docs/STATS.md` 重新生成。

### 巡检查出的真实遗留（本次未修）

本机路径导入的两个端点 `/api/import-path`、`/api/import-commit` 在 3.5.4 已从后端下线
（`tests/test_import_only_mode.py` 断言 404），但 `ApiTransfer.kt` 的 `importPath` /
`importCommit` 与 `Api.kt` 的 `ImportPathResult` 还在，且**已确认无调用点**（死代码）；
`source_dir` / `source_count` / `stash_id` 三个字段同理。
按项目棘轮纪律登记在 `KNOWN_*_GAPS`（2 端点 + 3 字段），**只降不升**：
不许新增同类漂移，修好一项必须删掉一项登记，测试守着清单不许留下已失效的条目。
不直接判红是为了让闸门立刻可用；清理它们属于 APP 源码改动，
需另按版本三轴升 APP 号并出包，不在本次范围。

### 没做

* **没有装任何依赖**（junit / org.json / Robolectric 一个都没加），没改 `build.gradle.kts`，
  没建 `src/test/`，也没跑 Gradle。安卓侧仍是 0 自动化运行时测试，
  F009 守的是源码契约而非运行时行为；真要补运行时测试，得先解决 org.json 与 Compose UI 两个前提。
* **版本三轴一个都没升**：只动 `scripts/` `tests/` `docs/`，面板与网页零改动
  （沿用 Stage E 的判定：升号会让 `index.html` 里 30 处 `?v=` 一起变、白下一遍前端资源），
  APP 源码零改动，接口级别零改动。

### 验证

* `python scripts/gate_android_contracts.py` → 通过：9 个网络层文件 / 178 字段 / 53 端点 /
  85 个后端注册端点 / 2935 个后端字面量 / LAYERS 18 = 磁盘定义 18 / 接口级别 1 = 1 ≥ 1。
* `pytest tests/test_gate_android_contracts.py -q` → **14 passed**。
* `pytest tests/ -q` → **2323 passed**（3.6.245 时 2309，新增 14 条）。
* `python scripts/quality_gate.py` → 通过（405 文件：逻辑 380 / 数据 25；10 项函数债务在预算内）。
* `python scripts/quality_gate.py --doc-stats` → 重生成 `docs/STATS.md`
  （Python 286 文件 / 4208 函数 / 158 测试文件 / 2098 测试函数）。
* 未做浏览器 / 真机目视：本次没有改动请求路径与渲染逻辑。
* 环境备注：WorkBuddy 自带解释器缺 pytest / flask，全量套件用系统 Python 3.13 跑
  （`scripts/check_env.py` 会把两者分清楚）。


## 2026-11-04 · 面板 3.6.245（未变）/ APP 3.7.114（未变）/ API 1 · Stage E：环境可复现（WorkBuddy/DeepSeek-V4.1-Flash）

外部评估里那条"只有这台机器能跑"是实情：`requirements.txt` 把 pytest 写在**注释**里、
没有声明解释器版本、仓库里还躺着一个 `_app/.venv/`（Python 3.12 + 只有 pip 的空壳）。
换台机器确实要重新猜一遍。

**不升面板版本**：这一版只动依赖清单、读我文件和脚本，**面板代码与网页一个字没改**。
按版本三轴"改面板/网页才升"的纪律，升号只会让 `index.html` 里 30 处 `?v=` 一起变、
让用户白下一遍 761KB 前端资源。

### 做了什么

- **`requirements-dev.txt`**：`-r requirements.txt` + `pytest>=8.0`。运行时依赖与测试依赖分开——
  部署机只要 4 个包，不该为了开面板装一套测试栈。
- **`.python-version`**：`3.13`。实测 `pytest tests/ -q` 用的就是这个（3.13.7，flask 3.1.3）。
- **`scripts/check_env.py`**：打印"当前解释器是谁 + 依赖齐不齐"，缺必需包时退出码 1。
  存在的理由是那个最常见的坑——`pip` 指向 3.12、`python` 指向 3.13，表现是
  "刚装完 flask 还是 ModuleNotFoundError"，光看报错查不出来。
  两条路径都实测过：系统 Python（齐全，退出 0）与 WorkBuddy 自带 Python（缺 flask/waitress，退出 1）。
- **README** 加「开发环境」小节：怎么装、用哪个解释器、全量 100 秒 / `-m "not slow"` 35 秒、
  以及"别用 `.venv`"。
- **`.gitignore`** 补 `.venv/` 与 `venv/` 兜底。注意 `.venv/` 本来靠内部的 `*` .gitignore
  自我忽略（`git check-ignore` 对它返回空，但 `git status` 也看不到它），
  补这一条是防"有人删掉那个内部文件后把整个环境提交进来"。

### 没做

- **不加 `.github/workflows/`**：单机自用项目、无远端协作，本地 `.githooks/pre-commit`
  已经拦住提交；再加一套 CI 维护成本大于收益（`docs/engineering-discipline.md` 里
  的判定本来也不依赖 CI）。
- **不给 `requirements.txt` 上锁文件**：`flask>=3.0` 这类下限够用，锁死具体版本会让
  "面板跑不动了想升级 flask"变成要先改锁文件。这个项目不是需要字节级复现的部署。

### 验证

- `python scripts/check_env.py` → 齐全时退出 0；换成无 flask 的解释器 → 明确列出缺失并退出 1。
- `pytest tests/ -q` → **2309 passed**。
- `quality_gate` → 通过（403 文件：逻辑 378 / 数据 25；10 项函数债务）。
- `docs/STATS.md` 已按新文件数重新生成（Python 284 文件 / 4,174 个函数）。


## 2026-11-03 · 面板 3.6.245 / APP 3.7.114（未变）/ API 1 · Stage D：文档数字改由闸门生成，注释里的版本号清零（WorkBuddy/DeepSeek-V4.1-Flash）

外部评估里两条"低成本高收益"的意见：**数字靠手抄一定烂**、**注释里的版本号是噪音**。
这一版把两条都做掉，且都做成可重复执行的工具，不是一次性手改。

### D1 · 文档数字有了唯一事实源

新增 `scripts/gate_docstats.py` + `quality_gate.py --doc-stats`，生成 `docs/STATS.md`：
Python 文件/物理行/有效代码行、函数总数与返回注解率、路由域与端点数、逻辑/数据文件数、
前端 `<script src>` 数、Kotlin 文件数、测试文件与测试函数数。

- **统计逻辑没有塞进 `quality_gate.py`**：那个文件已在 400 行预算边缘，塞进去等于
  用一个超预算的改动去修另一个超预算的问题。与 `gate_data.py` 同规格，主闸门只留一行分派。
- 端点数按 `routes/*.py` 里 `ROUTES = [...]` 的条目数算，不读运行中的 `app.url_map`
  （离线可跑、不依赖起服务）。
- 内容没变就不重写（否则每次跑都改一次时间戳，git 里全是噪音）。

**顺手修掉三处实测漂移**（`docs/architecture.md`）：目录表写「路由层 10 个域」、
章节标题写「87 端点 / 12 个域」、`static/` 写「js/ 17 片」。实测 **102 端点 / 14 个域 / 30 个脚本文件**，
且 `theme`/`probe`/`pair`/`remote` 四个域从来没被登记进那张表。现在这些位置一律指向
`STATS.md`，不再写死数字。README 的「js/ 13 片」同样改为描述性写法。

### D2 · 注释里的版本号清零（1081 → 0）

新增 `scripts/strip_version_comments.py`，只处理 `COMMENT` token（tokenize）与
docstring 行（ast），**字符串字面量一律不碰**——`PANEL_VERSION = "…"`、`?v=…`
是代码不是注释。

四类删法：括号式 `（<ver> Stage A）`→`（Stage A）`、冒号式 `<ver>：…`→`…`、
时间式 `<ver> 起…`→`…`、裸版本号直接删。**「由/在/从/自 + 版本号」这类状语一律跳过**
（「已由 `<ver>` 修掉」删完是「已由 修掉」），脚本把它们报告出来人工改。

按目录分批：routes+panel 158 行 / services 299 行 / 根目录+scripts+crawlers+migrations 222 行 /
tests 390 行，共 **268 个文件、1078 行**。最后 6 处状语人工改写成事件名
（「已由 Stage A 修掉」「APP 发这个头」）。

**两个坑，都记进脚本 docstring 了**：
1. 第一版清理规则用 `[ \t]{2,}`→` ` 压空格、用「删空括号」规则——结果压平了行首缩进、
   把 docstring 里的 `h().xxx` 吃成 `h.xxx`，`routes/admin.py` 直接 IndentationError。
   **注释清理绝不能碰缩进，也不能用「空括号」这种会误伤代码的规则。**
2. 脚本会删到自己的说明文档（里面全是版本号示例），改成 `<ver>` 占位才稳定。

### 验证

- `pytest tests/ -q` → **2309 passed**（全量跑两遍：改 679 行注释后一遍、改 tests 390 行后一遍）。
- `quality_gate` → 通过（402 文件：逻辑 377 / 数据 25；10 项函数债务）。
- `grep` 复核：版本号注释 **0 行**；`routes|services|panel` 里的 `h().` 只剩文档说明。

### 未做

- `docs/engineering-discipline.md` 里「当前 334+ 项测试」这类数字仍是手写的（`STATS.md` 已给
  出真实值，但纪律文件本身还没接进生成链路）。
- `--doc-stats` 不会自动检测"文档里的数字是否过期"；目前靠"改完结构记得重跑"。


## 2026-11-03 · 面板 3.6.244 / APP 3.7.114（未变）/ API 1 · Stage C：数据文件不再按逻辑预算管（28 片语言包 → 7 片），全局 state 有了名字（DeepSeek-V4.1-Flash）

评价里的第 3 项（"量化预算催生碎片"）在 Stage B 收口后单独做（`docs/optimization-plan-2026-11-03.md` Stage C）。
三条各自独立，C1 是根因，C2 是它逼出来的具体碎片。

**C1：预算分"逻辑 / 数据"两类（新增 `scripts/gate_data.py`）**

语言包与 Kotlin 字符串表是**数据表**，行数随"语言数 × 条目数"线性长；而 400 行有效代码预算是给
**逻辑**定的。把数据当逻辑管，就必然逼出"每语言 4 片""`StringsExtra1..14`"这类纯为数字达标的切分。

* `scripts/gate_data.py`：`DATA_LINES = 1200` + `DATA_PATTERNS`（`static/js/i18n_lang_*.js`、
  `static/i18n/*.json`、`android/app/src/*/*/Strings*.kt`、`app/src/*/assets/*_data.json`）
  + `default_limits(path, lim) -> (物理行, 代码行, 类别)` + `new_file_hint()` + `summary()`。
* `quality_gate.py` 三处维度选择（`_file_violations` / `_baseline_files` / `_prune_files` 两处）
  全改为问 `gate_data.default_limits`，自己不再判类别；顺带删掉重复的 `KT_LIMITS`
  （同一口径两处各写一份，迟早漂移）。该文件原本**恰好 565 物理行 / 400 代码行**顶格，
  所以 `--stats` 的表格打印也搬进 `gate_data.print_stats`，净行数为负：现 559 / 394。
* 过闸结论现在分两类计数：`400 个文件（逻辑 375 走 800/400；数据 25 走 data_lines 1200）/ 10 个函数债务在预算内`。
* 预算取 **1200** 而非计划里原先建议的 3000：合并后最大文件 711 行，3000 等于永不触发。
  数据文件也不进 `files` 债务表——登记了也没用，兜底就是这一条上限。

**C2：7 个语言包各 4 片合并回 1 片（28 片 → 7 片，`index.html` 51 → 30 个 `<script>`）**

* 每语言合并为 `static/js/i18n_lang_<code>.js` 一个文件，**键与译文一字未改**、保留原顺序；
  仍走 classic script，`i18n.js` 的查表逻辑一行未动（`static/i18n/*.json` + Flask 内联注入
  **不做**：`/` 是 `send_from_directory` 直发静态文件的，为一个纯数据文件改成渲染路由，
  换来转义/缓存/断点三条新出错路径，风险不抵收益）。
* **顺带逮到一个真 bug**：`i18n_lang_zh_hant_4.js` 把 36 条写进了 `I18N_PACKS['zh_hant']`（下划线），
  而查表用 `zh-Hant` → 这 36 条**一直是死数据**，繁中用户看到的是简中回退（`停止遠端服務`、
  `↓ 由舊到新` 这类）。守卫 `test_pack_shards_assign_the_language_code_i18n_looks_up` 的正则
  字符类写成 `[A-Za-z\-]+`，**匹配不到带下划线的键**——认不出错的那部分等于没有守卫。
  合并后 36 条归位，两条正则补 `_`。
* 验收不靠肉眼：脚本逐语言比对合并前后 `Object.keys`（7 语言各 703 条），再在 `vm` 里按
  `index.html` 的真实顺序跑一遍运行时，确认 `t('停止远程服务')` 在 8 种语言下都返回本语言译文。

**C3 第一步：全局 state 收进 `window.App`（第二步放弃）**

* `static/js/core.js`：`const state = {...}` → 写在 `window.App.state` 上，其余 14 个分片继续用
  `const state = window.App.state;`（同一对象的别名，整改面为零）。"谁拥有这块全局"从惯例变成
  可断言的事实；`tests/test_static_boot.py::test_global_state_has_an_explicit_owner` 守着
  "不许再有分片自己 `state = {...}` 重新绑定"。
* esbuild concat 成 `bundle.js` **放弃**：本仓无 CI、无构建步骤，`bundle.js` 忘记重建就是全仓
  悄悄跑旧代码——比 30 个 `<script>` 的顺序维护更难查。真要做得先有"改动即校验 bundle 新鲜度"
  的闸门，那是另一件事。ES modules / Vue / React 依旧明确不做。

**改动**
* 新增 `scripts/gate_data.py`、`tests/test_gate_data_budget.py`（4 条：分类、两类各自口径、
  数据超限的提示文案、预算表与代码里的 `DATA_LINES` 一致）。
* `scripts/quality_gate.py`：维度选择统一走 `gate_data`、`--stats` 表格搬走、删 `KT_LIMITS`、
  结论行分两类计数。
* 删 `static/js/i18n_lang_*_{2,3,4}.js`（21 个文件）；7 个首片合并为整包。
* `static/index.html`：30 个 `<script>`（原 51），`?v=3.6.244`。
* `static/js/core.js`（`window.App.state`）、`i18n.js` / `i18n_langs.js`（头注释跟上合并）、
  `tests/test_static_boot.py`（`JS_ORDER` 28 片 → 8 片 + 新守卫）,
  `tests/test_web_i18n_theme_keys.py`（正则补 `_`，并把"死键"事故写进说明）。
* 文档：`docs/engineering-discipline.md` §3.1 新增"数据文件"一行、§4.6b 写清"一语言一文件"与
  表名必须等于查表 code；`docs/architecture.md` 前端行（15 片 → 30 片 + 两类预算 + `window.App.state`）；
  `docs/optimization-plan-2026-11-03.md` C1/C2/C3 标记完成与否；`docs/i18n-gap-2026-11-03.md` 重新生成。
* 版号三轴：3.6.243 → **3.6.244**（`VERSION` / `PANEL_VERSION` / `index.html` 31 处 `?v=`）。

**验证**
* `python -m pytest tests/ -q` → **2309 passed**（3.6.243 时 2304，新增 5 条）。
* `python scripts/quality_gate.py` → 400 文件（逻辑 375 / 数据 25）/ 10 个函数债务在预算内。
* `python scripts/i18n_gap_report.py` → 未译 0 / 硬编码中文 0 / 缺口 0（7 语言各 703 条）。
* node `vm` 按 `index.html` 顺序跑 i18n 运行时：8 种语言查表正常，繁中 36 条死键已活。
* **未做真机/浏览器目视**：本次只改数据组织与静态清单，未动请求路径与渲染逻辑；
  `/` 仍由 `send_from_directory` 直发，建议下次启动面板时刷一次七语切换（`#/lang`）。


## 2026-11-03 · 面板 3.6.243 / APP 3.7.114（未变）/ API 1 · Stage B 第二批：services 19 文件消除 608 处 `h()`，`h()` 退成纯契约（DeepSeek-V4.1-Flash）

接 3.6.242，把 `services/` 里 **608 处 `h()` 调用（19 个文件）**换成**函数内 `import app` +
`app.xxx`**，再清掉 `panel/safecover.py` 剩下的最后 1 处。至此全仓 **952 处**业务调用点清零
（AST 实测：routes 343 / services 608 / panel 1），`panel/host.py::h()` 只留本体与两个兼容再导出。

**为什么不动 `app` 这层间接**：`services` 之间互相调用，而测试对其中大量符号做
`monkeypatch.setattr(app, "xxx", ...)`（`_inbox_dir`、`_delete`、`_path_in_root`、
`_resolve_bare`、`collect_works_in_dir` …）。改成 `from services.x import y` 是按值捕获，
桩静默失效；只能保留"经 app 取属性"这个语义。本次只把"按名查 `sys.modules`"换成"显式 import"。
（`services/server.py` 的 `app.app`（Flask 实例）与 `app.CFG` 同理——每次取属性，重新赋值照样生效。）

**分三批**（按 `h()` 数从少到多，每批跑全量）：
`crawl_dup` `delete_audit` `opener` `crawl_pick` `group_order` `originals` `panel_admin` `coop` `covers`
→ `queries` `appenv` `inbox_import` `reconcile` `identity` → `server` `inbox` `manage` `scan` `index_cache`。

**每函数一行 `import app` 顶破了 400 行预算**（`identity.py` 398→419、`scan.py` 395→418）。
处置不是提额、也不是删注释糊过去，而是拆出**依赖单向的底座**：

* `services/term_index.py`（190 行）：词条比较键、印证索引（TTL 缓存）、画师→社团、黑/白名单，
  从 `identity.py` 拆出。判据是"它不知道 identity 的存在"。名字从 identity 再导出。
* `services/work_identity.py`（93 行）：文件名 → 身份字段（`_normalize_identity` /
  `_identity_personals` / `_identity_circles` / `_resolve_bare_identity`），从 `scan.py` 拆出，
  只依赖 app 侧原语，不反向 import scan。名字从 scan 再导出。

**踩到的坑（都写进 `docs/architecture.md` §6.2 了）**
1. 删 `from panel.host import h` 会留下连续 3 行空行 → F104；脚本用正则 `\n{4,}` → `\n\n\n` 把多余空行压回 2 行。
2. **搬移必须逐字复制，不能凭印象重写**：手写 `_term_whitelist/_term_blacklist/_term_blacklisted`
   时漏了 `_TERM_BLACKLIST_BUILTIN`（内置黑名单）和 `try/except + log.exception`，
   `tests/test_blacklist_reclass.py` 立刻 7 条红。已按 `git show HEAD:` 原文恢复。
3. 跨模块拆分后，**同模块互调不再经过打桩面**（`term_index` 内部调自己的 `_term_blacklist`），
   凡是桩打在 app 名字面上的行为要保持一致，就得让调用继续走 `app.*`。
4. `tests/test_jm_direct_guards.py::_import_with_state` 用 `subprocess.run(text=True)` 按
   cp936 解码子进程输出，而 `import common` 会把 stdout reconfigure 成 UTF-8
   → `UnicodeDecodeError: 'gbk' codec can't decode byte 0xa1` → `stdout is None`。
   与本次重构无关，属测试自身缺陷，顺手补 `encoding="utf-8", errors="replace"`。
5. 统计口径：旧文档写"970 处（routes 351 · services 617 · panel 2）"是 `grep -o 'h()\.'`
   **含注释/文档同形文字**的数。3.6.242 那次于是把 351 写进了标题（已就地改为 343），
   `docs/optimization-plan-2026-11-03.md` 与 `docs/architecture.md` 一并统一为 **952**。

**改动**
* `services/` 19 个文件：`h().xxx` → `app.xxx` + 函数内 `import app`，删失效的 `from panel.host import h`。
* 新增 `services/term_index.py`、`services/work_identity.py`；`services/identity.py` / `scan.py` 改为再导出。
* `panel/safecover.py`：`enabled()` 改 `app.CFG`，panel 里最后一个 `h()` 用户清零。
* `tests/test_crawl_dup.py`：原来把整个 `crawl_dup.h` 换成假模块注入假库，改为
  `monkeypatch.setattr(app, "get_library", ...)`（打桩面回到真实对象上）。
* 文档：`docs/architecture.md` §四铁律、§6.1、§6.2（新增 4 条坑）、§五 services 表（行数刷新 + 两个新模块）；
  `docs/optimization-plan-2026-11-03.md` B1 标记完成；`panel/host.py`、`routes/host.py`、
  `routes/__init__.py`、`services/inbox_import.py`、`services/identity.py` 的说明文字同步。
* 版号三轴：`VERSION` / `PANEL_VERSION` / `static/index.html`（52 处 `?v=`）3.6.242 → 3.6.243。

**验证**
* `pytest tests/ -q` → **2304 passed**（批一走 `-k` 子集 582 项抓出 `crawl_dup` 的 7 条打桩断链、
  修好后全绿；批二 + identity 拆分再跑全量 2304；批三 + scan 拆分后最终 2304）。
* `python scripts/quality_gate.py` → 通过（419 文件 / 10 个函数债务在预算内）。
* `python -m py_compile app.py panel/safecover.py routes/host.py services/*.py` → ok。
* 残留检查：`grep -rn "from panel.host import h\|h()\." routes/ services/ panel/` 只剩
  `panel/host.py`（本体）与 `routes/host.py`（再导出）的文档文字。

**未做**：`h()` 本体与再导出**保留**——`tests/test_module_alias.py` 拿它守"按名解析、不按值捕获"
这条契约，外部脚本也可能在用。真要删除，得同步改这两处并通知外部使用者，收益不抵风险。


## 2026-11-03 · 面板 3.6.242 / APP 3.7.114（未变）/ API 1 · Stage B 第一批：routes 14 个域消除 343 处 `h()`（WorkBuddy/DeepSeek-V4.1-Flash）

接着 3.6.241 的解环，把 `routes/*` 里 **343 处 `h()` 调用（12 个文件；theme/pair 两个域本来就是零）**
全部换成
**函数内 `import app` + `app.xxx`**。改动性质是纯搬移：逻辑、注释、打桩目标一字未改。

**落地时撞到的第一个坑（推翻了原方案）**：本想改成模块级 `import app`，一跑测试立刻炸——

```
ERROR tests/test_remote_route.py
routes\remote.py:43: in <module>  import app as _app
app.py:760: in <module>  _m.register(app)
AttributeError: partially initialized module 'routes.remote' has no attribute 'register'
```

routes/* 是在 app.py 执行到一半时被导入的；测试直接 `import routes.remote` 时，
会反过来触发 app.py，而 app.py 又去 `import routes.remote`（此时还没有 `register`）。
**`h()` 存在的第二个理由就是这条循环导入**（第一个是 `__main__`，已由 3.6.241 修掉）。
所以一律写在函数体内——静态可见，且不参与导入期求值。

**为什么不直接依赖 `services.*`（更"正确"的依赖方向）**：逐个核过，probe 域 7 个符号
**全部**被测试 `monkeypatch.setattr(app, "probe_search"/...)` 打桩；`SAFE_IMAGES` 10 处、
`find_work`/`_lib_touch` 等同理。绕过 app 这层间接 = 打桩静默失效（不报错、只是不生效），
正是 3.6.55 当初引入 `h()` 要避免的事。所以保留 `app` 间接层，只把"按名 `sys.modules` 查找"
换成"显式 import"。

**顺带的结构收益**：`routes/authors.py::api_author_aliases_post` 插入 `import app` 后到 51 行，
超 50 行预算 1 行。没有靠压行数糊过去，而是把其中"别名归一链"抽成独立纯函数
`_canon_alias_pair(kind, alias, canonical)`——主函数降到 ~35 行，cc 同时下降，
4 个"别名与正名相同"分支收敛到一处。

**改动清单**
- `routes/{library,media,authors,meta,originals,crawl,inbox,manage,manage_circle,admin,probe,pair,remote,theme}.py`：
  `h().x` → `app.x`，每个用到的函数首行 `import app`；删除 `from routes.host import h`。
  其中 `probe.py` 的 `mutating` 改为直接 `from panel.http import mutating`（真实定义处，
  不经 app 的再导出，该符号无打桩）。
- `tests/test_routes_remote_guards.py`：删掉一条 `setattr(rr.h(), "CFG_PORT_BIND", ...)`——
  `rr.h()` 返回的就是 app 模块，与下一行 `setattr(app, ...)` 打的是同一对象，属重复打桩。
- `routes/__init__.py`：设计约束重写（"禁止 import app" → "只能写在函数体内 + 为什么"），
  域清单补全为 14 个 / 102 端点（原文档写"10 个域 / 74 端点"，早已漂移）。
- `docs/architecture.md` §6.1 已在 3.6.241 同步；本次补上"循环导入"这一层理由。

**未做（Stage B 第二部分）**：`services/` 侧还有约 600 处 `h().xxx`（19 个文件，
`index_cache` 120 / `scan` 77 / `manage` 74 为大头）。那部分函数间互相调用更多、
循环风险更高，按依赖从少到多单独推进；`panel/host.py` 与 `routes/host.py` 因此暂时保留。

**验证**
- `pytest tests/ -q` → **2304 passed**（改前 2304 / 改中一度 34 failed 均为 `getattr(h(), …)`
  这类非 `h().` 形态漏替换，已修）。
- `python scripts/quality_gate.py` → 通过（417 文件 / 10 项债务）。
- 死链检查：`grep -rn "h()\." routes/*.py` 仅剩文档文字；`routes/*.py` 已无任何
  `from routes.host import h`。


## 2026-11-03 · 面板 3.6.241 / APP 3.7.114（未变）/ API 1 · Stage A 解环：模块名归一，`h()` 改为显式导入（WorkBuddy/DeepSeek-V4.1-Flash）

起因：外部评估指出「分层是搬家、依赖没有反转」——`panel/host.py::h()` 按名去
`sys.modules` 里抓 `app`，全仓 881 处 `h().xxx`（实测值，评估方报的是 556）对静态分析
完全不可见，依赖图成环、重构只能靠"打桩点"清单。本次只做**解环**这件先决的事，不动业务逻辑。

**根因不是"没有 app factory"，是模块名**：`python app.py` 时本模块是 `__main__`，
任何 `import app` 都会把 app.py 再执行一遍（第二个 Flask 实例 + 第二份 `state` + 第二次线程启动）。

**方案调整**：原本打算新增 `run.py` 入口，读代码后否掉了 —— 启动链路有三处硬绑文件名：
`launcher_proc.py` 的启动命令、它按"命令行带 app.py"枚举孤儿进程的清理逻辑、
`services/panel_admin.py` 的 `os.execv(sys.executable, sys.argv)` 自重启。改文件名要同步改
"启动/杀进程/自重启"三条链，漏一条的表现是"停止服务停不掉"，风险远大于收益。

**改动**
- `app.py` 顶部（docstring 后、第一个业务 import 前）加模块名归一：
  `if __name__ == "__main__": sys.modules.setdefault("app", sys.modules["__main__"])`。
  此后 `import app` 命中缓存、不再二次执行；`python app.py`、启动器、自重启、`python -c "import app"` 全部照旧。
- `panel/host.py::h()`：先查 `sys.modules`（快路径），缺失时 `import app as _app`（显式）。
  **881 个 `h().xxx` 调用点一处未改**，`monkeypatch.setattr(app, ...)` 语义不变。
- `tests/test_module_alias.py`（新增）：子进程隔离守护上述契约——`sys.modules["app"] is __main__`、
  `import app` 同一对象、`state` 共享、Flask 实例存在；另有一条守 `h()` 必须按名解析而非按值捕获。
- 文档同步：`docs/architecture.md` §6.1 重写（从"为什么不能 import"改为"为什么现在可以"），
  第四节"不得 `import app`"铁律改为"技术上已安全，写法仍按域分批推进"。
- 新增 `docs/optimization-plan-2026-11-03.md`：外部评估的逐条核实 + 分阶段计划。
  核实中**证伪一条**——评估方说 `meta_store._ensure_columns` 用 `except: pass` 吞列迁移失败，
  实际 3.6.239 已改为「复查并发重复列 + `log.critical` + `raise`」。
- 版号三轴同步：`PANEL_VERSION` / `VERSION` / `static/index.html` 全部 3.6.240 → 3.6.241
  （前端无实质改动，`?v=` 同步只为满足 `test_static_boot` 的三处一致性检查）。

**验证**
- `pytest tests/ -q` → **2302 passed**（改前改后各一次全量；评估方报的"2294 error"是其
  沙箱 `os.listdir` 权限问题，本机无此现象）。
- `python scripts/quality_gate.py` → 通过（416 文件 / 10 项函数债务在预算内）。
- 子进程实测：`python -c` 模拟 `__main__` 执行后 `import app` 拿到同一对象、`state` 是同一份。

**不做**：不动 `routes/*`、`services/*` 的任何调用点——显式化按域分批（计划文档 Stage B），
一个域要么不动、要么做完。


## 2026-11-02 · 面板 3.6.240 / APP 3.7.114（未变）/ API 1 · 测试文件重复定义清理：5 文件 13 处，并固化检查（WorkBuddy/DeepSeek-V4.1-Flash）

用户让清掉 `test_meta_store.py` 里那两个重复的 prune 用例。清的时候顺手扫了全仓，
**同类残留共 5 个文件 13 处**：

| 文件 | 重复定义 |
|---|---|
| `tests/test_meta_store.py` | `_seed_works`、`test_sync_scan_refuses_mass_prune`、`test_sync_scan_still_prunes_normal_deletes` |
| `tests/test_crawl_probe.py` | `_no_cover_warm`、`test_jm_cover_url_uses_alive_mirror`、`test_lock_cover_prefers_search_thumb` |
| `tests/test_immediacy_and_title.py` | `_seed_full_title_work` + 3 条用例 |
| `tests/test_search_relax.py` | 3 条用例 |
| `tests/test_app_source_guards.py` | `test_shelf_can_recover_downloads_from_disk` |

### 一、危害：覆盖被悄悄砍半

pytest 收集时同名函数**后一个覆盖前一个**，前一份等于不存在。所以
`test_meta_store.py` 看起来有 4 条 prune 用例，实际只跑 2 条 —— 而报告上没有任何提示，
"4 passed" 和 "2 passed" 长得一样。这类残留多半来自合并/复制粘贴，且**新加的那份未必是
更全的那份**。

### 二、先比对，再删

不是"看起来像"就删：用 `ast` 取每个定义的源码区间 + `difflib` 逐对比较，**13 处全部逐字
相同**才删第二份、保留第一份。若内容不同，删错就等于丢掉一块覆盖 —— 那种情况要人工合并。

### 三、踩了个坑（记下来）

第一遍按 `def` 行删，**漏掉了 `@pytest.fixture` 装饰器行**：装饰器留在原地，叠到了下一个
函数上 → 收集期 `ValueError: @pytest.fixture is being applied more than once`。
`git checkout` 恢复后重做，删除起点改成 `min(装饰器行, def 行)`。

### 四、固化：新增一条结构性检查

`tests/test_engineering_rules.py::test_no_duplicate_definitions_in_tests` —— 扫
`tests/*.py` 的模块级重名定义，有就红，并列出"文件 + 函数名"。
反向验证：故意注入一条同名用例，立刻报
`[('test_search_relax.py', ['test_blank_only_query_never_matches_everything'])]`。

### 验证

全量 **2302 项通过**（清理前 2301，新增的是上面那条检查本身；**没有少跑任何用例**，
说明删掉的确实都是被覆盖的冗余），`quality_gate` **416 个文件通过**，版本三处同步 `3.6.240`。


## 2026-11-02 · 面板 3.6.239 / APP 3.7.114（未变）/ API 1 · 修 meta.db 列迁移静默吞异常：补不上 sha1 列就不交连接（WorkBuddy/DeepSeek-V4.1-Flash）

用户指出的具体隐患（另一位代理发现）：

```python
def _ensure_columns(c):
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(works)")}
        if "sha1" not in cols:
            c.execute("ALTER TABLE works ADD COLUMN sha1 TEXT")
            c.commit()
    except Exception:
        pass
```

已登记在预算里的静默异常，但它守在最不该静默的位置。

### 一、后果链

库被锁（两进程同时首启、备份/杀软短时占用）→ `ALTER TABLE` 失败 → `pass` 吞掉 →
`_connect()` 照常把连接交出去、还缓存进 `_CONN` → 此后**任何读写 `sha1` 的地方**以
`no such column: sha1` 炸在很远的位置（一次扫描跑到一半、或某个面板请求）→ 日志里一个字都没有。

排查时的现象是"用着用着就报错"，看不出根因是启动时那一次迁移没成。

### 二、改法：不是加一行日志，而是"补不上就别交连接"

- 缺列是**必炸**状态，所以失败要停在 `_connect()` 里：记一条 `CRITICAL`（表名 + 列名 +
  原始 SQLite 错误）后**抛出**。早炸在建连处，错误直接指向根因；只记日志而继续返回连接，
  等于把故障挪到几十行之外。
- **并发首启**要容忍：`duplicate column name` 说明另一个进程刚把列加上，复查一次 `PRAGMA`
  确认后放行 —— 否则两个进程同时启动会互相把对方判死。
- `_connect()` 在建连失败时关掉半成品连接再抛（原来失败会泄漏一条连接），且**不缓存**
  `_CONN`，下次调用能重试。
- 顺手清掉同文件另外两处 `except Exception: pass`（`close()` 与 `_connect()` 里关旧连接的），
  改成窄异常 `sqlite3.Error` + `_close_quietly()`：符合 §4.4「资源清理类可以静默，但必须
  显式写出窄异常 + 说明」，且不再计入静默异常预算。

### 三、搬到 `services/db_bootstrap.py`

`meta_store.py` 修完顶到 409 行有效代码（上限 400）。按纪律的"拆"路径，把列迁移整体搬到
`services/db_bootstrap.py`（那里本来就是"首启引导"：`migrate_config` / `_migrate_aliases` /
`_migrate_dissolved` / `_migrate_artist_circles`），`meta_store._ensure_columns` 只留一行转发
（延迟 import，避免与 `db_bootstrap` 的 `import meta_store` 形成模块级循环）。

`meta_store` 409 → **396**，`db_bootstrap` 46 → **61**，两边都在预算内；
静默异常 `meta_store` **3 → 0**。

### 四、验证

- 新增 `tests/test_meta_store_migrate.py`（7 条）：新库有列 / 老库补列 / **锁定时抛出并
  留 CRITICAL** / 并发 `duplicate column` 放行 / 其他 OperationalError 仍抛 /
  **建连失败不缓存连接且可重试**。
- 判据有效性反向验证：把 `raise` 改回不抛，那两条"必须抛出"的用例立刻变红。
- 真库真锁实测两轮：`BEGIN EXCLUSIVE` → 抛 `database is locked`、`_CONN` 仍为 `None`；
  只读库 → 抛 `attempt to write a readonly database`、不缓存。
- 全量 **2301 项通过 / 55.49 秒**；`quality_gate` **416 个文件通过**；三处版本号同步 `3.6.239`。
- `docs/engineering-discipline.md` §3.3 与 §4.4 的静默异常数同步为 **26 处**（原写 30，
  实测基线 29；本次销掉 3 处，口径注明"生产 `.py`，不含 `tests/` 与 `_logs/`"）。


## 2026-11-02 · 面板 3.6.238 / APP 3.7.114（未变）/ API 1 · P2 收口：E站直连 23%→70%；`crawlers/` 18 个文件全部有判据（WorkBuddy/DeepSeek-V4.1-Flash）

最后一个文件，也是最大的一块（88 点）。

| 模块 | 点 | 首测 | 现在 |
|---|---|---|---|
| `crawl_ehentai.py`（种子路 + 逐页路 + 整包校验 + 条目回执） | 88 | 20（23%） | **62（70%）** |

### 一、这一层三个"失败了却算成功"的翻面

- **`_verify_zip` 的三个 `return False`**：分别管"过小"、"条目损坏（`testzip()`）"、
  "不是 zip"。翻成 True 之后**损坏包、非 zip 文件、几百字节的残包都会算成品**落进收件箱，
  而且 `existing_duplicate` 此后判"库里已有"，再也不会补。
- **`_bt_download` 的 `proc.returncode != 0` 写成 `==`**：aria2c 正常退出（0）反而被判失败
  —— 每个种子都"下载失败"，只能退回逐页路（慢十倍）；同函数的两个 `return True/False`
  翻面则直接反过来：**aria2 报错了算成功，收件箱里是个空目录**。
- **`_fetch_torrent_files` 的 `if not files` 去掉 `not`**：种子下完但目录里没有图片时会
  继续往下走，最后打出一个空 zip 并判成功。

### 二、逐页路：错误页会被当成图片存下来

```python
if data and len(data) > 1024 and "text/html" not in (ctype or "").lower():
```

三个条件任一处写错，站点的 509/限流页面（4KB HTML）就会以 `0001.jpg` 落盘 ——
包能打开，第 1 页是乱码。配套的 `nl` 换源（`if not tried_nl and p["nl"]`）写成 `or`
则永远不再换源；`tried_nl=True` 那个实参翻 False 会变成**无限递归**。

`_pick_torrent` 的种子校验（`len(data) < 512 or b"d4:infod" not in data[:4096]`）同理：
写成 `and` 只查体积，一个 4KB 的 HTML 错误页会被当种子写盘、再交给 aria2c 报"不是种子"。

### 三、剩下的 26 个（分类）

- **19 个是 `print(..., flush=True)`**：E站这条路每条都打日志（页进度、BT 进度、失败原因），
  面板的爬取进度靠 stdout 实时读（没有 `-u` / `PYTHONUNBUFFERED`）。这些点在测试里被
  print 探针统一处理，剩下几条落在没被用例走到的分支上。
- **7 个等价或难观察**：`sys.dont_write_bytecode`（不写 .pyc）、
  `_aria2_exe` 里 `json.load(f) or {}`（空配置与缺配置同结果）、
  `_img_ext` 的 URL 扩展名优先（打桩数据里 URL 始终带扩展名）等。

### 四、`crawlers/` 全景（18 个文件 / 596 点）

| 文件 | 点 | 首测 → 现在 |
|---|---|---|
| `wnacg_text` / `wnacg_match` / `wnacg_base` | 28 / 60 / 21 | 0% / 0% / 57% → **100% / 87% / 100%** |
| `ids_common` / `wnacg_search` / `wnacg_net` | 9 / 37 / 32 | 67% / 43% / 34% → 78% / **97%** / **97%** |
| `wnacg_download` / `crawl_wnacg` | 44 / 43 | 27% / 21% → **93% / 98%** |
| `crawl_jm_direct` / `crawl_jm_ids` / `crawl_nh_ids` | 51 / 9 / 14 | 33% / 未加载 / 14% → **94% / 89% / 93%** |
| `crawl_nh_direct` / `crawl_ehentai` | 65 / 88 | 17% / 23% → **98% / 70%** |
| `eh_api` / `nh_api` | 39 / 21 | 67% / 48% → **100% / 90%** |
| `recrawl_raw` / `retry_all_failed` / `nhentai_bridge` | 23 / 4 / 8 | 未加载 → **96% / 75%** / 豁免 |

杀死 **511** 点（85.7%）；未杀的 85 个里，**40 个是 `print(flush=True)`**（面板实时性的判据，
用探针覆盖了走到的分支），其余 45 个逐条判为等价或不可观察（`sys.dont_write_bytecode` ×8、
try/except 兜底的 `or` ×7、生成器/空表路径 ×9 等）。

### 验证

全量 **2294 项通过 / 64.89 秒**；`quality_gate` **415 个文件通过**；三处版本号同步
`3.6.238`。变异复跑：`crawl_ehentai` 62/88。

**P2 到此收口**：`crawlers/` 18 个文件全部跑过基线、全部有直接 import 的判据文件；
加上此前的 `routes/`（883 点）、`panel/`（219 点）、`common` / `djc_parse`（109 点），
项目主要代码路径的变异分数现在都能对着清单复核。


## 2026-11-02 · 面板 3.6.237 / APP 3.7.114（未变）/ API 1 · P2 第四批：主爬 21%→98%（43 点，1 等价）（WorkBuddy/DeepSeek-V4.1-Flash）

`crawl_wnacg` 是整套爬虫的入口（域名解析 → 逐条匹配 → 下载 → 清单回写），43 个变异点
首测只杀 9 个（21%）。

| 模块 | 点 | 首测 | 现在 |
|---|---|---|---|
| `crawl_wnacg.py`（域名解析/站点探测/清理模式/清单/逐条回执） | 43 | 9（21%） | **42（98%）** |

### 一、过期的旧域名永远不回发布页

```python
if cached and not refresh and _domain_fresh(st):
```

三处 `and` 任一处写成 `or`，行为就变成"缓存里有域名就一直用它"——这正是 3.6.158 专门修过的
那个事故（`_state` 里躺着过时的 `www.wn001.cfd`，而发布页早已换成 `.buzz`/`.site`）。
`refresh=True`（`--check-net`）同理：写反后"检查网络"只是又把缓存看了一遍。

### 二、站点可用性三个标记写成 `and`，真实画廊站全被判不可用

```python
return "photos-index-aid" in data or "/search/" in data or "MeiuPic" in data
```

三个标记是**任一到场即可**（前面那个读 64KB、后面那个是页首生成器标记，互为兜底）。
写成 `and` 之后三类页面都判 False，于是"逐个候选域名全试一遍"再抛"所有域名不可达"——
用户看到的是"网络全挂了"，实际只是判据错了。

`_domains_from_release` 的 `rest` 过滤（`h not in newest and not is_release_host(h)`）同理：
写成 `or` 会把最新地址又收一遍（候选里重复），去掉 `not` 则只剩发布页主机、**真正的备用站
反而丢了**。

### 三、并发抓发布页：`shutdown(wait=False)` 的两处翻面

`_release_html` 同时问三个发布页，拿到第一个就走。`wait=True` 会在退出时 join 另外两个
（注释里记着实测 44 秒）；`cancel_futures=False` 则让没发完的请求继续占线程。
`_run_entry` 的 `if not hit` 与两个 `return True/False` 翻面后果与 `crawl_jm_direct` 同款：
**没找到的算成功**（清单把它的行删掉），或找到了算失败（每轮重下）。

### 验证

全量 **2255 项通过 / 63.86 秒**；`quality_gate` **414 个文件通过**；三处版本号同步
`3.6.237`。变异复跑：`crawl_wnacg` 42/43（剩 1 个 `sys.dont_write_bytecode` 等价）。

**进度**：`crawlers/` 13 个文件已补、累计杀死 **474** 点。只剩 `crawl_ehentai`(88, 23%，
69 个存活，其中 19 个是日志 flush)。


## 2026-11-02 · 面板 3.6.236 / APP 3.7.114（未变）/ API 1 · P2 第三批：E站API 67%→100%、网络层 34%→97%、搜索层 43%→97%（WorkBuddy/DeepSeek-V4.1-Flash）

剩五个文件里的三个（都是"网络/解析"层，判据模式相近，一并做掉）。

| 模块 | 点 | 首测 | 现在 |
|---|---|---|---|
| `eh_api.py`（E站配置/gdata/标签/搜索裁决） | 39 | 26（67%） | **39（100%）** |
| `wnacg_net.py`（通道/超时/重试/声明长度/进度/续传） | 32 | 11（34%） | **31（97%）** |
| `wnacg_search.py`（缩略图/结果解析/页缓存/域名/增量翻页） | 37 | 16（43%） | **36（97%）** |

### 一、续传写成 `or`，包能打开但内容是坏的

`fetch_download` 里最关键的一行：

```python
append = bool(resume_from) and getattr(r, "status", 200) == 206
```

`and` 写成 `or` 之后，服务端**明明回了 200（不支持 Range）也会以追加模式打开** ——
旧内容 100 字节 + 新内容 50 字节拼在一起，zip 还能打开，内容错位；`== 206` 写成 `!=` 则
反过来，能续的时候从头重写（白下几百 MB）。`resume_from > 0` 写成 `<=` 更隐蔽：
每次全新下载也带一个 `Range: bytes=0-` 头。

同一个文件的 `_progress_due` 四个运算符（`>= 0.5`、`or`、`and`、`>= expected`）也全在这轮
钉住 —— 判反以后要么一次都不报（看板不动），要么每个 256KB 块都报（回调刷屏）。

### 二、`_abs_src` 把站内资源拼成假图床地址

```python
if not src or src.startswith("data:") or src.startswith("http"):
```

三段写成 `and` 后，`userpic/1.png`、`themes/a/b.png` 这类**站内相对路径**会被当成图床地址，
`lstrip("/")` 再补 `https://` —— 卡片显示成裂图。封面判定

```python
if (alt and alt.group(1).lstrip().startswith("[")) or 'width="240"' in tag:
```

的 `or` 写成 `and` 后**永远认不出封面**，退回页面上第一张图（往往是横幅或 base64 占位）。

### 三、页缓存与域名冷却的方向都反了

- `if hit and time.time() - hit[0] < PAGE_TTL`：`and` 写 `or` 会变成"每次都算命中"，
  换词还看旧结果；`<` 写 `>=` 则永远重抓（两段式加载（先 `pages=1` 出首屏、再 `pages=0`
  抓全）白挂）。
- `alive = [d for d in out if _DOWN.get(d, 0) < now]`：`<` 写 `>=` 后**只试正在冷却的域名**，
  正常的反而不试；`return alive or out` 写 `and` 则全冷却时返回空表（直接报"没有可用域名"）。

### 四、E站配置：与 3.6.235 的 `wnacg_base` 同款

`_load_eh_cfg` 的四条 `X or cfg.get(...)` 写成 `and` 后，`.eh_secrets.json` /
`crawl_config.json` 里的 cookie 与镜像域名**永远读不到**（配了还是匿名、还是默认域名）。
`if not (cookie or home)` 那一层写成 `and` 后，只设了其中一个环境变量也会去翻文件，
把另一个字段从文件里补上 —— 与"环境变量优先"的语义不一致。

### 五、没杀的 3 个（等价）

- `wnacg_net.head_size` 的 `cr = r.headers.get("Content-Range") or ""`：整个函数包在
  `try/except Exception` 里，`None.strip()` 的异常会被吞掉，返回同样的 `None`。
- `wnacg_search._abs_src` 的第一个 `or`：`data:` URI 的第一段（`data:image`）不含点，
  变异后仍落到"不是图床地址"那条分支。
- `_declared_size` 的 `cl and cl.isdigit()`：`str(None).isdigit()` 是 False，
  空值路径两种写法同结果；非数字长度（`"unknown"`）已补用例钉住。

### 验证

全量 **2224 项通过 / 62.52 秒**；`quality_gate` **413 个文件通过**；三处版本号同步
`3.6.236`。变异复跑：`eh_api` **39/39**、`wnacg_net` 31/32、`wnacg_search` 36/37。

**进度**：`crawlers/` 12 个文件已补、累计杀死 **432** 点。剩最后两个：
`crawl_wnacg`(43, 21%，34 个存活) 与 `crawl_ehentai`(88, 23%，69 个存活)。前者是域名解析
+ 清单回写 + 逐条回执，与已做完的 `crawl_jm_direct` 同构；后者最大，含标题/扩展名/
zip 校验/页收集四块。


## 2026-11-02 · 面板 3.6.235 / APP 3.7.114（未变）/ API 1 · P2 第二批：N站直连 17%→98%、基础层 57%→100%、API 层 48%→90%（WorkBuddy/DeepSeek-V4.1-Flash）

接着 3.6.234 往下推，这轮三个文件。

| 模块 | 点 | 首测 | 现在 |
|---|---|---|---|
| `crawl_nh_direct.py`（N站直连：state/凭证/直链/CDN 逐页/整包校验/条目回执） | 65 | 11（17%） | **64（98%）** |
| `wnacg_base.py`（配置回退/域名过滤/请求限速） | 21 | 12（57%） | **21（100%）** |
| `nh_api.py`（搜索解析/作品身份键/语言优先/候选裁决） | 21 | 10（48%） | **19（90%）** |

### 一、N站直连：这一层错了，坏包会静默进收件箱

- **`_verify_zip` 的两个 `return False` 翻 True**：一个管"条目损坏（`testzip()` 有坏项）"，
  一个管"不是 zip"。翻掉之后**损坏包、非 zip 文件都算成品**，落进 `_inbox` 后再也不会补。
  第三个 `return False` 在 `os.path.getsize` 的 `except` 里 —— 翻成 True 会让"读不到"变成
  "是成品"，路径写错都发现不了。
- **`_zip_pages` 的断点复用判据**：`os.path.exists(final) and os.path.getsize(final) > 0`。
  `and`→`or` 时，对一个还不存在的页会去 `getsize` 直接抛 `FileNotFoundError`；
  `> 0`→`<= 0` 时每一页都判"没下好"，远端白跑一遍全量重下。
- **`_process_entry` 的 `if not title or not meta.get("pages")`**：三处写法（`not title`、
  `or`、`not pages`）任一处翻面，要么**正常条目全被判"无标题或无页面"**，要么反过来
  —— 空页面的条目也去下载，白等一整轮。配套的 `return False` 翻 True 更直接：
  没标题的条目被算成功，清单把它的行删掉。
- **`_fetch_zip` 的 `num_pages` 三级回退**（`num_pages or len(pages) or 0`）：写成 `and`
  后页数变 0，`_verify_zip(zpath, 0)` 里的"缺页"检查等于失效 —— 只下了 3 页的包也算完整。
- **`_zip_pages` 的进度条条件**（`i % 10 == 0 or i == len(pages)`）：两个 `==` 写成 `!=`
  会变成**每一页都打一行**（11 页的包打 10 行），面板日志被刷屏。

### 二、基础层：用户改了 config，程序还在用默认值

`_load_crawl_cfg` 的三条回退是 `环境变量 > crawl_config.json > 内置默认`。
`X or Y` 写成 `and` 之后，**上层的值永远读不到**：设了 `WNACG_PROXY` 还是走默认代理、
配了 `domains` 还是连内置那四个域名、`PART_TTL_HOURS` 永远是 24 小时。`BUILTIN_DOMAINS` 同理。

另外 `hosts_in` 的三段过滤（`not host or host in _SKIP_HOSTS or host.endswith(_SKIP_SUFFIXES)`）
写成 `and` 之后，Cloudflare / jsDelivr / 发布页自身都会进域名候选 —— 后面 `_site_ok` 会逐个
去验证，等于每轮多花几个请求去确认"这不是画廊站"。

`_throttle` 的 `if dt < wait` 写成 `>=`：距上次请求已经很久了反而要再等一次（每次请求都白等）。

### 三、API 层：字段回退一断，元组全变空

`nh_search` 的四个字段回退（`it.get("id") or ""`、`japanese_title or ""`、
`english_title or ""`、`num_pages or 0`）写成 `and` 后，**返回的四元组全空**：
gid 空 → 下载无从谈起；页数 0 → 上面的完整性校验失效。

`_work_key(jp, en)` 的 `for t in (jp or "", en or "")` 是"同一部作品的不同语言版本"的身份键。
写成 `and` 后只有英文版的条目身份键为空 → **中文优先策略失效**（3.6.172 那条用户要求），
本该下 `[中国翻訳]` 的结果下回来 `[英訳]`。

### 四、2 个没杀（等价）

- `nh_api.nh_post_json` 的 `ensure_ascii=False`：只影响请求体里的中文是否被转义，
  服务端 `json.loads` 两种都认。
- `nh_search_variants` 的 `if b and b not in bases`：空基底进了 bases 也产不出候选
  （`"".split()` 是空表），与 `wnacg_match` 那处同理。

### 验证

全量 **2146 项通过 / 54.17 秒**；`quality_gate` **410 个文件通过**；三处版本号同步
`3.6.235`。变异复跑：`crawl_nh_direct` 64/65、`wnacg_base` **21/21**、`nh_api` 19/21。

**进度**：`crawlers/` 共 507 点，已补 9 个文件、累计杀死 **326** 点（含 3.6.233 的 87 点）。
剩 5 个待补 + 1 个豁免：
`crawl_ehentai`(88, 23%)、`crawl_wnacg`(43, 21%)、`eh_api`(39, 67%)、`wnacg_search`(37, 43%)、
`wnacg_net`(32, 34%)；`nhentai_bridge`(8) 是历史遗留、文件头写明职能已被取代。


## 2026-11-02 · 面板 3.6.234 / APP 3.7.114（未变）/ API 1 · P2 收口第一批：下载层/直连/索引/重爬 27%·33%·14% 起跑 → 93%·94%·93%；先修变异器「入口守卫」（WorkBuddy/DeepSeek-V4.1-Flash）

按 3.6.233 修正后的标准（"这一行错了，是重跑一次，还是留下一个错的东西"），先把
`crawlers/` 剩下 15 个文件的基线全部跑了一遍。**第一轮就有 5 个文件跑不完**：全部中止在
`pytest 内部错误（退出码 3）`，一个分数都拿不到。

### 一、先修变异器：`if __name__ == "__main__":` 不能变异

中止原因不是测试差，而是**变异器自己制造的死循环**：把 `==` 改成 `!=` 之后，
`crawl_jm_direct` / `crawl_nh_direct` / `crawl_ehentai` / `crawl_wnacg` / `crawl_nh_ids`
这些 cli 模块**在被 pytest import 的那一刻就真的执行 main()** —— argparse 解析 pytest 的
argv 后 SystemExit，或者直接开爬，测试进程当场死。整轮中止，连"哪一条错了"都看不到。

`collect()` 现在跳过所有含 `__name__` 与 `__main__` 的行。按行文本认（项目里的入口守卫
都是单行写法），不占 `collect` 的复杂度预算。三条自测钉住：单行守卫不产出变异点、
缩进写法同样排除、普通 `if a == b` 照旧产出。

> 顺带记一笔：我第一版用 AST 判 `Compare.left.id == "__name__"`，行数把 `scripts/mutate.py`
> 顶到 405 行（上限 400 有效代码），改文本匹配 + 合并 `continue` 后回到 400 以内。

### 二、两处真 bug：断点文件损坏时，任务根本起不来

`crawl_jm_direct.py` / `crawl_nh_direct.py` 的 `_load_state` 里，两条告警写的是
`"…：%%s" % JM_STATE_FILE`。`%%s` 是字面量，`%` 格式化找不到占位符 → **TypeError**，
从 `except` 里再抛出去。注释写的是"损坏的断点绝不能静默丢弃"，实际比丢弃更糟：
**断点 JSON 一坏，整个任务直接崩在启动阶段**，用户只看到"起不来"。四处（两文件各两条）
改回 `%s`，并各补一条用例钉住"坏断点 → 打一条可读告警 → 按空状态继续"。

### 三、六个文件补测

| 模块 | 点 | 首测 | 现在 |
|---|---|---|---|
| `wnacg_download.py`（直链/断点续传/三道校验/成品终判） | 44 | 12（27%） | **41（93%）** |
| `crawl_jm_direct.py`（JM 直连：state/清单/搜索裁决/命名） | 51 | 17（33%） | **48（94%）** |
| `crawl_nh_ids.py`（N站索引：条目解析→标题→定向下载） | 14 | 2（14%） | **13（93%）** |
| `crawl_jm_ids.py`（禁漫索引：ID→标题→定向下载） | 9 | 未加载 | **8（89%）** |
| `recrawl_raw.py`（日文原版重爬为中文版，**会删原版**） | 23 | 未加载 | **22（96%）** |
| `retry_all_failed.py`（失败词条重试，改 state） | 4 | 未加载 | **3（75%）** |

存活的共 12 个，逐条说明见下；其余全部杀死。

**最危险的几处**（都是"改错了不报错，只是留下错东西"）：

- **`recrawl_raw._recrawl_one` 的 `if not dest:`**：去掉 `not` 之后，**下载失败时仍然会
  `os.remove(raw_file)` 删掉日文原版** —— 用户那边就是"文件没了，也没有新的"。这个脚本
  是整个爬虫里唯一会删用户文件的地方，而它此前连一条测试都没有（变异器只会报"这批测试
  没加载该模块"）。
- **`wnacg_download._check_download` 的三道闸**：体积下限、压缩包魔数、服务端声明总长。
  任何一道失效，半成品就落进 `_inbox`，此后 `existing_duplicate` 把它当"库里已有"，
  **该词条永久判成已爬、再也不会补**。头注释里专门写过这个事故（3.5.1）。
- **`_pick_name` 的文件名优先级**：`FILE_NAME` > `?n=` > 页面标题 > `aid`。写成 `and` 后
  名字恒为 `aid<数字>`，或已经被 `<title>` 覆盖，或变成 `xxx.zip.zip` —— 落盘名错了，
  收件箱与去重都认不出这是哪一部。
- **`_resume_offset` 的跨 URL 续传**：`.part.src` 记的若是别的候选 URL，拼出来的包**能打开、
  内容是错的**。`have >= size_hint` 写成 `<` 则对已经传完的断点继续续传。
- **`crawl_jm_direct._rewrite_lists`**：`kept` 的过滤条件是
  `not (ln.strip() and ln.strip() in done_all)`。`and`→`or` 会删掉**未完成**的词条，
  去掉 `not` 会只留已完成的 —— 两种都把用户的待爬清单清空。
- **`crawl_nh_ids` 的四个 `if not X:`**：`if not gid` 写成 `if gid` 之后，**一搜到 ID 就抛
  「N站搜索无匹配」**，整条词条路径全废（每一条都记失败）。

**12 个没杀的分类**：

- **等价 5 个**：`sys.dont_write_bytecode = True`（两处，只影响是否写 .pyc）、
  `_resume_offset` 的 `exists(part) and exists(marker)`（外面有 try/except 兜底，两种写法
  都归到 `have = 0`）、`search_variants` 的 `if stripped and …`（空 bases 不进 ladder，
  因为 `"".split()` 是空表）、`retry_all_failed` 的同一处。
- **只影响日志的 flush 7 个**：面板的爬取进度就是靠 stdout 实时读的（没有 `-u`/`PYTHONUNBUFFERED`），
  所以 `flush=True` 丢了会让进度条滞后到任务结束。这类点用"print 探针"统一覆盖，
  断言被调用过的每一次 print 都带 `flush=True`；剩下几条在没被执行到的分支上。

### 四、另外 9 个文件：只记基线，不补

| 模块 | 点 | 首测 | 备注 |
|---|---|---|---|
| `eh_api.py` | 39 | 26（67%） | 解析 + 候选裁决，已有基础覆盖 |
| `wnacg_base.py` | 21 | 12（57%） | 域名/发布页解析 |
| `nh_api.py` | 21 | 10（48%） | N站匹配裁决 |
| `wnacg_search.py` | 37 | 16（43%） | 搜索页解析 |
| `wnacg_net.py` | 32 | 11（34%） | 网络层/进度 |
| `crawl_wnacg.py` | 43 | 9（21%） | 域名解析 + 清单回写 |
| `crawl_ehentai.py` | 88 | 20（23%） | E站直连（离库下载为主） |
| `crawl_nh_direct.py` | 65 | 11（17%） | N站直连 |
| `nhentai_bridge.py` | 8 | 未测 | **历史遗留**：文件头写明职能已被 `crawl_nh_ids` 取代 |

`crawlers/` 合计 **507 个变异点**，本轮把基数摸清并收掉其中 145 点。

### 验证

全量 **2065 项通过 / 59.34 秒**；`quality_gate` **407 个文件通过**；三处版本号同步
`3.6.234`。变异复跑：`wnacg_download` 41/44、`crawl_jm_direct` 48/51、`crawl_nh_ids` 13/14、
`crawl_jm_ids` 8/9、`recrawl_raw` 22/23、`retry_all_failed` 3/4。

**下一步**：`crawl_ehentai`(88) 与 `crawl_nh_direct`(65) 是剩下两块最大的，其中标题/扩展名/
zip 校验/页收集属于"留下错东西"；`wnacg_net` 的断点续传同理。逐个补。


## 2026-11-02 · 面板 3.6.233 / APP 3.7.114（未变）/ API 1 · 计划修正：P2 按"纯函数 / 联网编排"重划；三个纯逻辑文件 0%→100%、0%→87%（DeepSeek-V4.1-Flash）

用户 2026-11-02 问「P2 只记分不补测试，这是为什么」。回顾 3.6.212 定的理由（"爬虫域错了重跑
即可"）后，发现它有两处站不住：①3.6.223 我自己已经把 `routes/probe`、`crawl`、`remote` 补到
100%（它们原属 P2）；②`crawlers/` 19 个文件里混着两类东西——纯逻辑（标题解析、匹配打分、
清单回写）和联网编排。前者的错误后果是**留下一个错的东西**（作品被规范成错误的名字、
A 的内容存成 B 的名字），与"删档"同级。

于是把分界线从"目录名"改成**"这一行错了，后果是重跑一次，还是留下一个错的东西"**，
先做 `crawlers/` 里三个纯逻辑文件。

| 模块 | 点 | 基线 | 现在 |
|---|---|---|---|
| `ids_common.py`（清单/对照表/state） | 9 | 6（67%） | 7（78%） |
| `wnacg_text.py`（标题解析与匹配打分） | 28 | **0** | **28（100%）** |
| `wnacg_match.py`（搜索页解析 + 候选裁决） | 60 | **0** | **52（87%）** |

### 一、这三块错了会怎样

- **`wnacg_text.parse_entry`**：词条 → (搜索词, 标题, 归一键)。标题取错，作品就被规范成
  错误的名字；`_norm_key` 错，同一部作品的两个写法对不上。
- **`wnacg_text.match_score`**：词条与站点标题的相似度。**分算高了 → 抓回一部不相干的作品，
  然后按词条命名落盘 —— A 的内容存成 B 的名字**，这是最难事后发现的一种错。
- **`wnacg_match.version_rank`**：中文+无修正 3 > 无修正 2 > 中文 1 > 其他 0。顺序反了
  就是"明明有中文版，下回来的是日文版"。
- **`wnacg_match.find_gallery` 的 `set(exclude_aids or ())`** 写成 `and`：传了排除列表反而被
  清空 —— **已经下过的作品会被再下一次**。
- **`followed < 2` 写成 `>= 2`**：建议词完全不跟进（匹配率悄悄下降），或反过来无限跟进
  （一次搜索滚成十几次请求）。

### 二、8 个没杀的（分类说明）

- **只影响日志的两处**（`eff < 0.85` 的低分提示、`_suggests(...)` 的日志分支）：改的是"记不记
  这一行"，不影响返回值 —— 要杀只能去断言日志文本，成本收益不划算。
- **死路/等价四处**：`_suggestion_relevant` 的包含判定（`_norm_key` 会在两侧补分隔符，
  短词走不到该分支）、`cn_checked.get(aid, False)` 的默认值与 `or`（标题标记与站点分类
  在测试数据里总是同真同假）、`if suggs and followed < 2`（内层还会再判一次）。
- **`_norm_key(term or "")` 写成 `and`**：term 为空与 term 命中标题时的 `_token_bonus`
  得分相同（need/hits 同步变化），观察不到差异。

### 三、补的测试（81 条）

- `tests/test_wnacg_text_guards.py`（31 条）：`parse_entry` 的五种输入形态、标题取块的
  三条规则（最长块 / 展会括号 / 竖线截断 / 回退词条）、`_is_sequel` 的六种标记与"括号要剥
  但内容不能吃"、`_base_title`、`match_score` 的四档、`_token_bonus` 的双命中与长度门槛。
- `tests/test_wnacg_match_guards.py`（50 条）：版本四档与覆盖、中文判定、搜索页解析
  （`<em>` 高亮、同 aid 取更长、无 title 属性）、建议词提取与解码、建议词相关性五档、
  查询词变体去重、`_MatchCtx` 的 eff/key/acceptable（常规档、中文放宽、严格档）、
  池子合并与排除、建议词跟进上限、`_harvest` 的收工与"不该收工"、`_verify_cn` 只复核前 3、
  `_verdict` 两档阈值、`find_gallery` 的默认档位与排除、缩略图记忆。
- `tests/test_ids_common.py`（+1 条）：state 里的中文不能被转义。

所有出站的 `fetch` 一律打桩，**没有一条测试联网**。

### 验证

全量 **1960 项通过**，耗时 **60.43 秒**；`quality_gate` **401 个文件通过**；
三处版本号同步 `3.6.233`。变异复跑：`ids_common` 7/9、`wnacg_text` **28/28**、
`wnacg_match` **52/60**。

**进度**：`crawlers/` 剩 16 个文件（约 500 点）全是联网编排（`*_net` / `*_api` / `crawl_*`），
按修正后的标准只跑基线记分，不再补测试。下一步先把它们跑一遍把分数记下来。


## 2026-11-02 · 面板 3.6.232 / APP 3.7.114（未变）/ API 1 · P1 收口：`text` 90%→95%、`archive` 89%→94%；`panel/` 全部扫完（DeepSeek-V4.1-Flash）

`panel/` 最后两个文件。两个都不是"低分待补"，而是**高分里的漏点**——正因为整体覆盖好，
剩下的那几条才更值得看清。

| 模块 | 点 | 基线 | 现在 |
|---|---|---|---|
| `text.py`（空白/符号/括号/文件名清洗/词条归一） | 21 | 19（90%） | **20（95%）** |
| `archive.py`（压缩包句柄 / 重试 / 页缓存 / 视频临时文件） | 36 | 32（89%） | **34（94%）** |

### 一、`text.py`：不能把"只开了头"的括号当包裹剥掉

`strip_wrappers` 的判据是 `s.startswith(op) and s.endswith(cl) and len(s) > 2`。
三处 `and` 任何一处写成 `or`，像 `[未闭合` 这种用户手填的畸形串就会被当成"整段被包裹"
而剥成 `未闭合` —— **悄悄改掉用户输入的括号**（而这函数跑在命名与解析两条路上）。

另一处 `if s == before: break` 写成 `!=` 是等价：那只是"收敛循环多跑几轮"，第二轮后字符串不再变化。

### 二、`archive.py`：两个"永远到不了"的返回，一条链式 or 的后半段

- **`return False, last`（132 / 152 行，循环外）是死代码**：`for i in range(tries)` 里，
  最后一次 `i == tries-1` 时 `i < tries-1` 为假、走的是 `except` 里的那个 `return False, last`；
  只有 `tries=0`（没有调用方这么传）才会落到循环外。改 `False`→`True` 当然观察不到。
  **这不是等价变异，是死代码**——顺手记下来，以后要清理的话这两行可以删。
- **`if n < 0 or n >= len(pages)` 写成 `and`**：首页往回翻一页会读到**最后一页**，
  请求第 999 页直接 `IndexError`。
- **`pg.get("z") or pg.get("r") or ""` 的第二个 `or` 写成 `and`**：只影响 `z` 为空、
  `r` 有值的那条路（`r and ""` → 空路径 → 白页）。**第一版用例只用 `z` 键测，
  所以没杀掉** —— 链式表达式的每个 `or` 都要有"只有它非空"的用例，这条写进本轮教训。
- **`return False, last` 改 `True`（`except` 分支里的那个）**：改名/移动失败却回成功，
  上层以为改好了，作品会同时存在于新旧两个位置。

### 三、补的测试（15 条）

- `tests/test_text_guards.py`（10 条，新文件）：六种"只开一半"的括号原样返回、
  三种完整包裹正常剥、内部括号不被剥。
- `tests/test_archive_guards.py`（+5 条）：改名/移动失败必须回 `False` 且带原因、
  越界页（负下标与超界）回空三元组、`z` 键页与 `r` 键页各自读得出来。

### 验证

全量 **1878 项通过**；`quality_gate` **399 个文件通过**；三处版本号同步 `3.6.232`。
变异复跑（text：新文件 + 三个解析/标题测试，基线 102 项 → **20/21**；
archive：四个既有测试 + 新增，基线 44 项 → **34/36**）。剩余 3 个均为上述死代码/收敛等价。

### 四、`panel/` 到此全部有判据

12 个文件、共 219 个变异点：`paths` 25、`images` 70、`text` 21、`archive` 36、`naming` 18、
`audio` 18、`state` 9、`terms` 8、`pages` 7、`deps` 4、`safecover` 2、`variants` 1
（`http` / `host` / `__init__` 0 点）。除 7 个已说明的等价/死代码外全部杀死。

**下一步**：P1 已无剩余；后面是 P2 基线（`crawlers` 581、`launcher_*` 168、`services` 其余），
按原计划只记分数不补测试。


## 2026-11-02 · 面板 3.6.231 / APP 3.7.114（未变）/ API 1 · P1 补充：音声作品 78%→89%（18 点，2 个等价）（DeepSeek-V4.1-Flash）

`panel/audio.py`（18 点）：音频轨清单 + lrc 歌词解析，APP 3.0.1 的音画同步靠它。
基线 **14/18**，剩下四个全是同一形态 —— `kind == "archive" and 扩展名 in (".zip", ".cbz")`
的 `and` 翻成 `or`。

### 一、这个形态为什么危险

`or` 之后，"是不是压缩包"与"扩展名像不像压缩包"变成二选一：

- 目录名带 `.zip` 的**文件夹作品**（解压残留的常见形态）会被送进 `zipfile.ZipFile()`
  → 对目录打开抛异常 → `except` 返回空表 → **整部作品一条音频都没有**，
  歌词同理（`_audio_lrc_for` 的同一个条件）。
- 反过来，"kind 说是压缩包、扩展名却不是 zip"（`.rar`）会进 zip 分支，虽然结果也是空表，
  但走的是异常路径。

修复方式不是加防御，而是把判据钉准：测试里把作品目录**真的命名为 `folder.zip`**
（这本来就是用户机器上的常见残局），于是"两个条件必须同时成立"变成可观察的。

### 二、没杀的 2 个（等价）

两处 `elif w.get("kind") == "folder" and os.path.isdir(path)`（37 / 108 行）翻成 `or` 后，
差异只出现在"kind 不是 folder、但路径恰好是个目录"这种**不会被 make_work 产出的数据**上；
合法作品里 `kind == "folder"` 与 `isdir(path)` 永远同真同假，所以测不出来。

### 三、补的测试（2 条）

`tests/test_audio_work.py`：文件夹作品的轨清单（按 `natural_key` 排、非媒体文件不参与）、
同名 stem 的 lrc 能找到并解析（GBK 编码、时间戳毫秒化）。

### 验证

全量 **1863 项通过**，耗时 **55.51 秒**；`quality_gate` **398 个文件通过**；
三处版本号同步 `3.6.231`。变异复跑：**16/18 杀死**，2 个为上述等价。

**进度**：`panel/` 剩 2 个文件（`archive` 36（早期做过 94%，待按新口径复跑）、`text` 21）。


## 2026-11-02 · 面板 3.6.230 / APP 3.7.114（未变）/ API 1 · P1 补充：命名契约 78%→89%（18 点，2 个被下游收敛的等价）（DeepSeek-V4.1-Flash）

`panel/naming.py`（18 点）是**用户可见的命名契约**（README「文件名规范格式」）：
`[無修正] (展会) [社团 (个人)] 标题 【汉化组】 (原作) [其他词条]`。基线 **14/18（78%）**，
剩下四个都是"空值/重复"边界。

### 一、四个边界

- **`a.get("uncensored", False)` 的默认值翻成 `True`**：解析结果里没有这个键时，
  老实本分的作品被自动打上 `[無修正]` 前缀 —— 这是个会写进文件名、再被扫描器读回来的标记。
- **`(a.get("groups") or [])` 写成 `and`**：表单没带 translator 栏时本该沿用解析出的汉化组，
  变异后变成空表 —— **重命名一次就把【汉化组】弄没了**（而这正是用户手动补信息的场景）。
- **`if a.get("bare") and a["bare"] not in v["other_terms"]` 写成 `or`**：没有待定词条时也会进分支。
- **`if v["personal"] and f"({personal})" not in v["circle"]` 写成 `or`**：社团名里已经带着
  个人名时又拼一次。

### 二、后两个为什么杀不掉（等价，且是"好消息"）

这两处改错后的输出分别是"标题 `[]`"和"`[社团 (个人) (个人)]`"，而 `canonical_from_fields`
最后一步过 `repair_name()` —— 它的职责正是收敛**嵌套/重复/空括号**，于是错值在上层被抹平，
最终字符串与正确结果完全一致。换句话说：这两条判据在当前实现下**不可观察**，
因为有兜底把那类脏值吸收了。真正要防的是兜底之外的形态（已在别的用例里钉住）。

### 三、补的测试（4 条）

追加到 `tests/test_naming_panel.py`：缺 `uncensored` 键不出前缀、translator 回退到解析出的
汉化组（且断言夹具确实解析出了汉化组，避免"空对比"）、无待定词条时不产生多余括号
（断言**整体等于**"标题"而不是"不含 None"——第一版就是因为断言太宽放过了 `[]`）、
社团名已含个人名时不重复。

### 验证

全量 **1861 项通过**，耗时 **55.36 秒**；`quality_gate` **398 个文件通过**；
三处版本号同步 `3.6.230`。变异复跑（`test_naming_panel` + `test_routes_library_guards`，
基线 55 项）：**16/18 杀死**，2 个为上述被 `repair_name` 收敛的等价变异。

**进度**：`panel/` 剩 3 个文件（`archive` 36（早期做过 94%，待按新口径复跑）、`text` 21、
`audio` 18）。


## 2026-11-02 · 面板 3.6.229 / APP 3.7.114（未变）/ API 1 · P1 补充：panel 四个小件扫平（deps / safecover / pages / terms / state）（DeepSeek-V4.1-Flash）

`panel/` 里五个不到 150 行的小文件，点数少但都是地基：**基线合计 2/31（6%）**。

| 模块 | 点 | 基线 | 现在 |
|---|---|---|---|
| `deps.py`（可选依赖探测） | 4 | 0/4 | 2/4（2 个本机等价） |
| `variants.py`（字形折叠） | 1 | 1/1 | 1/1 |
| `safecover.py`（内测模式封面替身） | 2 | 1/2 | **2/2** |
| `pages.py`（多版本作品检测） | 7 | 0/7 | **7/7** |
| `terms.py`（原作词条与跳过规则） | 8 | 1/8 | **8/8** |
| `state.py`（进程状态容器） | 9 | 0/9 | 6 杀 + 3 超时 |

### 一、挖出来的形状

**`pages.py`（7 个点全存活）**
- `str(pg.get("p") or "")` 写成 `and`：目录型作品的页路径全变空串 → `relpath("")` 得到 `"."`
  → 没有 `/` → **每一页都被跳过**，多版本检测永远返回空（RJ 包的日文版/汉化版只显示一半）。
- `if "z" in pg or "r" in pg` 写 `and`：zip 页（有 `z` 无 `r`）被当成目录页，整包只剩单版本。
- `len(v) >= 5` 写 `<`：把 3 页的组也当版本；`len(vers) >= 2` 写 `<`：两个版本被判成一个。

**`terms.py`（8 个点存活 7）**
- `_norm(str(s or "")).replace(...)` 写成 `and`：非空词条一律变空串，**所有真实社团都会被判成
  "平台标记"**（`FANBOX` 那条规则的镜像灾难）。
- `data.get("originals") or []` 写 `and`：config.json 里写的原作名**整批失效**。
- `_skip_term` 的三段 `or`：判漏"汉化组/無修正/禁漫" → 作品被归进一个叫"汉化组"的分区。
- `log.debug(..., exc_info=True)` 写 `False`：config 写坏时只剩一句话，查不出为什么。

**`safecover.py`**：占位封面的 `conditional` 去掉 → 开关一切换就全量重传（固定 ETag 白设）。

**`state.py`**：`index_loaded` / `scan_state["running"]` / `known["ready"]` 的初值写成 `True`
→ 首启动被当成"已加载"、扫描状态显示"在跑"、词条表显示"已就绪"；
`index.get("works") or {}` 写 `and` → `len(None)` 崩在快照接口上。

**`deps.py`**：`PIL_OK` / `RAR_AVAILABLE` 的初值。

### 二、三个"超时"为什么不算存活

`state.py` 的 `rescan["pending"]` / `reconcile["pending"]` / `reconcile["running"]` 三个初值
翻成 `True` 后，`app.py` 在 **import 时**就把状态标成"有后台任务"，于是 `conftest` 的
`wait_rescan_quiet()` 在每个用例前都等到超时 —— 测试根本跑不完，单点 60 秒被杀掉。
这**不是"改错了不红"**，而是"改错了直接卡死"，检测到了、只是形式是超时；
按 3.6.219 的口径超时不进分母，所以这里单列说明。

### 三、两个"本机等价"（deps）

`PIL_OK = False` / `RAR_AVAILABLE = False` 的**初值**翻成 `True` 在本机测不出来：这台机器装了
Pillow 与 rarfile，`try` 分支成功后会把它们重新赋成 `True`，初值被覆盖。
只有"依赖没装的机器"才暴露（`PIL_OK=True` 但 `PILImage is None` → 所有封面 500）。
判据本身写的是"标志必须与 `PILImage is not None` 一致"，在缺依赖的环境里会自动生效。

### 四、补的测试（44 条）

- `tests/test_panel_core_guards.py`（15 条）：两个标志与导入结果一致、占位图的 304/关闭/响应头、
  多版本检测的六种形状（两目录、根级散页、不足 5 页、单组、zip/rar 条目、空输入）、
  状态容器的默认值与索引形状、`index_works`/`snapshot` 容忍缺键、`reset_index` 不动 loaded。
- `tests/test_terms_guards.py`（29 条）：平台标记命中/不命中、六类噪声词必跳过、真实词不跳过、
  内置名单与映射一一对应、config 合并与去重、坏 config 带异常栈、缺 config 与非数组不抛。

### 验证

全量 **1857 项通过**，耗时 **56.54 秒**；`quality_gate` **398 个文件通过**；
三处版本号同步 `3.6.229`。

**进度**：`panel/` 剩 4 个文件（`archive` 36（早期做过 94%，待按新口径复跑）、`text` 21、
`naming` 18、`audio` 18）。


## 2026-11-02 · 面板 3.6.228 / APP 3.7.114（未变）/ API 1 · P1 补充：图片层 49%→94%（70 点，4 个等价）（DeepSeek-V4.1-Flash）

`panel/images.py` 是 `panel/` 里最大的一个（490 行 / 70 点），**基线 34/70（49%）**。
封面与低带宽转码的"结果形状"有测试，但**缓存与判路的边界**没有——错了的表现是
"封面每刷一次重解一遍"、"手机在外面还是下 9MB 原图"、"缓存涨到几个 G 也不清"。

### 一、挖出来的形状（四块）

**判路（`_is_tailnet_ip` / `client_wants_low` / `_tailnet_direct_map`）**
- `a == 100 and 64 <= b <= 127` 写成 `or`：`100.1.x` 也被当 Tailscale 网段（低带宽判断乱套）。
- `cand == "tailscale" or os.path.exists(cand)` 两个方向：`==` 写反会去跑一个不存在的路径；
  `or` 写 `and` 则连 PATH 兜底那条都选不上，**探测永远是空映射**。
- TTL 判据 `now - at < ttl` 写 `>=`：缓存永不命中，每个图片请求都去问一次 `tailscale status`
  （一页 20 张封面 = 20 次 CLI）。
- `data.get("Peer") or {}`、`TailscaleIPs or []`、`isinstance(ip, str) and ...`：
  任何一处写反都会让**整张直连表变空**（异常被 `except` 吞掉，看起来"就是没直连"）。

**低带宽转码**
- `not PIL_OK or not data` 写 `and`：没装 Pillow 也照样去解码。
- 动图判定 `is_animated and n_frames > 1` 的两侧：普通图片被当动图送进 GIF 分支
  （体积反而变大，甚至失败）。
- 帧时长 `duration or 100` 写 `and`：`int(None)` 让**整张动图转码失败**（回退成原图 9.8MB）。
- `loop` / `optimize` 丢了：动图只播一次、JPEG 体积大 5~10%。
- `_flatten_alpha` 的 `mode != "RGB"` 写反：RGBA 存 JPEG 直接抛；灰度图原样进 JPEG，
  部分安卓解码器显示成**一片黑**。
- `_low_cache_write` 的 `makedirs(exist_ok=True)` 写 `False`：缓存目录已存在（第二次转码）
  就抛，**缓存永远写不进去**。

**缓存清理**：`total <= MAX` 写 `>`（没超限也删光）、`<= MAX*0.8` 写 `>`（删过头）。

**封面缓存链**（单独一个文件）：
- 磁盘键写错 → 每次请求重新解码；源文件改动后键不变 → 改完图还是旧封面。
- 静图固定写 `键.jpg`、动图写 `键_anim+源扩展名`：槽位写错就永远命不中。
- **LRU 逐出方向** `popitem(last=False)` 写 `True`：把**刚放进来的**扔掉，读一页等于没缓存。
- 压缩包源的动图必须落 `_anim` 再发文件；`.jpg` 源走到动图分支说明解码失败，
  **不能落盘**（原字节不可复用）。
- `read_cover` 的 `if not payload` / `kind == "file"` 写反：`open(None)` 崩、或把路径当字节回。

### 二、踩到的坑（写进流程）

模块级常量（`THUMB_MAX_BYTES`）只能靠 `importlib.reload` 测，而 reload 会把
`cover_cache` 换成**新对象**——别处（`app.py`）持有的旧引用当场对不上，
实测直接把 `test_page_cover` 的 LRU 用例打红、变异器以"基线红了"拒绝开工。
改成**干净子进程**里 import 后读常量，主进程一点不受影响。

### 三、补的测试（62 条，两个文件）

- `tests/test_images_guards.py`（39 条）：网段边界 8 档、`?img=` 三档覆盖、
  局域网/中继/直连、TTL 命中与过期、Peer 解析与非字符串 IP、静图缩放大图并落盘、
  第二次命中磁盘、RGBA 合白底、灰度转 RGB、收益不足放弃、空/坏字节、无 Pillow、
  动图保留多帧、单帧走静图分支、无 `is_animated` 属性、帧时长缺失、`loop`/`optimize`、
  两个缓存的"没超限不删/超限删最旧/目录不存在不抛"、exe 探测两条、缓存目录已存在仍可写、
  常量读配置（子进程）。
- `tests/test_images_cover_guards.py`（23 条）：磁盘键的文件/压缩包区分与 mtime 失效、
  两种落盘槽位、LRU 条数与字节双限、同键替换后计数仍准、无封面、静图缩略落盘与进内存、
  第二次命中内存（不碰磁盘）、zip/rar 源、rar 不可用时不读、文件源动图发原文件、
  压缩包源动图写 `_anim`、`.jpg` 源不落盘、磁盘命中不读源、源缺失、
  `read_cover` 的四条分支。

### 四、没杀的 4 个（等价）

- `_frame_durations` 的 `duration or 100`（146 行）：整句在 `try` 里，`int(None)` 抛异常后
  `except` 也 append 100，**两条路径结果相同**。
- `_cover_disk_write(..., anim=False)` 的默认值（324 行）：所有调用方都显式传 `anim=`。
- `json.dumps(cover, ensure_ascii=False)`（365 行）：只影响内存 key 的字符串表示，不影响命中。
- `_cover_disk_hit` 的 `src_ext and src_ext not in (".jpg", ".jpeg")`（408 行）：
  `.jpg` 源多查一次不存在的 `_anim.jpg`，结论不变。

### 验证

全量 **1813 项通过**，耗时 **57.48 秒**；`quality_gate` **396 个文件通过**；
三处版本号同步 `3.6.228`。变异复跑（两个新文件 + 四个既有图片测试，基线 91 项）：
**66/70 杀死**，4 个均为上述等价变异。

**进度**：`panel/` 剩 10 个文件（`archive` 36（早期已做 94%，待按新口径复跑）、`text` 21、
`naming` 18、`audio` 18、`state` 9、`terms` 8、`pages` 7、`deps` 4、`safecover` 2、`variants` 1）。


## 2026-11-02 · 面板 3.6.227 / APP 3.7.114（未变）/ API 1 · P1 补充：文件名解析器 97%→100%（61 点全杀，补两个空参数边界）（DeepSeek-V4.1-Flash）

`djc_parse.py`（61 点）。3.6.224 已经把 `test_parse_guards.py` 从 34% 补到 **97%（59/61）**，
本轮是收尾的两个"空参数"边界——两个都是短路链，改成 `and` 后**正常输入完全看不出来**，
只在空值时报错，而这两种空值恰好都会**改坏文件名**。

### 一、两个存活点

- **`_lead_paren_circle` 的 `if not name or not primary_bracket` 写成 `and`**：
  早退条件从"任一侧缺"变成"两侧都缺"。于是 `(社团甲) []` 这种形状能匹配上正则、
  `m.group(2).strip()` 归一后正好等于空串，与"空画师"判成相等 —— **凭空认出一个前置括号社团**
  （作品被归到一个不存在的社团下）。
- **`rename_personal_in_name` 的 `not fname or not old or not new or old == new` 写成 `and`**：
  几乎永不早退，空 `old` 会一路进到 `_replace_author_token`。那里判的是
  "这段 strip 后等于 old"——空 old 正好命中**空段**，于是 `[社团甲 ()]` 被改成
  `[社团甲 (作者丙)]`：一次误传就把作者**凭空写进文件名**（而这只函数负责的是改名，
  写进去就落到磁盘上了）。

### 二、补的测试（5 条）

追加到 `tests/test_parse_guards.py`：`(社团甲) []` + 空画师必须 `None`、
`rename_personal_in_name` 三种空参数组合原样返回、以及**空括号槽不能被 new 填上**
（`[社团甲 ()]` 保持原样）。

### 验证

全量 **1751 项通过**，耗时 **54.58 秒**（上一版报的 120 秒确实是这台机器的 I/O 抖动：
这轮回到 54 秒，`quality_gate` 也从 8.8 秒回到 2 秒级）；`quality_gate` **394 个文件通过**；
三处版本号同步 `3.6.227`。变异复跑（`test_parsing` + `test_parse_guards`，基线 80 项）：
**61/61 全杀**。

**进度**：`panel/` 剩 11 个文件（`images` 70、`archive` 36、`text` 21、`naming` 18、
`audio` 18、`state` 9、`terms` 8、`pages` 7、`deps` 4、`safecover` 2、`variants` 1）。


## 2026-11-02 · 面板 3.6.226 / APP 3.7.114（未变）/ API 1 · P1 补充：`panel/paths.py` 32%→100%（25 点全杀）（DeepSeek-V4.1-Flash）

`panel/` 第一个：`paths.py`（路径 / 目录枚举 / 体积）。**基线 8/25（32%）**，现 **25/25**，
补 `tests/test_paths_guards.py` 7 条。

### 一、存活点暴露的四类"改错也不红"

- **`follow_symlinks=False`（64 / 68 / 84 行）**：改成 True 后，符号链接会被当成本体枚举——
  链接出去的外部目录整棵吸进文库，链成环时递归到 `MAX_DEPTH` 才停。真跑一次才看得出，
  单测里根本没有符号链接。判据：给 `os.scandir` 喂假条目，断言每次判定都传了
  `follow_symlinks=False`（`_entry_size` 的 `stat` 同理）。
- **`list_rar_images` 三条过滤（109 / 115 / 117 行）**：`if not RAR_AVAILABLE` 去掉 not →
  装了 rarfile 的机器反而永远返回空；目录条目（末尾 `/`）混进页列表会多出空白页；
  `file_size > 0` 写成 `<=` 会把非空条目全过滤掉。用假 `RarFile` 一次判完
  （顺序 + 自然排序）。
- **`_is_root_loose`（174–177 行）**：`root or ""` 写 `and`（root 恒为空）、`not root or not path`
  写 `and`（root 为空时不早退，转而拿 `abspath("")`＝当前工作目录去比，于是"正好放在
  `_app` 里的包"被判成散包）、`==` 写 `!=`（判断整体取反）。判错会让待定词条印证时
  误锚 / 不锚 `_group`，作品 key 跳变、阅读进度丢。
- **`_cached_size`（229–237 行）**：`p.get("p") or p.get("z") or p.get("r")` 键序写 `and`
  → 只认 `p` 键的旧索引体积全变 0；`not f or f in seen` 写错 → 空值和重复项都被计入，
  文件夹作品体积翻倍。判据：一个目录里三个键各一条 + 一条重复 + 一条空值，断言总和。

### 二、验证

变异复跑（新文件 + `test_empty_page_entries` / `test_inbox` / `test_inbox_guards` /
`test_scan_incremental` / `test_scan_guards`，基线 86 项）：**25/25 全杀**。
全量 **1746 项通过**；`quality_gate` **394 个文件**通过；三处版本号同步 `3.6.226`。

**进度**：`panel/` 剩 12 个文件（`images` 70、`archive` 36、`text` 21、`naming` 18、
`audio` 18、`state` 9、`terms` 8、`pages` 7、`deps` 4、`safecover` 2、`variants` 1、
`http`/`host`/`__init__` 0 点）。
## 2026-11-02 · 面板 3.6.225 / APP 3.7.114（未变）/ API 1 · P1 补充：`common.py` 10%→100%（48 点全杀）；变异器补「import 期崩溃也算杀死」（DeepSeek-V4.1-Flash 接手断点）

`common.py` 是 `routes/` 之后 P1 补充的第一个底层模块，**基线只有 10%（5/48）**。它是全项目的
地基：配置解析错了就是"config.json 里写了不生效"，落位名工具错了就是"同一社团建出两个只差
一个符号的目录"。本版 **48 点全杀**，补 `tests/test_common_guards.py` 58 条。

### 一、挖出来的形状（存活点集中在五块）

- **`sys.dont_write_bytecode = True`（第 21 行）**：本进程里断言**永远看不出错**——`tests/conftest.py`
  早就把它置 True 了，等 `common` 再置 False 也不影响这条断言。改成在**干净子进程**里
  `import common; print(sys.dont_write_bytecode)` 验证。这条错了的后果是变异器读到旧 `.pyc`、
  分数全是假的。
- **`ensure_dir` 的 `exist_ok=True`（53 行）**：改成 False 后第二次建目录抛 `FileExistsError`，
  而函数自己 `except OSError: pass` 吞掉了——目录照样在，行为"看起来没变"。只能**看参数**：
  给 `os.makedirs` 打桩断言 `exist_ok=True`。
- **`crawl_log` 三处**：`print(..., flush=True)` 改成不刷 → pythonw 下"爬虫在跑但界面一行日志没有"；
  `ensure_dir(dirname or APP_DIR)` 写 `and` → 日志目录被建成 `_app`；`exc_info=True` 改成 False →
  写盘失败只剩"失败"两个字，查不出为什么（用 `caplog` 判 `record.exc_info`）。
- **`load_config` 三处**：`ROOT_DIR or DEFAULT_LIB_ROOT` 写成 `and` → 明明传了 `--root` 却用默认库；
  `auto_reconcile` 的 `v is False` 写成 `v is True` → config 里写 **true** 反而被当成关闭
  （写 false 那一支恰好等价，所以只在 true 上暴露，第一轮 16 个存活点里它就在）；`thumb_max_bytes`
  的 `if not data.get(...)` 去掉 not → 一填值就直接 return，配置静默失效。
- **`merge_pip_common` 四条**：只认 site-packages（反过滤会让仓库自己的 `common.py` 顶替 pip 版，
  jmcomic 直接崩）、下划线私有名不并入、已有同名不被覆盖、pip 版 import 崩了要回 `False`
  （回 True 会让调用方带着半个模块去跑）。用假 `site-packages/common.py` 造场景。

### 二、变异器修正（另一个窗口修，本版并入库）

`common.py` 的模块级有 `CFG = load_config()`：变异把 `load_config` 改坏时，**测试模块 import 就崩**，
pytest 退出码 3/4、首行 `ImportError while loading conftest`。旧变异器把 3/4 一律当"环境坏了"
抛 `InfraError`，整轮中止——分数根本跑不出来。现在退出码 3/4 且输出含
`ImportError while loading conftest` / `ERROR collecting` 时判 `killed_import`（算杀死，单独计数）。

顺带把 `scripts/mutate.py` 压回预算内（有效代码 404 → 399）：`OP_FLIP` 与 `IMPORT_CRASH_MARKS`
合并成两行、嵌套 `if` 合成一个条件。

### 三、验证

变异复跑（`test_common_guards` + 六个既有 common 相关测试，基线 121 项）：**48/48 全杀，0 存活**
（其中 1 个是收集期崩溃杀死）。全量 **1739 项通过**；`quality_gate` **393 个文件**通过；
三处版本号同步 `3.6.225`。

**进度**：P1 补充还剩 `panel/` 其余 13 个文件（177 点）。
## 2026-11-02 · 面板 3.6.224 / APP 3.7.114（未变）/ API 1 · P1 补充：文件名解析器 34%→97%（61 点，2 等价）（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/` 收完后进 P1 补充，第一个是 `djc_parse.py`（61 点）。**首测 34%（21 杀）**。
`test_parsing.py` 覆盖的是"整条文件名 → 结果"的端到端形状，中间那些**裁决规则**几乎没有直接判据——
它们错了不是崩，是**慢慢把库建歪**。

### 一、挖出来的形状

- **`_lead_paren_circle`（`(社团) [画师] 标题` 的识别）**：三条否决线全无判据——
  版本/媒介标记（DL版 / 同人誌 / sample / raw）、汉化组、展会 `(C97)`、原作名都不能被当社团；
  而且前置括号必须**紧跟**主括号、内容与主括号一致才是这个格式。错了的表现是
  整库多出一堆叫「DL版」的社团。
- **`split_circle_personal` 跳过汉化组**：`t and not is_group_term(t)` 写反后
  `[社团 (某汉化组)]` 会把汉化组当成画师，作者栏里出现汉化组名。
- **`split_circles` 的空段过滤**：`p and p not in out` 写 `or` 后连续分隔符（`A,,B`）
  拆出的空串也进列表 → **上层建一个名字为空的社团目录**。括号内逗号的保护（
  `milkberry，たまかけ屋（如月みゆ，たまかけ）` 不拆）同样靠这条。
- **主括号裁决**：多个方括号时优先选**带 `()`** 的那个；`"(" in b and ")" in b` 写 `or` 后
  **只有左括号**的 `[半括号(]` 也会被选成主括号。
- **`_replace_author_token` 是"整段相等"**：`Rex` 不能被 `Re` 误伤；`changed` 标志决定
  改名要不要落地——写错就是"改 A 的笔名，把 B 也改了"。
- **`rename_personal_in_name` 的四个前置条件**（空文件名 / 空旧名 / 空新名 / 新旧相同）：
  缺一个 `not` 就会把文件改成空名；另外它**只动主括号内**，标题里的同名字样必须原样保留
  ——这条单独有用例（`[社团甲 (A)] A 的冒险.zip`）。
- **`_apply_lead_paren` 只在 bare 时提升**，且开头带「禁漫」的括号是本系统标记不是社团；
  **`_primary_bracket_text` 不重复追加 personal**（社团名里已含 `(A)` 时不能再拼一次）。
- **`_paren_tags`**：前置 `(社团)` 已当社团就不再记一条 other 标签；合作作品的作者串
  要拆成多条 personal 标签（写一条就搜不到单个画师）。

### 二、补的测试（66 条）

`tests/test_parse_guards.py`：前置括号的六种否决（空、不跟主括号、内容不符、版本标记×4、
汉化组、展会）、`[社团 (画师)]` 拆分与汉化组跳过、作者拆分六种分隔符与去重、社团拆分四种
写法 + 空段过滤 + 括号内逗号保护、主括号裁决（circle / bare / none / 优先带括号 / 半个括号）、
三个 kind 取值函数、作者词条替换（整段相等 / 保留分隔符风格 / 不误伤 Rex）、
文件名改名（半角/全角/裸词条/四个前置条件/无方括号/不在作品里/标题不被替换）、
`parse_filename` 的 circles 与 personal 兼容字段与 tags 两条、`_apply_lead_paren` 三条、
`_primary_bracket_text` 五种形状与不重复追加、`normalize_filename` 三种。

### 三、没杀的 2 个（都核对过，等价）

- **102 行 `if not name or not primary_bracket`** 的第一个 `or` 写 `and`：`name` 为空时
  后面的 `re.match(r"^\s*\(...", "")` 必然不匹配，同样在下一行 `return None`；
- **280 行 `if not fname or not old or ...`** 同理：`fname` 为空时 `re.search` 找不到方括号，
  也会原样返回。

两处都是"早退条件少一个，但下游有等价兜底"，不改变任何可观察行为。

### 验证

全量 **1680 项通过**（1614 + 66）；`quality_gate` **392 个文件通过**；三处版本号同步 `3.6.224`。
变异复跑（新文件 + `test_parsing` / `test_variant_fold` / `test_naming_panel` /
`test_immediacy_and_title`，基线 102 项）：**59/61 杀死**。

**进度**：P1 补充还剩 `common`(47) 与 `panel/` 其余 13 文件(177)。


## 2026-11-02 · 面板 3.6.223 / APP 3.7.114（未变）/ API 1 · P2 提前做完：探测/爬虫/远程启停 12%·35%·23% → 全部 100%；`routes/` 883 点收口（WorkBuddy/DeepSeek-V4.1-Flash）

按计划 P2 本是"只跑基线不补测试"，但三个文件跑出来是 **12% / 35% / 23%**，且存活点清一色是
"回执 `ok`、参数默认值、清单写哪个文件"这类**一眼能补、错了很难查**的地方，就顺手补完了。
`routes/host.py` 是纯再导出，0 个变异点。

| 模块 | 变异点 | 首测 | 现在 |
|---|---|---|---|
| `probe.py`（分区爬取：搜索/封面/勾选/进度/取消） | 33 | 12%（4 杀） | **100%** |
| `crawl.py`（爬虫状态/启停/进度/清单/外接工具） | 37 | 35%（13 杀） | **100%** |
| `remote.py`（远程服务 8766 启停） | 22 | 23%（5 杀） | **100%** |

### 一、挖出来的形状

**`probe.py`**
- **六个 `body.get(...) or 默认值` 写成 `and`**：`site` 变成空串（服务层认不出站点）、
  `kind` 变空、`picks` 变 `None`（服务层直接崩）。用户看到的是"点了下载没反应"。
- **三处 `ok: False` 翻 `True`**：缺搜索词、站点适配未包含、搜索失败都回"成功"。
- **封面的 `max-age=604800` 与"抓不到就 404"**：少了缓存头手机每次都重抓；
  回 200 空图则是"裂图且不留日志"。
- 内测模式两条短路（用户占位图 / `--safe-images`）与占位图的 `conditional`。

**`crawl.py`**
- **三处"未知任务类型"的 `ok: False`**：未知 kind 回成功，前端以为起了任务。
- **`limit` 的 `or 0` / `tool` 的 `or ""`** 写成 `and`：给了"下 5 条"变 0 条、指定下载器变空。
- **`_crawl_write_lists` 的 `kind == "jmdl"` 判反**：直连的**车号**写进**词条**清单文件，
  下次搜索用的是车号当词条——查不到还以为是站点挂了。
- **`_overlay_jobs` 的 `not running and not total` 写 `or`**：`running=True` 但 `total=0` 的
  任务不再被覆盖，进度条停在"未开始"；另外叠加必须传 `False`（带 items 会给六个任务
  各查一遍作品卡片，等于每秒跑一遍全库）。
- 清单只写请求里出现的键（把没出现的也写一遍就是清空用户清单）、`index`/`jm` 同文件、
  保存失败 500。

**`remote.py`**
- **`selfPort` 三级回退的 `or` 写成 `and`**：本进程端口读成 0 → `isSelf` 永远 `False` →
  **在 8766 页面上点"启动"会去再起一个 8766**（抢端口，且它本来就是自己）。
- **`_listening` 的两个 `return` 翻面**：没在跑报"在跑"（点停止什么也没发生）、
  在跑报"没在跑"（启动时再起一个）。
- **`self` / `spawn_failed` 的 `ok: False`**：两个真失败被前端当成功。
- **`_spawn_detached` 的 `close_fds` / `CREATE_NO_WINDOW`**：少了前者面板一关远程服务跟着死；
  少了后者 Windows 上弹一个黑窗。

### 二、补的测试（78 条）

- `tests/test_routes_probe_guards.py`（23）：搜索的词条/kind/site/pages/start 五处参数与
  默认值、body 优先于 query、非法页数归位、站点未包含 400、搜索失败 502、
  封面的长缓存头 / URL 解码 / 抓不到 404 / 内测两条短路 / 占位图 304、
  勾选下载的四个参数透传、进度、取消、`ROUTES` 五条。
- `tests/test_routes_crawl_guards.py`（35）：状态形状与运行中任务、无任务时空日志、
  增量 `since` 从"本次起点"起算、首轮只回尾部 N 行、`kind` 回退；
  启动的两道闸（未知 / 未包含）、limit 与 tool 透传、jmdl 双清单、普通 kind 单清单、
  非数组不写；停止的参数与失败码；进度的 `all` / 未知 kind / 默认 kind；
  快照叠加的三条（覆盖、保留断点、字段拷贝）与"叠加只取轻量状态"；
  清单读写的键映射与失败 500；外接工具表；三个无 body POST；`ROUTES` 七条。
- `tests/test_routes_remote_guards.py`（20）：`selfPort` 四种取值、
  `_listening` 真连接开/关/非法、状态的两端判定、停止的 no-op 与"先回包后动手"、
  启动的 self / 已在跑 / spawn 失败 / 成功四条、子进程的 `close_fds` 与
  `CREATE_NO_WINDOW` 参数、`ROUTES` 三条。

### 三、`routes/` 收口

| 文件 | 点 | 首测 | 现在 |
|---|---|---|---|
| inbox / manage / manage_circle | 38 / 90 / 72 | 45% / 3% / 27% | 100% / 99% / 93% |
| admin / media | 91 / 67 | 5%→68% / 22%→88% | 100% / 100% |
| meta / originals / library | 112 / 85 / 84 | 14% / 58% / 25% | 100% / 100% / 99% |
| pair / authors / theme | 56 / 42 / 54 | 45% / 45% / 39% | 100% / 98% / 100% |
| probe / crawl / remote | 33 / 37 / 22 | 12% / 35% / 23% | 100% / 100% / 100% |
| **合计** | **883** | — | **99.0%**（7 个等价/特殊豁免） |

### 验证

全量 **1614 项通过**（1536 + 78）；`quality_gate` **391 个文件通过**；三处版本号同步 `3.6.223`。
三个模块复跑（各自既有测试 + 新守卫文件 + `test_api_security`，基线 58 / 78 / 30 项）：
**33/33、37/37、22/22 全杀**，无存活。

**关于耗时**：全量这次要 **120 秒**（上一版 53 秒）。查过不是新用例的问题——把三个新文件
`--ignore` 掉后同样的 1536 项仍是 119.93 秒；同期 `quality_gate` 单独跑从 2.4 秒涨到 8.8 秒，
而它是纯标准库的目录扫描。判定是这台机器当前的磁盘 I/O 变慢（Defender 实时扫描 / 盘速），
**与代码无关**，下次在正常状态下复测即可。真正要盯的是 3.6.213 修掉的那两类（真扫库、
真联网），它们没有回归。


## 2026-11-02 · 面板 3.6.222 / APP 3.7.114（未变）/ API 1 · P1 收口：主题端点 39%→100%（54 点全杀）；`routes/` 十一个文件全部有判据（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/theme.py` 首次进变异测试：**54 点杀死 21 个（39%）**。`theme_store` 的纯原语有测试，
**这一层的"哪端、哪张、缓存、回执"没有判据**——正好是"换了背景刷新没变 / 手机上没换 /
删了图还在"这些报障的所在。

### 一、挖出来的形状

- **`?client` 的三级回退**（query → body → `X-Client` → 缺省 `app`）：`str(body.get("client") or "")`
  写成 `and` 后，带 `client` 的 JSON 请求被当成没传，继续看请求头 / 落到默认 `app` ——
  用户在网页上换背景，**手机上跟着变了**（反之亦然，正是按端槽位要防的那件事）。
- **上传校验的两个 `ok: False`**（空或超 8MB、魔数不是 jpg/png/webp）翻成 `True`：
  界面弹"已更新"，实际一个字节都没存；魔数那道更是"任意文件都能当背景图"。
- **三处 `send_file(conditional=True)`**（背景、横幅、图库图）：去掉后 Range 与 304 全失效，
  **背景图每次全量重传**——远程链路上最明显。
- **`ts.copy_path(自定义) or 默认` 写成 `and`**：自定义横幅永远不生效，用户传了新图还是老图。
- **`if not os.path.exists(path)` 去掉 `not`**：默认图缺失时不再回 204，而是拿一个不存在的
  路径去 `send_file`（500）；反过来默认图存在时回 204（空图）。
- **`_bg_apply_gallery` / hero 的 `get_json(silent=True) or {}`**：去掉 `silent` 是 415 的 HTML 页，
  `or` 写 `and` 则是 `name` 恒为 `None` —— 选图永远回「图库中没有这张图片」。
- **`if not path` 去掉 `not`**（hero 选图）：**存在于图库里**的图也回 400。
- **回执 `ok: True` 与两处 `ok: False`**（内置图不可删、图库中没有）翻面。
- 11 条 `ROUTES` 的 `is_mut`（本轮全 `False`：只写 `_state/` 下的主题文件，不碰文库）。

### 二、补的测试（36 条）

`tests/test_routes_theme_guards.py`：`?client`/body/header/缺省/非法五档解析与"body 没写 client 时
继续看头"、背景默认图与自定义副本、Range 206、If-None-Match 304、默认图缺失 204、
上传成功的落库与 active、空字节 / 超限 / 坏魔数三种 400、JSON 选图与选不到 400、
空 JSON body 回 JSON、删除清副本与 active、横幅的自定义优先 / 204 / Range /
选图 / 选不到 / 空 body / 上传 / 删除与 active、图库列表形状、上传入库**不改当前背景**、
图库图 Range 与 404、内置图不可删 400、删图只清"正被选用那端"的 active、
`ROUTES` 整表 11 条。

### 验证

全量 **1536 项通过**（1500 + 36），耗时 **52.85 秒**；`quality_gate` **388 个文件通过**；
三处版本号同步 `3.6.222`。变异复跑（新文件 + 四个既有主题测试 + `test_api_security`，
6 个文件 89 项基线）：**54/54 全杀**，无存活、无等价豁免。

### 三、`routes/` 到此全部有判据

| 文件 | 变异点 | 首测 | 现在 |
|---|---|---|---|
| `inbox.py` | 38 | 45% | 100% |
| `manage.py` | 90 | 3% | 99%（1 等价） |
| `manage_circle.py` | 72 | 27% | 93%（5 等价/特殊） |
| `admin.py` | 91 | 5% → 68% | 100% |
| `media.py` | 67 | 22% → 88% | 100% |
| `meta.py` | 112 | 14% | 100% |
| `originals.py` | 85 | 58% | 100% |
| `library.py` | 84 | 25% | 99%（1 等价） |
| `pair.py` | 56 | 45% | 100% |
| `authors.py` | 42 | 45% | 98%（1 等价） |
| `theme.py` | 54 | 39% | 100% |
| **合计** | **791** | — | **98.9%** |

剩 `probe` / `crawl` / `remote` / `host` 四个文件（原属 P2：爬虫与只读探测，错了重跑即可，
按计划只跑基线不补测试），之后是 P1 补充（`common` / `djc_parse` / `panel` 其余）。


## 2026-11-02 · 面板 3.6.221 / APP 3.7.114（未变）/ API 1 · P1 继续：别名端点 45%→98%（42 点，1 个等价）；修「畸形 JSON 直接 500」（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/authors.py` 首次进变异测试：**40 点杀死 18 个（45%）**。`meta_store` 层的别名 CRUD
有测试，**路由层的参数闸门与回执没有**——而别名登记是"一次错、长期错"：错了不是刷新一下，
是重扫后整批作品挂到错误的名字下。

### 一、挖出来的形状

- **`if not alias or not canonical` 写成 `and`**：只填别名、不填正名也能提交，
  空正名进库 → 重扫时整批作品被归到空名字下。
- **三处"别名与正名相同"的 `ok: False` 翻成 `True`**（笔名/社团/原作各一处，含原作
  **折叠之后**才撞名的那种）：界面弹"已登记"，库里什么都没写，用户以为改完了。
- **`in_db = False` 的初值翻成 `True`**：删一个不存在的别名回"已删除"（界面刷新还在）。
- **`if not in_db and not in_cfg` 里的 `not`**：去掉后，"库里删掉了、config 里没有"这种
  最常见的情形被判成「别名不存在」，**删别名永远 404**。
- **`k != alias` 写成 `==`**（清理 config 迁移遗留）：把**要留的全删了、要删的留下**——
  用户的别名表被这一行整个反过来。
- **`cfg_key` 选错**：删社团别名却清了笔名那张表。
- **`_canon_circle_name(...) if kind == "circle" else _canon_author(...)` 写反**：
  社团别名沿笔名链折叠 → 制造 A→B→A 的环，重扫后两边互相覆盖。
- **`get_library(force=True)` 的 `force`**、原作别名删除后的 `_reload_originals`：
  漏了就"登记成功但这次没生效"，用户要手动重扫才看到结果。
- 3 条 `ROUTES`、两个无 body 的 POST（415 的 HTML 页）。

### 二、顺手修掉一个真 bug：畸形 JSON 直接 500

`_alias_kind()` 里有 `isinstance(body, dict)` 保护，但**调用方紧接着就 `body.get(...)`**：

```
POST /api/author-aliases   body: ["不是字典"]
→ AttributeError: 'list' object has no attribute 'get'   → 500
```

于是任何畸形 body（数组/字符串）都会变成 500 而不是 400。修法：两处取 body 后
`if not isinstance(body, dict): body = {}`（按空体处理，走正常 400 分支）。
这是本轮唯一改动的业务代码，共 4 行；顺带让变异点从 40 变 42（新增两处 `isinstance` 判断）。

### 三、补的测试（27 条）

`tests/test_routes_authors_guards.py`：GET 的默认 kind / 两张表选择 / 非法 kind 回退与反向表、
POST 的两字段「与」关系（三种残缺）、三处同名拒绝（含**折叠后**撞名）、
社团走社团链、原作折叠到规范名、三种 kind 的文案与 force 重扫、原作并入计数、
写库失败 500 且**不重扫**、非 dict body 不崩、无 body 回 JSON、
DELETE 的不存在 404 / 只靠 DB 也删得掉 / config 遗留只清目标那条 / 原作删后重载 /
社团删除不动笔名表 / 删除失败 500、`ROUTES` 三条。

### 四、没杀的 1 个（等价）

`in_db = False`（129 行）：`try` 块里唯一的一条语句就是 `in_db = meta.delete_alias(...)`，
异常时直接 `return 500`——初值在任何路径上都读不到，改不改结果一样。

### 验证

全量 **1500 项通过**（1473 + 27），耗时 **51.06 秒**；`quality_gate` **387 个文件通过**；
三处版本号同步 `3.6.221`。变异复跑（新文件 + 五个既有别名/画师/原作测试 + `test_api_security`，
6 个文件 65 项基线）：**41/42 杀死**，唯一存活为上述等价变异。

**进度**：`routes/` 已完成 **736 点**；剩 **202 点**（`theme` 54，之后 P1 补充与 P2 基线）。


## 2026-11-02 · 面板 3.6.220 / APP 3.7.114（未变）/ API 1 · P1 继续：扫码配对 45%→100%（56 点全杀）（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/pair.py` 首次进变异测试（用 3.6.219 体检过的新版变异器）：**56 点杀死 25 个（45%）**。
服务层（`pair_tickets` / `pair_devices` / `pair_target` / `server_identity`）各自有测试，
但**这条路由自己的组装逻辑没有判据**——而它正好是"手机连不连得上、连的是不是这台机器"那一层。

### 一、挖出来的形状

- **`_port()` 的 `(request.host or "").rsplit(":", 1)[-1]` 写成 `and`**：页面端口永远被忽略，
  二维码里只剩 `config.port → 8766`。**本机 8765 只绑回环**，手机扫到的地址连不上——
  这正是代码注释里专门防的那个坑。
- **`return int(cfg) if isinstance(cfg, int) and cfg > 0 else 8766` 两侧翻转**：
  `> 0` 写成 `<= 0` 会把 0/负数端口编进二维码；`and` 写成 `or` 后，`"abc"` 这种字符串配置
  直接 `int()` 崩在请求里。
- **`_target()` 的两个 `or ""`**（`request.host`、`CFG["pair_url"]`）写成 `and`：
  Host 与手填的 `pair_url` 都变成空串 → 隧道场景选不出可达地址，二维码直接不出。
- **`hasMainToken` 的 `str(CFG.get("token") or "").strip()`** 写成 `and`：明明设了主令牌却回报
  `False`，前端按钮从"轮换"退成"生成"，用户以为令牌丢了。
- **`target.get("ports") or []`**、**`is_loopback_host(request.host or "")`** 同理：
  端口候选清空、本机回环认不出来（配对页显示"没有可达地址"）。
- **claim 的四个别名字段**：`body.get("p") or body.get("ticket")`、`n/name`、`m/machine`、
  `t/knownToken`。写成 `and` 后，用**别名**传值时 `str(None)` 变成 `"None"` ——
  兑换永远回「无效的二维码」；机器码丢了则"APP 重装一次就多一台设备"。
- **三处状态回执** `ok: False` 翻成 `True`：过期（410）/ 已用（409）/ 无效（400）都变成
  "成功"回执，APP 拿着空令牌继续走，后面每一步都 401 且不知为什么。
- **attest 的 `nonce` 别名** `n or nonce` 写 `and` + 长度边界 8~128：挑战恒 400，
  或边界放宽到 7/129 也放行。
- **两个无 body 的 POST**（claim / attest）→ 415 的 HTML 页。
- 6 条 `ROUTES` 的标志位。

### 二、顺手发现（记录，不改）

`routes/pair.py` 的 `register()` **没有接 `mutating()`**——循环里只 `getattr(app, method)(rule)(fn)`，
所以最后那条 `('delete', '/api/pair/devices/<device_id>', ..., True)` 的 `True` 形同虚设。
撤销设备不碰文库文件，**当前行为是对的**；但标志位与实现不一致，以后有人照这个表推断
"它会持扫描锁"就会推错。测试里按现状钉住表内容并写明这处不一致。

### 三、补的测试（37 条）

`tests/test_routes_pair_guards.py`：页面端口优先与四种非法配置的回落、`_target` 收到的
Host / pair_url、info 的 `hasMainToken`/`ports`/`loopback`/`secure`/`link`/指纹且**不含主令牌**、
二维码不可达 409、缺 qrcode 库 500、**payload 只能是 `{i,p}` 且不含主令牌**（假 qrcode 记录
实参）、claim 的三种失败码与两个票据别名、四个设备字段的两个写法各自透传、
attest 的五个 nonce 边界与别名、设备列表 / 吊销 404 / 吊销成功、两个无 body POST、`ROUTES` 六条。

### 验证

全量 **1473 项通过**（1422 + 14 变异器自测 + 37 本轮），耗时 **46.63 秒**；
`quality_gate` **386 个文件通过**；三处版本号同步 `3.6.220`。
变异复跑（新文件 + 七个既有 pair 测试 + `test_api_security`，9 个文件 121 项基线）：
**56/56 全杀**，无存活；脚本自动还原、sha1 一致、无 `.mutbak` 残留。

**进度**：`routes/` 已完成 **694 点**；剩 **244 点**（`authors` 40 / `theme` 54，
之后 P1 补充与 P2 基线）。


## 2026-11-02 · 面板 3.6.219 / APP 3.7.114（未变）/ API 1 · 变异器全面体检：六类「分数说的不是它做的」逐条修掉；library 复跑 84 点 82 杀（WorkBuddy/DeepSeek-V4.1-Flash）

用户 2026-11-02：「另一个窗口在跑变异测试，但测着测着总会发现变异器有这样那样的问题，
我不太放心，现在你这个窗口作为独立调查人对变异器进行彻底的排查和修复」。

立场交代：这一轮**不动业务代码、不补一条测试**，只回答一个问题——`scripts/mutate.py`
吐出来的那个分数，能不能信。六类问题全部先在**临时沙箱**里复现（不碰真仓库），修完各钉
一条自测；自测从 6 条增到 20 条。

### 一、六类"分数不可信"

| # | 症状 | 怎么复现的 | 后果 |
|---|---|---|---|
| 1 | 没有基线校验 | 配一个与该模块无关的失败用例 | 每个变异体都"被杀死" → **假的 100%** |
| 2 | 解释器里没有 pytest | 用 PATH 上第一个 `python`（本机就没装） | `python -m pytest` 返回非 0，同样算杀死 → **假的 100%** |
| 3 | 退出码只分 0/非 0 | `--tests` 指到一个空测试文件 | pytest 退出码 5（没收集到用例）被当成"杀死" → **假的 100%** |
| 4 | 并发无锁 | A 在跑时 B 启动一次（哪怕只是 `--list`） | B 还原并删掉 A 的 `.mutbak`，A 崩在 `FileNotFoundError`；此时被 Ctrl-C，源码永久留在变异态 |
| 5 | `.pyc` 陈旧 | `==`→`!=` 长度不变 + 同一秒内改写 | 解释器复用上一份字节码，**判定的是别的变异体**（实测：磁盘上是 `a != b`，执行结果还是 `a == b`） |
| 6 | 测试集没加载被测模块 | 测试全绿但一次都没 import 它 | 全部"存活"，报告却写"改错了测试也不会红"，看着像测试差、其实是没跑 |

第 2 条是最容易中招的：`PY = sys.executable`，而本机 `which -a python` 第一个是
WorkBuddy 自带的 3.13.12（无 pytest），项目 `.venv`（3.12.15）也没有——真实跑着的是
`AppData` 那个 3.13.7。同一句命令换一个解释器，结论就从"部分存活"变成"100% 杀死"。

### 二、改了什么

- **基线闸门**：开跑前用 `scripts/mutate_probe.py`（新文件，独立可测）空跑一次。不绿 →
  拒绝；模块没被 import → 拒绝；pytest 不可用 → 拒绝。三条都返回退出码 3，一个字都不碰源码。
- **退出码语义**：1 = 真杀死；2 = 收集期报错（算杀死但**单列计数**，避免拿"改崩顶层"充数）；
  3/4/5 = 环境坏了 → 中止整轮，绝不记成杀死。超时改为独立桶、**不进分母**（原来混进"存活"）。
- **独占锁** `mutate.lock`（已 gitignore）：内核级文件锁，进程一死自动释放，没有"僵尸锁"。
  拿到锁才做残留还原——这就是第 4 条的根因，`recover_leftovers()` 现在不会再动别人的现场。
  锁字节放在 1024（Windows 下被锁住的字节别的句柄连读都读不到，抬头会写不进去）。
- **字节码**：每个变异体写盘前删掉该模块的 `.pyc`，还原后再删一次，变异字节码不会留在仓库。
- **报告可信度**：抬头打印解释器 / pytest 版本 / 基线通过数 / **测试文件个数**——"某个点
  存不存活"只相对于这批测试有意义（见下）。
- **点位质量**：按行号排序（`--limit N` 从"全文件散布的 N 个"变回"前 N 行"）、带列号（同一行
  多个变异体能区分）、链式表达式逐符出点（`a or b or c` 出 2 个、`a < b < c` 出 2 个）。
- 顺带：`--list` 不再强制要 `--tests`；`.gitignore` 加 `*.mutbak` / `mutate.lock`。

### 三、验证

- 自测：`tests/test_mutate_tool.py` **20 条全绿**（6 条原有 + 14 条新增，含并发、pyc、
  红基线、空测试文件、无 pytest、模块未加载、中途环境坏掉必须还原），5.5s，已登记进
  `conftest.py` 的慢速档。
- 真仓库复跑（`routes/library.py` + 4 个测试文件）：**84 点 / 82 杀 / 2 存活**。
  上一轮记录是 83 点 1 存活，多出来的那个点正是之前漏算的链式 `or`（第 229 行），**被杀死**,
  说明分母补得对。
- 两个存活点都手工复验过（施加变异 → 跑测试 → 还原核对 sha1）：
  - 第 120 行 `hit = False`：已知等价变异；
  - 第 128 行**内层** `or`（`str(w.get("path") and "")`）：给的那 4 个文件确实杀不掉，
    但**全量**测试能杀（`test_authors_model.py` / `test_zone_duplicate_card.py`）。这条
    顺带说明一件事：分数只相对于"你给的那批测试"成立，所以抬头必须打测试文件个数。
- 脚本自动还原，`git status` 干净、无 `.mutbak` 残留、sha1 一致。

## 2026-11-01 · 面板 3.6.218 / APP 3.7.114（未变）/ API 1 · P1 继续：文库/检索 25%→99%（83 点，1 个等价）（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/library.py`（83 点）。搜索那部分此前有专门用例，**其余端点（首页轮询、社团页、
全局检索、增补改名）没有判据**——首测 83 点只杀死 21 个（25%）。

### 一、挖出来的形状

- **首次扫描前的探针**：`(h().state.lib.get("data") or {}).get("scanned_at", 0)` 写成 `and`，
  `data` 为 `None` 时对 `None` 调 `.get` → 500。这正是 APP 开机后**每秒轮询**的那个端点。
- **`inboxPending` 的 `it["state"] == "pending"` 写成 `!=`**：徽标从"待确认数"变成"已确认数"，
  看着有 20 多条待整理、点进去全是空的。
- **全局检索的标签匹配** `t == ttype and n == tag` 写成 `or`：**任意标签都能把作品捞进任意分区**
  （按"原作=原神"筛出全库）。`personal` 类型的 `_canon_author` 条件写反 → 按**别名**搜画师一条不出。
- **去重时的"主社团优先"** `if g["name"] == w.get("circle")` 写成 `!=`：合作社团的交叉引用
  会把卡片归属换成次要社团，点开发现不是那个社团的作品。
- **路径去重键** `os.path.abspath(...) or (g + "\0" + w)` 写成 `and`：路径非空时键变成 `""`，
  **全库所有作品互相判重**，检索结果只剩第一条。
- **`if len(works) >= limit` 写成 `<`**：limit 永不触发，一次搜索把全库塞进响应（手机端卡死）。
- **增补标题的三处短路**：
  - `raw = str(body.get("title", "")).strip() or base` 写 `and` → 不传 title（默认用文件名）时
    `raw` 为空 → 400「请输入完整标题」；
  - `if ext and raw.lower().endswith(ext.lower())` 写 `or` → **目录作品（无扩展名）** 也进剥离分支，
    `raw[:-0]` 把标题整个清空；
  - `fields = body.get("fields") or {}` 写 `and` → 表单字段全丢，改名等于白改。
- **`a["circle"] or ""` / `a["bare"] or ""` / `a["personal"] or ""`** 写成 `and`：缺值时回 `None`，
  前端表单里显示成 "None"。
- **`_relax_terms` 的 `if not missing: break`**：去掉 `not` 后在同一社团的**第一部作品**后就跳出，
  后续作品里的词被误判成"全库都没有"而丢掉 —— 用户搜多词时结果时有时无。
- **`_work_hay` 的 `w["personal"] or ""`** 写 `and`：`None` 进 `" ".join` → `TypeError`，
  **整个搜索 500**。
- 其余：`/api/circle` 不存在时 404 与 `ok`、`parse-info` 的 `INBOX_GROUP` 缺省、
  增补端点无 body（415 HTML）、10 条 `ROUTES` 的 `is_mut`。

### 二、补的测试（42 条）

`tests/test_routes_library_guards.py`：首页数据的扫描中快速路径与 `refresh=1` 的 force、
`rev=None` 归零、探针的 `scanned_at/scanning/needsRestart/inboxPending`、社团页的
refresh 踢后台重扫与 404、全局检索的标签 AND 语义 / 别名归一的画师命中 / 裸词条命中 /
按路径去重且主社团优先、`parse-info` 的缺省收件箱与空字段回 `""`、
`supplement-info` 的 fields 透传与失败不打脏缓存、`supplement-title` 的
缺省基名 / 剥扩展名 / **无扩展名目录作品** / 空标题 / 不可解析 / 回执字段回退链、
搜索的四条（空查询短路、全空白短路、忽略空白、宽松档 dropped）、
`_scan_works` 的 limit 与去重、`_relax_terms` 必须扫完整个社团、`_work_hay` 容忍 `None`、
`_flat_norm` 去零宽，以及 `ROUTES` 整表 10 条。

### 三、没杀的 1 个

`hit = False`（第 120 行）的初值翻成 `True` 是**等价变异**：紧跟的
`if ttype == "personal": hit = ... else: hit = ...` 两个分支都无条件给 `hit` 赋值，
初始值永远被覆盖。

### 验证

全量 **1422 项通过**（1380 + 42），耗时 **46.62 秒**；`quality_gate` **384 个文件通过**；
三处版本号同步 `3.6.218`。变异复跑（新文件 + 三个既有搜索用例 + `test_api_security`）：
**82/83 杀死**，唯一存活为上述等价变异；脚本自动还原、sha1 一致、无 `.mutbak` 残留。

**进度**：`routes/` 已完成 **638 点**（inbox 38 / manage 90 / manage_circle 72 / admin 91 /
media 67 / meta 112 / originals 85 / library 83）；剩 **300 点**（`pair` 49 / `authors` 40 /
`theme` 54，之后 P1 补充与 P2 基线）。


## 2026-11-01 · 面板 3.6.217 / APP 3.7.114（未变）/ API 1 · P1 继续：原作分区 58%→100%（85 点全杀）；挖出「新装库第一次加分区必 500」（WorkBuddy/DeepSeek-V4.1-Flash）

`routes/originals.py`（85 点）。改名那半边此前有专门测试（`test_originals_rename`），
**增删查这半边几乎没有判据**——首测 85 点杀死 49 个（58%），存活集中在回执与短路写法上。

### 一、挖出来的形状

- **`cur = [... for x in (h().CFG.get("originals") or []) ...]` 写成 `and`**：config 里没有
  `originals` 键时（新装、清过配置）直接迭代 `None` → `TypeError` → 500。
  **新库第一次"分区内添加作品"必崩**，且崩在写库之前。
- **解析不到的作品 key 被塞成空串**（`(resolved if rk else skipped).append(rk or k)` 写 `and`）：
  前端数出来的"未匹配 2 部"个数对，内容全丢，用户没法判断是哪两部。
- **`requested_n > added` 写成 `<=`**：明明有一半作品已在分区里，提示却说"已添加 N 部"、
  不提"已在本区"，用户以为全都新加进去了。
- **6 条 `ROUTES` 的 `is_mut`**、十处 `ok: False` 回执：空词条、未选作品、一个都没匹配上
  全部回 `ok=True`，前端把空操作渲染成"完成"。
- **4 个无 body 的 POST**（add / add-works / remove / rename）→ 415 的 HTML 页。
- **改名的目标名**：`h()._canon_original_name(new_raw) or new_raw` 写成 `and`，
  别名链折叠返回空时 `new` 变成 `None` —— 改名到一个叫 `None` 的分区。
- **别名三态位**：`if flags["keep"] or not _originals_spelling_differs(old, new)` 的 `not`/`or`
  两个方向都能翻：翻 `not` → 用户显式说"别留别名"时**旧写法不再兜底**，重扫把旧分区重新长出来；
  翻 `or` → 显式拒绝也被无视，凭空多一条别名。
- **`"auto": False` 翻 `True`**：所有改名文案都变成"已自动登记为别名"，用户分不清是不是系统替他决定的。
- **内置词条的强制兜底** `state.norm_to_canon.get(_dp._norm(old)) == old` 写成 `!=`：
  旧名仍会由**内置名单**产出（不随词条库删除）时不强制留别名 → **归一后的旧分区复活**
  （3.6.28 报障的同一个坑，这次用变异测试钉住）。
- **`_originals_spelling_differs` 的 `and` 写 `or`**：旧名宽松串为空（纯符号）时被判成"写法相同"，
  于是强制留一条空别名。
- **`_originals_relink_aliases` 的 `c == old and a != old` 写 `or`**：把 `old → old` 的自映射
  也改指向，多登记一条无用别名。
- **`add=[new] if (moved > 0 or flags["keep"]) else []` 写 `and`**：有作品搬过去但显式 `keep_alias=false`
  时新名不进词条库 → 重扫产不出同名标签，**新分区是空的**。
- **空分区改名（moved=0）**：本质是删掉一个误建的分区，原逻辑不留别名；漏了这一步会凭空
  多出"一条别名 + 一个词条"。
- **改名后 `get_library(force=True)` 写 `False`**：不同步重扫，刚改完进旧分区页看到空/旧名。
- **列表侧**：`if name and name not in cfg_index` 写 `or` 后同名取到**最后**一个位置，
  两个空分区之间的次序整个反过来（"新建置顶"变成"最早建的置顶"）。

### 二、补的测试（44 条，两个文件）

- `tests/test_routes_originals_guards.py`（27 条）：列表的 ok/空分区合并/别名不复活/新建置顶/
  空分区次序、搜索的空词条与"将并入"提示、add 的不归一与 existed 与 empty 短路、
  add-works 的 zone/keys 校验、全部未匹配 404、未匹配 key 原样保留、落名与 force 重扫、
  **config 无 originals 键**、文案三档计数、remove 的变体清理与封面清除、
  4 个无 body POST、`ROUTES` 整表。
- `tests/test_routes_originals_rename_guards.py`（17 条）：缺参两条、同名 no-op（`merged` 必须 False）、
  别名折叠返回空时用原名、真改名（config/force 重扫/封面交接）、写法相同默认留别名但
  **不标"自动"**、写法不同默认留别名、显式 `keep_alias=false` 的两种结局、
  空分区不留别名、并入既有分区、**内置词条强制留别名**、别名改指向、有作品搬动时新名进词条库、
  以及 `_originals_spelling_differs` 的三个边界。

### 验证

全量 **1380 项通过**（1336 + 44），耗时 **45.94 秒**；`quality_gate` **383 个文件通过**；
三处版本号同步 `3.6.217`。变异复跑（两个新文件 + 原有 originals 两文件 + `test_api_security`）：
**85/85 全杀**，无存活、无等价豁免；脚本自动还原、sha1 一致、无 `.mutbak` 残留。

**进度**：`routes/` 已完成 **555 点**（inbox 38 / manage 90 / manage_circle 72 / admin 91 /
media 67 / meta 112 / originals 85）；剩 **383 点**（P1：`library` 83 / `pair` 49 /
`authors` 40 / `theme` 54，之后 P1 补充与 P2 基线）。


## 2026-11-01 · 面板 3.6.216 / APP 3.7.114（未变）/ API 1 · P1 开进元数据路由：meta 14%→100%（112 点全杀）（WorkBuddy/DeepSeek-V4.1-Flash）

P0 收口后按风险进 P1，第一个是 `routes/meta.py`（112 点）——它管的是**用户自己攒的数据**：
评分、收藏集、阅读进度、检索、画师页与喜爱清单。首测 **112 点只杀死 16 个（14%）**。

### 一、挖出来的形状

- **收藏集的"不存在"全被当成成功**：`delete` / `rename` / `remove` 三处 `if not meta.collection_*`
  翻转后，删一个已不存在的收藏集回 `ok=True`——界面弹"已删除收藏集"，刷新它又回来了；
  移出一个不在集里的作品同理。
- **`add` / `remove` 两个分支会互串**：`if action == "add"` 写反后，"移出"被当"加入"执行。
- **收藏集的默认动作**：`body.get("action") or ("create" if body.get("name") else "")` 翻成 `and`，
  前端只传 `name`（新建收藏集的正常调用）时 `action` 变成字符串 `"None"` → 400「未知 action：None」。
- **`meta.snapshot(..., force=True)`** 的 `force` 翻 `False`：收藏变更前的快照落在节流窗口里被跳过，
  **用户唯一的撤销点没了**。
- **评分夹取** `max(0, min(10, int(score)))` 任一侧反转：要么落一个越界分数，要么全部存成 0。
- **检索的 `limit` 夹取** `max(1, min(500, ...))` 反转：一次请求把全库拉回来（手机端直接卡死）；
  别名归一 `(h()._canon_author(t) or t)` 写成 `and` → `None` 进了 `" ".join` → **按别名搜画师直接 500**。
- **画师页的社团聚合** `cname = str(circle or "") or gname` 写成 `and`：未归类作品（circle 为空）
  的社团名变空串，"合作社团"聚合整个消失。
- **`"size": int(size or 0)`** 写 `and`：画师页每部作品大小都显示 0，"按文件大小查重"直接失效。
- **封面派生的两处匹配**：`a["name"] == canon` 写 `!=` → 画师封面取到**别人家**的；
  `cover_by.get(f["author"]) or {}` 写 `and` → 喜爱清单封面全空。
- **元数据库未同步时的兜底零值**：`"rating": {"score": 0, "favorite": False}` 的 `favorite` 翻 `True`
  → 刚改名还没重扫的作品**在界面上全部显示"已收藏"**；`reading.finished` 同理变"已读完"。
- **5 个无 body 的 POST**（评分 / 收藏集 / 阅读上报 / 喜爱 / 取消喜爱）：`get_json(silent=True) or {}`
  去掉 `silent` 是 415 的 HTML 页，`or` 写 `and` 是 `None.get` 的 500——两种都让前端 `r.json()` 炸。
- **17 条 `ROUTES` 的 `is_mut`**、十几处回执 `ok: True`：前者让只读端点占着扫描锁，后者让成功被渲染成失败。

### 二、补的测试（74 条，拆两个文件）

- `tests/test_routes_meta_guards.py`（作品元数据 / 评分 / 收藏集）：兜底零值、评分夹取三档与
  `favorite` 强转、写入失败 500、收藏集 create 默认动作与重名、delete/rename/remove 的
  不存在 404、add/remove 落库参数、未知 action、**快照失败必须中止写库**、快照 `force=True`、
  收藏集内容 400/404。
- `tests/test_routes_meta_reader_guards.py`（检索 / 阅读 / 统计 / 画师与喜爱）：`limit` 四档夹取、
  别名归一的查询词、检索失败 500、阅读页号夹取与 `finished=None`（别动字段）、
  继续阅读夹取、`mark-seen` 带/不带 key、`since` 三档、states 的 `f` 必须是布尔、
  画师页社团聚合与排序、已关注才盖 `last_seen_at`、喜爱清单两级排序、封面来自
  **这位**画师的派生结果、5 个无 body POST 一律回 JSON、`ROUTES` 全表 17 条。
- 单文件代码行到 467 超预算（400），按职责拆成两个文件——**同一批用例，不是删断言凑预算**。

### 验证

全量 **1336 项通过**（1262 + 74），耗时 **39.89 秒**；`quality_gate` **381 个文件通过**；
三处版本号同步 `3.6.216`。变异复跑（拆分后的两个文件 + `test_api_security`）：
**112/112 全杀**，无存活、无等价豁免；脚本自动还原、sha1 一致、无 `.mutbak` 残留。

**进度**：`routes/` 已完成 **470 点**（inbox 38 / manage 90 / manage_circle 72 / admin 91 /
media 67 / meta 112）；剩 **468 点**（P1：`originals` 85 / `library` 83 / `pair` 49 /
`authors` 40 / `theme` 54，之后 P1 补充与 P2 基线）。


## 2026-11-01 · 面板 3.6.215 / APP 3.7.114（未变）/ API 1 · P0 收官：admin 68%→100%、media 88%→100%；先修掉变异器的"假 100%"（WorkBuddy/DeepSeek-V4.1-Flash）

3.6.214 之后 P0 只剩 `routes/admin.py`(91 点) 与 `routes/media.py`(67 点)。两个文件
**首次进变异测试时分别是 5%（91 点杀 5）与 22%（67 点杀 15）**——和 manage.py 的 3% 一样，
"业务逻辑在 services 有测试、路由层一行判据都没有"。

### 一、开工先修工具：假的 100%

上一轮跑 media 时把测试文件名写错了一个，pytest 以"文件不存在"退出（返回码非 0），
而变异器把"测试非 0"一律当作 killed —— **67 个变异体全部"被杀死"、报告 100%**。
这比跑得慢危险得多：分数满分，实际一条判据都没有。

`scripts/mutate.py` 现在启动前逐个 `os.path.exists` 校验测试文件，缺一个就退出码 2 并说明
原因；`tests/test_mutate_tool.py` 加了一条用例钉住（`test_missing_test_file_is_refused_before_running`）。

### 二、`routes/admin.py`：68% → 100%（91/91）

这个文件管的是**上传落盘、备份恢复、原包下载、配置改写、令牌轮换**。补测前 29 个存活点：

- **`ROUTES` 的 `is_mut` 只钉了 13 条里的 6 条**：剩下 7 条的 `False` 翻成 `True` 测试全绿。
  后果不是功能坏，是只读端点（版本号、导出清单、APK 下载、令牌轮换）也**整段请求期占着扫描锁**
  ——删一个文件要等一整轮扫描。现在按整表逐条断言。
- **`/api/import` 整条链路零判据**，一次挖出 4 个形状：
  - `if not files` 翻成 `if files`：**有文件反而回 400「未收到文件」**，导入功能整体不可用；
  - 没有文件时回 `ok=True`：前端显示"已导入"而实际什么也没进来；
  - `len(paths) != len(files)` 翻成 `==`：前端**正常**提交（数量相等）时反被覆盖成文件名，
    `社团A/子目录/作品.zip` 的目录结构当场丢失；
  - `os.makedirs(UPLOAD_TMP, exist_ok=True)` 的 `exist_ok` 翻成 `False`：**第二次导入必崩**
    （启动清理后第二次上传时目录已存在 → `FileExistsError` → 500）。
- **`/api/upload-chunk` 同一会话的第二块**：`makedirs(exist_ok=True)` 同理，第二个分块直接 500
  ——分块上传只在"第一块"能过，大文件永远传不完。
- **无 body 的 `POST /api/upload-commit`、`/api/backup/restore`**：`silent=True` 去掉后是 415 的
  HTML 错误页，前端 `r.json()` 当场解析失败。
- **收尾清理**：`shutil.rmtree(..., ignore_errors=True)` 的 `ignore_errors` 翻成 `False`，
  会话目录被 Windows 句柄占用时**已经成功的导入**变成 500。
- **备份恢复三连**：`get_library(force=True)` 的 `force` 翻成 `False`（用缓存"重扫"，库内容还是旧的）、
  `state.known["ready"] = False` 翻成 `True`（别名/解散沿用快照前的映射）、
  重扫失败分支把 `ok=True` 翻成 `False`；成功分支原来压根没断言 `ok`。
- **原包下载 / APK 下载**：`conditional=True` 与 `as_attachment=True` 丢掉后，断点续传与附件头
  一起消失（大包下到一半断了得从头来）。
- **APK 文件名白名单**：原来的断言是 `status_code in (400, 404)` —— 白名单失效时正好落到 404，
  于是"任意路径读取"这个变异体稳稳存活。改成严格的 400。
- **`ensure_ascii=False`**：导出 JSON 里的中文被转成 `\uXXXX`（人眼不可读的灾备文件）。
- **`_apply_safe_covers` 的提前返回条件去掉 `not`**：只切了个显示开关，却触发一次全库重扫。

### 三、`routes/media.py`：88% → 100%（67/67）

阅读器与封面的唯一入口，剩 8 个存活点全部集中在"错了只在手机上才发现"的地方：

- **`conditional=True` 还差 5 处没判据**（文件夹页、文件夹封面、文件夹音频、低带宽图、占位图；
  压缩包页与封面字节两处此前已有用例）：去掉后 Range 请求退回 200 全量、`If-None-Match`
  不再 304 —— **视频拖不动进度条、一页图每翻一次全量重传一遍**。这批现在都有 206 / 304 断言。
- **低带宽转码的源回退链** `pg.get("p") or pg.get("z") or pg.get("r") or ""` 写成 `and`：
  `src` 变成 `None`，缓存种子退化为 `abspath("None")` —— **整个压缩包的所有页共用同一个缓存键**，
  翻页永远看到同一张图。新用例断言种子必须含包名与页名。
- **`getattr(h(), "SAFE_IMAGES", False)` 的默认值**：`/page` 这处翻成 `True` 后，属性缺失时
  所有页面都变占位图（封面那处此前已有用例，页面这处漏了）。
- **封面读取失败回 `ok=True`**：包被删/换过时前端拿到 200 + 空图，白屏且无提示。

### 四、补的测试（94 条）

- `tests/test_routes_admin_guards.py`（39 → **50**）：新增导入链路 4 条（无文件 / paths 等长 /
  无 paths 回退 / 临时目录已存在）、分块会话复用、收尾清理失败不 500、无 body 回 JSON、
  恢复后 force 与 known 标脏、导出中文原样、原包 Range + 附件头、未知作品 404、
  APK 白名单严格 400、只切开关不重扫、`ROUTES` 整表 13 条。
- `tests/test_routes_media_guards.py`（29 → **43**）：文件夹页/封面/音频的 Range、
  占位图 304、`/page` 的 SAFE_IMAGES 缺省值、封面读取失败 404、低带宽 304、
  低带宽种子必须指向源。
- `tests/test_mutate_tool.py`（+1）：测试文件不存在时变异器必须拒绝。

### 验证

全量 **1262 项通过**（1168 + 94），耗时 **40.52 秒**；`quality_gate` **379 个文件通过**；
三处版本号同步到 `3.6.215`（`VERSION` / `app.py` / `static/index.html` 52 处 `?v=`）。

两个模块复跑：`admin.py` **91/91 全杀**、`media.py` **67/67 全杀**，无存活、无等价豁免；
变异脚本每轮自动还原、sha1 与原始一致，无 `.mutbak` 残留（跑之前面板未在跑，8766 无监听）。

**进度**：`routes/` 已完成 `inbox`(38) / `manage`(90) / `manage_circle`(72) / `admin`(91) /
`media`(67) 共 **358 点，P0 全部收口**；剩 **580 点**（P1：`meta` 112 / `originals` 85 /
`library` 83 / `pair` 49 / `authors` 40 / `theme` 54，之后 P1 补充与 P2 基线）。


## 2026-11-01 · 面板 3.6.214 / APP 3.7.114（未变）/ API 1 · P0 继续：作品/社团写操作路由 3%→99%、27%→93%；挖出"散包社团点删除必 500"（WorkBuddy/DeepSeek-V4.1-Flash）

按 3.6.212 的分层继续做 P0（会动用户文件的那批）。一次处理两个文件，
`routes/manage.py` + `routes/manage_circle.py` 共 160 个变异点。

### 一、首测几乎为零，说明路由层完全没有判据

| 模块 | 变异体 | 首测 | 现在 | 剩余 |
|---|---|---|---|---|
| `routes/manage.py` | 90 | **3%**（3 杀） | **99%**（89 杀） | 1（等价） |
| `routes/manage_circle.py` | 72 | **27%**（19 杀） | **93%**（67 杀） | 5（等价/特殊场景） |

`routes/manage.py` 的 3% 是全项目最低分。它管的正是**按一下就不可还原**的按钮：
删作品、删首页图、改画师名、设/清封面、改词条黑名单。业务逻辑在 `services/` 里有测试，
但路由层一行判据都没有——删除失败回 `ok=True`、路径越界不拦、`get_json(silent=True)`
被去掉后无 body 请求变 415 HTML 页，测试全绿。

### 二、挖出一个真 bug：散包社团点"删除社团"直接 500

`api_delete_circle` 里：

```python
dir_path = h()._group_physical_dir(gname)
if (os.path.isdir(dir_path) and ...):      # ← 虚拟社团时 dir_path 是 None
```

`_group_physical_dir` 的 docstring 明写"虚拟圈子（根目录散包归组）没有以圈子名命名的目录"，
实现里 `return None`。于是 `os.path.isdir(None)` 抛
`TypeError: path should be string... not NoneType` → 500「服务器内部错误」。
**根目录散包组的社团（用户常见形态）点"删除社团"从来没成功过**，只会看到一句内部错误。

修法：`if (dir_path and os.path.isdir(...))`；顺带 `_dissolve_cleanup_dir` 也加了显式
`if not dir_path` 分支——它原来把 `None` 直接喂给 `_path_same_or_under`，靠 `str(None)`
碰巧不匹配才对，语义是假的。

### 三、补的 70 条测试

- `tests/test_routes_manage_guards.py`（40 条）：删除作品的三道闸（未找到/越界/被占用）与
  真删效果；删首页图的四个拦口（非 zip、.rar、仅剩 1 页、封面缺失）+ zip 里条目真的少了
  一个 + 包被换过时报"条目不存在"且不写坏；画师改名的参数校验、同名不动、撞名不覆盖、
  真改名并让 DB key 跟随、索引作废；黑名单读写（含 CFG 缺键、格式错误）；设/清封面的
  参数校验与坐标落库；6 个端点"无 body 也回 JSON"；ROUTES 行锁表。
- `tests/test_routes_circle_guards.py`（30 条）：删社团（收件箱拒绝、不存在、真删目录、
  目录被占用、虚拟社团逐部删、一部没删掉要报错）；社团改名（三条校验、同名不动、
  虚拟社团拒绝、真改名、改名失败、目标已存在走合并、目标是文件拒绝、封面坐标重定向）；
  解散社团（收件箱拒绝、成功搬进收件箱、部分失败**必须保留目录**、全部失败 500、
  目录作品、文件已消失记失败、目录清理四种结局文案、目录清不掉时 ok=False）。
- **删档级断言**：`test_dissolve_circle_keeps_dir_when_move_fails` —— 一部搬不动就绝不
  动原目录；`test_delete_circle_virtual_nothing_deleted_is_error` —— 一部没删掉不能回成功。

### 四、剩余 6 个

`manage.py` 1 个：`w.get("_group") or body.get("group")`（需要别名合并场景才能区分）。
`manage_circle.py` 5 个：`realpath(x) == realpath(abspath(x))` 恒真、`idx.get("groups") or {}`
（None 时被 except 兜住，结果相同）、`dirname(INDEX_FILE) or APP_DIR`（dirname 非空）、
`ensure_ascii`（只影响 JSON 转义）、`kind == "archive"` 的 `rstrip`（扫描给的 path 不带尾分隔符）。
全部是等价变异或需构造特殊输入。

### 验证

全量 **1168 项通过**（1098 + 新增 70），耗时 **42.48 秒**（3.6.213 的测试提速生效），
`quality_gate` 377 文件通过；缓存戳同步到 `?v=3.6.214`。

**进度**：`routes/` 已完成 `inbox`(38) / `manage`(90) / `manage_circle`(72) 共 200 点，
剩 738 点（P0 还剩 `admin` 91 + `media` 67，之后转 P1）。


## 2026-11-01 · 面板 3.6.213 / APP 3.7.114（未变）/ API 1 · 查「测试越跑越慢」：全量 82~101 秒 → 43 秒；顺带修掉一个生产性能 bug（WorkBuddy/DeepSeek-V4.1-Flash）

用户反馈「跑测试的时间变得越来越慢」。没有猜，直接量：`--durations` 找出 TOP，
`cProfile` 定位到调用方。三条独立原因，其中**第一条生产也受影响**。

### 一、`_term_index` 空索引永不缓存（生产 bug）

`cProfile` 显示 `services/identity.py:_artist_circle_lists` 累计 23 秒，内部 `_term_key`
被调 **351 万次**、`re.sub` 700 万次。溯源到缓存判据：

```python
if cached["circles"] and not force and (time.time() - cached["at"]) < _TERMS_TTL:
```

`cached["circles"]` 为空时（空库 / 新婚库 / 本机测试的临时库）**永远不命中**，于是每处理
一部作品就重建一次全量词条索引（真实库重建一次 13.6 毫秒，其中大部分是遍历 config 里
1082 条 `artist_circles`、每条跑两次 `re.sub`）。一次 `/cover` 请求扫 2404 部作品就重建
**1856 次**，白烧 7 秒——**而且这是跟着库长变慢的**：用户的库越大，每次扫描越慢。
改成"建过（`at` 非零）就按 TTL 复用"：扫描期内 DB 是上一轮状态（本轮作品还没落库），
复用与重建结果等价；扫描结束仍由 `index_cache._do_scan` 的 `force=True` 刷新。

### 二、7 条爬取用例在**真联网**（31 秒，占全量四成）

`test_crawl_run.py` 的封面 URL 是 `https://t4.wnimg2.cfd/...`，`_cover_one` →
`probe_cover` 真去抓，每条用例都在等网络超时（4.43~4.45 秒 × 7）。没网/被墙时会一路
等到 `COVER_BUDGET=90` 秒的封面上限。文件里本来就定义了一个没人用的 `_JPEG_BYTES`
（注释写着"不是真图片也没关系"）——原本就该打桩，漏了。现在 `env` fixture 里把
`_fetch_cover` 打桩成假字节、`common.CACHE_DIR` 挪进 tmp：

`test_crawl_run.py` **45 秒 → 1.16 秒**。

顺带修掉一个污染：这些用例原来往**用户真实的** `_cache/crawl_thumb/` 写封面
（`_cache` 文件数一路从 5413 涨到 5762，里头就混着测试产物）。

### 三、测试在扫真实文库（库越大越慢——"越跑越慢"的另一个主因）

`conftest` 隔离了 config / DB / 收件箱 / 日志 / 审计，唯独**没有隔离 `CFG["root"]`**。
于是没有自己 `lib_env` 的用例（`/cover`、部分 `/api/*`）读的是真实文库 `D:\<文库根>`：
一条只发 `GET /cover` 期望 404 的用例要 1.15 秒，其中 1.1 秒在扫 2404 部真实作品。
用户每入库一批，测试就慢一点。新增 `_stub_lib_root()` 把根指到空的 tmp 目录
（自己设 root 的用例照旧覆盖）。

### 结果

| 指标 | 修前 | 修后 |
|---|---|---|
| 全量 1098 项 | 82.0 / 95.1 / 96.5 / 101.0 秒 | **42.8 / 43.3 秒**（连跑两轮） |
| `test_safe_covers.py::test_off_serves_real_cover` | 8.14 秒 | 0.05 秒 |
| `tests/test_crawl_run.py`（10 条） | ≈45 秒 | 1.16 秒 |
| `test_engineering_rules::test_quality_gate_passes` | 2.9~4.9 秒 | 2.9 秒（跑整个闸门，合理） |

**这不是"测试写得多所以慢"**：测试数从 869 涨到 1098（+26%），但耗时涨了 30~60% 且随
用户库增长而恶化——是上面三条在放大。

### 验证

全量 **连续两轮 1098 通过**（42.76s / 43.34s），`quality_gate` 375 文件通过。
`static/index.html` 缓存戳同步到 `?v=3.6.213`。
生产侧唯一行为改动是 `_term_index` 的缓存判据，扫描正确性相关用例（scan/db_sync/reconcile/
identity 共 300+ 条）全绿。

**没动的**：`test_crawl_eh`(2.46s) 与 `test_artist_follow`(2.23s) 也偏慢，但它们是真实
业务链路（压缩包分页回退 / 关注流），不是等网络或扫真库，暂不动；`_cache` 里已经混入的
测试产物没有自动清理（那目录本身可删，下次抓图会重建）。


## 2026-11-01 · 面板 3.6.212 / APP 3.7.114（未变）/ API 1 · 变异测试开进 `routes/`：收件箱端点 45%→100%；附剩余工作量测算（WorkBuddy/DeepSeek-V4.1-Flash）

`services/` 与 `panel/archive` 收完，开始动 `routes/`。先挑最小的 `routes/inbox.py`
（38 个变异点）打通流程、测准速度，再按风险铺开。

### 一、routes/inbox.py：45% → 100%（38/38）

首测 17 杀 21 活，存活点**几乎全在 HTTP 层**——而这层是用户唯一看得见的地方：

- `jsonify({"ok": False, ...})` 的 `False` 翻成 `True`：**失败却回"成功"**，
  前端按 `ok` 渲染，界面显示"已入库/已删除"而实际什么都没发生；同时状态码仍是 400/404/500，
  脚本与 APP 两边读到的结论相反。
- `request.get_json(silent=True)` 的 `silent` 被去掉：没有 body 的 POST 直接抛 415，
  返回 HTML 错误页而不是 `{"ok": false, "message": ...}`（前端 `r.json()` 当场解析失败）。
- `max_age_h` 的保留条件 `max_age > 0 and age < max_age`：`>` 与 `<` 任一侧反了，
  都会变成"把刚下到一半的文件删掉"或"一个都不删"。
- `state != "pending" or not isfile`（一键入库的筛子）：`or` 写成 `and`，
  已入库的项会漏过筛子被**再搬一遍**（产生 `(2)` 副本）。
- `ROUTES` 里的 `is_mut` 标志：它决定端点是否整段请求期持扫描锁。翻错不会功能坏掉，
  但会让"删一个收件项"卡住整轮扫描，或者入库时边搬文件边被扫描读到半截。

新增 `tests/test_routes_inbox_guards.py`（17 条），全部走 `app.test_client()`，
覆盖：无 body / 非数字 id / 未知 id / 已确认 / 删除被占用 / 列表 pending 计数 /
坏提案 JSON / 半成品按 age 保留 / 一键入库跳过 unsupported 与疑似重复 / 不动已确认项 /
ROUTES 标志表。

### 二、剩余工作量测算（实测口径）

单点成本 = 跑一遍选定测试集的时间。`routes/inbox.py` 实测 **38 点 4 分 05 秒 ≈ 6.4 秒/点**
（测试集 5 个文件）；补完测试后缩到 1 分 16 秒（单点 2 秒）。

全库未测模块的变异点总量（`scripts/mutate.py` 的 `collect` 统计）：

| 区域 | 变异点 | 备注 |
|---|---|---|
| `routes/` 其余 13 个文件 | 828 | 单文件 21~112 点 |
| `crawlers/` | 581 | 19 个文件，爬虫域 |
| `panel/` 其余 13 个文件 | 177 | archive 已做 |
| 根目录（`common`/`djc_parse`/`launcher_*`/`app.py` 等） | 313 | `app.py` 只有 18 点（逻辑都在 services/） |
| **合计** | **1899** | |

按风险分三层推进（每轮 = 基线 → 读码归因 → 补测试 → 重跑验证 → 提交）：

| 层 | 内容 | 变异点 | 轮数 | 估时 |
|---|---|---|---|---|
| P0 会动用户文件 | `routes/manage`(90) / `manage_circle`(70) / `admin`(91) / `media`(67) | 318 | 4 | ≈3 小时 |
| P1 元数据与词条 | `routes/meta`(112) / `originals`(85) / `library`(83) / `pair`(49) / `authors`(40) / `theme`(54) | 423 | 6 | ≈4.5 小时 |
| P1 补充 | `common`(47) / `djc_parse`(59) / `panel` 其余(177) | 283 | 4 | ≈3 小时 |
| P2 只跑基线不补测试 | `crawlers`(581) / `launcher_*`(168) / `routes crawl·probe·remote`(87) | 836 | 4 | ≈2.5 小时 |
| **合计** | | **1860** | **18 轮** | **≈13 小时** |

说明：P2 只跑基线、把分数与存活清单记进本文件，不补测试——爬虫域错了重跑即可，
不值得按"删档"标准投入。**P0+P1 共 14 轮才是重点**，跑完即可声明"会动用户文件的
链路全部有变异判据"。

### 验证

全量 **1098 项通过**（1081 + 新增 17），`quality_gate` 375 个文件通过；
`static/index.html` 缓存戳同步到 `?v=3.6.212`。变异脚本每轮自动还原、sha1 与原始一致。


## 2026-11-01 · 面板 3.6.211 / APP 3.7.114（未变）/ API 1 · 变异测试推进到"会动文件"的两个底层模块：archive 46%→94%、收件箱确认入库 51%→91%（WorkBuddy/DeepSeek-V4.1-Flash）

3.6.210 收完五个业务模块后，继续按"出了事最疼"排序，把**真正碰用户文件**的两个模块
送进变异测试：`panel/archive.py`（句柄/重试/缓存，改名与删除全过它）和
`services/inbox.py`（唯一会把文件从收件箱搬进文库的地方）。两个都是首次测，分数都很低。

### 一、两个模块的收口

| 模块 | 变异体 | 首测基线 | 现在 | 剩余存活 |
|---|---|---|---|---|
| `panel/archive.py` | 35 | **46%**（16 杀） | **94%**（33 杀） | 2（等价） |
| `services/inbox.py` | 76 | **51%**（39 杀） | **91%**（69 杀） | 7（5 等价 + 2 平台） |

### 二、挖出来的高危形状（都是"错了看不出来"）

**① 失败回 True。** `_rename_with_retry` / `_move_with_retry` 的三处 `return False, 原因`
被改成 `True`，以及 `_inbox_confirm_one` 的"文件已消失 / 类型不支持 / 没识别出社团"、
`_inbox_move_into` 的"移动失败 / 入库异常"——全都回 `ok=True`。后果是**前端绿勾、用户关掉
页面，回头发现作品还在收件箱或改名根本没生效**。这批现在全部有断言钉住。

**② 判重把"内容不同"当重复。** `_inbox_move_into` 里
`same = it["sha1"] and _sha1_file(dest) == it["sha1"]`：`and` 写成 `or`、或 `==` 写成 `!=`，
同名但内容不同的另一部作品就会被当重复，直接删掉收件箱那份（`_delete` 不进回收站）。
新用例验证"两份都要在、且收件那份改成 `(2)` 后内容一字不差"。

**③ 句柄 LRU 逐出方向。** `_archive_handles.popitem(last=False)` / `_page_cache.popitem(last=False)`
的反向变异会把**刚打开**的句柄逐出——正在读的页下一秒重新开包，极端情况下把活跃句柄扔掉。

**④ 视频临时缓存的容量/时效条件。** `total + len(data) <= VIDEO_TMP_MAX` 反过来会"没超限
也狂删别人的缓存"；`now - mtime > 86400` 反过来会"删刚缓存的、留过期的"。

**⑤ 落位名与画师子目录。** 收件项临时名与提案名不同时（`作品.zip` → `[社团 (画师X, 画师Y)] 作品.zip`），
`proposal["new_name"] or basename(src)` 与 `_archive_dest_dir(circle, new_name)` 的回退链一旦
短路成 `and`，作品就按临时名落进社团根目录、画师合作那层（`A\b,c\`）也一并丢失。

### 三、补的测试（42 条）

- 新建 `tests/test_archive_guards.py`（19 条）：句柄复用与 mtime 失效、LRU 保留最新、
  `_archive_quiesce` 无竞争立即返回（<0.5 秒）与持锁时按 timeout 放弃、
  rename/move 的三条路径（WinError 32 重试成功 / 非共享冲突立即失败 / 重试耗尽回 False）、
  页缓存 LRU 与命中提权、`purge_video_tmp` 只清 24 小时以上、视频缓存目录已存在仍可写、
  未超限不删、超限按最旧清、同一页不重写文件。
- 新建 `tests/test_inbox_confirm_guards.py`（23 条）：确认入库的四条失败回执、
  `force=False` 默认不放行库内重复、同名不同内容两份都留、同名同内容清原件并报"已跳过"、
  重复清理失败保持待确认、同步跳过未变动文件、`.part` 不入队、半成品清单只列 `.part`、
  一次性修复闩只跑一次、按文件名找收件项、显示名回退链、提案置信度与非法字符清洗、
  按提案名+画师子目录落位、无归属收集只搬存在的文件、`_find_work_by_key` 必须两段齐全、
  内容查重排除 `exclude_path` 自己、目录形态不给阅读。

### 四、没杀的 9 个，逐个核过

- **等价（7）**：`_inbox_pages` 的 `if not os.path.isdir(src)`（前置已保证是文件，走不到）、
  `if not cached: work_sha1_set`（命中缓存时写回同值）、`ensure_ascii=False`（只影响 JSON
  存储转义）、`print(..., flush=True)` 的 flush、两个循环外的兜底 `return False`（循环体每轮必返回）。
- **平台/环境受限（2 + 1）**：两处 `follow_symlinks=False` 需要符号链接（Windows 需开发者模式）；
  `.rar` 分支需要 rarfile 与真实 rar 包才能构造。

### 验证

全量 **1081 项通过**（1043 + 新增 38；另有 4 条为此前已存在的用例不受影响），
`quality_gate` 通过，`static/index.html` 缓存戳同步到 `?v=3.6.211`。
变异脚本每轮跑完自动还原、sha1 与原始一致，无 `.mutbak` 残留；跑之前面板已停服，
收尾后重新拉起。

**踩到的坑（写进流程）**：变异测试**跑着的时候不要读被测文件**——读到的是中间态。
本轮据此误判过一次（看到 `while pending or ...`，实际是 `and`，差点去"修"一个不存在的
忙等 bug）。以后读源码一律在脚本跑完之后，或读 `git show HEAD:文件`。


## 2026-11-01 · 面板 3.6.210 / APP 3.7.114（未变）/ API 1 · 变异测试主线收口：先修掉测量工具的两类假象，五个模块补到 78%~98%（WorkBuddy/DeepSeek-V4.1-Flash）

接着 3.6.195~3.6.198 的变异测试主线继续做。开工先查工具本身，**发现两处测量缺陷**——
它们不改变测试好坏，但会改变"分数说的是什么"，所以先修再补。

### 一、`scripts/mutate.py` 的两类假象

**① 假变异（分数虚高）。** `_line_mutation` 用"操作符在节点范围内的**首次文本出现**"定位，
于是 `h().normalize_filename(base, ext) or base + ext` 里的 `or` 被换成 `and`——真正改到的是
**标识符**（`normalize_filename` → `nandmalize_filename`、`works` → `wandks`）。这种变异体
必然以 AttributeError/NameError 被"杀死"，而它们一行代码都没测到。`inbox_import` 的 17 个点里
**6 个是这么来的**（当时报的 100% 是假的）。

**② 静默跳过（分母变小）。** `ast` 的 `col_offset` 是 **UTF-8 字节**偏移，代码却按 **字符**
切片。本项目注释与字符串里中文遍地，行内一有中文偏移就整体错位、`old not in seg` 判假 →
该变异点被**跳过**，一个提示都不给。

两处都修了：按词边界匹配字母操作符、从**左操作数末尾**开始找（`after=` 参数），
并把字节偏移换算成字符偏移。修完 `inbox_import` 的点数 17 → 18（补齐被跳过的那个）。
`tests/test_mutate_tool.py`（新增 5 条）钉住这两点，其中一条要求"任何变异后整份文件仍能
`ast.parse`"——语法坏掉的变异体"被杀死"同样说明不了任何事。

**所以历史分数不可直接比。** 下表"修工具后基线"是同一套测试、修正后的工具重跑的实测值，
比 CHANGELOG 里的旧数字（52.9% / 89.5% / 77.4% / 70.2% / 64.9%）更接近事实。

### 二、五个模块的收口

| 模块 | 变异体 | 修工具后基线 | 现在 | 剩余存活 |
|---|---|---|---|---|
| `services/inbox_import.py` | 18 | 78% | **78%**（14 杀） | 4（全等价） |
| `services/coop.py` | 19 | 89% | **95%**（18 杀） | 1（等价） |
| `services/db_sync.py` | 53 | 75% | **98%**（52 杀） | 1（等价） |
| `services/scan.py` | 84 | 64% | **89%**（75 杀） | 9（4 等价 + 5 平台受限） |
| `services/manage.py` | 97 | 69% | **96%**（93 杀） | 4（全等价） |
| **合计** | **271** | — | **252 杀死 / 93%** | 19 |

### 三、补的测试（61 条）

- `tests/test_manage_guards.py` +22：**判重是删档事故的最后一道闸**——`_same_size_file`
  在"目标不存在/同一个文件/0 字节/大小不同"四种情形都必须回 False，`_archive_into` 在
  "同名同大小但内容不同"时必须两份都留（`dup and _same_content` 的 `and` 改成 `or`
  就是再删一次档）；另有删除审计（成功记 True、三次失败记 False 且返回 False）、
  `_purge_circle_dir` 的两条失败路径、`_resolve_archive_term` 的"社团优先于待定词条"、
  `_merge_cleanup_dir` 四种结局、`_clean_empty_dirs` 不许清 `_cache`/`.hidden`、
  `_apply_rename` 三条提前返回的回执。
- `tests/test_scan_guards.py` +16：身份字段（作者回退、垃圾作者过滤、全空才救援、
  社团已定就不印证、个人印证归社团）、旧索引缺 `size` 时补算、空目录不算作品、
  文件夹封面取自嵌套压缩包、虚拟社团 `_real_dir`、`total_bytes` 容忍缺字段、
  散包"社团优先于 bare"、同名合并保住真实目录、别名解析为空时不改采样、
  扫描结束 `running=False`、建组 `commit=False`。
- `tests/test_dbsync_guards.py` +12：字段变了才 UPDATE（`!=` 写成 `==` 就反过来）、
  没变化不许标脏、空标签行不落库、只有 `original` 算用户手册标签、`_existing_derived`
  真有作品时不能返回空表、`_archive_size` 文件夹恒 -1、读完标记取或、
  回填时 mtime 缺失退回社团入库时间、`backfill_done` 必须打标、骤减闸门必须留警告。
- `tests/test_inbox_guards.py` +5、`tests/test_coop_circles.py` +1、
  `tests/test_mutate_tool.py` +5（新文件）。

### 四、没杀的 19 个，逐个核过

- **等价变异体（14）**：`_filed_name` 的 `rel` 为空（`relpath` 同路径返回 `.`）、
  `_clean_empty_dirs` 的 `protect`（`root`/`_inbox` 本就不在待扫列表里）、
  `term = bare or ""`、`i < 2` 的重试间隔（只影响时序）、`ensure_ascii`（只改缓存键）、
  `len(parts) >= 2`（单元素 `join` 与原名相同）、`len(fts_dirty) > ...` 的 FTS 全量重建阈值
  （结果一致，只影响性能）、`ikey is None or (not images and not archives)`
  （两个来源下两者恒同真同假）、`not root or not isdir(root)`、`normalize_filename(...) or ...`
  在 `circle`/`bare` 分支下不可能返回空。
- **平台受限（5，`services/scan.py`）**：`follow_symlinks=False` 的 5 处。要造符号链接才能
  区分，Windows 上需要开发者模式/管理员权限，本机跑不了。**不是"测不出来"，是"这台机器上
  造不出场景"**，留在清单里等有权限的环境补。
- **不可观察（1）**：`scan_state["running"] = True` 是同步扫描的中间态，没有并发观察点。

### 验证

全量 **1039 项通过**（原 978 + 新增 61），`quality_gate` 372 个文件在预算内。
`static/index.html` 的 52 处资源缓存戳随版本同步到 `?v=3.6.210`（漏了会被
`test_index_assets_cache_busted` 拦下——页面拿旧脚本、修好了也看不见）。
变异脚本每轮跑完自动还原、sha1 与原始一致，无 `.mutbak` 残留；跑之前面板已停服
（8766 无人监听时才允许改写源码）。收尾时 `netstat` 确认 8766 无监听，跑完再拉起。

**没做的**：`routes/`、`crawlers/` 与 `panel/` 还没进过变异测试。下一步按"出了事最疼"
排序——`panel/archive.py`（句柄与重试）与 `services/inbox.py`（确认入库）优先。


## 2026-11-01 · 面板 3.6.209（未变）/ APP 3.7.114 / API 1 · APP 端跟着展开作品名（搜索下载器 + 爬虫监控卡片）（DeepSeek-V4.1-Flash）

用户 2026-11-01 追问「APP 跟着变了吗？」——**没有**，也变不了：3.6.209 改的是网页 CSS，
APP 是 Kotlin/Compose 的另一套代码，两边各写各的。本版把 APP 侧对应的两处截断改掉，
口径与网页一致（作品名完整显示）。

| 位置 | 改动 |
|---|---|
| `ProbeScreen.kt` 搜索下载器卡片标题 | `maxLines = 3, overflow = Ellipsis` → 去掉，完整换行 |
| `CrawlMonitor.kt` 监控卡片标题 | `maxLines = 4, overflow = Ellipsis` → 去掉，完整换行 |

**没动的**：`ProbeScreen` 里「疑似重复」那行仍是 2 行（网页端 `.probe-dup` 也没动）；
APP 状态条里 `正在处理：<全名>` 本来就完整（网页端反而是切 24 字，那边只在状态条上）。

APP 轴升到 **3.7.114**（`versionName`；`versionCode` 仍是 yyMMddHH 自动）。离线
`assembleDebug` 通过（51s，APK 18.1MB），说明改动编译无误；构建产物已 prune（android 582MB/640MB）。

**注意**：真要装到手机上，还得把 APK 发布进 `app_releases`（`scripts/dispatch_apk.bat`，
只留一个包），手机端才会提示更新——本版只到"代码改好并编译通过"。
## 2026-11-01 · 面板 3.6.209 / APP 3.7.113（未变）/ API 1 · 下载器里的作品名彻底展开，不再出省略号（DeepSeek-V4.1-Flash）

用户 2026-11-01：「搜索下载器里的作品选项，其名称一定要彻底展开，而不是出现省略号」。

**定位**：DOM 里给的是全名（`probecards.js`/`crawlmon.js` 都是 `esc(title)`），是 CSS 裁的——
`.probe-title` 用了 `display:-webkit-box; -webkit-line-clamp:4; overflow:hidden`，第 5 行起变「…」。

**改法**：去掉钳制，改成自然换行：

```css
.probe-title{font-size:12.5px;line-height:1.45;white-space:normal;
  overflow-wrap:anywhere;word-break:break-word}
```

`overflow-wrap:anywhere` 是必需的：日文/中文标题常常整串没有空格，只写 `white-space:normal`
会在 flex 子项里继续溢出或把卡片撑破；父级 `.probe-meta{flex:1;min-width:0}` 负责让它能收缩。

**影响面（都是同一套 `.probe-card` 卡片，所以一起变完整）**：搜索下载器的结果网格
（`.probe-grid`）、清单下载器（`.cj-card` 复用 `.probe-card`）、爬虫监控里的作品卡片。

**没动的三处**（要改说一声）：文库卡片标题 `.title`（3 行）、右键菜单标题 `.ctx-title`（2 行）、
`probejob.js` 状态条里「正在处理：<名字切 24 字>」——那是进度提示，不是选项。

测试：`test_static_boot.py` 新增一条断言钉住这件事——`.probe-title` 里不许出现 `line-clamp` /
`overflow:hidden`，必须有 `white-space:normal` 与 `overflow-wrap:anywhere`。全量测试通过。
`style.css` 在 `index.html` 里带 `?v=` 版本号，本版升到 3.6.209，浏览器会自动重新取，不会吃旧缓存。
## 2026-11-01 · 面板 3.6.208 / APP 3.7.113（未变）/ API 1 · 清掉 6 份重复作品（170.8MB）；新增 scripts/find_duplicates.py（DeepSeek-V4.1-Flash）

用户 2026-11-01：「内容库内有不少重复作品，其中有的居然还是内容相同名字却不一样的」。
扫完：**6 组重复 / 12 份 / 可回收 170.8MB**，6 份冗余已删。

**判据（为什么不用整包 sha1）**：同一套图换个文件名、换 zip↔7z、换压缩率，整包 sha1 必然不同；
但**每页原始字节的 CRC32 不变**。所以指纹取 `sha1(排序后的 (条目名, CRC32, 解压大小))`，
只读压缩包中央目录、不解压，2404 部实测 0.5 秒。

**保留份判据**（`_pick_keeper`，按优先级）：名字没被加 `(N)` 后缀（那个后缀是撞名自动加的，
本就说明是后来的第二份）→ 页数多（更完整）→ **所属社团的作品数多** → 目录名与 circle 对得上 →
先入库。第 3 条是实测逼出来的：`[Healthyman] Watashi no Otou-san` 与
`[毎日健康生活 (ヘルシーマン)] 「わたしのおとーさん」` 内容完全相同，而 `Healthyman` 只是这个社团的
罗马字写法、名下就 1 部；按旧判据会留下罗马字那份。现在留下的是 `毎日健康生活`（7 部）那份，
**`Healthyman` 这个伪社团随删除一起消失**（742 个社团，原 743）。

**删掉的 6 份**：5 份是撞名副本（`(2)` / `(1)`），1 份是上面那个罗马字重复。
逐份比对指纹一致后删除，清单 `_rescue/重复清理-20261101-014609.json`，并记 `delete_audit`。
重扫后：DB **2404** / 索引 **2404** / 磁盘 **2405** 个文件，0 丢档、0 索引不一致。

**为什么会出现**：内容去重只挂在**收件箱 / 导入**这条路上（`services/inbox.py::_find_content_dup`
按 size 圈候选、sha1 终判）；直接拷进分区目录、爬虫直下、以及"扫描时才发现"的作品都不过那道闸门。
这 6 组文件的 mtime 都在 02-01 ~ 10-05，属于老数据。

**顺带核过、未动的 8 部**：名字以 `(数字)` 结尾但没有同内容孪生——数字是标题自带的
（例如 `[銀糖製菓 (玉砂糖)] 玉砂糖 (17019837)` 是 pixiv 作品号），删了是删作品，不是去重。

新工具 `scripts/find_duplicates.py`：默认只报告，`--apply` 才删（写清单 + 删除审计），
4 条测试钉住"跨压缩率指纹一致""不同页指纹不同""只报成对不报单个""保留份判据"。全量 **977 项通过**。
## 2026-11-01 · 面板 3.6.207 / APP 3.7.113（未变）/ API 1 · 清掉 Gradle 家目录里用不着的 9.7.0（C 盘 3.0GB→1.7GB）；说清它为什么在 C 盘

3.6.206 只清了 `android/`（预算内）。预算**之外**还有一头：`C:\Users\33573\.gradle` 3.0GB。
它不是谁"搬"到 C 盘的——那是 **Gradle 用户家目录的默认位置**（`%USERPROFILE%\.gradle`，
全用户共享、第一次构建自建）。仓库里 `android/toolchain/` 只放"版本要钉死"的东西
（SDK / JDK / Gradle 发行版），依赖缓存与 transform 产物由 Gradle 自己管，默认就落在用户目录。

**拆开看，1.27GB 是彻底用不着的**：本项目构建固定用 `toolchain/gradle-8.11.1`，但家目录里躺着
一整套 **Gradle 9.7.0** 的痕迹（来源应是 Android Studio / 某次外部 gradle 调用）：

| 路径 | 体积 |
|---|---:|
| `caches/9.7.0` | 1.1 GB |
| `wrapper/dists/gradle-9.7.0-bin` | 163 MB |
| `daemon/9.7.0` | 47 MB |

删除后：`~/.gradle` **3.0G → 1.7G**（省 1.3GB）。**保留** `caches/modules-2`（888MB，AGP/Kotlin/
Compose 的 jar）与 `caches/8.11.1`（784MB，当前构建用的 transform 缓存）——离线构建靠它们。

**验证**（不是推断）：删前先 `gradle --stop` 收掉 daemon，删后立刻跑
`assembleDebug --offline` → `BUILD SUCCESSFUL in 1m`，APK 18.1MB 正常产出；随后清掉构建产物，
`android/` 仍为闸门口径 582MB / 预算 640MB。

**留意**：以后若用 Android Studio 或任何 Gradle 9.x 工具打开本工程，它会重新生成 9.7.0 那份缓存
（约 1.3GB）——那不是异常，是那个工具自己的家目录；真要长期省 C 盘，得给构建入口固定
`GRADLE_USER_HOME`（本次没做，因为 C 盘还有 179GB 空闲）。

## 2026-11-01 · 面板 3.6.206 / APP 3.7.113（未变）/ API 1 · android 工具链再瘦 359MB（941→582）；查清 AGP 8.10.1 只要 build-tools 35.0.0，预算 950→640（DeepSeek-V4.1-Flash 接手断点）

上一轮（3.6.204）结束时 `android/` 闸门口径 **914MB**（`du` 口径 941MB）、预算 950MB——**只剩 36MB 余量**，下一个构建就会顶到闸门。
断点正停在"试删 `build-tools/35.0.0`"上：删了 AGP 会自己装回来（`Install Build-Tools 35 complete`），
所以那条路是死的。本轮先把"到底要哪一版"查清，再动刀。

**查清的依赖**：AGP 8.10.1 + `compileSdk = 36` → 需要 `build-tools/35.0.0` 与
`platforms/android-36`。而目录里同时躺着 `build-tools/36.0.0`，那是历史残留（AGP 不用它）。

删掉的四样（全部先在 `android/` 外暂存，构建证明不需要后才真删）：

| 删除项 | 体积 | 依据 |
|---|---:|---|
| `build-tools/36.0.0` | 138 MB | AGP 8.10.1 用 35.0.0；删后离线构建照常 |
| `cmdline-tools/`（sdkmanager 等） | 147 MB | 仓库脚本零引用（`grep sdkmanager` 无命中）；构建不经过它 |
| `jdk17/lib/src.zip` | 51 MB | 只是 JDK 源码，供 IDE 跳转；编译不需要 |
| 构建产物（`app/build`、`.gradle`、`.kotlin`） | ~20 MB | 可重建 |

**证据（不是推断）**：删除前后各跑一次 `assembleDebug --offline`——删除前 `BUILD SUCCESSFUL
in 1m 13s`（35 tasks），删除后 `BUILD SUCCESSFUL in 28s`（35 tasks 全部执行），APK 18.1MB 正常产出。

**预算棘轮**：清完闸门口径实测 **582MB**（`du` 口径 610MB，两头都是 -331MB 左右），`BUDGET_MB` 950 → **640**（留 58MB 余量），纪律文档同步。
`prune_android.py` 增加"列出 `build-tools/` 各版本体积"（只报告不删——删错版本会被 AGP 下回来，
这个判断要人来做）。

**保留不动的**：`platforms/android-36`（编译必需）、`build-tools/35.0.0`（AGP 必需）、
`gradle-8.11.1`（离线构建的发行版）、`jdk17`（除 src.zip 外）、`platform-tools` 17MB（adb，
脚本零引用，留作手工装卸兜底）。

**还剩一头大象在预算之外**：`C:\Users\33573\.gradle` 有 **3.0GB**（`caches` 2.8GB 装的是
AGP/Kotlin/Compose 依赖）。它是**离线构建赖以生存的东西**，删了 `--offline` 就构建不了，
所以本轮不碰；要压它只能配 Gradle 的缓存保留策略（`org.gradle.cache.cleanup`）或定期
`gradle --stop` 后清 `caches/` 下旧版本，属于另一件事。

验证：全量 **973 项通过**、`quality_gate` 通过（android/ 582MB ≤ 640MB）。

## 2026-11-01 · 面板 3.6.205 / APP 3.7.113（未变）/ API 1 · 「一键重启偶发起不来」补现场：两条重启路径的子进程输出都落文件（DeepSeek-V4.1-Flash 接手断点）

10-31 夜里排查"服务莫名没了"时反复卡在同一处：**重启失败没有任何输出可查**。
两条拉起路径都把子进程的输出扔进虚空：

1. 启动器的 `_spawn`：`Popen(...)` 没重定向 stdout/stderr，而 `CREATE_NO_WINDOW` 下那两
   个句柄是无效的。端口没让出来时 `_bind_one(strict=True)` 打的「[错误] 端口 xxx 被占用」
   就此消失，启动器只能提示"查看 `_logs/Index_error.log`"——那里根本没有子进程的输出。
2. 面板自重启 `_exec_self`：Windows 上 `os.execv` 是"新起进程 + 旧进程退出"，新进程
   **继承句柄**；句柄无效 → 新进程在 logging 配好之前的任何报错（最典型就是 bind 失败）
   同样丢失。表现正是"点了重启，服务没了，日志里一个字都没有"。

改法：

- `launcher_proc::_spawn` 把子进程输出接到 `_logs/panel_<port>.out.log`（追加，超 256KB
  轮转 `.old`）；`_spawn_failed` / `restart_service` 的失败提示与 `Index_error.log`
  都带上该文件最后几行——"起不来"从此自带原因。
- `services/panel_admin::_redirect_output_to_log`（新增）：`_exec_self` 在 `os.execv` 前
  把 fd 1/2 `dup2` 到同一个日志，重启后的进程继承的就是它。
- `_exec_self` 的 `os.execv` 包了 `except`：解释器路径被换、杀软拦截这类情况下
  **本进程继续提供服务**并记日志，而不是让服务凭空消失。

**验证**（真实链路，非模拟）：连点 4 次 `/api/panel/restart`，4/4 都在 1.7s 内恢复、
PID 每次都变（12072→21884→43432→6060→23524），每次日志 +809 字节，内容正是从前丢失的
启动横幅与"已启动"提示。**偶发失败本轮没有复现**，所以不能说根因已修——但下一次它再
出现时，原因会写进 `_logs/panel_<port>.out.log` 并显示在启动器的提示里，第一次就能定性。

新增 3 条测试：`_spawn` 必须重定向（且 stderr 并到 stdout）、`_spawn_failed` 提示必须
带日志尾巴、`_redirect_output_to_log` 落点正确。全量 **972 项通过**，`quality_gate` 369
文件在预算内。

**顺手订正 3.6.204 的一处编号撞车**：android 磁盘预算当时叫 **F006**，可 F006 早已是
「未导入的模块名」（`quality_gate::_check_undefined`）——两套规则共用一个号，纪律文档
按号指过去会看错规则。现已改为 **F008**（`scripts/gate_android.py` RULE、`quality_gate.py`
注释、`docs/engineering-discipline.md` 两处表格/正文、`tests/test_gate_android.py` docstring
同步）。

## 2026-11-01 · 面板 3.6.204 / APP 3.7.113（未变）/ API 1 · android 再加 214MB；F006 磁盘预算入闸（预算 950MB）；实测证明删 jmods 不影响出包（WorkBuddy/DeepSeek-V4.1-Flash）

用户 2026-10-31：「删掉，原先删的地方也一样要加约束，保证以后不会再继续膨胀」。

**一、又删了 214MB，但其中一半是白删**：

- `jdk17/jmods`（75MB）—— 只有 `jlink` 用得到，**删对了**：随后完整跑了一次
  `assembleDebug`，`app-debug.apk`（17.3MB）正常产出，证明编译链路不依赖 jmods。
- `build-tools/35.0.0`（139MB）—— **删错了，而且当场被证明**：下一次构建时 AGP
  自己把它装回来了，日志写得很清楚（`Preparing "Install Android SDK Build-Tools 35
  v.35.0.0" → complete`）。AGP 8.11 的默认 build-tools 就是 35.0.0，36.0.0 才是顺带装的。
  所以规则里**不判 `build-tools/` 多版本**——删它等于逼构建联网重下 139MB。

**二、约束落地（这次是真机器兜底，不是靠记性）**：

- `scripts/gate_android.py` 新增闸门规则 **F006**：`android/app/build` 存在、
  `platforms/` 里有与 `compileSdk` 不匹配的版本、或 `android/` 总量超预算 → 违规。
- `scripts/prune_android.py` 是配套修复手段（默认只报告，`--apply` 才删），
  清 `app/build`、`.gradle`、`.kotlin` 与多余 platform。
- 预算 **950MB**：清干净后实测 914MB（含 AGP 必需的两套 build-tools + 全部 platform-tools），
  余 36MB。写进 `docs/engineering-discipline.md` §3.1 的上限表。
- 7 条测试钉住：干净树放行、构建产物报、多余 platform 报、**build-tools 多版本不报**、
  没有 `android/` 的公开版放行、compileSdk 解析、prune 的删除清单不含当前 platform。

**三、账**：`android/` 1.5GB → **914MB**（平台残骸 296 + 构建产物 124 + 首轮 build-tools 139
→ 其中 139 被 AGP 装回，净省约 586MB）。这条以后每次跑闸门都会盯着，超了就红。

验证：编译实测通过（`assembleDebug` 6m31s，产物 17.3MB）；全量 **969 项通过**，
`quality_gate` 369 文件在预算内。

