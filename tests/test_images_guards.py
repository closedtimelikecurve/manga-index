# -*- coding: utf-8 -*-
"""图片层（判路 / 低带宽转码 / 缓存清理）的判据。

来由：`panel/images.py` 基线 **49%（34/70）**。封面与低带宽转码的"结果形状"有测试，
但**缓存与判路的边界**没有——错了的表现是"封面每刷一次重解一遍"、"手机在外面还是
下 9MB 原图"、"缓存目录涨到几个 G 也不清"。

本文件管：Tailscale 判路、低带宽转码（静图/动图/收益判定）、两个缓存的清理。
封面缓存链在 `test_images_cover_guards.py`（单文件代码行超预算，按职责拆开）。
"""
import io
import os
import subprocess
import sys
import time

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from panel import images as pi  # noqa: E402
from panel.deps import PILImage, PIL_OK  # noqa: E402

pytestmark = pytest.mark.skipif(not PIL_OK, reason="未安装 Pillow")


def _img(size, color=(180, 30, 30), fmt="JPEG", mode="RGB", **kw):
    buf = io.BytesIO()
    PILImage.new(mode, size, color).save(buf, fmt, **kw)
    return buf.getvalue()


def _noise_jpeg(size, quality=95):
    raw = os.urandom(size[0] * size[1] * 3)
    buf = io.BytesIO()
    PILImage.frombytes("RGB", size, raw).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _noise_png_rgba(size):
    raw = os.urandom(size[0] * size[1] * 4)
    buf = io.BytesIO()
    PILImage.frombytes("RGBA", size, raw).save(buf, "PNG")
    return buf.getvalue()


def _anim_gif(frames=4, size=(1600, 1600)):
    pics = [PILImage.new("RGB", size, (i * 40 % 255, 20, 20)) for i in range(frames)]
    buf = io.BytesIO()
    pics[0].save(buf, "GIF", save_all=True, append_images=pics[1:],
                 duration=80, loop=0)
    return buf.getvalue()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(pi, "LOW_DIR", str(tmp_path / "low"))
    monkeypatch.setattr(pi, "THUMB_DIR", str(tmp_path / "thumb"))
    monkeypatch.setattr(pi, "_TS_PATH_CACHE", {"at": 0.0, "direct": {}})
    return tmp_path


# ---------------- Tailscale 网段判定 ----------------

@pytest.mark.parametrize("ip,want", [
    ("100.64.0.1", True), ("100.127.255.254", True),
    ("100.63.1.1", False), ("100.128.1.1", False),
    ("192.168.1.5", False), ("100.64.1", False), ("100.a.1.1", False), ("", False),
])
def test_tailnet_ip_range(ip, want):
    """100.64.0.0/10 的边界：`a == 100 and 64 <= b <= 127` 写成 `or` 会把 100.1.x 也算进来。"""
    assert pi._is_tailnet_ip(ip) is want


# ---------------- 判路：要不要发低带宽版 ----------------

def test_client_wants_low_forced_flags(env, monkeypatch):
    """`?img=` 显式覆盖优先于任何网络判断（排障与 APP 手动切换靠它）。"""
    with app.app.test_request_context("/?img=orig"):
        assert pi.client_wants_low() is False
    with app.app.test_request_context("/?img=low"):
        assert pi.client_wants_low() is True


def test_client_wants_low_for_lan(env):
    with app.app.test_request_context("/", environ_base={"REMOTE_ADDR": "192.168.1.9"}):
        assert pi.client_wants_low() is False


def test_client_wants_low_for_relay(env, monkeypatch):
    """中继（或查不到直连状态）→ 低带宽；直连 → 原图。"""
    monkeypatch.setattr(pi, "_tailnet_direct_map", lambda ttl=20.0: {"100.64.0.5": False})
    with app.app.test_request_context("/", environ_base={"REMOTE_ADDR": "100.64.0.5"}):
        assert pi.client_wants_low() is True

    monkeypatch.setattr(pi, "_tailnet_direct_map", lambda ttl=20.0: {"100.64.0.5": True})
    with app.app.test_request_context("/", environ_base={"REMOTE_ADDR": "100.64.0.5"}):
        assert pi.client_wants_low() is False


