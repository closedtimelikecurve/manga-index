# -*- coding: utf-8 -*-
"""归档归位：社团降级为画师后的自动合并（判定 / 自动执行）。

用户 2026-10-31 的问题：「未定社团的作品一旦不再被认定为社团而被转为画师……按照新归属
必定是要将其取消该目录并整体搬迁的，目前的系统能做到这点吗？」

答案：判定 `demoted_circles()`，搬运复用社团合并 `merge_circle_core()`，
执行 `auto_reconcile()`（已挂到 `_do_scan` 扫描阶段之前）。

本文件钉两件事：
  1. **判定**不能误判——判错一次就是整个目录被并走，比漏判危险得多；
  2. **执行**不能丢档——自动搬目录是无人值守的，`library_guard` 逐字节兜底。
"""
import json
import os
import zipfile

import pytest

import app
import common
import meta_store
from services import reconcile

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.state.known.clear()
    app.state.known.update({"ready": True, "circles": set(), "pc": {}})
    meta_store._invalidate()
    yield root


@pytest.fixture()
def auto_on(lib_env, monkeypatch):
    """打开自动归位（conftest 默认关掉，避免既有扫描用例被意外搬文件）。"""
    monkeypatch.setitem(app.CFG, "auto_reconcile", True)
    return lib_env


def _zip(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("01.jpg", JPG)


def _seed(table, **cols):
    keys = ",".join(cols)
    marks = ",".join("?" * len(cols))
    with meta_store._LOCK:
        c = meta_store._connect()
        c.execute("INSERT OR IGNORE INTO %s(%s) VALUES(%s)" % (table, keys, marks),
                  tuple(cols.values()))
        c.commit()
    meta_store._invalidate()


def _rows(sql, args=()):
    with meta_store._LOCK:
        return meta_store._connect().execute(sql, args).fetchall()


def _demoted_fixture(root):
    """造一个标准降级现场：`画师甲/` 在社团册里，但映射说明它只是 `社团甲` 的画师。"""
    (root / "画师甲").mkdir()
    (root / "社团甲").mkdir()
    _zip(root / "画师甲" / "[画师甲] 作品.zip")
    _seed("circles", name="画师甲")
    _seed("circles", name="社团甲")
    _seed("artist_circles", author="画师甲", circle="社团甲")


# ---------------- 判定 ----------------

def test_demoted_circle_is_detected(lib_env):
    """目录名在社团册、却只是画师（映射目标不含自己）→ 判为待合并。"""
    _demoted_fixture(lib_env)

    rows = reconcile.demoted_circles(str(lib_env))
    assert rows == [("画师甲", "社团甲", 1)], rows


def test_self_reference_is_not_demoted(lib_env):
    """映射里含自己 → 它是合作方之一，仍是社团，不许并走。

    实测来源：`Yan-Yam → ESSENTIA、Yan-Yam`。早期版本因为顿号没先归一、又漏了"含自己
    即排除"，差点把 Yan-Yam 这个真社团（4 部自己的作品）并进 ESSENTIA。
    """
    root = lib_env
    (root / "社团甲").mkdir()
    (root / "社团乙").mkdir()
    _zip(root / "社团乙" / "[社团乙] 作品.zip")
    _seed("circles", name="社团乙")
    _seed("circles", name="社团甲")
    _seed("artist_circles", author="社团乙", circle="社团乙、社团甲")

    assert reconcile.demoted_circles(str(root)) == []


def test_missing_target_dir_is_skipped(lib_env):
    """目标社团没有物理目录 → 跳过。宁可不动，也不往半空里搬。"""
    root = lib_env
    (root / "画师甲").mkdir()
    _zip(root / "画师甲" / "[画师甲] 作品.zip")
    _seed("circles", name="画师甲")
    _seed("circles", name="社团甲")
    _seed("artist_circles", author="画师甲", circle="社团甲")

    assert reconcile.demoted_circles(str(root)) == []


# ---------------- 自动执行 ----------------

def test_auto_reconcile_moves_everything_and_loses_no_byte(auto_on, library_guard):
    """自动归位：作品搬进真社团、源目录清除、元数据跟随，且**一个字节都不许少**。"""
    root = auto_on
    _demoted_fixture(root)
    total_before = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())

    guard = library_guard()
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"))

    recs = reconcile.auto_reconcile(str(root))

    assert len(recs) == 1 and recs[0]["moved"] == 1, recs
    assert (root / "社团甲" / "[画师甲] 作品.zip").exists(), "作品没搬进目标社团"
    assert not (root / "画师甲").exists(), "源目录应被整棵清除"
    assert sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) == total_before
    # 元数据跟随：旧社团档案抹掉、画师映射改指真社团、作品社团字段不再指旧名
    assert _rows("SELECT name FROM circles WHERE name='画师甲'") == []
    assert _rows("SELECT circle FROM artist_circles WHERE author='画师甲'") == [("社团甲",)]
    assert _rows("SELECT circle FROM works WHERE circle='画师甲'") == []
    guard.check()


