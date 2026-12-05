# -*- coding: utf-8 -*-
"""文库端点（首页数据 / 探针 / 社团页 / 全局检索 / 搜索 / 增补信息）的 HTTP 语义。

来由：`routes/library.py` 首次进变异测试，83 个变异体存活 62 个（25%）——搜索那部分
此前有专门用例，其余端点（首页轮询、社团页、全局检索、增补改名）**没有判据**。

这批存活点里最值得钉的几类：
- `state.lib["data"] or {}` 写成 `and` → 收件箱/进度探针在首次扫描前直接 500；
- `inboxPending` 的 `state == "pending"` 写反 → 待确认数变成"已确认数"；
- 全局检索的标签匹配 `t == ttype and n == tag` 写成 `or` → 任意标签都能命中任何分区；
- 去重时"主社团优先"写反 → 合作社团把卡片换成次要归属；
- 增补标题时 `ext and raw.endswith(ext)` 写成 `or` → 目录作品（无扩展名）标题被清空。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402
from routes import library as rl  # noqa: E402


def _w(name, path=None, personal="", bare="", tags=(), circle=""):
    return {"name": name, "path": path if path is not None else "D:/lib/" + name + ".zip",
            "personal": personal, "bare": bare, "tags": list(tags), "circle": circle}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.state.lib["rev"] = 0
    app.state.scan_state.update({"running": False, "done": 0, "total": 0})
    monkeypatch.setattr(app, "public_group", lambda g: {"name": g["name"]})
    monkeypatch.setattr(app, "public_work", lambda w: {"name": w["name"]})
    monkeypatch.setattr(app, "_work_authors", lambda w: [])
    monkeypatch.setattr(app, "_circle_authors", lambda g: [])
    monkeypatch.setattr(app, "tags_index", lambda groups: [])
    monkeypatch.setattr(app, "daily_recommendations", lambda groups: [])
    monkeypatch.setattr(app, "search_authors", lambda groups, terms: [])
    monkeypatch.setattr(app, "sort_groups", lambda groups, mode, order: list(groups))
    monkeypatch.setattr(app, "_canon_author", lambda s: s)
    monkeypatch.setattr(app, "_canon_circle", lambda s: s)
    monkeypatch.setattr(app, "_kick_rescan", lambda: None)
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)


def _client():
    return app.app.test_client()


def _lib(*groups):
    return {"groups": list(groups), "scan_ms": 5, "scanned_at": 1700000000.0}


# ---------------- /api/library ----------------

def test_library_returns_scanning_while_first_scan_runs(env, monkeypatch):
    """首次扫描中文库没有数据：立即回进度，**不要**同步阻塞去扫。"""
    called = []
    monkeypatch.setattr(app, "get_library", lambda force=False: called.append(force) or {})
    app.state.lib["data"] = None
    app.state.scan_state.update({"running": True, "done": 3, "total": 9})

    body = _client().get("/api/library").get_json()

    assert body["ok"] is True and body["status"] == "scanning", body
    assert body["done"] == 3 and body["total"] == 9, body
    assert called == [], "扫描中还是去同步扫了"


def test_library_normal_payload(env, monkeypatch):
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({"name": "社团A", "works": []}))
    app.state.lib["rev"] = 7

    body = _client().get("/api/library?sort=created&order=asc").get_json()

    assert body["ok"] is True and body["groups"] == [{"name": "社团A"}], body
    assert body["sort"] == "created" and body["order"] == "asc", body
    assert body["rev"] == 7 and body["scan_ms"] == 5, body


def test_library_unknown_sort_falls_back(env, monkeypatch):
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib())

    body = _client().get("/api/library?sort=瞎写").get_json()

    assert body["sort"] == "updated" and body["order"] == "desc", body


def test_library_refresh_forces_rescan(env, monkeypatch):
    """refresh=1 必须走 force 全量重扫（否则下拉刷新永远看不到新作品）。"""
    seen = []
    monkeypatch.setattr(app, "get_library", lambda force=False: seen.append(force) or _lib())

    _client().get("/api/library?refresh=1")

    assert seen == [True], seen


def test_library_rev_none_is_zero(env, monkeypatch):
    """`rev or 0` 写成 `and` 后 None 会漏到 int(None) → 500。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib())
    app.state.lib["rev"] = None

    body = _client().get("/api/library").get_json()

    assert body["ok"] is True and body["rev"] == 0, body