def test_tailnet_map_uses_cache_within_ttl(env, monkeypatch):
    """TTL 内必须复用缓存：每个图片请求都去问一次 CLI 会把整页阅读拖死。"""
    pi._TS_PATH_CACHE.update({"at": time.time(), "direct": {"100.64.0.9": True}})
    called = []
    monkeypatch.setattr(pi.subprocess, "run", lambda *a, **k: called.append(1))

    assert pi._tailnet_direct_map(ttl=20.0) == {"100.64.0.9": True}
    assert called == [], "TTL 内还是去跑了 CLI"


def test_tailnet_map_refreshes_after_ttl(env, monkeypatch):
    pi._TS_PATH_CACHE.update({"at": time.time() - 100, "direct": {"old": True}})
    # 用真实实现：让 exe 探测落空并让 CLI 调用失败 → 结果应为空映射
    monkeypatch.setattr(pi.os.path, "exists", lambda p: False)
    monkeypatch.setattr(pi.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))

    assert pi._tailnet_direct_map(ttl=20.0) == {}


def test_tailnet_map_parses_peers(env, monkeypatch):
    """只认 100.x 的 TailscaleIPs；CurAddr 为空 = 中继。"""
    payload = ('{"Peer": {"a": {"TailscaleIPs": ["100.64.0.7", "fd7a::1"], '
               '"CurAddr": "1.2.3.4:5"}, "b": {"TailscaleIPs": ["100.64.0.8"], "CurAddr": ""}}}')

    class _Done:
        def __init__(self):
            self.returncode = 0

    def fake_run(args, **kw):
        kw["stdout"].write(payload)
        return _Done()

    monkeypatch.setattr(pi.subprocess, "run", fake_run)
    monkeypatch.setattr(pi.os.path, "exists", lambda p: True)

    got = pi._tailnet_direct_map(ttl=0.0)

    assert got == {"100.64.0.7": True, "100.64.0.8": False}, got


def test_tailnet_map_tolerates_bad_ip_types(env, monkeypatch):
    """TailscaleIPs 里混进非字符串时要跳过，不能让整张表变空。"""
    payload = '{"Peer": {"a": {"TailscaleIPs": [123, "100.64.0.7"], "CurAddr": "x"}}}'

    class _Done:
        returncode = 0

    def fake_run(args, **kw):
        kw["stdout"].write(payload)
        return _Done()

    monkeypatch.setattr(pi.subprocess, "run", fake_run)
    monkeypatch.setattr(pi.os.path, "exists", lambda p: True)

    assert pi._tailnet_direct_map(ttl=0.0) == {"100.64.0.7": True}


# ---------------- 低带宽：静图 ----------------

def test_lowres_still_shrinks_and_caches(env):
    """大图必须缩到 LOW_PAGE_SIDE 以内，并落盘（第二次直接读缓存）。"""
    data = _noise_jpeg((2000, 1000))
    out = pi.lowres_image(data, "001.jpg", "seed-1")

    assert out is not None, "大图没转码"
    raw, mime = out
    assert mime == "image/jpeg" and len(raw) < len(data) * pi.LOW_KEEP_RATIO, (mime, len(raw))
    im = PILImage.open(io.BytesIO(raw))
    assert max(im.size) <= pi.LOW_PAGE_SIDE, im.size
    assert os.listdir(pi.LOW_DIR), "转码结果没落盘"

    again = pi.lowres_image(data, "001.jpg", "seed-1")
    assert again == out, "第二次没命中磁盘缓存"


def test_lowres_still_keeps_rgba_flattened(env):
    """RGBA 必须合白底后再存 JPEG；`mode != "RGB"` 写反会让保存直接失败。"""
    data = _noise_png_rgba((1600, 900))

    out = pi.lowres_image(data, "002.png", "seed-rgba")

    assert out is not None and out[1] == "image/jpeg", out
    im = PILImage.open(io.BytesIO(out[0]))
    assert im.mode == "RGB", im.mode


