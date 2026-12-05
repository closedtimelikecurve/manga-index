# 优化计划（2026-11-03）

> 起因：外部 agent 对当前代码质量做了一次通读评估（7/10）。本文档先**逐条核实**它的结论，
> 再据此排计划——不复述它的原话，只保留经我方实测站得住的部分。
>
> 本文档是计划，不含代码变更；实际落地时按阶段分别记 CHANGELOG。

## 一、核实结果

统计口径：`app.py`、`services/`、`routes/`、`panel/`、`crawlers/`、`tests/`、`scripts/` 全量 `.py`，
`ast` 解析（排除 `__pycache__`/`.venv`/`android`）。前端的 `grep`/`wc` 为原始计数。

| 评价项 | 评价方给的 | 我方实测 | 结论 |
|---|---|---|---|
| 函数总数 / 带返回注解 | 0 / 4162 | **0 / 4138**（ast 遍历 FunctionDef+AsyncFunctionDef） | **成立** |
| app.py 剩余规模 | 7 个 def | 7 个 def、746 物理行 / 304 代码行 | 成立 |
| 路由域数量 | 13 | **14**（admin/authors/crawl/inbox/library/manage/manage_circle/media/meta/originals/pair/probe/remote/theme） | 评价少算 1，`routes/__init__.py` 写"10 个域 / 74 端点"也过时 |
| `h()` 回指 | 556 处 | **881 处** `h().xxx` | 比评价更严重 |
| 前端 `<script>` | 51 | 51（`grep -c '<script' static/index.html`） | 成立 |
| i18n 切片 | 7 语言 × 4 片 | 成立，且切片痕迹明显：`th` 230/401/86/45 行 | 成立 |
| 安卓 | 89 kt / 17,847 行 / 无 test | 89 kt，`android/app/src/` 下**只有 `main`**，`build.gradle` 无 `testImplementation` | 成立 |
| CHANGELOG | 12,096 行 | 12,201 行 | 成立 |
| 代码内版本号 | 1,118 处 | **647 处**（`.py` 内 `3.6.xxx`/`3.7.xx`，不含 md/tests） | 数量级成立，口径不同 |
| 无 CI | 无 `.github` | 确认无 | 成立 |
| 无 `requirements-dev.txt` | 成立 | 只有 `requirements.txt`，pytest 在注释里 | 成立 |
| **`_ensure_columns` 用 `except: pass` 吞列迁移失败** | P2 隐患 | **已修（3.6.239）** | **不成立，见下** |

### 唯一被证伪的一条

评价把 `meta_store.py` 的 `_ensure_columns` 列为"守在最不该静默位置"的隐患。
实际代码已不是那样：

```python
# meta_store.py:408
def _ensure_columns(c):
    """既有 meta.db 的列迁移（实现在 services/db_bootstrap；补不上列会抛出）。"""
    from services.db_bootstrap import ensure_columns
    return ensure_columns(c)
```

```python
# services/db_bootstrap.py:86
except sqlite3.OperationalError as e:
    if "duplicate column name" in str(e).lower() and _has_sha1(c):
        return                     # 并发首启：别人刚加上，复查即成功
    log.critical("meta.db 的 works 表缺 sha1 列，且补列失败…：%s", e)
    raise                          # 缺列是必炸状态，不让连接交出去
```

不只是改成了 raise，还处理了并发首启的重复列。**这条从计划里划掉**——
它说明那份评价读的代码快照不是最新的，其余结论我按上表重新校准过。

### 一处它对分数的误配

类型那个 **3 分**我不同意。0/4138 是事实，但本项目是"单机 Flask + 自用文库"，
返回 `tuple/list/dict` 的端点占绝大多数，全量注解的成本远超收益（4138 个函数签名要改，
且改完 `mypy` 也通不过——`h()` 返回 `Any`，注入点全是动态的）。
**该加注解的是纯函数层，不是全仓**。计划里按这个口径做，不追求"0 → 100%"。

