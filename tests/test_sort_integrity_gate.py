# -*- coding: utf-8 -*-
"""体检脚本挂进 CI：**它自己必须会红**。

`scripts/check_sort_integrity.py` 的价值全在"能抓住坏数据"。一个永远打印 OK 的
体检脚本比没有更糟——它让人以为排序被守住了。所以这里除了"干净库 → 退出码 0"，
还必须证明两种真实的坏数据能让它**退出码 1**：

* `added_at = 0`（2026-10 那 37 部的形状）→ 命中 W1；
* 事件镜像漏行/事件表空（G10 / G11，2026-11-12 之前的旧库形状）→ 社团位置会冻住。

跑法 `python scripts/check_sort_integrity.py --db <临时库> --no-mirror --json`：
`--no-mirror` 跳过依赖 `library_index.json` 里 groups 记账的项，否则临时库会得到
"记账全部缺失"的假噪音。临时库也不能让 W6 去读生产库的快照，所以那条路径
另有 `--snapshot`（本文件里由 `--no-mirror` 一并跳过）。
"""
import json
import os
import sqlite3
import subprocess
import sys
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import meta_store  # noqa: E402

SCRIPT = os.path.join(PROG_DIR, "scripts", "check_sort_integrity.py")


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    """两个社团、三部作品，跑完一轮真实扫描（DB 由 conftest 指向临时目录）。"""
    root = tmp_path / "lib"
    root.mkdir()
    for circle, works in (("甲社", ["a.zip", "b.zip"]), ("乙社", ["c.zip"])):
        d = root / circle
        d.mkdir()
        for name in works:
            with zipfile.ZipFile(str(d / name), "w") as z:
                z.writestr("01.jpg", b"\xff\xd8 fake")
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 2, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    app.get_library(force=True)
    yield root
    app.state.index_keys.clear()


def _check():
    """跑体检脚本，返回 (退出码, JSON)。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [sys.executable, SCRIPT, "--db", meta_store.DB_PATH,
         "--no-mirror", "--json"],
        cwd=PROG_DIR, env=env, capture_output=True, timeout=120)
    out = proc.stdout.decode("utf-8", "replace")
    assert "Traceback" not in out, "体检脚本自己崩了：\n" + out + proc.stderr.decode(
        "utf-8", "replace")
    return proc.returncode, json.loads(out)


def test_clean_library_passes(lib):
    """扫描后立刻体检：没有 P0，退出码 0（且镜像项标了 skipped 而不是假装通过）。"""
    code, rep = _check()
    assert rep["verdict"] == "OK", "干净库体检不通过：%s" % rep.get("p0")
    assert rep["p0"] == []
    assert code == 0
    for key in ("W6_snapshot", "G3_bookkeep_missing", "G7_at_ties"):
        assert rep[key].get("skipped") is True, "%s 在 --no-mirror 下应标 skipped" % key


def test_missing_added_at_makes_it_fail(lib):
    """把一部作品的 added_at 抹成 0（37 部事故的形状）→ W1 命中、退出码 1。"""
    with sqlite3.connect(meta_store.DB_PATH) as db:
        db.execute("UPDATE works SET added_at = 0 WHERE name = 'a'")
        db.commit()
    code, rep = _check()
    assert code == 1, "added_at = 0 没被抓住（退出码 %d）" % code
    assert "W1" in rep["p0"], "W1 没进 P0：%s" % rep.get("p0")
    assert rep["W1_added_at_missing"]["count"] >= 1


def test_missing_arrival_event_makes_it_fail(lib):
    """删掉一条入库事件（镜像漏行）→ G10 命中、退出码 1。"""
    with sqlite3.connect(meta_store.DB_PATH) as db:
        db.execute("DELETE FROM arrivals WHERE work IN"
                   " (SELECT key FROM works WHERE name = 'a')")
        db.commit()
    code, rep = _check()
    assert code == 1, "事件缺失没被抓住（退出码 %d）" % code
    assert "G10" in rep["p0"], "G10 没进 P0：%s" % rep.get("p0")
    assert rep["G10_arrival_missing"]["count"] >= 1


def test_empty_event_table_makes_it_fail(lib):
    """整张事件表被清空（旧库没迁移的形状）→ G11 命中、退出码 1。"""
    with sqlite3.connect(meta_store.DB_PATH) as db:
        db.execute("DELETE FROM arrivals")
        db.commit()
    code, rep = _check()
    assert code == 1, "事件表空没被抓住（退出码 %d）" % code
    assert "G11" in rep["p0"], "G11 没进 P0：%s" % rep.get("p0")


def test_real_library_passes_p0_when_present():
    """生产库（真机存在时）只读体检：P0 必须为空。

    只读打开：`check_sort_integrity.py` 用 `mode=ro`，不会写生产库。库不存在（CI
    的干净 checkout）时 skip —— 不假装通过。"""
    real = os.path.join(PROG_DIR, "meta.db")
    if not os.path.exists(real):
        pytest.skip("没有生产库（干净 checkout）")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, SCRIPT, "--db", real, "--json"],
                          cwd=PROG_DIR, env=env, capture_output=True, timeout=180)
    raw = proc.stdout.decode("utf-8", "replace")
    assert "Traceback" not in raw, "体检脚本在生产库上崩了：\n" + raw
    rep = json.loads(raw)
    assert rep["verdict"] == "OK", \
        "生产库排序键有 P0：%s —— 跑 `python scripts/check_sort_integrity.py` 看明细" \
        % rep.get("p0")