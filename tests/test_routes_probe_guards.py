# -*- coding: utf-8 -*-
"""「分区爬取」端点（搜索 / 封面 / 勾选下载 / 进度 / 取消）的语义。

来由：`routes/probe.py` 基线只有 **12%（4/33）**——五个端点几乎没有 HTTP 判据。
它是"选站点 → 搜索 → 勾选 → 下载并自动归区"这条链路的最外层，错了的表现是
"搜不到 / 卡片没图 / 点了下载没反应 / 取消不了"。

存活点集中在三处：
1. 六个 `body.get(...) or 默认值`：写成 `and` 后默认值全变空串/None（站点变空、
   kind 变空、picks 变 None → 服务层直接崩）；
2. 错误的 `ok: False` 翻 `True`（缺搜索词、站点未包含、搜索失败）；
3. 封面的缓存头与"没抓到就 404"、内测模式两条短路。
"""
import os
import sys
import urllib.parse

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import probe as rp  # noqa: E402
from services import crawl_probe_sites as cps  # noqa: E402


def _client():
    return app.app.test_client()


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(app, "SAFE_IMAGES", False, raising=False)
    monkeypatch.setattr(app, "client_scope", lambda: "web")
    monkeypatch.setattr(cps, "site_available", lambda s: True)
    monkeypatch.setattr(cps, "site_label", lambda s: s)
    st = {"search": [], "cover": [], "pick": [], "cancel": 0}

    def probe_search(term, kind, pages, start, site):
        st["search"].append((term, kind, pages, start, site))
        return {"ok": True, "hits": [{"aid": "1", "title": term}]}

    monkeypatch.setattr(app, "probe_search", probe_search)
    monkeypatch.setattr(app, "probe_cover",
                        lambda u: st["cover"].append(u) or (b"\xff\xd8\xff\xe0c", "image/jpeg"))
    monkeypatch.setattr(app, "pick_start",
                        lambda term, kind, picks, site:
                        st["pick"].append((term, kind, picks, site)) or
                        {"ok": True, "started": len(picks)})
    monkeypatch.setattr(app, "pick_status", lambda: {"running": True, "done": 2})
    monkeypatch.setattr(app, "pick_cancel", lambda: st.__setitem__("cancel", 1) or
                        {"ok": True, "cancelling": True})
    return st


# ---------------- 搜索 ----------------