## 二、三条优化原则

1. **先解环，再拆依赖**。`h()` 的根因是 `python app.py` 让模块变成 `__main__`。
   不先修入口，任何"显式注入"都会被"双实例"逼回按名查找。顺序不能倒。
2. **门禁跟着改，不然会被绕过**。i18n 资源化 / 文档数字自动化，如果不调整 `quality_gate`
   的预算口径，做完了照样被 400 行上限推回碎片化。
3. **数字由机器产出**。"15 片 js / 74 端点 / 374 项测试"这类手抄数字一律改为脚本生成，
   人只写"为什么"。

## 三、阶段计划

### Stage A —— 解环（先决条件，风险最低，收益最大）✅ 已落地（3.6.241）

> **落地时方案改了**：原计划"新增 `run.py` 入口"被否掉，理由见下。
> 实际做法是**在 app.py 最顶部把自身登记进 `sys.modules["app"]`**，两行解决同一个根因。

**为什么不用 `run.py`**：读完启动链路发现三个地方硬绑 `app.py` 这个文件名——
`launcher_proc.py:314` 用 `[core.PY, os.path.join(APP_DIR, "app.py")]` 拉起进程；
`launcher_proc.py:211-248` 用 wmic/PowerShell 按"命令行带 app.py"枚举并清理孤儿进程；
`services/panel_admin.py:105` 自重启用 `os.execv(sys.executable, [sys.executable] + sys.argv)`。
改文件名要同时改"启动 / 杀进程 / 自重启"三条链路，而其中杀进程那条一旦漏改，
表现是"停止服务停不掉、只能任务管理器杀"——**收益不变，风险陡增**。

**A1. 模块名归一（已完成）**

- `app.py` 顶部（docstring 之后、第一个业务 import 之前）：
  ```python
  if __name__ == "__main__":
      sys.modules.setdefault("app", sys.modules["__main__"])
  ```
  此后 `import app` 命中 `sys.modules` 缓存，不再二次执行 app.py。
- 启动链路**一个字没改**：`python app.py`、启动器、`os.execv` 自重启、`python -c "import app"` 自检全部照旧。
- 验收证据：
  - `tests/test_module_alias.py`（新增，子进程隔离）断言 `sys.modules["app"] is __main__`、
    `import app` 同一对象、`state` 共享、Flask 实例存在；
  - `python -c "import app"` 正常注册 103 条 url rule；
  - `quality_gate` 通过（416 文件 / 10 项债务）。

**A2. `h()` 改为显式导入（已完成）**

- `panel/host.py::h()` 由 `sys.modules.get("app")` 字符串查找改为：
  先查 `sys.modules`（零风险快路径），缺失时 `import app as _app`（显式、静态可见）。
- **881 个 `h().xxx` 调用点一处未改**；`monkeypatch.setattr(app, ...)` 语义不变
  （仍是每次调用重新解析），`tests/test_crawl_parallel.py` 6 项全绿。
- 收益：IDE / 依赖分析终于能沿 `import app` 跟到应用模块，不再断链。

**顺带修正的文档**：`docs/architecture.md` §6.1、第四节的"不得 import app"铁律
——结论从"禁止（会双实例）"改为"技术上已安全，但写法仍按域分批推进"。

### Stage B —— 依赖显式化（唯一值得单独立项的技术债）

