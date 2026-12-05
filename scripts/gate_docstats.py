#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/gate_docstats.py —— 生成 `docs/STATS.md`（文档数字的唯一事实源）。

## 为什么单独一个模块

`quality_gate.py` 本身已到 400 行预算；把统计逻辑塞进去等于用一个超预算的改动去修
另一个超预算的问题。这里与 `gate_data.py` 同规格：只做一件事，由主闸门分派。

## 为什么要有它

`architecture.md` 曾写「87 端点 / 12 个域」，2026-11-03 实测是 102 / 14；README 写
「js/ 13 片」，而脚本数早已变过好几轮。**规则靠机器判、数字靠手抄，后者必然烂。**
所以数字集中到一个能重新生成的文件里，文档只引用、不抄写。

## 口径

* 文件范围与 `quality_gate.scan_files()` 完全一致（`.py` / `.js` / `.kt`，跳过缓存/构建目录）
* "有效代码行"用调用方传进来的 `code_lines_fn`，与闸门同一口径（排除空行/注释/docstring）
* 端点数按 `routes/*.py` 里 `ROUTES = [...]` 的条目数算，不读运行中的 `app.url_map`
"""
import ast
import os
import re
import time

DOC_STATS = "docs/STATS.md"
_VERSION_LINE = re.compile(r"（生成于 [^）]*）")


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as f:
        return f.read()


def routes_stats(files, root):
    """(域数, 端点数)：数 `routes/*.py` 里 `ROUTES = [...]` 的条目。"""
    domains = endpoints = 0
    for p in files:
        if not p.startswith("routes/") or not p.endswith(".py"):
            continue
        if p.rsplit("/", 1)[-1] in ("__init__.py", "host.py"):
            continue                                    # 说明与兼容层，不是域
        m = re.search(r"^ROUTES\s*=\s*\[(.*?)^\]", read(root, p), re.S | re.M)
        if not m:
            continue
        n = len(re.findall(r"^\s*\(\s*['\"]", m.group(1), re.M))
        if n:
            domains += 1
            endpoints += n
    return domains, endpoints


def count_py(files, root, code_lines_fn):
    """(文件数, 物理行, 有效代码行, 函数数, 带返回注解函数数)。"""
    total = code = fn_n = fn_ann = 0
    py = [p for p in files if p.endswith(".py")]
    for p in py:
        src = read(root, p)
        total += len(src.splitlines())
        try:
            tree = ast.parse(src)
        except SyntaxError:
            code += len(src.splitlines())       # 解析不了按物理行计，别把数字算没
            continue
        code += code_lines_fn(src, tree) if code_lines_fn else len(src.splitlines())
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_n += 1
                if n.returns is not None:
                    fn_ann += 1
    return len(py), total, code, fn_n, fn_ann


def count_tests(files, root):
    """(测试文件数, 测试函数数)。"""
    tests = [p for p in files if p.startswith("tests/")]
    n = sum(len(re.findall(r"^def test_", read(root, p), re.M)) for p in tests)
    return len(tests), n


def markdown(k):
    """渲染成 Markdown。k 是各项指标，键名即模板占位。"""
    return f"""# 代码度量（自动生成，勿手改）

> 由 `python scripts/quality_gate.py --doc-stats` 生成（生成于 {time.strftime('%Y-%m-%d %H:%M')}）。
>
> **本文件是这些数字的唯一事实源。** `architecture.md`、`README.md` 里不再手抄——
> 手抄必漂：2026-11-03 核查时 `architecture.md` 写着「87 端点 / 12 个域」而实测 {k['endpoints']} / {k['domains']}，
> 且 `theme` / `probe` / `pair` / `remote` 四个域一直没被登记进那张表。
> 改完结构重跑一次，别手改这里的数。

## 总览

| 指标 | 值 |
|---|---:|
| Python 文件 | {k['py']} |
| Python 物理行 | {k['total']:,} |
| 有效代码行（排除空行/注释/docstring） | {k['code']:,} |
| 函数总数 | {k['fn']:,} |
| 带返回类型注解的函数 | {k['ann']}（{k['ann_pct']:.1f}%） |

## 结构

| 指标 | 值 |
|---|---:|
| 路由域 | {k['domains']} |
| HTTP 端点 | {k['endpoints']} |
| 逻辑文件（走 800 / 400 行预算） | {k['code_n']} |
| 数据文件（走 data_lines 预算） | {k['data_n']} |
| 前端 `<script src>`（`static/index.html`） | {k['scripts']} |
| Kotlin 文件（`android/app/src/`） | {k['kt']} |

## 测试

| 指标 | 值 |
|---|---:|
| 测试文件（`tests/`） | {k['tests']} |
| 测试函数（`def test_`） | {k['test_fn']} |

---

*产生方式：`python scripts/quality_gate.py --doc-stats`（`--report` 不判定它，改结构后记得重跑）。*
"""


def write(files, root, code_lines_fn=None, is_data_fn=None):
    """算出全部指标并写盘。内容没变就不写（否则每次跑都改时间戳，git 里全是噪音）。"""
    py_n, total, code, fn_n, fn_ann = count_py(files, root, code_lines_fn)
    domains, endpoints = routes_stats(files, root)
    tests, test_fn = count_tests(files, root)
    data_n = sum(1 for p in files if is_data_fn and is_data_fn(p))
    kt = [p for p in files if p.endswith(".kt")]
    html = os.path.join(root, "static", "index.html")
    scripts = len(re.findall(r"<script\s+src=", read(root, "static/index.html"))) \
        if os.path.exists(html) else 0

    k = dict(py=py_n, total=total, code=code, fn=fn_n, ann=fn_ann,
             ann_pct=(fn_ann * 100.0 / fn_n) if fn_n else 0.0,
             domains=domains, endpoints=endpoints, data_n=data_n,
             code_n=len(files) - data_n, scripts=scripts, kt=len(kt),
             tests=tests, test_fn=test_fn)
    text = markdown(k)

    path = os.path.join(root, DOC_STATS)
    old = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if _VERSION_LINE.sub("", old) == _VERSION_LINE.sub("", text):
        print("数字未变，" + DOC_STATS + " 无需改动")
        return 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("已更新 " + DOC_STATS)
    return 0
