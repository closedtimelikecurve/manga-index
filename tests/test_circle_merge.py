# -*- coding: utf-8 -*-
"""社团合并（`_merge_circle_into`）的守恒用例。

**为什么补这一组。** 这个函数在一次调用里搬走整个社团的作品、再整棵删掉源目录，
是全项目破坏面最大的操作，而 **零测试引用**（只有一条顺路经过的
`test_rename_circle_merges_into_existing` 验了 1+1 两支部件）。删档事故之后定的规矩是：
凡是「批量搬 + 删目录」的路径，必须由 `library_guard` 钉住「一个字节都不许少」。
"""
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from services import delete_audit  # noqa: E402
from services import manage  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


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
    # 合并会重定向区域封面，必须隔离到临时文件（否则写穿真实 _state/region_covers.json）
    monkeypatch.setattr(app, "REGION_COVERS_FILE", str(tmp_path / "region_covers.json"))
    monkeypatch.setattr(app.state, "region_covers", None)
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _zip(path, n_pages=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(n_pages):
            z.writestr("%02d.jpg" % i, JPG)


def _total_bytes(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def _merge(client, src, dst):
    r = client.post("/api/rename-circle", json={"group": src, "new_name": dst})
    return r, r.get_json()


def test_merge_moves_every_work_and_loses_no_byte(lib_env, library_guard):
    """三份作品并入目标社团：文件一个不少、字节总量不变、源目录清除。"""
    a = lib_env / "社团A"
    b = lib_env / "社团B"
    for i, name in enumerate(("一", "二", "三"), start=1):
        _zip(a / ("[社团A] 作品%s.zip" % name), n_pages=i)
    _zip(b / "[社团B] 原有.zip", n_pages=2)

    app.get_library(force=True)
    before = _total_bytes(lib_env)

    guard = library_guard()                                     # 快照：源社团 3 个文件
    guard.expect_delete(*[str(p) for p in a.glob("*.zip")])      # 它们是被"搬走"，允许消失

    client = app.app.test_client()
    r, body = _merge(client, "社团A", "社团B")
    assert r.status_code == 200, body
    assert body.get("merged") is True and body.get("moved") == 3

    assert {p.name for p in b.glob("*.zip")} == {
        "[社团B] 原有.zip", "[社团A] 作品一.zip", "[社团A] 作品二.zip", "[社团A] 作品三.zip"}
    assert _total_bytes(lib_env) == before, "合并前后总字节不一致 —— 有内容丢了"
    assert not a.exists(), "源目录应被整棵清除"
    guard.check()


def test_merge_same_name_gets_suffix_instead_of_overwrite(lib_env, library_guard):
    """目标社团已有同名文件 → 另存 `(2)`，绝不覆盖，也绝不删掉其中一份。"""
    a = lib_env / "社团A"
    b = lib_env / "社团B"
    _zip(a / "作品.zip", n_pages=1)
    _zip(b / "作品.zip", n_pages=3)          # 同名、大小不同

    app.get_library(force=True)
    before = _total_bytes(lib_env)

    guard = library_guard()
    guard.expect_delete(*[str(p) for p in a.glob("*.zip")])

    r, body = _merge(app.app.test_client(), "社团A", "社团B")
    assert r.status_code == 200, body
    names = sorted(p.name for p in b.glob("*.zip"))
    assert names == ["作品 (2).zip", "作品.zip"], names
    assert _total_bytes(lib_env) == before
    guard.check()


def test_merge_same_name_same_size_is_still_two_files(lib_env, library_guard):
    """同名**同大小**也不是重复：合并只搬家，不做判重删除（那是改名归档的活）。"""
    a = lib_env / "社团A"
    b = lib_env / "社团B"
    _zip(a / "作品.zip", n_pages=2)
    _zip(b / "作品.zip", n_pages=2)
    assert (a / "作品.zip").stat().st_size == (b / "作品.zip").stat().st_size

    app.get_library(force=True)
    before = _total_bytes(lib_env)

    guard = library_guard()
    guard.expect_delete(str(a / "作品.zip"))

    r, body = _merge(app.app.test_client(), "社团A", "社团B")
    assert r.status_code == 200, body
    assert len(list(b.glob("*.zip"))) == 2, "同大小被误当重复删掉了"
    assert _total_bytes(lib_env) == before
    guard.check()


def test_merge_carries_non_work_leftovers(lib_env, library_guard):
    """源目录里的非作品残留（说明文件等）也要搬走，否则目录清不掉、内容会随之消失。"""
    a = lib_env / "社团A"
    b = lib_env / "社团B"
    _zip(a / "[社团A] 作品.zip")
    (a / "说明.txt").write_text("别再删我了", encoding="utf-8")
    _zip(b / "[社团B] 原有.zip")

    app.get_library(force=True)
    before = _total_bytes(lib_env)

    guard = library_guard()
    guard.expect_delete(*[str(p) for p in a.iterdir()])

    r, body = _merge(app.app.test_client(), "社团A", "社团B")
    assert r.status_code == 200, body
    assert (b / "说明.txt").exists(), "残留文件没被搬走（会被随目录一起删掉）"
    assert _total_bytes(lib_env) == before
    assert not a.exists()
    guard.check()


def test_merge_source_purge_leaves_audit_trail(lib_env, library_guard):
    """合并会整棵删源目录——审计里必须留一条 `kind=dir` 的账。

    注意 `files` 记的是**删目录这一刻**的目录内容：作品已经先被搬走了，所以是 0。
    这不是缺陷——审计记的是"实际删掉了什么"，而"搬走的东西有没有少"由
    `library_guard` 的快照对比负责。两者分工不同，不能互相替代。
    """
    a = lib_env / "社团A"
    b = lib_env / "社团B"
    _zip(a / "[社团A] 一.zip")
    _zip(a / "[社团A] 二.zip")
    _zip(b / "原有.zip")

    app.get_library(force=True)
    guard = library_guard()
    guard.expect_delete(*[str(p) for p in a.iterdir()])

    r, body = _merge(app.app.test_client(), "社团A", "社团B")
    assert r.status_code == 200, body

    dirs = [x for x in delete_audit.recent(20) if x["kind"] == "dir" and x["ok"]]
    assert dirs, "整目录删除没有留账"
    rec = dirs[0]
    assert os.path.basename(rec["path"]) == "社团A"
    assert rec["files"] == 0, "源目录被删时空了（作品已先搬走），files 应为 0：" + str(rec)
    guard.check()


# ---------------- 执行体返回值语义（变异测试补出来的盲区） ----------------
# 来由：manage.py 变异测试里 `merge_circle_core` 的 10 个变异点只杀死 1 个。其中最危险的是
# `if moved == 0 and failed` 与 `"ok": not failed and not dir_note`——把它们改成 or / 去掉 not，
# 813 个用例全绿，但语义已经错了：前者让"搬成 9 部、1 部失败"也回 500，后者让失败被判成成功。

def _core(src, dst):
    """调执行体（不走 HTTP 壳），返回结果 dict。路径按 CFG 现取，避免测试间靠全局传值。"""
    g = app.find_group(src)
    assert g, "社团不存在：%s" % src
    root = app.CFG.get("root", "")
    return manage.merge_circle_core(src, dst, os.path.join(root, src),
                                   os.path.join(root, dst), g["works"])


def test_merge_all_failed_is_fatal_and_500(lib_env, library_guard):
    """**一部都没搬成** → fatal=True、ok=False、moved=0，HTTP 壳必须回 500（不能假装成功）。"""
    a, b = lib_env / "社团A", lib_env / "社团B"
    _zip(a / "一.zip")
    _zip(b / "原有.zip")
    app.get_library(force=True)

    guard = library_guard()                    # 一个文件都不许少
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app, "_move_with_retry", lambda s, d: (False, "目录被占用"))
        res = _core("社团A", "社团B")

    assert res["fatal"] is True, res
    assert res["merged"] is True, "失败回执也要带 merged 标记（前端据此区分合并/改名）"
    assert res["ok"] is False and res["moved"] == 0, res
    guard.check()


def test_merge_partial_failure_is_not_fatal(lib_env, library_guard):
    """搬成 1 部、1 部失败 → **不是** fatal（否则用户看到 500，以为整批没动）。

    `if moved == 0 and failed` 若写成 or，这条会变 fatal —— 这正是要钉住的。
    """
    a, b = lib_env / "社团A", lib_env / "社团B"
    for n in ("一", "二"):
        _zip(a / ("%s.zip" % n))
    _zip(b / "原有.zip")
    app.get_library(force=True)

    real = app._move_with_retry
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            return (False, "被占用")
        return real(src, dst)

    guard = library_guard()
    guard.expect_delete(*[str(p) for p in a.glob("*.zip")])     # 一部搬走

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app, "_move_with_retry", flaky)
        res = _core("社团A", "社团B")

    assert res["moved"] == 1, res
    assert not res.get("fatal"), "部分失败被当成了 fatal（会误导用户以为整批没动）：" + str(res)
    assert res["ok"] is False, "有失败却报了 ok=True"
    assert len(res["failed"]) == 1, res
    guard.check()


