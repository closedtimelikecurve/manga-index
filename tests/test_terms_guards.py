# -*- coding: utf-8 -*-
"""`panel/terms.py`（原作词条名单与跳过规则）的判据。

基线 1/8。这个文件只有 90 行，却决定两件事：
- **哪些括号不是社团/画师**（汉化组、無修正、平台标记）——判漏了就把作品归进
  "FANBOX"、"汉化组"这类假分区，一建就是一整片；
- **config.json 里的 originals 能不能并进来**——判错就是"用户在配置里写了原作名，
  但库里永远不生效"。
"""
import json
import logging
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

from panel import terms  # noqa: E402


# ---------------- 平台 / 版本标记 ----------------

@pytest.mark.parametrize("s", ["FANBOX", "fanbox", "DL版", "Digital", "  Pixiv  ", "DLsite"])
def test_platform_terms_detected(s):
    """平台/版本标记不能当社团候选（否则作品被归进一个叫 FANBOX 的分区）。"""
    assert terms.is_platform_term(s) is True, s


@pytest.mark.parametrize("s", ["", None, "   ", "某社团", "社团FANBOX"])
def test_platform_terms_rejects_others(s):
    """`str(s or "")` 写成 `and`：非空词一律变空串，**所有真实社团都会被判成平台标记**。"""
    assert terms.is_platform_term(s) is False, s


# ---------------- 汉化组 / 无修正 / 禁漫 ----------------

@pytest.mark.parametrize("s", ["汉化组", "個人漢化", "中国翻訳", "中国語", "無修正",
                               "禁漫汉化组", "禁漫", "禁漫社"])
def test_skip_term_true_for_noise(s):
    assert terms._skip_term(s) is True, s


@pytest.mark.parametrize("s", ["社团甲", "画师乙", "Fate Grand Order"])
def test_skip_term_false_for_real_terms(s):
    """`is_group_term(b) or ... or ...` 任一侧写反：真实社团被跳过（作品无归属）或者
    噪声词被当社团（分区里全是汉化组）。"""
    assert terms._skip_term(s) is False, s


def test_group_term_keywords():
    assert terms.is_group_term("某某汉化组") is True
    assert terms.is_group_term("某某社") is False


def test_exempt_term_bypasses_group_and_blacklist():
    """真实社团名撞上噪声词时用**豁免名单**放行，不为个案改判定规则。

    用户 2026-11-15 的明确要求：`[Lithiumの個人サークル (Lithium)]` 含「個人」被当汉化组，
    不要为此给 `個人` 加"须与翻译字样共现"之类的特例——加一条豁免就行。
    规则是代码、个案是数据，两者不能混。

    注意：豁免钩子是**进程级全局**，`import app` 会把它接到真实 config 上。现场 config
    已经存了这条豁免（用户实测加过），所以断言"默认仍判汉化组"前必须先清掉钩子，
    否则测试结果随用户配置漂移。
    """
    saved = terms._exempt_hook
    terms.set_exempt_hook(None)
    try:
        assert terms.is_group_term("Lithiumの個人サークル (Lithium)") is True   # 无豁免时仍判汉化组
        assert terms._skip_term("Lithiumの個人サークル (Lithium)") is True
        terms.set_exempt_hook(lambda s: "個人サークル" in s)
        assert terms.is_group_term("Lithiumの個人サークル (Lithium)") is False
        assert terms._skip_term("Lithiumの個人サークル (Lithium)") is False
        assert terms._skip_term("某某汉化组") is True       # 豁免只作用于命中的那一条
    finally:
        terms.set_exempt_hook(saved)


def test_group_keywords_are_editable_data():
    """汉化组关键词是**数据**不是规则：注入即生效，传空列表 = 一条都不判。"""
    saved = terms.group_keywords()
    try:
        terms.set_group_keywords(["汉化"])
        assert terms.is_group_term("個人サークル") is False
        terms.set_group_keywords([])
        assert terms.is_group_term("某某汉化组") is False, "清空关键词表后不该再判汉化组"
        terms.set_group_keywords(["個人"])
        assert terms.is_group_term("個人サークル") is True
    finally:
        terms.set_group_keywords(saved)


# ---------------- 名单加载 ----------------

def test_load_originals_builtin_only():
    names, mapping = terms.load_originals(None)

    assert "東方Project" in names, names[:5]
    assert mapping[terms._norm("東方Project")] == "東方Project"
    assert len(names) == len(mapping), "名单与映射必须一一对应（去重靠 setdefault）"


def test_load_originals_merges_config(tmp_path):
    """config 里的 originals 必须并进来；`data.get("originals") or []` 写成 `and`
    会让配置项整批失效（用户在配置里写了也没用）。"""
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"originals": ["我的新分区", "  ", "原神"]}, ensure_ascii=False),
                   encoding="utf-8")

    names, mapping = terms.load_originals(str(cfg))

    assert "我的新分区" in names, names[-3:]
    assert "" not in names, "空白项被并进去了"
    assert mapping[terms._norm("原神")] == "原神"


def test_load_originals_dedupes_by_norm(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"originals": ["東方Project"]}, ensure_ascii=False), encoding="utf-8")

    names, _mapping = terms.load_originals(str(cfg))

    assert names.count("東方Project") == 1, names


def test_load_originals_broken_config_logs_traceback(tmp_path, caplog):
    """config 写坏时要继续用内置名单，并且**带异常栈**记一条（`exc_info=False` 后只剩一句话，
    查不出为什么）。"""
    cfg = tmp_path / "config.json"
    cfg.write_text("{坏掉的 json", encoding="utf-8")

    with caplog.at_level(logging.DEBUG, logger="panel.terms"):
        names, _mapping = terms.load_originals(str(cfg))

    assert "東方Project" in names, "坏配置时丢了内置名单"
    records = [r for r in caplog.records if r.name == "panel.terms"]
    assert records, "坏配置一点日志都没留"
    assert records[0].exc_info, "日志没带异常栈"


def test_load_originals_missing_config(tmp_path):
    """config.json 还不存在（首启动）也不能抛。"""
    names, _mapping = terms.load_originals(str(tmp_path / "没有.json"))

    assert "東方Project" in names


def test_load_originals_ignores_non_list(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"originals": "不是数组"}, ensure_ascii=False), encoding="utf-8")

    names, _mapping = terms.load_originals(str(cfg))

    assert "東方Project" in names
