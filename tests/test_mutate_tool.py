# -*- coding: utf-8 -*-
"""变异测试器**自身**的正确性。

来由：`_line_mutation` 原来用"old 在节点范围内的首次文本出现"定位操作符，
于是 `h().normalize_filename(base, ext) or base + ext` 里的 `or` 被换成了 `and`——真正
改到的是**标识符**（`nandmalize_filename`），变异体靠 AttributeError 被"杀死"。这种
假变异让分数虚高：`inbox_import` 17 个点里有 6 个是这么来的。

来由（全面体检）：分数"说的不是它实际做的"还有六种，每一种都实测复现过，
现在各有一条用例钉住，且都在**临时目录里的迷你仓库**中跑，绝不碰真仓库源码：

1. 测试集本身就是红的 → 每个变异体都被记成"杀死"→ 假的 100%；
2. 解释器没装 pytest（本机 PATH 上第一个 `python` 就是这种）→ 同上；
3. pytest 退出码 2/3/4/5（收集期报错/内部错误/用法错误/没收集到用例）被当成"杀死"；
4. 两个进程并发：后者会还原并删掉前者的 `.mutbak`，前者崩在 `FileNotFoundError`；
5. `.pyc` 陈旧：`(mtime 秒, 文件大小)` 相同就复用上一个变异体的字节码，测的是别人；
6. 测试集压根没 import 被测模块 → 全"存活"，报告却说"改错了测试也不会红"。
"""
import ast
import json
import os
import subprocess
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "scripts"))

import mutate  # noqa: E402

MOD = 'def f(a, b):\n    if a and b:\n        return True\n    return a == b\n'
TEST = ('import pkg.mod\n\n\n'
        'def test_f():\n'
        '    assert pkg.mod.f(True, True) is True\n'
        '    assert pkg.mod.f(1, 1) is True\n')


def _mutated_lines(src):
    out = []
    orig = src.splitlines(keepends=True)
    for ln, _col, _desc, new in mutate.collect(src):
        out.append((orig[ln], new))
    return out


@pytest.fixture
def box(tmp_path, monkeypatch):
    """临时迷你仓库：被测模块 + 测试文件各一份，ROOT/锁/端口全部指向它。"""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(mutate, "ROOT", str(tmp_path))
    monkeypatch.setattr(mutate, "LOCK_PATH", str(tmp_path / "mutate.lock"))
    monkeypatch.setattr(mutate, "port_busy", lambda port=8766: False)
    return tmp_path


def _fill(box, mod=MOD, test=TEST):
    (box / "pkg" / "mod.py").write_text(mod, encoding="utf-8")
    (box / "tests" / "test_mod.py").write_text(test, encoding="utf-8")
    return box / "pkg" / "mod.py"


def _run(box, *extra):
    return mutate.main(["--module", "pkg/mod.py", "--tests", "tests/test_mod.py", "--quiet"] + list(extra))


# ---------- 变异定位：不能改到标识符里、不能被中文偏移带跑 ----------

def test_boolop_mutation_never_lands_inside_an_identifier():
    """`normalize_filename(...) or x` 只能改那个 `or`，不能改 `normalize` 里的子串。"""
    src = 'def f(a):\n    return h().normalize_filename(a) or a\n'
    got = _mutated_lines(src)
    assert len(got) == 1, got
    assert "nandmalize" not in got[0][1], "变异落到了标识符里：" + got[0][1]
    assert "normalize_filename(a) and a" in got[0][1], got[0][1]


def test_works_style_identifier_is_untouched():
    """`g.get("works") or []` —— `works` 里也有 `or`，同样不能被改。"""
    src = 'def f(g):\n    for w in g.get("works") or []:\n        return w\n'
    got = _mutated_lines(src)
    assert len(got) == 1, got
    assert "wandks" not in got[0][1], got[0][1]


def test_chinese_before_operator_does_not_hide_the_point():
    """行内含中文（字节偏移 ≠ 字符偏移）时，变异点不能被静默跳过。"""
    src = 'def f(名字):\n    return 名字 == "甲" or 名字 == "乙"\n'
    got = _mutated_lines(src)
    assert len(got) == 3, [g[1].strip() for g in got]        # 两个 == 与一个 or
    joined = "".join(new for _old, new in got)
    assert '名字 != "甲"' in joined and '名字 != "乙"' in joined, joined


