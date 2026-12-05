# -*- coding: utf-8 -*-
"""封面缓存链（磁盘键 / LRU / 载荷组装）的判据。

与 `test_images_guards.py` 同批拆出（单文件代码行预算）。这里管的是封面从
"源文件/压缩包"走到"HTTP 载荷"的整条链——每一环错了都不报错，只是**变慢或变旧**：

- 磁盘键写错 → 每次请求都重新解码（一页 20 张封面 ≈ 几百毫秒）；
- LRU 逐出方向写反 → 把刚放进来的扔掉，下一页又重算（"缓存越大越慢"）；
- 动图落盘命名写错 → 动图退化成静态缩略图，或者每次请求都解压一遍。
"""
import io
import os
import sys
import time
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from panel import images as pi  # noqa: E402
from panel.deps import PILImage, PIL_OK  # noqa: E402

pytestmark = pytest.mark.skipif(not PIL_OK, reason="未安装 Pillow")


def _noise_jpeg(size=(900, 900), quality=95):
    raw = os.urandom(size[0] * size[1] * 3)
    buf = io.BytesIO()
    PILImage.frombytes("RGB", size, raw).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _gif_bytes(frames=3, size=(80, 80)):
    pics = [PILImage.new("RGB", size, (i * 60 % 255, 10, 10)) for i in range(frames)]
    buf = io.BytesIO()
    pics[0].save(buf, "GIF", save_all=True, append_images=pics[1:], duration=60, loop=0)
    return buf.getvalue()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(pi, "THUMB_DIR", str(tmp_path / "thumb"))
    monkeypatch.setattr(pi, "LOW_DIR", str(tmp_path / "low"))
    monkeypatch.setattr(pi, "cover_cache", type(pi.cover_cache)())
    monkeypatch.setattr(pi, "_cover_cache_bytes", [0])
    return tmp_path


# ---------------- 磁盘键 ----------------

def test_thumb_key_file_and_zip_differ(env):
    """文件源与压缩包源用不同的键段（同名文件与包内条目不能撞键）。"""
    p = env / "a.jpg"
    p.write_bytes(b"x")

    k_file = pi._thumb_disk_key(("file", str(p)))
    k_zip = pi._thumb_disk_key(("zip", str(p), "a.jpg"))

    assert k_file and k_zip and k_file != k_zip, (k_file, k_zip)


def test_thumb_key_changes_with_mtime(env):
    """源文件改动后键必须变（否则改完图还是旧封面）。"""
    p = env / "b.jpg"
    p.write_bytes(b"x")
    k1 = pi._thumb_disk_key(("file", str(p)))
    old = time.time() - 1000
    os.utime(str(p), (old, old))
    k2 = pi._thumb_disk_key(("file", str(p)))

    assert k1 != k2, (k1, k2)


def test_thumb_key_none_when_source_missing(env):
    assert pi._thumb_disk_key(("file", str(env / "没有.jpg"))) is None


# ---------------- 磁盘写入命名 ----------------

def test_disk_write_static_uses_jpg_slot(env):
    """静图缩略图固定写 `键.jpg`（读取侧只认这个名字；写成 _anim 就永远命不中）。"""
    pi._cover_disk_write("k1", b"jpeg", "001.jpg", anim=False)

    assert os.path.exists(os.path.join(pi.THUMB_DIR, "k1.jpg")), os.listdir(pi.THUMB_DIR)


def test_disk_write_anim_keeps_source_ext(env):
    pi._cover_disk_write("k2", b"gif", "001.GIF", anim=True)

    assert os.path.exists(os.path.join(pi.THUMB_DIR, "k2_anim.gif")), os.listdir(pi.THUMB_DIR)


# ---------------- 内存 LRU ----------------

