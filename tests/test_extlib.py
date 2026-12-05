# -*- coding: utf-8 -*-
"""外部库端点回归（3.7.0：封面墙 + 直接阅读）。

覆盖四件事：
  1. `list` / `group` 的结构与统计（封面作品、待导入数、页数、"已在主库"标记）；
  2. 封面与页内容能真的读出来（复用 main 库的缩略图缓存与压缩包句柄池）；
  3. **路径守卫**：`group`/`work` 是浏览器传来的查询参数，越界一律拒绝；
  4. 测试模式（--safe-images）下封面与页都只给占位图（纪律 §4.8b）。

夹具用真实 zip（一页 1×1 PNG），不碰真实文库与真实外部库。
"""
import base64
import gzip
import json
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store as meta  # noqa: E402

# 1×1 PNG：足够让 PIL 解码出真缩略图，又不占体积
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/AF+1"
    "gAAAABJRU5ErkJggg==")


def _zip(path, pages=2):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(pages):
            z.writestr("%03d.png" % (i + 1), _PNG)


@pytest.fixture()
def ext_env(tmp_path, monkeypatch):
    """主库（含一部与外部库同名的作品）+ 外部库（2 个社团 + 空社团 + 未识别散包）。"""
    lib = tmp_path / "lib"
    outer = tmp_path / "outer"
    _zip(lib / "社团A" / "[社团A (画师甲)] 已有.zip", 1)

    _zip(outer / "社团A" / "[社团A (画师甲)] 已有.zip", 2)          # 已在主库
    _zip(outer / "社团A" / "[社团A (画师甲)] 新作.zip", 3)
    _zip(outer / "社团B" / "[社团B (画师乙)] 独作.zip", 1)
    (outer / "空社团").mkdir(parents=True)
    (outer / "社团B" / "说明.txt").write_text("不是压缩包", encoding="utf-8")
    _zip(outer / "_未识别" / "[不知谁] 散包.zip", 1)

    monkeypatch.setitem(app.CFG, "root", str(lib))
    monkeypatch.setitem(app.CFG, "extlib_root", str(outer))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(app, "SAFE_IMAGES", False, raising=False)
    # 增量索引由 conftest 统一重定向到 tmp（3.8.0 补）：这里只断言**没被写过**。
    yield {"lib": lib, "outer": outer}
    # 页名缓存按路径键住在 routes.extlib 里：换夹后不能留上一轮的条目
    import routes.extlib as ex
    with ex._PAGE_NAMES_LOCK:
        ex._PAGE_NAMES.clear()


def _client():
    return app.app.test_client()


def test_list_reports_cover_and_pending(ext_env):
    d = _client().get("/api/extlib/list").get_json()
    assert d["ok"] is True and d["total"] == 4, "3 部社团作品 + 1 部未识别散包"
    names = [g["name"] for g in d["groups"]]
    assert names == ["社团A", "社团B"], "空社团不进列表，_未识别 单独挂"
    a = d["groups"][0]
    assert len(a["works"]) == 2
    by = {w["name"]: w for w in a["works"]}
    assert by["[社团A (画师甲)] 已有"]["exists"] is True
    assert by["[社团A (画师甲)] 新作"]["exists"] is False
    assert a["pending"] == 1 and a["cover"] in by, "封面必须指向本社团里真实存在的一部"
    assert [u["name"] for u in d["unidentified"]] == ["[不知谁] 散包"]


def test_group_adds_pages(ext_env):
    d = _client().get("/api/extlib/group?name=社团A").get_json()
    works = {w["name"]: w for w in d["group"]["works"]}
    assert works["[社团A (画师甲)] 新作"]["pages"] == 3
    assert works["[社团A (画师甲)] 新作"]["hasCover"] is True
    assert works["[社团A (画师甲)] 已有"]["exists"] is True


