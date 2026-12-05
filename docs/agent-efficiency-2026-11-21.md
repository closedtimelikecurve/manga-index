# 模型维护效率诊断与改造（2026-11-21）

> 起因：维护者反馈"模型干活效率很低、token 消耗快、投入产出比越来越低"。
> 本文是实测账 + 五项改造 + 改造后的数字，不含方法论文。改动本身见
> `CHANGELOG.md` 2026-11-21 条目。

## 一、钱到底烧在哪（实测，不是估算）

| 项 | 实测值 | 说明 |
|---|---:|---|
| 会话固定必读文档 | **≈13.8 万 token** | MEMORY 7.5k + README 8.2k + architecture 8.7k + discipline 10.7k + CHANGELOG **10.2 万** |
| `CHANGELOG.md` | 4,681 行 / 353 KB / **10.2 万 token** | 132 条，纪律文档要求"开工先查"，于是每轮先烧掉 10 万 |
| 归档合计 | 09 月 3.6 万 + 10 月 20.3 万 token | 与当天改动基本无关 |
| 版号三处手工同步 | 35 处 `?v=` + VERSION + app.py | 近 30 天 **184 个提交**同时改 VERSION + index.html，纯同步开销 |
| 全量 pytest | **2,527 项 / 169~188 秒** | README 写的是"约 100 秒"，实际慢 70%；`-m "not slow"` 写"35 秒"实际仍 >120 秒 |
| 测试耗时集中度 | **8 个用例占 57.8%**，18 个占 66.9% | 最慢 `test_crawl_eh.py::test_fetch_zip_pages_fallback_full_chain` 11.19 秒 |
| 那个 11 秒的真因 | `crawl_ehentai.py` 里 4 处 `time.sleep`（3~6 秒抖动）**在离线用例里真睡** | 不是慢逻辑，是白等 |
| 单条 CHANGELOG 体量 | 132 条平均 35.2 行，**64 条超 §4.12 的 30 行上限**，最肥 97 行 | 纪律写了但没人量 |
| 纪律文档漂移 | §二 第 5 步写"当前 **374 项**测试" | 实际 2,527，差 6.7 倍 |

**结论**：成本不在"模型想得太多"，而在三件工程债——
① 让模型每轮先读 10 万 token 的档案；② 让模型手工维护机器能维护的版本号；
③ 让模型为改 30 行代码跑 2,527 个测试，其中一半耗时压在 8 个白等的用例上。

## 二、五项改造（都已落地、都实测过）

### 1. `AGENTS.md` —— 入口地图，替代"通读文档"

1,545 token。回答"该读哪份、跑哪条命令"，明确写着 `CHANGELOG.md` / 归档**不是必读**，
只准 `grep` 标题或 `changelog_tool.py titles`。这是把 13.8 万压到 1.5k 的那一刀。

### 2. `scripts/bump_version.py` —— 版本三轴一条命令

```bat
python scripts\bump_version.py panel 3.9.35   :: VERSION + app.py + index.html 35 处 ?v=
python scripts\bump_version.py app   3.9.18   :: build.gradle.kts 的 versionName
python scripts\bump_version.py api   2        :: app.py 的 SERVER_API_LEVEL
python scripts\bump_version.py --check        :: 只校验
```

二进制读写保留 CRLF/LF（VERSION 是 CRLF，用文本模式写会多出一整行 diff 噪音）。
实测：升 3.9.99 → 三处全改、`--check` 通过；故意改坏一处 → `--check` 退 1 且
`test_static_boot.py::test_index_assets_cache_busted` 立刻红。

近 30 天有 184 个提交是"改 VERSION + index.html"——这条命令直接吃掉这部分。

### 3. `scripts/test_map.py` + `scripts/affected_tests.py` —— 改动 → 该跑的测试

用 `sys.monitoring`（Python 3.13）在 `pytest_runtest_call` 窗口记录函数入口，
生成倒排表 `docs/test-map.json`：**源文件 → 命中过它的测试文件**。

| 改动 | 该跑的测试 | 实测耗时 | 对比全量 |
|---|---:|---:|---:|
| `routes/theme.py` | 3 个文件 / 53 例 | **2.5 秒** | 169 秒 |
| `services/crawl_run.py` | 7 个文件 / 89 例 | **18.9 秒** | 169 秒 |
| `services/watermark.py` | 63 个文件 / 744 例 | 44.8 秒 | 169 秒 |
| `app.py` / `netaddr.py` | 763~764 例（30%） | 自动提示"直接跑全量更划算" | — |

