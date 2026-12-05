# -*- coding: utf-8 -*-
"""admin 端点（上传 / 备份 / 导出 / 配置）的 HTTP 语义。

来由：`routes/admin.py` 首次进变异测试，**91 个变异体只杀死 5 个（5%）**——又一个
"路由层零判据"的重灾区。它管的是上传落盘、备份恢复、原包下载、配置改写、令牌轮换，
每一样错了都不是刷新一下能好的：

- `api_upload_chunk` 的 `upload_id` 正则：去掉校验就能用 `../` 把分块写到上传目录之外；
- `api_app_release_download` 的文件名白名单：`/`、`..`、非 `.apk` 都必须拒；
- `api_backup_restore`："恢复成功但重扫失败"**不能**说成完全成功（库内容还是旧的）；
- `api_config_post` 的 root 校验：指向不存在的目录会让面板下次启动扫空。
"""
import io
import json
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import admin as ra  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    upload = tmp_path / "upload"
    releases = tmp_path / "releases"
    releases.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(app, "UPLOAD_TMP", str(upload), raising=False)
    monkeypatch.setattr(app, "APP_RELEASES_DIR", str(releases), raising=False)
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    yield {"root": root, "upload": upload, "releases": releases, "tmp": tmp_path}
    app.state.index_keys.clear()


def _client():
    return app.app.test_client()


# ---------------- 导入：上传落盘那条路 ----------------

def _stub_import(monkeypatch):
    """接住导入管线，记录 (filename, rel) —— 真跑会动文库文件。"""
    seen = {}

    def fake(entries):
        seen["entries"] = [(e[0].filename, e[1]) for e in entries]
        return app.jsonify({"ok": True, "imported": len(entries)})

    monkeypatch.setattr(app, "_import_process", fake)
    return seen


def test_import_requires_files(env, monkeypatch):
    """没有文件必须 400 —— 否则会拿空列表去跑一遍导入还回"成功"。"""
    _stub_import(monkeypatch)

    r = _client().post("/api/import", data={}, content_type="multipart/form-data")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "未收到文件" in body["message"], body


def test_import_uses_paths_when_counts_match(env, monkeypatch):
    """前端给了同数量的 paths 时，**相对路径必须按 paths 走**（目录结构靠它保留）。"""
    seen = _stub_import(monkeypatch)

    r = _client().post("/api/import", data={
        "files": (io.BytesIO(b"PK\x03\x04"), "作品.zip"),
        "paths": "社团A/子目录/作品.zip",
    }, content_type="multipart/form-data")

    assert r.status_code == 200, r.status_code
    assert seen["entries"] == [("作品.zip", "社团A/子目录/作品.zip")], seen


def test_import_falls_back_to_filename_without_paths(env, monkeypatch):
    """旧前端不带 paths：相对路径回退成文件名，不能变成空串。"""
    seen = _stub_import(monkeypatch)

    _client().post("/api/import", data={
        "files": (io.BytesIO(b"PK\x03\x04"), "作品.zip"),
    }, content_type="multipart/form-data")

    assert seen["entries"] == [("作品.zip", "作品.zip")], seen


def test_import_works_when_tmp_dir_already_exists(env, monkeypatch):
    """上传临时目录在启动清理后**已经存在**是常态（第二次导入就是）——不能抛。"""
    env["upload"].mkdir(parents=True)
    seen = _stub_import(monkeypatch)

    r = _client().post("/api/import", data={
        "files": (io.BytesIO(b"PK\x03\x04"), "作品.zip"),
    }, content_type="multipart/form-data")

    assert r.status_code == 200 and seen["entries"], (r.status_code, seen)


# ---------------- 一键重启 ----------------

def test_restart_noop_when_code_is_fresh(env, monkeypatch):
    monkeypatch.setattr(app, "_panel_needs_restart", lambda: False)

    body = _client().post("/api/panel/restart").get_json()

    assert body["ok"] is True and "无需重启" in body["message"], body


