# -*- coding: utf-8 -*-
"""routes/extlib.py —— 外部库域路由。

外部库 = 另一个磁盘目录（默认 D:/index_outer），结构与主库一致（社团/作品.zip）。
它可能上千部，不适合直接塞进收件箱（收件箱会为每个文件算哈希、做提案），
所以单独开一个入口：**带封面、可直接阅读**，用户自己挑要导入的。

端点：
    GET  /api/extlib/list                 社团清单（封面作品 / 作品数 / 待导入数）
    GET  /api/extlib/group?name=          单个社团的作品（含页数、是否已在主库）
    GET  /api/extlib/cover?group&work     封面（缩略图缓存与主库共用 panel/images）
    GET  /api/extlib/pages?group&work     页数 + 每页媒体类型（阅读器）
    GET  /api/extlib/page?group&work&n    第 n 页字节
    POST /api/extlib/import               导入主库（**移动**：源文件移走；work 为空 = 整个社团）
    POST /api/extlib/delete               删除外部库作品（work 为空 = 整个社团；不可还原）

阅读不落元数据库：外部库的作品没有 works 行，阅读进度也不记（key 会与主库同名作品
撞车），所以 pages/page 自己读 zip，不经过 find_work。

导入是**移动**而不是复制：移走后源目录空了就删掉空壳社团；主库已有同名同体积的副本时
把这份重复删掉（否则用户会看到"导入成功、外部库却还在"）。
"""
import gzip
import io
import logging
import os
import sqlite3
import threading
import time

from flask import jsonify, request, send_file

import meta_store as meta
from panel.http import json_body, mutating
from services import db_sync

log = logging.getLogger(__name__)

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
GZIP_MIN = 2048        # 小于这个体积不压（gzip 头部开销反而更大）；测试会把它调小
DEFAULT_ROOT = r"D:/index_outer"

# 页名缓存：(绝对路径, mtime_ns) → [页名]。外部库一屏几十张封面、阅读器逐页都会问同一个包，
# 每次重读中央目录在机械盘上是几百毫秒级。上限 256 个包（每份只有名字，几十 KB），
# 满了淘汰**最旧的一条**——整表清空会让"连着看几个社团"时每部都要重新开包列目录。
_PAGE_NAMES = {}
_PAGE_NAMES_MAX = 256
_PAGE_NAMES_LOCK = threading.Lock()

# 封面解码并发上限：手机上滑封面墙会一口气发几十个请求，每次都要开包 + 解码首图（50~100ms）。
# 面板只有 8 个工作线程，不设闸就会把翻页请求堵在后面（实测 35 张封面并发时单页 7ms → 24ms）。
# 命中磁盘缓存的请求几乎不耗 CPU，闸门只挡住"真要解码"的那批。
_COVER_SLOTS = threading.Semaphore(3)


def _extlib_root():
    """外部库根目录：config.json 的 extlib_root 优先，缺省 D:/index_outer。

    读 `app.CFG`（唯一事实源，与其余路由同口径）而不是重读 config.json——
    重读会绕过测试打桩，也让"设置里改过、内存已生效"的路径读不到。"""
    import app
    p = str((app.CFG or {}).get("extlib_root") or "").strip()
    return p or DEFAULT_ROOT


def _lib_root():
    """主库根目录：直接读 config（`CFG.root` 就是设置里那一项，唯一事实源）。

    这里**不要**用 `app.get_library()`：它会触发 SWR 重扫，而"已在主库"标记每屏都要查；
    更糟的是扫描会顺带 `_index_save()`，把 `_state/library_index.json`（「最近入库」的
    记账表）写成这一轮的内容——外部库只是浏览，不该动主库的扫描状态。
    """
    import app
    from common import DEFAULT_LIB_ROOT
    return str((app.CFG or {}).get("root") or DEFAULT_LIB_ROOT)


def _safe_seg(name):
    """路径段守卫：只认单层名字（拒绝 ..、斜杠、盘符/ADS 的冒号）。

    外部库的名来自浏览器/APP 的查询参数，不守卫就等于把整个磁盘交出去
    （`group=../..` 一路读到 C 盘）。"""
    n = (name or "").strip()
    if not n or n in (".", "..") or any(c in n for c in ("/", "\\", ":", "\x00")):
        return ""
    return n


