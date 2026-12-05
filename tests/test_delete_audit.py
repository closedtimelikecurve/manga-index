# -*- coding: utf-8 -*-
"""删除审计与文件清单守卫。

这两个东西是给「2026-10-30 四部作品被静默删除」那类事故兜底的：
审计让删除**事后可查**，守卫让删除**当场就红**。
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
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


# ---------- 删除审计 ----------

def test_delete_writes_audit_line(lib_env):
    """删一个文件 → 审计留下路径、字节数、调用者。事故当时就是缺这一行。"""
    d = lib_env / "社团A"
    d.mkdir()
    f = d / "[社团A] 作品.zip"
    f.write_bytes(b"x" * 1234)

    assert app._delete(str(f)) is True
    assert not f.exists()

    rec = delete_audit.recent(1)[0]
    assert rec["path"] == str(f)
    assert rec["kind"] == "file"
    assert rec["files"] == 1
    assert rec["size"] == 1234
    assert rec["ok"] is True
    assert "test_delete_writes_audit_line" in rec["caller"], rec["caller"]


def test_delete_directory_audits_total_bytes(lib_env):
    """整目录删除（一键删社团）必须累计内部文件数与总字节，否则一个路径等于没记。"""
    d = lib_env / "社团B"
    (d / "子目录").mkdir(parents=True)
    (d / "a.zip").write_bytes(b"a" * 100)
    (d / "子目录" / "b.zip").write_bytes(b"b" * 200)

    assert app._delete(str(d)) is True
    assert not d.exists()

    rec = delete_audit.recent(1)[0]
    assert rec["kind"] == "dir"
    assert rec["files"] == 2
    assert rec["size"] == 300


def test_audit_failure_does_not_block_delete(lib_env, monkeypatch):
    """审计写不进去时，删除必须照常完成——记账是旁证，不能反过来卡住业务。"""
    d = lib_env / "社团C"
    d.mkdir()
    f = d / "作品.zip"
    f.write_bytes(b"z")

    # 指向一个不可能创建的路径（父级是个文件）
    blocker = lib_env / "blocked"
    blocker.write_bytes(b"x")
    monkeypatch.setattr(delete_audit, "DELETE_FILE", str(blocker / "sub" / "audit.log"))

    assert app._delete(str(f)) is True
    assert not f.exists()


def test_recent_returns_newest_first(lib_env):
    """`recent()` 新→旧，排障时先看到最后一次删除。"""
    d = lib_env / "社团D"
    d.mkdir()
    for n in ("第一个.zip", "第二个.zip"):
        p = d / n
        p.write_bytes(b"q")
        app._delete(str(p))
    names = [r["path"] for r in delete_audit.recent(2)]
    assert os.path.basename(names[0]) == "第二个.zip"
    assert os.path.basename(names[1]) == "第一个.zip"


# ---------- 文件清单守卫 ----------

def test_guard_catches_undeclared_disappearance(lib_env, library_guard):
    """核心用例：文件凭空消失（没声明）→ 守卫必须当场报错。

    这正是事故形状——改名途中作品没了，而所有业务断言都是绿的。
    """
    d = lib_env / "SomeArtist"
    d.mkdir()
    victim = d / "[AIGenerated] Someartist1.zip"
    with zipfile.ZipFile(str(victim), "w") as z:
        z.writestr("01.jpg", JPG)

    g = library_guard()                       # 快照含 victim
    os.unlink(str(victim))                    # 模拟"改完名就被删掉"
    with pytest.raises(AssertionError) as ei:
        g.check()
    assert "Someartist1.zip" in str(ei.value)
    assert "没有声明" in str(ei.value)


def test_guard_allows_declared_delete(lib_env, library_guard):
    """声明过的删除不算问题——否则测删除行为的用例全都会被误伤。"""
    d = lib_env / "社团E"
    d.mkdir()
    victim = d / "要删的.zip"
    victim.write_bytes(b"v")

    g = library_guard()
    os.unlink(str(victim))
    g.expect_delete(victim)
    g.check()                                 # 不应抛


def test_guard_allows_rename(lib_env, library_guard):
    """改名：旧路径消失是被允许的，新路径出现不参与判定。"""
    d = lib_env / "社团F"
    d.mkdir()
    old = d / "[社团F] 旧名.zip"
    old.write_bytes(b"v")

    g = library_guard()
    os.rename(str(old), str(d / "[社团F] 新名.zip"))
    g.expect_rename(old, "[社团F] 新名.zip")
    g.check()


def test_guard_silent_on_untouched_library(lib_env, library_guard):
    """只读操作不该触发任何告警（避免守卫变成噪音）。"""
    d = lib_env / "社团G"
    d.mkdir()
    (d / "作品.zip").write_bytes(b"v")
    g = library_guard()
    app.get_library(force=True)               # 扫描是只读的
    g.check()