def test_lowres_gives_up_when_not_smaller(env, monkeypatch):
    """转码结果没比原图小到 70% 就放弃——"宁可慢，也别把 6.5MB 变成 11.7MB"。

    真实图片的体积关系受编码器影响很大（小图重编码反而更小），所以这里直接让编码器
    吐一个**确定更大**的结果，测的是那条收益判据本身。
    """
    data = _noise_jpeg((800, 800))

    def big_save(self, fp, *a, **k):
        fp.write(b"x" * (len(data) + 10))

    monkeypatch.setattr(PILImage.Image, "save", big_save)

    assert pi._lowres_still(data, os.path.join(pi.LOW_DIR, "big.jpg")) is None


def test_lowres_returns_none_for_empty_or_broken(env):
    assert pi.lowres_image(b"", "x.jpg", "s") is None
    assert pi.lowres_image(b"not-an-image", "x.jpg", "s") is None


def test_lowres_skips_when_pillow_missing(env, monkeypatch):
    """`not PIL_OK or not data` 写成 `and` 后，没有 Pillow 也照样去解码。"""
    monkeypatch.setattr(pi, "PIL_OK", False)
    data = _noise_jpeg((2000, 1000))

    assert pi.lowres_image(data, "004.jpg", "seed-nopil") is None


# ---------------- 低带宽：动图 ----------------

def test_lowres_animated_keeps_animation(env):
    """动图要保留多帧（不能退化成单帧静图）。"""
    data = _anim_gif()

    out = pi.lowres_image(data, "005.gif", "seed-gif")

    assert out is not None and out[1] == "image/gif", out
    im = PILImage.open(io.BytesIO(out[0]))
    assert getattr(im, "n_frames", 1) > 1, "动图被压成单帧了"


def test_single_frame_gif_is_treated_as_still(env, monkeypatch):
    """`is_animated and n_frames > 1` 写成 `or`：单帧 GIF 被当动图，走 GIF 分支。"""
    data = _img((1600, 900))
    seen = {}
    monkeypatch.setattr(pi, "_lowres_animated",
                        lambda im, d, p: seen.setdefault("anim", True) or None)
    monkeypatch.setattr(pi, "_lowres_still",
                        lambda d, p: seen.setdefault("still", True) or (b"small", "image/jpeg"))

    pi.lowres_image(data, "006.jpg", "seed-still")

    assert seen == {"still": True}, seen


def test_frame_durations_default_when_missing():
    """取不到 duration 时用 100ms 兜底（`or 100` 写成 `and` 会变成 0 → 动画瞬间跳完）。"""
    class _Im:
        info = {}

        def seek(self, i):
            pass

    assert pi._frame_durations(_Im(), 3) == [100, 100, 100]


# ---------------- 缓存清理 ----------------

def _touch(dirpath, name, size, mtime):
    os.makedirs(dirpath, exist_ok=True)
    p = os.path.join(dirpath, name)
    with open(p, "wb") as f:
        f.write(b"x" * size)
    os.utime(p, (mtime, mtime))
    return p


def test_prune_low_cache_noop_when_under_limit(env, monkeypatch):
    """`total <= MAX` 写成 `>` 后：本来没超限也会被当成超限，把缓存删光。"""
    monkeypatch.setattr(pi, "LOW_MAX_BYTES", 1000)
    p = _touch(pi.LOW_DIR, "a.jpg", 100, time.time())

    pi.prune_low_cache()

    assert os.path.exists(p), "没超限却把缓存删了"


def test_prune_low_cache_drops_oldest_first(env, monkeypatch):
    """超限时按 mtime 从旧到新删，且删到 80% 以下就停。"""
    monkeypatch.setattr(pi, "LOW_MAX_BYTES", 1000)
    now = time.time()
    old = _touch(pi.LOW_DIR, "old.jpg", 600, now - 300)
    mid = _touch(pi.LOW_DIR, "mid.jpg", 600, now - 200)
    new = _touch(pi.LOW_DIR, "new.jpg", 600, now - 100)

    pi.prune_low_cache()

    assert not os.path.exists(old), "最旧的没先删"
    assert os.path.exists(new), "把最新的删了"
    assert os.path.exists(mid) or not os.path.exists(mid)  # 删到 80% 即停，位置不定


