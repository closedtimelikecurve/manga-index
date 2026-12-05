# -*- coding: utf-8 -*-
"""作品维度写操作的 HTTP 语义。

来由：`routes/manage.py` 首次进变异测试，**90 个变异体只杀死 3 个（3%）**——
这是全项目最差的分数，而它管的正是"删除作品、删首页图、改画师名、设封面"这些
一按就不可还原的按钮。业务逻辑在 `services/` 里有测试，但**路由层一行判据都没有**：
删除失败回 `ok=True`、路径越界不拦、删首页图时把整包写坏，测试全绿。

覆盖三类：
1. 失败回执（404/400/500 必须配 `ok=False`，且不能真的动文件）；
2. 越界与类型闸门（路径不在根内、非 zip 作品、仅剩 1 页、封面不是 zip）；
3. 成功路径的真效果（文件确实没了 / zip 里确实少了一条目 / 画师名确实改了）。
"""
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import manage as rm  # noqa: E402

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
    monkeypatch.setitem(app.CFG, "term_whitelist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _zip(path, pages=3, tag=b"A"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_ZIP_DATE_TIME),
                       JPG + tag + bytes([i]))
    return path


def _client():
    return app.app.test_client()


def _scan(root):
    app.get_library(force=True)
    return {g["name"]: g for g in app.get_library(force=True)["groups"]}


def _first_work(root, group):
    lib = _scan(root)
    g = lib[group]
    return g["works"][0]


# ---------------- /api/delete ----------------