def test_auto_reconcile_writes_trace_line(auto_on, library_guard):
    """每次自动归位落一行留痕（JSONL）：何时、哪个目录、几部作品、去了哪里。"""
    root = auto_on
    _demoted_fixture(root)
    guard = library_guard()
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"))

    reconcile.auto_reconcile(str(root))

    with open(reconcile._trace_file(), encoding="utf-8") as f:
        lines = [json.loads(x) for x in f if x.strip()]
    assert len(lines) == 1, lines
    assert lines[0]["from"] == "画师甲" and lines[0]["to"] == "社团甲"
    assert lines[0]["moved"] == 1 and lines[0]["ok"] is True
    guard.check()


def test_auto_reconcile_can_be_disabled(lib_env, monkeypatch, library_guard):
    """`auto_reconcile=false` → 一律不动（用户要人工确认时用这个开关）。"""
    root = lib_env
    monkeypatch.setitem(app.CFG, "auto_reconcile", False)
    _demoted_fixture(root)
    guard = library_guard()                    # 一个文件都不许少

    assert reconcile.auto_reconcile(str(root)) == []
    assert (root / "画师甲" / "[画师甲] 作品.zip").exists()
    assert reconcile.demoted_circles(str(root)), "判定本身仍应报出来（只是不执行）"
    guard.check()


def test_auto_reconcile_honors_limit(auto_on, library_guard):
    """单轮上限：一次只动 `limit` 个目录，剩下的留到下一轮（防同批误判雪崩）。"""
    root = auto_on
    for who in ("画师甲", "画师乙"):
        (root / who).mkdir()
        _zip(root / who / ("[%s] 作品.zip" % who))
        _seed("circles", name=who)
        _seed("artist_circles", author=who, circle="社团甲")
    (root / "社团甲").mkdir()
    _seed("circles", name="社团甲")

    guard = library_guard()
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"),
                        str(root / "画师乙" / "[画师乙] 作品.zip"))

    recs = reconcile.auto_reconcile(str(root), limit=1)

    assert len(recs) == 1, recs
    rest = ({"画师甲", "画师乙"} - {recs[0]["from"]}).pop()
    assert (root / rest / ("[%s] 作品.zip" % rest)).exists(), "超上限的目录不该被动"
    assert len(reconcile.demoted_circles(str(root))) == 1
    guard.check()


def test_auto_reconcile_is_idempotent(auto_on, library_guard):
    """第二轮再跑：没有可归位的目录 → 不做任何事（扫描每轮都会调它）。"""
    root = auto_on
    _demoted_fixture(root)
    guard = library_guard()
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"))

    assert len(reconcile.auto_reconcile(str(root))) == 1
    assert reconcile.auto_reconcile(str(root)) == []
    guard.check()


def test_snapshot_failure_aborts_before_touching_files(auto_on, monkeypatch, library_guard):
    """快照失败 → 整轮放弃。自动搬目录没有回滚点就不许动文件。"""
    root = auto_on
    _demoted_fixture(root)
    guard = library_guard()

    def boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(meta_store, "snapshot", boom, raising=False)
    assert reconcile.auto_reconcile(str(root)) == []
    assert (root / "画师甲" / "[画师甲] 作品.zip").exists(), "快照失败后仍搬了文件"
    guard.check()


def test_single_failure_does_not_block_the_rest(auto_on, monkeypatch, library_guard):
    """一个目录合并抛异常，其余照常处理（下轮扫描会再判它一次）。"""
    root = auto_on
    for who in ("画师甲", "画师乙"):
        (root / who).mkdir()
        _zip(root / who / ("[%s] 作品.zip" % who))
        _seed("circles", name=who)
        _seed("artist_circles", author=who, circle="社团甲")
    (root / "社团甲").mkdir()
    _seed("circles", name="社团甲")

    real = reconcile._merge_one

    def flaky(name, target, root_dir):
        if name == "画师甲":
            raise RuntimeError("模拟单目录失败")
        return real(name, target, root_dir)

    monkeypatch.setattr(reconcile, "_merge_one", flaky)
    guard = library_guard()
    guard.expect_delete(str(root / "画师乙" / "[画师乙] 作品.zip"))

    recs = reconcile.auto_reconcile(str(root))

    assert len(recs) == 2, recs
    assert (root / "画师甲" / "[画师甲] 作品.zip").exists(), "失败的目录应原样保留"
    assert (root / "社团甲" / "[画师乙] 作品.zip").exists(), "后续目录该继续处理"
    guard.check()


# ---------------- 与扫描的接线 ----------------

def _wait_quiet(timeout=15):
    """等后台归位与随之而来的重扫都静默（两者是链式的：归位搬完 → touch → 重扫）。"""
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        busy = (app.state.reconcile["running"] or app.state.reconcile["pending"]
                or app.state.rescan["pending"] or app.state.lib.get("stale"))
        if not busy:
            return True
        time.sleep(0.02)
    return False


