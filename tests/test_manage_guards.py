# -*- coding: utf-8 -*-
"""路径与词条守卫：变异测试挖出来的三处"改错了测试也不红"。

来由：`manage.py` 变异测试 99 个变异体中，`_path_same_or_under`(2/2)、`_needs_rescue`(3/3)、
`_work_group_name`(3/3) 的变异点**全部存活**——说明这三个函数没有任何测试在盯。
它们分别守着"能不能删这个目录""要不要抢救词条""元数据 key 迁到哪"，错一个都是静默错位，
所以补这一组。

顺带修掉一处真 bug：`_work_group_name` 用 `abspath(a) == abspath(b)` 比路径，正是
`_same_path` 的 docstring 明确禁止的写法（Windows 大小写不同 = 同一目录）。
"""
import os
import zipfile

import pytest

import app
from services import manage

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    yield root


def _zip(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("01.jpg", JPG)


# ---------------- _path_same_or_under：删目录前的最后一道闸 ----------------

def test_same_or_under_accepts_self_and_children(tmp_path):
    d = tmp_path / "社"
    sub = d / "子"
    sub.mkdir(parents=True)
    assert manage._path_same_or_under(str(d), str(d)) is True
    assert manage._path_same_or_under(str(sub), str(d)) is True


def test_same_or_under_rejects_prefix_lookalike(tmp_path):
    """`...\\社` 与 `...\\社团` 前缀相同、但不是父子关系 —— 必须判 False。

    把 `p.startswith(d + os.sep)` 里的 `os.sep` 去掉（或把 or 改成 and）就会把它们判成
    父子，而调用方 `_purge_circle_dir` 会**整棵删除**——正是"删错目录"的形状。
    """
    a = tmp_path / "社"
    b = tmp_path / "社团"
    a.mkdir()
    b.mkdir()
    assert manage._path_same_or_under(str(b), str(a)) is False
    assert manage._path_same_or_under(str(a), str(b)) is False


def test_same_or_under_is_case_insensitive_on_windows(tmp_path):
    """Windows 上大小写不同是同一个路径（改名前 `Someartist`/`SomeArtist` 的教训）。"""
    d = tmp_path / "Circle"
    d.mkdir()
    upper = os.path.join(str(tmp_path), "CIRCLE")
    assert manage._path_same_or_under(upper, str(d)) is True


def test_path_in_root_excludes_root_itself(tmp_path, monkeypatch):
    """根目录**自己**不算"在根内"（否则整库删除也能过这道闸）。"""
    monkeypatch.setitem(app.CFG, "root", str(tmp_path))
    sub = tmp_path / "社团"
    sub.mkdir()
    assert manage._path_in_root(str(sub)) is True
    assert manage._path_in_root(str(tmp_path)) is False
    assert manage._path_in_root(str(tmp_path.parent)) is False


# ---------------- _needs_rescue：要不要抢救词条 ----------------

def test_needs_rescue_only_when_term_unusable(monkeypatch):
    parsed = {"bare": "测试用画师甲", "personal": "测试用画师甲"}
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])

    assert manage._needs_rescue("社团甲", parsed) is False, "term 有值就不该救援"
    assert manage._needs_rescue("", parsed) is False, "term 空但 bare 正常 → 不救援"
    assert manage._needs_rescue("", {"bare": ""}) is True, "连 bare 都没有 → 必须救援"

    monkeypatch.setitem(app.CFG, "term_blacklist", ["测试用画师甲"])
    assert manage._needs_rescue("", parsed) is True, "bare 命中黑名单 → 救援"

    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", ["测试用画师甲"])
    assert manage._needs_rescue("", parsed) is True, "bare 已解散 → 救援"


# ---------------- _work_group_name：元数据 key 迁移的基准 ----------------

