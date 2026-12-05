# -*- coding: utf-8 -*-
"""F010 排序守卫的守卫：正例、反例、接线。

反例都是**真删过会假绿**的形状：判据被清空、体检脚本被删、P0 被悄悄摘掉一条、
体检脚本不再被任何测试调用。逐条注入，逐条必须报出来。
"""
import json
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE = os.path.join(ROOT, "scripts", "gate_sort.py")


def _gate():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_gate_sort_under_test", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_real_repository_passes():
    assert _gate().check(ROOT) == []


def test_f010_is_wired_into_the_main_gate():
    """只写模块不接线等于没有守门（与 F008/F009 同一条纪律）。"""
    with open(os.path.join(ROOT, "scripts", "quality_gate.py"), encoding="utf-8") as f:
        src = f.read()
    assert "gate_sort.check(ROOT)" in src


@pytest.fixture()
def sandbox(tmp_path):
    """把判据文件、体检脚本、消费方、F010 测试一起复制一份，供注入式反例使用。"""
    for rel in (os.path.join("tests", "fixtures", "sort_vectors.json"),
                os.path.join("scripts", "check_sort_integrity.py"),
                os.path.join("tests", "test_sort_vectors.py"),
                os.path.join("tests", "js", "sort_vectors_check.mjs"),
                os.path.join("tests", "test_sort_integrity_gate.py")):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), dst)
    return tmp_path


def test_missing_vectors_is_reported(sandbox):
    os.remove(sandbox / "tests" / "fixtures" / "sort_vectors.json")
    v = _gate().check(str(sandbox))
    assert any("判据文件不见了" in x for x in v), v


def test_emptied_vectors_is_reported(sandbox):
    p = sandbox / "tests" / "fixtures" / "sort_vectors.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["names"] = []
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    v = _gate().check(str(sandbox))
    assert any("缺 names" in x for x in v), v


def test_missing_checker_is_reported(sandbox):
    os.remove(sandbox / "scripts" / "check_sort_integrity.py")
    v = _gate().check(str(sandbox))
    assert any("体检脚本不见了" in x for x in v), v


def test_dropping_p0_entries_is_reported(sandbox):
    p = sandbox / "scripts" / "check_sort_integrity.py"
    src = p.read_text(encoding="utf-8")
    p.write_text(src.replace('    "G10": "G10_arrival_missing",     # 3.8.3：事件表是「最近入库」的唯一依据，缺一条就是错序\n', ""),
                 encoding="utf-8")
    v = _gate().check(str(sandbox))
    assert any("P0 少了 G10" in x for x in v), v


def test_unwired_checker_is_reported(sandbox):
    """体检脚本还在，但没有任何测试调用它 → 等价于没挂进 CI。"""
    os.remove(sandbox / "tests" / "test_sort_integrity_gate.py")
    v = _gate().check(str(sandbox))
    assert any("没被测试引用" in x for x in v), v