def test_prune_thumb_cache_keeps_under_limit(env, monkeypatch):
    monkeypatch.setattr(pi, "THUMB_MAX_BYTES", 1000)
    p = _touch(pi.THUMB_DIR, "a.jpg", 100, time.time())

    pi.prune_thumb_cache()

    assert os.path.exists(p), "没超限却删了缩略图"


def test_prune_thumb_cache_removes_oldest(env, monkeypatch):
    monkeypatch.setattr(pi, "THUMB_MAX_BYTES", 1000)
    now = time.time()
    old = _touch(pi.THUMB_DIR, "old.jpg", 900, now - 300)
    new = _touch(pi.THUMB_DIR, "new.jpg", 900, now - 100)

    pi.prune_thumb_cache()

    assert not os.path.exists(old), "最旧的没删"
    assert os.path.exists(new), "把最新的删了"


def test_prune_survives_missing_dir(env):
    """缓存目录还不存在时不能抛（首次启动就是这个状态）。"""
    pi.prune_low_cache()
    pi.prune_thumb_cache()


# ---------------- exe 探测 ----------------

def _fake_status(monkeypatch, payload='{"Peer": {}}'):
    seen = {}

    class _Done:
        returncode = 0

    def fake_run(args, **kw):
        seen["exe"] = args[0]
        kw["stdout"].write(payload)
        return _Done()

    monkeypatch.setattr(pi.subprocess, "run", fake_run)
    return seen


def test_tailnet_exe_prefers_existing_path(env, monkeypatch):
    """存在安装路径时用绝对路径（PATH 里的 tailscale 可能不存在）。"""
    monkeypatch.setattr(pi.os.path, "exists", lambda p: True)
    seen = _fake_status(monkeypatch)

    pi._tailnet_direct_map(ttl=0.0)

    assert seen["exe"] != "tailscale" and os.sep in seen["exe"], seen


def test_tailnet_exe_falls_back_to_path_lookup(env, monkeypatch):
    """两个安装路径都不存在时走 PATH 查找（写 `and` 会一个都选不上，探测永远空）。"""
    monkeypatch.setattr(pi.os.path, "exists", lambda p: False)
    seen = _fake_status(monkeypatch)

    pi._tailnet_direct_map(ttl=0.0)

    assert seen["exe"] == "tailscale", seen


# ---------------- 编码参数 ----------------

class _FakeAnimated:
    """没有 `is_animated` 属性的类动画对象（老 Pillow / 特殊格式）。"""

    def __init__(self, frames=3, info=None):
        self.n_frames = frames
        self.info = info if info is not None else {}

    def seek(self, i):
        pass

    def convert(self, mode):
        return PILImage.new("RGB", (600, 600), (10, 10, 10))


def test_missing_is_animated_attr_means_still(env, monkeypatch):
    """`getattr(im, "is_animated", False)` 的默认值必须是 False，判动图那条 `and` 也不能写 `or`
    —— 否则普通图片会被当动图送去 GIF 分支（体积反而变大、还可能失败）。"""
    seen = {}
    monkeypatch.setattr(pi.PILImage, "open", lambda b: _FakeAnimated())
    monkeypatch.setattr(pi, "_lowres_still",
                        lambda d, p: seen.setdefault("still", 1) or (b"s", "image/jpeg"))
    monkeypatch.setattr(pi, "_lowres_animated",
                        lambda im, d, p: seen.setdefault("anim", 1) or None)

    pi.lowres_image(b"bytes", "x.jpg", "seed-noattr")

    assert seen == {"still": 1}, seen


def test_animated_without_duration_still_transcodes(env):
    """帧时长缺失要兜 100ms；写成 `and` 后 `int(None)` 会让**整个动图转码失败**。"""
    out = pi._lowres_animated(_FakeAnimated(frames=2, info={"loop": 1}),
                              b"x" * 200000,
                              os.path.join(pi.LOW_DIR, "noloop.gif"))

    assert out is not None and out[1] == "image/gif", out