> **两批都已落地（3.6.242 routes / 3.6.243 services）**：全仓 **952 处 `h()` 调用点**清零
> （routes 343 · services 608 · panel 1），改成函数内 `import app` + `app.xxx`。
> 仓内现在只剩 `panel/host.py::h()` 本体与两个兼容再导出（`routes/host.py`、`app` 的名字面），
> 留给 `tests/test_module_alias.py` 的契约守护和外部脚本。
>
> 两处与原计划不同，都是实测逼出来的：
> 1. **不能用模块级 `import app`**（原计划 B1 第 1 步就是这么写的）。测试
>    `import routes.remote` 会反向触发 app.py，app.py 再去 `import routes.remote`
>    ——`partially initialized module has no attribute 'register'`。
>    **`h()` 的第二个理由就是这条循环导入**，第一个（`__main__`）已由 Stage A 修掉。
>    只能写函数内。
> 2. **不能直接依赖 `services.*`**（更"正确"的依赖方向）。probe 域 7 个符号全部被
>    `monkeypatch.setattr(app, ...)` 打桩，绕过 app = 打桩静默失效。所以 `app` 这层
>    间接必须留，本次只把"按名查 `sys.modules`"换成"显式 import"。
>
> **Ctx 注入没有做，而且短期内不该做**：952 处、需要先有 `create_app()`，
> 而 factory 又要求 14 个域 + 19 个 service 全部改成被动接收依赖——那是一整套重写，
> 不是在"纯搬移"框架里能完成的。本次改动已交付原计划 80% 的收益（静态可见、IDE 可跳转、
> 依赖图能画），成本是每函数一行 `import app`。

**B1. 按域消除 `h().xxx`（✅ 两批全部完成）**

- 规模修正：原写"881 处"，那是 `grep -rn | wc -l` 的**行数**；`grep -o 'h()\.'` 数出 967，
  但里面混着注释与文档里的同形文字。按 AST 数**真实调用点**（`ast.Call` + `Name('h')`）是
  **952 处**（routes 343 / 12 文件 · services 608 / 19 文件 · panel 1 / 1 文件）。
  以后引用这个数请用 952，别再用 grep 数。
- 第一批（3.6.242）：routes 14 个域（library 56 / crawl 49 / manage_circle 48 / admin 44 /
  manage 39 / media 33 / originals 32 / authors 20 / inbox 11 / meta 10 / probe 7 /
  theme 11（本来就零） / pair 零 / remote 2）。
- 第二批（3.6.243）：`services/` 19 个文件、608 处，分三批按依赖从少到多推 ——
  `crawl_dup` `delete_audit` `opener` `crawl_pick` `group_order` `originals` `panel_admin`
  `coop` `covers`（批一）→ `queries` `appenv` `inbox_import` `reconcile` `identity`（批二）→
  `server` `inbox` `manage` `scan` `index_cache`（批三）；`panel/safecover.py` 剩的 1 处同批清掉。
- **每函数一行 `import app` 会顶破 400 行预算**：`identity.py` 398→419、`scan.py` 395→418。
  处置是拆出**依赖单向的底座模块**——`services/term_index.py`（词条键/索引/名单，从 identity 拆）
  与 `services/work_identity.py`（文件名→身份字段，从 scan 拆），两份都是"底层只被上层依赖"，
  拆走不成环；名字从原模块再导出，调用面不变。不要靠删注释糊过去，也不要提预算。
- 旧提醒仍有效：`services/server.py` 的 `h().app`（Flask 实例）和 `h().CFG` 这类会被
  重新赋值的标量，仍是"每次取属性"，`app.app` / `app.CFG` 写法照旧有效。
- 实测清单（`python scripts/quality_gate.py`）：419 文件 / 10 个函数债务在预算内；
  `python -m pytest tests/ -q` 2304 passed。

**B2. 测试打桩随 B1 自然演进，不单独立项**

- 评价说"2/3 打桩可以退休"——这个预期不现实。1838 处 `monkeypatch` 里，
  大部分打的是 `subprocess.Popen`/`requests`/文件系统，跟 `h()` 无关，B1 救不了它们。
- 第一批实际遇到的唯一"该退休的打桩"：`test_routes_remote_guards.py` 里
  `setattr(rr.h(), "CFG_PORT_BIND", ...)` 与下一行 `setattr(app, ...)` 打的是同一对象
  （`h()` 返回的就是 app 模块），属重复，已删。
