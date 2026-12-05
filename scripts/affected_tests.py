#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/affected_tests.py —— 改了这个文件，该跑哪些测试？（一条命令给答案）

## 为什么要有它

`pytest tests/ -q` 全量 2,527 项、两分钟以上。模型每改一行就跑全量，成本不只是那两分钟：
它还要把**几十 KB 的测试输出**读进上下文，而这输出里 99% 是"与我这次改动无关的绿灯"。
真实浪费是"改一行 → 等两分钟 → 读 40 KB 无关输出"乘以每轮迭代次数。

按文件名**猜**（`services/watermark.py` → `test_watermark.py`）会漏：本仓 115 个测试
`import app`，改动经 `app.py` 的重新导出到达测试，靠名字永远猜不准。

所以分两层：

1. **运行时表（首选）**——docs/test-map.json，由 scripts/test_map.py 实测生成，
   记录"每个测试函数体执行到了哪些仓内源文件"。这是最准的信号，查表即得。
2. **静态反推（无表时兜底）**——对 `tests/test_*.py` 用 `ast` 取 import 图，
   再拿改动文件的可 import 名去匹配；再补一条"测试源码里出现该文件相对路径字符串"，
   这是前端 js 改动唯一可靠的静态信号。

## 用法

    python scripts/affected_tests.py services/watermark.py
    python scripts/affected_tests.py routes/extlib.py services/refsettle.py
    python scripts/affected_tests.py --rev HEAD~1          # 取 git 改动清单再分析
    python scripts/affected_tests.py static/js/core.js --run
    python scripts/affected_tests.py services/x.py --json # 结构化输出，agent 直接消费

## 口径（刻意保守）

* 有运行时表时，只报"真的执行到了该文件"的测试；表里查不到的改动退回静态档。
* 静态档里"只 import app"的测试归 **via_app 档**：`app.py` 重新导出全部符号，
  静态看不出运行时用没用，所以保守计入，可 `--direct-only` 收窄。
