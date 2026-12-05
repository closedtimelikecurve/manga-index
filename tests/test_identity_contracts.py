# -*- coding: utf-8 -*-
"""归属判定的契约用例（由变异测试倒逼出来）。

变异测试把 `services/identity.py` 的 40 个变异体跑了一遍，存活 23 个。
逐个甄别之后，这里补的是**真漏洞**那几条——改错了测试却全绿、而线上会归档到错社团：

* `resolve_bare_term` 的合作词条分支（`len(parts) >= 2`）：改反了，`A & B` 这种
  待定词条就再也定不了归属，只能一直挂着；
* `_resolve_single_owner` 的自引用分支（`len(owners) == 1`）：改反了，画师名与社团名
  相同的作品会从"归社团档"退化成"归个人档"；
* `_known_learn` 的前置校验（`not circle or not personal`）：改成 `and` 之后，
  空词条会被学进词条库，污染全库的归属判断。

**没有补的是等价变异**：`_pick_by_owner_tally` 里 `best[1] > 0 and 唯一最高` 改成 `or`，
在这个函数的调用约束下行为完全一样（它只在候选数 ≥ 2 时被调用，此时"全 0 且唯一"
不可能成立），杀死它需要构造现实中不存在的数据，属于给测试凑数，不做。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.state.known.clear()
    app.state.known.update({"ready": True, "circles": set(), "pc": {}})
    yield root


def _seed(circles=(), pc=None):
    app.state.known["circles"] = set(circles)
    app.state.known["pc"] = {a: set(cs) for a, cs in (pc or {}).items()}
    app.state.known["ready"] = True


def test_coauthor_term_resolves_when_any_member_known(lib_env):
    """合作词条 `A & B`：任一位能定归属就归档，不是整串去查表。

    改坏了的表现：`[社团 (A & B)]` 这类作品永远停在待定词条，归不了区。
    """
    _seed(circles={"社团X", "社团Y"}, pc={"作者甲": {"社团X"}, "作者乙": {"社团Y"}})
    assert app.resolve_bare_term("作者甲 & 作者乙") == ("personal", "社团X")
    # 第一位查不到、第二位查得到，也要能定（顺序不能阻挡）
    name = "查无此人 & 作者乙"
    assert app.resolve_bare_term(name) == ("personal", "社团Y")


def test_coauthor_term_returns_none_when_nobody_known(lib_env):
    """两位都查不到 → None（宁可留待定，也不猜）。"""
    _seed(circles={"社团X"}, pc={"作者甲": {"社团X"}})
    assert app.resolve_bare_term("路人A & 路人B") is None


def test_self_named_artist_files_under_circle_not_personal(lib_env):
    """画师名与社团名相同（自引用）→ 归**社团**档，不是个人档。

    改坏了的表现：文件名里会多出一层不必要的个人目录，同一社团被劈成两档。
    """
    _seed(circles={"别的社"}, pc={"某某": {"某某"}})
    assert app.resolve_bare_term("某某") == ("circle",)


def test_single_owner_uses_that_circle(lib_env):
    """唯一归属 → 直接定到那个社团（不走表决）。"""
    _seed(circles={"社团Z"}, pc={"作者丙": {"社团Z"}})
    assert app.resolve_bare_term("作者丙") == ("personal", "社团Z")


def test_learn_refuses_empty_side(lib_env):
    """缺社团或缺画师都不许学习——否则空词条会污染全库归属判断。"""
    _seed()
    app._known_learn("", "作者甲")
    app._known_learn("社团X", "")
    assert app.state.known["pc"] == {}, "空词条被学进了画师→社团表"
    assert app.state.known["circles"] == set(), "空词条被学进了社团表"


def test_learn_refuses_self_mapping(lib_env):
    """画师名 == 社团名时不做自我映射（的脏数据来源）。"""
    _seed()
    app._known_learn("広乃あずま", "広乃あずま")
    assert app.state.known["pc"] == {}


def test_learn_registers_normal_pair(lib_env):
    """正常的 [社团 (画师)] 要学进去（反向验证上面两条不是"什么都不学"）。"""
    _seed()
    app._known_learn("社团X", "作者甲")
    assert app.state.known["pc"]["作者甲"] == {"社团X"}
    assert "社团X" in app.state.known["circles"]