def test_cover_serves_real_thumbnail(ext_env):
    r = _client().get("/api/extlib/cover?group=社团A&work=[社团A (画师甲)] 新作")
    assert r.status_code == 200
    assert r.headers["Content-Type"].startswith("image/")
    assert len(r.data) > 8 and r.data[:4] in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xdb",
                                              b"\x89PNG"), "要么是 JPEG 缩略图，要么是原图字节"
    assert r.headers.get("Cache-Control", "").startswith("public")


def test_pages_and_page(ext_env):
    c = _client()
    meta = c.get("/api/extlib/pages?group=社团A&work=[社团A (画师甲)] 新作").get_json()
    assert meta["total"] == 3 and meta["kinds"] == ["image", "image", "image"]
    assert meta["ver"]
    r = c.get("/api/extlib/page?group=社团A&work=[社团A (画师甲)] 新作&n=1")
    assert r.status_code == 200 and r.data == _PNG
    assert c.get("/api/extlib/page?group=社团A&work=[社团A (画师甲)] 新作&n=9").status_code == 404


@pytest.mark.parametrize("qs", [
    "group=../&work=x",
    "group=..%2F..&work=x",
    "group=社团A&work=../../lib/社团A/[社团A (画师甲)] 已有",
    "group=C:&work=x",
    "group=&work=x",
])
def test_path_traversal_is_rejected(ext_env, qs):
    c = _client()
    for ep in ("cover", "pages", "page"):
        r = c.get("/api/extlib/%s?%s" % (ep, qs))
        assert r.status_code in (400, 404), "%s 放过了越界参数：%s" % (ep, qs)


def test_missing_extlib_root_is_404(ext_env, tmp_path, monkeypatch):
    monkeypatch.setitem(app.CFG, "extlib_root", str(tmp_path / "nope"))
    r = _client().get("/api/extlib/list")
    assert r.status_code == 404 and r.get_json()["ok"] is False


def test_safe_images_mode_only_serves_placeholder(ext_env, monkeypatch):
    monkeypatch.setattr(app, "SAFE_IMAGES", True, raising=False)
    c = _client()
    for url in ("/api/extlib/cover?group=社团A&work=[社团A (画师甲)] 新作",
                "/api/extlib/page?group=社团A&work=[社团A (画师甲)] 新作&n=0"):
        r = c.get(url)
        assert r.status_code == 200 and r.data != _PNG, "测试模式必须回占位图，不能漏真图"


def test_import_single_moves_file_and_marks_exists(ext_env, monkeypatch):
    touched = []
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: touched.append(1))
    d = _client().post("/api/extlib/import",
                       json={"group": "社团A", "work": "[社团A (画师甲)] 新作"}).get_json()
    assert d["ok"] is True and d["done"] == 1
    moved = ext_env["lib"] / "社团A" / "[社团A (画师甲)] 新作.zip"
    assert moved.exists(), "导入必须把文件移到主库"
    assert not (ext_env["outer"] / "社团A" / "[社团A (画师甲)] 新作.zip").exists()
    assert touched, "导入后必须推进文库修订号（双端靠它同步）"
    fresh = _client().get("/api/extlib/list").get_json()
    a = [g for g in fresh["groups"] if g["name"] == "社团A"][0]
    assert a["pending"] == 0, "导入后不该再算作待导入"


def test_import_whole_group_skips_existing(ext_env, monkeypatch):
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None, raising=False)
    d = _client().post("/api/extlib/import", json={"group": "社团A"}).get_json()
    assert d["done"] == 1, "只有「新作」需要导入"
    assert d["skipped"] >= 1, "「已有」应记为跳过（主库同名文件）"


def test_import_accepts_form_and_query(ext_env, monkeypatch):
    """group 从表单或查询串传也要认（3.9.17）。

    APP、网页、手工 curl 各用各的传法；只认 JSON 体时，别的传法全被报成
    「缺少 group」，看上去像是前端没传参。"""
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None, raising=False)
    r = _client().post("/api/extlib/import", data={"group": "社团B"})
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] is True and d["done"] == 1
    assert (ext_env["lib"] / "社团B" / "[社团B (画师乙)] 独作.zip").exists()

    r = _client().post("/api/extlib/import", query_string={"group": "社团A"})
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] is True and d["done"] == 1


