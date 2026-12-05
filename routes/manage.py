# -*- coding: utf-8 -*-
"""routes/manage.py —— manage 域路由（Stage6 从 app.py 抽出）。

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

from common import APP_DIR, ensure_dir
from panel.http import mutating


def api_delete():
    """删除单部作品（右键菜单）：直接删除（不进回收站，不可还原）。"""
    import app
    body = request.get_json(silent=True) or {}
    w = app.find_work(str(body.get("group", "")), str(body.get("work", "")))
    if not w:
        return jsonify({"ok": False, "message": "未找到该作品，请先重新扫描"}), 404
    path = w["path"]
    if not app._path_in_root(path):
        return jsonify({"ok": False, "message": "目标路径不在文库根目录内，已拒绝"}), 400
    if not app._delete(path):
        return jsonify({"ok": False, "message": "删除失败（文件可能被占用）"}), 500
    app._invalidate_after_delete(path)
    try:
        # 重分组后显示 group 名（圈子名）可能与作品落库 key 的归档名（真实目录）不同，
        # 用作品自身的 _group 锚定回真实目录，避免 forget 删错记录。
        meta.forget_work(app._work_key(w.get("_group") or body.get("group", ""),
                                   str(body.get("work", ""))))
    except Exception:
        app.log.exception("清理作品元数据失败（可能残留阅读/评分记录）")
    return jsonify({"ok": True, "message": "已删除：" + os.path.basename(path)})


def api_delete_cover():
    """删除作品首页图片（压缩包层面）：把封面页条目从 .zip/.cbz 内物理移除。
    重扫后封面与首页自动变为原第二页。文件夹作品与 .rar/.cbr 无压缩包重写能力
    （rarfile 只读），一律拒绝并说明；仅剩 1 页时拒绝（删完变空包）。

    结构：zip 重写在 `_rewrite_zip_without_entry`，本函数只做校验与回包。
    """
    import app
    body = request.get_json(silent=True) or {}
    w = app.find_work(str(body.get("group", "")), str(body.get("work", "")))
    if not w:
        return jsonify({"ok": False, "message": "未找到该作品，请先重新扫描"}), 404
    path = w["path"]
    if not app._path_in_root(path):
        return jsonify({"ok": False, "message": "目标路径不在文库根目录内，已拒绝"}), 400
    ext = os.path.splitext(path)[1].lower()
    # 3.7.124：作品只剩压缩包，这里只需判格式 —— .rar/.cbr 无法在压缩包层面改写。
    if ext not in (".zip", ".cbz"):
        return jsonify({"ok": False,
                        "message": "仅支持 .zip/.cbz：.rar/.cbr 无法在压缩包层面删除首页图片"}), 400
    if len(w.get("page_files") or []) <= 1:
        return jsonify({"ok": False, "message": "作品仅剩 1 页，删除后将为空包，已拒绝"}), 400
    cover = w.get("cover")
    if not cover or cover[0] != "zip":
        return jsonify({"ok": False, "message": "未找到可删除的封面图片（封面缺失或为视频页）"}), 400
    entry = cover[2]
    err, status = _rewrite_zip_without_entry(path, entry)
    if err:
        return jsonify({"ok": False, "message": err}), status
    app._invalidate_after_delete(path)
    return jsonify({"ok": True, "message": "已删除首页图片：" + entry})


def _rewrite_zip_without_entry(path, entry):
    """把 entry 从 zip 里物理移除，返回 (错误文案, HTTP 状态)；成功 ("", 0)。

    3.9.31：实现在 `services/page_edit`（平铺选页要一次删多页，两处共用同一套重写，
    免得"删首页"与"批量删页"在原子替换/句柄撒手上各写一遍、日后漂移）。
    """
    from services import page_edit
    return page_edit.rewrite_without(path, [entry])


def api_artist_rename():
    """画师改名/合并：名下全部作品的**文件名作者词条、文件本体、DB 记录**联动迁移。

    作者名编码在作品文件名的词条括号里（[社团(作者)] / [作者]），只改数据库的话
    下一轮扫描就会从文件名把旧名解析回来——所以必须连文件一起改名（与社团改名
    「改目录、文件不动」相反）。目标名已是库中画师 → 合并：作品并入该画师，
    旧名降级为别名保留检索入口。

    结构：逐部改名在 `_rename_artist_works`，本函数只做校验/快照/收尾。
    """
    import app
    body = request.get_json(silent=True) or {}
    old = app._canon_author(str(body.get("from", "")).strip())
    new = _dp.sanitize_windows_name(str(body.get("to", "")).strip())
    if not old:
        return jsonify({"ok": False, "message": "缺少原画师名"}), 400
    if not new:
        return jsonify({"ok": False, "message": "新名称为空"}), 400
    if new == app.INBOX_GROUP:
        return jsonify({"ok": False, "message": "不能改名为「收件箱」"}), 400
    if new == old:
        return jsonify({"ok": True, "message": "名称未变化", "renamed": 0, "merged": False})
    rows = meta.author_work_paths(old)
    if not rows:
        return jsonify({"ok": False, "message": "未找到该画师的作品，请先重新扫描"}), 404
    merged = bool(meta.author_work_paths(app._canon_author(new)))
    try:
        meta.snapshot(f"画师改名 {old}→{new}")   # 备份时间机器
    except Exception:
        app.log.exception("画师改名：快照失败，本次操作没有回滚点")
    app._archive_quiesce([r[3] for r in rows])       # 关句柄 + 等读线程排空，免 WinError 32
    moved, skipped, errors, work_renames = _rename_artist_works(rows, old, new)
    meta.rename_author(old, new)
    # 画师封面是按 (社团, 作品名) 存的坐标，作品文件名改了坐标就失效 →
    # 跟随改名；目标画师自己设过封面时保留那份（正名优先）。
    app._region_cover_migrate("artist", old, new, work_renames=work_renames)
    msg = _artist_rename_finish(moved, skipped, errors, merged, old, new)
    return jsonify({"ok": True, "message": msg, "renamed": moved,
                    "merged": merged, "new_name": new})


def _artist_rename_finish(moved, skipped, errors, merged, old, new):
    """画师改名收尾：作废扫描索引（文件名批量变化 → path 缓存全过期）+ 组装结果消息。

    结构：从 api_artist_rename 尾部抽出（原函数 53 行）。
    """
    import app
    try:
        os.remove(app.INDEX_FILE)
    except OSError:
        pass
    with app.INDEX_LOCK:
        app.state.index_loaded = False
        app.state.reset_index()
    app._lib_touch()
    msg = f"已完成：「{old}」→「{new}」，{moved} 部作品跟随改名"
    if merged:
        msg += "（目标画师已存在，已合并）"
    if skipped:
        msg += f"，{skipped} 部无需改动"
    if errors:
        msg += "；失败：" + "；".join(errors[:3])
    return msg


def _new_work_name(path, old, new):
    """算出该作品改名后的文件名；无需改动返回 ""（作者词条不在其中 / 换成同名）。"""
    fname = os.path.basename(path)
    info = _dp.parse_filename(fname)
    if old not in (info.get("personals") or []):
        return ""                           # 该作者不在此作品词条里（历史脏数据）
    new_fname = _dp.rename_personal_in_name(fname, old, new)
    return "" if new_fname == fname else new_fname


def _rename_verdict(path, new_path, wname, errors):
    """改名可行性：'ok' 可改；'same' 路径没变（跳过）；'blocked' 已被别的文件占用（记错误）。

    Windows 大小写不敏感：纯大小写改名（someartist→SomeArtist）时 new_path "已存在"
    其实是**同一文件**，必须放行，否则 DB 改了名、文件原地不动。
    """
    if os.path.abspath(new_path) == os.path.abspath(path):
        return "same"
    same_case = os.path.normcase(new_path) == os.path.normcase(path)
    if os.path.exists(new_path) and not same_case:
        errors.append(f"{wname}：目标文件名已存在")
        return "blocked"
    return "ok"


def _rename_artist_works(rows, old, new):
    """逐部作品改名并让 DB key 跟随。返回 (moved, skipped, errors, work_renames)。"""
    import app
    moved = skipped = 0
    errors, work_renames = [], {}      # 旧作品名 → 新作品名（封面坐标跟随文件名改名）
    for key, gname, wname, path in rows:
        new_fname = _new_work_name(path, old, new)
        if not new_fname:
            skipped += 1
            continue
        new_path = os.path.join(os.path.dirname(path), new_fname)
        verdict = _rename_verdict(path, new_path, wname, errors)
        if verdict == "same":
            skipped += 1
            continue
        if verdict == "blocked":
            continue
        try:
            os.rename(path, new_path)
        except OSError as e:
            errors.append(f"{wname}：{e}")
            continue
        moved += 1
        # key 跟随：DB 侧作品名口径**不含扩展名**（扫描时 splitext(f.name)[0]），
        # 必须去掉扩展名再拼 key，否则 works 行匹配不上、进度/评分会留在旧 key 上
        ext = os.path.splitext(os.path.basename(path))[1]
        old_stem = os.path.basename(path)[:-len(ext)] if ext else os.path.basename(path)
        new_stem = new_fname[:-len(ext)] if ext else new_fname
        work_renames[old_stem] = new_stem
        new_key = app._work_key(gname, new_stem)
        if new_key != key:
            meta.rename_work_key(key, new_key)  # reading/ratings/收藏等按 key 跟随
    return moved, skipped, errors, work_renames


def api_blacklist_get():
    """词条黑名单（含内置项与用户自定义项）与豁免名单。"""
    import app

    def _lst(key, seed):
        v = app.CFG.get(key)
        return [str(x).strip() for x in (seed if not isinstance(v, list) else v)
                if str(x).strip()]

    return jsonify({"ok": True,
                    "group": _lst("group_keywords", app._dp.group_keywords()),
                    "custom": _lst("term_blacklist", app._TERM_BLACKLIST_BUILTIN),
                    "exempt": _lst("term_whitelist", app._TERM_BLACKLIST_EXEMPT),
                    # 兼容旧版 APP 的字段：内置项已并入 custom，不再单列（3.9.30）
                    "builtin": [],
                    "note": "三份名单都可增删改；子串命中、不区分大小写。豁免优先于其余两份。"})


# 名单键：API 字段 → config 键。旧版 APP 只传 custom/exempt，**没传的键一律不动**，
# 否则一次保存就把汉化组关键词整表清空（判定全失效）。
_LIST_FIELDS = {"custom": "term_blacklist", "exempt": "term_whitelist",
                "group": "group_keywords"}


def api_blacklist_post():
    """全量替换三份词条名单：
    body {"custom": [黑名单...], "exempt": [豁免...], "group": [汉化组关键词...]}。
    任一名单变化都会使扫描索引失效，下次访问自动全量重扫。"""
    import app
    body = request.get_json(silent=True) or {}
    for k in _LIST_FIELDS:
        if k in body and not isinstance(body[k], list):
            return jsonify({"ok": False, "message": f"格式错误：{k} 须为数组"}), 400
    try:
        meta.snapshot("黑名单保存前")         # 备份时间机器（黑名单变化会使解析结果重算）
    except Exception:
        app.log.exception("黑名单变更：快照失败，本次操作没有回滚点")
    saved = {}
    for field, key in _LIST_FIELDS.items():
        if field in body:
            saved[key] = [str(x).strip() for x in body[field] if str(x).strip()]
            app.CFG[key] = saved[key]
    app.save_config(app.CFG)
    app._apply_term_lists()      # 立刻生效：解析层用的是模块级变量，不推就"要重启才生效"
    app._lib_touch()
    parts = [f"{label} {len(saved[key])} 条"
             for key, label in (("group_keywords", "汉化组"), ("term_blacklist", "黑名单"),
                                ("term_whitelist", "豁免")) if key in saved]
    return jsonify({"ok": True, "saved": saved,
                    "message": "已保存（" + "、".join(parts) + "），将自动重扫生效"})


def api_set_cover():
    """把某作品首图设为某个区域的封面。
    scope ∈ {circle, artist, original}；name = 区域名（社团名 / 画师名 / 原作分区名）；
    group = 作品物理所在社团（或交叉引用所在的视图社团，二者同属该作品的归属社团列表，
            find_work 都能命中）；work = 作品名。
    覆盖按 (group, work) 存，渲染时按该作品物理社团取首图 → 自动跟随首图删除/作品删除。"""
    import app
    body = request.get_json(silent=True) or {}
    scope = body.get("scope")
    name = str(body.get("name", "")).strip()
    group = str(body.get("group", "")).strip()
    work = str(body.get("work", "")).strip()
    if scope not in ("circle", "artist", "original") or not name or not group or not work:
        return jsonify({"ok": False, "message": "参数缺失或 scope 非法"}), 400
    wk = app.find_work(group, work)
    if not wk:
        return jsonify({"ok": False, "message": "作品不存在或不在该社团下"}), 404
    if not wk.get("cover"):
        return jsonify({"ok": False, "message": "该作品没有可用封面（首图缺失）"}), 400
    app._region_cover_set(scope, name, group, work)
    app._lib_touch()        # 让安卓端轮询 rev 感知封面变动并刷新
    return jsonify({"ok": True, "message": "已设为封面"})


def api_clear_cover():
    """清除某区域的封面覆盖，回退到派生的「最新有封面作品首图」。"""
    import app
    body = request.get_json(silent=True) or {}
    scope = body.get("scope")
    name = str(body.get("name", "")).strip()
    if scope not in ("circle", "artist", "original") or not name:
        return jsonify({"ok": False, "message": "参数缺失或 scope 非法"}), 400
    app._region_cover_set(scope, name, "", "")
    app._lib_touch()
    return jsonify({"ok": True, "message": "已清除封面覆盖"})

ROUTES = [
    ('post', '/api/delete', api_delete, True),
    ('post', '/api/delete-cover', api_delete_cover, True),
    ('post', '/api/artist/rename', api_artist_rename, True),
    ('get', '/api/blacklist', api_blacklist_get, False),
    ('post', '/api/blacklist', api_blacklist_post, True),
    ('post', '/api/set-cover', api_set_cover, True),
    ('post', '/api/clear-cover', api_clear_cover, True),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