def test_not_removal_takes_the_trailing_space_with_it():
    """`not x` → `x`：删掉 `not` 还要吃掉后面那个空格，否则留下双空格/坏缩进。"""
    src = 'def f(a):\n    if not a:\n        return 1\n'
    got = _mutated_lines(src)
    assert any(new.strip() == "if a:" for _old, new in got), [g[1] for g in got]


def test_boolop_chain_mutates_every_operator():
    """`a or b or c` 有 2 个运算符 → 2 个变异体（原来只改第一个，少算一半）。"""
    src = 'def f(a, b, c):\n    return a or b or c\n'
    got = _mutated_lines(src)
    assert len(got) == 2, [g[1] for g in got]
    lines = [g[1] for g in got]
    assert [ln.count("and") for ln in lines] == [1, 1], lines     # 每个变异体只改一个符号
    assert "a and b or c" in lines[0] and "a or b and c" in lines[1], lines


def test_chained_compare_mutates_every_operator():
    """`a < b < c` 原来整条跳过（0 个点），现在两个运算符各出一个。"""
    src = 'def f(a, b, c):\n    return a < b < c\n'
    got = _mutated_lines(src)
    assert len(got) == 2, [g[1] for g in got]
    lines = [g[1] for g in got]
    assert "a >= b < c" in lines[0] and "a < b >= c" in lines[1], lines


def test_points_are_reported_in_source_order():
    """行号必须递增：`--limit N` 才是"前 N 行"，报告才能对着源码读。"""
    src = 'def f(a, b):\n    x = a == b\n    y = a != b\n    z = True\n    return x or y\n'
    lns = [ln for ln, _c, _d, _n in mutate.collect(src)]
    assert lns == sorted(lns), lns


def test_same_line_points_keep_distinct_columns():
    """同一行两个 `True`：是两个变异体，不能去重成一个，报告也要能区分。"""
    src = 'def f(a):\n    return {"x": True, "y": True}\n'
    got = mutate.collect(src)
    assert len(got) == 2, got
    assert got[0][1] != got[1][1], got


def test_every_mutation_keeps_the_file_parseable():
    """任何变异都必须仍是一段合法 Python —— 语法坏掉的变异体"被杀死"说明不了任何事。"""
    for mod in ("services/manage.py", "services/scan.py", "services/inbox_import.py"):
        path = os.path.join(PROG_DIR, mod)
        with open(path, encoding="utf-8", newline="") as f:
            src = f.read()
        lines = src.splitlines(keepends=True)
        for ln, _col, desc, new in mutate.collect(src):
            probe = list(lines)
            probe[ln] = new
            try:
                ast.parse("".join(probe))
            except SyntaxError as e:            # pragma: no cover - 失败时要看到是哪一条
                raise AssertionError("%s 第 %d 行 %s 变异后语法错误：%s"
                                     % (mod, ln + 1, desc, e))


# ---------- 判定口径：环境坏了不许产出分数 ----------

@pytest.mark.slow
def test_red_baseline_refuses_to_score(box):
    """测试集本身红着 → 拒绝开跑（否则每个变异体都会被记成"杀死"→ 假的 100%）。"""
    path = _fill(box, test="def test_x():\n    assert 1 == 2\n")
    before = path.read_text(encoding="utf-8")
    assert _run(box) == 3
    assert path.read_text(encoding="utf-8") == before, "基线没过就不该动源码"
    assert not list((box / "pkg").glob("*.mutbak"))


@pytest.mark.slow
def test_test_file_without_any_test_is_refused(box):
    """`--tests` 指到空文件：pytest 退出码 5，一个变异体都没跑，绝不能报 100%。"""
    path = _fill(box, test='"""空文件。"""\n')
    before = path.read_text(encoding="utf-8")
    assert _run(box) == 3
    assert path.read_text(encoding="utf-8") == before


