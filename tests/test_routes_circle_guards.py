# -*- coding: utf-8 -*-
"""社团维度写操作的 HTTP 语义。

来由：`routes/manage_circle.py` 首次进变异测试，**70 个变异体只杀死 19 个（27%）**。
它管"删整个社团目录 / 社团改名（含合并）/ 解散社团"——三个**一次点错就是整目录消失**
的按钮，而路由层没有任何判据：

- `_delete` 失败仍回 `ok=True`、删空社团时 `n == 0` 不报错；
- 改名时"目标已存在"走合并分支（作品会被逐个搬走），大小写改名却要**落到 rename**；
- 解散时作品必须先进收件箱、**只要还有一部没搬走就绝不动原目录**（`failed` 非空即保留），
  这条判据一旦反了，就是把没搬成功的作品连目录一起删掉。

覆盖：失败回执、收件箱（INBOX_GROUP）拒绝、虚拟社团拒绝改名、成功路径的真效果
（目录没了 / 作品进了收件箱 / 原目录保留）。
"""
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import manage_circle as rc  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"
_ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    monkeypatch.setattr(app.meta, "snapshot", lambda *a, **k: None)
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _zip(path, pages=2, tag=b"A"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_ZIP_DATE_TIME),
                       JPG + tag + bytes([i]))
    return path


def _client():
    return app.app.test_client()


def _scan():
    app.get_library(force=True)
    return {g["name"]: g for g in app.get_library(force=True)["groups"]}


# ---------------- /api/delete-circle ----------------

