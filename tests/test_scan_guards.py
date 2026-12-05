# -*- coding: utf-8 -*-
"""扫描判据守卫：`scan.py` 变异测试 43 个存活点的第一批。

来由：`scan.py` 84 个变异体只杀死 41 个（48.8%）。按函数归因后，最危险的是
`_work_belongs`——它是"这部作品能不能进文库"的总闸，`len(coop) >= 2` 改成 `<`
（合作判据整个反过来）813 个用例全绿；其次是 `_scan_dir_entry` 里
`e.path if circ == e.name else None`（决定"真实目录 vs 虚拟档案"，
改错就是 那个「最近入库排序不对」复发）。

本文件只收"改错了会静默错位"的判据；`scan_groups` 的进度标记、`build_group` 的
展示字段（`updated_at`/`total_bytes`）属于低价值点，暂不补。
"""
import os
import zipfile

import pytest

import app
from services import scan

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "circle_aliases", {})
    monkeypatch.setitem(app.CFG, "ignore_files", [])
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.state.known.clear()
    app.state.known.update({"ready": True, "circles": set(), "pc": {}})
    app.state.unfiled_paths.clear()
    yield root
    app.state.unfiled_paths.clear()


def _zip(path, n=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(n):
            z.writestr("%02d.jpg" % i, JPG)


def _group(name):
    return app.find_group(name)


# ---------------- _work_belongs：作品能不能进文库的总闸 ----------------

@pytest.mark.parametrize("work,expected", [
    ({"circle": "社团甲"}, True),                                    # 有社团词条
    ({"circle": "", "bare": "画师甲"}, True),                         # 有待定词条（兜底）
    ({"circle": "", "bare": "", "circles": ["社团甲", "社团乙"]}, True),   # 合作社团（≥2）
    ({"circle": "", "bare": "", "circles": ["社团甲"]}, False),        # 只有 1 个 → 不算合作
    ({"circle": "", "bare": "", "circles": []}, False),               # 什么词条都没有
    ({}, False),
])
def test_work_belongs_gate(lib_env, work, expected):
    """`len(coop) >= 2` 改成 `<` 会把这六种情况全反过来 —— 这是入库的总闸。

    后果不是报错，是"该进收件箱的进了文库"或"合作作品凭空消失"，两边都静默。
    """
    assert scan._work_belongs(work) is expected


# ---------------- _bucket_by_circle：作品该记在哪个社团名下 ----------------

def test_bucket_by_circle_splits_by_term_and_keeps_coop(lib_env):
    """有 circle 且非合作 → 按 circle 分桶（带 `_group`）；合作/无词条 → 留在目录名下。"""
    works = [
        {"name": "一", "circle": "社团甲", "circles": ["社团甲"]},
        {"name": "二", "circle": "", "circles": []},
        {"name": "三", "circle": "社团乙", "circles": ["社团甲", "社团乙"]},   # 合作：不预拆
    ]
    buckets = scan._bucket_by_circle(works, "实际目录")

    assert [w["name"] for w in buckets["社团甲"]] == ["一"]
    assert buckets["社团甲"][0]["_group"] == "实际目录", "按词条分桶的作品要记住真实目录"
    assert [w["name"] for w in buckets[""]] == ["二", "三"], "合作作品必须留给 _build_coop_groups 拆"
    assert "_group" not in buckets[""][0], "留在目录名下的作品不该被改写归属"


# ---------------- 作品体积：只剩压缩包，按文件大小 ----------------

def test_cached_size_uses_archive_file_size(lib_env, tmp_path):
    """体积口径：压缩包按包大小（3.7.124 起只剩这一种作品形态）。"""
    arc = tmp_path / "作品.zip"
    arc.write_bytes(b"x" * 120)
    assert app._cached_size(str(arc)) == 120


def test_cached_size_missing_file_is_zero(lib_env, tmp_path):
    """stat 不到（刚被移走）按 0，不让整轮扫描抛异常。"""
    assert app._cached_size(str(tmp_path / "不存在.zip")) == 0

# ---------------- _scan_dir_entry：真实目录 vs 虚拟档案 ----------------

def test_real_dir_only_when_term_matches_dirname(lib_env):
    """词条与目录同名 → 该档案有真实目录；词条来自别的目录 → 虚拟档案（`_real_dir=False`）。

    `e.path if circ == e.name else None` 里的 `==` 翻成 `!=`，两类会全部反向，
    而「最近入库」排序正是靠 `_real_dir` 区分"分区成立时间"和"文件时间"（的老 bug）。
    """
    root = lib_env
    # 必须用 `[社团 (画师)]` 格式：纯 `[X]` 会被解析成**画师**，走不到 circ == e.name 这个判断
    _zip(root / "社团甲" / "[社团甲 (画师丙)] 自己的.zip")
    _zip(root / "画师目录" / "[社团乙 (画师丙)] 别人的.zip")

    groups = {g["name"]: g for g in app.scan_groups(str(root))}

    assert "社团甲" in groups, "扫描没有认出社团甲：%s" % sorted(groups)
    assert groups["社团甲"]["_real_dir"] is True, "目录名与词条同名，应认作真实目录"
    assert groups["社团乙"]["_real_dir"] is False, "词条与所在目录不同名，应认作虚拟档案"


# ---------------- 文件夹作品已下线（3.7.124）----------------

def test_folder_with_images_is_not_a_work(lib_env):
    """目录里放散图**不再算作品** —— 只收集压缩包（用户要求：文库全为压缩包）。

    把这条改回"含图即作品"会让本地模式、导出、封面缓存重新长出一套 folder 分叉。
    """
    d = lib_env / "社团甲" / "散图作品"
    d.mkdir(parents=True)
    (d / "01.jpg").write_bytes(JPG)
    assert scan.collect_works_in_dir(str(lib_env / "社团甲")) == []


def test_collects_archives_below_containers(lib_env):
    """子目录仍作为容器往下找压缩包（下线 folder 不能把嵌套目录里的包一起丢掉）。"""
    d = lib_env / "社团甲" / "第一层" / "第二层"
    d.mkdir(parents=True)
    _zip(d / "[社团甲 (画师丙)] 深处的.zip")
    works = scan.collect_works_in_dir(str(lib_env / "社团甲"))
    assert [w["name"] for w in works] == ["[社团甲 (画师丙)] 深处的"], works
# ---------------- _identity_circles：合作社团去空/去重/黑名单 ----------------

def test_identity_circles_cleans_list(lib_env, monkeypatch):
    """去空、去重、去黑名单，且**保序**（顺序决定归档时的"第一社团"）。

    `if c and c not in out and not blacklisted` 改成 or，空串也会被收进来。
    """
    monkeypatch.setitem(app.CFG, "term_blacklist", ["测试黑名单社"])
    parsed = {"circles": ["社团甲", "", "社团甲", "测试黑名单社", " 社团乙 "]}
    assert scan._identity_circles(parsed) == ["社团甲", "社团乙"]


# ---------------- 一级目录的跳过规则 ----------------

def test_scan_skips_hidden_and_program_dirs(lib_env):
    """隐藏目录（`.` 开头）与程序目录（`_cache` 等）都不能被当成社团扫进来。

    `if e.name in IGNORE_DIRS or e.name.startswith(".")` 的 or 改成 and，就变成
    "只有两者同时满足才跳过"——`.trash` 会被当社团、`_cache` 里的作品会混进文库。
    """
    root = lib_env
    _zip(root / "社团甲" / "[社团甲 (画师丙)] 正片.zip")
    _zip(root / ".hidden" / "[隐藏社 (画师丙)] 不该出现.zip")
    _zip(root / "_cache" / "[缓存社 (画师丙)] 不该出现.zip")

    names = {g["name"] for g in app.scan_groups(str(root))}

    assert "社团甲" in names, "正常社团没被扫到：%s" % sorted(names)
    assert "隐藏社" not in names, "隐藏目录被当成社团扫进来了"
    assert "缓存社" not in names, "程序目录被当成社团扫进来了"


# ---------------- 根目录散包（虚拟社团）归组 ----------------

class _Entry:
    """scandir 条目的最小替身：_scan_loose 只用到 .name 与 .path。"""

    def __init__(self, p):
        self.path = str(p)
        self.name = os.path.basename(str(p))


def test_scan_loose_puts_single_circle_under_its_term(lib_env):
    """单社团散包归到它自己的词条名下。

    `term = w.get("circle") or ""` 的 or 翻成 and 会变成 `circle and ""` —— 有词条时
    反而取到空串，整包落进无名虚拟社团（页面上看不到、点进去 404）。
    """
    p = lib_env / "[社团甲 (画师丙)] 单人.zip"
    _zip(p)
    raw = []
    scan._scan_loose([_Entry(p)], raw)

    assert [n for n, _w, _d in raw] == ["社团甲"], raw
    assert raw[0][2] is None, "根目录散包没有真实目录"


def test_scan_loose_cross_references_coop_into_each_circle(lib_env):
    """合作社团散包要**同时**归入每个子社团，不造「A,B」合成组。

    `coop = [c for c in (circles or []) if c]` 与 `len(coop) >= 2` 两处任一改错，
    都会退回成拿 `circle` 原始串（"社团甲,社团乙"）当社团名，页面上多出一个假社团。
    """
    p = lib_env / "[社团甲、社团乙 (画师丙)] 合作.zip"
    _zip(p)
    raw = []
    scan._scan_loose([_Entry(p)], raw)

    assert {n for n, _w, _d in raw} == {"社团甲", "社团乙"}, raw
    assert all(d is None for _n, _w, d in raw)


def test_scan_entries_honors_ignore_files(lib_env, monkeypatch):
    """根目录 `ignore_files` 名单里的散包一律不进文库。

    `set(CFG.get("ignore_files") or [])` 的 or 翻成 and 会得到空集合——名单整个失效，
    被忽略的包照样建出社团。
    """
    monkeypatch.setitem(app.CFG, "ignore_files", ["[社团乙 (画师丙)] 跳过我.zip"])
    root = lib_env
    _zip(root / "[社团乙 (画师丙)] 跳过我.zip")
    _zip(root / "[社团甲 (画师丙)] 正常.zip")

    names = {g["name"] for g in app.scan_groups(str(root))}

    assert "社团甲" in names, "正常散包没被扫到：%s" % sorted(names)
    assert "社团乙" not in names, "忽略名单里的散包被扫进来了"


# ---------------- 社团别名归并 ----------------

def test_alias_merge_keeps_canonical_dir(lib_env, monkeypatch):
    """别名并入正名后，**正名自己的目录**必须保留。

    `if name == t: bucket[1] = d` 翻成 `!=`，正名就丢了 dir → `_real_dir=False`
    → 分区的"成立时间"退化成文件时间，「最近入库排序错」会复发。
    """
    monkeypatch.setitem(app.CFG, "circle_aliases", {"社团乙": "社团甲"})
    raw = [("社团甲", [{"name": "一", "path": "D:/lib/社团甲/一.zip"}], "D:/lib/社团甲"),
           ("社团乙", [{"name": "二", "path": "D:/lib/社团乙/二.zip"}], "D:/lib/社团乙")]

    out = scan._merge_alias_circles(raw)

    assert len(out) == 1, out
    name, works, d = out[0]
    assert name == "社团甲"
    assert d == "D:/lib/社团甲", "正名目录丢了，社团会变成虚拟档案"
    assert [w["name"] for w in works] == ["一", "二"]
    assert works[1].get("_group") == "社团乙", "别名社团的作品要记住真实所在目录"


# ---------------- 身份字段：作者清洗 / 救援 / 待定印证 ----------------

def test_identity_personals_falls_back_to_single_personal(lib_env):
    """老 parsed 只有 `personal` 没有 `personals` 时，仍要把这位画师算进去。"""
    assert scan._identity_personals({"personals": [], "personal": "画师X"}) == ["画师X"]


def test_identity_personals_drops_junk_and_blacklisted(lib_env, monkeypatch):
    """「他」这类占位词条与黑名单词条不能进作者列表（会变成归档子目录名）。"""
    monkeypatch.setitem(app.CFG, "term_blacklist", ["黑名单画师"])
    got = scan._identity_personals({"personals": ["画师X", "他", "黑名单画师"]})
    assert got == ["画师X"], got


def test_normalize_identity_rescues_only_when_everything_empty(lib_env, monkeypatch):
    """circle / personals / bare 全空才做词条救援；有一个非空就不该再去找。"""
    called = []
    monkeypatch.setattr(app, "_rescue_personal", lambda n: called.append(n) or "画师Z")

    empty = {"circle": "", "bare": "", "personal": "", "personals": [], "circles": [], "tags": []}
    out = scan._normalize_identity("某标题", dict(empty), "D:/lib/x.zip")
    assert out[1] == ["画师Z"], out
    assert len(called) == 1, called

    called.clear()
    filled = dict(empty, circle="社团A")
    out2 = scan._normalize_identity("某标题", filled, "D:/lib/x.zip")
    assert out2[0] == "社团A", out2
    assert called == [], "已经有社团词条了还去救援"


def test_resolve_bare_identity_skips_when_circle_present(lib_env, monkeypatch):
    """社团已确定 → 不做待定印证（印证结果会改掉正确的社团）。"""
    called = []
    monkeypatch.setattr(app, "_resolve_bare", lambda b: called.append(b))

    assert scan._resolve_bare_identity("社团A", ["p"], "待定", "D:/lib/x.zip") == \
        ("社团A", ["p"], "待定", "")
    assert called == []


def test_resolve_bare_identity_maps_personal_to_its_circle(lib_env, monkeypatch):
    """待定词条印证成"某社团的画师" → 归到该社团，词条本身清空。"""
    monkeypatch.setattr(app, "_resolve_bare",
                        lambda b: {"as": "personal", "circle": "社团C", "name": "画师P"})
    monkeypatch.setattr(app, "_is_root_loose", lambda p: False)

    assert scan._resolve_bare_identity("", ["旧"], "待定", "D:/lib/x.zip") == \
        ("社团C", ["旧"], "", "")


# ---------------- 增量缓存：旧索引没有 size 时要补算 ----------------

def test_reresolve_cached_work_fills_missing_size(lib_env, monkeypatch):
    """索引没有 size → 命中缓存时就地 stat 补算，而不是记成 0。"""
    seen = []

    def fake_cached_size(path):
        seen.append(path)
        return 4242

    monkeypatch.setattr(app, "_cached_size", fake_cached_size)
    hit = {"path": "D:/lib/作品.zip", "kind": "archive", "pages": 3, "mtime": 1.0}

    w = scan._reresolve_cached_work(hit, "作品")

    assert w["size"] == 4242, w
    assert seen == ["D:/lib/作品.zip"], seen


def test_make_work_returns_none_when_file_missing(lib_env, tmp_path):
    """路径 stat 不到 → None，不造垃圾记录进文库（空压缩包仍算作品，只是 0 页）。"""
    assert scan.make_work("丢失", str(tmp_path / "不存在.zip")) is None


# ---------------- 封面：取包内第一张图片 ----------------

def test_pick_cover_uses_first_image_page(lib_env, tmp_path):
    """封面必须来自包内第一张**图片**页（webm 页不能当封面）。"""
    z = tmp_path / "作品.zip"
    _zip(z, 2)

    cover = scan._pick_cover(str(z), app._archive_page_entries(str(z)))

    assert cover is not None and cover[0] == "zip", cover
    assert cover[1] == str(z)
# ---------------- 建组：真实目录标记与体积汇总 ----------------

def test_build_group_marks_virtual_archive(lib_env):
    """根目录散包拼出的虚拟社团 `_real_dir` 必须是 False（只有真实目录才有分区成立时间）。"""
    assert scan.build_group("虚拟社", [], None)["_real_dir"] is False

    real = lib_env / "真实社"
    real.mkdir()
    assert scan.build_group("真实社", [], str(real))["_real_dir"] is True


def test_build_group_total_bytes_tolerates_missing_size(lib_env):
    """旧作品没存 size → 按 0 计，不能因此让整个建组抛 TypeError。"""
    g = scan.build_group("社", [
        {"name": "a", "path": "x", "mtime": 1.0, "size": 5},
        {"name": "b", "path": "y", "mtime": 2.0},
    ], None)
    assert g["total_bytes"] == 5, g


def test_build_group_defers_arrival_commit(lib_env, monkeypatch):
    """建组时 `commit=False`：入库时间只**算**不落库，要等下一轮扫描确认作品还在。

    改成 commit=True 会让"扫到一半就消失"的作品永久记成一次入库事件（最近入库排序被顶起来）。
    """
    seen = []
    monkeypatch.setattr(app, "_group_arrival",
                        lambda *a, **k: seen.append(k.get("commit")) or 0.0)

    scan.build_group("虚拟社", [], None)
    scan.build_group("虚拟社", [{"name": "a", "path": "x", "mtime": 1.0, "size": 1}], None)

    assert seen == [False, False], seen


def test_build_group_derived_cover_remembers_group(lib_env):
    """派生封面坐标必须带社团名 —— 否则封面失效时退不回本社团自己的封面。"""
    g = scan.build_group("社团A", [
        {"name": "作品一", "path": "x", "mtime": 1.0, "size": 1, "cover": ("file", "c.jpg")},
    ], None)

    assert g["_derived_cover"] == ("作品一", "社团A"), g["_derived_cover"]


# ---------------- 散包归组与同名合并 ----------------

class _LooseEntry:
    def __init__(self, name, path):
        self.name = name
        self.path = path


def test_scan_loose_keeps_circle_over_bare(lib_env, monkeypatch):
    """散包既有社团又有待定词条时，归档名必须用社团名（被 bare 顶掉就归错档）。"""
    monkeypatch.setattr(app, "make_work", lambda n, p: {
        "name": "x", "path": p, "circle": "社团A", "bare": "画师B", "circles": []})
    monkeypatch.setattr(app, "_work_belongs", lambda w: True)
    monkeypatch.setattr(app, "_clean_term", lambda t: "清洗:" + t)
    raw = []

    scan._scan_loose([_LooseEntry("x.zip", "D:/lib/x.zip")], raw)

    assert [r[0] for r in raw] == ["社团A"], raw


def test_merge_same_name_keeps_the_real_dir(lib_env):
    """虚拟档案先出现、真实目录后出现时，合并结果仍要保住真实目录路径。"""
    out = scan._merge_same_name([
        ("社A", [{"path": "p1"}], None),
        ("社A", [{"path": "p2"}], "D:/lib/社A"),
    ])
    assert len(out) == 1, out
    name, works, d = out[0]
    assert d == "D:/lib/社A", d
    assert [w["path"] for w in works] == ["p1", "p2"]


def test_alias_merge_ignores_blank_canon(lib_env, monkeypatch):
    """别名解析不出正名（空串）时保持原采样，不能把社团名改成空。"""
    monkeypatch.setitem(app.CFG, "circle_aliases", {"B": "A"})
    monkeypatch.setattr(app, "_canon_circle_name", lambda n: "")
    raw = [("B", [{"path": "p1"}], None)]

    assert scan._merge_alias_circles(raw) is raw


# ---------------- 扫描进度：结束后必须落下 running 标志 ----------------

def test_scan_groups_clears_running_flag(lib_env):
    """扫描结束 running 必须回 False —— 前端进度条靠它收尾，卡住就一直转圈。"""
    app.state.scan_state["running"] = True
    scan.scan_groups(str(lib_env))
    assert app.state.scan_state["running"] is False
