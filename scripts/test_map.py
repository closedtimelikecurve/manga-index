#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/test_map.py —— 实测"哪个测试文件执行了哪个源文件"，生成 docs/test-map.json

## 为什么要有它

`scripts/affected_tests.py` 只能做**静态**反推：看测试 import 了谁。可本仓 115 个测试
`import app`，而 app.py 重新导出了 routes/services 的全部符号，静态分析只能得出
"这 108 个测试**可能**相关"——等于没筛。真正的信号是**运行时**：这个测试到底执行到了
services/watermark.py 的哪几行。

静态分析给不出，所以这里实测一次：用 sys.monitoring（Python 3.11+ 内置，零依赖）在
每个测试的**函数体**执行窗口里挂函数入口回调，把"测试 → 执行过的源文件"记下来，
再倒排成"源文件 → 跑过它的测试文件"，落成一张表。此后 affected_tests.py 查表即得，
精确到文件级，不再猜。

## 用法

    python scripts/test_map.py                    # 全量，约 3.5 分钟（比裸跑慢约 5%）
    python scripts/test_map.py -k watermark       # 只测一部分（调试用，别覆盖全量表）
    python scripts/test_map.py --out docs/test-map.json

产物是**倒排**表，刻意做小（111 个源文件 × 平均 6 个测试文件 ≈ 75 KB）：

    {"generated": "2026-11-21T19:00:00", "python": "3.13.7",
     "files": {"services/watermark.py": ["test_watermark.py", "test_wm_deref.py", ...]}}

倒排而非正排，因为使用场景永远是"我改了 X，跑哪些测试"，且体积小 7 倍。

## 口径

* 只记 `_proj_files()` 认定的仓内 `.py`（排除 tests/ scripts/ docs/ 与 `_`/`.` 开头目录），
  第三方库与 stdlib 全部丢弃——它们占了回调量的绝大部分，且对"改哪个文件"没用。
* 只记测试函数体窗口（pytest_runtest_call），不记 setup/teardown/import：否则
  panel/terms.py、services/boot_cache.py 这类"被 app 导入即执行"的文件会出现在每个
  测试里，等于没有区分度。实测平均每例从 5.74 个文件降到 2.11 个。
* 回调里只做 set.add()，文件名在首次见到时缓存进 dict（`_Recorder.name_cache`），
  否则每次调用都要切字符串，耗时翻倍。
* 一个测试若没执行到任何仓内文件（纯常量断言 / 只测 Kotlin 源码文本），不会出现在表里，
  affected_tests 会退回静态档——这是诚实的边界，不是漏洞。
* 不写 CHANGELOG、不进 quality_gate 判定路径：它是**开发期辅助**，产物入库即可。
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"tests", "scripts", "docs", ".git", "__pycache__", "build-tools"}


def _proj_files():
    """仓内所有要跟踪的源文件（绝对路径，normcase 便于跨大小写比对）。"""
    out = set()
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith(("_", "."))]
        for f in files:
            if f.endswith(".py"):
                out.add(os.path.normcase(os.path.join(base, f)))
    return out


class _Recorder(object):
    """把"当前测试"与"执行到的仓内文件"关联起来。"""

    def __init__(self, proj):
        self.proj = proj
        self.name_cache = {}     # co_filename → 仓内相对路径 or None
        self.current = None      # 当前测试的 nodeid
        self.hits = {}           # nodeid → set(相对路径)

    def _rel(self, filename):
        cached = self.name_cache.get(filename, "")
        if cached != "":
            return cached
        val = None
        if os.path.normcase(filename) in self.proj:
            val = os.path.relpath(filename, ROOT).replace("\\", "/")
        self.name_cache[filename] = val
        return val

    def start_test(self, nodeid):
        self.current = nodeid
        self.hits.setdefault(nodeid, set())

    def stop_test(self):
        self.current = None

    def on_start(self, code, offset):
        rel = self._rel(code.co_filename)
        cur = self.current
        if rel is not None and cur is not None:
            self.hits[cur].add(rel)


def _install(rec):
    mon = sys.monitoring
    tool = 2                       # PROFILER_ID 的固定编号，避免与 debugger 抢占
    mon.use_tool_id(tool, "test-map")
    mon.register_callback(tool, mon.events.PY_START, rec.on_start)
    mon.set_events(tool, mon.events.PY_START)
    return mon, tool


def _uninstall(mon, tool):
    mon.set_events(tool, 0)
    mon.register_callback(tool, mon.events.PY_START, None)
    mon.free_tool_id(tool)


def _invert(hits, only):
    """{nodeid: set(源文件)} → {源文件: set(测试文件名)}，可只留子串命中的源文件。"""
    inv = {}
    for nodeid, files in hits.items():
        tf = nodeid.split("::", 1)[0].replace("\\", "/")
        tf = tf[len("tests/"):] if tf.startswith("tests/") else tf
        for f in files:
            if only and only not in f:
                continue
            inv.setdefault(f, set()).add(tf)
    return {f: sorted(v) for f, v in sorted(inv.items())}


def _write(path, inv):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "python": sys.version.split()[0],
            "files": inv}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(body, fh, ensure_ascii=False, indent=0, sort_keys=True)
    return len(inv)


def main(argv=None):
    ap = argparse.ArgumentParser(description="测出每个测试文件执行了哪些仓内源文件")
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "test-map.json"))
    ap.add_argument("--only", default="", help="只记录这些子串命中的源文件（缩小表体积）")
    args, extra = ap.parse_known_args(argv)

    if not hasattr(sys, "monitoring"):
        print("需要 Python 3.11+（sys.monitoring）。当前 %s。" % sys.version.split()[0])
        return 2

    import pytest

    rec = _Recorder(_proj_files())
    mon, tool = _install(rec)

    class _Plugin(object):
        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_call(self, item):
            rec.start_test(item.nodeid)
            try:
                yield
            finally:
                rec.stop_test()

    t0 = time.time()
    code = pytest.main(extra + ["tests", "-q", "-p", "no:cacheprovider"],
                       plugins=[_Plugin()])
    _uninstall(mon, tool)

    inv = _invert(rec.hits, args.only)
    n_files = _write(args.out, inv)
    covered = sum(1 for v in rec.hits.values() if v)
    print("\n写入 %s" % args.out)
    print("测试 %d 个（%d 个执行到仓内文件），源文件 %d 个；耗时 %.0f 秒"
          % (len(rec.hits), covered, n_files, time.time() - t0))
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
