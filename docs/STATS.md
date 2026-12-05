# 代码度量（自动生成，勿手改）

> 由 `python scripts/quality_gate.py --doc-stats` 生成（生成于 2026-11-11 21:58）。
>
> **本文件是这些数字的唯一事实源。** `architecture.md`、`README.md` 里不再手抄——
> 手抄必漂：2026-11-03 核查时 `architecture.md` 写着「87 端点 / 12 个域」而实测 105 / 16，
> 且 `theme` / `probe` / `pair` / `remote` 四个域一直没被登记进那张表。
> 改完结构重跑一次，别手改这里的数。

## 总览

| 指标 | 值 |
|---|---:|
| Python 文件 | 294 |
| Python 物理行 | 64,223 |
| 有效代码行（排除空行/注释/docstring） | 40,623 |
| 函数总数 | 4,240 |
| 带返回类型注解的函数 | 0（0.0%） |

## 结构

| 指标 | 值 |
|---|---:|
| 路由域 | 16 |
| HTTP 端点 | 105 |
| 逻辑文件（走 800 / 400 行预算） | 401 |
| 数据文件（走 data_lines 预算） | 28 |
| 前端 `<script src>`（`static/index.html`） | 31 |
| Kotlin 文件（`android/app/src/`） | 104 |

## 测试

| 指标 | 值 |
|---|---:|
| 测试文件（`tests/`） | 161 |
| 测试函数（`def test_`） | 2084 |

---

*产生方式：`python scripts/quality_gate.py --doc-stats`（`--report` 不判定它，改结构后记得重跑）。*
