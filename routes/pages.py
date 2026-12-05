# -*- coding: utf-8 -*-
"""routes/pages.py —— 页面级操作：平铺选页的缩略图与批量删页（3.9.31）。

用户 2026-11-16 的需求：原来的「删除首页图片」只能删封面这一页，要改成
"点删除 → 进平铺图片集 → 勾任意几页一起删"。

两个端点：
  * `GET  /api/page-thumb`  平铺网格用的缩略图（长边 320，服务端缩放 + ETag/304）；
  * `POST /api/delete-pages` 批量物理删页（一次重写，不备份——用户明确要求）。

为什么不复用 `/page`：那是原图（一页几 MB × 几十页，平铺网格会同时发几十个原图请求，
本地也要几百 MB 解码）。缩略图走独立端点，浏览器按 ETag 缓存，第二次打开不再转码。
"""
import io
import os

from flask import jsonify, request, send_file

THUMB_SIDE = 320          # 平铺网格单格约 120px 宽，320 足够 2x 屏且体积小


def api_page_thumb():
    """作品第 n 页的缩略图（网格用）。视频页没有可缩略的帧 → 404，前端画占位块。"""
    import app
    if getattr(app, "SAFE_IMAGES", False):
        from routes.media import _safe_image_response
        return _safe_image_response()
    w = app.find_work(request.args.get("group", ""), request.args.get("work", ""))
    try:
        n = int(request.args.get("n", "0"))
    except ValueError:
        n = -1
    if not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    kind, payload, mime = app.page_source(w, n)
    if not payload or mime == "video/webm":
        return jsonify({"ok": False, "message": "该页没有缩略图"}), 404
    data = payload if kind == "bytes" else _read_file(payload)
    thumb, tmime = app.make_thumbnail(data, THUMB_SIDE) if data else (None, None)
    if not thumb:
        return jsonify({"ok": False, "message": "缩略图生成失败"}), 404
    resp = send_file(io.BytesIO(thumb), mimetype=tmime or mime,
                     etag="tk-%s-%d" % (app._work_ver(w), n), conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


def _read_file(path):
    """读磁盘页图；读不了返回 None（调用方按 404 处理，不 500）。"""
    try:
        with open(str(path), "rb") as f:
            return f.read()
    except OSError:
        return None


def api_delete_pages():
    """按页号批量物理删除（不可恢复）。body: {"group","work","pages":[0,3,7]}。

    只支持压缩包作品（3.7.124 起文件夹作品已下线）。**不允许删空整部**：
    删到 0 页时作品会变成一个读不出内容的坏包，比"删掉整部作品"更难收拾。
    """
    import app
    from services import page_edit
    body = request.get_json(silent=True) or {}
    w = app.find_work(str(body.get("group", "")), str(body.get("work", "")))
    if not w:
        return jsonify({"ok": False, "message": "未找到该作品，请先重新扫描"}), 404
    path = w["path"]
    if not app._path_in_root(path):
        return jsonify({"ok": False, "message": "目标路径不在文库根目录内，已拒绝"}), 400
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".zip", ".cbz"):
        return jsonify({"ok": False, "message": "仅支持 .zip/.cbz 压缩包作品"}), 400
    files = w.get("page_files") or []
    if not files:
        return jsonify({"ok": False, "message": "该作品没有可浏览的页面"}), 400
    idx = _picked_indexes(body.get("pages"), len(files))
    if not idx:
        return jsonify({"ok": False, "message": "没有选中要删除的页面"}), 400
    if len(idx) >= len(files):
        return jsonify({"ok": False, "message": "不能删掉全部页面（作品会变成空包），已拒绝"}), 400
    entries = [files[i]["n"] for i in idx]
    err, status = page_edit.rewrite_without(path, entries)
    if err:
        return jsonify({"ok": False, "message": err}), status
    app._invalidate_after_delete(path)
    left = len(files) - len(idx)
    return jsonify({"ok": True, "removed": len(idx), "left": left,
                    "message": "已删除 %d 页，剩余 %d 页" % (len(idx), left)})


def _picked_indexes(raw, total):
    """校验并去重页号：只保留落在 [0,total) 的整数；乱传的值一律忽略（不 500）。"""
    out = set()
    for x in (raw or []):
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= i < total:
            out.add(i)
    return sorted(out)


ROUTES = [
    ("get", "/api/page-thumb", api_page_thumb, False),
    # 会改文件（且不可恢复）→ 登记 mutating（持有 SCAN_LOCK，并进 _lib_touch 对账）
    ("post", "/api/delete-pages", api_delete_pages, True),
]


def register(app):
    from panel.http import mutating
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
