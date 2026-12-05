# -*- coding: utf-8 -*-
"""数据文件预算（Stage C1，）。

背景：语言包与 Kotlin 字符串表是**数据表**，行数随"语言数 × 条目数"线性长，却被 400 行
有效代码预算逼成"每语言 4 片"（28 个 `<script>`）和 `StringsExtra1..14`。这类
文件走 `data_lines`（1200 物理行），分类与口径只在 `scripts/gate_data.py` 里写一份，
quality_gate 只问它要（两处各写一份必然漂移）。
"""
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import gate_data  # noqa: E402

LIM = {"file_lines": 800, "code_lines": 400, "func_lines": 50, "func_cc": 15,
       "data_lines": 1200}


def _gate():
    spec = importlib.util.spec_from_file_location(
        "_qg_data", os.path.join(ROOT, "scripts", "quality_gate.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_classification_covers_packs_and_string_tables():
    assert gate_data.is_data("static/js/i18n_lang_th.js")
    assert gate_data.is_data("android/app/src/main/java/com/x/StringsExtra3.kt")
    assert not gate_data.is_data("static/js/core.js")
    assert not gate_data.is_data("routes/library.py")


def test_data_file_gets_data_lines_while_code_file_still_gets_400():
    gate = _gate()
    m = {"lines": 1000, "code": 980}
    assert gate._file_violations("static/js/i18n_lang_th.js", m, None, LIM) == []
    codes = [c for c, _ in gate._file_violations("static/js/huge.js", m, None, LIM)]
    assert codes == ["F001 物理行过长", "F005 代码行过长"]


def test_data_file_over_data_lines_tells_you_not_to_cut_by_line_count():
    gate = _gate()
    v = gate._file_violations("static/js/i18n_lang_th.js",
                              {"lines": 1300, "code": 1100}, None, LIM)
    assert [c for c, _ in v] == ["F001 物理行过长"]
    assert "不要按行数切数字片" in v[0][1]


def test_budget_table_declares_the_same_data_lines():
    with open(os.path.join(ROOT, "docs", "quality-budget.json"), encoding="utf-8") as f:
        budget = json.load(f)
    assert budget["limits"]["data_lines"] == gate_data.DATA_LINES