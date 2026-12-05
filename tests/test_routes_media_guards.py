# -*- coding: utf-8 -*-
"""媒体端点（页面 / 封面 / 音频）的 HTTP 语义。

来由：`routes/media.py` 首次进变异测试，**67 个变异体只杀死 15 个（22%）**。它是阅读器
和封面的唯一入口，错了就是"图打不开/白屏/视频拖不动"，而这类故障只在手机上才被发现。

存活点集中在三处：
1. **回执的 `ok` 值**：`{"ok": False}` 翻成 True，前端把 404 当成功渲染（空白页）；
2. **索引与类型闸门**：音频 `n` 越界、`kind == "archive"` 走错分支、页不存在却继续读；
3. **`send_file` 的参数**：`conditional=True` 被去掉 → 断点续传/Range 失效（视频拖不动
   进度条、大图每次全量重传），`etag` 被去掉 → 304 协商失效。
"""
import io
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import media as rm  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"fake-jpg-body" * 8
_ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(app, "SAFE_IMAGES", False, raising=False)
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _zip(path, pages=3):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_ZIP_DATE_TIME),
                       JPG + bytes([i]))
    return path


def _client():
    return app.app.test_client()


def _scan():
    app.get_library(force=True)


def _qs(group, work, n=None):
    q = "group=%s&work=%s" % (group, work)
    return q + ("&n=%s" % n if n is not None else "")


# ---------------- /api/pages ----------------

def test_pages_unknown_work_is_404(lib_env):
    r = _client().get("/api/pages?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_pages_reports_work_without_pages(lib_env, monkeypatch):
    monkeypatch.setattr(app, "find_work",
                        lambda g, w: {"name": "空", "personal": "", "tags": [],
                                      "page_files": [], "kind": "archive", "path": "x"})

    r = _client().get("/api/pages?group=g&work=w")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "没有可浏览的页面" in body["message"], body


def test_pages_returns_meta(lib_env):
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=3)
    _scan()

    body = _client().get("/api/pages?" + _qs("社团A", "[社团A] 作品")).get_json()

    assert body["ok"] is True and body["total"] == 3, body
    assert body["kinds"] == ["image", "image", "image"], body["kinds"]
    assert body["ver"], "缺少缓存键 ver"
    for k in ("name", "personal", "low", "tags"):
        assert k in body, body


# ---------------- /audio ----------------

def test_audio_unknown_work_is_404(lib_env):
    r = _client().get("/audio?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


@pytest.mark.parametrize("n", ["5", "-1", "不是数字"])
def test_audio_index_out_of_range_is_404(lib_env, monkeypatch, n):
    """索引越界 / 非数字都必须 404，不能去索引列表拿到越界元素。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: {"name": "音声", "path": "x",
                                                        "kind": "folder"})
    monkeypatch.setattr(app, "_work_audio_entries",
                        lambda w: [("loc", "a.mp3", 10)])

    r = _client().get("/audio?group=g&work=w&n=" + n)

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "音频轨不存在" in body["message"], body


def test_audio_archive_read_failure_is_500(lib_env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: {"name": "音声", "path": "D:/lib/a.zip",
                                                        "kind": "archive"})
    monkeypatch.setattr(app, "_work_audio_entries", lambda w: [("loc", "a.mp3", 10)])
    monkeypatch.setattr(app, "_archive_read", lambda p, loc: b"")

    r = _client().get("/audio?group=g&work=w&n=0")

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "音频读取失败" in body["message"], body


# ---------------- /page ----------------

def test_page_unknown_work_is_404(lib_env):
    r = _client().get("/page?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


@pytest.mark.parametrize("n", ["99", "-1", "坏参数"])
def test_page_missing_page_is_404(lib_env, n):
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", n))

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "页面不存在" in body["message"], body


def test_page_serves_bytes_with_etag(lib_env):
    """压缩包页走字节响应：必须有 ETag（键含作品版本号）与缓存头。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0))

    assert r.status_code == 200, r.status_code
    assert r.headers["X-Img-Mode"] == "orig", dict(r.headers)
    assert "max-age=3600" in r.headers["Cache-Control"], dict(r.headers)
    assert r.headers.get("ETag", "").startswith('"pg-'), r.headers.get("ETag")