def test_lru_evicts_oldest(env, monkeypatch):
    """逐出方向写反会把**刚放进来**的扔掉：读一页封面等于没缓存。"""
    monkeypatch.setattr(pi, "COVER_CACHE_MAX", 2)
    pi._cover_cache_put("a", (b"1", "image/jpeg"))
    pi._cover_cache_put("b", (b"2", "image/jpeg"))
    pi._cover_cache_put("c", (b"3", "image/jpeg"))

    assert list(pi.cover_cache) == ["b", "c"], list(pi.cover_cache)


def test_lru_respects_byte_budget(env, monkeypatch):
    monkeypatch.setattr(pi, "COVER_CACHE_MAX_BYTES", 10)
    pi._cover_cache_put("a", (b"123456", "image/jpeg"))
    pi._cover_cache_put("b", (b"123456", "image/jpeg"))

    assert list(pi.cover_cache) == ["b"], list(pi.cover_cache)
    assert pi._cover_cache_bytes[0] == 6, pi._cover_cache_bytes[0]


def test_lru_replacing_same_key_keeps_bytes_consistent(env):
    pi._cover_cache_put("a", (b"12345", "image/jpeg"))
    pi._cover_cache_put("a", (b"12", "image/jpeg"))

    assert pi._cover_cache_bytes[0] == 2, pi._cover_cache_bytes[0]


# ---------------- 载荷组装 ----------------

def test_payload_without_cover(env):
    assert pi.cover_payload({"path": "x"}) == (None, None, None)


def test_payload_second_call_hits_memory(env, monkeypatch):
    """第二次同源请求必须命中内存 LRU，不再解压源包。"""
    z = env / "d.zip"
    z.write_bytes(b"PK")
    work = {"path": str(z), "cover": ("zip", str(z), "001.jpg")}
    monkeypatch.setattr(pi, "_archive_read", lambda _p, _n: _noise_jpeg())
    pi.cover_payload(work)

    calls = []
    monkeypatch.setattr(pi, "_archive_read", lambda _p, n: calls.append(n) or _noise_jpeg())

    kind, _data, mime = pi.cover_payload(work)

    assert kind == "bytes" and mime == "image/jpeg", (kind, mime)
    assert calls == [], "内存命中还去读源包了"


def test_payload_zip_source(env, monkeypatch):
    z = env / "w.zip"
    with zipfile.ZipFile(str(z), "w") as zf:
        zf.writestr("001.jpg", _noise_jpeg())
    monkeypatch.setattr(pi, "_archive_read",
                        lambda p, name: _noise_jpeg())

    kind, data, mime = pi.cover_payload({"path": str(z), "cover": ("zip", str(z), "001.jpg")})

    assert kind == "bytes" and mime == "image/jpeg", (kind, mime)
    # 落盘缓存 + 进内存（3.7.124：原 file 源那两条断言并到这里）
    assert any(n.endswith(".jpg") for n in os.listdir(pi.THUMB_DIR)), os.listdir(pi.THUMB_DIR)
    assert pi.cover_cache, "没进内存 LRU"


def test_payload_rar_branch(env, monkeypatch):
    monkeypatch.setattr(pi, "RAR_AVAILABLE", True)
    seen = []
    monkeypatch.setattr(pi, "_archive_read",
                        lambda p, name: seen.append(name) or _noise_jpeg())

    kind, _data, mime = pi.cover_payload(
        {"path": "x.rar", "cover": ("rar", str(env / "x.rar"), "001.jpg")})

    assert kind == "bytes" and seen == ["001.jpg"], (kind, seen)


def test_payload_rar_unavailable_reads_nothing(env, monkeypatch):
    """没装 rarfile 时不能去读（`and` 写 `or` 会照样走 _archive_read）。"""
    monkeypatch.setattr(pi, "RAR_AVAILABLE", False)
    called = []
    monkeypatch.setattr(pi, "_archive_read", lambda p, n: called.append(n) or b"x")

    assert pi.cover_payload({"path": "x.rar",
                             "cover": ("rar", "x.rar", "001.jpg")}) == (None, None, None)
    assert called == [], called