* 宁可多报不可漏报：漏一个测试的代价是提交后红，多报一个只是多跑几秒。
* 不联网、不装包、不写文件（`--run` 除外，它只是转发给 pytest）。
"""
import argparse
import ast
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
DEFAULT_MAP = os.path.join(ROOT, "docs", "test-map.json")

# 仓内可被 import 的顶层包/模块
PKG_DIRS = ("routes", "services", "panel", "crawlers")
TOP_MODULES = ("app", "meta_store", "djc_parse", "common", "config_store")


def _imports(path):
    """该文件 import 的模块全名集合（含 `from x import y` 的 x.y）。"""
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        return set()
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.add(a.name)
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
            for a in n.names:
                if a.name != "*":
                    out.add(n.module + "." + a.name)
    return out


def module_name(rel):
    """仓内相对路径 → 可 import 的名字（services/watermark.py → services.watermark）。"""
    rel = rel.replace("\\", "/")
    if rel.endswith(".py"):
        rel = rel[:-3]
    if rel.endswith("/__init__"):
        rel = rel[: -len("/__init__")]
    return rel.replace("/", ".")


def all_modules():
    """仓内所有可 import 的模块名 → 相对路径。"""
    out = {}
    for d in PKG_DIRS:
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".py") and name != "__init__.py":
                out[d + "." + name[:-3]] = d + "/" + name
    for name in TOP_MODULES:
        if os.path.exists(os.path.join(ROOT, name + ".py")):
            out[name] = name + ".py"
    return out


def test_files():
    return sorted(f for f in os.listdir(TESTS)
                  if f.startswith("test_") and f.endswith(".py"))


def _imports_anything(imports, target):
    """imports 里是否覆盖 target（`services.watermark` 命中 `services.watermark.zone` 也算）。"""
    return any(m == target or m.startswith(target + ".") for m in imports)


def _text_hit(path, needles):
    src = open(path, encoding="utf-8", errors="replace").read()
    return any(n in src for n in needles)


def _reasons(hits, why, t, text):
    """把"某测试为什么被选中"记进 why[t]（集合，去重）。"""
    hits.setdefault(t, set()).add(text)
    why[t] = hits[t]


def load_map(path):
    """读运行时映射表，返回 {源文件相对路径: set(测试文件名)}；缺失返回 None。

    表是**倒排**形态（`{"files": {源文件: [测试文件...]}}`），因为使用场景永远是
    "我改了 X，跑哪些测试"，倒排既省体积又免去每次调用重建索引。
    """
    if not path or not os.path.exists(path):
        return None
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    files = data.get("files")
    if not isinstance(files, dict):
        return None
    return {f: set(v) for f, v in files.items()}


def _by_map(rel_paths, rev):
    """运行时表命中：{测试文件: set(理由)}。"""
    hits = {}
    for rel in rel_paths:
        for tf in rev.get(rel, ()):
            hits.setdefault(tf, set()).add("%s: 运行到" % rel)
    return hits


def _is_hot(rel, rev, total_files):
    """该文件是否"改它基本等于改全仓"（它的测试文件数占全部测试文件三分之一以上）。

    实测（181 个测试文件）：app.py 与 services/netaddr.py 各被 69 / 68 个文件执行到
    （38%），services/watermark.py 被 63 个（35%，仍要跑 744 例 / 45 秒）。
    这类文件挑子集已省不下多少，标出来让 agent 直接跑全量，别误以为省了。
    """
    if not total_files:
        return False
    return len(rev.get(rel, ())) > total_files * 0.33


def _static_hits(rel_paths):
    """静态档：返回 (direct_hits, via_app_hits, same_name_hits)，值均为 {测试: set(理由)}。"""
    tests = test_files()
    cache = {t: _imports(os.path.join(TESTS, t)) for t in tests}
    direct, via_app, same = {}, {}, {}
    for rel in rel_paths:
        target = module_name(rel)
        stem = os.path.basename(rel).rsplit(".", 1)[0]
        needles = (rel, "/" + rel)
        for t in tests:
            imp = cache[t]
            if _imports_anything(imp, target) or _text_hit(os.path.join(TESTS, t), needles):
                _reasons(direct, direct, t, "%s: import/文本命中" % rel)
            elif t == "test_%s.py" % stem:
                _reasons(same, same, t, "%s: 同名" % rel)
            elif "app" in imp:
                _reasons(via_app, via_app, t, "%s: 经 app" % rel)
    return direct, via_app, same


def _merge(into, extra):
    """把 {测试: set(理由)} 合并进 into（原地）。"""
    for t, reasons in extra.items():
        into.setdefault(t, set()).update(reasons)


def _why(*buckets):
    """把若干 {测试: set(理由)} 合并成 {测试: [理由]}（排序后的纯文本）。"""
    out = {}
    for b in buckets:
        _merge(out, b)
    return {k: sorted(v) for k, v in sorted(out.items())}


def classify(rel_paths, rev=None):
    """三档结果 {"direct": [...], "via_app": [...], "same_name": [...], "why": {...}}。

    有运行时表时先用表（精确），表里没有的改动才退回静态反推（保守）。
    """
    rels = [r.replace("\\", "/") for r in rel_paths]
    direct = _by_map(rels, rev) if rev is not None else {}
    left = [r for r in rels if not (rev and r in rev)]
    s_direct, s_via, s_same = _static_hits(left) if left else ({}, {}, {})
    _merge(direct, s_direct)

    via_app = {t: r for t, r in s_via.items() if t not in direct}
    all_tests = set()
    for v in (rev or {}).values():
        all_tests.update(v)
    return {"direct": sorted(direct), "via_app": sorted(via_app),
            "same_name": sorted(s_same),
            "why": _why(direct, via_app, s_same),
            "hot": [r for r in rels if rev and _is_hot(r, rev, len(all_tests))]}


def git_changed(rev):
    """`git diff --name-only rev` 得到改动清单（只留仓内存在的文件）。"""
    out = subprocess.run(["git", "diff", "--name-only", rev], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        print(out.stderr.strip(), file=sys.stderr)
        return []
    return [ln.strip() for ln in out.stdout.splitlines()
            if ln.strip() and os.path.exists(os.path.join(ROOT, ln.strip()))]


def _pytest_cmd(picked):
    return [sys.executable, "-m", "pytest"] + ["tests/" + t for t in picked] + ["-q"]


def _report(paths, res, rev, args):
    direct, via = res["direct"], [] if args.direct_only else res["via_app"]
    src = "运行时表" if rev is not None else "静态反推"
    print("改动 %d 个文件：%s（依据：%s）" % (len(paths), ", ".join(paths), src))
    for rel in res.get("hot", ()):
        print("[热] %s 牵动三分之一以上测试文件——直接跑全量更划算" % rel)
    print("直接相关 %d 个测试文件：" % len(direct))
    for t in direct:
        print("  tests/" + t)
    if via:
        print("经 app 相关 %d 个（静态看不出运行时用没用，保守计入）：" % len(via))
        for t in via[:40]:
            print("  tests/" + t)
        if len(via) > 40:
            print("  … 另 %d 个（--json 拿全量）" % (len(via) - 40))
    print("\n建议命令：\n  " + " ".join(_pytest_cmd(direct + via)))
    return _pytest_cmd(direct + via)


def main(argv=None):
    ap = argparse.ArgumentParser(description="改动 → 相关测试（运行时表优先，静态反推兜底）")
    ap.add_argument("paths", nargs="*", help="改动的仓内相对路径")
    ap.add_argument("--rev", help="用 git diff --name-only REV 取改动清单")
    ap.add_argument("--run", action="store_true", help="直接 pytest 跑选中的文件")
    ap.add_argument("--direct-only", action="store_true", help="只报/只跑直接档")
    ap.add_argument("--json", action="store_true", help="结构化输出，便于 agent 消费")
    ap.add_argument("--map", dest="map_path", default=DEFAULT_MAP,
                    help="运行时映射表路径（默认 docs/test-map.json）")
    ap.add_argument("--no-map", action="store_true", help="忽略运行时表，强制静态反推")
    args = ap.parse_args(argv)

    paths = list(args.paths) + (git_changed(args.rev) if args.rev else [])
    paths = [p for p in dict.fromkeys(paths) if os.path.exists(os.path.join(ROOT, p))]
    if not paths:
        print("没有可分析的路径。给几个仓内相对路径，或 --rev HEAD~1。")
        return 1

    rev = None if args.no_map else load_map(args.map_path)
    res = classify(paths, rev)
    cmd = _report(paths, res, rev, args)
    if args.json:
        print(json.dumps({"changed": paths, "direct": res["direct"],
                          "hot": res["hot"],
                          "via_app": res["via_app"], "same_name": res["same_name"],
                          "why": res["why"], "pytest": cmd[3:]},
                         ensure_ascii=False, indent=2))
    if args.run:
        return subprocess.call(cmd, cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