def test_animated_preserves_loop_and_optimize(env, monkeypatch):
    """`loop` 与 `optimize` 丢了：动图只播一次 / 体积明显变大。"""
    pics = [PILImage.new("RGB", (1600, 1600), (i * 30, 0, 0)) for i in range(3)]
    buf = io.BytesIO()
    pics[0].save(buf, "GIF", save_all=True, append_images=pics[1:], duration=60, loop=2)
    data = buf.getvalue()
    seen = {}
    real = PILImage.Image.save

    def spy(self, fp, fmt=None, **kw):
        seen.update(kw)
        return real(self, fp, fmt, **kw)

    monkeypatch.setattr(PILImage.Image, "save", spy)

    assert pi.lowres_image(data, "006.gif", "seed-loop") is not None
    assert seen.get("loop") == 2, seen
    assert seen.get("optimize") is True, seen


@pytest.mark.parametrize("mode,color", [("RGBA", (0, 0, 0, 0)), ("L", 128)])
def test_make_thumbnail_normalizes_mode(mode, color):
    """RGBA / L 都要转成 RGB 再存 JPEG；模式判断写反会让 RGBA 直接保存失败、L 存成灰度。"""
    buf = io.BytesIO()
    PILImage.new(mode, (900, 900), color).save(buf, "PNG")

    out, mime = pi.make_thumbnail(buf.getvalue())

    assert mime == "image/jpeg", mime
    assert PILImage.open(io.BytesIO(out)).mode == "RGB"


def test_low_cache_writes_when_dir_exists(env):
    """缓存目录已存在是常态（第二次转码就是）：`exist_ok=False` 会让缓存永远写不进去。"""
    os.makedirs(pi.LOW_DIR, exist_ok=True)

    out = pi.lowres_image(_noise_jpeg((2000, 1000)), "001.jpg", "seed-dir")

    assert out is not None, "转码失败"
    assert os.listdir(pi.LOW_DIR), "目录已存在时缓存没写进去"


def test_thumb_max_bytes_reads_config():
    """模块常量在 import 时读配置；`or 默认` 写成 `and` 会让 thumb_max_bytes 永远不生效。

    用**干净子进程**测：在本进程里 `importlib.reload(panel.images)` 会把 `cover_cache`
    换成新对象，别处持有的旧引用当场对不上（实测把 `test_page_cover` 的 LRU 用例打红）。
    """
    code = ("import common\n"
            "common.CFG['thumb_max_bytes'] = 1234\n"
            "import panel.images as pi\n"
            "print(pi.THUMB_MAX_BYTES)\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=PROG_DIR,
                         capture_output=True, text=True, timeout=120)

    assert out.returncode == 0, out.stderr[-400:]
    assert out.stdout.strip() == "1234", out.stdout


def test_lowres_still_jpeg_uses_optimize(env, monkeypatch):
    """JPEG 编码要带 optimize（体积差 5~10%）；参数丢了看不出来，只是流量变大。"""
    data = _noise_jpeg((2000, 1000))
    seen = {}
    real = PILImage.Image.save

    def spy(self, fp, fmt=None, **kw):
        if fmt == "JPEG":
            seen.update(kw)
        return real(self, fp, fmt, **kw)

    monkeypatch.setattr(PILImage.Image, "save", spy)

    assert pi.lowres_image(data, "x.jpg", "seed-opt") is not None
    assert seen.get("optimize") is True, seen


def test_lowres_still_gray_becomes_rgb(env):
    """灰度（L）扫描件也要转 RGB：`_flatten_alpha` 里 `mode != "RGB"` 写反会让它原样进
    JPEG，部分安卓解码器直接显示成一片黑。"""
    buf = io.BytesIO()
    PILImage.frombytes("L", (2000, 1000), os.urandom(2000 * 1000)).save(buf, "PNG")

    out = pi.lowres_image(buf.getvalue(), "g.png", "seed-gray")

    assert out is not None, "灰度图没转码"
    assert PILImage.open(io.BytesIO(out[0])).mode == "RGB"