def _resolve(group="", work=""):
    """(zip 绝对路径 或 社团目录, 社团名, 作品名)；越界/不存在一律 (None, "", "")。"""
    root = os.path.realpath(_extlib_root())
    g = _safe_seg(group)
    if not g:
        return None, "", ""
    gdir = os.path.realpath(os.path.join(root, g))
    if not gdir.lower().startswith(root.lower() + os.sep) or not os.path.isdir(gdir):
        return None, "", ""
    if not work:
        return gdir, g, ""
    w = _safe_seg(work)
    if not w:
        return None, "", ""
    p = os.path.join(gdir, w + ".zip")
    return (p, g, w) if os.path.isfile(p) else (None, "", "")


def _ver(path):
    """内容版本键（封面/页面的缓存键）：mtime_ns + 字节数。"""
    try:
        st = os.stat(path)
        return "%d-%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return "0-0"


def _page_names(zpath):
    """压缩包内页名（自然序、已滤 0 字节条目）。失败返回 []。"""
    try:
        mtime = os.stat(zpath).st_mtime_ns
    except OSError:
        return []
    key = (os.path.abspath(zpath), mtime)
    with _PAGE_NAMES_LOCK:
        hit = _PAGE_NAMES.get(key)
    if hit is not None:
        return hit
    import app
    names = app.list_zip_images(zpath) or []
    with _PAGE_NAMES_LOCK:
        if len(_PAGE_NAMES) >= _PAGE_NAMES_MAX:
            _PAGE_NAMES.pop(next(iter(_PAGE_NAMES)), None)   # 淘汰最旧一条（dict 保持插入序）
        _PAGE_NAMES[key] = names
    return names


def _existing_names(group):
    """主库某社团下已有的作品名（去 .zip），用于标记「已在主库」。"""
    d = os.path.join(_lib_root(), group)
    if not os.path.isdir(d):
        return set()
    return {f[:-4] for f in os.listdir(d) if f.lower().endswith(".zip")}


def _scan_group(gdir, name):
    """扫一个社团目录 → {name, works, cover, size, mtime, pending}；没有 zip 返回 None。

    cover = 最近改动那部：外部库是整理中的镜像，最新的通常正是用户要的那部。"""
    from services import watermark          # 局部导入：cv2 只在真用到时加载
    have = _existing_names(name)
    works, total, newest = [], 0, 0
    for f in sorted(os.listdir(gdir)):
        if not f.lower().endswith(".zip"):
            continue
        p = os.path.join(gdir, f)
        try:
            st = os.stat(p)
        except OSError:
            continue
        wn = f[:-4]
        works.append({"name": wn, "size": st.st_size,
                      "mtime": int(st.st_mtime), "exists": wn in have,
                      # 页脚水印标记（OCR 结果表，services/watermark.py）
                      "wm": watermark.has(p)})
        total += st.st_size
        newest = max(newest, int(st.st_mtime))
    if not works:
        return None
    return {"name": name, "works": works, "size": total, "mtime": newest,
            "cover": max(works, key=lambda w: w["mtime"])["name"],
            "pending": sum(1 for w in works if not w["exists"])}


def _unidentified(root):
    """根目录下 `_未识别` 里的散包：认不出社团的，单独挂一项方便手工处理。"""
    unk = os.path.join(root, "_未识别")
    if not os.path.isdir(unk):
        return []
    out = []
    for f in sorted(os.listdir(unk)):
        if not f.lower().endswith(".zip"):
            continue
        p = os.path.join(unk, f)
        try:
            st = os.stat(p)
        except OSError:
            continue
        out.append({"name": f[:-4], "size": st.st_size, "mtime": int(st.st_mtime)})
    return out


def _gzip_json(resp):
    """JSON 响应按需 gzip：清单在 279 社团 / 855 部时约 **320 KB**，压缩后约 40 KB。

    手机上（尤其经 Tailscale 中继）这段传输是进入外部库最实的等待；OkHttp / 浏览器
    默认都带 `Accept-Encoding: gzip` 并自动解压，所以客户端不用改。
    小响应（< 2 KB）不压：gzip 的头部开销反而更大。
    """
    accept = (request.headers.get("Accept-Encoding") or "").lower()
    if "gzip" not in accept or resp.headers.get("Content-Encoding"):
        return resp
    raw = resp.get_data()
    if len(raw) < GZIP_MIN:
        return resp
    body = gzip.compress(raw, 6)
    resp.set_data(body)
    resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Content-Length"] = str(len(body))
    resp.vary.add("Accept-Encoding")
    return resp


