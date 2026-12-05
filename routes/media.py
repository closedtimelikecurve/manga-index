# -*- coding: utf-8 -*-
"""routes/media.py —— media 域路由（Stage6 从 app.py 抽出）。

规矩：
  * Stage B：`h().xxx` 已换成**函数内 `import app`**（模块级 import 会与 app.py
    成环；直接依赖 services.* 会让 `monkeypatch.setattr(app, ...)` 静默失效）。
  * 端点函数保持模块级；ROUTES 与 register() 放在文件末尾。
"""
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile

from flask import g, jsonify, request, send_file, send_from_directory

import common
import djc_parse as _dp
import meta_store as meta

from common import APP_DIR, ensure_dir, display_name
from panel.http import mutating


def api_pages():
    """作品全部页面信息（阅读器用）：返回总页数等元信息。"""
    import app
    gname = request.args.get("group", "")
    wname = request.args.get("work", "")
    w = app.find_work(gname, wname)
    if not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    total = len(w.get("page_files") or [])
    if not total:
        return jsonify({"ok": False, "message": "该作品没有可浏览的页面"}), 404
    kinds = [app.media_kind(app.page_media_name(pg)) for pg in (w.get("page_files") or [])]
    return jsonify({
        "ok": True,
        "group": gname, "work": wname,
        "name": display_name(w["name"]), "personal": w["personal"],
        "total": total,
        "kinds": kinds,        # 每页媒体类型："image" | "gif" | "video"(webm)
        "ver": app._work_ver(w),   # 页面 URL 的缓存键（删首页图片后页序变化也能让 APP 丢缓存）
        "low": app.client_wants_low(),   # 本客户端当前是否按"远程低带宽"发图（APP 可据此提示）
        "tags": [{"type": t, "name": n} for t, n in w["tags"]],
        # 音声作品（含 mp3 等音频轨）标记（仅存在时输出，纯新增字段，旧端忽略）
        **({"audio": True} if app._work_audio_entries(w) else {}),
        # 多版本作品（3.2.4：如 RJ 包的 日文原版/汉化版 两个子目录）——仅存在时输出
        **({"versions": app._page_versions(w)} if app._page_versions(w) else {}),
    })


def api_audio_manifest():
    """音声清单：轨道（natural 序）+ 每轨同名 lrc 解析结果（毫秒时间轴）。无音声 → tracks 空。"""
    import app
    w = app.find_work(request.args.get("group", ""), request.args.get("work", ""))
    if not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    tracks = []
    for _loc, name, size in app._work_audio_entries(w):
        tracks.append({"name": name, "size": size, "lrc": app._audio_lrc_for(w, name)})
    return jsonify({"ok": True, "total": len(tracks), "tracks": tracks})


def api_audio():
    """音频轨流式播放（conditional=True 支持 Range 拖进度条）。
    压缩包作品先把整轨解压到临时缓存（同 webm 页机制，LRU 管理），文件夹作品直接发原文件。"""
    import app
    w = app.find_work(request.args.get("group", ""), request.args.get("work", ""))
    try:
        n = int(request.args.get("n", "0"))
    except ValueError:
        n = -1
    if not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    entries = app._work_audio_entries(w)
    if not entries or n < 0 or n >= len(entries):
        return jsonify({"ok": False, "message": "音频轨不存在"}), 404
    loc, name, _size = entries[n]
    ext = os.path.splitext(name)[1].lower()
    mime = app._AUDIO_MIME.get(ext, "application/octet-stream")
    # 3.7.124：只剩压缩包作品，音频一律从包内读；原先"散图目录直发磁盘"的分支已删除。
    data = app._archive_read(os.path.abspath(w["path"]), loc)
    if not data:
        return jsonify({"ok": False, "message": "音频读取失败"}), 500
    p = app._video_tmp_file(os.path.abspath(w["path"]) + "|audio|" + name, data, ext=ext)
    if not p:
        return jsonify({"ok": False, "message": "音频缓存失败"}), 500
    return send_file(p, mimetype=mime, conditional=True)


