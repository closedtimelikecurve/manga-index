---
name: index-verify
description: 这个仓库改完代码后怎么验证——跑哪条命令、跑多少测试、什么时候必须跑全量。改动落在 .py/.js/.kt 后、提交前用它决定验证范围。
whenToUse: 刚改完代码或文档，要在提交前确定该跑哪些测试；或者不确定 preflight / affected_tests 怎么用
---

# 验证：先算范围，再决定跑多少

## 一条命令（默认走这条）

```bat
python scripts\preflight.py            :: 版号三轴 → 工程纪律 → 全量 pytest
python scripts\preflight.py --quick    :: 只跑改动文件反推出的测试子集
python scripts\preflight.py --no-tests :: 只查版号与纪律（约 1 秒）
```

失败会直接打 `next: <可复制的命令>`，照着跑那条，不要自己猜。

## 只想知道范围，不想执行

```bat
python scripts\affected_tests.py --rev HEAD
python scripts\affected_tests.py routes/theme.py services/crawl_run.py
python scripts\affected_tests.py --rev HEAD --run      :: 算完直接跑
```

输出里出现 `[热]` 表示这个文件被超过 1/3 的测试文件碰到（例如 `app.py`、`services/netaddr.py`），
**直接跑全量更划算**，`preflight --quick` 会自动升级成全量。

## 什么时候不许用 --quick

下面任一成立就跑全量：

1. 改的是 `app.py` / `meta_store.py` / `panel/` 这类被广泛 import 的底座；
2. 改了 `PRAGMA` / 表结构 / 迁移逻辑（跨版本兼容无法靠子集证明）；
3. 改了 `static/index.html` 的 `<script>` 顺序或 `?v=`（用 `bump_version.py`，别手改）；
4. 改了解析规则（`djc_parse`、命名规范化）——它是全库数据的入口，子集覆盖不到真实数据形状。

## 实测基线（用来判断"跑出来的数对不对"）

| 命令 | 期望 |
|---|---|
| `pytest tests/ -q` | **2,527 passed / 约 169 秒** |
| `pytest tests/test_crawl_eh.py -q` | 27 passed / 约 0.5 秒（若变成十几秒，说明 `_sleep` 替身没生效） |
| `quality_gate.py` | `502 个文件 … 7 个函数债务在预算内` |
| `bump_version.py --check` | `三处一致` |

数字差得远就是环境问题（解释器不对 / 残留进程），先查 `scripts/check_env.py`。

## 不要做的事

- 不要为"看看改了什么"而跑全量——`git diff` 比它快一个数量级。
- 不要在提交信息里写"pytest 全过"却没真跑过；§4.4 把虚报视同违规。
