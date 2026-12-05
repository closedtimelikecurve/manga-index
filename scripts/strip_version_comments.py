#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/strip_version_comments.py —— 删掉注释/docstring 里的版本号，只留"为什么"。

## 为什么要有这个脚本

代码里曾有 1100+ 处 `3.6.xxx` / `3.7.xx`。其中**少数**是有价值的
（"用户定调'测试进程别弹'"），但大多数只是"这条注释是哪一版写的"——
而 `git blame` 已经能回答"何时改的"。注释只该回答"为什么还这样"。
版本号留在里面会让注释越写越长，且每次改都要记得升它，纯负担。

## 只改注释与 docstring

字符串字面量里的版本号一律不碰：`PANEL_VERSION = "<ver>"`、
URL 里的 `?v=<ver>` 都是**代码**，不是注释。实现上用 tokenize 取 `COMMENT`、
用 ast 取 docstring 行号，两者之外的文本原样保留。

## 用法

    python scripts/strip_version_comments.py                 # 只报告（分类统计）
    python scripts/strip_version_comments.py --list A        # 列出某类待改行
    python scripts/strip_version_comments.py --apply app.py  # 真的改（指定文件）

## 删法（按具体到笼统的顺序）

示例里的 `<ver>` 指 `3.6.NNN` 这类版本号字面量——本文档故意不写出真实数字，
否则本脚本跑一遍会把自己的说明也删掉（踩过一次）。

    <ver>，用户定调        → 用户定调            （版本号 + 全角逗号）
    <ver>：别名链必须…     → 别名链必须…          （版本号 + 全角冒号）
    （<ver>）              → 删掉整个空括号
    （<ver> Stage A）      → （Stage A）           （只删版本号）
    <ver> 起收件箱已迁…     → 收件箱已迁…          （连"起"一起删，句子仍通）
    <ver>~<ver> 的"…"已撤销 → "…"已撤销
    其余裸版本号            → 删

**不删的**：`由/在/从/自/经 + 版本号` 这类状语。例句「已由 `<ver>` 修掉」删完会变成
「已由 修掉」，读不通。这类由脚本报告为"仍留版本号（需人工）"，改法是把版本号换成
事件名（如「已由 Stage A 修掉」）。