# 3.7.130 内测模式改为两端本机功能（APP Coil 拦截器 / 网页 coverUrl 直回占位图），
# 服务端不再参与封面替换；这里只留 --safe-images 测试模式用的占位图路径。
PLACEHOLDER_IMG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "static", "img", "placeholder.png")


def _safe_image_response(mime_hint="image/png"):
    """测试模式（--safe-images）：一律回占位图（固定 ETag，可 304）。"""
    return send_file(PLACEHOLDER_IMG, mimetype="image/png",
                     etag="safe-placeholder", conditional=True)


def api_page():
    """作品第 n 页内容（0 起）：图片或 webm 视频。
    文件夹作品与视频临时缓存走 send_file(conditional=True)，支持 Range（视频可拖进度条）。

    结构：低带宽转码分支抽到 `_lowres_page_response`。
    """
    import app
    if getattr(app, "SAFE_IMAGES", False):
        return _safe_image_response()
    w = app.find_work(request.args.get("group", ""), request.args.get("work", ""))
    try:
        n = int(request.args.get("n", "0"))
    except ValueError:
        n = -1
    if not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    kind, payload, mime = app.page_source(w, n)
    if not payload:
        return jsonify({"ok": False, "message": "页面不存在"}), 404
    # 远程低带宽：图片按需转码成小图（webm 视频保持原样，否则拖不动进度条）
    if mime != "video/webm" and app.client_wants_low():
        resp = _lowres_page_response(w, n, kind, payload, mime)
        if resp is not None:
            return resp
    if kind == "file":
        resp = send_file(payload, mimetype=mime, conditional=True)
    else:
        # 3.3.0 压缩包抽出的页图（BytesIO）同样补 ETag/304 —— 键 = 作品版本 + 页号，
        # 删页/换图后 _work_ver 变化自动失效；磁盘文件路径本就走 conditional=True
        resp = send_file(io.BytesIO(payload), mimetype=mime,
                         etag="pg-%s-%d" % (app._work_ver(w), n), conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    resp.headers["X-Img-Mode"] = "orig"
    return resp


def _lowres_page_response(w, n, kind, payload, mime):
    """低带宽版页面；转码不可用时返回 None（调用方回退原图）。"""
    import app
    pg = (w.get("page_files") or [])[n]
    src = pg.get("p") or pg.get("z") or pg.get("r") or ""
    src_name = app.page_media_name(pg)
    data = payload if kind == "bytes" else _read_bytes(payload)
    if not data:
        return None
    low = app.lowres_image(data, src_name, _lowres_seed(src, src_name))
    if not low:
        return None
    # 3.3.0 字节响应补 ETag/304：此前低带宽转码图无协商缓存，
    # max-age 过期后即使内容没变也要经 Tailscale 全量重传
    resp = send_file(io.BytesIO(low[0]), mimetype=low[1],
                     etag="low-%s-%d" % (app._work_ver(w), n), conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    resp.headers["X-Img-Mode"] = "low"
    return resp


def _read_bytes(path):
    """读磁盘上的页图；读不了返回 None（调用方回退原图，不 500）。"""
    try:
        with open(str(path), "rb") as f:
            return f.read()
    except OSError:
        return None


def _lowres_seed(src, src_name):
    """转码缓存键的种子：源路径 + mtime_ns + 页名（取不到 mtime 时退化为两段）。"""
    base = os.path.abspath(str(src))
    try:
        return "%s|%s|%s" % (base, os.stat(base).st_mtime_ns, src_name)
    except OSError:
        return "%s|%s" % (base, src_name)


def api_cover():
    import app
    if getattr(app, "SAFE_IMAGES", False):
        return _safe_image_response()
    w = app.find_work(request.args.get("group", ""), request.args.get("work", ""))
    if not w or not w.get("cover"):
        return jsonify({"ok": False, "message": "封面不存在"}), 404
    kind, payload, mime = app.cover_payload(w)
    if not payload:
        return jsonify({"ok": False, "message": "封面读取失败"}), 404
    if kind == "file":
        resp = send_file(payload, mimetype=mime, conditional=True)
    else:
        # 3.3.0 封面字节响应补 ETag/304（键跟 _work_ver 走，与 coverVer 缓存键同源）
        resp = send_file(io.BytesIO(payload), mimetype=mime,
                         etag="cv-%s" % app._work_ver(w), conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


def api_open():
    import app
    body = request.get_json(silent=True) or {}
    gname = str(body.get("group", ""))
    wname = str(body.get("work", ""))
    target = body.get("target", "image")
    w = app.find_work(gname, wname)
    if not w:
        return jsonify({"ok": False, "message": "未找到该作品，请先重新扫描"}), 404
    # 防御纵深：只允许打开文库根目录内的路径（路径虽来自本地扫描，仍显式校验）
    root_real = os.path.realpath(app.CFG.get("root", ""))
    target_real = os.path.realpath(str(w.get("path", "")))
    if not target_real.lower().startswith(root_real.lower() + os.sep):
        return jsonify({"ok": False, "message": "目标路径不在文库根目录内，已拒绝"}), 400
    if target == "folder":
        ok, msg = app.open_work_folder(w)
    else:
        ok, msg = app.open_work_image(w)
    return jsonify({"ok": ok, "message": msg})

def api_reader_close():
    """用户退出阅读：立刻撒手这部作品的压缩包句柄，并推一把"等占用释放"的换源任务。

    为什么要有这个端点：阅读页句柄是 LRU 缓存的（`panel/archive._archive_handles`，
    容量 8），不主动关就要等别的作品把它挤出去——而换源替换恰恰要重命名这个 zip，
    Windows 上句柄没放干净就 WinError 32。退出阅读是本进程最确定能撒手的时刻，
    不在这里撒手就只能靠"延后替换"慢慢等（见 `services/refswap.py`）。
    """
    from panel import archive
    body = request.get_json(silent=True) or {}
    path = _reader_path(body)
    if path:
        archive._archive_forget(path)          # 同步关句柄（微秒级），先让文件可改名
        # 等在读线程排空 + 把积压的替换落地，可能要几秒 → 丢后台，别让"退出阅读"卡住
        threading.Thread(target=_release_then_swap, args=(path,), daemon=True).start()
    return jsonify({"ok": True, "path": os.path.basename(path)})


def _release_then_swap(path):
    """退出阅读后的收尾：确认没有在读线程握着这个包，再把等占用释放的替换推一把。"""
    from panel import archive
    archive._archive_quiesce([path], timeout=2.0)
    try:
        from services import extlib_refetch as ref
        ref.resume_pending()
    except Exception:                 # noqa: BLE001
        import app
        app.log.exception("退出阅读后推一把延后替换失败（不影响阅读）")


def _reader_path(body):
    """这次阅读的作品在主库还是外部库：两套路径解析各自一套守卫，不在这里重写。"""
    group = str(body.get("group") or "")
    work = str(body.get("work") or "")
    if not work:
        return ""
    if body.get("ext"):
        from routes.extlib import _resolve
        path, _g, _w = _resolve(group, work)
        return path or ""
    import app
    w = app.find_work(group, work)
    return str((w or {}).get("path") or "")


ROUTES = [
    ('get', '/api/pages', api_pages, False),
    ('get', '/api/audio/manifest', api_audio_manifest, False),
    ('get', '/audio', api_audio, False),
    ('get', '/page', api_page, False),
    ('get', '/cover', api_cover, False),
    ('post', '/api/open', api_open, False),
    ('post', '/api/reader/close', api_reader_close, False),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