def test_work_group_name_finds_circle_by_path(lib_env):
    root = lib_env
    _zip(root / "社团甲" / "作品.zip")
    app.get_library(force=True)

    w = {"path": str(root / "社团甲" / "作品.zip"), "kind": "archive", "name": "作品"}
    assert manage._work_group_name(w) == "社团甲"

    missing = {"path": str(root / "不存在" / "作品.zip"), "kind": "archive", "name": "作品"}
    assert manage._work_group_name(missing) == ""


def test_work_group_name_matches_case_insensitively(lib_env):
    """路径大小写与库记录不同也必须命中 —— 否则 key 不迁移，阅读进度静默错位。

    这条钉的就是本版修掉的 bug：原来用 `abspath == abspath` 做字符串比较。
    """
    root = lib_env
    _zip(root / "SomeArtist" / "作品.zip")
    app.get_library(force=True)

    w = {"path": str(root / "Someartist" / "作品.zip"), "kind": "archive", "name": "作品"}
    assert manage._work_group_name(w) == "SomeArtist"


# ---------------- _same_size_file / _archive_into：判重是删档事故的最后一道闸 ----------------
#
# 2026-10-30 四部作品被静默删除，起因就是这套判重把"同一份文件"当成了"另一个同名同大小的
# 副本"。以下每一条都对应一个存活变异点：改错了、测试却全绿的那个位置。

def test_same_size_file_ignores_missing_target(tmp_path, lib_env):
    """目标里没有同名文件 → 不可能是重复。"""
    dst = tmp_path / "a.zip"
    dst.write_bytes(b"x" * 8)
    assert manage._same_size_file(str(tmp_path / "nope.zip"), str(dst)) is False


def test_same_size_file_rejects_the_same_file(tmp_path, lib_env):
    """`pre` 与 `dst` 是**同一个文件**时绝不算重复（事故的形状）。"""
    dst = tmp_path / "a.zip"
    dst.write_bytes(b"x" * 8)
    assert manage._same_size_file(str(dst), str(dst)) is False


def test_same_size_file_requires_equal_nonzero_size(tmp_path, lib_env):
    dst = tmp_path / "a.zip"
    dst.write_bytes(b"x" * 8)
    small = tmp_path / "b.zip"
    small.write_bytes(b"y" * 4)
    empty = tmp_path / "c.zip"
    empty.write_bytes(b"")
    same = tmp_path / "d.zip"
    same.write_bytes(b"z" * 8)

    assert manage._same_size_file(str(small), str(dst)) is False
    assert manage._same_size_file(str(empty), str(dst)) is False, "0 字节不算重复"
    assert manage._same_size_file(str(same), str(dst)) is True


def _archive_fixture(root):
    """返回 (circle, parent, dst, pre)：目标档案夹里已有同名同大小的 pre。"""
    circle = root / "社团甲"
    circle.mkdir()
    parent = root / "_stage"
    parent.mkdir()
    dst = parent / "作品.zip"
    pre = circle / "作品.zip"
    return circle, parent, dst, pre


def test_archive_into_keeps_both_when_content_differs(lib_env):
    """同名同大小但**内容不同** → 不是重复，照常另存，谁都不删。

    把 `dup and _same_content(pre, dst)` 的 and 改成 or，内容校验就被短路，
    两份不同的作品会被当重复删掉一份（而 `_delete` 不进回收站）。
    """
    root = lib_env
    circle, parent, dst, pre = _archive_fixture(root)
    dst.write_bytes(b"AAAA")
    pre.write_bytes(b"BBBB")

    filed, early = manage._archive_into(str(dst), str(circle), str(parent), "", "作品")

    assert early is None, early
    assert filed == "社团甲", filed
    assert pre.read_bytes() == b"BBBB", "已有作品不能被覆盖"
    names = sorted(p.name for p in circle.iterdir())
    assert names == ["作品 (2).zip", "作品.zip"], names


