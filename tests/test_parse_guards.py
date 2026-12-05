# -*- coding: utf-8 -*-
"""文件名解析器（`djc_parse.py`）的判据。

来由：基线只有 **34%（21/61）**。`test_parsing.py` 覆盖的是"整条文件名 → 结果"的
端到端形状，中间那些**裁决规则**（前置括号算不算社团、括号里逗号要不要拆、
替换作者时哪些段算命中）几乎没有直接判据。它们错了不是崩，是**慢慢把库建歪**：
社团多出一个空格变体、合作社团被拆碎、改名把标题也换了。

存活点全在纯函数里，所以这一批直接按函数测。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import djc_parse as dp  # noqa: E402


# ---------------- 前置括号 (社团) [画师] ----------------

def test_lead_paren_takes_circle():
    assert dp._lead_paren_circle("(社团甲) [画师乙] 标题", "画师乙") == "社团甲"


@pytest.mark.parametrize("name,primary", [("", "画师乙"), ("(社团甲) [画师乙]", "")])
def test_lead_paren_needs_both_sides(name, primary):
    """name 或主括号为空时不能猜（空主括号下任何 (…) 都会被当成社团）。"""
    assert dp._lead_paren_circle(name, primary) is None


def test_lead_paren_requires_matching_primary():
    """前置括号**后面必须紧跟**主括号，且内容一致；否则是尾部标记不是社团。"""
    assert dp._lead_paren_circle("(社团甲) [画师乙] 标题", "另一个画师") is None
    assert dp._lead_paren_circle("标题 (社团甲) [画师乙]", "画师乙") is None


@pytest.mark.parametrize("lead", ["DL版", "同人誌", "sample", "raw"])
def test_lead_paren_skips_version_marks(lead):
    """版本/媒介标记常写在开头，不能当社团（否则整库多出一堆"DL版"社团）。"""
    assert dp._lead_paren_circle("(%s) [画师乙] 标题" % lead, "画师乙") is None


def test_lead_paren_skips_group_and_event():
    """汉化组与展会放在开头很常见，同样不是社团。"""
    assert dp._lead_paren_circle("(某汉化组) [画师乙] 标题", "画师乙") is None
    assert dp._lead_paren_circle("(C97) [画师乙] 标题", "画师乙") is None


# ---------------- [社团 (画师)] 拆分 ----------------

def test_split_circle_personal_basic():
    assert dp.split_circle_personal("社团甲 (画师乙)") == ("社团甲", "画师乙")


def test_split_circle_personal_skips_group():
    """括号里是汉化组时继续找下一个 ()（`t and not is_group_term(t)` 写反就把它当画师）。"""
    assert dp.split_circle_personal("社团甲 (某汉化组)") == (None, "社团甲 (某汉化组)")


def test_split_circle_personal_without_paren():
    assert dp.split_circle_personal("只有社团") == (None, "只有社团")


def test_circle_name_may_start_with_paren():
    """团名本身带括号：`[(A)C (芳よしゆき)]` 的 `(A)` 属于团名，不是画师（3.9.34 报障）。

    旧写法取第一个圆括号当画师，结果团名被劈成 `C (芳よしゆき)`、画师变成 `A`，
    规范化后落成 `[C (芳よしゆき) (A)]`，这部作品的社团归属整个错掉。
    """
    assert dp.split_circle_personal("(A)C (芳よしゆき)") == ("(A)C", "芳よしゆき")
    # 单画师场景（括号在最后、后面没内容）不能被这条规则带偏
    assert dp.split_circle_personal("(C97) 某画师") == (None, "(C97) 某画师")


def test_normalize_keeps_paren_circle_intact():
    """规范化不能把 `[(A)C (芳よしゆき)]` 拆成两个括号。"""
    out = dp.normalize_filename(
        "[(A)C (芳よしゆき)] こどもあつかいしないでください! (ブルーアーカイブ) [中国翻訳] [DL版]")
    assert out.startswith("[(A)C (芳よしゆき)]"), out


# ---------------- 作者 / 社团拆分 ----------------

@pytest.mark.parametrize("text,want", [
    ("A & B", ["A", "B"]),
    ("A × B", ["A", "B"]),
    ("A x B", ["A", "B"]),
    ("A、B", ["A", "B"]),
    ("单作者", ["单作者"]),
    ("Rex", ["Rex"]),                    # 拉丁 x 必须两侧带空格，不能拆 Rex
    ("", []),
])
def test_split_authors(text, want):
    assert dp.split_authors(text) == want


def test_split_authors_dedupes():
    """同一作者写两遍（`A & A`）只留一个——否则标签里出现两条重名。"""
    assert dp.split_authors("A & A") == ["A"]


@pytest.mark.parametrize("text,want", [
    ("社团甲,社团乙", ["社团甲", "社团乙"]),
    ("社团甲，社团乙", ["社团甲", "社团乙"]),
    ("社团甲、社团乙", ["社团甲", "社团乙"]),
    ("单个社团", ["单个社团"]),
    ("", []),
])
def test_split_circles(text, want):
    assert dp.split_circles(text) == want


def test_split_circles_drops_empty_segments():
    """连续分隔符会拆出空段：`p and p not in out` 写成 `or` 后空串也进列表，
    上层就会建一个名字为空的社团目录。"""
    assert dp.split_circles("A,,B") == ["A", "B"]


def test_split_circles_protects_parens():
    """括号里的逗号是"社团 (笔名, 笔名)"写法，不是合作社团分隔符——拆开会把名字切碎。"""
    out = dp.split_circles("milkberry，たまかけ屋（如月みゆ，たまかけ）")

    assert out == ["milkberry", "たまかけ屋（如月みゆ，たまかけ）"], out


# ---------------- 主括号裁决 ----------------

def test_primary_bracket_circle():
    kind, c, p, b = dp.primary_bracket_info("[社团甲 (画师乙)] 标题")

    assert (kind, c, p, b) == ("circle", "社团甲", "画师乙", ""), (kind, c, p, b)


def test_primary_bracket_bare():
    kind, c, p, b = dp.primary_bracket_info("[待定词条] 标题")

    assert (kind, c, p, b) == ("bare", "", "", "待定词条"), (kind, c, p, b)


def test_primary_bracket_prefers_paren_candidate():
    """有多个方括号时优先选**带 ()** 的那个（`and` 写成 `or` 会取第一个裸括号）。"""
    kind, c, _p, _b = dp.primary_bracket_info("[其他词条] [社团甲 (画师乙)] 标题")

    assert kind == "circle" and c == "社团甲", (kind, c)


def test_primary_bracket_ignores_half_paren():
    """只有左括号的方括号不是 `[社团 (画师)]`——`and` 写成 `or` 会把它选成主括号。"""
    kind, _c, _p, b = dp.primary_bracket_info("[裸词条] [半括号(] 标题")

    assert kind == "bare" and b == "裸词条", (kind, b)


def test_primary_bracket_none():
    assert dp.primary_bracket_info("没有括号的标题") == ("none", "", "", "")


@pytest.mark.parametrize("fn,want", [
    (dp.circle_of, "社团甲"),
    (dp.bare_of, ""),
    (dp.personal_of, "画师乙"),
])
def test_kind_accessors_for_circle(fn, want):
    assert fn("[社团甲 (画师乙)] 标题") == want


def test_accessors_for_bare():
    """裸词条时 personal 回退成词条本身（前端把待定词条当人名显示）。"""
    assert dp.circle_of("[待定词条] 标题") == ""
    assert dp.bare_of("[待定词条] 标题") == "待定词条"
    assert dp.personal_of("[待定词条] 标题") == "待定词条"


def test_accessors_for_none():
    assert dp.circle_of("标题") == "" and dp.bare_of("标题") == ""
    assert dp.personal_of("标题") == ""


# ---------------- 作者词条替换 ----------------

@pytest.mark.parametrize("text,old,new,want", [
    ("A & B", "A", "C", "C & B"),
    ("A & B", "B", "C", "A & C"),
    ("A & B", "C", "D", "A & B"),
    ("A", "A", "C", "C"),
    ("Rex & B", "Re", "C", "Rex & B"),      # 整段相等，不能误伤前缀相同的名字
])
def test_replace_author_token(text, old, new, want):
    got, changed = dp._replace_author_token(text, old, new)

    assert got == want, (got, want)
    assert changed == (want != text), (got, changed)


def test_replace_author_token_keeps_separator_style():
    got, _ = dp._replace_author_token("A × B", "B", "C")

    assert got == "A × C", got


# ---------------- 文件名里的作者改名 ----------------

def test_rename_personal_in_circle_bracket():
    got = dp.rename_personal_in_name("[社团甲 (A & B)] 标题.zip", "A", "C")

    assert got == "[社团甲 (C & B)] 标题.zip", got


def test_rename_personal_fullwidth_paren():
    got = dp.rename_personal_in_name("[社团甲（A）] 标题.zip", "A", "C")

    assert got == "[社团甲（C）] 标题.zip", got


def test_rename_personal_bare_bracket():
    """裸词条作品：整个方括号就是作者串。"""
    got = dp.rename_personal_in_name("[A] 标题.zip", "A", "C")

    assert got == "[C] 标题.zip", got


@pytest.mark.parametrize("args", [
    ("", "A", "C"), ("[A] 标题", "", "C"), ("[A] 标题", "A", ""), ("[A] 标题", "A", "A"),
])
def test_rename_personal_noop_on_bad_args(args):
    """四个前置条件任一不满足就原样返回（缺 `not` 会把文件改名成空名）。"""
    assert dp.rename_personal_in_name(*args) == args[0]


def test_rename_personal_no_bracket():
    assert dp.rename_personal_in_name("没有括号.zip", "A", "C") == "没有括号.zip"


def test_rename_personal_not_present():
    """old 不在作品里时不能动文件名（否则等于随机改名）。"""
    assert dp.rename_personal_in_name("[社团甲 (B)] 标题.zip", "A", "C") == "[社团甲 (B)] 标题.zip"


def test_rename_personal_keeps_title():
    """标题里的同名字样绝不能被替换（只动主括号内）。"""
    got = dp.rename_personal_in_name("[社团甲 (A)] A 的冒险.zip", "A", "C")

    assert got == "[社团甲 (C)] A 的冒险.zip", got


# ---------------- parse_filename 的字段 ----------------

def test_parse_filename_splits_coop_circles():
    a = dp.parse_filename("[社团甲,社团乙] 标题")

    assert a["circles"] == ["社团甲", "社团乙"], a["circles"]
    # 纯逗号写法没有 () 也认不出社团，走 bare 分支：circle 留空、由 circles 承接拆分结果
    assert a["circle"] == "", a["circle"]


def test_parse_filename_personal_compat_field():
    """`personal` 是历史单值字段：社团作品取第一作者，裸词条作品保留原样。"""
    assert dp.parse_filename("[社团甲 (A & B)] 标题")["personal"] == "A"
    # 注意：裸词条时 personal 字段是空串（与 personal_of() 回退成词条的语义不同，
    # 前者是"历史单值字段"，后者是"前端显示用"）
    assert dp.parse_filename("[待定词条] 标题")["personal"] == ""


def test_parse_filename_tags_skip_primary_circle():
    """前置 (社团) 已经当社团了，不能再记一条 other 标签（否则标签区多一条同名）。"""
    a = dp.parse_filename("(社团甲) [画师乙] 标题")

    assert a["circle"] == "社团甲", a
    assert ("other", "社团甲") not in a["tags"], a["tags"]


def test_parse_filename_tags_split_coop_personals():
    """合作作品的作者串要拆成多个 personal 标签（写成一条就搜不到单个画师）。"""
    a = dp.parse_filename("[社团甲 (A & B)] 标题")

    assert ("personal", "A") in a["tags"] and ("personal", "B") in a["tags"], a["tags"]


def test_take_square_needs_both_parens():
    """`["(" in inner and ")" in inner]` 写 `or`：半个括号也被当 `[社团 (画师)]` 收进候选。"""
    bag = {"cn_lang": [], "jm_other": [], "groups": [], "uncensored": False,
           "circle_candidates": [], "bare_candidates": [], "events": [],
           "originals": [], "other_parens": []}

    dp._take_square("(画师", bag)

    assert bag["circle_candidates"] == [] and bag["bare_candidates"] == ["(画师"], bag


# ---------------- 前置括号在 analyze 路径里的裁决 ----------------

def test_apply_lead_paren_only_for_bare():
    """只有裸词条才走前置括号提升；已经是 circle 的原样返回。"""
    got = dp._apply_lead_paren("(社团甲) [画师乙] 标题", "circle", "已有社团", "画师乙", "",
                               [])
    assert got == ("circle", "已有社团", "画师乙", "", []), got


def test_apply_lead_paren_rejects_jm_marker():
    """开头带"禁漫"的括号是本系统的标记，不是社团。"""
    got = dp._apply_lead_paren("(禁漫) [画师乙] 标题", "bare", "", "", "画师乙", [])

    assert got[0] == "bare" and got[3] == "画师乙", got


def test_apply_lead_paren_promotes_bare():
    got = dp._apply_lead_paren("(社团甲) [画师乙] 标题", "bare", "", "", "画师乙", ["社团甲"])

    assert got == ("circle", "社团甲", "画师乙", "", []), got


# ---------------- 规范名拼装 ----------------

def test_primary_bracket_text_shapes():
    assert dp._primary_bracket_text("社团甲", "画师乙", "") == "[社团甲 (画师乙)]"
    assert dp._primary_bracket_text("社团甲", "", "") == "[社团甲]"
    assert dp._primary_bracket_text("", "画师乙", "") == "[画师乙]"
    assert dp._primary_bracket_text("", "", "待定词条") == "[待定词条]"
    assert dp._primary_bracket_text("", "", "") == ""


def test_primary_bracket_text_does_not_repeat_personal():
    """社团名里已经带 (画师) 时不能再追加一次（否则生成 `[社团 (A) (A)]`）。"""
    assert dp._primary_bracket_text("社团甲 (A)", "A", "") == "[社团甲 (A)]"


def test_normalize_filename_round_trip():
    """规范名基本形状：展会 → 主括号 → 标题 → 汉化组 → 原作。"""
    out = dp.normalize_filename("[社团甲 (画师乙)] 标题 (C97)", ".zip")

    assert out == "(C97) [社团甲 (画师乙)] 标题.zip", out


def test_normalize_filename_accepts_overrides():
    """待定词条补全社团：circle/personal 覆盖主括号。"""
    out = dp.normalize_filename("[待定词条] 标题", "", circle="社团甲", personal="画师乙")

    assert out == "[社团甲 (画师乙)] 标题", out


def test_normalize_filename_rejects_empty():
    assert dp.normalize_filename("") == ""


# ---------------- 两个"短路链"的边界 ----------------

def test_lead_paren_rejects_blank_primary_even_when_shape_matches():
    """`if not name or not primary_bracket` 写成 `and`：只有两侧**同时**空才早退。

    而 `(社团甲) []` 这种形状能匹配上正则、`m.group(2).strip()` 归一后正好等于空串，
    于是与"空画师"判成相等 —— 凭空认出一个前置括号社团。
    """
    assert dp._lead_paren_circle("(社团甲) []", "") is None


@pytest.mark.parametrize("old,new", [("", "作者丙"), ("作者乙", ""), ("", "")])
def test_rename_personal_needs_all_parts(old, new):
    """`not fname or not old or not new or old == new` 写成 `and` 后几乎不早退：
    空 old 会进替换逻辑（空模式匹配到每一处），把主括号里的作者区改坏。"""
    name = "[社团甲 (作者乙)] 标题"

    assert dp.rename_personal_in_name(name, old, new) == name


def test_rename_personal_blank_old_does_not_fill_empty_slot():
    """空 old 早退的真正后果：括号里本来就空着的位置会被**塞进 new**。

    `_replace_author_token` 判的是"这段 strip 后等于 old"，空 old 正好命中空段，
    于是 `[社团甲 ()]` 变成 `[社团甲 (作者丙)]` —— 一次误传就把作者凭空写进文件名。
    """
    name = "[社团甲 ()] 标题"

    assert dp.rename_personal_in_name(name, "", "作者丙") == name