def test_scan_kicks_background_reconcile(auto_on, monkeypatch):
    """扫描会**投递**后台归位，搬完自动重扫 → 旧社团从 groups 里消失（不用人工点）。

    为什么不是"扫描里直接搬"：`_do_scan` 会被 GET /api/library 这类读请求同步触发，
    在里面搬文件等于让读路径写盘（`_MUTATING_ENDPOINTS` 闸门要拦的正是这个）。
    所以是"扫描完 → 投递 → 后台线程在 SCAN_LOCK 内搬 → touch → 重扫"。
    """
    root = auto_on
    monkeypatch.setitem(app.CFG, "auto_reconcile", True)
    _demoted_fixture(root)
    _zip(root / "社团甲" / "[社团甲] 原有.zip")     # 目标本身是个正常社团

    app.get_library(force=True)
    assert _wait_quiet(), "后台归位/重扫没有在超时内静默"

    assert not (root / "画师甲").exists(), "扫描没有触发归位"
    assert (root / "社团甲" / "[画师甲] 作品.zip").exists()
    names = {g["name"] for g in app.get_library()["groups"]}
    assert "画师甲" not in names, "已合并的旧社团仍出现在扫描结果里：" + str(names)


def test_scan_does_not_touch_files_when_disabled(lib_env, monkeypatch, library_guard):
    """开关关掉时扫描**一个文件都不动**（连后台线程都不起）。"""
    root = lib_env
    monkeypatch.setitem(app.CFG, "auto_reconcile", False)
    _demoted_fixture(root)
    guard = library_guard()

    app.get_library(force=True)

    assert app.state.reconcile["pending"] is False
    assert (root / "画师甲" / "[画师甲] 作品.zip").exists()
    guard.check()


# ---------------- 阅读避让 ----------------

def _mark_read(key, at):
    with meta_store._LOCK:
        c = meta_store._connect()
        c.execute("INSERT OR REPLACE INTO reading(key, last_page, finished, last_read_at) "
                  "VALUES(?,?,?,?)", (key, 3, 0, int(at)))
        c.commit()
    meta_store._invalidate()


def test_recently_read_circle_is_deferred(auto_on, library_guard):
    """最近读过作品的社团**本轮不搬**，记录过期后自动搬。

    为什么必须避让：作品被搬走时阅读器下一页请求带的还是旧社团名，
    `/api/page` 直接 404「作品不存在」——阅读进度靠 key 迁移保得住，当前这次阅读却断。
    实测路径：读者翻页 → POST /api/reading/state（节流 4s）→ `reading.last_read_at` 刷新。
    """
    import time
    root = auto_on
    _demoted_fixture(root)
    _mark_read("画师甲/[画师甲] 作品", time.time())
    guard = library_guard()

    assert reconcile.auto_reconcile(str(root)) == [], "正在读的目录被搬走了"
    assert (root / "画师甲" / "[画师甲] 作品.zip").exists()
    assert reconcile.demoted_circles(str(root)), "判定本身仍应报出来（只是延后执行）"

    _mark_read("画师甲/[画师甲] 作品", time.time() - 3600)     # 一小时前读过 → 过期
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"))   # 这次是预期搬走
    recs = reconcile.auto_reconcile(str(root))
    assert len(recs) == 1 and recs[0]["moved"] == 1, recs
    assert not (root / "画师甲").exists()
    guard.check()


def test_idle_window_zero_disables_deferral(auto_on, monkeypatch, library_guard):
    """`reconcile_idle_minutes: 0` = 不避让（用户明确要求"立刻搬"时用）。"""
    import time
    root = auto_on
    monkeypatch.setitem(app.CFG, "reconcile_idle_minutes", 0)
    _demoted_fixture(root)
    _mark_read("画师甲/[画师甲] 作品", time.time())

    guard = library_guard()
    guard.expect_delete(str(root / "画师甲" / "[画师甲] 作品.zip"))

    recs = reconcile.auto_reconcile(str(root))
    assert len(recs) == 1 and recs[0]["moved"] == 1, recs
    guard.check()


# ---------------- 配置白名单 ----------------

@pytest.mark.parametrize("raw,expected", [
    (False, False), ("false", False), (0, False), ("off", False),
    (True, True), ("true", True), (1, True),
])
def test_config_switch_is_read_from_file(tmp_path, monkeypatch, raw, expected):
    """config.json 的 `auto_reconcile` 必须真的进 CFG。

    这条是补 bug 的：白名单（`common._apply_scalars` 那类）漏项时，用户写 `false` 也会
    静默回落到默认的 True——开关形同虚设，自动归位照样搬目录。`pair_url` 当年就是
    这么"写了也当没写"的。顺带钉住字符串布尔（手写 JSON 常见）。
    """
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"root": str(tmp_path / "lib"), "auto_reconcile": raw,
                             "auto_reconcile_max": 5}), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    cfg = common.load_config()

    assert cfg["auto_reconcile"] is expected
    assert cfg["auto_reconcile_max"] == 5


def test_config_defaults_when_key_absent(monkeypatch, tmp_path):
    """没写这一项时默认开启（老用户的 config.json 里不会有这两个键）。"""
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"root": str(tmp_path / "lib")}), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    cfg = common.load_config()

    assert cfg["auto_reconcile"] is True
    assert cfg["auto_reconcile_max"] == 20
