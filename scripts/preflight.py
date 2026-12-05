#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/preflight.py —— 提交前一条命令跑完所有检查，只打一行结论

## 为什么要有它

提交前要跑四件事：affected tests、全量或子集 pytest、quality_gate、bump_version --check。
原来这是**四轮对话**：模型发一条、等结果、读输出、再发下一条。每一轮都要把工具输出
读进上下文，即使 99% 是无关绿灯。四轮加起来，光"确认没事"就烧掉可观额度。

把它压成一条命令：内部按顺序跑，任一环节失败就停下并给出**可复制的修复命令**，
全过只打一行。模型一次调用就知道"能不能提交"，不必逐条试探。

## 用法

    python scripts/preflight.py                    # 全量 pytest（改动大 / 不确定影响面时）
    python scripts/preflight.py --quick            # 只跑改动相关的测试（affected_tests 选）
    python scripts/preflight.py --quick --base HEAD~1   # 用 git diff 定改动面
    python scripts/preflight.py --no-tests         # 只查纪律与版号（改文档时用）

## 口径

* 顺序刻意是"便宜的在前"：版号检查 <0.1 秒、quality_gate 3.5 秒、pytest 一百多秒。
  版号不同步这种低级问题不该让人等两分钟测试跑完才发现。
* 失败时打印的 `next:` 行是**可直接复制执行的命令**，不是"请检查 X"这种废话。
* `--quick` 在改动面牵动三分之一以上测试文件时自动升级为全量（`affected_tests` 的
  `[热]` 判据），避免"挑了 700 个测试还自以为省了"的假象。
* 退出码：0 全过 / 1 有失败。CI 与 .githooks 都可直接用。
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

# 控制台是 GBK 时，`✓`/`✗` 会抛 UnicodeEncodeError——先兜住，别让"全过"变成红。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def _run(cmd, label):
    """跑一条命令，返回 (ok, 输出行列表)。输出只留最后 25 行——再多也没人读。"""
    print("… %s" % label)
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
    if p.returncode != 0 and (p.stderr or "").strip():
        lines += (p.stderr or "").strip().splitlines()
    return p.returncode == 0, lines[-25:]


def _quick_selection(base):
    """用 affected_tests 选测试文件；返回 (文件列表, 是否因热文件升级为全量)。"""
    script = os.path.join(ROOT, "scripts", "affected_tests.py")
    cmd = [PY, script, "--json"]
    if base:
        cmd += ["--rev", base]
    else:
        changed = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                                 capture_output=True, text=True, encoding="utf-8")
        paths = [ln[3:].strip() for ln in changed.stdout.splitlines() if ln.strip()]
        paths = [p for p in paths if os.path.exists(os.path.join(ROOT, p))]
        if not paths:
            return [], False
        cmd += paths
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0 or "{" not in (p.stdout or ""):
        return [], True
    import json
    try:
        data = json.loads(p.stdout[p.stdout.index("{"):])
    except ValueError:
        return [], True
    if data.get("hot"):
        return [], True
    picks = ["tests/" + t for t in data.get("direct", [])]
    for t in data.get("via_app", []):
        cand = "tests/" + t
        if cand not in picks:
            picks.append(cand)
    return picks, not picks


def main(argv=None):
    ap = argparse.ArgumentParser(description="提交前一条命令跑完所有检查")
    ap.add_argument("--quick", action="store_true", help="只跑改动相关的测试")
    ap.add_argument("--base", help="--quick 时用 git diff --name-only BASE 定改动面")
    ap.add_argument("--no-tests", action="store_true", help="跳过 pytest")
    args = ap.parse_args(argv)

    stage = []

    ok, out = _run([PY, os.path.join(ROOT, "scripts", "bump_version.py"), "--check"], "版号三轴")
    stage.append(("版号三轴", ok, out, "python scripts/bump_version.py --check"))
    if not ok:
        return _finish(stage)

    ok, out = _run([PY, os.path.join(ROOT, "scripts", "quality_gate.py")], "工程纪律")
    stage.append(("工程纪律", ok, out, "python scripts/quality_gate.py"))
    if not ok:
        return _finish(stage)

    if not args.no_tests:
        picks, full = _quick_selection(args.base) if args.quick else ([], True)
        if full:
            cmd = [PY, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"]
            label = "测试（全量）"
            fix = "python -m pytest tests -q"
        else:
            cmd = [PY, "-m", "pytest"] + picks + ["-q", "-p", "no:cacheprovider"]
            label = "测试（%d 个文件）" % len(picks)
            fix = " ".join(cmd[:3] + picks)
        ok, out = _run(cmd, label)
        stage.append(("测试", ok, out, fix))
    return _finish(stage)


def _finish(stage):
    bad = [s for s in stage if not s[1]]
    for name, ok, out, fix in stage:
        if ok:
            print("  ✓ %s" % name)
            continue
        print("  ✗ %s" % name)
        for ln in out:
            print("      " + ln)
        print("  next: %s" % fix)
    if bad:
        print("\n未通过 %d 项，看上面的 next 行。" % len(bad))
        return 1
    print("\n全部通过，可以提交。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