def test_import_without_group_says_what_is_missing(ext_env):
    """「没传 group」和「名字不合法」必须是两条不同的话（3.9.17）。

    原来两者都回「缺少 group」，于是"社团名里带了斜杠"这种真原因被藏起来，
    排查只能靠猜是谁没传参。"""
    c = _client()
    r = c.post("/api/extlib/import", json={})
    d = r.get_json()
    assert r.status_code == 400 and "缺少 group" in d["message"]
    assert '"group"' in d["message"], "错误文案要顺手告诉调用方该怎么传"

    r = c.post("/api/extlib/import", json={"group": "社团A/../社团B"})
    d = r.get_json()
    assert r.status_code == 400
    assert "不合法" in d["message"] and "缺少" not in d["message"]

    r = c.post("/api/extlib/import", json={"group": 123})
    assert r.status_code == 400 and "不合法" in r.get_json()["message"], "非字符串也算名字不合法"


def test_import_reads_json_body_with_wrong_content_type(ext_env):
    """Content-Type 掉了也要认 JSON 体（3.9.17）。

    Werkzeug 的 `get_json(silent=True)` 只认 `application/json`；手机端某个 fetch 封装或中转
    把类型改成 `text/plain` 时它会返回 None，端点就当成"调用方没传 group"——用户看到 400
    「缺少 group」，实际请求里明明带着社团名。`panel.http.json_body` 兜住这一层。"""
    c = _client()
    r = c.post("/api/extlib/import", data=json.dumps({"group": "社团B"}),
               content_type="text/plain")
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] is True and d["done"] == 1, d
    assert os.path.isfile(os.path.join(ext_env["lib"], "社团B", "[社团B (画师乙)] 独作.zip"))


def test_import_whole_group_after_browsing_covers(ext_env, monkeypatch):
    """刚浏览过封面再点「导入全部」必须成功（3.9.16）。

    事故：封面墙/社团页每部封面都会让 `panel/archive.py::_archive_handle` 把 zip 的
    ZipFile 缓存进 `_archive_handles`（上限 8 个，不主动关）。Windows 上那个打开的句柄
    不带 FILE_SHARE_DELETE，`shutil.move` 直接 WinError 32 —— 用户先进社团看一眼封面、
    再点「导入全部」，正是被缓存句柄的那几部报「移动失败」，`ok: not failed` 于是整个
    社团显示导入失败。修法：移动前 `app._archive_quiesce([src])`，改用
    `app._move_with_retry`（与 services/manage.py、services/inbox.py 同一套）。
    """
    import routes.extlib as ex
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    quieted, moved = [], []
    real_quiesce, real_move = app._archive_quiesce, app._move_with_retry
    monkeypatch.setattr(app, "_archive_quiesce",
                        lambda ps, *a, **k: quieted.extend(ps) or real_quiesce(ps, *a, **k))
    monkeypatch.setattr(app, "_move_with_retry",
                        lambda s, d, *a, **k: moved.append(s) or real_move(s, d, *a, **k))

    c = _client()
    url = "/api/extlib/cover?group=社团A&work=[社团A (画师甲)] 新作"
    assert c.get(url).status_code == 200, "先按用户的操作顺序浏览封面（句柄随之缓存）"

    d = c.post("/api/extlib/import", json={"group": "社团A"}).get_json()
    src = str(ext_env["outer"] / "社团A" / "[社团A (画师甲)] 新作.zip")
    assert d["failed"] == [], "浏览过封面不该让整社团导入失败：%s" % (d["failed"],)
    assert d["ok"] is True and d["done"] == 1
    assert src in [os.path.abspath(p) for p in quieted], "移动前必须撒手本进程的压缩包句柄"
    assert src in [os.path.abspath(p) for p in moved], "移动必须走带重试的那条路"
    assert (ext_env["lib"] / "社团A" / "[社团A (画师甲)] 新作.zip").exists()
    assert not (ext_env["outer"] / "社团A" / "[社团A (画师甲)] 新作.zip").exists()
    with ex._PAGE_NAMES_LOCK:
        assert not [k for k in ex._PAGE_NAMES if k[0].lower() == os.path.abspath(src).lower()], \
            "源路径的页名缓存应随文件移走一起清掉"


