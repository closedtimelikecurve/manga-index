# -*- coding: utf-8 -*-
"""F010 排序守卫的守卫：判据文件、体检脚本、契约测试三者必须都还在且互相接线。

为什么需要这层：3.8.x 把"排序为什么总出错"收成了一组**独立文件**——判据是
`tests/fixtures/sort_vectors.json`、体检是 `scripts/check_sort_integrity.py`、
两端的契约是 `tests/test_sort_vectors*.py`。这些东西一旦被改名/删除，`pytest` 依然
全绿（少跑几条用例而已），而"排序被守住了"这个结论就悄悄失效了。

所以这里只判三件事，都在秒级：

1. 判据文件在，且**被三处消费**（服务端 pytest、网页 node 脚本、APP 源码契约）；
2. 体检脚本在，且**被测试真的跑起来**（`--no-mirror` + 退出码断言），不是只有文件；
3. 体检脚本的 P0 集合包含事件表那两项——事件表是「最近入库」的唯一依据，
   把 G10/G11 从 P0 摘掉等于对"事件缺失"闭嘴。
"""
import json
import os
import re

VECTORS = os.path.join("tests", "fixtures", "sort_vectors.json")
CHECKER = os.path.join("scripts", "check_sort_integrity.py")
CONSUMERS = (
    (os.path.join("tests", "test_sort_vectors.py"), "sort_vectors.json"),
    (os.path.join("tests", "js", "sort_vectors_check.mjs"), "sort_vectors.json"),
    (os.path.join("tests", "test_sort_vectors.py"), "SortName.kt"),
)
GATE_TEST = os.path.join("tests", "test_sort_integrity_gate.py")
P0_REQUIRED = ("G10", "G11", "W1")


def _read(root, rel):
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def check(root):
    """返回问题描述列表（空 = 通过）。"""
    return _vectors_problems(root) + _consumer_problems(root) + _checker_problems(root)


def _vectors_problems(root):
    """判据文件本身：在、能解析、四段都不空。"""
    raw = _read(root, VECTORS)
    if raw is None:
        return ["F010 判据文件不见了：%s" % VECTORS]
    try:
        data = json.loads(raw)
    except ValueError as e:
        return ["F010 判据文件不是合法 JSON：%s（%s）" % (VECTORS, e)]
    if not isinstance(data, dict):
        return ["F010 判据文件顶层不是对象：%s" % VECTORS]
    return ["F010 判据文件缺 %s（向量被清空等于没有判据）" % key
            for key in ("names", "groups", "works", "rules") if not data.get(key)]


def _consumer_problems(root):
    """三处消费方：缺文件或找不到判据名都算断链。"""
    out = []
    for rel, token in CONSUMERS:
        src = _read(root, rel)
        if src is None:
            out.append("F010 消费方不见了：%s" % rel)
        elif token not in src:
            out.append("F010 %s 里找不到 %s（判据没被这处消费）" % (rel, token))
    return out


def _checker_problems(root):
    """体检脚本：P0 不许缩水、要能跑临时库、且必须被测试真的调用。"""
    src = _read(root, CHECKER)
    if src is None:
        return ["F010 体检脚本不见了：%s" % CHECKER]
    out = []
    body = src[src.find("P0 = {"):]
    body = body[:body.find("}")] if "}" in body else body
    for code in P0_REQUIRED:
        if '"%s"' % code not in body:
            out.append("F010 体检脚本的 P0 少了 %s（这条缺陷将不再判失败）" % code)
    if "no-mirror" not in src and "no_mirror" not in src:
        out.append("F010 体检脚本没有 --no-mirror（CI 跑不了临时库）")
    gate = _read(root, GATE_TEST)
    if gate is None:
        out.append("F010 体检脚本没被测试引用：缺 %s" % GATE_TEST)
    elif not re.search(r"check_sort_integrity\.py", gate):
        out.append("F010 %s 没有真的调用体检脚本" % GATE_TEST)
    return out