改完会顺手清掉"只剩空括号 / 双空格 / 行尾孤零零的标点"这些残渣。
"""
import ast
import re
import sys
import tokenize

VERSION = r"3\.[67]\.\d+"

# 具体 → 笼统；每条只做一次替换，顺序不能乱（例如先处理"版本+逗号"再处理裸版本号）
_RULES = [
    (re.compile(VERSION + r"\s*[，,]"), ""),                 # →
    (re.compile(VERSION + r"\s*[：:]"), ""),                 # →
    (re.compile(r"[（(]\s*" + VERSION + r"\s*[）)]"), ""),   # 整块删
    (re.compile(VERSION + r"\s*[~～-]\s*" + VERSION + r"\s*的?"), ""),  # 区间
    (re.compile(VERSION + r"\s*(起|之后|以后|之前|后)(的)?"), ""),  # 时间词连同"的"一并删
    (re.compile(r"[（(]\s*" + VERSION + r"\s*"), "（"),       # （Stage A）
    (re.compile(VERSION + r"\s*的?"), ""),                   # 兜底
]

# 清理残渣。**只碰括号内的标点与行尾**——绝不能压缩空格或删空括号：
# 上一版用 `[ \t]{2,}`→` ` 压平了缩进、用空括号规则把 `h()` 吃成了 `h`，
# 直接把 `routes/admin.py` 改出 IndentationError。
_TIDY = [
    (re.compile(r"[（(]\s*[；;，,、]\s*"), "（"),      # （；→（
    (re.compile(r"[ \t]+$"), ""),                     # 行尾空白
]


# 版本号在"由/在/从/自/经"后面时是**状语**，删掉会把句子改坏：
#   「已由 <ver> 修掉」→「已由 修掉」✗
# 这类一律不碰，留给人工（脚本会报告跳过数）。
_PROTECT = re.compile(r"(?<=[由在从自经])\s*" + VERSION)


def _strip_once(s):
    for pat, rep in _RULES:
        new = pat.sub(rep, s)
        if new != s:
            return new
    return s


def strip_text(s):
    """反复套用规则直到不再变化（一行里可能有两三个版本号）。

    先把"由/在/从/自 + 版本号"这类状语句用占位符护住，处理完再放回去，
    避免把句子改成"已由 修掉"这种读不通的样子。
    """
    holders = []

    def _hold(m):
        holders.append(m.group(0))
        return "\x00H%d\x00" % (len(holders) - 1)

    protected = _PROTECT.sub(_hold, s)
    for _ in range(6):
        new = _strip_once(protected)
        if new == protected:
            break
        protected = new
    for pat, rep in _TIDY:
        protected = pat.sub(rep, protected)
    for i, h in enumerate(holders):
        protected = protected.replace("\x00H%d\x00" % i, h)
    return protected


def _comment_positions(src):
    """返回 {行号: (列起点, 全文)}，只含真正的 COMMENT token。"""
    out = {}
    try:
        for tok in tokenize.generate_tokens(iter(src.splitlines(True)).__next__):
            if tok.type == tokenize.COMMENT:
                out[tok.start[0]] = (tok.start[1], tok.string)
    except (tokenize.TokenError, IndentationError):
        pass
    return out


def _docstring_rows(src):
    """docstring 覆盖的行号集合（与 quality_gate._doc_rows 同口径）。"""
    rows = set()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return rows
    for n in ast.walk(tree):
        if not isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(n, "body", None) or []
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            rows.update(range(body[0].lineno, body[0].end_lineno + 1))
    return rows


def classify(line):
    """把一行按"版本号承担什么语义"分类，供报告与分批使用。"""
    if re.search(r"[（(]\s*" + VERSION, line):
        return "A"      # 括号形式：（Stage A）
    if re.search(VERSION + r"\s*[：:]", line):
        return "B"      # 冒号形式：…
    if re.search(VERSION + r"\s*(起|前|之后|以后|时)", line):
        return "C"      # 时间语义：…
    return "D"          # 其它（含区间、逗号式）


def scan(path):
    """返回 [(行号, 类别, 原文)]，只含**含版本号的注释/docstring 行**。"""
    src = open(path, encoding="utf-8", errors="replace").read()
    comments = _comment_positions(src)
    docs = _docstring_rows(src)
    hits = []
    for i, line in enumerate(src.splitlines(), 1):
        if not re.search(VERSION, line):
            continue
        # 只认"这行的版本号落在注释或 docstring 里"
        if i in comments or i in docs:
            hits.append((i, classify(line), line))
    return hits


def rewrite(path, apply=False):
    """按行处理：注释行整行处理，docstring 行只处理行内文本。

    返回 (改动行数, 仍残留版本号的行数)——后者是"版本号当状语、留给人工"的那些。
    """
    src = open(path, encoding="utf-8", errors="replace").read()
    comments = _comment_positions(src)
    docs = _docstring_rows(src)
    lines = src.splitlines(True)
    changed = left = 0
    for i, line in enumerate(lines, 1):
        if i not in comments and i not in docs:
            continue
        if not re.search(VERSION, line):
            continue
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        new = strip_text(body)
        if new != body:
            lines[i - 1] = new + ending
            changed += 1
        if re.search(VERSION, lines[i - 1]):
            left += 1
    if apply and changed:
        open(path, "w", encoding="utf-8", newline="").write("".join(lines))
    return changed, left


def _do_list(want):
    total = 0
    for p in _paths():
        for lineno, cls, line in scan(p):
            if want and cls != want:
                continue
            print(f"{p}:{lineno}  [{cls}] {line.strip()[:100]}")
            total += 1
    print(f"\n共 {total} 行")
    return 0


def _do_apply(targets):
    n = left = 0
    for p in targets:
        c, l = rewrite(p, apply=True)
        n += c
        left += l
    print(f"已改 {n} 行（{len(targets)} 个文件）；{left} 行仍留版本号（状语形式，需人工）")
    return 0


def main(argv):
    if len(argv) > 1 and argv[1] == "--list":
        return _do_list(argv[2] if len(argv) > 2 else None)
    if len(argv) > 1 and argv[1] == "--apply":
        return _do_apply(argv[2:] or _paths())

    cats = {"A": 0, "B": 0, "C": 0, "D": 0}
    files = 0
    for p in _paths():
        hits = scan(p)
        if hits:
            files += 1
        for _l, c, _t in hits:
            cats[c] += 1
    print("含版本号注释的文件：%d" % files)
    for k, v in cats.items():
        print("  %s 类：%d" % (k, v))
    print("合计 %d 行。先 --list 看，再 --apply <文件> 分批改；改完跑全量测试。" % sum(cats.values()))
    return 0


def _paths():
    """扫描范围与 quality_gate 一致（.py，跳过缓存/构建/运行时目录）。"""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    skip = {"__pycache__", ".venv", "venv", "node_modules", ".git", "android", "build-tools",
            "_cache", "_inbox", "backups", "_logs", "_state", "__pycache__"}
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for n in names:
            if n.endswith(".py"):
                out.append(os.path.relpath(os.path.join(base, n), root).replace("\\", "/"))
    return sorted(out)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
