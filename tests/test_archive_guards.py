# -*- coding: utf-8 -*-
"""压缩包句柄 / 重试 / 缓存的判据。

来由：`panel/archive.py` 首次进变异测试，35 个变异体只杀死 16 个（46%）——它是全项目
**唯一会动用户文件**的底层模块（改名/移动/删目录都过它），盲区却最大。存活点集中在三类：

1. **重试与失败返回**（`_rename_with_retry` / `_move_with_retry`）：失败回 True 就等于
   "改名失败但上层以为改好了"，作品会同时存在于新旧两个位置或直接消失。
2. **句柄 LRU 与逐出方向**（`popitem(last=False)`）：反了会把**刚打开**的句柄扔掉，
   下次读页重新开包；极端情况下逐出的正是正在读的那个。
3. **视频临时缓存的容量/时效清理**：条件反了会删掉新缓存、留下过期文件，或者反过来撑爆磁盘。

读源码时踩到一个坑：**变异测试跑着的时候读被测文件，读到的是中间态**（当时看到
`while pending or ...`，实际是 `and`）。此处全部按跑完后的还原态核对过行号。
"""
import os
import threading
import time
import zipfile

import pytest

from panel import archive as ar

JPG = b"\xff\xd8\xff\xe0 fake-jpg"


@pytest.fixture()
def cache():
    """每个用例独占句柄/页缓存/路径锁（模块级单例，不清会串味）。

    **退出时必须显式关闭句柄**：模块里靠 GC 回收，但测试的临时目录随后就要被删，
    Windows 上开着的句柄会锁住文件，pytest 清理 tmp 时抛 unraisable 异常、整轮变红。
    """
    def _reset():
        for ent in list(ar._archive_handles.values()):
            try:
                ent[0].close()
            except Exception:
                continue        # 句柄已损坏：关不掉就交给 GC，别在这里吞成静默成功
        ar._archive_handles.clear()
        ar._page_cache.clear()
        ar._page_cache_bytes[0] = 0
        ar._path_locks.clear()

    _reset()
    yield
    _reset()


