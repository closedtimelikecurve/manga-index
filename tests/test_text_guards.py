# -*- coding: utf-8 -*-
"""`panel/text.py` 的边界判据。

这个文件基线 19/21（90%）——`clean_spaces` / `_norm` / `repair_name` 早被解析器与命名层
反复踩过、覆盖得比较厚。本轮只补它剩下的那条真边界：**不配对的括号不能被剥**。

`strip_wrappers` 的判据是 `startswith(op) and endswith(cl) and len(s) > 2`，
三处 `and` 任何一处写成 `or`，都会让"只开了头"或"只收了尾"的畸形串被当成整段包裹剥掉：

    strip_wrappers("[未闭合")  →  正常："[未闭合"（原样）  变异："未闭合"

这类串来自用户手填的标题/社团名，剥错就等于**悄悄改掉用户输入的括号**。
"""
import os
import sys

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import pytest

from panel import text as pt  # noqa: E402


@pytest.mark.parametrize("s", ["[未闭合", "未闭合]", "(半截", "半截)", "【只有开头", "只有结尾】"])
def test_strip_wrappers_keeps_unbalanced_edges(s):
    """只开了头 / 只收了尾的括号不能当"外层包裹"剥掉。"""
    assert pt.strip_wrappers(s) == s, (s, pt.strip_wrappers(s))


@pytest.mark.parametrize("s,want", [
    ("[社团甲]", "社团甲"),
    ("((C102))", "C102"),
    ("[蜂巢 (Apoidea)]", "蜂巢 (Apoidea)"),
])
def test_strip_wrappers_unwraps_complete_layers(s, want):
    """完整包裹（内部也配对）才剥，且内部括号原样保留。"""
    assert pt.strip_wrappers(s) == want, (s, pt.strip_wrappers(s))


def test_strip_wrappers_keeps_inner_parens():
    """`[社团 (个人)]` 只剥外层方括号——里面的 `(个人)` 是内容，不是包裹。"""
    assert pt.strip_wrappers("[社团 (个人)]") == "社团 (个人)"