# ---------------- /api/library/meta ----------------

def test_library_meta_before_first_scan(env, monkeypatch):
    """首次扫描前 data 是 None：探针必须回 scanned_at=0，不能 500。"""
    app.state.lib["data"] = None
    app.state.lib["rev"] = 0
    monkeypatch.setattr(app, "_panel_needs_restart", lambda: False)
    monkeypatch.setattr(meta_store, "inbox_list", lambda: [])

    body = _client().get("/api/library/meta").get_json()

    assert body["ok"] is True and body["scanned_at"] == 0, body
    assert body["scanning"] is False and body["needsRestart"] is False, body
    assert body["inboxPending"] == 0, body


def test_library_meta_counts_only_pending(env, monkeypatch):
    """待确认数只能数 pending；写反就变成"已确认数"，收件箱徽标跟着错。"""
    monkeypatch.setattr(app, "_panel_needs_restart", lambda: True)
    app.state.lib["data"] = {"scanned_at": 123.0}
    app.state.lib["rev"] = 5
    app.state.scan_state["running"] = True
    monkeypatch.setattr(meta_store, "inbox_list", lambda: [
        {"state": "pending"}, {"state": "pending"}, {"state": "done"}])

    body = _client().get("/api/library/meta").get_json()

    assert body["ok"] is True and body["rev"] == 5, body
    assert body["scanning"] is True and body["scanned_at"] == 123.0, body
    assert body["inboxPending"] == 2, body


# ---------------- /api/circle/<name> ----------------

@pytest.mark.parametrize("flag", ["1", "true"])
def test_circle_refresh_kicks_background_rescan(env, monkeypatch, flag):
    """refresh 只踢后台重扫（秒回），不同步阻塞——否则手机上拉刷新要等十几秒。"""
    kicked = []
    monkeypatch.setattr(app, "_kick_rescan", lambda: kicked.append(1))
    monkeypatch.setattr(app, "find_group", lambda n: {"name": n, "works": []})

    body = _client().get("/api/circle/社团A?refresh=" + flag).get_json()

    assert kicked == [1], kicked
    assert body["ok"] is True, body


def test_circle_without_refresh_does_not_rescan(env, monkeypatch):
    kicked = []
    monkeypatch.setattr(app, "_kick_rescan", lambda: kicked.append(1))
    monkeypatch.setattr(app, "find_group", lambda n: {"name": n, "works": []})

    _client().get("/api/circle/社团A")

    assert kicked == [], kicked


def test_circle_missing_is_404(env, monkeypatch):
    monkeypatch.setattr(app, "find_group", lambda n: None)

    r = _client().get("/api/circle/没有这个社团")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "社团不存在" in body["message"], body


def test_circle_payload_has_works_and_authors(env, monkeypatch):
    monkeypatch.setattr(app, "find_group",
                        lambda n: {"name": n, "works": [_w("作品甲")]})
    monkeypatch.setattr(app, "_circle_authors", lambda g: [{"name": "画师甲"}])

    body = _client().get("/api/circle/社团A").get_json()

    assert body["ok"] is True and body["group"] == {"name": "社团A"}, body
    assert body["works"] == [{"name": "作品甲"}], body
    assert body["authors"] == [{"name": "画师甲"}], body


# ---------------- /api/works ----------------

def test_works_requires_both_type_and_name(env, monkeypatch):
    """标签匹配是"类型 **且** 名称"：写成 or 后任意标签都能把作品捞进任意分区。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({
        "name": "社团A",
        "works": [_w("甲", tags=[("original", "原神")]),
                  _w("乙", tags=[("original", "别的")])]}))

    body = _client().get("/api/works?type=original&tag=原神").get_json()

    assert body["ok"] is True, body
    assert [x["work"]["name"] for x in body["works"]] == ["甲"], body


def test_works_personal_uses_alias_canon(env, monkeypatch):
    """按画师搜要过别名归一：查询词与作品作者都折到正名后才比。"""
    monkeypatch.setattr(app, "_canon_author",
                        lambda s: "hiten" if s in ("别名甲", "hiten") else s)
    monkeypatch.setattr(app, "_work_authors", lambda w: ["hiten"] if w["name"] == "甲" else [])
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({
        "name": "社团A", "works": [_w("甲"), _w("乙")]}))

    body = _client().get("/api/works?type=personal&tag=别名甲").get_json()

    assert body["ok"] is True, body
    assert [x["work"]["name"] for x in body["works"]] == ["甲"], body


def test_works_personal_matches_bare_circle(env, monkeypatch):
    """合作作品的裸词条也算画师命中（`bare` 归一后与查询词比）。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({
        "name": "社团A", "works": [_w("甲", bare="画师甲"), _w("乙", bare="别人")]}))

    body = _client().get("/api/works?type=personal&tag=画师甲").get_json()

    assert [x["work"]["name"] for x in body["works"]] == ["甲"], body


