# -*- coding: utf-8 -*-
"""services/zipquality.py —— 换源"新包值不值得换"的体检：页数、像素尺寸、体积。

从 `services/extlib_refetch.py` 拆出（3.9.31：主库也接入换源后，那个文件有效代码
顶到 404 行，超 400 行预算）。这里全是**纯函数**：只读压缩包、不碰 `_JOB`、
不发请求，所以谁都能调、测试也好打桩。

判据的来龙去脉（踩过的坑都写在这，别改回去）：
  * 3.9.3 起**不校验页数**——用户要求取消页数限制，少几页也允许换，只在说明里写出
    "原包 N 页 → 新包 M 页"，让人自己看得见。
  * 体积不能单独当画质证据：同一部作品在不同站点常是同一批原图重新压缩，体积差 20%
    而观感一样；带水印的旧包多是汉化组二次压制，干净原版反而更小。所以体积只在
    **像素尺寸相同时**当辅助判据，且只在"腰斩"（< 50%）时才拦。
"""
import io
import os
import zipfile

from common import crawl_log as log

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")

KEEP_RATIO = 0.85         # 无分辨率信息时：新包体积 / 原包体积 的下限
# 分辨率相同（或更高）时的体积下限。**不能拿 0.85 卡**：带水印的旧包多是汉化组二次
# 压制，干净原版压得更小是常态。0.5 只用来兜"腰斩"这种缺页/重压的异常包。
KEEP_RATIO_MIN = 0.50


def zip_stat(zpath):
    """(页数, 字节)。读不出来返回 (0, 0)——调用方据此拒绝替换。"""
    from panel.paths import list_zip_images
    try:
        return len(list_zip_images(zpath)), os.path.getsize(zpath)
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：读取包信息失败 %s：%s" % (os.path.basename(zpath), str(e)[:60]))
        return 0, 0


def dims(zpath):
    """首/中/尾三页的 (宽, 高) 中位值。

    判断"更高质量"看的是**像素尺寸**，不是文件大小：同一部作品在不同站点
    常是同一批原图重新压缩，体积能差 20% 而观感完全一样；反过来 JM 那类
    重采样包体积不小、分辨率却只有 960 宽。体积只在像素相同时当辅助判据。
    """
    try:
        from PIL import Image
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if os.path.splitext(n)[1].lower() in IMG_EXT]
            if not names:
                return 0, 0
            picks = [names[0], names[len(names) // 2], names[-1]]
            wh = []
            for n in dict.fromkeys(picks):
                with Image.open(io.BytesIO(z.read(n))) as im:
                    wh.append(im.size)
        wh.sort()
        return wh[len(wh) // 2]
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：读取像素尺寸失败 %s：%s" % (os.path.basename(zpath), str(e)[:60]))
        return 0, 0


def verify(old_pages, old_size, old_wh, zpath):
    """新包是否值得替换原包。返回 (ok, 说明, 硬伤)。

    硬伤（包装载不出来）一律拒；分辨率/体积不如原包判 `ok=False, 硬伤=False`，
    调用方回 `needForce` 让用户拍板——人已经看过卡片，有权决定换不换。
    """
    pages, size = zip_stat(zpath)
    if not pages:
        return False, "下载包读不出页（可能已损坏）", True
    wh = dims(zpath)
    tag = "%d×%d / %d 页 / %.1f MB" % (wh[0], wh[1], pages, size / 1048576.0)
    if old_pages and pages < old_pages:
        tag += "（原包 %d 页）" % old_pages          # 只提示，不拦
    if old_wh[0] and wh[0]:
        old_px, new_px = old_wh[0] * old_wh[1], wh[0] * wh[1]
        if new_px < old_px * 0.98:
            return False, "新源分辨率更低（%d×%d vs 原包 %d×%d），不替换" % (
                wh[0], wh[1], old_wh[0], old_wh[1]), False
        if new_px <= old_px * 1.02 and old_size and size < old_size * KEEP_RATIO_MIN:
            return False, "新源体积只有原包 %.0f%%（%.1f MB vs %.1f MB），疑似缺页或重压" % (
                size * 100.0 / old_size, size / 1048576.0, old_size / 1048576.0), False
    elif old_size and size < old_size * KEEP_RATIO:
        return False, "新包体积 %.1f MB，明显小于原包 %.1f MB（画质更差，不替换）" % (
            size / 1048576.0, old_size / 1048576.0), False
    return True, "新包 %s" % tag, False
