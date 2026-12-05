# -*- coding: utf-8 -*-
"""收件箱「确认入库」的判据。

来由：`services/inbox.py` 首次进变异测试，76 个变异体只杀死 39 个（51%）——它是**唯一
会把用户文件从收件箱搬进文库**的模块，错了就是"东西没了"或"以为入库了其实没有"。
存活点集中在两类：

1. **失败回执**（`return False, ...` → `True`）：文件被占用搬不动、根本没识别出社团、
   文件已消失，全都回 `ok=True`，前端绿勾、用户关掉页面，回头发现作品还在收件箱。
2. **同名同内容判定**（`same = it["sha1"] and _sha1_file(dest) == it["sha1"]`）：
   把 `and` 写成 `or`、把 `==` 写成 `!=`，都会把**内容不同**的另一部作品当重复，
   直接删掉收件箱那份（`_delete` 不进回收站）。

另有几处"看起来是死分支、其实决定提示文案"的点（display_name 回退链、按文件名找收件项），
一并钉住。
"""
import json
import os
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from services import inbox  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"
_ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)


def _make_zip(path, tag=b"A", pages=2):
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(1, pages + 1):
            z.writestr(zipfile.ZipInfo("%03d.jpg" % i, date_time=_ZIP_DATE_TIME),
                       JPG + tag + bytes([i]))


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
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