@pytest.mark.slow
def test_tests_that_never_import_the_module_are_refused(box):
    """测试集不 import 被测模块 → 全部"存活"，分数说的是"没跑"而不是"测试差"。"""
    path = _fill(box, test="def test_whatever():\n    assert True\n")
    before = path.read_text(encoding="utf-8")
    assert _run(box) == 3
    assert path.read_text(encoding="utf-8") == before


def test_missing_pytest_is_refused(box, monkeypatch):
    """解释器里没有 pytest：`python -m pytest` 的失败同样是"非 0"，会被算成杀死。"""
    _fill(box)
    monkeypatch.setattr(mutate, "PY", os.path.join(str(box), "没有这个解释器.exe"))
    assert _run(box) == 3


def test_missing_test_file_is_refused(box):
    """写错测试文件名必须当场拒绝（pytest 找不到文件会以非 0 退出）。"""
    _fill(box)
    rc = mutate.main(["--module", "pkg/mod.py", "--tests", "tests/不存在.py", "--quiet"])
    assert rc == 3


def test_exit_code_semantics_split_kill_from_broken_env(monkeypatch):
    """1 = 测试红了（真杀死）；2 = 收集期报错（算杀死但单列）；3/4/5 = 环境坏了。"""
    class _P:
        def __init__(self, rc):
            self.returncode, self.stdout, self.stderr = rc, b"", b""

    for rc, want in ((1, "killed"), (2, "killed_import")):
        monkeypatch.setattr(mutate.subprocess, "run", lambda *a, **k: _P(rc))
        verdict, _out, got = mutate.run_tests(["tests/test_mod.py"], 5)
        assert (verdict, got) == (want, rc)
    for rc in (3, 4, 5):                        # 5 尤其阴：--tests 给个空文件就能凑 100%
        monkeypatch.setattr(mutate.subprocess, "run", lambda *a, **k: _P(rc))
        with pytest.raises(mutate.InfraError):
            mutate.run_tests(["tests/test_mod.py"], 5)


def test_timeout_is_reported_and_kept_out_of_the_score():
    """超时不是"存活"：单列、不进分母，否则分数会被卡死的用例稀释。"""
    rep = mutate._summarize("pkg/mod.py", [
        {"line": 1, "col": 1, "what": "and → or", "verdict": "killed"},
        {"line": 2, "col": 1, "what": "or → and", "verdict": "survived"},
        {"line": 3, "col": 1, "what": "not", "verdict": "timeout"},
    ])
    assert (rep["killed"], rep["survived"], rep["timeout"]) == (1, 1, 1)
    text = mutate.render(rep)
    assert "超时的变异体" in text
    assert "mutation score 50%" in text, text


# ---------- 源码安全：并发、还原、字节码 ----------

def test_second_run_refuses_while_first_holds_the_lock(box):
    """并发必须拒绝。此前后者会把前者的 `.mutbak` 还原并删掉，前者崩在 FileNotFoundError。"""
    path = _fill(box)
    before = path.read_text(encoding="utf-8")
    lock = mutate._Lock()
    assert lock.acquire() is None
    try:
        assert _run(box) == 2
    finally:
        lock.release()
    assert path.read_text(encoding="utf-8") == before
    assert mutate._Lock().acquire() is None, "释放后应该能重新拿到锁"


@pytest.mark.slow
def test_infra_error_mid_run_restores_the_source(box, monkeypatch):
    """跑到一半环境坏了：必须还原源码、删掉备份，再把 InfraError 抛出去。"""
    path = _fill(box)
    before = path.read_text(encoding="utf-8")

    def boom(*_a, **_k):
        raise mutate.InfraError("模拟：pytest 内部错误")

    monkeypatch.setattr(mutate, "run_tests", boom)
    with pytest.raises(mutate.InfraError):
        mutate.mutate("pkg/mod.py", ["tests/test_mod.py"], quiet=True)
    assert path.read_text(encoding="utf-8") == before
    assert not list((box / "pkg").glob("*.mutbak"))