def test_works_dedupes_by_path_and_prefers_main_circle(env, monkeypatch):
    """合作社团交叉引用：同一物理文件只出一张卡，归属取主社团（circle）。"""
    shared = "D:/lib/合作.zip"
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib(
        {"name": "社团A", "works": [_w("合作", path=shared, circle="社团A",
                                     tags=[("original", "原神")])]},
        {"name": "社团B", "works": [_w("合作", path=shared, circle="社团A",
                                     tags=[("original", "原神")])]}))

    body = _client().get("/api/works?type=original&tag=原神").get_json()

    assert len(body["works"]) == 1, body
    assert body["works"][0]["group"] == "社团A", body
    assert body["authorCircles"] == [{"name": "社团A", "count": 1}], body


# ---------------- /api/parse-info ----------------

def test_parse_info_missing_work_is_404(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: None)

    r = _client().get("/api/parse-info?group=收件箱&work=x")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_parse_info_defaults_to_inbox_group(env, monkeypatch):
    seen = {}
    monkeypatch.setattr(app, "find_work",
                        lambda g, w: seen.update(g=g, w=w) or _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "analyze_filename", lambda b: {
        "events": [], "circle": None, "personal": "", "bare": None, "groups": None,
        "title": "作品", "originals": [], "uncensored": False, "cn_lang": False,
        "other_brackets": [], "other_parens": []})
    monkeypatch.setattr(app, "_other_info_of", lambda a: "")

    body = _client().get("/api/parse-info?work=作品").get_json()

    assert seen["g"] == app.INBOX_GROUP, seen
    assert body["ok"] is True, body
    assert body["circle"] == "" and body["bare"] == "", body
    assert body["translator"] == "", body


# ---------------- /api/supplement-info ----------------

def test_supplement_info_missing_work_is_404(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: None)

    r = _client().post("/api/supplement-info", json={"work": "x"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_supplement_info_passes_fields_to_naming(env, monkeypatch):
    """表单里的 fields 必须原样交给命名函数（`or {}` 写成 `and` 会变成空字典）。"""
    seen = {}
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "analyze_filename", lambda b: {})
    monkeypatch.setattr(app, "_naming", type("N", (), {
        "canonical_from_fields": staticmethod(
            lambda fields, a, canon: seen.update(fields=fields) or "新名")}))
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (True, "ok"))
    monkeypatch.setattr(app, "_lib_touch", lambda: seen.update(touch=True))

    body = _client().post("/api/supplement-info",
                          json={"work": "作品", "fields": {"title": "新标题"}}).get_json()

    assert body["ok"] is True and body["newName"] == "新名", body
    assert seen["fields"] == {"title": "新标题"}, seen


def test_supplement_info_empty_name_is_400(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "analyze_filename", lambda b: {})
    monkeypatch.setattr(app, "_naming", type("N", (), {
        "canonical_from_fields": staticmethod(lambda fields, a, canon: "")}))

    r = _client().post("/api/supplement-info", json={"work": "作品", "fields": {}})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "无法生成文件名" in body["message"], body


def test_supplement_info_failure_does_not_touch(env, monkeypatch):
    """改名失败不能顺手把缓存打脏（会把一次失败放大成全库重扫）。"""
    touched = []
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "analyze_filename", lambda b: {})
    monkeypatch.setattr(app, "_naming", type("N", (), {
        "canonical_from_fields": staticmethod(lambda fields, a, canon: "新名")}))
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (False, "被占用"))
    monkeypatch.setattr(app, "_lib_touch", lambda: touched.append(1))

    body = _client().post("/api/supplement-info", json={"work": "作品"}).get_json()

    assert body["ok"] is False and touched == [], (body, touched)


