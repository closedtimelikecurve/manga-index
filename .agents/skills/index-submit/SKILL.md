---
name: index-submit
description: 在这个仓库提交改动的完整流程——怎么拆成多个提交、提交信息什么格式、CHANGELOG 怎么写、版号什么时候升。每次 git commit 前用它。
whenToUse: 代码改完了要提交；或者一次对话里有好几个不相关的要求，不确定该拆几个提交
---

# 提交：一个提交 = 一个意图

## 一、提交前必须过的三道

```bat
python scripts\preflight.py
```

版号三轴 → 工程纪律 → 全量 pytest，全过才提交。失败会打 `next: <命令>`，照抄。

预提交钩子（`.githooks/pre-commit`）只跑 `quality_gate.py`（约 1 秒，不跑测试），
所以**测试必须自己跑**，别指望钩子。

## 二、拆不拆：三个判据（任一成立就拆）

1. **能否独立回滚**——只想撤其中一件事 → 拆；
2. **性质是否相同**——纯搬移 vs 行为变更、重构 vs 修 bug、功能 vs 文档订正 → 拆；
3. **提交信息是否需要写"顺便"**——需要写，就已经是两个意图了 → 拆。

反过来，**一个需求横跨后端 + 前端 + 测试 + 文档**（如"搜索加高亮"）→ **一个提交**，
它们共同构成一个意图。约束的是提交粒度，不是文件数量。

真实教训：把"面板加排序"和"修上传超时"放一个提交，线上出问题无法二分定位，
回滚还会把好的改动一起撤掉。

## 三、提交信息格式

```
<type>(<scope>): <一句话说清改了什么>（面板 3.9.35 / APP 3.9.18）
```

- type：`feat` / `fix` / `perf` / `refactor` / `test` / `docs` / `chore` / `data`
- scope：模块名（`crawl` / `watermark` / `naming` / `changelog` / `devx`…）
- 标题用中文，写"改了什么 + 为什么"，不写"修改了 xx 文件"
- 正文**必须有一段讲清根因**（为什么原来那样是错的），末尾一行
  `验证：pytest 2527 passed；quality_gate 通过`
- 小改动不升版号的，标题里写 `（面板 3.9.34（未变））` 明确不动

## 四、CHANGELOG 条目

抬头固定格式：

```
## 2026-11-21 · 面板 3.9.35 / APP 3.9.17（未变）/ API 1 · <标题>（署名）
```

- **≤30 行**（§4.12）。只写结论与关键数字，长篇复盘另建 `docs/` 并在条目里指过去；
- 一条一个意图；纯搬移只写"搬了多少、自证怎么做的"，不复述内容；
- 验证段只留结论（`pytest 2527 passed`），不贴日志；
- 加在文件顶部、`## 2026-11-` 最新那条之上。

## 五、版号什么时候升

| 改了什么 | 升什么 |
|---|---|
| 面板 `.py` / `.js` / `static/` 任何行为 | `python scripts\bump_version.py panel X.Y.Z` |
| 只改文档 / 测试 / `scripts/` 工具 | **不升** |
| APP 的 Kotlin | `bump_version.py app X.Y.Z` |
| 端点契约变更（APP 需同步） | 还要 `bump_version.py api N` |

`versionCode` 是 `yyMMddHH` 自动时间码，**不要手写**。改完 `bump_version.py --check` 必须一致。

## 六、收尾

- 运行时产物不入库：`_state/` `_logs/` `_inbox/` `config.json` `meta.db` `_cache/`；
- 临时文件（`_cache/msgN.txt`、`_cache/*.tmp`）提交前删掉；
- 一次提交完 `git status --porcelain` 应该是空的。