- 结论：B1 会让**少量**冗余打桩浮出水面，顺手删即可，别为此开专项。

### Stage C —— 消掉"合规式碎片"

**C1. `quality_gate` 预算分类：代码 vs 数据** —— **已完成（3.6.244）**。
落地为 `scripts/gate_data.py`（`DATA_LINES = 1200` + `DATA_PATTERNS` + `default_limits()`），
`quality_gate.py` 三处维度选择全改为问它要，自己不再判类别（两处各写一份必然漂移；
顺带删掉重复的 `KT_LIMITS`）。过闸结论现在分两类计数：`400 个文件（逻辑 375 走 800/400；
数据 25 走 data_lines 1200）`。预算 1200 而非本计划原先建议的 3000：合并后最大 711 行，
3000 等于永不触发（见纪律 §3.1 表格）。

- 现状：`docs/quality-budget.json` 只有一套 `code_lines: 400` 限，逼得 i18n 每语言切 4 片、
  Kotlin 出现 `StringsExtra1..14`。**把"数据"当"逻辑"管**是碎片化的直接原因。
- 动作：
  1. `quality_gate.py` 增加文件分类：命中 `static/js/i18n_lang_*.js`、`**/Strings*.kt`、
     `**/*_data.*` 等 glob 的，走 `data_lines` 预算（建议 3000），不参与 `code_lines` 判定；
  2. 其余文件维持 400/800/50/cc15 不变。
- 验收：`quality_gate --report` 输出里能看到两类分别计数；现有文件仍全部通过。

**C2. i18n 资源化为 JSON，由 Flask 内联注入** —— **部分完成（3.6.244），去掉 JSON 与内联注入**。
只做了"28 片 → 7 片"的合并：键与译文一字未改，仍走 classic script，`index.html` 少 21 个
`<script>`（51 → 30）。**不做** JSON + Flask 内联注入：`/` 是 `send_from_directory` 直发静态
文件的（`routes/library.py:34`），要内联就得改成渲染路由，为一个纯数据文件换来一条新的
出错路径（转义、缓存、调试断点），风险不抵收益。合并时脚本逐语言比对过 `Object.keys`
（7 语言各 703 条），并在 vm 里按真实顺序跑过运行时查表。
**顺带逮到一个真 bug**：`i18n_lang_zh_hant_4.js` 写的是 `I18N_PACKS['zh_hant']`（下划线），
而查表用 `zh-Hant` → 那 36 条是死数据，繁中用户一直看到简中回退；守卫正则的字符类不含 `_`，
所以长期没人发现。合并后 36 条归位，正则补 `_`。

- 现状：7 语言 × 4 片 = 28 个 `i18n_lang_*.js`，每个都是纯数据 `I18N_PACKS['th'] = {...}`，
  由 `index.html` 里 28 个 `<script>` 顺序加载。
- 动作：
  1. 一次性转换脚本：把每语言的 4 片合并为 `static/i18n/<lang>.json`（键值一字不改，
     保留原始键顺序）；
  2. Flask 渲染 `index.html` 时，把当前语言包内联为
     `<script>window.I18N_PACKS["th"] = {…};</script>`（**不打额外请求、无闪烁**）；
  3. `i18n.js` 的查表逻辑一行不改；`index.html` 少 28 个 `<script>`。
- 验收：切 7 种语言，逐语言比对"改前 vs 改后"的 `Object.keys(I18N_PACKS[lang]).length` 一致；
  `scripts/i18n_gap_report.py` 输出无新增缺口。
- 风险：`I18N_PACKS` 是全局词法环境的一部分，任何一个键丢了都是静默失效。
  **必须用脚本比对键集合，不靠肉眼**。
- 顺带：`StringsExtra1..14` 同法处理（Android 侧用 `res/values/strings.xml` 而不是 Kotlin 常量）。