def test_browsing_extlib_never_writes_library_index(ext_env, monkeypatch):
    """浏览外部库不许碰主库的扫描状态（`_state/library_index.json` 记着「最近入库」的记账）。

    事故（2026-11-11）：`_lib_root()` 当初图省事调了 `app.get_library()`，它会触发 SWR
    重扫并 `_index_save()`——一次测试跑完，真实的 747 个社团记账表被换成一条测试社团，
    全库的「最近入库」等于清零重算。
    """
    touched = []
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: touched.append(1))
    c = _client()
    assert c.get("/api/extlib/list").status_code == 200
    assert c.get("/api/extlib/group?name=社团A").status_code == 200
    assert c.get("/api/extlib/pages?group=社团A&work=[社团A (画师甲)] 新作").status_code == 200
    assert not os.path.exists(app.INDEX_FILE), "浏览外部库不该生成/覆盖主库的增量索引"


def test_page_hits_memory_cache_on_second_read(ext_env, monkeypatch):
    """同一页第二次必须走内存页缓存，不再解压 zip（与主库 `/page` 同一条流水线）。

    事故背景：外部库阅读一开始没有页缓存，手机"翻回去看""滚动模式来回看"每次都要
    重新解压 + 可能重新转码，体感明显比主库卡。
    """
    seen = []
    real = app._archive_read
    monkeypatch.setattr(app, "_archive_read", lambda p, n: seen.append(n) or real(p, n))
    c = _client()
    url = "/api/extlib/page?group=社团A&work=[社团A (画师甲)] 新作&n=0"
    assert c.get(url).status_code == 200
    assert c.get(url).status_code == 200
    assert len(seen) == 1, "第二次请求应命中页缓存，实际又解压了 %d 次" % len(seen)


def test_page_sends_img_mode_header(ext_env):
    """与主库同名响应头：手机上排查"到底发的原图还是低带宽图"就靠它。"""
    r = _client().get("/api/extlib/page?group=社团A&work=[社团A (画师甲)] 新作&n=0")
    assert r.status_code == 200
    assert r.headers.get("X-Img-Mode") == "orig"


def test_list_is_gzipped_when_client_asks(ext_env, monkeypatch):
    """清单 320 KB（279 社团 / 855 部）在手机上就是首屏等待，要按需 gzip。

    OkHttp / 浏览器默认都会带 Accept-Encoding: gzip 并自动解压，所以客户端不用改；
    这里守"带不带这个头"两条分支。
    """
    import routes.extlib as ex
    monkeypatch.setattr(ex, "GZIP_MIN", 0)     # 夹具里的库很小，压不到 2 KB 阈值，这里放行
    c = _client()
    plain = c.get("/api/extlib/list")
    assert plain.status_code == 200 and not plain.headers.get("Content-Encoding")
    gz = c.get("/api/extlib/list", headers={"Accept-Encoding": "gzip"})
    assert gz.headers.get("Content-Encoding") == "gzip"
    assert int(gz.headers["Content-Length"]) == len(gz.data)
    assert json.loads(gzip.decompress(gz.data))["total"] == json.loads(plain.data)["total"]