def test_archive_into_cleans_true_duplicate(lib_env, monkeypatch):
    """真重复（同名同大小同内容）→ 清掉手上这份，绝不造第二份，并在提示里写清清在哪。"""
    root = lib_env
    circle, parent, dst, pre = _archive_fixture(root)
    dst.write_bytes(b"SAME")
    pre.write_bytes(b"SAME")
    monkeypatch.setattr(app, "_delete", lambda p: os.remove(p) or True)

    filed, early = manage._archive_into(str(dst), str(circle), str(parent), "", "作品")

    assert filed == "" and early is not None, early
    ok, msg = early
    assert ok is True and "已清理重复项" in msg, msg
    assert "社团「社团甲」" in msg, "提示必须写清清在哪个目录：" + msg
    assert not dst.exists() and pre.exists(), "只删多余的这一份"


def test_archive_into_reports_move_failure(lib_env, monkeypatch):
    """原地改名成功、归档移动失败 → 仍属"已规范化"，但必须如实报出失败原因。"""
    root = lib_env
    circle, parent, dst, _pre = _archive_fixture(root)
    dst.write_bytes(b"AAAA")
    monkeypatch.setattr(app, "_rename_with_retry", lambda s, d: (False, "被占用"))

    _filed, early = manage._archive_into(str(dst), str(circle), str(parent), "", "作品")

    assert early is not None and early[0] is True, early
    assert "归档移动失败" in early[1] and "被占用" in early[1], early[1]


def test_archive_into_reports_exception_as_failure(lib_env):
    """档案夹建不出来（同名的是文件）→ 同样要如实返回失败，而不是静默成功。"""
    root = lib_env
    blocked = root / "社团乙"
    blocked.write_bytes(b"x")
    parent = root / "_stage"
    parent.mkdir()
    dst = parent / "作品.zip"
    dst.write_bytes(b"AAAA")

    _filed, early = manage._archive_into(str(dst), str(blocked), str(parent), "", "作品")

    assert early is not None and early[0] is True, early
    assert "归档移动失败" in early[1], early[1]


# ---------------- 删除：审计与返回值 ----------------

def test_delete_once_reports_failure(tmp_path, monkeypatch):
    """删不掉必须回 False —— 回 True 会让上层当它删掉了，账目与实际相反。"""
    d = tmp_path / "d"
    d.mkdir()

    def boom(*a, **k):
        raise OSError("被占用")

    monkeypatch.setattr(manage.shutil, "rmtree", boom)
    assert manage._delete_once(str(d)) is False


def test_delete_records_audit_result(tmp_path, lib_env, monkeypatch):
    """每次删除都留账：成功记 True、重试三次仍失败记 False，且返回值如实回 False。"""
    rec = []
    monkeypatch.setattr(manage._delete_audit, "facts", lambda p: {"kind": "test"})
    monkeypatch.setattr(manage._delete_audit, "record", lambda p, info, ok: rec.append(ok))
    monkeypatch.setattr(manage.time, "sleep", lambda s: None)
    monkeypatch.setattr(app, "_archive_quiesce", lambda *a, **k: None)

    monkeypatch.setattr(app, "_delete_once", lambda p: True)
    assert manage._delete(str(tmp_path / "ok")) is True

    monkeypatch.setattr(app, "_delete_once", lambda p: False)
    assert manage._delete(str(tmp_path / "bad")) is False, "三次都没删掉，不能回 True"
    assert rec == [True, False], "审计必须如实记录失败，否则删档事故又只剩一句'已删除'"


def test_purge_missing_dir_counts_as_cleared(tmp_path, lib_env):
    """目录本来就不存在 = 目标已达成，回 True（回 False 会让合并/解散误报清除失败）。"""
    assert manage._purge_circle_dir(str(tmp_path / "没有这个目录")) is True


def test_purge_reports_failure_when_delete_fails(tmp_path, lib_env, monkeypatch):
    d = tmp_path / "社"
    d.mkdir()
    monkeypatch.setattr(app, "_archive_forget_tree", lambda p: None)
    monkeypatch.setattr(app, "_delete", lambda p: False)
    assert manage._purge_circle_dir(str(d)) is False


