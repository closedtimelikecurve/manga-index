# -*- coding: utf-8 -*-
"""routes —— HTTP 端点薄层（Stage6 起从 `app.py` 逐域迁出）。

设计约束（改这里之前必读）
  1. **`import app` 只能写在函数体内**。routes/* 是在 app.py 执行到一半时被导入的，
     模块级 `import app` 会让"直接 import routes.X"（测试就这么干）撞上尚未定义的
     `register` —— 循环导入。 app.py 顶部已把自身登记进 `sys.modules["app"]`，
     所以**函数内** `import app` 不会二次执行 app.py（见 docs/architecture.md §6.1）。
  2. **按名取值而不是按值捕获**：测试大量 `monkeypatch.setattr(app, "find_work", ...)`；
     若把函数对象存进模块级名字，打桩会**静默失效**（`test_crawl_parallel` 打的是
     `app.subprocess.Popen`，失效会让测试真的拉起爬虫进程）。写 `app.find_work(...)`。
  3. **端点函数保持模块级**：静态检查按函数名定位；注册集中在文件末尾的 `ROUTES` 表 + `register(app)`。
  4. **搬迁 = 纯搬移**：不改逻辑、不改注释、不改打桩目标。搬完跑全量测试 + `quality_gate --prune`
     （重建债务表，避免"函数换文件"被误判为新增超预算）。

Stage B：`routes/`（343 处）与 `services/`（608 处）、`panel/`（1 处）已
全部把 `h().xxx` 换成**函数内 `import app`**。代价是每个用到 app 的函数开头一行
`import app`；换来依赖对 IDE / 静态分析可见——原来那 952 处对任何工具都是断链。
`h()` 本身留在 `panel/host.py`（`tests/test_module_alias.py` 用它守"不二次执行"契约），
仓内已无业务调用点。

当前域（14 个 / 102 个端点，全部已迁出 app.py；核实）
  library.py        首页壳/config/library(+meta)/circle/works/parse-info/增补信息/search（10）
  media.py          pages/page/cover/audio(+manifest)/open（6）
  authors.py        作者别名增删查（3）
  meta.py           作品元数据、评分、收藏、阅读进度、画师、关注（17）
  originals.py      原作分区列表/检索/增删改名（6）
  crawl.py          爬虫任务状态/启停/清单（7）
  inbox.py          收件箱列表/确认/清理/删除/一键入库（5）
  manage.py         删作品/封面、画师改名、黑名单、设置/清除封面（7）
  manage_circle.py  删社团、社团改名、社团解散（3）
  admin.py          面板重启、导入、上传、备份/导出、APP 版本派发、配置保存（13）
  probe.py          分区爬取：搜索/封面/勾选下载/进度/取消（5）
  pair.py           扫码配对：票据签发/二维码/领取（6）
  theme.py          主题背景图/hero/图库（11）

`services/` 侧 608 处已于 完成（19 个文件）；identity.py 与 scan.py 因"每个函数
一行 `import app`"被顶出 400 行预算，各拆出一个只被单向依赖的底座模块
（`services/term_index.py` / `services/work_identity.py`，见各自 docstring 的依赖方向图）。
纪律：每次搬迁跑全量测试 + `quality_gate --prune`；带 `@mutating` 的端点搬走后，
`test_v330_swr_cache.py::test_mutation_gate_covers_all_lib_touch_endpoints`
仍会按调用图闭包双向对账（`app._lib_touch` / `app._archive_quiesce` 写法不变）。
"""