def test_stamp_added_is_monotonic_within_one_second(ext_env):
    """同一秒里已经记过一条时，再入库顺延 1 秒（3.8.4）。

    症状来源：从外部库导入两个社团，`int(time.time())` 让两者都是 15:24:21，
    「最近入库」只能靠名称补位 —— 用户看到的顺序与操作顺序不一致。
    """
    import time
    import routes.extlib_import as ex
    c = meta._connect()
    now = int(time.time())
    c.execute("insert or replace into works(key,group_name,name,path,size,mtime,pages,"
              "kind,circle,bare,added_at) values('X/1','X','1','/x/1.zip',1,1,1,"
              "'archive','X','',?)", (now,))
    assert ex._stamp_added(c) == now + 1, "同秒已有记录时必须顺延，否则两个社团并列"


def test_import_same_name_same_size_removes_source_copy(ext_env, monkeypatch):
    """主库已有同名**同体积**的副本：导入 = 把外部库这份删掉（移动，不留两份）。

    用户报障「导入到主库，外部库的作品不会消失」——旧实现把它当"跳过"，
    外部库那份原地不动，看起来就像导入没生效。
    """
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    for base in (ext_env["outer"], ext_env["lib"]):
        p = base / "社团C" / "同名.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"same-bytes")
    d = _client().post("/api/extlib/import",
                       json={"group": "社团C", "work": "同名"}).get_json()
    assert d["ok"] is True and d["done"] == 1
    assert not (ext_env["outer"] / "社团C" / "同名.zip").exists(), "同体积副本应被清掉"
    assert (ext_env["lib"] / "社团C" / "同名.zip").exists(), "主库那份不能动"


def test_import_same_name_different_size_is_refused(ext_env, monkeypatch):
    """同名不同体积 = 同名不同内容：既不删源也不覆盖主库，交回用户判断。"""
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    d = _client().post("/api/extlib/import",
                       json={"group": "社团A", "work": "[社团A (画师甲)] 已有"}).get_json()
    assert d["ok"] is False and "体积不同" in d["message"]
    assert (ext_env["outer"] / "社团A" / "[社团A (画师甲)] 已有.zip").exists(), "不能删源"


def test_import_single_prunes_emptied_dir(ext_env, monkeypatch):
    """搬空的外部库社团目录要删掉，不留空壳。"""
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    _zip(ext_env["outer"] / "社团D" / "[社团D (画师丙)] 独作.zip", 1)
    d = _client().post("/api/extlib/import",
                       json={"group": "社团D", "work": "[社团D (画师丙)] 独作"}).get_json()
    assert d["ok"] is True
    assert not (ext_env["outer"] / "社团D").exists(), "空壳社团应被清掉"


def test_import_normalizes_dirty_name(ext_env, monkeypatch):
    """外部库名字不规范时，导入主库要落成规范名（3.9.34）。

    外部库只是扫盘展示、从不改名，导入又是**移动**——原样搬等于把外部库的脏名字
    整个灌进主库。这是"主库被污染"的主通道：汉化组挂前面、`[無修正]` 挂后面、
    `｜` 当分隔符，全都跟着文件进了主库，还一路写进索引与数据库。
    """
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)
    dirty = "[山樱汉化] [社团E (画师丁)] 夏天的记忆 [無修正]"
    _zip(ext_env["outer"] / "社团E" / (dirty + ".zip"), 1)
    d = _client().post("/api/extlib/import",
                       json={"group": "社团E", "work": dirty}).get_json()
    assert d["ok"] is True, d
    want = "[無修正] [社团E (画师丁)] 夏天的记忆 【山樱汉化】"
    assert (ext_env["lib"] / "社团E" / (want + ".zip")).exists(), "主库要落到规范名上"
    assert not (ext_env["lib"] / "社团E" / (dirty + ".zip")).exists(), "脏名字不能进主库"
    assert not (ext_env["outer"] / "社团E" / (dirty + ".zip")).exists(), "源文件要移走"


