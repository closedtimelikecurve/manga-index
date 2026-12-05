# -*- coding: utf-8 -*-
"""快速启动快照（services/boot_cache.py）回归测试。

守的是三件事：① 快照能完整还原 LIB 的内部形态（tuple 不能被 JSON 变成 list）；
② 六项失效判据任一漂移都必须拒绝恢复（宁可多扫一次，不能拿旧数据骗人）；
③ 启动链路在快照命中时**真的不跑全量扫描**，指纹变了才后台刷新。
"""
import json
import os

import pytest


def _fake_data():
    """一部作品 + 一个社团的最小 LIB，字段形状与 build_group 产物一致。"""
    w = {"name": "作品甲", "path": r"D:\lib\社团A\作品甲.zip", "kind": "archive",
         "pages": 2, "cover": ("zip", r"D:\lib\社团A\作品甲.zip", "001.jpg"),
         "page_files": [{"z": "x", "n": "001.jpg"}, {"z": "x", "n": "002.jpg"}],
         "mtime": 1.0, "size": 100, "circle": "社团A", "circles": ["社团A"],
         "personal": "画师乙", "personals": ["画师乙"], "bare": "",
         "tags": [("tag", "值")]}
    g = {"name": "社团A", "works": [w], "cover_work": dict(w),
         "cover_group": "社团A", "_derived_cover": ("作品甲", "社团A"),
         "follow_cover": ["社团A", "作品甲"], "cover_mtime": 1.0,
         "latest_work": "作品甲", "created_at": 1.0, "updated_at": 2.0,
         "total_bytes": 100}
    return {"groups": [g], "scan_ms": 12, "scanned_at": 1234.5}


@pytest.fixture
def boot_env(tmp_path, monkeypatch):
    """把快照/索引/状态都钉在临时目录，绝不碰用户真实 _state/ 与 meta.db。"""
    import app
    from services import boot_cache
    root = tmp_path / "lib_root"       # conftest 的 _stub_lib_root 已建同名目录
    root.mkdir(exist_ok=True)
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setattr(app, "SNAPSHOT_FILE", str(tmp_path / "library_snapshot.json"))
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    # _index_load 有 index_loaded 守卫：置 True 让 restore 不读盘；known 置 ready
    # 让 _prime_known_registry 立即返回，避免测试去查真实词条/DB。
    monkeypatch.setattr(app.state, "index_loaded", True)
    monkeypatch.setattr(app.state, "known", {"ready": True, "circles": set(), "pc": {}})
    # 用 setitem 而不是整体替换 lib 对象：替换后 teardown 会把「用例前那个 lib」
    # 原样还回来，若它带着 stale=True，autouse 的 wait_rescan_quiet 要白等 15 秒。
    monkeypatch.setitem(app.state.lib, "data", None)
    monkeypatch.setitem(app.state.lib, "rev", 0)
    monkeypatch.setitem(app.state.lib, "stale", False)
    boot_cache.reset()
    yield app, boot_cache, root
    boot_cache.reset()


def _save_then_clear(app, bc, data=None):
    data = data or _fake_data()
    assert bc.save(data) is True
    app.state.lib["data"] = None
    return data


def test_temp_lib_never_writes_real_state(boot_env, tmp_path, monkeypatch):
    """库根在临时目录、写盘目标却指向真实 `_state/` → 拒写（测试写穿用户状态）。

    2026-11-12 实测：用户真实 `_state/library_snapshot.json` 被写成了 3 个社团的
    测试库（root 指向 %TEMP%），排序体检的 W6 立刻变成"3 个分区 / 6 部作品"。
    """
    app, bc, _root = boot_env
    real = tmp_path / "real_state"
    real.mkdir()
    victim = real / "library_snapshot.json"
    victim.write_text("{\"v\":1}", encoding="utf-8")
    monkeypatch.setattr(app, "STATE_DIR", str(real))
    monkeypatch.setattr(app, "SNAPSHOT_FILE", str(victim))
    monkeypatch.setitem(app.CFG, "root", str(tmp_path))     # 库根就在 %TEMP% 下
    assert bc.save(_fake_data()) is False                   # 拒写
    assert victim.read_text(encoding="utf-8") == "{\"v\":1}"