def test_restart_refuses_when_fresh_code_broken(env, monkeypatch):
    """新代码自检不过 → 500 且 ok=False（不能重启到一个起不来的版本）。"""
    monkeypatch.setattr(app, "_panel_needs_restart", lambda: True)
    monkeypatch.setattr(app, "_validate_fresh_code", lambda: (False, "语法错误"))
    called = []
    monkeypatch.setattr(app, "_schedule_exec", lambda d: called.append(d))

    r = _client().post("/api/panel/restart")

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "自检失败" in body["message"], body
    assert called == [], "自检失败还去重启了"


def test_restart_schedules_when_ok(env, monkeypatch):
    monkeypatch.setattr(app, "_panel_needs_restart", lambda: True)
    monkeypatch.setattr(app, "_validate_fresh_code", lambda: (True, ""))
    called = []
    monkeypatch.setattr(app, "_schedule_exec", lambda d: called.append(d))

    body = _client().post("/api/panel/restart").get_json()

    assert body["ok"] is True and called == [0.8], (body, called)


# ---------------- 分块上传：参数校验是第一道闸 ----------------

@pytest.mark.parametrize("uid,fid,idx", [
    ("", "0", "0"),                  # 空
    ("ab", "0", "0"),                # 太短（<4）
    ("../跳出", "0", "0"),            # 路径穿越
    ("a/b/c", "0", "0"),             # 带分隔符
    ("abcd", "x", "0"),              # fid 非数字
    ("abcd", "0", "y"),              # idx 非数字
])
def test_upload_chunk_rejects_bad_params(env, uid, fid, idx):
    """`upload_id` 会直接拼进路径：不校验就能用 `../` 把分块写出去。"""
    r = _client().post("/api/upload-chunk?upload_id=%s&fid=%s&idx=%s" % (uid, fid, idx),
                       data=b"chunk")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "参数非法" in body["message"], body


def test_upload_chunk_writes_part_file(env):
    r = _client().post("/api/upload-chunk?upload_id=abcd1234&fid=1&idx=2", data=b"hello")

    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and body["received"] == 5, body
    part = env["upload"] / "abcd1234" / "0001_000002.part"
    assert part.is_file() and part.read_bytes() == b"hello", sorted(
        str(p) for p in (env["upload"]).rglob("*"))


def test_upload_chunk_accepts_second_chunk_of_same_session(env):
    """同一个 upload_id 的第二块是常态（会话目录已存在）——不能抛。"""
    c = _client()

    first = c.post("/api/upload-chunk?upload_id=abcd1234&fid=0&idx=0", data=b"a")
    second = c.post("/api/upload-chunk?upload_id=abcd1234&fid=0&idx=1", data=b"b")

    assert first.status_code == 200, first.status_code
    assert second.status_code == 200 and second.get_json()["ok"] is True, second.get_json()


# ---------------- 分块收尾 ----------------