**C3. 前端模块化：分两步，不要一步到位** —— **第一步已完成（3.6.244），第二步不做**。
第一步：`core.js` 的全局 `const state = {...}` 改为写在 `window.App.state` 上，其余分片用
`const state = window.App.state;` 别名（同一对象，整改面为零），`test_global_state_has_an_explicit_owner`
守着"不许再有分片自己重新绑定"。第二步（esbuild concat 成 bundle）**放弃**：本仓无 CI、
无构建步骤，`bundle.js` 一旦忘记重建就是全仓悄悄跑旧代码——这比 30 个 `<script>` 的
顺序维护更难查。要做也得先有"改动即校验 bundle 新鲜度"的闸门，那是另一件事。

- 51 个 classic `<script>` 共享全局词法环境，`core.js:22-34` 注释写着"勿调整 `<script>` 次序"。
  这是全仓最脆的一块，但**改造风险也是最高**（一次改坏 = 整个面板白屏）。
- 第一步（低风险）：保持 `<script>` 不变，只把 `core.js` 里的全局 `const state = {...}`
  收敛成一个显式命名空间 `window.App.state`。这一步消除"谁都能往全局写"。
- 第二步（可选）：`build-tools/` 里已有 esbuild，用它做**打包但不改模块语义**的事——
  把 51 个文件按现有顺序 concat 成 1 个 `bundle.js`，`index.html` 只留 1 个 `<script>`。
  顺序依赖从"HTML 里的隐式顺序"变成"build 配置里的显式数组"，仍然有序，但只有一处。
- **明确不做**：不引入 ES modules / 不重写成 Vue/React。收益不抵风险，这是个人自用面板。

### Stage D —— 文档与注释的"减法" ✅ 已落地（3.6.245）

> 与原计划的两处偏差：
> 1. 统计逻辑**没有**塞进 `quality_gate.py`——那个文件本身已在 400 行预算边缘，
>    塞进去等于"用一个超预算的改动去修另一个超预算的问题"。独立成 `scripts/gate_docstats.py`
>    （与 `gate_data.py` 同规格），主闸门只留一行分派。
> 2. 数字不是"在 `<!-- STATS:BEGIN -->` 标记块内原地生成"，而是集中到 `docs/STATS.md`
>    一个文件、文档只指向。标记块要在 .md 里维护机器格式，读起来更糟。

**D1. 文档数字由 gate 生成（已完成）**

- `scripts/gate_docstats.py` + `quality_gate.py --doc-stats` → 生成 `docs/STATS.md`：
  Python 文件/物理行/有效代码行、函数总数与注解率、路由域/端点、逻辑与数据文件数、
  前端 `<script src>` 数、Kotlin 文件数、测试文件与测试函数数。
- 端点数按 `ROUTES = [...]` 条目数算（离线、不起服务），不读 `app.url_map`。
- **修掉三处实测漂移**：`architecture.md` 的「路由层 10 个域」「87 端点 / 12 个域」「js/ 17 片」，
  实测 **14 域 / 102 端点 / 30 个脚本文件**；`theme`/`probe`/`pair`/`remote` 四域从未登记进表。
  README 的「js/ 13 片」改为描述性写法。
- 未做：`--doc-stats` 不检测"文档里的数字是否过期"，靠"改完结构重跑"。

**D2. 删注释里的版本号（已完成，1081 → 0）**

- 写了 `scripts/strip_version_comments.py`：tokenize 取 `COMMENT`、ast 取 docstring 行，
  **字符串字面量不碰**；四类删法（括号/冒号/时间/裸），「由/在/从/自 + 版本号」这类状语跳过、
  报告给人工（「已由 `<ver>` 修掉」删完读不通）。
- 规模比预估大：不是 647 处，而是 **1081 行 / 268 个文件**——预估只数了 `.py` 的行首注释，
  漏了 docstring 内联与 `tests/`（392 行）。
