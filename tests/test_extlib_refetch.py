# -*- coding: utf-8 -*-
"""外部库「重新获取」回归（3.9.0）：跨站按裸标题找同名作品，下载后替换原包。

守四件事：
  1. 裸标题相似度能把"短标题蹭长标题"压下去（否则会下错作品）；
  2. 换源成功后：原包被搬进 `_rescue`、新包占用原路径、状态 ok；
  3. 新包页数更少 → **不替换**（宁可不换，也不能把整本换残）；
  4. 端点层的路径守卫：`group=../..` 这类越界请求一律 404，碰不到主库。

站点搜索/下载全部打桩——真跑要联网，且会往真实收件箱落包。
"""
import json
import os
import sys
import threading
import time
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from services import crawl_probe_sites as sites  # noqa: E402
from services import extlib_refetch as ref  # noqa: E402

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d4944415478da63f8ffff3f0005fe02fea735d1a20000000049454e44ae426082")


def _png(w, h):
    """指定像素尺寸的 PNG（分辨率判据要能测，1×1 的图测不出来）。"""
    import io as _io
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


def _zip(path, pages, size=(1, 1)):
    path = str(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = _PNG if size == (1, 1) else _png(*size)
    with zipfile.ZipFile(path, "w") as z:
        for i in range(pages):
            z.writestr("%03d.png" % (i + 1), data)
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    outer = tmp_path / "outer"
    target = _zip(outer / "社团A" / "[社团A (画师甲)] 夏天的记忆 [中国翻訳].zip", 4)
    monkeypatch.setitem(app.CFG, "root", str(lib))
    monkeypatch.setitem(app.CFG, "extlib_root", str(outer))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(ref, "_rescue_root", lambda: str(tmp_path / "rescue"))
    monkeypatch.setattr(ref, "_after_replace", lambda path, new="", scope="extlib": None)   # 收件箱/缓存收尾与本用例无关
    monkeypatch.setattr(ref, "_JOB", dict(ref._JOB, running=False))
    from services import refsettle
    monkeypatch.setattr(refsettle, "RENAME_FILE", str(tmp_path / "refetch_names.json"))
    yield {"lib": lib, "outer": outer, "target": str(target), "tmp": tmp_path}
    with ref._LOCK:
        ref._JOB["running"] = False


def _run_with(monkeypatch, env, cand_title, new_pages, new_size_pad=6000, new_size=(1, 1)):
    """把 search/download 换成固定候选，同步跑完 _run，返回 job 快照。"""
    monkeypatch.setattr(ref, "_collect", lambda term, circle, want: [{
        "site": "ehentai", "aid": 42, "title": cand_title, "pages": new_pages,
        "token": "tok", "score": 0.92, "bare": cand_title,
    }])

    def fake_download(cand, on_progress=None):
        p = env["tmp"] / "dl" / ("%s.zip" % cand["aid"])
        _zip(p, new_pages, new_size)
        with open(str(p), "ab") as fh:          # 让体积可控（页数相同也能比出大小）
            fh.write(b"\0" * new_size_pad)
        return str(p), None

    monkeypatch.setattr(ref, "_download", fake_download)
    ref._reset(env["target"], "社团A", os.path.basename(env["target"])[:-4], "夏天的记忆与约定")
    ref._run(env["target"], "社团A", os.path.basename(env["target"])[:-4],
             "夏天的记忆与约定", "社团A", ["ehentai"])
    return ref.status()


def test_similarity_rejects_short_title_borrowing_long_one():
    """短标题不能靠"全被包含"拿高分：否则搜「夏」会把整本别的作品当命中。"""
    full = "夏天的记忆 特别篇 完全版 附录"
    assert ref.similarity("夏天的记忆与约定", "夏天的记忆与约定") > 0.99
    assert ref.similarity("夏天的记忆与约定", full) < 0.8
    assert ref.similarity("完全无关的标题", "夏天的记忆与约定") < 0.3


def test_refetch_replaces_archive_and_keeps_backup(env, monkeypatch):
    job = _run_with(monkeypatch, env, "夏天的记忆 完全版", 6)
    assert job["ok"] is True, job["message"]
    assert job["site"] == "ehentai" and job["pagesNew"] == 6
    # 新包占了原路径（同名，页数变 6）
    with zipfile.ZipFile(env["target"]) as z:
        assert len(z.namelist()) == 6
    bak = list((env["tmp"] / "rescue").rglob("*.zip"))
    assert len(bak) == 1, "原包必须留在 _rescue 里"
    with zipfile.ZipFile(str(bak[0])) as z:
        assert len(z.namelist()) == 4, "备份的应是原包（4 页）"


def test_refetch_allows_fewer_pages(env, monkeypatch):
    """3.9.3 用户要求取消页数限制：新包 2 页也允许换，只在说明里写出原包页数。

    之前这条是"页数少 → 拒绝"（3.9.0 的防残本策略），现在只作提示——同一部作品在
    不同站点常被拆卷/合卷，页数少不等于缺页，该由人看卡片决定。
    """
    job = _run_with(monkeypatch, env, "夏天的记忆 完全版", 2)
    assert job["ok"] is True, job["message"]
    assert "原包 4 页" in job["message"]
    with zipfile.ZipFile(env["target"]) as z:
        assert len(z.namelist()) == 2, "新包必须已经占位"
    assert list((env["tmp"] / "rescue").rglob("*.zip")), "替换后原包要留备份"


def test_refetch_endpoint_guards_paths(env):
    """`group=../lib` 不能把主库里的文件当成外部库作品去替换。"""
    c = app.app.test_client()
    r = c.post("/api/extlib/refetch", json={"group": "../lib", "work": "x"})
    assert r.status_code == 404
    r = c.post("/api/extlib/refetch", json={"group": "社团A", "work": "../../etc/passwd"})
    assert r.status_code == 404


def test_refetch_status_endpoint_shape(env):
    c = app.app.test_client()
    d = c.get("/api/extlib/refetch/status").get_json()
    assert d["ok"] is True
    for k in ("running", "phase", "message", "ok", "pagesOld", "pagesNew"):
        assert k in d["job"]


def test_similarity_accepts_bilingual_fragment():
    """中日双语标题：候选只含其中一种写法时，靠片段命中托到 0.78（案例 2 的实测形态）。

    反例同样重要——片段太短（<6 字）不参与，否则「夏天」这种词会到处命中。
    """
    t = "小小的新娘 小さな花嫁"
    got = ref.similarity(t, "[BLVEFO9] 小さな花嫁 (りゅうおうのおしごと!)")
    assert 0.6 <= got < 0.78, "片段命中要给分，但不能给到整串相同的分数：%s" % got
    assert ref.similarity("夏 短", "[别人] 夏 短 完全版 附录 特典") < 0.9


def test_generic_single_word_is_refused_before_matching():
    """通用词标题（OMAKEBON = 附赠本）必须在匹配前就被拒绝。

    事故预演：真实库里有 `(C104) [...] OMAKEBON (...)`；`C94 Omakebon` 与它的
    字符串相似度能算到 0.74 —— 光靠标题根本分不清是两部不同的本子。
    两道防线：`_same_work` 挡住"差出集号"，`_too_generic` 挡住"泛到没法搜"。
    """
    assert ref._same_work("OMAKEBON", "C94 Omakebon") is False   # 差出 C94 这个集号
    assert ref._too_generic("OMAKEBON") is True
    assert ref._too_generic("C94") is True
    assert ref._too_generic("小小的新娘 小さな花嫁") is False
    assert ref._too_generic("だから僕は家庭教師を辞めた") is False


def test_series_volume_is_not_the_same_work():
    """同社团同系列的**另一篇**不算同一部（2026-11-15 错换事故的回归）。

    实测：`(C102) … 閑話 -ふわふわドーム編` 被换上 `(C103) … 閑話 -ハンドメイドの章-`，
    相似度 0.667 —— 旧阈值 0.55 一路放行，页数还都是 19 页，质量校验全过。
    """
    old = "TSロリおじさんの冒険 閑話 -ふわふわドーム編"
    new = "TSロリおじさんの冒険 閑話 -ハンドメイドの章-"
    assert ref.similarity(old, new) < ref.MIN_SCORE, "分数本身就该被 0.90 挡住"
    assert ref._same_work(old, new) is False, "差的是篇章名，不能当同一部"
    assert ref._same_work(old, old) is True
    assert ref._same_work("夏天的记忆与约定", "夏天的记忆与约定") is True
    # 纯拉丁差异（版本标记）放行；中日文/数字差异一律不放行
    assert ref._same_work("the long summer memory of us",
                          "the long summer memory of us dl") is True
    assert ref._same_work("夏天的记忆", "夏天的记忆 完全版") is False


def test_refetch_prefers_higher_resolution_even_if_smaller(env, monkeypatch):
    """分辨率更高就换：体积小 20% 不是拒绝理由（同原图不同压缩）。

    原包 1×1（模拟低清重采样），新包 40×56 且体积更小 —— 观感取决于像素尺寸，
    这条是"换源"真正的判据。
    """
    job = _run_with(monkeypatch, env, "夏天的记忆与约定 完全版", 4,
                    new_size_pad=0, new_size=(40, 56))
    assert job["ok"] is True, job["message"]
    with zipfile.ZipFile(env["target"]) as z:
        from PIL import Image
        with Image.open(__import__("io").BytesIO(z.read(z.namelist()[0]))) as im:
            assert im.size == (40, 56), im.size


def test_search_site_reports_failure_separately_from_empty(monkeypatch):
    """搜索失败要带原因返回，不能和「这个站确实没有」混成同一个空列表（3.9.22）。

    来由：31 条 no_source 里混着 N站 超时的——搜索线程挂了，报告写的是"没有可用候选"，
    于是既误判成"站上没这部"，也不会被 --retry-failed 当成网络故障重跑。
    """
    def boom(*_a, **_k):
        raise TimeoutError("N站搜索超时（30s，站点不可达或代理异常）")

    monkeypatch.setattr(sites, "search", boom)

    rows, err = ref._search_site("nhentai", "标题")

    assert rows == []
    assert err and err.startswith("N站") and "超时" in err, err


def test_search_site_empty_result_is_not_a_failure(monkeypatch):
    """真搜到 0 条不是失败（否则全部作品都会被记成网络故障）。"""
    monkeypatch.setattr(sites, "search", lambda *_a, **_k: {"works": []})

    rows, err = ref._search_site("nhentai", "标题")

    assert rows == [] and err is None


def test_verify_accepts_smaller_zip_when_resolution_matches(tmp_path):
    """分辨率相同、体积小 30% 仍要换（3.9.22）。

    带水印的旧包多是汉化组二次压制（水印层 + 重新编码本身占体积），干净原版压得
    更小是常态。旧判据"分辨率相同且体积更小就不换"实测挡掉了好源：
    `囚禁于梦幻岛之中` 原包 80 页 39.6MB，N站干净源 96 页 33.7MB，只差体积就被拒。
    """
    z = _zip(tmp_path / "clean.zip", 4, (40, 56))
    size = os.path.getsize(z)

    ok, note, hard = ref._verify(4, int(size / 0.7), (40, 56), z)

    assert ok is True, note
    assert hard is False


def test_verify_still_refuses_halved_zip(tmp_path):
    """体积腰斩（只有原包 40%）仍然拒：那是缺页或重度重压，不是"压得更好"。"""
    z = _zip(tmp_path / "tiny.zip", 4, (40, 56))
    size = os.path.getsize(z)

    ok, note, _hard = ref._verify(4, int(size / 0.4), (40, 56), z)

    assert ok is False and "只有原包" in note, note


def test_refetch_refuses_lower_resolution(env, monkeypatch):
    """新源分辨率更低 → 拒绝，哪怕页数一样多。"""
    big = env["tmp"] / "hi.zip"
    _zip(big, 4, (60, 84))
    ref_target = env["target"]
    import shutil as sh
    sh.copyfile(str(big), ref_target)          # 把"原包"换成高分辨率版本
    job = _run_with(monkeypatch, env, "夏天的记忆与约定 完全版", 4,
                    new_size_pad=20000, new_size=(1, 1))
    assert job["ok"] is False and "分辨率更低" in job["message"]
    with zipfile.ZipFile(ref_target) as z:
        from PIL import Image
        with Image.open(__import__("io").BytesIO(z.read(z.namelist()[0]))) as im:
            assert im.size == (60, 84), "原包必须原样保留"


# ---------------- 3.9.1：搜索下载器「换源替换」 ----------------
# 交互改了：不再由服务端替用户挑源。这里守三件事——
#   ① 词条是**日文裸标题**（双语标题只取日文那段，站点上认这个）；
#   ② 用户选的那个 aid 能被下载并替换（pick 端点闭环）；
#   ③ 质量不如原包时先回 needForce，确认后带 force 才换（硬伤则永远不换）。


def _wait_idle(timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        st = ref.status()
        if not st["running"]:
            return st
        time.sleep(0.02)
    return ref.status()


def test_search_term_picks_japanese_part_of_bilingual_title():
    # `｜` 分隔的中日双语：站点上认日文那半，只给它
    assert ref.search_term("[社团A (画师甲)] 小小的新娘｜小さな花嫁 [中国翻訳]") == "小さな花嫁"
    assert ref.search_term("[社团A] だから僕は家庭教師を辞めた [DL版]") == "だから僕は家庭教師を辞めた"
    # 纯中文标题没有日文可挑，原样给出（不做任何改写，用户还能自己改）
    assert ref.search_term("[社团A] 夏天的记忆 前篇 [中国翻訳]") == "夏天的记忆 前篇"
    # 空格分隔的双语不切（日文标题本身常含空格，切开只会丢信息）：整串给出
    assert ref.search_term("[社团A] 小小的新娘 小さな花嫁 [中国翻訳]") == "小小的新娘 小さな花嫁"


def test_search_term_keeps_issue_numbers_and_subtitles():
    """编号与副标题是"同一部作品哪一版"的区分点，换源词条不能像 djc_parse 那样清掉。

    实测形态：`IRIS33 熱対策は難しい!`、`男の娘とこいぬの乱れた性活 2日目`、
    `TSロリおじさんの冒険 閑話 -ふわふわドーム編` —— 3.9.1 用 `analyze_filename().title`
    时这些前缀/后缀全被截掉，用户看到的就是"搜索栏里填的标题不对"。
    """
    assert ref.search_term("(C94) [Awareness (藍川とうま)] IRIS33 熱対策は難しい! 【山樱汉化】") \
        == "IRIS33 熱対策は難しい!"
    assert ref.search_term("(C92) [DOGYEAR (九条だんぼ)] 男の娘とこいぬの乱れた性活 2日目 【绅士仓库汉化】") \
        == "男の娘とこいぬの乱れた性活 2日目"
    assert ref.search_term(
        "(C102) [Asunaro Neat. (ろんな)] TSロリおじさんの冒険 閑話 -ふわふわドーム編 【SAN个人汉化】") \
        == "TSロリおじさんの冒険 閑話 -ふわふわドーム編"


def test_search_term_keeps_japanese_comma():
    """日文标题里的顿号是**正文**，不是双语分隔（3.9.26 实测把主语切掉了）。

    `(C103) [K+W (ささちん)] 「先生、みんなには内緒ですよ？」` 曾被切成
    `みんなには内緒ですよ？」`——`先生、` 丢掉后，与 E站 title_jpn 的裸标题
    `先生、みんなには内緒ですよ?` 只差 0.84，被 0.90 门槛拦下，40 部一部都没匹配上。
    """
    assert ref.search_term(
        "(C103) [K+W (ささちん)] 「先生、みんなには内緒ですよ？」 【白杨汉化组】") \
        == "先生、みんなには内緒ですよ？"
    # 冒号同样是正文（`标题：副标题`），切了也会丢信息
    assert ref.search_term("[社团A] 夏の思い出：前編 [DL版]") == "夏の思い出：前編"
    # 真正的双语仍按 `｜` 切
    assert ref.search_term("[社团A] 中文标题｜日本語のタイトル [中国翻訳]") == "日本語のタイトル"


def test_search_term_strips_decorative_quotes():
    """两端装饰引号是排版，不是标题：带着去搜，站点把引号当字面量。"""
    assert ref._bare_name("「先生、みんなには内緒ですよ？」") == "先生、みんなには内緒ですよ？"
    assert ref._bare_name("『夏の思い出』") == "夏の思い出"


def test_term_endpoint_gives_bare_title_and_meta(env):
    import urllib.parse as up
    c = app.app.test_client()
    work = os.path.basename(env["target"])[:-4]
    d = c.get("/api/extlib/refetch/term?group=%s&work=%s"
              % (up.quote("社团A"), up.quote(work))).get_json()
    assert d["ok"] is True and d["term"] == "夏天的记忆", d
    assert d["pages"] == 4 and len(d["wh"]) == 2 and d["size"] > 0


def test_term_endpoint_guards_paths(env):
    c = app.app.test_client()
    assert c.get("/api/extlib/refetch/term?group=../lib&work=x").status_code == 404
    assert c.get("/api/extlib/refetch/term?group=社团A&work=../../etc/passwd").status_code == 404


def _fake_dl(env, pages, size=(1, 1), pad=6000):
    def f(cand, on_progress=None):
        p = env["tmp"] / "dl" / ("%s.zip" % cand["aid"])
        _zip(p, pages, size)
        with open(str(p), "ab") as fh:
            fh.write(b"\0" * pad)
        return str(p), None
    return f


def test_pick_endpoint_replaces_with_the_chosen_source(env, monkeypatch, pick_site):
    monkeypatch.setattr(ref, "_download", _fake_dl(env, 6))
    c = app.app.test_client()
    work = os.path.basename(env["target"])[:-4]
    d = c.post("/api/extlib/refetch/pick",
               json={"group": "社团A", "work": work, "site": "wnacg", "aid": 7,
                     "title": "夏天的记忆 完全版", "pages": 6}).get_json()
    assert d["ok"] is True, d
    st = _wait_idle()
    assert st["ok"] is True and st["message"].startswith("已替换"), st["message"]
    with zipfile.ZipFile(env["target"]) as z:
        assert len(z.namelist()) == 6, "选中源的包必须已经占用原路径"


def test_pick_asks_before_lower_resolution_then_force(env, monkeypatch, pick_site):
    """人工换源时"画质差一点"由人拍板；服务端只负责先问一句，不擅自替他换。"""
    import shutil as sh
    hi = env["tmp"] / "hi.zip"
    _zip(hi, 4, (60, 84))
    sh.copyfile(str(hi), env["target"])
    monkeypatch.setattr(ref, "_download", _fake_dl(env, 4, size=(1, 1), pad=20000))
    c = app.app.test_client()
    work = os.path.basename(env["target"])[:-4]
    body = {"group": "社团A", "work": work, "site": "wnacg", "aid": 8,
            "title": "夏天的记忆 低清", "pages": 4}
    assert c.post("/api/extlib/refetch/pick", json=body).get_json()["ok"]
    st = _wait_idle()
    assert st["ok"] is False and st["needForce"] is True, st
    assert "分辨率更低" in st["message"]
    body["force"] = True                     # 用户看完卡片后确认
    assert c.post("/api/extlib/refetch/pick", json=body).get_json()["ok"]
    assert _wait_idle()["ok"] is True


def test_pick_refuses_a_corrupt_package_even_with_force(env, monkeypatch, pick_site):
    """损坏包（读不出页）是唯一的硬伤：没有 needForce，带 force 也不换。"""
    def fake(cand, on_progress=None):
        p = env["tmp"] / "dl" / ("%s.zip" % cand["aid"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"not a zip at all")
        return str(p), None

    monkeypatch.setattr(ref, "_download", fake)
    c = app.app.test_client()
    work = os.path.basename(env["target"])[:-4]
    body = {"group": "社团A", "work": work, "site": "wnacg", "aid": 9,
            "title": "夏天的记忆 残本", "pages": 2, "force": True}
    assert c.post("/api/extlib/refetch/pick", json=body).get_json()["ok"]
    st = _wait_idle()
    assert st["ok"] is False and st["needForce"] is False
    assert "读不出页" in st["message"]


# ---------------- 3.9.4：失败原因说人话 ----------------
# 用户原话："弹窗提醒是个很长的代码"。前端是把 message 原样弹出来的，而服务端当时
# 直接透传了 urllib 的异常串——既看不出是网络问题，也不知道下一步做什么。

_SSL_EOF = ("URLError <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred "
            "in violation of protocol (_ssl.c:1016)>")


def test_net_error_is_translated_to_plain_words():
    from common import humanize_net_error as h
    assert h(_SSL_EOF) == "站点连接被中断（TLS 握手失败），稍后重试或换一个站点"
    assert h("URLError <urlopen error timed out>").startswith("站点响应超时")
    assert "404" in h("HTTP Error 404: Not Found")
    assert "解析失败" in h("URLError [Errno 11001] getaddrinfo failed")
    assert h("") == "下载失败"
    # 认不出来的异常也必须切短，不能整段甩给界面
    out = h("X" * 300)
    assert len(out) <= 45 and out.endswith("…")
    # JM 的 CDN 主机名里就带 proxy：不能被误判成"代理不可用"
    assert "代理" not in h("URLError Connection refused: cdn-msp2.jmapiproxy2.cc")


def test_pick_failure_reports_readable_reason(env, monkeypatch, pick_site):
    """下载失败时给界面的必须是短句，原始异常只进日志。"""
    monkeypatch.setattr(ref, "_download", lambda cand, on_progress=None: (None, _SSL_EOF))
    c = app.app.test_client()
    work = os.path.basename(env["target"])[:-4]
    assert c.post("/api/extlib/refetch/pick",
                  json={"group": "社团A", "work": work, "site": "wnacg",
                        "aid": 11, "title": "夏天的记忆", "pages": 4}).get_json()["ok"]
    st = _wait_idle()
    assert st["ok"] is False
    assert "urlopen" not in st["message"] and "<" not in st["message"], st["message"]
    assert "wnacg" in st["message"] and "连接被中断" in st["message"], st["message"]
    assert len(st["message"]) < 40, st["message"]


def test_locked_target_does_not_fail_the_refetch(env, monkeypatch):
    """3.9.12 报障：旧包被阅读器占着 → 换源不能整个失败。

    语义：新包已下载校验通过 = 任务成功（界面上"已完成"），但**文件暂时不换**，
    旧包原地继续可读；落地交给 refswap，等退出阅读/句柄释放后自动完成。
    用一个返回 pending 的 `_replace` 打桩模拟"被占用"——真实的占用语义在
    tests/test_refswap.py 里用真句柄测（Windows 专用）。
    """
    monkeypatch.setattr(ref, "_replace", lambda old, new, dest=None, scope="extlib": ("", True))
    job = _run_with(monkeypatch, env, "夏天的记忆 完全版", 6)
    assert job["ok"] is True, job["message"]
    assert job.get("pendingSwap") is True
    assert "阅读器占用" in job["message"]
    with zipfile.ZipFile(env["target"]) as z:
        assert len(z.namelist()) == 4, "还没落地时旧包必须原地不动"


def test_reader_close_endpoint_releases_handle(env, monkeypatch):
    """退出阅读端点：不存在的作品也要 200（不能因为清理失败把退出流程弄挂）。"""
    c = app.app.test_client()
    r = c.post("/api/reader/close", json={"group": "社团A", "work": "不存在的作品"})
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_reset_clears_pending_swap_flag(env):
    """上一部的 pendingSwap 不能泄到下一次任务——否则这次正常替换也显示"等占用释放"。"""
    with ref._LOCK:
        ref._JOB["pendingSwap"] = True
    ref._reset(env["target"], "社团A", "作品", "夏天的记忆")
    assert ref._JOB["pendingSwap"] is False


def test_replaced_source_takes_its_own_name(env, monkeypatch):
    """3.9.13 用户要求：换源时作品名一起换。

    同一部作品换到别的站常换了汉化组 / 修正状态 / 版本，这些差异都写在文件名里。
    沿用旧名字等于让作品名撒谎，所以新包直接落在**新源自己的文件名**上。
    """
    new_name = "[無修正] [社团A (画师甲)] 夏天的记忆 完全版"
    monkeypatch.setattr(ref, "_collect", lambda term, circle, want: [{
        "site": "ehentai", "aid": 42, "title": "夏天的记忆 完全版", "pages": 6,
        "token": "tok", "score": 0.92, "bare": "夏天的记忆 完全版",
    }])

    def fake_download(cand, on_progress=None):
        p = env["tmp"] / "dl" / (new_name + ".zip")
        _zip(p, 6)
        return str(p), None

    monkeypatch.setattr(ref, "_download", fake_download)
    work = os.path.basename(env["target"])[:-4]
    ref._reset(env["target"], "社团A", work, "夏天的记忆与约定")
    ref._run(env["target"], "社团A", work, "夏天的记忆与约定", "社团A", ["ehentai"])
    job = ref.status()

    assert job["ok"] is True, job["message"]
    assert job["renamed"] is True and job["nameNew"] == new_name
    assert "已改名为" in job["message"]
    dest = os.path.join(os.path.dirname(env["target"]), new_name + ".zip")
    assert os.path.exists(dest), "新包要落在新名字上"
    assert not os.path.exists(env["target"]), "旧名字不能留着（同目录会变成两部作品）"
    with zipfile.ZipFile(dest) as z:
        assert len(z.namelist()) == 6


def test_placeholder_download_name_keeps_the_old_name(env, monkeypatch):
    """站点只给 `42.zip` 这类占位名时**不改名**：那会把作品名毁成一个数字。

    改名只在"新文件名看起来像作品名"时发生（`_usable_stem`）；换包本身照常完成。
    """
    job = _run_with(monkeypatch, env, "夏天的记忆 完全版", 6)
    assert job["ok"] is True, job["message"]
    assert job["renamed"] is False and job["nameNew"] == ""
    assert os.path.exists(env["target"]), "占位名不该把旧名字换掉"
    assert "已改名为" not in job["message"]


def test_swap_name_rejects_junk_and_keeps_same_name(tmp_path):
    """`swap_name` 的三个边界：占位名不改、同名不改、撞名顺延。"""
    old = str(tmp_path / "[社团A] 夏天的记忆.zip")
    assert ref.swap_name(old, str(tmp_path / "aid99.zip")) == old
    assert ref.swap_name(old, str(tmp_path / "42.zip")) == old
    new_ok = str(tmp_path / "[無修正] [社团A] 夏天的记忆.zip")
    assert ref.swap_name(old, new_ok) == new_ok
    (tmp_path / "[無修正] [社团A] 夏天的记忆 (2).zip").write_bytes(b"x")
    (tmp_path / "[無修正] [社团A] 夏天的记忆.zip").write_bytes(b"y")
    assert ref.swap_name(old, new_ok).endswith("(3).zip")


# ---------------- 改名后的监控面板初始化（3.9.15）----------------

def test_status_reports_current_work_name_after_rename(env, monkeypatch):
    """改名后 status 要同时下发"发起时的名字"和"磁盘上现在的名字"。

    只给 work（旧名）的话，APP 回跳 / 刷新后的页面拿旧名去问 term，必然 404 →
    横幅卡在「读取中…」、监控面板初始化不了。
    """
    new_name = "[無修正] [社团A (画师甲)] 夏天的记忆 完全版"
    monkeypatch.setattr(ref, "_collect", lambda term, circle, want: [{
        "site": "ehentai", "aid": 42, "title": "夏天的记忆 完全版", "pages": 6,
        "token": "tok", "score": 0.92, "bare": "夏天的记忆 完全版"}])
    monkeypatch.setattr(ref, "_download", lambda cand, on_progress=None: (
        _zip(env["tmp"] / "dl" / (new_name + ".zip"), 6), None))
    old_work = os.path.basename(env["target"])[:-4]
    ref._reset(env["target"], "社团A", old_work, "夏天的记忆与约定")
    assert ref.status()["workNow"] == old_work, "任务刚开始时两个名字一致"
    ref._run(env["target"], "社团A", old_work, "夏天的记忆与约定", "社团A", ["ehentai"])
    job = ref.status()
    assert job["ok"] is True, job["message"]
    assert job["work"] == old_work and job["workNow"] == new_name


def test_resolve_refetch_follows_the_rename(monkeypatch):
    """旧链接（改名前的名字）要能兜到当前文件，且只兜这一次。"""
    import routes.extlib as ex
    import routes.extlib_fetch as rf

    calls = []

    def fake_resolve(g, w):
        calls.append((g, w))
        return (None, "", "") if w == "旧名" else ("D:/outer/G/新名.zip", g, w)

    monkeypatch.setattr(ex, "_resolve", fake_resolve)
    monkeypatch.setattr(ref, "status", lambda: {
        "group": "G", "work": "旧名", "renamed": True, "workNow": "新名"})
    hit = rf._resolve_refetch("G", "旧名")
    assert hit[2] == "新名" and hit[3] == "旧名",         "路径要指向改名后的文件，任务快照仍用发起时的名字"
    assert calls == [("G", "旧名"), ("G", "新名")]


def test_resolve_refetch_never_bypasses_the_path_guard(monkeypatch):
    """没有改名映射时，找不到的名字仍是找不到——兜底不能变成越权入口。"""
    import routes.extlib as ex
    import routes.extlib_fetch as rf

    monkeypatch.setattr(ex, "_resolve", lambda g, w: (None, "", ""))
    monkeypatch.setattr(ref, "status", lambda: {
        "group": "别的社团", "work": "别的作品", "renamed": False, "workNow": ""})
    assert rf._resolve_refetch("G", "../etc/passwd")[:3] == (None, "", "")


def test_rename_alias_survives_a_panel_restart(env, monkeypatch):
    """**报障正题**：发布新版必须重启，而 `_JOB` 只在内存里。

    改名映射不落盘的话，重启后浏览器历史 / APP 回跳里的旧名会重新变成 404，
    横幅又卡在「读取中…」。这里跑一次真实改名替换，然后模拟快照被清空。
    """
    import urllib.parse as up
    import routes.extlib_fetch as rf
    from services import refsettle

    new_name = "[無修正] [社团A (画师甲)] 夏天的记忆 完全版"
    monkeypatch.setattr(ref, "_collect", lambda term, circle, want: [{
        "site": "ehentai", "aid": 42, "title": "夏天的记忆 完全版", "pages": 6,
        "token": "tok", "score": 0.92, "bare": "夏天的记忆 完全版"}])
    monkeypatch.setattr(ref, "_download", lambda cand, on_progress=None: (
        _zip(env["tmp"] / "dl" / (new_name + ".zip"), 6), None))
    old_work = os.path.basename(env["target"])[:-4]
    ref._reset(env["target"], "社团A", old_work, "夏天的记忆与约定")
    ref._run(env["target"], "社团A", old_work, "夏天的记忆与约定", "社团A", ["ehentai"])
    assert ref.status()["ok"] is True
    assert refsettle.renamed_work("社团A", old_work) == new_name

    monkeypatch.setattr(ref, "status", lambda: {
        "group": "", "work": "", "renamed": False, "workNow": ""})   # 模拟重启后空快照
    hit = rf._resolve_refetch("社团A", old_work)
    assert hit[0] and hit[2] == new_name and hit[3] == old_work

    c = app.app.test_client()
    d = c.get("/api/extlib/refetch/term?group=%s&work=%s"
              % (up.quote("社团A"), up.quote(old_work)))
    assert d.status_code == 200 and d.get_json()["ok"] is True, \
        "重启后用旧链接初始化横幅仍会失败"
    assert d.get_json()["work"] == new_name


def test_rename_alias_never_invents_a_target(tmp_path, monkeypatch):
    """映射里没有的名字一律不放行——持久化不能变成绕过路径守卫的旁路。"""
    from services import refsettle
    monkeypatch.setattr(refsettle, "RENAME_FILE", str(tmp_path / "n.json"))
    assert refsettle.renamed_work("G", "不存在的作品") == ""
    refsettle.remember_rename("G", "", "新名")               # 空旧名不记
    assert refsettle.renamed_work("G", "") == ""