def test_probe_requires_term(env):
    r = _client().post("/api/crawl/probe", json={"site": "wnacg"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "请输入搜索词" in body["message"], body


def test_probe_defaults_kind_and_site(env):
    """不传 kind/site 时用默认值；写成 `and` 后它们会变成空串，服务层认不出站点。"""
    body = _client().post("/api/crawl/probe", json={"term": "画师甲"}).get_json()

    assert body["ok"] is True, body
    assert env["search"] == [("画师甲", "author", 0, 1, "wnacg")], env["search"]


def test_probe_reads_query_string(env):
    """query 与 body 都能给参数（body 优先），老前端只拼 URL。"""
    body = _client().post("/api/crawl/probe?term=画师乙&site=jmcomic&pages=2&start=3").get_json()

    assert body["ok"] is True, body
    assert env["search"] == [("画师乙", "author", 2, 3, "jmcomic")], env["search"]


def test_probe_body_beats_query(env):
    _client().post("/api/crawl/probe?term=旧的&site=nhentai",
                   json={"term": "新的", "site": "wnacg"})

    assert env["search"][0][0] == "新的" and env["search"][0][4] == "wnacg", env["search"]


def test_probe_body_kind_wins_over_missing_query(env):
    """body 给了 kind、query 没给时不能用默认值（`or` 写成 `and` 会一路掉到 "author"）。"""
    _client().post("/api/crawl/probe", json={"term": "x", "kind": "circle"})

    assert env["search"][0][1] == "circle", env["search"]


def test_probe_clamps_pages_and_start(env):
    """页数/起始页非法时归 0/1（负数不能穿透到服务层）。"""
    _client().post("/api/crawl/probe", json={"term": "x", "pages": -3, "start": -2})

    assert env["search"][0][2] == 0 and env["search"][0][3] == 1, env["search"]


def test_probe_non_numeric_pages_fall_back(env):
    _client().post("/api/crawl/probe", json={"term": "x", "pages": "很多", "start": "?"})

    assert env["search"][0][2] == 0 and env["search"][0][3] == 1, env["search"]


def test_probe_unavailable_site_is_400(env, monkeypatch):
    """发行版没带该站点适配时要说清"未包含"，而不是让深层 import 报"站点不可达"。"""
    monkeypatch.setattr(cps, "site_available", lambda s: False)
    monkeypatch.setattr(cps, "site_label", lambda s: "禁漫")

    r = _client().post("/api/crawl/probe", json={"term": "x", "site": "jmcomic"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "禁漫" in body["message"] and "未包含" in body["message"], body
    assert env["search"] == [], "站点不可用还去搜了"


def test_probe_search_failure_is_502(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("连不上")

    monkeypatch.setattr(app, "probe_search", boom)

    r = _client().post("/api/crawl/probe", json={"term": "x"})

    body = r.get_json()
    assert r.status_code == 502 and body["ok"] is False, (r.status_code, body)
    assert "站点不可达" in body["message"], body


# ---------------- 封面 ----------------

def test_probe_cover_requires_url(env):
    r = _client().get("/api/crawl/probe/cover")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少 u" in body["message"], body


def test_probe_cover_serves_with_long_cache(env):
    """封面按 URL 固定 → 可以长缓存；手机端因此只抓一次。"""
    r = _client().get("/api/crawl/probe/cover?u=" + urllib.parse.quote("http://s/1.jpg"))

    assert r.status_code == 200 and r.data.startswith(b"\xff\xd8\xff"), r.data[:8]
    assert "max-age=604800" in r.headers["Cache-Control"], dict(r.headers)
    assert env["cover"] == ["http://s/1.jpg"], env["cover"]


def test_probe_cover_unquotes_url(env):
    """`u` 是 URL 编码的（里面还有 query），必须解码后再交给服务层。"""
    raw = "http://s/1.jpg?a=1&b=2"
    _client().get("/api/crawl/probe/cover?u=" + urllib.parse.quote(raw, safe=""))

    assert env["cover"] == [raw], env["cover"]


def test_probe_cover_missing_is_404(env, monkeypatch):
    """抓不到就 404——回 200 空图会让前端显示"裂图"且不留日志。"""
    monkeypatch.setattr(app, "probe_cover", lambda u: (b"", "image/jpeg"))

    r = _client().get("/api/crawl/probe/cover?u=http://s/1.jpg")

    assert r.status_code == 404, r.status_code


def test_probe_cover_safe_images_placeholder(env, monkeypatch):
    """`--safe-images` 下必须回占位图（固定 ETag），不能去抓真站。"""
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)
    called = []
    monkeypatch.setattr(app, "probe_cover", lambda u: called.append(u) or (b"x", "image/jpeg"))

    r = _client().get("/api/crawl/probe/cover?u=http://s/1.jpg")

    assert r.status_code == 200 and "safe-placeholder" in r.headers.get("ETag", ""), dict(r.headers)
    assert called == [], "测试模式下还去抓真封面"


def test_probe_cover_default_is_off_when_attr_missing(env, monkeypatch):
    """`getattr(h(), "SAFE_IMAGES", False)` 的默认值必须是 False：
    属性缺失时当 True，所有探针封面都变占位图，用户以为站点没图。"""
    monkeypatch.delattr(app, "SAFE_IMAGES", raising=False)

    r = _client().get("/api/crawl/probe/cover?u=http://s/1.jpg")

    assert r.status_code == 200 and r.data.startswith(b"\xff\xd8\xff"), r.data[:8]


def test_probe_placeholder_supports_if_none_match(env, monkeypatch):
    """占位图固定 ETag 的意义就是能 304；conditional 去掉后每次全量重传。"""
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)
    c = _client()
    etag = c.get("/api/crawl/probe/cover?u=http://s/1.jpg").headers["ETag"]

    again = c.get("/api/crawl/probe/cover?u=http://s/1.jpg",
                  headers={"If-None-Match": etag})

    assert again.status_code == 304, again.status_code


# ---------------- 勾选下载 / 进度 / 取消 ----------------

def test_pick_start_forwards_defaults(env):
    """picks/kind/site 的默认值必须传对：`or` 写成 `and` 会变成 None/空串。"""
    body = _client().post("/api/crawl/pick", json={"picks": ["a1", "a2"]}).get_json()

    assert body["ok"] is True and body["started"] == 2, body
    assert env["pick"] == [("", "author", ["a1", "a2"], "wnacg")], env["pick"]


def test_pick_start_forwards_term_and_site(env):
    _client().post("/api/crawl/pick",
                   json={"term": "画师甲", "kind": "circle", "picks": ["a1"],
                         "site": "jmcomic"})

    assert env["pick"] == [("画师甲", "circle", ["a1"], "jmcomic")], env["pick"]


def test_pick_start_without_body(env):
    body = _client().post("/api/crawl/pick").get_json()

    assert body["ok"] is True, body
    assert env["pick"] == [("", "author", [], "wnacg")], env["pick"]


def test_pick_status(env):
    body = _client().get("/api/crawl/pick/status").get_json()

    assert body == {"ok": True, "job": {"running": True, "done": 2}}, body


def test_pick_cancel(env):
    body = _client().post("/api/crawl/pick/cancel").get_json()

    assert body["ok"] is True and env["cancel"] == 1, (body, env["cancel"])


# ---------------- ROUTES ----------------

def test_routes_table(env):
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rp.ROUTES}

    assert flags == {
        ("post", "/api/crawl/probe"): False,
        ("get", "/api/crawl/probe/cover"): False,
        ("post", "/api/crawl/pick"): False,
        ("get", "/api/crawl/pick/status"): False,
        ("post", "/api/crawl/pick/cancel"): False,
    }, flags
