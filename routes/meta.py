# -*- coding: utf-8 -*-
"""routes/meta.py —— meta 域路由（Stage6 从 app.py 抽出）。

规矩：
  * Stage B：本域已把 `h().xxx` 换成**函数内 `import app`**。不能写模块级
    `import app`（routes 在 app 初始化期间被导入，模块级会成环）；也不能直接依赖
    `services.*`（测试大量 `monkeypatch.setattr(app, ...)`，绕过 app 会让打桩静默失效）。
  * 端点函数保持模块级；ROUTES 与 register() 放在文件末尾。
"""
import json
import os
import subprocess
import sys
import time

from flask import g, jsonify, request, send_file, send_from_directory

import common
import djc_parse as _dp
import meta_store as meta

from common import APP_DIR, ensure_dir
from panel.http import mutating


def api_meta_work():
    """作品全部元数据（扫描派生字段 + 评分/收藏/阅读状态/收藏集）。"""
    import app
    key = str(request.args.get("key", "")).strip()
    if not key:
        return jsonify({"ok": False, "message": "缺少 key"}), 400
    data = meta.work_meta(key)
    if data is None:
        w = app._find_work_by_key(key)
        if not w:
            return jsonify({"ok": False, "message": "作品不存在"}), 404
        # 元数据库尚未同步（刚改名/落位未重扫）：用扫描结果 + 默认附加事实兜底
        data = {"key": key, "group": key.partition("/")[0], "work": w["name"],
                "path": w.get("path"), "size": None, "mtime": w.get("mtime"),
                "pages": w.get("pages"), "kind": w.get("kind"),
                "circle": w.get("circle"), "bare": w.get("bare"),
                "added_at": 0, "authors": app._work_authors(w),
                "tags": [{"type": t, "name": n} for t, n in w["tags"]],
                "rating": {"score": 0, "favorite": False},
                "reading": {"last_page": 0, "finished": False, "last_read_at": 0}}
    return jsonify({"ok": True, **data})


def api_meta_rating():
    """评分/收藏：{key, score?, favorite?}（score 整数，favorite 布尔；字段可选）。"""
    body = request.get_json(silent=True) or {}
    key = str(body.get("key", "")).strip()
    if not key:
        return jsonify({"ok": False, "message": "缺少 key"}), 400
    score = body.get("score")
    favorite = body.get("favorite")
    if score is not None:
        try:
            score = max(0, min(10, int(score)))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "message": "score 须为整数"}), 400
    if favorite is not None:
        favorite = bool(favorite)
    try:
        rating = meta.set_rating(key, score, favorite)
    except Exception as e:
        return jsonify({"ok": False, "message": "写入失败：" + str(e)}), 500
    return jsonify({"ok": True, "key": key,
                    "rating": {"score": rating["score"], "favorite": bool(rating["favorite"])}})


def api_search2():
    """FTS5 检索（标题/画师/标签/社团；trigram 子串 + LIKE 兜底），与旧 /api/search 并存。
    词项先过笔名别名归一——按别名搜画师也能命中正名下的作品。"""
    import app
    q = str(request.args.get("q", "")).strip()
    try:
        limit = max(1, min(500, int(request.args.get("limit", "200"))))
    except ValueError:
        limit = 200
    if q:
        q = " ".join((app._canon_author(t) or t) for t in q.split())
    try:
        works = meta.search2(q, limit)
    except Exception as e:
        return jsonify({"ok": False, "message": "检索失败：" + str(e)}), 500
    return jsonify({"ok": True, "q": q, "works": works})


def api_reading_state_get():
    key = str(request.args.get("key", "")).strip()
    if not key:
        return jsonify({"ok": False, "message": "缺少 key"}), 400
    return jsonify({"ok": True, **meta.reading_get(key)})


def api_reading_state_post():
    """上报阅读进度：{key, last_page, finished?}（APP 翻页/网页阅读时调用）。"""
    body = request.get_json(silent=True) or {}
    key = str(body.get("key", "")).strip()
    if not key:
        return jsonify({"ok": False, "message": "缺少 key"}), 400
    try:
        last_page = max(0, int(body.get("last_page") or 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "last_page 须为整数"}), 400
    finished = body.get("finished")
    finished = bool(finished) if finished is not None else None
    try:
        st = meta.reading_set(key, last_page, finished)
    except Exception as e:
        return jsonify({"ok": False, "message": "写入失败：" + str(e)}), 500
    return jsonify({"ok": True, **st})


def api_reading_resume():
    """最近阅读的 N 部（继续阅读列表）。"""
    import app
    from services import watermark
    try:
        limit = max(1, min(100, int(request.args.get("limit", "10"))))
    except ValueError:
        limit = 10
    items = meta.reading_resume(limit)
    for it in items:                       # 续读卡也是作品卡：封面左下角同样标水印
        wk = app.find_work(it.get("group") or "", it.get("work") or "")
        it["wm"] = bool(wk and watermark.has(wk.get("path")))
    return jsonify({"ok": True, "items": items})


def api_reading_mark_seen():
    """记录「最后访问时间」（新作品标亮基准）；body {key?} 可选盖作品级 seen_at。"""
    body = request.get_json(silent=True) or {}
    key = str(body.get("key") or "").strip() or None
    prev = meta.mark_seen(key)
    return jsonify({"ok": True, "previous": prev})


