# -*- coding: utf-8 -*-
"""routes/extlib_norm.py —— 外部库的命名规范化（3.9.34）。

单列成文件的两个理由：
  1. `routes/extlib.py` 的物理行/有效代码都已贴着 F001/F005 预算，再塞 90 行必破；
  2. 这件事与"列表/封面/阅读/导入"不是一类——它是对外部库目录的**批量改名**，
     和主库的整标题改名同源（都走 `normalize_filename`）。

外部库此前从不改名：它只是扫盘展示，文件名原样来自下载站（汉化组挂前面、
`[無修正]` 挂后面、`｜` 当分隔符）。导入主库又是**移动**，脏名字就跟着进了主库，
一路写进索引与数据库——这正是用户报的"主库也被污染"。

端点：
    POST /api/extlib/normalize   {group, work?}   work 为空 = 整个社团
"""
import os

from flask import jsonify

from panel.http import json_body
from routes.extlib import _extlib_root, _forget_pages, _safe_seg
from routes.extlib_import import _import_arg


def api_extlib_normalize():
    """把外部库作品名规范化；`work` 为空 → 整个社团。

    只动**文件名**（同目录内重命名），不移动位置、不碰主库、不写 works 表。
    """
    import app
    body = json_body()
    raw, w_raw = _import_arg(body, "group"), _import_arg(body, "work")
    g = _safe_seg(raw if isinstance(raw, str) else "")
    if not g:
        return jsonify({"ok": False, "message": "缺少 group：请传社团名"}), 400
    gdir = os.path.join(_extlib_root(), g)
    if not os.path.isdir(gdir):
        return jsonify({"ok": False, "message": "社团目录不存在：%s" % g}), 404
    w = _safe_seg(w_raw if isinstance(w_raw, str) else "")
    if w:
        path = os.path.join(gdir, w + ".zip")
        if not os.path.isfile(path):
            return jsonify({"ok": False, "message": "作品不存在：%s" % w}), 404
        renamed, kept, failed, samples = _norm_many([path])
    else:
        paths = [os.path.join(gdir, f) for f in sorted(os.listdir(gdir))
                 if f.lower().endswith(".zip")]
        renamed, kept, failed, samples = _norm_many(paths)
    msg = "已规范 %d 个名字" % renamed
    if kept:
        msg += "，%d 个本来已规范" % kept
    if failed:
        msg += "，%d 个失败（%s）" % (len(failed), failed[0][:50])
    app.log.info("外部库规范化：%s → %s", g, msg)
    return jsonify({"ok": not failed, "message": msg, "renamed": renamed,
                    "kept": kept, "failed": failed[:10], "samples": samples})


def _norm_many(paths):
    """逐个改名；返回 (改名数, 已规范数, 失败列表, 前几条改名对照)。"""
    renamed, kept, failed, samples = 0, 0, [], []
    for p in paths:
        try:
            changed, info = _norm_one(p)
        except Exception as e:                               # noqa: BLE001
            failed.append("%s：%s" % (os.path.basename(p), str(e)[:60]))
            continue
        if changed is None:
            failed.append("%s：%s" % (os.path.basename(p), info))
        elif changed:
            renamed += 1
            if len(samples) < 5:
                samples.append({"from": os.path.basename(p), "to": info})
        else:
            kept += 1
    return renamed, kept, failed, samples


def _norm_one(path):
    """单个文件规范化改名：`(True, 新名)` / `(False, "")` / `(None, 失败原因)`。"""
    import app
    parent = os.path.dirname(path)
    base, ext = os.path.splitext(os.path.basename(path))
    norm = app.normalize_filename(base, "")
    if not norm or norm == base:
        return False, ""
    safe = app._sanitize_full_name(norm + ext)
    if not safe or safe == os.path.basename(path):
        return False, ""
    dst = app.unique_path(os.path.join(parent, safe))
    if os.path.normcase(dst) == os.path.normcase(path):
        return False, ""
    ok, err = app._rename_with_retry(path, dst)
    if not ok:
        return None, err
    _forget_pages(path)
    return True, os.path.basename(dst)


ROUTES = [
    # 规范化只动外部库目录里的文件名：不碰主库索引，故不登记为 mutating
    #（登记会被 `test_mutation_gate_covers_all_lib_touch_endpoints` 判成"应移除"）
    ("post", "/api/extlib/normalize", api_extlib_normalize, False),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        getattr(app, method)(rule)(fn)