@pytest.mark.parametrize("payload", [
    {},
    {"upload_id": "ab", "files": []},
    {"upload_id": "不存在的会话", "files": []},
    {"upload_id": "abcd1234", "files": "不是数组"},
])
def test_upload_commit_rejects_bad_session(env, payload):
    r = _client().post("/api/upload-commit", json=payload)

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_upload_commit_reports_missing_chunk(env):
    """缺块要指出"第几块"，而不是默默拼出半个文件。"""
    d = env["upload"] / "abcd1234"
    d.mkdir(parents=True)
    (d / "0000_000000.part").write_bytes(b"0123456789")

    r = _client().post("/api/upload-commit", json={
        "upload_id": "abcd1234",
        "files": [{"name": "作品.zip", "chunks": 2}]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少第 2 块" in body["message"], body


def test_upload_commit_merges_and_cleans(env, monkeypatch):
    """成功路径：分块按序拼好、交给导入管线、会话目录被清掉。"""
    d = env["upload"] / "abcd1234"
    d.mkdir(parents=True)
    (d / "0000_000000.part").write_bytes(b"AAA")
    (d / "0000_000001.part").write_bytes(b"BBB")
    seen = {}
    monkeypatch.setattr(app, "_import_process", lambda entries: (
        seen.setdefault("entries", [(e[0].filename, e[1]) for e in entries]),
        app.jsonify({"ok": True, "imported": 1}))[1])

    body = _client().post("/api/upload-commit", json={
        "upload_id": "abcd1234",
        "files": [{"name": "作品.zip", "chunks": 2}]}).get_json()

    assert body["ok"] is True, body
    assert seen["entries"] == [("作品.zip", "作品.zip")], seen
    assert not d.exists(), "会话目录没清理（分块会一直堆着）"


def test_upload_commit_keeps_rel_path(env, monkeypatch):
    """前端给了 rel（目录结构）就用它，不能退回文件名。"""
    d = env["upload"] / "abcd1234"
    d.mkdir(parents=True)
    (d / "0000_000000.part").write_bytes(b"AAA")
    seen = {}
    monkeypatch.setattr(app, "_import_process", lambda entries: (
        seen.setdefault("entries", [(e[0].filename, e[1]) for e in entries]),
        app.jsonify({"ok": True}))[1])

    _client().post("/api/upload-commit", json={
        "upload_id": "abcd1234",
        "files": [{"name": "作品.zip", "rel": "社团A/作品.zip", "chunks": 1}]})

    assert seen["entries"] == [("作品.zip", "社团A/作品.zip")], seen


def test_upload_commit_requires_name(env):
    d = env["upload"] / "abcd1234"
    d.mkdir(parents=True)

    r = _client().post("/api/upload-commit", json={"upload_id": "abcd1234",
                                                   "files": [{"chunks": 1}]})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "须含 name" in body["message"], body


def test_upload_commit_without_body_returns_json(env):
    """没有 body 也要回 `{"ok": false}`，不能抛 415 的 HTML 错误页。"""
    r = _client().post("/api/upload-commit")

    body = r.get_json()
    assert r.status_code == 400 and body is not None and body["ok"] is False, (
        r.status_code, r.data[:80])


def test_upload_commit_survives_cleanup_failure(env, monkeypatch):
    """会话目录清不掉（Windows 句柄占用）时，导入结果仍然照常回；
    清理是收尾工作，失败不能把已经成功的导入变成 500。"""
    d = env["upload"] / "abcd1234"
    d.mkdir(parents=True)
    (d / "0000_000000.part").write_bytes(b"AAA")
    monkeypatch.setattr(app, "_import_process", lambda entries: app.jsonify({"ok": True}))

    def fake_rmtree(path, ignore_errors=False, **k):
        if not ignore_errors:                   # 真实 rmtree：目录被占用时抛 OSError
            raise OSError("目录被占用")

    monkeypatch.setattr(ra.shutil, "rmtree", fake_rmtree)

    r = _client().post("/api/upload-commit", json={
        "upload_id": "abcd1234", "files": [{"name": "作品.zip", "chunks": 1}]})

    assert r.status_code == 200 and r.get_json()["ok"] is True, (r.status_code, r.data[:120])


# ---------------- 备份 ----------------

def test_backup_list_passthrough(env, monkeypatch):
    monkeypatch.setattr(app.meta, "backup_list", lambda: [{"file": "a.db"}])

    body = _client().get("/api/backup/list").get_json()

    assert body["ok"] is True and body["backups"] == [{"file": "a.db"}], body


def test_backup_restore_failure_is_400(env, monkeypatch):
    monkeypatch.setattr(app.meta, "backup_restore", lambda f: (False, "文件不存在"))

    r = _client().post("/api/backup/restore", json={"file": "没有.db"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_backup_restore_reports_rescan_failure(env, monkeypatch):
    """恢复成功但重扫失败 → 必须**如实说**"库内容可能未刷新"，不能只说成功。"""
    monkeypatch.setattr(app.meta, "backup_restore", lambda f: (True, "已恢复"))

    def boom(*a, **k):
        raise RuntimeError("扫描起不来")

    monkeypatch.setattr(app, "get_library", boom)

    body = _client().post("/api/backup/restore", json={"file": "a.db"}).get_json()

    assert body["ok"] is True, body
    assert "重扫失败" in body["message"], body


def test_backup_restore_rescans_on_success(env, monkeypatch):
    """恢复成功后：必须**强制**重扫（force=True），且把 known 表标脏。"""
    seen = {}

    def fake_restore(f):
        seen["file"] = f
        return True, "已恢复"

    monkeypatch.setattr(app.meta, "backup_restore", fake_restore)
    monkeypatch.setattr(app, "get_library",
                        lambda force=False: seen.setdefault("force", force) and {"groups": []})
    app.state.known["ready"] = True

    body = _client().post("/api/backup/restore", json={"file": "a.db"}).get_json()

    assert body["ok"] is True and "已强制重扫" in body["message"], body
    assert seen["file"] == "a.db", seen
    assert seen["force"] is True, "用了缓存重扫（force=False），库内容还是旧的"
    assert app.state.known["ready"] is False, "known 表没标脏，别名/解散会沿用快照前的"


def test_backup_restore_without_body_returns_json(env, monkeypatch):
    """没有 body 也要回 JSON 400，不能变成 415 的 HTML 页。"""
    monkeypatch.setattr(app.meta, "backup_restore", lambda f: (False, "文件不存在"))

    r = _client().post("/api/backup/restore")

    body = r.get_json()
    assert r.status_code == 400 and body is not None and body["ok"] is False, (
        r.status_code, r.data[:80])


def test_backup_export_sets_attachment(env, monkeypatch):
    """导出必须带附件头，且中文**原样**输出（不是 \\uXXXX 转义）。"""
    monkeypatch.setattr(app.meta, "export_json", lambda: {"社团": "画师甲"})

    r = _client().get("/api/backup/export")

    assert r.status_code == 200, r.status_code
    assert "attachment" in r.headers["Content-Disposition"], dict(r.headers)
    text = r.data.decode("utf-8")
    assert json.loads(text) == {"社团": "画师甲"}
    assert "画师甲" in text, text[:120]


# ---------------- 导出清单 / 原包 ----------------

def test_export_manifest_unknown_work_is_404(env):
    r = _client().get("/api/export/manifest?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_export_manifest_shape(env, tmp_path, monkeypatch):
    p = env["root"] / "社团A" / "[社团A] 作品.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"PK\x03\x04" + b"x" * 20)
    monkeypatch.setattr(app, "find_work", lambda g, w: {
        "name": "作品", "path": str(p), "kind": "archive", "mtime": 1.0, "pages": 3,
        "circle": "社团A", "bare": "", "tags": [("tag", "乙")], "personals": ["甲"]})
    monkeypatch.setattr(app, "_work_authors", lambda w: ["甲"])

    body = _client().get("/api/export/manifest?group=社团A&work=作品").get_json()

    assert body["ok"] is True and body["downloadable"] is True, body
    assert body["size"] == os.path.getsize(str(p)), body
    assert body["file"] == "[社团A] 作品.zip", body


def test_export_file_unknown_work_is_404(env):
    r = _client().get("/api/export/file?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_export_file_downloads_archive(env):
    """原包下载：附件头 + 支持 Range（断点续传靠 conditional=True）。"""
    payload = b"PK\x03\x04payload-0123456789"
    p = env["root"] / "社团A" / "作品.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(payload)
    app.get_library(force=True)
    w = app.find_work("社团A", "作品")
    assert w is not None, "作品没被扫进来"
    c = _client()

    r = c.get("/api/export/file?group=社团A&work=作品")

    assert r.status_code == 200 and r.data == payload, r.status_code
    assert "attachment" in r.headers["Content-Disposition"], dict(r.headers)

    part = c.get("/api/export/file?group=社团A&work=作品", headers={"Range": "bytes=0-3"})
    assert part.status_code == 206, part.status_code
    assert part.data == payload[:4], part.data


# ---------------- APK 版本与下载 ----------------

def test_app_version_empty_dir(env):
    body = _client().get("/api/app-version").get_json()

    assert body["ok"] is True and body["latest"] is None, body


def test_app_version_picks_highest_code(env):
    d = env["releases"]
    (d / "Index-3.7.100-vc26110101.apk").write_bytes(b"old")
    (d / "Index-3.7.114-vc26110102.apk").write_bytes(b"new")
    (d / "说明.txt").write_text("不是包", encoding="utf-8")

    body = _client().get("/api/app-version").get_json()

    assert body["latest"]["versionName"] == "3.7.114", body
    assert body["latest"]["versionCode"] == 26110102, body


@pytest.mark.parametrize("name", ["a/b.apk", "app.txt", "x.APK.bak"])
def test_app_release_download_rejects_bad_names(env, name):
    """文件名白名单：带 `/`、非 `.apk` 一律 400（否则就是任意文件读取）。
    必须是 **400**，不是"文件找不到"的 404 —— 404 说明请求已经交给静态发送了。"""
    r = _client().get("/app-releases/" + name)

    assert r.status_code == 400, (name, r.status_code)
    assert r.get_json()["ok"] is False, r.get_json()


def test_app_release_download_rejects_parent_ref(env):
    r = _client().get("/app-releases/..%2Fsecret.apk")

    assert r.status_code == 400, r.status_code
    assert r.get_json()["ok"] is False, r.get_json()


def test_app_release_download_serves_apk(env):
    (env["releases"] / "Index-3.7.114-vc1.apk").write_bytes(b"PK\x03\x04apk")

    r = _client().get("/app-releases/Index-3.7.114-vc1.apk")

    assert r.status_code == 200 and r.data == b"PK\x03\x04apk", r.status_code
    assert "attachment" in r.headers["Content-Disposition"], dict(r.headers)


# ---------------- 配置写入 ----------------

def test_config_rejects_missing_root(env):
    r = _client().post("/api/config", json={"root": str(env["tmp"] / "不存在的目录")})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "目录不存在" in body["message"], body


def test_config_applies_name_and_port(env):
    r = _client().post("/api/config", json={"name": "  我的文库  ", "port": 9000,
                                            "root": str(env["root"])})

    assert r.status_code == 200, r.status_code
    assert app.CFG["name"] == "我的文库", app.CFG["name"]
    assert app.CFG["port"] == 9000, app.CFG["port"]


def test_config_json_without_body_keeps_working(env):
    """无 body 的配置提交按"什么都没改"处理，不能 500。"""
    r = _client().post("/api/config")

    assert r.status_code == 200 and r.get_json()["ok"] is not False, r.get_json()


def test_config_touch_fires_when_root_changes(env, monkeypatch):
    """反过来：改了文库根就该触发重扫（提前返回的条件不能恒真）。"""
    touched = []
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: touched.append(1))

    _client().post("/api/config", json={"root": str(env["root"])})

    assert touched == [1], "改了文库根却没重扫"


def test_rotate_token_replaces_and_persists(env):
    old = app.CFG.get("token", "")
    body = _client().post("/api/config/rotate-token").get_json()

    assert body["ok"] is True, body
    assert body["token"].startswith("bks-") and body["token"] != old, body
    assert app.CFG["token"] == body["token"], "新令牌没写回配置"


# ---------------- ROUTES ----------------

def test_routes_mutating_flags(env):
    """逐条钉住 `is_mut`：只有会动文件/配置的端点持扫描锁。

    以前只抽了 6 条断言，剩下 7 条的 `False` 翻成 `True` 测试照样全绿——
    后果是只读端点（版本号、清单、APK 下载）也会整段请求期占着扫描锁。
    """
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in ra.ROUTES}

    assert flags == {
        ("post", "/api/panel/restart"): False,
        ("post", "/api/import"): True,
        ("post", "/api/upload-chunk"): False,
        ("post", "/api/upload-commit"): True,
        ("get", "/api/backup/list"): False,
        ("post", "/api/backup/restore"): True,
        ("get", "/api/backup/export"): False,
        ("get", "/api/export/manifest"): False,
        ("get", "/api/export/file"): False,
        ("get", "/api/app-version"): False,
        ("get", "/app-releases/<path:name>"): False,
        ("post", "/api/config"): True,
        ("post", "/api/config/rotate-token"): False,
    }, flags