关键取舍：只记**测试函数体**，不记 setup/teardown/import。否则 `panel/terms.py`
这类"被 app 导入即执行"的文件会出现在每一个测试里（平均每例 5.74 个文件 → 2.11 个）。
没有任何源文件被超过 50% 的测试覆盖，所以子集永远有意义。

### 4. `scripts/preflight.py` —— 一条命令跑完该跑的

版号三轴 → 工程纪律 → 测试，全过打 3 行 ✓；失败直接打 `next: <可复制的命令>`。
`--quick` 用 `git status` 定改动面自动选测试，遇到"热文件"自动升级全量。
`--no-tests` 只查纪律（0.9 秒）。

### 5. `scripts/changelog_tool.py` + 11 月归档 —— 让档案不再是必读

- `titles [YYYY-MM]`：353 KB → 21.5 KB，只打标题行，先定位再读那一条；
- `stats`：量每条行数，谁超 30 行一目了然；
- `archive YYYY-MM --keep N`：按物理月份**纯搬移**（正文逐字不动）。

本次执行 `archive 2026-11 --keep 15`：主文件 4,681 → 486 行（**10.2 万 → 1.2 万 token**），
117 条落 `CHANGELOG-archive-2026-11.md`。自证脚本按"标题 + 正文行"做集合比对：
**丢失 0 条、正文被改 0 条、新增 0 条**。

> 顺带修了 `--keep` 的 bug：主文件按时间倒序，`picked[:-keep]` 会留下**最旧**的 N 条。
> 已改为 `picked[keep:]`。第一次归档就是这么错的，当场回滚重做。

## 三、顺手修掉的两个真 bug（不是文档债）

1. **`crawl_ehentai.py` 的 4 处 `time.sleep` 在离线用例里真睡** —— 加了 `_sleep()`
   作为唯一出口，测试用 autouse fixture 换成记账替身：
   `tests/test_crawl_eh.py` **13.51 秒 → 0.53 秒**（省 96%）。替身还顺带断言了
   "逐页路确实按 SLEEP_IMG 3~6 秒节流"，覆盖从"没测"变成"测了"。
   全量 pytest 因此 **188 秒 → 169 秒**。
2. **文档数字漂移** —— discipline §二 "374 项"、README "约 100 秒 / not slow 约 35 秒"、
   CHANGELOG 抬头 "334+ 项"，全部改成实测值。

## 四、改造后的账

| | 改造前 | 改造后 |
|---|---:|---:|
| 开工必读 | ≈13.8 万 token | **1.5k**（AGENTS.md）+ 按需 grep |
| 改 1 个路由文件后的验证 | 169 秒全量 | **2.5 秒**（preflight --quick） |
| 改 1 个 service 后的验证 | 169 秒全量 | **19 秒** |
| 升版号 | 手改 37 处、易漏 | 1 条命令 |
| 全量 pytest | 188 秒 | 169 秒 |
| 查历史 | 读 10 万 token | `titles` 2 千 token |
| CHANGELOG 主文件 | 4,681 行 | 486 行（留最近 15 条） |

按"一次会话改一处"的典型节奏估算：每轮省下的固定开销 ≈12 万 token，
验证时间从 169 秒降到 3~20 秒——这才是投入产出比真正的变化。

## 五、还没做的（明确列出，别当已完成）

1. **`tests/test_artist_follow.py` 里仍有 `time.sleep(1.1)` × 3** —— 那三处是
   "跨秒边界才有意义"的语义需求（`added_at` 按秒截断），不能简单替身化，
   要么改被测代码支持注入时钟，要么保留。当前它占 2.3 秒，优先级低。
2. **没有 pytest-xdist** —— 环境里未安装。装上后全量可再切到 4 核并行（估 50~60 秒），
   但要先确认 27 个走子进程的用例（`test_crawl_ext.py` 等）能并行隔离。
3. **`CHANGELOG-archive-2026-10.md` 仍有 20.3 万 token** —— 已不在必读路径，
   若还要更省，可再按月内周切分，收益有限。
4. **`docs/engineering-discipline.md` 仍是 10.7k token** —— 只把 §二 指向了新脚本，
   没做瘦身。真要压，得先把 §四 的 12 条结构纪律逐条判断"是否已由闸门机器判定"。