def test_page_supports_range_requests(lib_env):
    """`conditional=True` 被去掉 → Range 请求退回 200 全量（视频拖不动进度条）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0),
                      headers={"Range": "bytes=0-3"})

    assert r.status_code == 206, r.status_code
    assert len(r.data) == 4, r.data


def test_page_safe_images_mode_serves_placeholder(lib_env, monkeypatch):
    """`--safe-images` 开着时一律回占位图（固定 ETag，可 304）。"""
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)

    r = _client().get("/page?" + _qs("社团A", "任意", 0))

    assert r.status_code == 200, r.status_code
    assert "safe-placeholder" in r.headers.get("ETag", ""), r.headers.get("ETag")


def test_page_low_bandwidth_marks_mode(lib_env, monkeypatch):
    """远程低带宽：转码成功时 X-Img-Mode 必须是 low，且带自己的 ETag。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    monkeypatch.setattr(app, "client_wants_low", lambda: True)
    monkeypatch.setattr(app, "lowres_image",
                        lambda data, name, seed: (b"\xff\xd8\xfflow", "image/jpeg"))

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0))

    assert r.status_code == 200, r.status_code
    assert r.headers["X-Img-Mode"] == "low", dict(r.headers)
    assert r.headers.get("ETag", "").startswith('"low-'), r.headers.get("ETag")