def test_delete_unknown_work_is_404(lib_env):
    r = _client().post("/api/delete", json={"group": "没有", "work": "没有"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_delete_refuses_path_outside_root(lib_env, tmp_path, monkeypatch):
    """作品路径不在文库根内 → 400 且**不删**（这是防"删到库外"的唯一一道闸）。"""
    outside = tmp_path / "库外.zip"
    outside.write_bytes(b"PK\x03\x04")
    monkeypatch.setattr(app, "find_work",
                        lambda g, w: {"path": str(outside), "name": "库外", "kind": "archive"})

    r = _client().post("/api/delete", json={"group": "随便", "work": "库外"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert outside.exists(), "库外的文件被删了"


def test_delete_reports_busy_file_as_500(lib_env, monkeypatch):
    """删除失败必须 500 + ok=False；回 ok=True 会让用户以为删掉了。"""
    w = _first_work(lib_env, "社团A") if _zip(lib_env / "社团A" / "[社团A] 作品.zip").exists() else None
    _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    w = _first_work(lib_env, "社团A")
    monkeypatch.setattr(app, "_delete", lambda p: False)

    r = _client().post("/api/delete", json={"group": "社团A", "work": w["name"]})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert os.path.exists(w["path"]), "删除失败却把文件删了"


def test_delete_removes_the_file(lib_env):
    """成功路径：文件真的没了，回执带文件名。"""
    p = _zip(lib_env / "社团A" / "[社团A] 作品.zip")
    w = _first_work(lib_env, "社团A")

    r = _client().post("/api/delete", json={"group": "社团A", "work": w["name"]})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert "作品" in body["message"], body
    assert not os.path.exists(p), "回执说删了，文件还在"


# ---------------- /api/delete-cover ----------------

def test_delete_cover_rejects_unknown_work(lib_env):
    r = _client().post("/api/delete-cover", json={"group": "没有", "work": "没有"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_delete_cover_refuses_single_page_work(lib_env):
    """只剩 1 页时删除会把包清空 → 必须拒绝。"""
    _zip(lib_env / "社团A" / "[社团A] 单页.zip", pages=1)
    w = _first_work(lib_env, "社团A")

    r = _client().post("/api/delete-cover", json={"group": "社团A", "work": w["name"]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "仅剩 1 页" in body["message"], body


def test_delete_cover_removes_one_entry(lib_env):
    """成功路径：zip 里那个条目真的没了，其余页原样保留。"""
    p = _zip(lib_env / "社团A" / "[社团A] 三页.zip", pages=3)
    w = _first_work(lib_env, "社团A")

    r = _client().post("/api/delete-cover", json={"group": "社团A", "work": w["name"]})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    with zipfile.ZipFile(str(p)) as z:
        names = z.namelist()
    assert len(names) == 2, names
    assert "001.jpg" not in names, names


def test_delete_cover_reports_missing_entry(lib_env, monkeypatch):
    """条目在扫描后被删掉（包被换过）→ 400 报"条目不存在"，不能把包写坏。"""
    p = _zip(lib_env / "社团A" / "[社团A] 三页.zip", pages=3)
    w = _first_work(lib_env, "社团A")
    monkeypatch.setattr(app, "find_work", lambda g, k: dict(w, cover=("zip", p, "999.jpg")))

    r = _client().post("/api/delete-cover", json={"group": "社团A", "work": w["name"]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    with zipfile.ZipFile(str(p)) as z:
        assert len(z.namelist()) == 3, "包被写坏了"


# ---------------- /api/artist/rename ----------------

def test_artist_rename_validates_input(lib_env):
    c = _client()
    assert c.post("/api/artist/rename", json={"to": "新名"}).status_code == 400
    assert c.post("/api/artist/rename", json={"from": "旧名"}).status_code == 400
    r = c.post("/api/artist/rename", json={"from": "旧名", "to": app.INBOX_GROUP})
    assert r.status_code == 400 and r.get_json()["ok"] is False, r.get_json()


def test_artist_rename_same_name_is_noop(lib_env):
    r = _client().post("/api/artist/rename", json={"from": "画师甲", "to": "画师甲"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, body
    assert body["renamed"] == 0 and "未变化" in body["message"], body


def test_artist_rename_unknown_artist_is_404(lib_env):
    r = _client().post("/api/artist/rename", json={"from": "查无此人", "to": "新名"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_artist_rename_moves_files_and_keys(lib_env):
    """成功路径：文件名里的作者词条被改写、DB 里的画师名跟着迁移。"""
    p = _zip(lib_env / "社团A" / "[社团A (画师旧)] 某作品.zip")
    _scan(lib_env)

    r = _client().post("/api/artist/rename", json={"from": "画师旧", "to": "画师新"})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, body
    assert body["renamed"] == 1, body
    assert not p.exists(), "旧文件名还在"
    assert (lib_env / "社团A" / "[社团A (画师新)] 某作品.zip").exists(), \
        sorted(x.name for x in (lib_env / "社团A").iterdir())


def test_artist_rename_blocks_occupied_target(lib_env):
    """目标文件名已被别的文件占着 → 不覆盖，计入错误（回执里能看到）。"""
    _zip(lib_env / "社团A" / "[社团A (画师旧)] 撞名.zip", tag=b"OLD")
    _zip(lib_env / "社团A" / "[社团A (画师新)] 撞名.zip", tag=b"NEW")
    _scan(lib_env)

    r = _client().post("/api/artist/rename", json={"from": "画师旧", "to": "画师新"})

    body = r.get_json()
    assert body["ok"] is True, body
    assert body["renamed"] == 0 and "目标文件名已存在" in body["message"], body
    assert (lib_env / "社团A" / "[社团A (画师旧)] 撞名.zip").exists(), "撞名时不该动原文件"


# ---------------- 词条黑名单 ----------------

def test_blacklist_get_returns_lists(lib_env):
    r = _client().get("/api/blacklist")

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, body
    for k in ("builtin", "custom", "exempt", "note"):
        assert k in body, body


def test_blacklist_post_rejects_bad_shape(lib_env):
    r = _client().post("/api/blacklist", json={"custom": "不是数组"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "格式错误" in body["message"], body


def test_blacklist_post_saves_lists(lib_env):
    """保存后 CFG 里的名单必须真的换掉（否则界面显示已保存、扫描仍按旧名单）。"""
    r = _client().post("/api/blacklist",
                       json={"custom": [" 词条A ", ""], "exempt": ["豁免B"]})

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, body
    assert app.CFG["term_blacklist"] == ["词条A"], app.CFG["term_blacklist"]
    assert app.CFG["term_whitelist"] == ["豁免B"], app.CFG["term_whitelist"]


# ---------------- 封面设为 / 清除 ----------------

def test_set_cover_validates_params(lib_env):
    c = _client()
    assert c.post("/api/set-cover", json={"scope": "bad", "name": "n",
                                          "group": "g", "work": "w"}).status_code == 400
    assert c.post("/api/set-cover", json={"scope": "circle", "name": "",
                                          "group": "g", "work": "w"}).status_code == 400


def test_set_cover_unknown_work_is_404(lib_env):
    r = _client().post("/api/set-cover", json={"scope": "circle", "name": "社团A",
                                               "group": "社团A", "work": "没有"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_set_cover_rejects_work_without_cover(lib_env, monkeypatch):
    w = {"name": "无封面", "path": "D:/lib/x.zip", "kind": "archive", "cover": None}
    monkeypatch.setattr(app, "find_work", lambda g, k: w)

    r = _client().post("/api/set-cover", json={"scope": "circle", "name": "社团A",
                                               "group": "社团A", "work": "无封面"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "没有可用封面" in body["message"], body


def test_set_cover_stores_coords(lib_env, monkeypatch):
    calls = []
    w = {"name": "作品", "path": "D:/lib/x.zip", "kind": "archive",
         "cover": ("file", "D:/lib/c.jpg")}
    monkeypatch.setattr(app, "find_work", lambda g, k: w)
    monkeypatch.setattr(app, "_region_cover_set",
                        lambda *a: calls.append(a))
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)

    r = _client().post("/api/set-cover", json={"scope": "circle", "name": "社团A",
                                               "group": "社团A", "work": "作品"})

    assert r.status_code == 200 and r.get_json()["ok"] is True, r.get_json()
    assert calls == [("circle", "社团A", "社团A", "作品")], calls


def test_clear_cover_validates_and_clears(lib_env, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "_region_cover_set", lambda *a: calls.append(a))
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    c = _client()

    assert c.post("/api/clear-cover", json={"scope": "circle"}).status_code == 400

    r = c.post("/api/clear-cover", json={"scope": "artist", "name": "画师甲"})
    assert r.status_code == 200 and r.get_json()["ok"] is True, r.get_json()
    assert calls == [("artist", "画师甲", "", "")], calls


# ---------------- ROUTES 的行锁登记 ----------------

def test_routes_mutating_flags(lib_env):
    """会改文件/配置的端点都要持扫描锁；`GET /api/blacklist` 只读，不该占锁。

    按 (方法, 路径) 取值——`/api/blacklist` 有 GET 与 POST 两条，按路径取会互相覆盖。
    """
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rm.ROUTES}

    assert flags == {
        ("post", "/api/delete"): True,
        ("post", "/api/delete-cover"): True,
        ("post", "/api/artist/rename"): True,
        ("get", "/api/blacklist"): False,
        ("post", "/api/blacklist"): True,
        ("post", "/api/set-cover"): True,
        ("post", "/api/clear-cover"): True,
    }, flags


# ---------------- 无 body 的 POST：不能变成 415 的 HTML 页 ----------------

@pytest.mark.parametrize("path", ["/api/delete", "/api/delete-cover", "/api/artist/rename",
                                  "/api/set-cover", "/api/clear-cover"])
def test_post_without_body_returns_json(lib_env, path):
    """没有 body 也要回 `{"ok": false, ...}`（`silent=True` 去掉会抛 415 的 HTML 页）。"""
    r = _client().post(path)

    body = r.get_json()
    assert body is not None, path + " 回的不是 JSON"
    assert body["ok"] is False, body
    assert r.status_code in (400, 404), (path, r.status_code, body)


def test_blacklist_post_without_body_saves_empty(lib_env):
    """无 body = 清空自定义名单（等价于提交两个空数组），不能 500。"""
    r = _client().post("/api/blacklist")

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True, (r.status_code, body)
    assert app.CFG["term_blacklist"] == [] and app.CFG["term_whitelist"] == [], app.CFG


def test_blacklist_get_survives_missing_keys(lib_env, monkeypatch):
    """CFG 里没有这两个键时回落到出厂种子（迭代 None 会 500）。

    3.9.30 起「缺键」= **尚未播种**，语义是"用出厂种子"，不再是"空名单"；
    用户真要清空，config 里会是一个合法的 `[]`（那时 GET 就返回空）。"""
    monkeypatch.delitem(app.CFG, "term_blacklist", raising=False)
    monkeypatch.delitem(app.CFG, "term_whitelist", raising=False)

    body = _client().get("/api/blacklist").get_json()

    assert body["ok"] is True
    assert body["custom"] == app._TERM_BLACKLIST_BUILTIN, body
    assert body["exempt"] == app._TERM_BLACKLIST_EXEMPT, body
    assert body["group"], body


# ---------------- 删首页图：其余拦口 ----------------

def test_delete_cover_refuses_path_outside_root(lib_env, tmp_path, monkeypatch):
    outside = tmp_path / "库外.zip"
    outside.write_bytes(b"PK\x03\x04")
    monkeypatch.setattr(app, "find_work", lambda g, k: {
        "path": str(outside), "kind": "archive", "page_files": [{}, {}]})

    r = _client().post("/api/delete-cover", json={"group": "g", "work": "w"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert outside.read_bytes() == b"PK\x03\x04", "库外文件被改写了"


def test_delete_cover_refuses_rar_work(lib_env, tmp_path, monkeypatch):
    """`.rar/.cbr` 无法在压缩包层面重写 → 必须 400 而不是去当 zip 打开。"""
    p = tmp_path / "lib" / "社团A" / "[社团A] 作品.rar"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"Rar!\x1a\x07\x00")
    monkeypatch.setattr(app, "find_work", lambda g, k: {
        "path": str(p), "kind": "archive", "page_files": [{}, {}],
        "cover": ("rar", str(p), "001.jpg")})

    r = _client().post("/api/delete-cover", json={"group": "社团A", "work": "[社团A] 作品"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "仅支持 .zip/.cbz" in body["message"], body     # 3.7.124 文案收紧：只剩压缩包后按扩展名判
    assert p.read_bytes() == b"Rar!\x1a\x07\x00", "rar 文件被动过"


def test_delete_cover_rejects_work_without_cover(lib_env, tmp_path, monkeypatch):
    """封面缺失 / 封面是视频页 → 400 并说清"未找到可删除的封面"。"""
    p = tmp_path / "lib" / "社团A" / "[社团A] 视频.zip"
    _zip(p, pages=2)
    monkeypatch.setattr(app, "find_work", lambda g, k: {
        "path": str(p), "kind": "archive", "page_files": [{}, {}], "cover": None})

    r = _client().post("/api/delete-cover", json={"group": "社团A", "work": "[社团A] 视频"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "未找到可删除的封面" in body["message"], body


def test_rewrite_drops_open_handle_case_insensitively(lib_env, tmp_path):
    """重写前必须先丢开这个包的句柄（大小写不同也是同一个文件），否则 Windows 上换不掉。"""
    p = _zip(lib_env / "社团A" / "[社团A] 三页.zip", pages=3)
    key = os.path.abspath(str(p))
    app._archive_handles.clear()
    app._archive_handles[key.upper()] = (object(), 1)     # 大写别名
    try:
        err, status = rm._rewrite_zip_without_entry(str(p), "001.jpg")
    finally:
        app._archive_handles.clear()

    assert (err, status) == ("", 0), (err, status)
    with zipfile.ZipFile(str(p)) as z:
        assert "001.jpg" not in z.namelist()


# ---------------- 画师改名：ok 字段与 DB key 跟随 ----------------

def test_artist_rename_failure_receipts_are_false(lib_env):
    """三条校验失败都必须 ok=False（否则前端把"没改成"当成功）。"""
    c = _client()
    for payload in ({"to": "新"}, {"from": "旧"}, {"from": "旧", "to": app.INBOX_GROUP}):
        body = c.post("/api/artist/rename", json=payload).get_json()
        assert body["ok"] is False, (payload, body)


def test_artist_rename_same_name_keeps_ok_true(lib_env):
    body = _client().post("/api/artist/rename",
                          json={"from": "画师甲", "to": "画师甲"}).get_json()
    assert body["ok"] is True and body["merged"] is False, body


def test_artist_rename_invalidates_index_and_moves_key(lib_env):
    """改名后：扫描索引必须作废（文件名全变了），DB 里的作品 key 跟着新名走。"""
    _zip(lib_env / "社团A" / "[社团A (画师旧)] 某作品.zip")
    _scan(lib_env)
    app.state.index_loaded = True

    r = _client().post("/api/artist/rename", json={"from": "画师旧", "to": "画师新"})

    assert r.get_json()["ok"] is True, r.get_json()
    assert app.state.index_loaded is False, "索引没作废，下轮扫描还拿旧路径"
    con = app.meta._connect()
    keys = [row[0] for row in con.execute("SELECT key FROM works")]
    assert any("画师新" in k for k in keys), keys
    assert not any("画师旧" in k for k in keys), keys


def test_set_cover_validation_is_false_ok(lib_env):
    body = _client().post("/api/set-cover", json={"scope": "bad"}).get_json()
    assert body["ok"] is False, body


def test_clear_cover_validation_is_false_ok(lib_env):
    body = _client().post("/api/clear-cover", json={"scope": "circle"}).get_json()
    assert body["ok"] is False, body


def test_rewrite_really_drops_the_handle(lib_env):
    """重写前必须把这个包的句柄从表里摘掉（大小写不同也算同一个）。"""
    p = _zip(lib_env / "社团A" / "[社团A] 四页.zip", pages=4)
    key = os.path.abspath(str(p))
    app._archive_handles.clear()
    app._archive_handles[key.upper()] = (object(), 1)
    try:
        rm._rewrite_zip_without_entry(str(p), "001.jpg")
        assert key.upper() not in app._archive_handles, "句柄没摘掉，Windows 上换不掉原包"
    finally:
        app._archive_handles.clear()
