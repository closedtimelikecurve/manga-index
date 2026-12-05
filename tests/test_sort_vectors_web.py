# -*- coding: utf-8 -*-
"""排序金标准向量的**网页端**校验（第 5 步契约 · 方案 B）。

`tests/js/sort_vectors_check.mjs` 把 `static/js/core.js` 载进 node 的 vm 沙箱，
用 `tests/fixtures/sort_vectors.json` 的每组向量调**真的** `sortGroups` / `sortWorks`。

本文件只是把它挂进 pytest：node 不在就 skip（而不是假装通过），node 在就跑，
退出码非 0 直接红。为什么值得单起一个不依赖浏览器的执行器：网页那份比较器是纯 JS，
不跑一遍就只能靠"读代码觉得对"——3.7.x 那几次"逆序键文案与顺序反了""名称档恒等排序"
都是这么漏过去的。
"""
import os
import shutil
import subprocess
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(PROG_DIR, "tests", "js", "sort_vectors_check.mjs")

NODE = shutil.which("node") or shutil.which("node.exe")


@pytest.mark.skipif(not NODE, reason="没有 node，网页端向量校验跑不了（不是通过）")
def test_web_sort_matches_golden_vectors():
    assert os.path.exists(SCRIPT), f"缺少校验脚本：{SCRIPT}"
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    proc = subprocess.run(
        [NODE, SCRIPT],
        cwd=PROG_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, "网页端排序与金标准向量分叉：\n" + out
    assert "ok" in out, f"校验脚本没有正常收尾：\n{out}"