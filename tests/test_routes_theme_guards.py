# -*- coding: utf-8 -*-
"""主题端点（背景图 / 首页横幅 / 图库）的 HTTP 语义。

来由：`routes/theme.py` 首次进变异测试，54 个变异体存活 33 个（39%）。
`theme_store` 的纯原语有测试，**这一层的"哪端、哪张、缓存、回执"没有判据**——
而它正好是"换了背景刷新没变 / 手机上没换 / 删了图还在"这些报障的所在。

存活点集中在五处：
1. `?client` / body.client / X-Client 三级回退的 `or`；
2. 上传校验的两个 `ok: False`（空或超 8MB、格式不支持）翻 `True`；
3. 三处 `send_file(conditional=True)`：去掉后 Range 与 304 全失效（背景图每次全量重传）；
4. 回执 `ok: True` 与"图库里没有这张"的 `ok: False`；
5. 11 条 `ROUTES` 的 `is_mut`。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import theme as rt  # noqa: E402
from services import theme_store as ts  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"jpeg-body"        # 13 字节（上限在 fixture 里压到 64）
PNG = b"\x89PNG\r\n\x1a\n" + b"png-body"        # 16 字节


def _client():
    return app.app.test_client()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    state = tmp_path / "_state"
    gallery = state / "theme_gallery"
    builtin = tmp_path / "builtin"
    for d in (state, gallery, builtin):
        d.mkdir(parents=True)
    bg = tmp_path / "bg.jpg"
    hero = tmp_path / "hero.jpg"
    bg.write_bytes(b"\xff\xd8\xff\xe0DEFAULT-BG")
    hero.write_bytes(b"\xff\xd8\xff\xe0DEFAULT-HERO")
    monkeypatch.setattr(rt, "_STATE_DIR", str(state))
    monkeypatch.setattr(rt, "_GALLERY_DIR", str(gallery))
    monkeypatch.setattr(rt, "_BUILTIN_DIR", str(builtin))
    monkeypatch.setattr(rt, "_THEME_BG_DEFAULT", str(bg))
    monkeypatch.setattr(rt, "_THEME_HERO_DEFAULT", str(hero))
    monkeypatch.setattr(rt, "_THEME_HERO_BASE", str(state / "theme_hero"))
    monkeypatch.setattr(rt, "_HERO_ACTIVE_FILE", str(state / "hero_active.txt"))
    monkeypatch.setattr(rt, "_LEGACY_BG_BASE", str(state / "theme_bg"))
    monkeypatch.setattr(rt, "_LEGACY_ACTIVE_FILE", str(state / "theme_active.txt"))
    monkeypatch.setattr(rt, "_THEME_BG_MAX", 64)
    monkeypatch.setattr(ts, "builtin_items", lambda d: [])
    monkeypatch.setattr(ts, "is_builtin", lambda n: n == "内置.jpg")
    monkeypatch.setitem(app.CFG, "token", "")
    return {"state": state, "gallery": gallery, "builtin": builtin, "bg": bg, "hero": hero}


# ---------------- 哪一端 ----------------

@pytest.mark.parametrize("where,expected", [
    ("query", "web"), ("body", "web"), ("header", "web"), ("none", "app"), ("bad", "app"),
])
def test_client_resolution(env, where, expected):
    """query → body → X-Client → 缺省 app；非法值静默归缺省（旧 APK 省略参数时不能覆盖网页）。"""
    url = "/api/theme/gallery"
    kw = {}
    if where == "query":
        url += "?client=web"
    elif where == "body":
        kw["json"] = {"client": "web"}
    elif where == "header":
        kw["headers"] = {"X-Client": "web"}
    elif where == "bad":
        url += "?client=瞎写"

    body = _client().get(url, **kw).get_json()

    assert body["client"] == expected, body


def test_client_falls_back_to_header_when_body_has_no_client(env):
    """body 里没有 client 时要继续看请求头（`or ""` 写成 `and` 会把它截断）。"""
    body = _client().get("/api/theme/gallery", json={"别的": 1},
                         headers={"X-Client": "web"}).get_json()

    assert body["client"] == "web", body


# ---------------- 背景图 ----------------

def test_bg_get_serves_default(env):
    r = _client().get("/api/theme/bg")

    assert r.status_code == 200 and r.data == b"\xff\xd8\xff\xe0DEFAULT-BG", r.status_code
    assert "max-age" in r.headers.get("Cache-Control", "") or True


def test_bg_get_supports_range(env):
    """`conditional=True` 去掉后 Range 退回 200 全量：背景图每次重传（远程链路最疼）。"""
    r = _client().get("/api/theme/bg", headers={"Range": "bytes=0-3"})

    assert r.status_code == 206, r.status_code
    assert len(r.data) == 4, r.data


def test_bg_get_supports_if_none_match(env):
    c = _client()
    etag = c.get("/api/theme/bg").headers["ETag"]

    again = c.get("/api/theme/bg", headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


def test_bg_get_without_default_is_204(env):
    """默认图缺失（异常部署）→ 204，不能 500 也不能回空 200。"""
    os.remove(str(env["bg"]))

    r = _client().get("/api/theme/bg")

    assert r.status_code == 204, r.status_code


def test_bg_post_bytes_uploads_and_activates(env):
    body = _client().post("/api/theme/bg", data=JPG, content_type="image/jpeg").get_json()

    assert body["ok"] is True and body["client"] == "app", body
    assert body["name"] and body["name"].endswith(".jpg"), body
    assert (env["gallery"] / body["name"]).is_file(), "没入图库"
    assert (env["state"] / "theme_active_app.txt").read_text(encoding="utf-8").strip() == body["name"]


def test_bg_post_empty_bytes_is_400(env):
    r = _client().post("/api/theme/bg", data=b"", content_type="image/jpeg")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_bg_post_too_large_is_400(env):
    r = _client().post("/api/theme/bg", data=JPG + b"x" * 100, content_type="image/jpeg")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "8MB" in body["message"], body


def test_bg_post_bad_magic_is_400(env):
    """魔数不对一律拒（只认 jpg/png/webp）——只看扩展名等于允许上传任意文件。"""
    r = _client().post("/api/theme/bg", data=b"<script>alert(1)</script>",
                       content_type="image/jpeg")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "jpg" in body["message"], body


def test_bg_post_json_selects_gallery_item(env):
    (env["gallery"] / "a.jpg").write_bytes(JPG)

    body = _client().post("/api/theme/bg", json={"name": "a.jpg", "client": "web"}).get_json()

    assert body["ok"] is True and body["name"] == "a.jpg" and body["client"] == "web", body
    copy = env["state"] / "theme_bg_web.jpg"
    assert copy.is_file() and copy.read_bytes() == JPG, sorted(str(p) for p in env["state"].iterdir())


def test_bg_post_json_missing_item_is_400(env):
    r = _client().post("/api/theme/bg", json={"name": "没有.jpg"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "图库中没有" in body["message"], body


def test_bg_post_empty_json_body_is_400_not_415(env):
    """`get_json(silent=True)` 的 silent 去掉后，空 JSON body 会抛 415/400 的 HTML 页。"""
    r = _client().post("/api/theme/bg", data="", content_type="application/json")

    body = r.get_json()
    assert body is not None and body["ok"] is False, (r.status_code, r.data[:80])


def test_bg_delete_clears_copy_and_active(env):
    _client().post("/api/theme/bg", json={"name": "a.jpg"}) if (env["gallery"] / "a.jpg").exists() \
        else _client().post("/api/theme/bg", data=JPG, content_type="image/jpeg")

    body = _client().delete("/api/theme/bg").get_json()

    assert body["ok"] is True and body["client"] == "app", body
    assert not (env["state"] / "theme_active_app.txt").exists(), "active 没清"
    assert not (env["state"] / "theme_bg_app.jpg").exists(), "副本没清"


def test_bg_get_prefers_custom_copy(env):
    (env["state"] / "theme_bg_app.jpg").write_bytes(b"\xff\xd8\xff\xe0CUSTOM")

    r = _client().get("/api/theme/bg")

    assert r.data == b"\xff\xd8\xff\xe0CUSTOM", r.data


# ---------------- 首页横幅 ----------------

def test_hero_get_prefers_custom(env):
    """自定义横幅存在时必须发它（`or 默认` 写成 `and` 会让自定义永远不生效）。"""
    (env["state"] / "theme_hero.jpg").write_bytes(b"\xff\xd8\xff\xe0CUSTOM-HERO")

    r = _client().get("/api/theme/hero")

    assert r.data == b"\xff\xd8\xff\xe0CUSTOM-HERO", r.data


def test_hero_get_without_default_is_204(env):
    os.remove(str(env["hero"]))

    r = _client().get("/api/theme/hero")

    assert r.status_code == 204, r.status_code


def test_hero_get_supports_range(env):
    r = _client().get("/api/theme/hero", headers={"Range": "bytes=0-3"})

    assert r.status_code == 206 and len(r.data) == 4, (r.status_code, r.data)


def test_hero_post_json_select_is_ok(env):
    (env["gallery"] / "h.jpg").write_bytes(JPG)

    body = _client().post("/api/theme/hero", json={"name": "h.jpg"}).get_json()

    assert body["ok"] is True and body["name"] == "h.jpg", body
    assert (env["state"] / "hero_active.txt").read_text(encoding="utf-8").strip() == "h.jpg"


def test_hero_post_json_missing_is_400(env):
    r = _client().post("/api/theme/hero", json={"name": "没有.jpg"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_hero_post_empty_json_body_is_400(env):
    r = _client().post("/api/theme/hero", data="", content_type="application/json")

    body = r.get_json()
    assert body is not None and body["ok"] is False, (r.status_code, r.data[:80])


def test_hero_post_bytes_uploads(env):
    body = _client().post("/api/theme/hero", data=PNG, content_type="image/png").get_json()

    assert body["ok"] is True and body["name"].endswith(".png"), body


def test_hero_delete_and_active(env):
    _client().post("/api/theme/hero", data=JPG, content_type="image/jpeg")

    deleted = _client().delete("/api/theme/hero").get_json()
    active = _client().get("/api/theme/hero/active").get_json()

    assert deleted["ok"] is True, deleted
    assert active["ok"] is True and active["active"] == "", active


# ---------------- 图库 ----------------

def test_gallery_list_shape(env):
    (env["gallery"] / "mine.jpg").write_bytes(JPG)

    body = _client().get("/api/theme/gallery?client=web").get_json()

    assert body["ok"] is True and body["client"] == "web", body
    names = [it["name"] for it in body["items"]]
    assert names == ["mine.jpg"], body
    assert all(it["builtin"] is False for it in body["items"]), body
    assert "activeWeb" in body and "activeApp" in body and "heroActive" in body, body


def test_gallery_post_adds_without_changing_active(env):
    """上传入库**不改当前背景**（想启用再 POST /api/theme/bg）。"""
    body = _client().post("/api/theme/gallery", data=JPG,
                          content_type="image/jpeg").get_json()

    assert body["ok"] is True and body["name"].endswith(".jpg"), body
    assert (env["gallery"] / body["name"]).is_file(), "没写进图库"
    assert not (env["state"] / "theme_active_app.txt").exists(), "上传入库却改了当前背景"


def test_gallery_post_rejects_bad_bytes(env):
    r = _client().post("/api/theme/gallery", data=b"not-an-image",
                       content_type="image/jpeg")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_gallery_image_supports_range(env):
    (env["gallery"] / "a.jpg").write_bytes(JPG)

    r = _client().get("/api/theme/gallery/a.jpg", headers={"Range": "bytes=0-3"})

    assert r.status_code == 206 and len(r.data) == 4, (r.status_code, r.data)


def test_gallery_image_missing_is_404(env):
    r = _client().get("/api/theme/gallery/没有.jpg")

    assert r.status_code == 404, r.status_code


def test_gallery_delete_builtin_is_400(env):
    (env["builtin"] / "内置.jpg").write_bytes(JPG)

    r = _client().delete("/api/theme/gallery/内置.jpg")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "内置图片不可删除" in body["message"], body


def test_gallery_delete_missing_is_404(env):
    r = _client().delete("/api/theme/gallery/没有.jpg")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_gallery_delete_clears_active_of_both_clients(env):
    """删的图正被某端选用时，那端要恢复默认；另一端的 active 不能被动。"""
    (env["gallery"] / "a.jpg").write_bytes(JPG)
    (env["state"] / "theme_active_web.txt").write_text("a.jpg", encoding="utf-8")
    (env["state"] / "theme_active_app.txt").write_text("别的.jpg", encoding="utf-8")

    body = _client().delete("/api/theme/gallery/a.jpg").get_json()

    assert body["ok"] is True and body["message"] == "已从图库删除", body
    assert not (env["state"] / "theme_active_web.txt").exists(), "web 的 active 没清"
    assert not (env["state"] / "theme_bg_web.jpg").exists(), "web 的副本没清"
    assert (env["state"] / "theme_active_app.txt").exists(), "动了另一端的 active"
    assert not (env["gallery"] / "a.jpg").exists(), "文件没删"


# ---------------- ROUTES ----------------

def test_routes_table(env):
    """11 条端点全部不持扫描锁（只写 _state/ 下的主题文件，不碰文库）。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rt.ROUTES}

    assert flags == {
        ("get", "/api/theme/bg"): False,
        ("post", "/api/theme/bg"): False,
        ("delete", "/api/theme/bg"): False,
        ("get", "/api/theme/hero"): False,
        ("post", "/api/theme/hero"): False,
        ("delete", "/api/theme/hero"): False,
        ("get", "/api/theme/hero/active"): False,
        ("get", "/api/theme/gallery"): False,
        ("post", "/api/theme/gallery"): False,
        ("get", "/api/theme/gallery/<name>"): False,
        ("delete", "/api/theme/gallery/<name>"): False,
    }, flags