def test_page_low_bandwidth_falls_back_when_transcode_fails(lib_env, monkeypatch):
    """转码不可用（返回 None）→ 回退原图，不能 500 也不能空白。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    monkeypatch.setattr(app, "client_wants_low", lambda: True)
    monkeypatch.setattr(app, "lowres_image", lambda data, name, seed: None)

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0))

    assert r.status_code == 200 and r.headers["X-Img-Mode"] == "orig", dict(r.headers)


# ---------------- /cover ----------------

def test_cover_missing_is_404(lib_env):
    r = _client().get("/cover?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_cover_serves_bytes_with_version_etag(lib_env):
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/cover?" + _qs("社团A", "[社团A] 作品"))

    assert r.status_code == 200 and r.data.startswith(b"\xff\xd8\xff"), r.data[:8]
    assert r.headers.get("ETag", "").startswith('"cv-'), r.headers.get("ETag")
    assert "max-age=3600" in r.headers["Cache-Control"], dict(r.headers)


def test_cover_safe_images_mode(lib_env, monkeypatch):
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)

    r = _client().get("/cover?" + _qs("社团A", "任意"))

    assert r.status_code == 200 and "safe-placeholder" in r.headers.get("ETag", "")


# ---------------- ROUTES ----------------

def test_routes_are_read_only(lib_env):
    """媒体端点只读，整段请求期不持扫描锁（持锁会让翻页卡住扫描）。

    3.9.12 新增的 `/api/reader/close`（退出阅读撒手压缩包句柄）同样登记为只读：
    它只关进程内句柄、顺带推一把延后替换，不写任何数据表。
    """
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rm.ROUTES}

    assert set(flags.values()) == {False}, flags
    assert ("post", "/api/reader/close") in flags
    assert len(flags) == 7, flags


# ---------------- /api/open ----------------

def test_open_without_body_returns_json(lib_env):
    r = _client().post("/api/open")

    body = r.get_json()
    assert body is not None and body["ok"] is False, body
    assert r.status_code in (400, 404), (r.status_code, body)


def test_open_unknown_work_is_404(lib_env):
    r = _client().post("/api/open", json={"group": "没有", "work": "没有"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_open_refuses_path_outside_root(lib_env, tmp_path, monkeypatch):
    """作品的 path 被伪造到库外 → 400，绝不能拿它去调用系统打开。"""
    outside = tmp_path / "库外.zip"
    outside.write_bytes(b"x")
    called = []
    monkeypatch.setattr(app, "find_work", lambda g, w: {"path": str(outside)})
    monkeypatch.setattr(app, "open_work_image",
                        lambda w: called.append("image") or (True, "ok"))

    r = _client().post("/api/open", json={"group": "g", "work": "w"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert called == [], "库外路径还被拿去做系统打开"


def test_open_dispatches_by_target(lib_env, monkeypatch):
    """target=folder 开目录、默认开图 —— 两个分支不能搞反。"""
    inside = lib_env / "社团A" / "作品.zip"
    inside.parent.mkdir(parents=True)
    inside.write_bytes(b"PK\x03\x04")
    calls = []
    monkeypatch.setattr(app, "find_work", lambda g, w: {"path": str(inside)})
    monkeypatch.setattr(app, "open_work_folder", lambda w: calls.append("folder") or (True, "ok"))
    monkeypatch.setattr(app, "open_work_image", lambda w: calls.append("image") or (True, "ok"))

    _client().post("/api/open", json={"group": "社团A", "work": "作品", "target": "folder"})
    _client().post("/api/open", json={"group": "社团A", "work": "作品"})

    assert calls == ["folder", "image"], calls


# ---------------- /api/audio/manifest ----------------

def test_audio_manifest_unknown_work_is_404(lib_env):
    r = _client().get("/api/audio/manifest?group=没有&work=没有")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_audio_manifest_lists_tracks(lib_env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: {"name": "音声"})
    monkeypatch.setattr(app, "_work_audio_entries",
                        lambda w: [("loc", "01.mp3", 11), ("loc", "02.mp3", 22)])
    monkeypatch.setattr(app, "_audio_lrc_for", lambda w, n: [] if n == "01.mp3" else [{"t": 1}])

    body = _client().get("/api/audio/manifest?group=g&work=w").get_json()

    assert body["ok"] is True and body["total"] == 2, body
    assert [t["name"] for t in body["tracks"]] == ["01.mp3", "02.mp3"], body
    assert body["tracks"][1]["lrc"] == [{"t": 1}], body


def test_audio_cache_failure_is_500(lib_env, monkeypatch):
    """解压出的音频写临时缓存失败 → 500（不能撒谎说放得出）。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: {"name": "音声", "path": "D:/lib/a.zip",
                                                        "kind": "archive"})
    monkeypatch.setattr(app, "_work_audio_entries", lambda w: [("loc", "01.mp3", 3)])
    monkeypatch.setattr(app, "_archive_read", lambda p, loc: b"ID3")
    monkeypatch.setattr(app, "_video_tmp_file", lambda *a, **k: None)

    r = _client().get("/audio?group=g&work=w&n=0")

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "音频缓存失败" in body["message"], body


# ---------------- 条件请求：304 协商 ----------------