def test_purge_reports_failure_when_it_raises(tmp_path, lib_env, monkeypatch):
    """清目录中途抛异常（句柄关不掉等）→ 回 False，让调用方提示"请手动删除"。"""
    d = tmp_path / "社"
    d.mkdir()

    def boom(p):
        raise OSError("句柄释放失败")

    monkeypatch.setattr(app, "_archive_forget_tree", boom)
    assert manage._purge_circle_dir(str(d)) is False


def test_invalidate_after_delete_drops_handles_case_insensitively(lib_env, monkeypatch):
    """缓存句柄按大小写不敏感匹配清理（Windows 上同一文件有两种写法）。"""
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    key = os.path.abspath(os.path.join("D:" + os.sep, "Lib", "Circle", "A.zip"))
    app._archive_handles.clear()
    app._archive_handles[key] = object()

    manage._invalidate_after_delete(key.upper())

    assert app._archive_handles == {}, "别名路径的句柄没清掉，删除后仍可能被占用"


# ---------------- 词条决策：_resolve_archive_term / _learn_personals / _rescue_bare_term ----------------

def test_resolve_term_keeps_circle_over_bare(lib_env, monkeypatch):
    """文件名里已经有社团时，待定词条不得把它顶掉（`not term and parsed["bare"]`）。"""
    monkeypatch.setattr(app, "_known_learn", lambda c, p: None)
    parsed = {"circle": "社团甲", "bare": "画师X", "personal": "", "personals": []}

    out, term, dissolved = manage._resolve_archive_term(parsed, "x", "x")

    assert out is parsed, "没触发救援时不应换一个新的 parsed 对象"
    assert term == "社团甲", term
    assert dissolved == ""


def test_learn_personals_falls_back_to_single_personal(lib_env, monkeypatch):
    """老 parsed 没有 `personals` 键（或为空）时，仍要按单画师学习。"""
    calls = []
    monkeypatch.setattr(app, "_known_learn", lambda c, p: calls.append((c, p)))

    manage._learn_personals({"circle": "社团甲", "personal": "画师X", "personals": []})

    assert calls == [("社团甲", "画师X")], calls


def test_rescue_returns_original_when_nothing_found(lib_env, monkeypatch):
    """救援没命中 → 原样返回（不得把 bare 写成空、也不得凭空造 personals）。"""
    monkeypatch.setattr(app, "_rescue_personal", lambda n: None)
    parsed = {"bare": "甲"}

    assert manage._rescue_bare_term(parsed, "n", "n") is parsed


# ---------------- _apply_rename：三条提前返回的回执 ----------------

def _rename_env(lib_env, monkeypatch):
    """改名路径的噪音隔离：不学习词条（会污染 state.known）、不写元数据快照。"""
    monkeypatch.setattr(app, "_known_learn", lambda c, p: None)
    monkeypatch.setattr(app.meta, "snapshot", lambda *a, **k: None)
    return lib_env


def test_apply_rename_says_already_filed(lib_env, monkeypatch):
    """文件名没变且已在对应档案夹里 → 真的什么都没动，回执要说清"无需修改"。"""
    root = _rename_env(lib_env, monkeypatch)
    circle = root / "社团甲"
    circle.mkdir()
    f = circle / "[社团甲] 作品.zip"
    f.write_bytes(JPG)

    ok, msg = manage._apply_rename(
        {"path": str(f), "kind": "archive", "name": "作品"}, "[社团甲] 作品.zip", "社团甲")

    assert ok is True, msg
    assert "无需修改" in msg and "档案夹" in msg, msg
    assert f.exists()


