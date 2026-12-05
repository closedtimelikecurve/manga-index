# -*- coding: utf-8 -*-
"""routes/favorites.py —— 喜爱域路由（3.7.133 四层级：作品/社团/画师/同人）。

取代旧的收藏端点（/api/meta/collections*，机制已删）与画师专用 follow 端点
（/api/follow*，画师级并入本域，内部仍落 follows 表以保留"新作品"计数）。

规矩：函数内 `import app` + `app.xxx`；不得按值捕获、不得模块级 import app。
"""
from flask import jsonify, request

import meta_store as meta


def api_favorites_keys():
    """四层级喜爱 key 集合一次取齐（卡片小爱心的点亮判定，单请求）。"""
    import app
    by = app.meta.fav_all_keys()
    return jsonify({"ok": True, **by})


def api_favorites_list():
    """喜爱页卡片载荷：?kind=work|circle|artist|original。"""
    import app
    kind = str(request.args.get("kind", "work")).strip().lower()
    if kind not in ("work", "circle", "artist", "original"):
        return jsonify({"ok": False, "message": "未知层级：%s" % kind}), 400
    items, total = app.meta.fav_list(kind)
    return jsonify({"ok": True, "kind": kind, "items": items, "total": total})


def api_favorite_post():
    """置/取消喜爱：{kind, key, on}（on 缺省 = 置喜爱）。画师 key 走别名归一。"""
    import app
    body = request.get_json(silent=True) or {}
    kind = str(body.get("kind", "")).strip().lower()
    key = str(body.get("key", "")).strip()
    on = body.get("on", True)
    on = True if on is None else bool(on)
    if kind not in ("work", "circle", "artist", "original"):
        return jsonify({"ok": False, "message": "未知层级：%s" % kind}), 400
    if not key:
        return jsonify({"ok": False, "message": "缺少 key"}), 400
    if kind == "artist":
        key = app._canon_author(key)
        if not key:
            return jsonify({"ok": False, "message": "缺少 key"}), 400
    # 喜爱变更前的快照必须 force（绕过节流）：那是用户唯一的撤销点，失败当场中止
    app.meta.snapshot("喜爱变更", force=True)
    ok, msg = app.meta.fav_set(kind, key, on)
    if not ok:
        return jsonify({"ok": False, "message": msg or "操作失败"}), 404
    return jsonify({"ok": True, "message": msg or (f"已喜爱：{key}" if on else f"已取消喜爱：{key}"),
                    "on": on, "kind": kind, "key": key})


ROUTES = [
    ('get', '/api/favorites', api_favorites_keys, False),
    ('get', '/api/favorites/list', api_favorites_list, False),
    ('post', '/api/favorite', api_favorite_post, True),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        getattr(app, method)(rule)(fn)