def test_payload_animated_zip_source_writes_anim_cache(env, monkeypatch):
    """压缩包源的动图要落 `_anim.gif` 再发文件——否则每次请求都解压一遍整包。"""
    gif = _gif_bytes()
    z = env / "w.zip"
    z.write_bytes(b"PK fake")
    monkeypatch.setattr(pi, "_archive_read", lambda p, n: gif)

    kind, payload, mime = pi.cover_payload(
        {"path": str(z), "cover": ("zip", str(z), "001.gif")})

    assert kind == "file" and payload.endswith("_anim.gif"), (kind, payload)
    assert os.path.exists(payload) and open(payload, "rb").read() == gif
    assert mime == "image/gif", mime


def test_payload_animated_jpg_source_not_written_as_anim(env, monkeypatch):
    """`.jpg` 源走到动图分支说明解码失败，原字节不可复用 → **不落盘**。"""
    z = env / "w2.zip"
    z.write_bytes(b"PK fake")
    monkeypatch.setattr(pi, "_archive_read", lambda p, n: b"broken-jpeg")

    kind, payload, _mime = pi.cover_payload(
        {"path": str(z), "cover": ("zip", str(z), "001.jpg")})

    assert kind == "bytes" and payload == b"broken-jpeg", (kind, payload)
    assert not os.path.exists(pi.THUMB_DIR) or not os.listdir(pi.THUMB_DIR), os.listdir(pi.THUMB_DIR)


def test_payload_disk_cache_hit_skips_source(env, monkeypatch):
    """磁盘缓存命中后不再读源（包被移走后封面也不该 404）。"""
    z = env / "f.zip"
    z.write_bytes(b"PK")
    work = {"path": str(z), "cover": ("zip", str(z), "001.jpg")}
    monkeypatch.setattr(pi, "_archive_read", lambda _p, _n: _noise_jpeg())
    pi.cover_payload(work)
    monkeypatch.setattr(pi, "cover_cache", type(pi.cover_cache)())
    called = []
    monkeypatch.setattr(pi, "_cover_source_bytes", lambda k, c: called.append(1) or b"")

    kind, _data, mime = pi.cover_payload(work)

    assert kind == "bytes" and mime == "image/jpeg", (kind, mime)
    assert called == [], "磁盘命中还去读源了"


def test_payload_source_missing(env, monkeypatch):
    """包里读不到该条目 → 三个 None（调用方按 404 处理）。"""
    monkeypatch.setattr(pi, "_archive_read", lambda _p, _n: None)
    assert pi.cover_payload(
        {"path": "x.zip", "cover": ("zip", "x.zip", "没有.jpg")}) == (None, None, None)


# ---------------- 兼容接口 ----------------

def test_read_cover_returns_bytes_for_file_kind(env, monkeypatch):
    p = env / "g.jpg"
    p.write_bytes(b"jpeg-bytes")
    monkeypatch.setattr(pi, "cover_payload", lambda w: ("file", str(p), "image/jpeg"))

    assert pi.read_cover({}) == (b"jpeg-bytes", "image/jpeg")


def test_read_cover_passthrough_for_bytes(env, monkeypatch):
    monkeypatch.setattr(pi, "cover_payload", lambda w: ("bytes", b"raw", "image/png"))

    assert pi.read_cover({}) == (b"raw", "image/png")


def test_read_cover_missing_payload(env, monkeypatch):
    """payload 为空时不能继续（`if not payload` 去掉 not 会去 open(None)）。"""
    monkeypatch.setattr(pi, "cover_payload", lambda w: ("file", "", "image/jpeg"))

    assert pi.read_cover({}) == (None, None)


def test_read_cover_file_unreadable(env, monkeypatch):
    monkeypatch.setattr(pi, "cover_payload",
                        lambda w: ("file", str(env / "没有.jpg"), "image/jpeg"))

    assert pi.read_cover({}) == (None, None)