def api_extlib_list():
    """扫描外部库根目录，返回社团（含封面作品）与未识别散包。"""
    root = _extlib_root()
    if not os.path.isdir(root):
        return jsonify({"ok": False, "message": "外部库目录不存在：%s" % root}), 404
    groups = []
    for g in sorted(os.listdir(root)):
        gdir = os.path.join(root, g)
        if not os.path.isdir(gdir) or g.startswith("_"):
            continue
        info = _scan_group(gdir, g)
        if info:
            groups.append(info)
    extra = _unidentified(root)
    total = sum(len(g["works"]) for g in groups) + len(extra)
    return _gzip_json(jsonify({"ok": True, "root": root, "groups": groups,
                               "unidentified": extra, "total": total}))


def api_extlib_group():
    """单个社团的作品（带页数）：社团页一进来只开这一组的包，不拖累整库。"""
    gdir, gname, _ = _resolve(request.args.get("name", ""))
    if not gdir or not os.path.isdir(gdir):
        return jsonify({"ok": False, "message": "社团不存在"}), 404
    info = _scan_group(gdir, gname) or {"name": gname, "works": []}
    for w in info["works"]:
        pages = len(_page_names(os.path.join(gdir, w["name"] + ".zip")))
        w["pages"] = pages
        w["hasCover"] = pages > 0
    return jsonify({"ok": True, "group": info})


def _send(kind, payload, mime, etag):
    """cover_payload 的两种形态（内存字节 / 磁盘文件）统一成响应。"""
    if kind == "file":
        resp = send_file(payload, mimetype=mime, conditional=True)
    else:
        resp = send_file(io.BytesIO(payload), mimetype=mime, etag=etag, conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


def api_extlib_cover():
    """封面：取包内第一页，走与主库同一套缩略图缓存（磁盘 LRU 复用，不重解码）。"""
    path, _g, w = _resolve(request.args.get("group", ""), request.args.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "封面不存在"}), 404
    import app
    if getattr(app, "SAFE_IMAGES", False):
        # 测试模式（--safe-images）必须与 /cover 同口径：否则实测时外部库封面仍是真图，
        # 截图会带进真实内容（纪律 §4.8b 的来源就是这类事故）。
        from routes import media
        return media._safe_image_response()
    names = _page_names(path)
    if not names:
        return jsonify({"ok": False, "message": "压缩包内没有图片"}), 404
    with _COVER_SLOTS:          # 见 _COVER_SLOTS 注释：限制解码并发，别把翻页堵死
        kind, payload, mime = app.cover_payload({"path": path,
                                                 "cover": ("zip", path, names[0])})
    if not payload:
        return jsonify({"ok": False, "message": "封面读取失败"}), 404
    return _send(kind, payload, mime, "ex-%s" % _ver(path))