def test_apply_rename_reports_dissolved_circle(lib_env, monkeypatch):
    """已解散社团降级：作品留在原处（不擅自搬走），回执要点明是被解散降级。"""
    root = _rename_env(lib_env, monkeypatch)
    monkeypatch.setitem(app.CFG, "dissolved_circles", ["社团乙"])
    stage = root / "_stage"
    stage.mkdir()
    f = stage / "[社团乙] 作品.zip"
    f.write_bytes(JPG)

    ok, msg = manage._apply_rename(
        {"path": str(f), "kind": "archive", "name": "作品"}, "[社团乙] 作品.zip", "社团乙")

    assert ok is True, msg
    assert "已解散" in msg and "留在原处" in msg, msg
    assert f.exists(), "降级不该移动文件"


def test_apply_rename_reports_failure_when_rename_fails(lib_env, monkeypatch):
    """改名失败必须回 ok=False —— 回 True 会让批量改名的结果栏全绿，用户以为都成功了。"""
    root = _rename_env(lib_env, monkeypatch)
    monkeypatch.setattr(app, "_rename_with_retry", lambda s, d: (False, "被占用"))
    stage = root / "_stage"
    stage.mkdir()
    f = stage / "[社团甲] 旧名.zip"
    f.write_bytes(JPG)

    ok, msg = manage._apply_rename(
        {"path": str(f), "kind": "archive", "name": "旧名"}, "[社团甲] 新名.zip", "社团甲")

    assert ok is False, msg
    assert "重命名失败" in msg and "被占用" in msg, msg


# ---------------- 合并：搬运失败归因与源目录清理 ----------------

def test_move_circle_works_marks_missing_file(lib_env):
    """源作品文件不在了 → 记"文件不存在"，别去 move 一遍再报个看不懂的错。"""
    root = lib_env
    src = root / "社团甲"
    src.mkdir()
    dst = root / "社团乙"
    dst.mkdir()

    moved, failed = manage._move_circle_works(
        [{"path": str(src / "缺失.zip"), "kind": "archive", "name": "缺失"}], str(dst))

    assert moved == 0 and len(failed) == 1, failed
    assert "文件不存在" in failed[0], failed[0]


def test_merge_cleanup_dir_branches(lib_env, monkeypatch):
    """源目录四种结局各自的文案与返回值（提示要与实际动作一致）。"""
    root = lib_env
    src = root / "社团甲"
    src.mkdir()

    monkeypatch.setattr(app, "_path_in_root", lambda p: False)
    assert manage._merge_cleanup_dir(str(src), []) == (False, "；源目录不在文库根内，已跳过清除")

    monkeypatch.setattr(app, "_path_in_root", lambda p: True)
    assert manage._merge_cleanup_dir(str(src), ["x 部没搬走"]) == (False, "；源目录保留（仍有作品未搬出）")

    monkeypatch.setattr(app, "_purge_circle_dir", lambda p: False)
    assert manage._merge_cleanup_dir(str(src), []) == (False, "；源目录清除失败（可能被占用），请手动删除")

    monkeypatch.setattr(app, "_purge_circle_dir", lambda p: True)
    monkeypatch.setattr(app, "_invalidate_after_delete", lambda p: None)
    assert manage._merge_cleanup_dir(str(src), []) == (True, "")


# ---------------- _clean_empty_dirs：只扫作品目录 ----------------

def test_clean_empty_dirs_keeps_runtime_and_hidden_dirs(lib_env):
    """`_cache`/`.hidden` 这类目录即使在文库根下也不算"空作品文件夹"，不能被清掉。"""
    root = lib_env
    (root / "_cache").mkdir()
    (root / ".hidden").mkdir()
    (root / "空社团").mkdir()

    removed = manage._clean_empty_dirs()

    assert (root / "_cache").is_dir(), "运行时目录被当空文件夹删掉了"
    assert (root / ".hidden").is_dir(), "隐藏目录被删掉了"
    assert not (root / "空社团").exists()
    assert removed == ["空社团"], removed
