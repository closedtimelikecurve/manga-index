---
name: index-budget-split
description: quality_gate 报 F001/F002/F003/F005（文件或函数超行数/圈复杂度预算）时，按什么顺序拆、怎么拆才不留债务。脚本或路由文件写到一半变红时用它。
whenToUse: quality_gate 报某文件超 800 物理行 / 400 有效代码行、单函数超 50 行或 cc 超 15；或者你正准备往一个已经接近上限的文件里加东西
---

# 预算红了：先换位置，再谈拆分

## 一、先认清上限（机器判定，没有例外通道）

| 维度 | 上限 | 规则号 |
|---|---:|---|
| `.py` `.js` 物理行 / 有效代码行 | 800 / 400 | F001 / F005 |
| `.kt` 物理行 / 有效代码行 | 700 / 500 | F001 / F005 |
| 数据表（语言包、`Strings*.kt`） | 1200（只判物理行） | F001 |
| 单函数 | 50 行 / 圈复杂度 15 | F002 / F003 |
| `except: pass` | 只降不升 | F004 |
| `android/` 总量 | 640 MB | F008 |

"有效代码行"不计空行、纯注释、docstring。看当前数字：

```bat
python scripts\quality_gate.py --report
```

## 二、拆之前先问：能不能不拆

按这个顺序判断，**越靠前越省事**：

1. **能不能放到已经存在的同类文件里？** 例如小工具函数放 `common.py`，别新建文件。
2. **能不能让新东西独立成文件？** `scripts/quality_gate.py` 自己就顶满 400 行，
   所以它接入的每个检查器都是**独立文件**（`gate_data.py`、`gate_comments.py`、
   `gate_android.py`…）。新脚本一律独立文件，不要往 `quality_gate.py` 里加。
3. **确实是同一职责在膨胀** → 才按"族"拆（见下）。

## 三、按族拆，不要按行数平均切

**族 = 同一批调用者会一起用的那组函数。** 判据：拆完之后，原来 import 这个模块的地方
需要改几处？需要改一堆 import 的拆法就是拆错了。

已用过的正确拆法：

- `routes/manage.py` → `manage.py` + `manage_circle.py`（按"作品写操作 / 社团写操作"分）；
- `services/crawl.py` 被 `crawl_run` / `crawl_fetch` / `crawl_lock` / `crawl_probe` 分掉，
  入口文件只留 `_CRAWL_KINDS` 与再导出；
- 前端 `static/js/app.js` 按屏幕域拆成 `home/search/detail/inbox/…`，**共享全局词法环境**，
  所以 `index.html` 的 `<script>` 顺序有语义——只能追加，不许重排、不许并行化。

## 四、函数超过 50 行 / cc 超 15 的标准做法

**先抽"判定"，再抽"动作"**——我自己拆过的两种稳定手法：

1. **把 if/elif 链换成表**：一串 `if kind == "x": … elif kind == "y": …` 通常是 cc 爆表的原因，
   换成 `{"x": handler, …}` 字典 + 一次查表，cc 立刻回到 1~2。
2. **把"为什么命中"抽成返回原因串的小函数**：例如 `_why(rel, hits)` 只负责算
   "为什么被选中"，主流程只负责打印。这类函数天然短、好测。

拆分时保持**行为不变**：拆完先跑 `python -m pytest tests/ -q`，再提交，不要在同一个
提交里既拆又改逻辑（纪律 §二 "一个提交 = 一个意图"）。

## 五、状态行数在测试文件里也算

测试文件同样受 400 有效代码行限制。`tests/` 下的文件超过时，按被测对象拆
（`test_crawl_eh.py` / `test_eh_archive.py` / `test_ehentai_guards.py` 就是这么来的），
不要靠删断言换行数。