def api_extlib_pages():
    """阅读器元信息：总页数 + 每页媒体类型（video/gif/image）。"""
    path, g, w = _resolve(request.args.get("group", ""), request.args.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    names = _page_names(path)
    if not names:
        return jsonify({"ok": False, "message": "该作品没有可浏览的页面"}), 404
    import app
    return jsonify({"ok": True, "group": g, "work": w, "name": w,
                    "total": len(names), "kinds": [app.media_kind(n) for n in names],
                    "ver": _ver(path)})


def _page_key(path, name, mime):
    """内存页缓存键（与主库 `panel/archive.py` 同口径：包路径 + mtime_ns + 页名）。

    webm 不进缓存（体积大、且必须走临时文件才有 Range），取不到 mtime 也不缓存——
    宁可多读一次，也不用可能过期的键。"""
    if mime == "video/webm":
        return None
    try:
        return (os.path.abspath(path), os.stat(path).st_mtime_ns, name)
    except OSError:
        return None


def _page_response(path, names, n):
    """第 n 页 → (kind, payload, mime)；失败 (None, None, None)。

    与主库 `/page` 同一条流水线（这是"手机上看外部库不如主库顺"的根因）：
      * 静图先查**内存页缓存**，命中直接发字节 —— 翻回上一页、滚动模式来回看不再解压；
      * webm 落临时文件后 send_file(conditional=True)，支持 Range、可拖进度条，
        否则播放器要等整个文件下完才有画面。
    """
    import app
    name = names[n]
    mime = app.mime_for(name)
    abspath = os.path.abspath(path)
    key = _page_key(path, name, mime)
    if key is not None:
        hit = app._page_cache_get(key)
        if hit is not None:
            return "bytes", hit[0], hit[1]
    data = app._archive_read(abspath, name)
    if not data:
        return None, None, None
    if mime == "video/webm":
        tmp = app._video_tmp_file(abspath + "|" + name, data)
        return ("file", tmp, mime) if tmp else ("bytes", data, mime)
    if key is not None:
        app._page_cache_put(key, (data, mime))
    return "bytes", data, mime


def api_extlib_page():
    """第 n 页内容：与主库 `/page` 同口径（页缓存 + 视频走 Range + 中继低带宽转小图）。"""
    import app
    if getattr(app, "SAFE_IMAGES", False):
        from routes import media
        return media._safe_image_response()      # 测试模式：页内容同样只给占位图
    path, _g, w = _resolve(request.args.get("group", ""), request.args.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    try:
        n = int(request.args.get("n", "0"))
    except ValueError:
        return jsonify({"ok": False, "message": "页码非法"}), 400
    names = _page_names(path)
    if n < 0 or n >= len(names):
        return jsonify({"ok": False, "message": "页面不存在"}), 404
    kind, payload, mime = _page_response(path, names, n)
    if not payload:
        return jsonify({"ok": False, "message": "页面读取失败"}), 404
    mode = "orig"
    if kind == "bytes" and mime != "video/webm" and app.client_wants_low():
        low = app.lowres_image(payload, names[n], "%s|%s|%d" % (path, _ver(path), n))
        if low:
            payload, mime, mode = low[0], low[1], "low"
    if kind == "file":
        resp = send_file(payload, mimetype=mime, conditional=True)   # 视频：Range 可拖
    else:
        resp = send_file(io.BytesIO(payload), mimetype=mime,
                         etag="ex-%s-%d" % (_ver(path), n), conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    resp.headers["X-Img-Mode"] = mode        # 与主库同名头：排查"手机上到底发的哪种图"
    return resp


def api_extlib_delete():
    """删除外部库里的作品；`work` 为空 = 整个社团目录（与主库删除同口径：**不可还原**）。

    路径由 `_resolve` 做 realpath 守卫（只认 extlib_root 内的单层名字），删除本身
    走 `app._delete`——它带审计（`_logs/delete_audit.log`）、关缓存句柄、占用重试。
    """
    import app
    from routes.extlib_import import _prune_dir       # 局部导入：extlib_import 反过来依赖本模块
    body = request.get_json(silent=True) or {}
    path, g, w = _resolve(body.get("group", ""), body.get("work", ""))
    if not path:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    if not app._delete(path):
        return jsonify({"ok": False, "message": "删除失败（文件可能被占用）"}), 500
    _forget_pages(path)
    if w:
        _prune_dir(os.path.dirname(path))
        msg = "已删除：%s" % w
    else:
        msg = "已删除：%s（整个社团）" % g
    return jsonify({"ok": True, "message": msg})


def api_extlib_refetch():
    """换源重下并替换原包（后台任务，前端轮询 status）。

    只看裸标题相似度，不看社团名——外部库的目录名本身就是社团，候选标题里通常
    不含它；把社团当硬条件会让大半候选被误杀。
    """
    from services import extlib_refetch as ref
    body = request.get_json(silent=True) or {}
    path, g, w = _resolve(body.get("group", ""), body.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    r = ref.start(path, g, w, body.get("sites"))
    return jsonify(r), (200 if r.get("ok") else 409)


def api_extlib_refetch_status():
    from services import extlib_refetch as ref
    return jsonify({"ok": True, "job": ref.status()})


def _forget_pages(path):
    """删掉的作品不能留在页名缓存里：缓存键是 (绝对路径, mtime_ns)，同名文件再出现时
    会命中旧条目（mtime 相同则永远读不到新包的页）。"""
    p = os.path.abspath(path).lower()
    with _PAGE_NAMES_LOCK:
        for k in [k for k in _PAGE_NAMES if k[0].lower() == p]:
            _PAGE_NAMES.pop(k, None)


ROUTES = [
    ("get", "/api/extlib/list", api_extlib_list, False),
    ("get", "/api/extlib/group", api_extlib_group, False),
    ("get", "/api/extlib/cover", api_extlib_cover, False),
    ("get", "/api/extlib/pages", api_extlib_pages, False),
    ("get", "/api/extlib/page", api_extlib_page, False),
    # 导入在 routes/extlib_import.py（3.9.34 拆出：本文件已贴 F001/F005 预算）
    # 删除只动外部库（扫描只扫主库根），不需要持 SCAN_LOCK；登记了反而会被
    # `test_mutation_gate_covers_all_lib_touch_endpoints` 判成"应移除"（它不调 _lib_touch）。
    ("post", "/api/extlib/delete", api_extlib_delete, False),
    # 重新获取：只写外部库目录（替换文件 + 写 _rescue），不碰主库索引，故不登记为 mutating
    ("post", "/api/extlib/refetch", api_extlib_refetch, False),
    ("get", "/api/extlib/refetch/status", api_extlib_refetch_status, False),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
