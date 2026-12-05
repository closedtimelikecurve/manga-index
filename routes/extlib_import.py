# -*- coding: utf-8 -*-
"""routes/extlib_import.py —— 把外部库的作品**移**进主库（3.9.34 从 extlib.py 拆出）。

拆出来的理由只有一个：`routes/extlib.py` 已经贴着 F001/F005 预算（658 行 / 427 行有效
代码），而"导入"是这块文件里最内聚的一整段——从决定落点名、清洗文件名、撒手压缩包
句柄，到写 works 行、刷检索、清空壳社团，全在这里，跟列表/封面/阅读没有交集。

**导入必须走命名规范化**（3.9.34）：外部库只是扫盘展示、从不改名，文件名原样来自
下载站；导入又是 move，原样搬等于把脏名字整个灌进主库——这是"主库被污染"的主通道。
"""
import os
import sqlite3

from flask import jsonify, request

import meta_store as meta
from panel.http import json_body, mutating
from services import db_sync
from routes.extlib import _extlib_root, _forget_pages, _lib_root, _page_names
from routes.extlib import _safe_seg, log

def _stamp_added(c):
    """本次入库的 added_at（整秒），且不与同一秒里已有的记录并列（3.8.4）。

    「导入全部」一次插多部，`int(time.time())` 会让它们全撞在同一秒——「最近入库」
    于是只能靠名称补位，用户看到的顺序与他的操作顺序不一致（实测从外部库导入的两个
    社团都记在 15:24:21，谁在上完全取决于名字）。同秒已有记录时顺延 1 秒：
    只在批量导入的同一秒内生效，常规导入（隔几秒以上）不受影响。

    3.9.7：规则挪到 `services/db_sync.next_added_at`，与扫描路径共用一份——
    上次只修了这条导入路，扫描发现新作品那条仍在用裸 `time.time()`，于是同一症状
    换个入口又复发（5 部一批全同秒）。
    """
    return db_sync.next_added_at(c)


def _import_one(src, group):
    """把一个 zip **移**进主库并写库。返回 (ok, reason)。

    `ok=True` 的含义是"外部库这份已经不在了"：正常是把它移进主库（先撒手缓存
    句柄再带重试，见 `panel/archive.py::_move_with_retry`）；
    主库已有同名且**体积一致**的副本时，把这份重复删掉——用户要的是移动，
    不是两个副本并存（历史实现把它当"跳过"，看起来就像导入没生效）。

    主库同名但体积不同 = 同名不同内容，硬删会丢数据，交回给用户判断。

    **落盘前一律走命名规范化**（3.9.34）：外部库只是扫盘展示，不规范文件名；
    导入时原样搬就等于把外部库的脏名字灌进主库——这是"主库被污染"的主通道。
    """
    import app
    dst_dir = os.path.join(_lib_root(), group)
    os.makedirs(dst_dir, exist_ok=True)
    name, renamed = _target_name(os.path.basename(src))
    dst, name = _dst_for(dst_dir, name, renamed)
    if os.path.exists(dst):
        return _skip_duplicate(src, dst)
    # 移动前必须撒手本进程缓存的压缩包句柄（见 `_move_into_lib`），否则刚看过
    # 封面/读过页的那几部在 Windows 上移不动，整社团导入就变成"失败 N 部"。
    ok, why = _move_into_lib(src, dst)
    if not ok:
        return False, "移动失败：%s" % why
    if renamed:
        log.info("导入规范化：%s → %s", os.path.basename(src)[:-4], name)

    st = os.stat(dst)
    key = "%s/%s" % (group, name)
    c = meta._connect()
    try:
        c.execute(
            "insert or replace into works"
            "(key,group_name,name,path,size,mtime,pages,kind,circle,bare,added_at,added_src,"
            "seen_at,sha1)"
            " values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, group, name, dst, st.st_size, int(st.st_mtime), len(_page_names(dst)),
             "archive", group, "", _stamp_added(c), "first_seen", 0, None))
        c.commit()
    except sqlite3.Error as e:
        return False, "写库失败：%s" % e
    _detect_watermark(dst)
    return True, ""


def _dst_for(dst_dir, name, renamed):
    """落点：规范化后撞上主库另一部作品就顺延，别把两份不同的东西判成"重复"删掉。"""
    import app
    dst = os.path.join(dst_dir, name + ".zip")
    if renamed and os.path.exists(dst):
        dst = app.unique_path(dst)
        name = os.path.splitext(os.path.basename(dst))[0]
    return dst, name


def _skip_duplicate(src, dst):
    """主库已有同名文件：同体积 = 重复副本，删源；不同体积 = 交回用户判断。"""
    import app
    try:
        dup = os.stat(src).st_size == os.stat(dst).st_size
    except OSError as e:
        return False, "读取文件失败：%s" % e
    if not dup:
        return False, "主库已有同名文件（体积不同，未覆盖）"
    if not app._delete(src):
        return False, "主库已有同名同体积文件，删除外部库副本失败"
    return True, ""


def _target_name(file_name):
    """外部库文件名 → 主库落盘用的名字。返回 `(不含扩展名的名字, 是否改过)`。

    规范化失败（引擎返回空）就保留原名：宁可名字脏一点，也不能因为解析不出
    标题就把文件挪成一个空名。落盘前再过一遍 Windows 非法字符清洗。
    """
    import app
    base, _ext = os.path.splitext(file_name)
    norm = app.normalize_filename(base, "")
    if not norm or norm == base:
        return base, False
    safe = app._sanitize_full_name(norm + ".zip")
    return (os.path.splitext(safe)[0] or base), True


