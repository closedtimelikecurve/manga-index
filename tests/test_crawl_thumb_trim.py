# -*- coding: utf-8 -*-
"""爬虫封面缓存的 30MB 上限。

用户 2026-10-31：「`_cache/crawl_thumb/` 限制到 30MB」。此前它没有任何上限——每张
160px WebP 约 10~20KB，一次 24 张的批次就是几百 KB，长期累积到几百 MB（实测已 13MB
且没人管）。删的是缓存不是数据：删了下次重新抓，代价只是一次出站。
"""
import os

import pytest

import common
from services import crawl_probe as cp


@pytest.fixture()
def thumbdir(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CACHE_DIR", str(tmp_path))
    d = tmp_path / "crawl_thumb"
    d.mkdir()
    return d


def _mk(d, name, size, age):
    p = d / name
    p.write_bytes(b"x" * size)
    t = 1_600_000_000 - age
    os.utime(p, (t, t))
    return p


def test_trims_from_oldest_until_under_budget(thumbdir, monkeypatch):
    """超限时按 mtime 从旧删到 80%（留最新那几张，旧的先走）。"""
    monkeypatch.setattr(cp, "_CACHE_MAX_BYTES", 250)
    for i in range(5):
        _mk(thumbdir, "%d.webp" % i, 100, age=(5 - i) * 10)   # 0 最旧

    cp._trim_cache()

    assert sorted(p.name for p in thumbdir.glob("*.webp")) == ["3.webp", "4.webp"]


def test_noop_when_under_budget(thumbdir, monkeypatch):
    monkeypatch.setattr(cp, "_CACHE_MAX_BYTES", 10 * 1024 * 1024)
    for i in range(3):
        _mk(thumbdir, "%d.webp" % i, 100, age=i * 10)

    cp._trim_cache()

    assert len(list(thumbdir.glob("*.webp"))) == 3


def test_can_clear_completely_when_budget_tiny(thumbdir, monkeypatch):
    """预算比单张还小时允许全清 —— 缓存不是数据，删了下轮重抓，不设"至少留一张"。

    （对照 `backups` 的保留策略就不同：那里必须至少留一份快照，否则等于没有时间机器。）
    """
    monkeypatch.setattr(cp, "_CACHE_MAX_BYTES", 10)
    for i in range(3):
        _mk(thumbdir, "%d.webp" % i, 100, age=(3 - i) * 10)

    cp._trim_cache()

    assert list(thumbdir.glob("*.webp")) == []


def test_missing_dir_is_harmless(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CACHE_DIR", str(tmp_path / "nope"))
    cp._trim_cache()          # 不抛即通过


def test_default_budget_is_30mb():
    """上限是用户指定的 30MB，别被顺手改大。"""
    assert cp._CACHE_MAX_BYTES == 30 * 1024 * 1024


def test_purge_removes_everything(thumbdir):
    """退出清理是全清，不是裁到某个水位 —— 缓存都能重抓。"""
    for i in range(4):
        _mk(thumbdir, "%d.webp" % i, 50, age=i * 10)
    (thumbdir / "extra.jpg").write_bytes(b"x" * 30)

    cp._purge_cache()

    assert list(thumbdir.iterdir()) == []


def test_import_must_not_register_global_cleanup():
    """导入本模块**不能**注册全局退出清理 —— 注册只发生在服务进程的 `main()`。

    2026-10-31 实测踩到：`crawl_probe` 曾在模块顶层 `atexit.register`，于是任何
    `import app` 的短命进程（面板自检的 `python -c "import app"` 子进程、pytest、
    一次性脚本）退出时都会清空线上封面缓存；点一次一键重启用缓存就没了，
    排查时还先怀疑了半天端口竞争。
    """
    import atexit
    import importlib

    before = atexit._ncallbacks()
    importlib.reload(cp)
    assert atexit._ncallbacks() == before, "导入模块时注册了全局退出清理"


def test_server_registers_cleanup_on_startup():
    """服务进程要真的登记：`services.server._register_exit_cleanup` 执行后回调数 +1。"""
    import atexit

    import services.server as server

    before = atexit._ncallbacks()
    server._register_exit_cleanup()
    assert atexit._ncallbacks() == before + 1, "服务进程没有登记退出清理"


def test_purge_missing_dir_is_harmless(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CACHE_DIR", str(tmp_path / "nope"))
    cp._purge_cache()      # 不抛即通过