def test_cover_supports_if_none_match(lib_env):
    """`conditional=True` 被去掉 → 带 If-None-Match 也返回 200 全量（每次重传封面）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    c = _client()
    first = c.get("/cover?" + _qs("社团A", "[社团A] 作品"))
    etag = first.headers["ETag"]

    again = c.get("/cover?" + _qs("社团A", "[社团A] 作品"),
                  headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


def test_page_supports_if_none_match(lib_env):
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    c = _client()
    first = c.get("/page?" + _qs("社团A", "[社团A] 作品", 0))
    etag = first.headers["ETag"]

    again = c.get("/page?" + _qs("社团A", "[社团A] 作品", 0),
                  headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


# ---------------- 条件请求：Range 断点续传 ----------------

def test_safe_placeholder_supports_conditional(lib_env, monkeypatch):
    """占位图固定 ETag 的意义就在于能 304；conditional 去掉后每次重传。"""
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)
    c = _client()
    first = c.get("/page?" + _qs("社团A", "任意", 0))
    etag = first.headers["ETag"]

    again = c.get("/page?" + _qs("社团A", "任意", 0), headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


def test_page_safe_images_default_is_off(lib_env, monkeypatch):
    """`getattr(h(), "SAFE_IMAGES", False)` 的默认值必须是 False：
    属性缺失时当 True，所有页面都变占位图。"""
    monkeypatch.delattr(app, "SAFE_IMAGES", raising=False)
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0))

    assert r.headers["X-Img-Mode"] == "orig", dict(r.headers)
    assert r.headers.get("ETag", "").startswith('"pg-'), r.headers.get("ETag")


def test_cover_read_failure_is_404(lib_env, monkeypatch):
    """有封面字段但读不出来（包被删/换过）→ 404 + ok=False，不能回 200 空图。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: {"name": "x", "cover": "a.jpg",
                                                        "path": "D:/lib/x.zip"})
    monkeypatch.setattr(app, "cover_payload", lambda w: ("bytes", None, "image/jpeg"))

    r = _client().get("/cover?group=g&work=w")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "封面读取失败" in body["message"], body


def test_low_bandwidth_supports_if_none_match(lib_env, monkeypatch):
    """低带宽转码图也有 ETag，带上 If-None-Match 必须 304（否则 Tailscale 上每次全量传）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    monkeypatch.setattr(app, "client_wants_low", lambda: True)
    monkeypatch.setattr(app, "lowres_image",
                        lambda data, name, seed: (b"\xff\xd8\xfflow", "image/jpeg"))
    c = _client()
    first = c.get("/page?" + _qs("社团A", "[社团A] 作品", 0))
    etag = first.headers["ETag"]

    again = c.get("/page?" + _qs("社团A", "[社团A] 作品", 0),
                  headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


def test_low_bandwidth_seed_points_at_source(lib_env, monkeypatch):
    """转码缓存键的种子必须来自**这一页的源**（`p`/`z`/`r` 回退链）。

    回退链写成 `and` 时 src 变成 None，种子退化为 abspath("None")：
    整个包里所有页共用一个缓存键，翻页全是同一张图。
    """
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    seen = []
    monkeypatch.setattr(app, "client_wants_low", lambda: True)

    def fake_low(data, name, seed):
        seen.append((name, seed))
        return b"\xff\xd8\xfflow", "image/jpeg"

    monkeypatch.setattr(app, "lowres_image", fake_low)

    _client().get("/page?" + _qs("社团A", "[社团A] 作品", 0))

    assert seen, "低带宽分支没走到"
    assert "[社团A] 作品.zip" in seen[0][1], seen
    assert "001.jpg" in seen[0][1], seen


# ---------------- 开关缺省值 ----------------

def test_missing_safe_images_attr_means_off(lib_env, monkeypatch):
    """`getattr(h(), "SAFE_IMAGES", False)` 的默认值必须是 **False**：
    属性不存在时若当 True，所有封面都会变成占位图。"""
    monkeypatch.delattr(app, "SAFE_IMAGES", raising=False)
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()

    r = _client().get("/cover?" + _qs("社团A", "[社团A] 作品"))

    assert r.headers.get("ETag", "").startswith('"cv-'), r.headers.get("ETag")


def test_pages_marks_audio_work(lib_env, monkeypatch):
    """音声作品要在 /api/pages 回执里带 audio 标记（APP 据此显示播放器入口）。"""
    _zip(lib_env / "社团A" / "[社团A] 作品.zip", pages=2)
    _scan()
    monkeypatch.setattr(app, "_work_audio_entries", lambda w: [("l", "01.mp3", 3)])

    body = _client().get("/api/pages?" + _qs("社团A", "[社团A] 作品")).get_json()

    assert body.get("audio") is True, body