- 两个坑已写进脚本 docstring：① 用「压空格 / 删空括号」做 tidy 会压平行首缩进、
  把 docstring 里的 `h().xxx` 吃成 `h.xxx`（`routes/admin.py` 当场 IndentationError）；
  ② 脚本会删到自己的说明文档（里面全是版本号示例），必须用 `<ver>` 占位。

**不做（原判断仍成立）**：不裁 CHANGELOG。12,000+ 行是资产，问题是不该**继续线性增长**。
✅ **2026-11-06 已落地（改按月切）**：9/10 月共 341 条逐字折叠进
`CHANGELOG-archive-2026-09.md` / `-2026-10.md`，主文件留 11 月 47 条 + 归档索引，
12,692 → 2,630 行。原计划「只留近 2 个 minor」不适用：285 个面板版本里 3.6 段占
296 次提及，按 minor 切等于没切；10 月单月 8,711 行（68.7%）才是体积大头。
配套写作纪律见 `docs/engineering-discipline.md` §4.12。

### Stage E —— 环境可复现 ✅ 已落地

- `requirements-dev.txt`（`-r requirements.txt` + `pytest>=8.0`）、`.python-version`（3.13）。
- **额外加了一个 `scripts/check_env.py`**（原计划没有）：只靠 requirements 文件解决不了
  "`pip` 与 `python` 指向不同解释器"这个最常见的坑——装完了还是 `ModuleNotFoundError`，
  看报错查不出原因。脚本打印解释器路径/版本 + 每个依赖的状态，缺必需包时退出码 1。
- `.gitignore` 补 `.venv/` / `venv/` 兜底（`.venv/` 本来靠内部 `*` 自忽略，但那是隐式的）。
- **不加 `.github/workflows/`**：单机、无远端协作，本地 `.githooks/pre-commit` 已够；
  再加 CI 的维护成本大于收益。
- **不上锁文件**：`flask>=3.0` 这类下限够用；锁死具体版本会让"想升级 flask"变成先改锁文件。
  这个项目不是需要字节级复现的部署。
- 注意：**面板版本号没升**（3.6.245 未变）——只动依赖清单与工具，面板代码和网页零改动，
  升号只会让 `index.html` 里 30 处 `?v=` 一起变、让用户白下一遍前端资源。

### Stage F —— 安卓补最小测试（原计划待做 → 2026-11-06 改道，见本节末尾）

- 前提：不追求覆盖 Compose UI。
- 可测的纯逻辑（按性价比排序）：
  1. `Api*.kt` 的 JSON 解析（后端字段改名时会在编译期/测试期暴露，而不是线上白屏）；
  2. `AppI18n.kt` 的 `%1` 占位符替换与回退链；
  3. `AliasTree.kt`（树构建/查找，纯数据结构）；
  4. `AppState.kt` 的状态推导（最大文件 578 行，也是最容易出状态 bug 的地方）。
- 动作：`android/app/build.gradle` 加 `testImplementation("junit:junit:4.13.2")`，
  建 `android/app/src/test/java/...`，先把 1、2 两个写起来（不需要 Android 设备）。
- 验收：`./gradlew test` 能在本机跑通；`gate_kt.py` 不变。
- 收益：安卓侧从"0 自动化"变成"关键契约有守门人"，这是双端产品里最大的单点风险。

#### 落地核实（2026-11-06）：原计划四处与仓库实际不符，改走 F009 静态契约