def test_delete_circle_refuses_inbox(lib_env):
    r = _client().post("/api/delete-circle", json={"group": app.INBOX_GROUP})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_delete_circle_unknown_group_is_404(lib_env):
    r = _client().post("/api/delete-circle", json={"group": "没有这个社团"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "未找到该社团" in body["message"], body


def test_delete_circle_removes_directory(lib_env):
    """真实社团目录：整棵删掉，回执给出作品数。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _zip(d / "[社团A] 二.zip", tag=b"B")
    _scan()

    r = _client().post("/api/delete-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert not d.exists(), "社团目录还在"
    assert "2 部作品" in body["message"], body


def test_delete_circle_reports_busy_dir(lib_env, monkeypatch):
    """整目录删不掉（被占用）→ 500 + ok=False，且目录必须还在。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _scan()
    monkeypatch.setattr(app, "_delete", lambda p: False)

    r = _client().post("/api/delete-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert d.exists(), "删除失败却把目录删了"


def test_delete_circle_virtual_group_deletes_works(lib_env):
    """根目录散包构成的虚拟社团没有目录 → 逐部删；一部都没删掉要报错，不能回成功。"""
    _zip(lib_env / "[社团A] 散包.zip")
    _scan()

    r = _client().post("/api/delete-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert not (lib_env / "[社团A] 散包.zip").exists(), "散包没被删掉"


def test_delete_circle_virtual_nothing_deleted_is_error(lib_env, monkeypatch):
    _zip(lib_env / "[社团A] 散包.zip")
    _scan()
    monkeypatch.setattr(app, "_delete", lambda p: False)

    r = _client().post("/api/delete-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "没有可删除的作品文件" in body["message"], body


# ---------------- /api/rename-circle ----------------

def test_rename_circle_validates_input(lib_env):
    c = _client()
    assert c.post("/api/rename-circle", json={"group": app.INBOX_GROUP,
                                              "new_name": "X"}).status_code == 400
    assert c.post("/api/rename-circle", json={"group": "社团A",
                                              "new_name": "  "}).status_code == 400
    assert c.post("/api/rename-circle", json={"group": "社团A",
                                              "new_name": app.INBOX_GROUP}).status_code == 400


def test_rename_circle_same_name_is_noop(lib_env):
    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团A"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, body
    assert "未变化" in body["message"], body


def test_rename_circle_unknown_group_is_404(lib_env):
    r = _client().post("/api/rename-circle", json={"group": "没有这个社团", "new_name": "X"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_rename_circle_refuses_virtual_group(lib_env):
    """散包虚拟社团没有真实目录，不支持改名（否则会建出一个空目录）。"""
    _zip(lib_env / "[社团A] 散包.zip")
    _scan()

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "虚拟社团" in body["message"], body


def test_rename_circle_moves_directory(lib_env):
    """成功路径：目录改名，作品文件不动（跟着目录走）。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 作品.zip")
    _scan()

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert not d.exists(), "旧目录还在"
    assert (lib_env / "社团B" / "[社团A] 作品.zip").is_file(), "作品没跟着目录走"


def test_rename_circle_reports_rename_failure(lib_env, monkeypatch):
    """目录 rename 失败（被占用）→ 500 + ok=False。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 作品.zip")
    _scan()

    def boom(src, dst):
        raise OSError("被占用")

    monkeypatch.setattr(rc.os, "rename", boom)

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert d.exists(), "改名失败却把目录搬走了"


def test_rename_circle_into_existing_merges(lib_env, monkeypatch):
    """目标社团已存在 → 走合并（不是报"目录已存在"，也不是覆盖）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    (lib_env / "社团B").mkdir()
    _scan()
    calls = []
    monkeypatch.setattr(app, "_merge_circle_into",
                        lambda g, gname, new_name, src, dst: (
                            calls.append((gname, new_name, src, dst)) or
                            (app.jsonify({"ok": True, "merged": True}), 200)))

    rc.api_rename_circle.__wrapped__ if hasattr(rc.api_rename_circle, "__wrapped__") else None
    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    assert r.status_code == 200, r.get_json()
    assert calls and calls[0][0] == "社团A" and calls[0][1] == "社团B", calls


def test_rename_circle_target_is_file_is_rejected(lib_env):
    """目标位置已经是个**文件** → 400，不能去改名覆盖它。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    (lib_env / "社团B").write_bytes(b"not a dir")
    _scan()

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "已是文件" in body["message"], body


# ---------------- /api/dissolve-circle ----------------

def test_dissolve_circle_refuses_inbox(lib_env):
    r = _client().post("/api/dissolve-circle", json={"group": app.INBOX_GROUP})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_dissolve_circle_unknown_group_is_404(lib_env):
    r = _client().post("/api/dissolve-circle", json={"group": "没有这个社团"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_dissolve_circle_moves_works_to_inbox(lib_env):
    """成功路径：作品进收件箱，原目录整棵清除。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _zip(d / "[社团A] 二.zip", tag=b"B")
    _scan()

    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert body["moved"] == 2 and body["dir_cleared"] is True, body
    inbox = app._inbox_dir()
    names = sorted(os.listdir(inbox))
    assert "[社团A] 一.zip" in names and "[社团A] 二.zip" in names, names
    assert not d.exists(), "原目录没清除"


def test_dissolve_circle_keeps_dir_when_move_fails(lib_env, monkeypatch):
    """有作品没搬走 → **目录必须保留**（把没搬成功的作品连目录删掉是不可逆事故）。

    这里让第一部成功、第二部失败：走的是"部分失败"分支，`ok` 必须为 False、
    `dir_cleared` 必须为 False，且目录还在。
    """
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _zip(d / "[社团A] 二.zip", tag=b"B")
    _scan()
    calls = []

    def flaky_move(src, dst):
        calls.append(src)
        return (len(calls) > 1, "" if len(calls) > 1 else "被占用")

    monkeypatch.setattr(app, "_move_with_retry", flaky_move)

    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200, (r.status_code, body)
    assert body["ok"] is False, body
    assert body["moved"] == 1 and len(body["failed"]) == 1, body
    assert body["dir_cleared"] is False and d.exists(), "搬不动却把目录清掉了"
    assert "原目录保留" in body["message"], body


def test_dissolve_circle_all_failed_is_error(lib_env, monkeypatch):
    """一部都没搬成 → 500（不能回 ok=True 让用户以为解散成功了）。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _scan()
    monkeypatch.setattr(app, "_move_with_retry", lambda s, t: (False, "被占用"))

    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "没有作品可移动" in body["message"], body


# ---------------- ROUTES 的行锁登记 ----------------

def test_routes_mutating_flags(lib_env):
    """三个都是破坏性操作，必须整段请求期持扫描锁。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rc.ROUTES}

    assert flags == {
        ("post", "/api/delete-circle"): True,
        ("post", "/api/rename-circle"): True,
        ("post", "/api/dissolve-circle"): True,
    }, flags


# ---------------- 无 body 的 POST ----------------

@pytest.mark.parametrize("path", ["/api/delete-circle", "/api/rename-circle",
                                  "/api/dissolve-circle"])
def test_post_without_body_returns_json(lib_env, path):
    """没有 body 也要回 JSON（`silent=True` 去掉会抛 415 的 HTML 页）。"""
    r = _client().post(path)

    body = r.get_json()
    assert body is not None, path + " 回的不是 JSON"
    assert body["ok"] is False, body
    assert r.status_code in (400, 404), (path, r.status_code)


def test_rename_circle_failure_receipts_are_false(lib_env):
    """三条校验失败都必须 ok=False。"""
    c = _client()
    for payload in ({"group": app.INBOX_GROUP, "new_name": "X"},
                    {"group": "社团A", "new_name": ""},
                    {"group": "社团A", "new_name": app.INBOX_GROUP}):
        body = c.post("/api/rename-circle", json=payload).get_json()
        assert body["ok"] is False, (payload, body)


def test_rename_circle_dir_gone_is_rejected(lib_env, monkeypatch):
    """`_group_physical_dir` 给的目录已经不存在 → 400（目录被手动删了）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    _scan()
    monkeypatch.setattr(app, "_group_physical_dir",
                        lambda n: str(lib_env / "已经不在了"))

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "虚拟社团" in body["message"], body


def test_rename_circle_migrates_cover_coords(lib_env, monkeypatch):
    """改名后封面坐标要重定向到新社团名（否则封面静默回退派生图）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    _scan()
    calls = []
    monkeypatch.setattr(app, "_region_cover_migrate",
                        lambda *a, **k: calls.append((a, k)))

    r = _client().post("/api/rename-circle", json={"group": "社团A", "new_name": "社团B"})

    assert r.get_json()["ok"] is True, r.get_json()
    assert calls and calls[0][0] == ("circle", "社团A", "社团B"), calls
    assert calls[0][1].get("retarget") is True, calls


# ---------------- 解散：作品形态与目录清理的四种结局 ----------------

def test_dissolve_circle_moves_archive_works(lib_env):
    """解散社团：作品原包搬进收件箱，文件名（含扩展名）保持不变。

    3.7.124：只剩压缩包作品，原「目录作品取目录名、不能带尾分隔符」的用例已无对象。
    """
    _zip(lib_env / "社团A" / "[社团A] 目录作品.zip")
    _scan()

    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert body["ok"] is True and body["moved"] == 1, body
    names = os.listdir(app._inbox_dir())
    assert "[社团A] 目录作品.zip" in names, names


def test_dissolve_marks_vanished_work_as_gone(lib_env, monkeypatch):
    """作品文件在扫描后被删掉/搬走 → 记为「已不在」而不是「移动失败」。

    3.9.37：`_lib_touch()` 只标脏、后台重扫可能还没跟上，索引里的 work 会指向已消失的路径。
    旧行为把它算进 failed，于是"再解散一次"永远回「原目录保留（仍有作品未搬出）」，
    空壳社团目录再也清不掉。但它也**不能算搬成功**——`moved` 必须仍是 0。
    """
    _zip(lib_env / "社团A" / "[社团A] 一.zip")
    _scan()
    calls = []
    monkeypatch.setattr(app, "_move_with_retry",
                        lambda s, t: calls.append(s) or (True, ""))

    monkeypatch.setattr(app, "find_group", lambda n: {"name": n, "works": [
        {"path": str(lib_env / "社团A" / "早就没了.zip"), "kind": "archive", "name": "x"}]})
    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert body["gone"] == 1 and body["moved"] == 0 and body["failed"] == [], body
    assert "已不在" in body["message"], body
    assert calls == [], "文件都不在还去 move 了一遍"


def test_dissolve_cleanup_dir_branches(lib_env, monkeypatch):
    """目录清理的四种结局文案（顺序即优先级）。"""
    d = lib_env / "社团A"
    d.mkdir()
    work = str(d / "x.zip")
    g = {"works": [{"path": work, "kind": "archive", "name": "x"}]}

    monkeypatch.setattr(app, "_group_physical_dir", lambda n: None)
    assert rc._dissolve_cleanup_dir(g, "社团A", []) == (False, "")   # 虚拟社团

    monkeypatch.setattr(app, "_group_physical_dir", lambda n: str(d))
    monkeypatch.setattr(app, "_path_same_or_under", lambda p, dd: False)
    assert rc._dissolve_cleanup_dir(g, "社团A", []) == (False, "")   # 共同父目录不是它

    monkeypatch.setattr(app, "_path_same_or_under", lambda p, dd: True)
    assert rc._dissolve_cleanup_dir(g, "社团A", ["x 部没搬走"]) == (False, "；原目录保留（仍有作品未搬出）")

    monkeypatch.setattr(app, "_path_in_root", lambda p: False)
    assert rc._dissolve_cleanup_dir(g, "社团A", []) == (False, "；原目录不在文库根内，已跳过清除")

    monkeypatch.setattr(app, "_path_in_root", lambda p: True)
    monkeypatch.setattr(app, "_purge_circle_dir", lambda p: False)
    assert rc._dissolve_cleanup_dir(g, "社团A", []) == (False, "；原目录清除失败（可能被占用），请手动删除")

    monkeypatch.setattr(app, "_purge_circle_dir", lambda p: True)
    monkeypatch.setattr(app, "_invalidate_after_delete", lambda p: None)
    assert rc._dissolve_cleanup_dir(g, "社团A", []) == (True, "")


def test_dissolve_ok_is_false_when_dir_note_present(lib_env, monkeypatch):
    """作品全搬走、但原目录清不掉 → `ok` 必须 False（`and` 写成 `or` 会把"没清干净"报成成功）。"""
    d = lib_env / "社团A"
    _zip(d / "[社团A] 一.zip")
    _scan()
    monkeypatch.setattr(app, "_purge_circle_dir", lambda p: False)   # 目录被占用清不掉

    r = _client().post("/api/dissolve-circle", json={"group": "社团A"})

    body = r.get_json()
    assert r.status_code == 200, (r.status_code, body)
    assert body["moved"] == 1 and body["dir_cleared"] is False, body
    assert body["ok"] is False, "目录没清掉却报成功"
    assert "请手动删除" in body["message"], body