def test_save_restore_roundtrip(boot_env):
    """保存→恢复：tuple 形态还原、LIB 立即可服务、指纹校验通过。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    got = bc.restore()
    assert got is not None
    assert app.state.lib["data"] is got
    assert app.state.lib["stale"] is False
    w = got["groups"][0]["works"][0]
    assert isinstance(w["cover"], tuple) and w["cover"][0] == "zip"
    assert w["tags"] == [("tag", "值")]
    assert isinstance(got["groups"][0]["_derived_cover"], tuple)
    assert isinstance(got["groups"][0]["follow_cover"], tuple)
    assert got["scan_ms"] == 12 and got["scanned_at"] == 1234.5
    assert bc.verify() is True


def test_restore_makes_get_library_nonblocking(boot_env, monkeypatch):
    """快照命中后 get_library 必须直接返回，绝不进 _do_scan。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    assert bc.restore() is not None
    calls = []
    monkeypatch.setattr(app, "_do_scan", lambda *a, **k: calls.append("scan"))
    assert app.get_library() is app.state.lib["data"]
    assert calls == []


def test_restore_skips_when_lib_already_present(boot_env):
    """已有数据的进程不许被快照覆盖（运行期重扫/测试态）。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    keep = {"groups": [], "scan_ms": 1, "scanned_at": 1.0}
    app.state.lib["data"] = keep
    assert bc.restore() is None
    assert app.state.lib["data"] is keep


def test_save_skips_empty_library(boot_env):
    """空库不落盘：否则一次空库测试会把用户真实快照覆盖掉。"""
    _app, bc, _root = boot_env
    assert bc.save({"groups": [], "scan_ms": 0, "scanned_at": 0}) is False
    assert not os.path.exists(str(_app.SNAPSHOT_FILE))


@pytest.mark.parametrize("key,bad", [
    ("v", 999), ("root", r"D:\别的文库"), ("norm_v", "0.0.0"),
    ("arrival_v", "0.0.0"), ("originals_hash", "0" * 40), ("tree", "0" * 40),
])
def test_restore_rejects_every_drifted_header_field(boot_env, key, bad):
    """六项判据任一不符 → 一律拒绝恢复（棘轮式保守回退）。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    with open(str(app.SNAPSHOT_FILE), "r", encoding="utf-8") as f:
        p = json.load(f)
    p[key] = bad
    with open(str(app.SNAPSHOT_FILE), "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    assert bc.restore() is None
    assert app.state.lib["data"] is None


def test_restore_rejects_corrupt_file(boot_env):
    """文件损坏/半截 JSON 只回退，不抛异常打断启动。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    with open(str(app.SNAPSHOT_FILE), "w", encoding="utf-8") as f:
        f.write("{not json")
    assert bc.restore() is None


def test_restore_rejects_missing_data(boot_env):
    """结构不完整（缺 groups）不能把半截数据塞进 LIB。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    with open(str(app.SNAPSHOT_FILE), "r", encoding="utf-8") as f:
        p = json.load(f)
    p["data"] = {"scan_ms": 1}
    with open(str(app.SNAPSHOT_FILE), "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    assert bc.restore() is None


def test_restore_rejects_changed_originals_hash(boot_env, monkeypatch):
    """词条库变化后旧快照的身份字段不可信，必须作废。"""
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    monkeypatch.setattr(app.state, "originals", ["新词条"])
    assert bc.restore() is None


def test_fingerprint_detects_new_archive(boot_env):
    """关机期间往文库拖一个新压缩包 → 指纹必须变。"""
    app, bc, root = boot_env
    before = bc.tree_fingerprint(str(root))
    (root / "新作品.zip").write_bytes(b"x")
    assert bc.tree_fingerprint(str(root)) != before


def test_fingerprint_detects_nested_folder_change(boot_env):
    """文件夹作品里加一张散图：父目录 mtime 变 → 指纹变（不靠 stat 散图本身）。"""
    app, bc, root = boot_env
    work = root / "社团A" / "作品甲"
    work.mkdir(parents=True)
    before = bc.tree_fingerprint(str(root))
    (work / "003.jpg").write_bytes(b"x")
    assert bc.tree_fingerprint(str(root)) != before


def test_fingerprint_ignores_program_dirs(boot_env):
    """_state/ 里写临时文件不改指纹 —— 否则 _index_save 会让快照永远命中不了。"""
    app, bc, root = boot_env
    state = root / "_state"
    state.mkdir()
    before = bc.tree_fingerprint(str(root))
    (state / "library_index_123.json").write_bytes(b"x")
    assert bc.tree_fingerprint(str(root)) == before


def test_verify_turns_false_after_disk_change(boot_env):
    """restore 时一致、之后磁盘变了 → verify 必须转 False。"""
    app, bc, root = boot_env
    _save_then_clear(app, bc)
    assert bc.restore() is not None
    assert bc.verify() is True
    (root / "新社团").mkdir()
    assert bc.verify() is False


def test_atomic_write_retries_on_permission_error(boot_env, monkeypatch):
    """双实例常态：os.replace 撞 PermissionError 要重试而不是丢掉整份快照。"""
    app, bc, _root = boot_env
    real_replace = os.replace
    tries = []

    def flaky(src, dst):
        if len(tries) < 2:
            tries.append(1)
            raise PermissionError("busy")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(bc.time, "sleep", lambda _s: None)
    assert bc.save(_fake_data()) is True
    assert len(tries) == 2
    assert os.path.exists(str(app.SNAPSHOT_FILE))


def _stub_startup_side_effects(app, monkeypatch, calls):
    """_initial_scan 的清理/收件箱/扫描全部换成计数桩，只观察调度决策。"""
    for name in ("purge_video_tmp", "prune_thumb_cache", "prune_low_cache",
                 "_inbox_sync"):
        monkeypatch.setattr(app, name, lambda *a, **k: None)
    monkeypatch.setattr(app, "get_library", lambda *a, **k: calls.append("scan"))
    monkeypatch.setattr(app, "_kick_rescan", lambda: calls.append("rescan"))


def test_initial_scan_skips_full_scan_when_snapshot_valid(boot_env, monkeypatch):
    """核心契约：快照命中且指纹一致 → 既不阻塞扫描也不触发后台重扫。"""
    from services import server
    app, bc, _root = boot_env
    _save_then_clear(app, bc)
    assert bc.restore() is not None
    calls = []
    _stub_startup_side_effects(app, monkeypatch, calls)
    server._initial_scan()
    assert calls == []


def test_initial_scan_refreshes_in_background_when_tree_changed(boot_env, monkeypatch):
    """文库变了：旧数据继续服务，走 _kick_rescan 后台刷新，不阻塞 get_library。"""
    from services import server
    app, bc, root = boot_env
    _save_then_clear(app, bc)
    assert bc.restore() is not None
    (root / "新作品.zip").write_bytes(b"x")
    calls = []
    _stub_startup_side_effects(app, monkeypatch, calls)
    server._initial_scan()
    assert calls == ["rescan"]


def test_initial_scan_full_scan_when_no_snapshot(boot_env, monkeypatch):
    """首装/快照失效（LIB 为空）→ 仍走原阻塞首扫，行为不回退。"""
    from services import server
    app, _bc, _root = boot_env
    calls = []
    _stub_startup_side_effects(app, monkeypatch, calls)
    server._initial_scan()
    assert calls == ["scan"]


def test_boot_restore_entry_is_safe_without_snapshot(boot_env):
    """main() 调的入口在无快照时静默回退，不抛异常。"""
    from services import server
    server._boot_restore()