def test_stale_pyc_would_fake_a_verdict_and_drop_pyc_fixes_it(box):
    """`.pyc` 陈旧会让"变异体 B"跑成"变异体 A"——还原现场并钉住 `_drop_pyc`。

    pyc 的有效性只比对 `(mtime 秒, 源文件大小)`：`==`→`!=` 长度不变，同一秒内改写，
    解释器直接复用上一份字节码（实测：磁盘上是 `a != b`，执行结果还是 `a == b`）。
    """
    mod = box / "pkg" / "mod.py"
    mod.write_bytes(b"def f(a, b):\n    return a == b\n")
    subprocess.run([sys.executable, "-c", "import pkg.mod; print(pkg.mod.f(1, 1))"],
                   cwd=str(box), check=True, capture_output=True)      # 生成 pyc

    st = mod.stat()
    raw = mod.read_bytes()
    mut = raw.replace(b"== b", b"!= b")
    assert len(mut) == len(raw), "本用例要求长度不变"
    mod.write_bytes(mut)
    os.utime(str(mod), ns=(st.st_atime_ns, st.st_mtime_ns))            # 拨回同一秒

    def seen():
        p = subprocess.run([sys.executable, "-c",
                            "import pkg.mod; print(pkg.mod.f(1, 1))"],
                           cwd=str(box), check=True, capture_output=True)
        return p.stdout.strip()

    assert seen() == b"True", "如果这里就是 False，说明本解释器不再信任陈旧 pyc，用例前提变了"
    mutate._drop_pyc(str(mod))
    assert seen() == b"False", "删掉 pyc 后必须按磁盘上的变异体执行"


# ---------- 端到端：分数本身 ----------

@pytest.mark.slow
def test_end_to_end_score_on_a_green_sandbox(box):
    """全绿 + 用例有效 → 每个变异体都该被杀死，且源码/备份恢复干净。"""
    path = _fill(box)
    before = path.read_text(encoding="utf-8")
    assert _run(box) == 0
    assert path.read_text(encoding="utf-8") == before
    assert not list((box / "pkg").glob("*.mutbak"))


def test_import_time_crash_counts_as_a_kill(box):
    """被测模块**在 import 期**被变异改坏（模块级常量/配置加载）时，pytest 给的是退出码
    3/4 且输出 "ImportError while importing test module" —— 这分明是测试发现了错误，
    却被当成"环境坏了"中止整轮（在 common.py 的 `CFG = load_config()` 上踩到）。
    """
    src = """DATA = {}
FLAG = "missing" in DATA and DATA["missing"]


def f(a):
    return a
"""
    test = """import pkg.mod


def test_flag():
    assert pkg.mod.FLAG is False
"""
    _fill(box, src, test)
    out = box / "r.json"

    rc = _run(box, "--json", str(out))

    assert rc == 0, "导入期崩溃被误判成环境错误、整轮中止了"
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["killed"] >= 1 and rep["survived"] == 0, rep
    assert rep["killed_import"] >= 1, rep


def test_entry_guard_is_not_mutable():
    """`if __name__ == "__main__":` 不生成变异点。

    改成 `!=` 后，模块**被 import 时就会真的执行 main()**：cli 的 main() 会 argparse
    解析 pytest 的 argv 后 SystemExit，`crawl_wnacg.main()` 更会直接开爬 —— 测试进程
    当场死掉（pytest 退出码 3），整轮中止，连分数都拿不到。
    实测：crawl_ehentai / crawl_nh_direct / crawl_jm_direct / crawl_wnacg /
    crawl_nh_ids 五个文件各栽一次。
    """
    src = ('def main():\n'
           '    return 1\n'
           '\n'
           '\n'
           'if __name__ == "__main__":\n'
           '    main()\n')

    assert _mutated_lines(src) == []


def test_entry_guard_multiline_is_not_mutable():
    """跨行写法（括号把比较符折到下一行）同样要排除，不能只认单行。"""
    src = ('if (\n'
           '    __name__\n'
           '    == "__main__"\n'
           '):\n'
           '    pass\n')

    assert _mutated_lines(src) == []


def test_other_comparisons_still_mutable():
    """只放过入口守卫，普通 `if a == b` 照旧产出变异点（别顺手把整类比较都关了）。"""
    src = 'def f(a, b):\n    if a == b:\n        return 1\n    return 0\n'

    got = _mutated_lines(src)

    assert len(got) == 1, got
    assert "!=" in got[0][1], got