@pytest.mark.parametrize("path", ["/api/supplement-info", "/api/supplement-title"])
def test_supplement_without_body_returns_json(env, monkeypatch, path):
    """去掉 `get_json(silent=True)` 的 silent：无 body 的 POST 抛 415 的 HTML 页。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: None)

    r = _client().post(path)

    body = r.get_json()
    assert body is not None and body["ok"] is False, (path, r.status_code, r.data[:80])


# ---------------- /api/supplement-title ----------------

def test_supplement_title_missing_work_is_404(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: None)

    r = _client().post("/api/supplement-title", json={"work": "x"})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_supplement_title_defaults_to_base_name(env, monkeypatch):
    """没传 title 时用文件名（不含扩展名）补全。"""
    seen = {}
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品 (原神)", ".zip"))
    monkeypatch.setattr(app, "normalize_filename",
                        lambda raw, ext: seen.update(raw=raw) or "规范名")
    monkeypatch.setattr(app, "analyze_filename",
                        lambda b: {"circle": "社团A", "bare": "", "personal": "画师甲",
                                   "title": "标题"})
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (True, "ok"))

    body = _client().post("/api/supplement-title", json={"work": "作品"}).get_json()

    assert body["ok"] is True and seen["raw"] == "作品 (原神)", (body, seen)


def test_supplement_title_strips_pasted_extension(env, monkeypatch):
    """直接粘贴带扩展名的完整文件名：先剥掉扩展名再规范化。"""
    seen = {}
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "normalize_filename",
                        lambda raw, ext: seen.update(raw=raw) or "规范名")
    monkeypatch.setattr(app, "analyze_filename",
                        lambda b: {"circle": "", "bare": "", "personal": "", "title": ""})
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (True, "ok"))

    _client().post("/api/supplement-title",
                   json={"work": "作品", "title": "新标题.zip"})

    assert seen["raw"] == "新标题", seen


def test_supplement_title_without_extension_keeps_title(env, monkeypatch):
    """目录作品没有扩展名：`ext and ...` 写成 `or` 后 `raw[:-0]` 会把标题清空。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ""))
    monkeypatch.setattr(app, "normalize_filename", lambda raw, ext: raw)
    monkeypatch.setattr(app, "analyze_filename",
                        lambda b: {"circle": "", "bare": "", "personal": "", "title": ""})
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (True, "ok"))

    body = _client().post("/api/supplement-title",
                          json={"work": "作品", "title": "目录作品标题"}).get_json()

    assert body["ok"] is True and body["preview"] == "目录作品标题", body


def test_supplement_title_blank_title_is_400(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("", ""))

    r = _client().post("/api/supplement-title", json={"work": "作品", "title": "   "})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "请输入完整标题" in body["message"], body


def test_supplement_title_unparsable_is_400(env, monkeypatch):
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "normalize_filename", lambda raw, ext: "")

    r = _client().post("/api/supplement-title", json={"work": "作品", "title": "..."})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "无法从该标题生成规范名" in body["message"], body


def test_supplement_title_payload_fields(env, monkeypatch):
    """回执里的 circle 回退顺序是 circle → bare → 空串（合作作品没有 circle 走 bare）。"""
    monkeypatch.setattr(app, "find_work", lambda g, w: _w("作品"))
    monkeypatch.setattr(app, "_split_work_name", lambda w: ("作品", ".zip"))
    monkeypatch.setattr(app, "normalize_filename", lambda raw, ext: "规范名")
    monkeypatch.setattr(app, "analyze_filename",
                        lambda b: {"circle": None, "bare": "裸社团", "personal": None,
                                   "title": "标题"})
    monkeypatch.setattr(app, "_apply_rename", lambda w, n, archive=True: (True, "ok"))

    body = _client().post("/api/supplement-title",
                          json={"work": "作品", "title": "随便"}).get_json()

    assert body["circle"] == "裸社团" and body["personal"] == "", body
    assert body["title"] == "标题" and body["newName"] == "规范名.zip", body


# ---------------- /api/search ----------------

def test_search_empty_query_returns_empty(env, monkeypatch):
    called = []
    monkeypatch.setattr(app, "get_library", lambda force=False: called.append(1) or _lib())

    body = _client().get("/api/search?q=").get_json()

    assert body == {"ok": True, "q": "", "groups": [], "works": [], "authors": [],
                    "dropped": []}, body
    assert called == [], "空查询不该去扫库"