def _register(name="作品.zip", tag=b"A", proposal=None, keep=True):
    """在收件箱放一个文件并登记成待确认项，返回该行的 dict。keep=False 时删掉文件本身。"""
    p = os.path.join(app._inbox_dir(), name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _make_zip(p, tag=tag)
    sha1 = app._sha1_file(p)
    if proposal is None:
        proposal = {"kind": "archive", "circle": "社团甲", "bare": "",
                    "new_name": name, "action": "", "confidence": "high", "dup": None}
    app.meta.inbox_upsert(os.path.abspath(p), name, os.path.getsize(p),
                          int(os.path.getmtime(p)), sha1,
                          json.dumps(proposal, ensure_ascii=False))
    row = next(i for i in app.meta.inbox_list() if i["src"] == os.path.abspath(p))
    if not keep:
        os.remove(p)
    return row


# ---------------- 确认入库的失败回执：失败必须回 False ----------------

def test_confirm_reports_failure_when_file_vanished(lib_env):
    """文件被手动移走 → ok=False（回 True 就是"已入库"的假绿勾）。"""
    it = _register(keep=False)

    ok, msg = inbox._inbox_confirm_one(it)

    assert ok is False, msg
    assert "文件已消失" in msg, msg


def test_confirm_refuses_unsupported_kind(lib_env):
    it = _register(proposal={"kind": "unsupported", "confidence": "-", "circle": "",
                             "bare": "", "new_name": "作品.zip", "action": "", "dup": None})

    ok, msg = inbox._inbox_confirm_one(it)

    assert ok is False, msg
    assert "不支持的文件类型" in msg, msg


def test_confirm_keeps_pending_without_any_term(lib_env):
    """解析不出社团 → 保持待确认，**不能**把它搬到收件箱目录自己身上（等于删原件）。"""
    it = _register(proposal={"kind": "archive", "circle": "", "bare": "",
                             "new_name": "作品.zip", "action": "", "confidence": "low", "dup": None})

    ok, msg = inbox._inbox_confirm_one(it)

    assert ok is False, msg
    assert "未识别出社团词条" in msg, msg
    assert os.path.exists(it["src"]), "文件被搬走了"

    row = next(i for i in app.meta.inbox_list() if i["id"] == it["id"])
    assert row["state"] == "pending", row


def test_confirm_one_does_not_force_by_default(lib_env, monkeypatch):
    """默认不许 force —— `force=False` 被改成 True，库内同内容就拦不住了（会堆重复）。"""
    it = _register()
    monkeypatch.setattr(app, "_find_content_dup",
                        lambda *a, **k: {"scope": "library", "name": "社团甲/旧作品"})

    ok, msg = inbox._inbox_confirm_one(it)          # 不传 force

    assert ok is False, msg
    assert "已存在相同内容" in msg, msg


# ---------------- 搬运失败 / 判重：绝不能删错或谎报成功 ----------------

def test_move_into_reports_move_failure(lib_env, monkeypatch):
    """搬不动（被占用）→ ok=False 且带上原因。"""
    it = _register()
    dest_dir = lib_env / "社团甲"
    monkeypatch.setattr(app, "_move_with_retry", lambda s, d: (False, "被占用"))

    ok, msg = inbox._inbox_move_into(it, it["src"], {"new_name": "作品.zip"},
                                     str(dest_dir), "社团甲")

    assert ok is False, msg
    assert "移动失败" in msg and "被占用" in msg, msg
    assert os.path.exists(it["src"]), "没搬成却把收件原件删了"


def test_move_into_reports_exception_as_failure(lib_env, monkeypatch):
    it = _register()
    dest_dir = lib_env / "社团甲"

    def boom(s, d):
        raise ValueError("目标不是路径")

    monkeypatch.setattr(app, "_move_with_retry", boom)

    ok, msg = inbox._inbox_move_into(it, it["src"], {"new_name": "作品.zip"},
                                     str(dest_dir), "社团甲")

    assert ok is False, msg
    assert "入库失败" in msg and "目标不是路径" in msg, msg


def test_same_name_different_content_keeps_both(lib_env, monkeypatch):
    """同名但内容不同 → 收件那份让位成 `(2)`，两份都要在。

    把 `same = it["sha1"] and _sha1_file(dest) == it["sha1"]` 的 and 写成 or、
    或把 == 写成 !=，内容不同的另一部作品就会被当重复删掉。
    """
    it = _register(name="作品.zip", tag=b"A")
    dest_dir = lib_env / "社团甲"
    dest_dir.mkdir()
    other = dest_dir / "作品.zip"
    _make_zip(other, tag=b"B")                      # 同名、不同内容
    with open(it["src"], "rb") as f:
        original_bytes = f.read()

    ok, msg = inbox._inbox_move_into(it, it["src"], {"new_name": "作品.zip"},
                                     str(dest_dir), "社团甲")

    assert ok is True, msg
    assert (dest_dir / "作品.zip").exists(), "库里那份不该被动"
    got = sorted(p.name for p in dest_dir.iterdir())
    assert len(got) == 2, "内容不同必须另存一份，实际剩下 %s" % got
    moved = dest_dir / [n for n in got if "(2)" in n][0]
    with open(moved, "rb") as f:
        assert f.read() == original_bytes, "收件箱那份的内容被换掉了"


def test_same_name_same_content_drops_inbox_copy(lib_env, monkeypatch):
    """同名同内容 → 清掉收件原件并报"已跳过"（回 False 会让用户以为入库失败、反复重试）。"""
    it = _register(name="作品.zip", tag=b"A")
    dest_dir = lib_env / "社团甲"
    dest_dir.mkdir()
    _make_zip(dest_dir / "作品.zip", tag=b"A")      # 同名、同内容

    ok, msg = inbox._inbox_move_into(it, it["src"], {"new_name": "作品.zip"},
                                     str(dest_dir), "社团甲")

    assert ok is True, msg
    assert "已跳过" in msg, msg
    assert not os.path.exists(it["src"]), "重复的收件原件没清掉"
    assert len(list(dest_dir.iterdir())) == 1, "又造了一份副本"


def test_dup_cleanup_failure_stays_pending(lib_env, monkeypatch):
    """重复项清不掉（被占用）→ ok=False，保持待确认，下次还能再试。"""
    it = _register(name="作品.zip", tag=b"A")
    monkeypatch.setattr(app, "_delete", lambda p: False)

    ok, msg = inbox._inbox_drop_duplicate(it, it["src"], "社团甲", "作品.zip")

    assert ok is False, msg
    assert "清理收件原件失败" in msg, msg


# ---------------- 登记与同步 ----------------

def test_sync_skips_unchanged_file(lib_env, monkeypatch):
    """同路径同 mtime 的收件项不重复哈希（每轮同步重算 SHA1 会把大包读一遍）。"""
    _register(name="作品.zip")
    hashed = []
    monkeypatch.setattr(app, "_sha1_file", lambda p: hashed.append(p) or "假哈希")

    inbox._inbox_sync()

    assert hashed == [], hashed


def test_sync_ignores_partial_downloads(lib_env):
    """.part 半成品不进队列（否则收件箱里全是下了一半的包）。"""
    os.makedirs(app._inbox_dir(), exist_ok=True)
    part = os.path.join(app._inbox_dir(), "下到一半.zip.part")
    with open(part, "wb") as f:
        f.write(b"PK\x03\x04partial")

    inbox._inbox_sync()

    names = [i["name"] for i in app.meta.inbox_list()]
    assert not any(n.endswith(".part") for n in names), names


def test_inbox_parts_lists_only_partials(lib_env):
    """半成品清单只列 .part；把 or 写成 and 会把正常文件也列进去（"可清理"变成"可误删"）。"""
    _register(name="作品.zip")
    part = os.path.join(app._inbox_dir(), "半成品.part")
    with open(part, "wb") as f:
        f.write(b"x")

    names = [x[1] for x in inbox._inbox_parts()]

    assert names == ["半成品.part"], names


def test_repair_states_runs_once(lib_env, monkeypatch):
    """一次性修复闩：不标记就会每轮同步都跑一遍 reset。"""
    monkeypatch.setattr(app, "_INBOX_STATE_FIXED", False)
    calls = []
    monkeypatch.setattr(app.meta, "inbox_reset_state",
                        lambda a, b: calls.append((a, b)) or 0)

    inbox._inbox_repair_states()
    inbox._inbox_repair_states()

    assert calls == [("ignored", "pending")], calls


# ---------------- 展示名 / 按文件名取项 ----------------

def test_inbox_item_falls_back_to_basename(lib_env):
    """阅读器只拿得到文件名 → 要能按 basename 找到收件项。"""
    it = _register(name="作品.zip")

    got = inbox._inbox_item("作品.zip")

    assert got is not None and got["src"] == it["src"], got


def test_display_name_prefers_proposal_then_record_name(lib_env):
    """显示名回退链：提案规范名 > 记录名 > 文件名。"""
    assert inbox._inbox_display_name(
        {"proposal": json.dumps({"new_name": "规范名.zip"}), "name": "记录名.zip"},
        "D:/x/原名.zip") == "规范名.zip"
    assert inbox._inbox_display_name(
        {"proposal": "{}", "name": "记录名.zip"}, "D:/x/原名.zip") == "记录名.zip"
    assert inbox._inbox_display_name(
        {"proposal": "坏数据", "name": ""}, "D:/x/原名.zip") == "原名.zip"


# ---------------- 提案置信度 ----------------

def test_propose_confidence_follows_terms(lib_env):
    """high = 社团明确；mid = 待定词条新建档；low = 都没识别出来。"""
    high = inbox._inbox_propose("[社团甲] 作品.zip", 100, "")
    assert high["confidence"] == "high", high

    low = inbox._inbox_propose("普通标题.zip", 100, "")
    assert low["confidence"] == "low", low
    assert low["new_name"], "提案必须给出落盘名"


def test_propose_sanitizes_and_embeds_normalized_name(lib_env):
    """待定词条文件的提案名要走"嵌入模式"并清洗非法字符（没有 new_name 就落成原文件名）。"""
    got = inbox._inbox_propose("[待定词条] 标:题.zip", 100, "")

    assert ":" not in got["new_name"], got
    assert got["new_name"].endswith(".zip"), got


# ---------------- 落位：按提案名 + 画师子目录 ----------------

def test_confirm_lands_at_proposed_name_with_artist_subdir(lib_env):
    """收件箱里的临时名和提案名不同时，落位必须用**提案名**，并且走进画师子目录。

    落位名取 `proposal["new_name"] or basename(src)`、子目录取
    `_archive_dest_dir(circle, new_name)` —— 两处的回退链一旦短路成 `and`，
    作品就按临时名落进社团根目录，画师合作那层（`A\\b,c\\`）也一并丢失。
    """
    proposed = "[社团甲 (画师X, 画师Y)] 作品.zip"
    it = _register(name="作品.zip", proposal={
        "kind": "archive", "circle": "社团甲", "bare": "", "new_name": proposed,
        "action": "", "confidence": "high", "dup": None})

    ok, msg = inbox._inbox_confirm_one(it)

    assert ok is True, msg
    landed = lib_env / "社团甲" / "画师X,画师Y" / proposed
    assert landed.is_file(), sorted(str(p.relative_to(lib_env)) for p in lib_env.rglob("*"))


# ---------------- 无归属收集：只搬存在的，且真的搬 ----------------

def test_unfiled_collect_skips_vanished_paths(lib_env, monkeypatch):
    """扫描登记后文件已被删 → 不该再去 move 一遍（会刷一堆失败日志）。"""
    moved = []
    monkeypatch.setattr(app, "_move_with_retry", lambda s, d: moved.append(s) or (True, ""))

    app.state.unfiled_paths.add(str(lib_env / "早就没了.zip"))
    inbox._unfiled_collect()

    assert moved == [], moved


def test_unfiled_collect_moves_real_files(lib_env, monkeypatch):
    """正常路径：搬走并从待办集合里摘掉。收件箱目录已存在是常态，不能因此整批不搬。"""
    os.makedirs(app._inbox_dir(), exist_ok=True)
    f = lib_env / "散包.zip"
    f.write_bytes(b"PK\x03\x04data")
    monkeypatch.setattr(app, "_move_with_retry", lambda s, d: (True, ""))
    monkeypatch.setattr(app, "_invalidate_after_delete", lambda p: None)
    monkeypatch.setattr(app, "_lib_touch", lambda *a, **k: None)

    app.state.unfiled_paths.add(str(f))
    inbox._unfiled_collect()

    assert str(f) not in app.state.unfiled_paths, "已搬走的还留在待办集合里"


# ---------------- _find_work_by_key：key 必须拆成两段才去查 ----------------

def test_find_work_by_key_needs_both_segments(lib_env, monkeypatch):
    """`社团/作品` 才查；缺一段就别打扰 find_work（空名会命中奇怪的记录）。"""
    called = []
    monkeypatch.setattr(app, "find_work", lambda g, w: called.append((g, w)))

    assert inbox._find_work_by_key("社团") is None
    assert inbox._find_work_by_key("") is None
    assert called == [], called

    inbox._find_work_by_key("社/作")
    assert called == [("社", "作")], called


# ---------------- 内容查重：要排除"自己" ----------------

def test_find_content_dup_excludes_the_given_path(lib_env):
    """查重必须跳过 exclude_path 自己 —— 否则"确认入库"会把库内同一份当重复而跳过。"""
    circle = lib_env / "社团甲"
    circle.mkdir()
    f = circle / "作品.zip"
    f.write_bytes(b"PK\x03\x04self")
    size = os.path.getsize(f)
    sha1 = app._sha1_file(f)
    con = app.meta._connect()
    con.execute("INSERT INTO works(key, group_name, name, path, size, mtime, pages,"
                " kind, circle, bare, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                ("社团甲/作品", "社团甲", "作品", str(f), size, 1, 1, "archive", "社团甲", "", 0))
    con.commit()

    assert inbox._find_content_dup(sha1, size, exclude_path=str(f)) is None

    hit = inbox._find_content_dup(sha1, size, exclude_path=None)
    assert hit and hit["scope"] == "library", hit      # 用例有区分度：不排除时确实找得到


def test_pseudo_work_rejects_directory(lib_env):
    """收件项指向目录时不给阅读（`not src or not isfile(src)` 的 or 换成 and 就会放进目录形态）。"""
    d = os.path.join(app._inbox_dir(), "某文件夹")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "01.jpg"), "wb") as f:
        f.write(JPG)
    app.meta.inbox_upsert(os.path.abspath(d), "某文件夹", 0, 0, "假哈希",
                          json.dumps({"kind": "folder", "circle": "社团甲", "bare": "",
                                      "new_name": "某文件夹", "action": "", "confidence": "high",
                                      "dup": None}, ensure_ascii=False))

    assert inbox._inbox_pseudo_work("某文件夹") is None