def test_delete_work_then_whole_circle(ext_env):
    """删除作品 / 整个社团：只动外部库，主库同名的作品必须完好。"""
    c = _client()
    d = c.post("/api/extlib/delete",
               json={"group": "社团B", "work": "[社团B (画师乙)] 独作"}).get_json()
    assert d["ok"] is True
    assert not (ext_env["outer"] / "社团B" / "[社团B (画师乙)] 独作.zip").exists()
    assert (ext_env["outer"] / "社团B" / "说明.txt").exists(), "非作品文件不该被殃及"

    d = c.post("/api/extlib/delete", json={"group": "社团A"}).get_json()
    assert d["ok"] is True
    assert not (ext_env["outer"] / "社团A").exists()
    assert (ext_env["lib"] / "社团A" / "[社团A (画师甲)] 已有.zip").exists(), "主库不能被碰"


def test_delete_refuses_paths_outside_extlib(ext_env):
    """`group=../lib` 之类越界请求必须拒绝，且碰不到主库文件。"""
    d = _client().post("/api/extlib/delete",
                       json={"group": "../lib", "work": "x"}).get_json()
    assert d["ok"] is False
    assert (ext_env["lib"] / "社团A" / "[社团A (画师甲)] 已有.zip").exists()


# ---------------- 外部库自身的命名规范化（3.9.34）----------------

def test_normalize_renames_dirty_names(ext_env):
    """外部库也能治脏名字：汉化组前置、`[無修正]` 后置、`｜` 分隔都归位。"""
    dirty = "[山樱汉化] [社团F (画师戊)] 夏天的记忆 [無修正]"
    _zip(ext_env["outer"] / "社团F" / (dirty + ".zip"), 1)
    d = _client().post("/api/extlib/normalize", json={"group": "社团F"}).get_json()
    assert d["ok"] is True, d
    assert d["renamed"] == 1 and d["kept"] == 0
    want = "[無修正] [社团F (画师戊)] 夏天的记忆 【山樱汉化】"
    assert (ext_env["outer"] / "社团F" / (want + ".zip")).exists(), d["samples"]


def test_normalize_leaves_clean_names_alone(ext_env):
    """本来已规范的不能被动：重复点一次不该产生任何改名。"""
    d = _client().post("/api/extlib/normalize", json={"group": "社团A"}).get_json()
    assert d["ok"] is True, d
    assert d["renamed"] == 0 and d["kept"] == 2


def test_normalize_single_work_only_touches_it(ext_env):
    """传了 work 就只改这一部，同社团其它作品不动。"""
    dirty = "[山樱汉化] [社团G (画师己)] 冬天的记忆 [無修正]"
    other = "[山樱汉化] [社团G (画师己)] 秋天的记忆 [無修正]"
    _zip(ext_env["outer"] / "社团G" / (dirty + ".zip"), 1)
    _zip(ext_env["outer"] / "社团G" / (other + ".zip"), 1)
    d = _client().post("/api/extlib/normalize",
                       json={"group": "社团G", "work": dirty}).get_json()
    assert d["ok"] is True and d["renamed"] == 1
    assert (ext_env["outer"] / "社团G" / (other + ".zip")).exists(), "另一部不能被动"


def test_swap_name_normalizes_what_the_source_gave(tmp_path):
    """站点给的名字是原始形态，换源落盘前要过规范化（3.9.34）。

    `swap_name` 在 `services/refsettle.py` 里，归这个域——放这儿是因为
    `test_extlib_refetch.py` 已经贴着 F005 预算。
    """
    from services import refsettle
    old = str(tmp_path / "[社团A (画师甲)] 夏天的记忆.zip")
    got = str(tmp_path / "[山樱汉化] [社团A (画师甲)] 夏天的记忆 [無修正].zip")
    want = os.path.join(str(tmp_path), "[無修正] [社团A (画师甲)] 夏天的记忆 【山樱汉化】.zip")
    assert refsettle.swap_name(old, got) == want
