#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/gate_data.py —— "数据文件"分类与 data_lines 预算（quality_gate 的数据口径）。

**为什么单独一类**：语言包、Android 字符串资源是**数据表**，行数随"语言数 × 条目数"线性长；
而 400 行有效代码预算是给**逻辑**定的。期间，7 个网页语言包被这条预算逼成
每语言 4 片（`i18n_lang_<x>_2/_3/_4.js`，共 28 个 `<script>`），Kotlin 侧被逼出
`StringsExtra1..14`——这就是最典型的"把数据当逻辑管"催生碎片。

：命中 DATA_PATTERNS 的文件走 `data_lines`（物理行 1200），两个维度同额，
不参与 800/400 的逻辑判定，也不该往 files 表里登记债务（登记了也没用，兜底是这条上限）。

判定函数：`default_limits(p, lim)`（供 quality_gate 的三处维度选择共用）与 `is_data(p)`。
"""
import fnmatch

# 当前最大的数据文件是合并后的语言包（711 行，约 700 条 × 7 语言）。1200 行 ≈ 留 1.7 倍余量：
# 再长说明"该按语义分组了"，而不是继续切数字片。
DATA_LINES = 1200

# `*` 在 fnmatch 里跨目录匹配，故不必写 `**`。
DATA_PATTERNS = (
    "static/js/i18n_lang_*.js",              # 网页语言包：每语言一片
    "static/i18n/*.json",                    # 若语言包改成 JSON 资源
    "android/app/src/*/assets/*_data.json",  # APP 侧随包数据表
    "android/app/src/*/*/Strings*.kt",       # Kotlin 字符串常量表（strings.xml 不扫描）
)


def is_data(path):
    """路径是否是数据文件（`.py`/`.js`/`.kt` 之外的扩展名不会进来，见 scan_files）。"""
    p = path.replace("\\", "/")
    return any(fnmatch.fnmatchcase(p, pat) for pat in DATA_PATTERNS)


def kind(path):
    """"data" / "code"——报告与提示文案用。"""
    return "data" if is_data(path) else "code"


def default_limits(path, lim):
    """该文件的默认二维上限 (物理行, 有效代码行, 类别)。

    数据 → (data_lines, data_lines)；Kotlin → 700/500；其余 → 800/400（lim 里的 limits）。
    """
    if is_data(path):
        n = int(lim.get("data_lines", DATA_LINES))
        return n, n, "data"
    if path.endswith(".kt"):
        return 700, 500, "code"                     # KT_LIMITS：Compose 声明天然啰嗦
    return lim["file_lines"], lim["code_lines"], "code"


def new_file_hint(cls):
    """未登记债务时的处置提示：数据与逻辑的拆法完全不同。"""
    if cls == "data":
        return ("；数据文件按语言/资源文件拆，不要按行数切数字片"
                "（3.6.116~3.6.151 就是这么切出 28 个语言包的）")
    return "；新文件请拆分，或把债务登记进 docs/quality-budget.json"


def summary(files, lim):
    """一句过闸结论：逻辑文件与数据文件分别计数，让人看见两类各有多少。"""
    n_data = sum(1 for p in files if is_data(p))
    return ("%d 个文件（逻辑 %d 走 %d/%d 行；数据 %d 走 data_lines %d）"
            % (len(files), len(files) - n_data, lim["file_lines"], lim["code_lines"],
               n_data, int(lim.get("data_lines", DATA_LINES))))


def print_stats(rows):
    """`--stats` 的前 20 张表；rows = [(总行, 空行, 注释行, 代码行, 最长空段, 路径)]。"""
    print(f"{'文件':<40}{'物理行':>7}{'空行':>6}{'空行%':>6}{'代码行':>7}{'最长空段':>8}")
    print("-" * 76)
    for total, blank, _c, code, worst, p in sorted(rows, reverse=True)[:20]:
        print(f"{p:<40}{total:>7}{blank:>6}{blank * 100 // max(total, 1):>5}%{code:>7}{worst:>8}")
    return 0