def api_stats_overview():
    """个人统计：总量/已读/页数/喜爱数(全层级)/入库增长曲线/最常看画师。
    3.7.133：⭐收藏计数由四层级 ❤喜爱 总数取代（收藏概念已删除）。"""
    import app
    data = meta.stats_overview()
    data["favorites"] = app.meta.fav_count_all()
    return jsonify({"ok": True, **data})


def api_reading_summary():
    """阅读状态汇总（网页消费端）：全部已读/在读状态 + 自 since 以来新入库的作品 key。
    since<=0 恒返回空 new_keys（首次访问没有"新"基线，不把全库标亮）。"""
    try:
        since = float(request.args.get("since") or 0)
    except (TypeError, ValueError):
        since = 0.0
    states = {r[0]: {"p": r[1], "f": bool(r[2])} for r in meta.reading_all()}
    return jsonify({"ok": True, "states": states,
                    "new_keys": meta.works_keys_added_since(since)})


def api_artists():
    """全部画师（跨社团去重，按作品数降序）——APP 首页「全部画师」分区数据源。
    附最大作品封面（cover_*）与喜爱状态（followed）。cover_* 已并入区域封面覆盖。"""
    import app
    loved = {f["author"] for f in meta.follows_list()}
    artists = meta.artists_all()
    for a in artists:
        a["followed"] = a["name"] in loved
        app._apply_artist_cover(a, a["name"])
    return jsonify({"ok": True, "artists": artists})


def api_artist(name):
    """画师档案：跨社团全部作品（按入库时间倒序）+ 别名 + 合作社团聚合 + 关注状态。
    已关注的画师访问档案页即盖 last_seen_at（新作品计数清零基准）。"""
    import app
    from services import watermark
    canon = app._canon_author(str(name).strip())
    rows = meta.works_by_author(canon)
    # 水印角标要按 path 查表（watermark 的结果表以文件路径为键），一次查完再逐条带出
    pmap = {r[0]: r[3] for r in meta.author_work_paths(canon)}
    circles = {}
    works = []
    for key, gname, wname, pages, kind, added_at, mtime, circle, size in rows:
        # 社团聚合改用归一的 circle——目录名≠圈子名时（如目录「富士やま」归入
        # 圈子「TOZAN_BU」）展示圈子名，与社团浏览/圈子页寻址一致；circle 为空
        # （未归类/待定词条）才回退目录名 gname。
        cname = str(circle or "") or gname
        circles[cname] = circles.get(cname, 0) + 1
        works.append({"key": key, "group": gname, "work": wname, "pages": pages,
                      "kind": kind, "added_at": added_at, "mtime": mtime, "circle": circle,
                      # 文件大小（字节）——画师页「按文件大小」排序查重用
                      "size": int(size or 0),
                      # 2026-10-15 需求3：透传该作品全部作者（合作作品多人），
                      # 前端据 d.author 滤掉本画师、仅渲染合作者标签
                      "personals": meta.authors_of(key),
                      # 原作标签随画师作品一起下发，卡片任何区域都能显示
                      "originals": meta.originals_of(key),
                      # 3.9.6：内页带站点水印（画师页卡片也要标）
                      "wm": watermark.has(pmap.get(key))})
    following = any(f["author"] == canon for f in meta.follows_list())
    if following:
        meta.follow_touch(canon, time.time())
    # 画师封面：派生（名下最大有封面作品）+ 区域封面覆盖
    art = next((a for a in meta.artists_all() if a["name"] == canon), None)
    cover = {"cover_group": art.get("cover_group") if art else None,
             "cover_work": art.get("cover_work") if art else None,
             "cover_mtime": art.get("cover_mtime", 0.0) if art else 0.0,
             "cover_pages": art.get("cover_pages", 0) if art else 0}
    app._apply_artist_cover(cover, canon)
    return jsonify({
        "ok": True, "author": canon, "queried": name,
        "is_following": following,
        "cover_group": cover["cover_group"], "cover_work": cover["cover_work"],
        "cover_mtime": cover["cover_mtime"], "cover_pages": cover["cover_pages"],
        "aliases": meta.aliases_of(canon),
        "circles": [{"name": n, "count": c} for n, c in
                    sorted(circles.items(), key=lambda kv: (-kv[1], kv[0]))],
        "works": works, "total": len(works),
    })


ROUTES = [
    ('get', '/api/meta/work', api_meta_work, False),
    ('post', '/api/meta/rating', api_meta_rating, False),
    ('get', '/api/search2', api_search2, False),
    ('get', '/api/reading/state', api_reading_state_get, False),
    ('post', '/api/reading/state', api_reading_state_post, False),
    ('get', '/api/reading/resume', api_reading_resume, False),
    ('post', '/api/reading/mark-seen', api_reading_mark_seen, False),
    ('get', '/api/stats/overview', api_stats_overview, False),
    ('get', '/api/reading/summary', api_reading_summary, False),
    ('get', '/api/artists', api_artists, False),
    ('get', '/api/artist/<path:name>', api_artist, False),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