def _zip(path, n=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        for i in range(n):
            z.writestr("%02d.jpg" % i, JPG)
    return path


# ---------------- 句柄复用与 LRU ----------------

def test_handle_is_reused_while_mtime_matches(tmp_path, cache):
    """同一 mtime 必须复用同一个句柄（每页重开压缩包是 3.7 重构前的老问题）。"""
    p = _zip(tmp_path / "a.zip")
    m = os.stat(p).st_mtime_ns

    assert ar._archive_handle(str(p), m) is ar._archive_handle(str(p), m)


def test_handle_reopened_when_source_changes(tmp_path, cache):
    """源文件变动 → 换新句柄（旧句柄里的目录已过期）。"""
    p = _zip(tmp_path / "a.zip")
    m = os.stat(p).st_mtime_ns
    first = ar._archive_handle(str(p), m)

    assert ar._archive_handle(str(p), m + 1) is not first


def test_handle_lru_keeps_the_newest(tmp_path, cache):
    """超过上限时逐出**最旧**的：`popitem(last=False)` 反了就把刚打开的扔掉。"""
    paths = [_zip(tmp_path / ("w%d.zip" % i)) for i in range(ar.ARCHIVE_OPEN_MAX + 2)]
    for p in paths:
        ar._archive_handle(str(p), 1)

    keys = [os.path.abspath(str(p)) for p in paths]
    assert len(ar._archive_handles) == ar.ARCHIVE_OPEN_MAX
    assert keys[-1] in ar._archive_handles, "刚打开的句柄被逐出了"
    assert keys[0] not in ar._archive_handles, "最旧的句柄没被逐出"


# ---------------- _archive_quiesce：撒手与等待 ----------------

def test_quiesce_returns_immediately_when_nothing_holds(tmp_path, cache):
    """没人持锁时必须立刻返回 —— 每删一部作品都空等满 timeout 是不可接受的。"""
    p = str(_zip(tmp_path / "a.zip"))

    t0 = time.time()
    ar._archive_quiesce([p], timeout=2.0)
    dt = time.time() - t0

    assert dt < 0.5, "空等 %.2f 秒（循环条件写成了 or）" % dt


def test_quiesce_gives_up_after_timeout(tmp_path, cache):
    """有人正在读（持锁）时按 timeout 放弃等待，不能无限阻塞调用方（UI 线程）。"""
    p = str(_zip(tmp_path / "a.zip"))
    lock = ar._path_lock(os.path.abspath(p))
    holding = threading.Event()
    release = threading.Event()

    def hold():
        lock.acquire()
        holding.set()
        try:
            release.wait(3)
        finally:
            lock.release()

    th = threading.Thread(target=hold, daemon=True)
    th.start()
    try:
        assert holding.wait(3), "持锁线程没起来"
        t0 = time.time()
        ar._archive_quiesce([p], timeout=0.2)
        dt = time.time() - t0
    finally:
        release.set()
        th.join(5)

    assert not th.is_alive(), "持锁线程没退出（会污染后续用例）"
    assert 0.15 <= dt < 0.7, "等待了 %.2f 秒（blocking=False 被改成了 True）" % dt


# ---------------- _rename_with_retry / _move_with_retry：失败必须回 False ----------------

def _winerror(code):
    e = OSError("占用模拟")
    e.winerror = code
    return e


def test_rename_retries_on_sharing_violation(tmp_path, cache, monkeypatch):
    """WinError 32（被占用）要重试，第二次成功就算成功。"""
    calls = []
    real = os.rename

    def flaky(src, dst):
        calls.append(1)
        if len(calls) == 1:
            raise _winerror(32)
        return real(src, dst)

    monkeypatch.setattr(ar.os, "rename", flaky)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)
    src = tmp_path / "a.zip"
    src.write_bytes(b"x")
    dst = tmp_path / "b.zip"

    ok, err = ar._rename_with_retry(str(src), str(dst))

    assert ok is True and dst.exists(), err
    assert len(calls) == 2, calls


def test_rename_gives_up_immediately_on_other_errors(tmp_path, cache, monkeypatch):
    """非共享冲突（路径非法等）不该重试三次 —— 白等 1.2 秒还拖慢批量操作。"""
    calls = []

    def boom(src, dst):
        calls.append(1)
        raise _winerror(3)

    monkeypatch.setattr(ar.os, "rename", boom)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)

    ok, err = ar._rename_with_retry("a", "b")

    assert ok is False, "失败却回了 True"
    assert len(calls) == 1, "非重试错误重试了 %d 次" % len(calls)


def test_rename_reports_failure_after_exhausting_retries(tmp_path, cache, monkeypatch):
    """重试用尽仍失败 → (False, 原因)，绝不能回 True。"""
    calls = []

    def always(src, dst):
        calls.append(1)
        raise _winerror(32)

    monkeypatch.setattr(ar.os, "rename", always)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)

    ok, err = ar._rename_with_retry("a", "b")

    assert ok is False, "改完名却没改成，回执说成功了"
    assert err
    assert len(calls) == 3, calls


def test_move_retries_on_sharing_violation(tmp_path, cache, monkeypatch):
    calls = []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) == 1:
            raise _winerror(33)
        os.rename(src, dst)

    monkeypatch.setattr(ar.shutil, "move", flaky)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)
    src = tmp_path / "a.zip"
    src.write_bytes(b"x")

    ok, err = ar._move_with_retry(str(src), str(tmp_path / "b.zip"))

    assert ok is True, err
    assert len(calls) == 2, calls


def test_move_gives_up_immediately_on_other_errors(tmp_path, cache, monkeypatch):
    calls = []

    def boom(src, dst):
        calls.append(1)
        raise _winerror(5)

    monkeypatch.setattr(ar.shutil, "move", boom)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)

    ok, _err = ar._move_with_retry("a", "b")

    assert ok is False
    assert len(calls) == 1, calls


