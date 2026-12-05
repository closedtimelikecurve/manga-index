# -*- coding: utf-8 -*-
"""APK 派发目录的"只留一个"由程序保证。

项目纪律一直是「`app_releases/` 同刻只留 1 个派发包」，但执行方式是
`scripts/dispatch_apk.bat` 里先 `del *.apk` 再拷新的——**全靠人记得跑那个脚本**。
用户 2026-10-31：「给它留个程序保证每次只留一个，人工不觉得麻烦吗」。

现在启动时由 `services/server.py::_prune_apk_releases` 兜底：只保留 mtime 最新的一个，
其余直接删。本文件钉住这条行为。
"""
import os
import time

import app
import services.server as server


def _mk_apk(d, name, age_seconds):
    p = d / name
    p.write_bytes(b"apk" * 10)
    t = time.time() - age_seconds
    os.utime(p, (t, t))
    return p


def test_keeps_only_newest_apk(tmp_path, monkeypatch):
    """三个派发包 → 只留最新的一个，另外两个删掉。"""
    d = tmp_path / "app_releases"
    d.mkdir()
    old = _mk_apk(d, "Index-v3.7.100-1.apk", 300)
    mid = _mk_apk(d, "Index-v3.7.110-2.apk", 200)
    new = _mk_apk(d, "Index-v3.7.113-3.apk", 100)
    monkeypatch.setattr(app, "APP_RELEASES_DIR", str(d))

    server._prune_apk_releases()

    assert new.exists(), "最新的派发包被删了"
    assert not old.exists() and not mid.exists()
    assert sorted(p.name for p in d.glob("*.apk")) == ["Index-v3.7.113-3.apk"]


def test_ignores_non_apk_files(tmp_path, monkeypatch):
    """目录里的说明文件、.apk.part 之类一概不碰。"""
    d = tmp_path / "app_releases"
    d.mkdir()
    _mk_apk(d, "a.apk", 100)
    _mk_apk(d, "b.apk", 200)
    note = d / "README.txt"
    note.write_text("说明", encoding="utf-8")
    part = d / "c.apk.part"
    part.write_bytes(b"half")
    monkeypatch.setattr(app, "APP_RELEASES_DIR", str(d))

    server._prune_apk_releases()

    assert note.exists() and part.exists(), "非 .apk 文件被误删"
    assert sorted(p.name for p in d.glob("*.apk")) == ["a.apk"]


def test_missing_dir_is_harmless(tmp_path, monkeypatch):
    """目录不存在（首次安装还没放过包）不能影响启动。"""
    monkeypatch.setattr(app, "APP_RELEASES_DIR", str(tmp_path / "nope"))
    server._prune_apk_releases()      # 不抛即通过


def test_empty_dir_is_harmless(tmp_path, monkeypatch):
    d = tmp_path / "app_releases"
    d.mkdir()
    monkeypatch.setattr(app, "APP_RELEASES_DIR", str(d))
    server._prune_apk_releases()
    assert list(d.iterdir()) == []