def test_merge_success_reports_ok_true(lib_env, library_guard):
    """全部搬成 → ok=True（`not failed and not dir_note` 的 not 去掉会翻成 False）。"""
    a, b = lib_env / "社团A", lib_env / "社团B"
    _zip(a / "一.zip")
    _zip(b / "原有.zip")
    app.get_library(force=True)

    guard = library_guard()
    guard.expect_delete(str(a / "一.zip"))

    res = _core("社团A", "社团B")
    assert res["ok"] is True, res
    assert res["moved"] == 1 and res["failed"] == [] and not res.get("fatal"), res
    guard.check()


def test_merge_unsweepable_source_dir_reports_not_ok(lib_env, library_guard):
    """作品搬完了但源目录清不掉 → ok=False 且提示手动删除（作品已在目标，不许回滚）。"""
    a, b = lib_env / "社团A", lib_env / "社团B"
    _zip(a / "一.zip")
    _zip(b / "原有.zip")
    app.get_library(force=True)

    guard = library_guard()
    guard.expect_delete(str(a / "一.zip"))

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app, "_purge_circle_dir", lambda p: False)
        res = _core("社团A", "社团B")

    assert res["moved"] == 1, res
    assert res["ok"] is False, "目录没清掉却报了成功：" + str(res)
    assert "手动删除" in res["message"], res["message"]
    assert (b / "一.zip").exists(), "作品必须留在目标社团（不能因为目录清不掉就回滚）"
    guard.check()


def test_merge_redirects_region_cover(lib_env, library_guard):
    """旧社团的封面坐标必须重定向到新社团，否则合并后封面静默回退派生图。

    `_region_cover_migrate(..., retarget=True)` 的 True 翻成 False，坐标会留在旧社团名下，
    find_work 查不到 → 用户设过的封面凭空消失。变异测试里这个点原本是存活的。
    """
    a, b = lib_env / "社团A", lib_env / "社团B"
    _zip(a / "一.zip")
    _zip(b / "原有.zip")
    app.get_library(force=True)
    app._region_cover_set("circle", "社团A", "社团A", "一")

    guard = library_guard()
    guard.expect_delete(str(a / "一.zip"))

    res = _core("社团A", "社团B")
    assert res["ok"] is True, res
    assert app._region_cover_get("circle", "社团A") is None, "旧社团的封面记录没清掉"
    assert app._region_cover_get("circle", "社团B") == ("社团B", "一"),         "封面坐标没重定向到新社团（会静默回退派生图）"
    guard.check()