def test_search_blank_words_return_empty(env, monkeypatch):
    """全是空白/零宽字符的查询必须短路：`"" in hay` 恒真 = 匹配一切。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib())

    body = _client().get("/api/search?q=%E3%80%80%E2%80%8B").get_json()

    assert body["ok"] is True and body["works"] == [] and body["groups"] == [], body


def test_search_ignores_spaces(env, monkeypatch):
    """用户从站点文件名粘来的串通常没有空格，库里名字有空格 → 两边都抹掉再比。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({
        "name": "社团甲", "works": [_w("ずり屋 おやずり 育ち盛り")]}))

    body = _client().get("/api/search?q=" + "ずり屋おやずり育ち盛り").get_json()

    assert [w["work"]["name"] for w in body["works"]] == ["ずり屋 おやずり 育ち盛り"], body


def test_search_limits(env, monkeypatch):
    """groups 上限 50、authors 上限 30、作品上限由 _scan_works 的 limit 管。"""
    many = [{"name": "社团%d" % i, "works": []} for i in range(60)]
    monkeypatch.setattr(app, "get_library",
                        lambda force=False: {"groups": many, "scan_ms": 1, "scanned_at": 1})
    monkeypatch.setattr(app, "search_authors", lambda g, t: list(range(40)))

    body = _client().get("/api/search?q=%E7%A4%BE%E5%9B%A2").get_json()

    assert body["ok"] is True and len(body["groups"]) == 50, len(body["groups"])
    assert len(body["authors"]) == 30, len(body["authors"])


def test_search_relaxes_noisy_terms(env, monkeypatch):
    """整条作品名带 `.zip` 尾巴时，把库里一次都没出现的词丢掉再试一次，并回报 dropped。"""
    monkeypatch.setattr(app, "get_library", lambda force=False: _lib({
        "name": "社团甲", "works": [_w("某作品 标题")]}))

    body = _client().get("/api/search?q=" + "某作品 .zip").get_json()

    assert [w["work"]["name"] for w in body["works"]] == ["某作品 标题"], body
    assert body["dropped"] == [".zip"], body


# ---------------- 检索辅助函数 ----------------

def test_scan_works_respects_limit(env):
    """`>=` 写成 `<` 后 limit 失效，一次搜索把全库拉回来。"""
    groups = [{"name": "社团甲", "works": [_w("甲"), _w("乙"), _w("丙")]}]

    out = rl._scan_works(groups, [rl._flat_norm("社")], 2)

    assert len(out) == 2, out


def test_scan_works_dedupes_and_prefers_main_circle(env):
    shared = "D:/lib/同一部.zip"
    groups = [{"name": "社团A", "works": [_w("同一部", path=shared, circle="社团A")]},
              {"name": "社团B", "works": [_w("同一部", path=shared, circle="社团A")]}]

    out = rl._scan_works(groups, [rl._flat_norm("社")], 200)

    assert len(out) == 1 and out[0]["group"] == "社团A", out


def test_relax_terms_scans_whole_group(env, monkeypatch):
    """判定"哪些词全库不存在"必须扫完整个社团：中途 break 会把后面作品的词误判成噪声。"""
    groups = [{"name": "社团甲", "works": [_w("甲 苹果"), _w("乙 香蕉")]}]

    keep, dropped = rl._relax_terms(groups, [rl._flat_norm("苹果"), rl._flat_norm("香蕉")])

    assert keep == [rl._flat_norm("苹果"), rl._flat_norm("香蕉")], (keep, dropped)
    assert dropped == [], dropped


def test_work_hay_tolerates_none_fields(env, monkeypatch):
    """`personal` / `bare` 为 None 时 haystack 仍需可拼（`or ""` 写成 `and` 会 TypeError）。"""
    hay = rl._work_hay("社团甲", {"name": "作品", "personal": None, "bare": None, "tags": []})

    assert "作品" in hay, hay


def test_flat_norm_strips_zero_width(env):
    assert rl._flat_norm("社\u200b团 甲") == "社团甲"


# ---------------- ROUTES ----------------

def test_routes_mutating_flags(env):
    """只有两个增补改名端点持扫描锁（它们会动文件）。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rl.ROUTES}

    assert flags == {
        ("get", "/"): False,
        ("get", "/api/config"): False,
        ("get", "/api/library"): False,
        ("get", "/api/library/meta"): False,
        ("get", "/api/circle/<path:name>"): False,
        ("get", "/api/works"): False,
        ("get", "/api/parse-info"): False,
        ("post", "/api/supplement-info"): True,
        ("post", "/api/supplement-title"): True,
        ("get", "/api/search"): False,
    }, flags