| 原计划写的 | 实测 |
|---|---|
| `android/app/build.gradle` | 实际是 `app/build.gradle.kts`（Kotlin DSL） |
| `./gradlew test` | 仓库没有 gradlew / wrapper，得用 `toolchain/gradle-8.11.1/bin/gradle.bat` |
| 只加 `junit:junit:4.13.2` | 两个 jar 本机 Gradle 发行版自带（376 KB + hamcrest 44 KB），但 `org.json` 是 Android framework 类，JVM 单测跑 mockable android.jar 会抛 "Method ... not mocked"，还得补 `org.json:json` 并解决类冲突，或上 Robolectric |
| `AliasTree.kt` / `AppState.kt` 是纯逻辑 | 前者全是 `@Composable` 函数，后者是 Compose UI + `Context`，都不属于「最小测试」 |

`AppI18n.kt` 的 `s()` / `sf()` 倒是纯 JVM 可跑，但真正想守的两件事——
「后端字段改名 → APP 静默拿到空值」与「译文写进包但界面查不到」——都能在**源码层**
判定，不必有 JVM。落地见 `scripts/gate_android_contracts.py`（F009：端点 / 字段 /
语言包分层 / 接口级别四项契约 + 棘轮登记）与 `docs/engineering-discipline.md` §3.1：
零新增依赖、零联网、不碰工具链，接进 `pytest` 与 `quality_gate` 后全量测试即执行。

**巡检顺带查出的真实遗留（已于 APP 3.7.115 清理）**：本机路径导入的两个端点在 3.5.4
就从后端下线（`tests/test_import_only_mode.py` 断言 404），但 `ApiTransfer.kt` 的
`importPath` / `importCommit` 与 `Api.kt` 的 `ImportPathResult` 还留着（已确认无调用点，
是死代码），`source_dir` / `source_count` / `stash_id` 三个字段同理。先按棘轮登记为
已知缺口让闸门立刻可用，随后删掉 2 个函数 + 1 个数据类、把两组 `KNOWN_*_GAPS`
清零（只降不升走到零），并按版本三轴升 APP 号、出 debug 包派发；面板与接口级别未动。

**结论**：Stage F 的「补 JVM 单测」改道为「补静态契约守门」，收益里的
「关键契约有守门人」由 F009 交付。若日后仍要补运行时测试，得先解决 org.json
与 Compose UI 两个前提，单独立项，不要混在这一阶段里做。

## 四、明确不做的事

| 提议 | 为什么不做 |
|---|---|
| 全仓 4138 个函数加返回类型注解 | 成本极高，`h()`/注入点全是 `Any`，mypy 仍过不了；只给纯函数层加（`djc_parse`、`panel/naming`、`services/` 核心 6~8 个模块） |
| 前端重写成 ES modules / 引入框架 | 风险不抵收益，51 个文件的顺序依赖用 bundle 化解决即可 |
| 一次性清完 647 处版本号注释 | 必然误删"带因由"的那批，分批做 |
| 裁掉 CHANGELOG | 它是资产，只需停止线性增长 |
| 追求"覆盖率 80%" | 已用变异测试替代，这个指标对本项目无增量 |
| 给 `_ensure_columns` 做加固 | **已修**（3.6.239），无需动作 |

## 五、建议执行顺序

```
A1 入口解环        ← 先决，其他都等它
 └─ A2 h() 可静态追踪
     └─ B1 14 个域逐个显式化（可与 C/E/F 并行推进）
E  环境复现        ← 随时，半小时
D1 文档数字自动化  ← 随时，成本低、立刻止损
C1 预算分类        ← C2/C3 的前置
 └─ C2 i18n 资源化 → C3 前端 bundle
D2 版本号注释      ← 独立推进，不急
F  安卓测试        ← 独立推进
```

**节奏纪律**（沿用 `docs/engineering-discipline.md`）：

- 每个 Stage 独立提交，提交前跑 `quality_gate` + `pytest`，不做"顺手改一下"。
- 任何一步碰了打桩点，同步删 `docs/architecture.md` §"打桩点"对应行。
- 一个域/一个目录做完就收，不留"改了一半"的中间态进主干。

---

*本文档由 WorkBuddy/DeepSeek-V4.1-Flash 核实并撰写；实测数字口径见 §一。*