def test_move_reports_failure_after_exhausting_retries(tmp_path, cache, monkeypatch):
    calls = []

    def always(src, dst):
        calls.append(1)
        raise _winerror(32)

    monkeypatch.setattr(ar.shutil, "move", always)
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)

    ok, err = ar._move_with_retry("a", "b")

    assert ok is False, "搬不动却报成功 → 作品会同时出现在两处或都不在"
    assert err and len(calls) == 3, calls


def test_move_reports_non_oserror_as_failure(tmp_path, cache, monkeypatch):
    """非 OSError（比如目标类型不对）同样要如实回失败。"""

    def boom(src, dst):
        raise ValueError("目标不是路径")

    monkeypatch.setattr(ar.shutil, "move", boom)

    ok, err = ar._move_with_retry("a", "b")

    assert ok is False and "目标不是路径" in err, err


# ---------------- 页缓存 LRU ----------------

def test_page_cache_evicts_oldest_first(cache, monkeypatch):
    """超条目上限时逐出最旧那页（`popitem(last=False)` 反了就逐出刚缓存的）。"""
    monkeypatch.setattr(ar, "PAGE_CACHE_MAX_ITEMS", 2)
    ar._page_cache_put("k1", (b"a", "image/jpeg"))
    ar._page_cache_put("k2", (b"b", "image/jpeg"))
    ar._page_cache_put("k3", (b"c", "image/jpeg"))

    assert "k1" not in ar._page_cache, "最旧的没被逐出"
    assert "k3" in ar._page_cache, "刚缓存的被逐出了"
    assert ar._page_cache_bytes[0] == 2, ar._page_cache_bytes[0]


def test_page_cache_get_promotes_to_newest(cache):
    """命中即提到队尾（LRU 语义），否则热页会被当冷页先逐出。"""
    ar._page_cache_put("k1", (b"a", "image/jpeg"))
    ar._page_cache_put("k2", (b"b", "image/jpeg"))
    ar._page_cache_get("k1")

    assert list(ar._page_cache)[-1] == "k1"


# ---------------- 视频临时缓存：时效与容量 ----------------

def test_purge_video_tmp_only_removes_expired(tmp_path, cache, monkeypatch):
    """只清 24 小时以上的（条件写成 `<= 86400` 会把刚缓存的视频删掉）。"""
    d = tmp_path / "v"
    d.mkdir()
    monkeypatch.setattr(ar, "VIDEO_TMP_DIR", str(d))
    old = d / "old.webm"
    old.write_bytes(b"x" * 10)
    os.utime(str(old), (time.time() - 90000, time.time() - 90000))
    fresh = d / "new.webm"
    fresh.write_bytes(b"y" * 10)

    ar.purge_video_tmp()

    assert not old.exists(), "过期缓存没清掉"
    assert fresh.exists(), "刚缓存的视频被当过期删了"


def test_video_tmp_works_when_dir_already_exists(tmp_path, cache, monkeypatch):
    """目录已存在是常态（第二次播放）—— `exist_ok=False` 会直接让视频页打不开。"""
    d = tmp_path / "v"
    d.mkdir()
    monkeypatch.setattr(ar, "VIDEO_TMP_DIR", str(d))

    p = ar._video_tmp_file("页键", b"video-bytes")

    assert p and os.path.isfile(p), p
    with open(p, "rb") as f:
        assert f.read() == b"video-bytes"


def test_video_tmp_keeps_cache_under_limit(tmp_path, cache, monkeypatch):
    """总量没超上限时不该删任何缓存（`<=` 写成 `>` 会反过来狂删）。"""
    d = tmp_path / "v"
    d.mkdir()
    monkeypatch.setattr(ar, "VIDEO_TMP_DIR", str(d))
    monkeypatch.setattr(ar, "VIDEO_TMP_MAX", 1000)
    keep = d / "keep.webm"
    keep.write_bytes(b"k" * 100)

    ar._video_tmp_file("新页键", b"d" * 10)

    assert keep.exists(), "没超上限却把别人的缓存删了"