def _move_into_lib(src, dst):
    """把外部库的 zip 移进主库：先撒手句柄，再带共享冲突重试。返回 (ok, 原因)。

    为什么不能直接 `shutil.move`：封面墙/阅读器刚看过这部时，`panel/archive.py` 的
    `_archive_handle` 还缓存着它的 ZipFile（上限 8 个，不主动关），Windows 上那个打开
    的句柄不带 FILE_SHARE_DELETE，移动直接 WinError 32 ——「导入全部」于是整社团报
    「失败 N 部」。与 `services/manage.py`、`services/inbox.py`、`services/refswap.py`
    的移动是同一套做法（3.9.16）。
    """
    import app
    app._archive_quiesce([src])
    ok, why = app._move_with_retry(src, dst)
    if ok:
        _forget_pages(src)                              # 源路径的页名缓存已随文件作废
    return ok, why


def _detect_watermark(path):
    """刚进主库的包立刻排队检测水印（3.9.9）。

    **绝不能影响导入结果**：检测是后台线程 + 纯读文件，挂在这里只是"通知它来测"。
    用局部 import——`services.watermark` 会拉 cv2/onnx，模块级引入会让整个面板启动
    多等 1~2 秒（那正是 3.9.5 刻意把这些包按需加载的原因）。
    """
    try:
        from services import watermark
        watermark.submit([path], "import")
    except Exception:                                   # noqa: BLE001
        log.exception("水印检测入队失败（作品已入库，只是卡片不会挂角标）：%s", path)


def _prune_dir(gdir):
    """外部库社团目录搬空后删掉空壳——「移动」之后列表里不该还留一个空社团。"""
    try:
        if os.path.isdir(gdir) and not os.listdir(gdir):
            os.rmdir(gdir)
    except OSError:
        log.warning("外部库空目录清理失败：%s", gdir, exc_info=True)


def _after_import():
    """导入后刷新检索与文库修订号（网页/APP 靠它知道该重拉）。"""
    import app
    meta._fts_rebuild(meta._connect())
    try:
        app._lib_touch()
    except Exception:                                   # noqa: BLE001
        log.warning("导入后 _lib_touch 失败（作品已入库，文库修订号未推进）", exc_info=True)


def _import_single(gdir, group, work):
    src = os.path.join(gdir, work + ".zip")
    if not os.path.isfile(src):
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    ok, why = _import_one(src, group)
    if not ok:
        return jsonify({"ok": False, "message": why}), 400
    _prune_dir(gdir)
    _after_import()
    return jsonify({"ok": True, "message": "已导入「%s」" % work, "done": 1})


def _import_all(gdir, group):
    """整个社团：已在主库的（同名同体积）连副本一起清掉，其余逐个移入。"""
    done, skipped, failed = 0, 0, []
    for f in sorted(os.listdir(gdir)):
        if not f.lower().endswith(".zip"):
            continue
        ok, why = _import_one(os.path.join(gdir, f), group)
        if ok:
            done += 1
        elif "同名" in why:
            skipped += 1
        else:
            failed.append("%s：%s" % (f, why))
    if done:
        _prune_dir(gdir)
        _after_import()
    msg = "社团「%s」导入 %d 部" % (group, done)
    if skipped:
        msg += "，跳过 %d 部（主库已有）" % skipped
    if failed:
        msg += "，失败 %d 部（%s）" % (len(failed), failed[0][:50])
    return jsonify({"ok": not failed, "message": msg, "done": done,
                    "skipped": skipped, "failed": failed[:10]})


def _import_arg(body, key):
    """导入参数：JSON 体优先，其次表单或查询串（`request.values` 两者都含，3.9.17）。

    APP、网页、手工 curl 各用各的传法；只读 JSON 体时，别的传法一律落进「缺少 group」
    ——那句文案还顺带盖住"名字不合法"，用户看到的线索全丢。"""
    return body[key] if key in body else request.values.get(key)


def _import_no_group(raw):
    """拿不到可用社团名时的 400：没传 与 名字不合法 是两件事，得说两种话。

    没传的那一刻把请求长相写进日志——这个端点此前零日志，出问题只能靠猜。"""
    if str(raw or "").strip():
        return jsonify({"ok": False, "message": "社团名不合法（不能含斜杠或冒号）：%s" % str(raw)[:60]}), 400
    log.warning("导入请求没带 group：%s %s Content-Type=%r 查询串=%r 表单键=%r 体前 120 字节=%r", request.method,
                request.path, request.headers.get("Content-Type"), dict(request.args),
                sorted(request.form.keys()), request.get_data(cache=True)[:120])
    return jsonify({"ok": False, "message": "缺少 group：请传社团名（JSON 体 {\"group\": \"社团名\"}、表单或查询串均可；"
                    "work 留空 = 整个社团）"}), 400


def api_extlib_import():
    """导入：{group, work?}。work 为空 → 导入该社团全部。"""
    body = json_body()                                  # Content-Type 丢了也认（3.9.17）
    raw, w_raw = _import_arg(body, "group"), _import_arg(body, "work")
    g = _safe_seg(raw if isinstance(raw, str) else "")
    if not g:
        return _import_no_group(raw)
    gdir = os.path.join(_extlib_root(), g)
    if not os.path.isdir(gdir):
        return jsonify({"ok": False, "message": "社团目录不存在：%s" % g}), 404
    w = _safe_seg(w_raw if isinstance(w_raw, str) else "")
    return _import_single(gdir, g, w) if w else _import_all(gdir, g)


ROUTES = [
    ("post", "/api/extlib/import", api_extlib_import, True),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