def test_video_tmp_evicts_when_over_limit(tmp_path, cache, monkeypatch):
    """超上限时按最旧优先清理，直到能腾出位置。"""
    d = tmp_path / "v"
    d.mkdir()
    monkeypatch.setattr(ar, "VIDEO_TMP_DIR", str(d))
    monkeypatch.setattr(ar, "VIDEO_TMP_MAX", 200)
    old = d / "old.webm"
    old.write_bytes(b"o" * 150)
    os.utime(str(old), (time.time() - 500, time.time() - 500))

    p = ar._video_tmp_file("新页键", b"n" * 100)

    assert p and os.path.isfile(p), p
    assert not old.exists(), "超上限时没清理旧缓存"


def test_video_tmp_does_not_rewrite_existing_file(tmp_path, cache, monkeypatch):
    """同一页重复请求复用已落盘文件，不重写（重写会刷新 mtime，让浏览器缓存一直失效）。"""
    d = tmp_path / "v"
    d.mkdir()
    monkeypatch.setattr(ar, "VIDEO_TMP_DIR", str(d))

    p1 = ar._video_tmp_file("页键", b"video-bytes")
    m1 = os.stat(p1).st_mtime_ns
    time.sleep(0.02)
    p2 = ar._video_tmp_file("页键", b"video-bytes")

    assert p1 == p2
    assert os.stat(p2).st_mtime_ns == m1, "重复请求把文件重写了一遍"


# ---------------- 失败返回与页读取边界 ----------------

def test_rename_failure_reports_false(tmp_path, monkeypatch):
    """改名失败必须回 False：回 True 等于"上层以为改好了"，作品同时存在于新旧两个位置。"""
    def boom(a, b):
        raise OSError(13, "permission denied")

    monkeypatch.setattr(ar.os, "rename", boom)

    ok, msg = ar._rename_with_retry(str(tmp_path / "a"), str(tmp_path / "b"))

    assert ok is False, ok
    assert msg, "失败时没带回原因"


def test_move_failure_reports_false(tmp_path, monkeypatch):
    def boom(a, b):
        raise OSError(13, "permission denied")

    monkeypatch.setattr(ar.shutil, "move", boom)

    ok, msg = ar._move_with_retry(str(tmp_path / "a"), str(tmp_path / "b"))

    assert ok is False, ok
    assert msg, "失败时没带回原因"


def test_page_source_rejects_out_of_range(tmp_path):
    """越界页必须回空三元组：`n < 0 or n >= len(pages)` 写成 `and` 后，
    首页往回翻一页会读到**最后一页**，请求第 999 页则直接 IndexError。"""
    img = tmp_path / "001.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0jpeg")
    work = {"page_files": [{"p": str(img)}]}

    assert ar.page_source(work, -1) == (None, None, None)
    assert ar.page_source(work, 5) == (None, None, None)


def test_page_source_reads_zip_entry(tmp_path):
    """`pg.get("z") or pg.get("r")` 写成 `and`：z 页的路径变空 → 整页读不出来（白页）。"""
    z = tmp_path / "w.zip"
    with zipfile.ZipFile(str(z), "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0jpeg")
    work = {"page_files": [{"z": str(z), "n": "001.jpg"}]}

    kind, data, mime = ar.page_source(work, 0)

    assert kind == "bytes" and data, (kind, data)
    assert mime == "image/jpeg", mime


def test_page_source_reads_entry_via_r_key(tmp_path):
    """`r` 键页（rar 分支）也要读得出来：链式 `or` 的**第二段**写成 `and` 时，
    z 为空、r 有值的那条路会变成空路径 → 整页白。"""
    z = tmp_path / "r.zip"
    with zipfile.ZipFile(str(z), "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0jpeg")
    work = {"page_files": [{"r": str(z), "n": "001.jpg"}]}

    kind, data, mime = ar.page_source(work, 0)

    assert kind == "bytes" and data, (kind, data)
    assert mime == "image/jpeg", mime
