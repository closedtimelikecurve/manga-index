# -*- coding: utf-8 -*-
"""services/meta_favorites.py —— 喜爱（3.7.133 四层级：作品/社团/画师/同人）。

取代旧的"收藏"概念（collections/collection_items 已迁移删除，ratings.favorite 弃用）。
画师级沿用 follows 表（它带 last_seen_at——画师"新作品"计数的基准），
其余三级落 favorites 表；kind='artist' 的读写在本模块内转发到 follows。

卡片载荷统一为 {key, title, sub, count, new, cover_*}，双端喜爱页四层共用一套渲染。
"""
import time

import meta_store as meta


KINDS = ("work", "circle", "artist", "original")


def fav_keys(kind):
    """某层级的喜爱 key 清单（画师 = follows 的正名清单）。"""
    if kind == "artist":
        return [f["author"] for f in meta.follows_list()]
    with meta._LOCK:
        c = meta._connect()
        return [r[0] for r in c.execute(
            "SELECT key FROM favorites WHERE kind=? ORDER BY at DESC", (kind,))]


def fav_all_keys():
    """四层级 key 集合一次取齐（卡片小爱心的点亮判定用，单请求）。"""
    with meta._LOCK:
        c = meta._connect()
        by = {k: [] for k in KINDS if k != "artist"}
        for kind, key in c.execute("SELECT kind, key FROM favorites"):
            if kind in by:
                by[kind].append(key)
    by["artist"] = [f["author"] for f in meta.follows_list()]
    return by


def fav_set(kind, key, on):
    """置/取消喜爱（画师转发 follows）。返回 (ok, message)。"""
    if kind == "artist":
        if on:
            added = meta.follow_add(key)
            return True, "" if added else "已在喜爱列表"
        return (meta.follow_remove(key), "")
    with meta._LOCK:
        c = meta._connect()
        if on:
            c.execute("INSERT OR IGNORE INTO favorites(kind, key, at) VALUES(?,?,?)",
                      (kind, key, int(time.time())))
            ok = True
        else:
            ok = c.execute("DELETE FROM favorites WHERE kind=? AND key=?",
                           (kind, key)).rowcount > 0
        c.commit()
        return ok, "" if ok else "未在喜爱列表"


def fav_count_all():
    """全部层级喜爱总数（统计卡）。"""
    with meta._LOCK:
        c = meta._connect()
        return (c.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
                + c.execute("SELECT COUNT(*) FROM follows").fetchone()[0])


def list_works(keys):
    """作品级喜爱卡片：key → {key, title, sub, count, cover_*, personals, originals}。
    3.7.138：喜爱卡去层级标签后，作品卡带真实标签（🏢 sub=所属社团 + 👤 合作画师 +
    🎴 原作，随有随显）——与其他页作品卡同规格；其余层级无标签行。"""
    import app
    lib = app.get_library()
    by_key = {}
    for g in lib["groups"]:
        for w in g["works"]:
            by_key[f"{g['name']}/{w['name']}"] = (g, w)
    out = []
    for k in keys:
        hit = by_key.get(k)
        if not hit:
            continue
        g, w = hit
        out.append({"key": k, "title": w["name"], "sub": g["name"], "count": w["pages"],
                    "cover_group": g["name"], "cover_work": w["name"],
                    "cover_ver": w.get("ver", ""),
                    "personals": meta.authors_of(k),
                    "originals": meta.originals_of(k)})
    return out


def list_circles(keys):
    """社团级喜爱卡片：社团名 → 作品数 + 封面（public_group 同源，封面=画师页口径）。"""
    import app
    by = {g["name"]: g for g in app.get_library()["groups"]}
    out = []
    for k in keys:
        g = by.get(k)
        if not g:
            continue
        pg = app.public_group(g)
        out.append({"key": k, "title": pg["name"], "sub": "社团", "count": pg["workCount"],
                    "cover_group": pg.get("coverGroup") or pg["name"],
                    "cover_work": pg.get("coverWork"),
                    "cover_ver": pg.get("coverVer", "")})
    return out


def list_originals(keys):
    """同人级喜爱卡片：分区名 → 作品数 + 最大作品封面（/api/originals 同源）。"""
    import app
    names = set(keys)
    out = []
    for z in meta.originals_all():
        if z["name"] in names:
            out.append({"key": z["name"], "title": z["name"], "sub": "同人分区",
                        "count": z["works"],
                        "cover_group": z.get("cover_group"),
                        "cover_work": z.get("cover_work"),
                        "cover_ver": (f"{z.get('cover_mtime', 0)}-{z.get('cover_pages', 0)}"
                                      if z.get("cover_mtime") else "")})
    return out


def list_artists(keys):
    """画师级喜爱卡片：/api/follows 同源（作品数 + 新作品数 + 封面），新作品多在前。"""
    import app
    cover_by = {a["name"]: a for a in meta.artists_all()}
    out = []
    for f in meta.follows_list():
        if keys and f["author"] not in keys:
            continue
        total, new_n = meta.works_count_by_author(f["author"], f["last_seen_at"])
        cov = cover_by.get(f["author"]) or {}
        rec = {"key": f["author"], "title": f["author"], "sub": "画师",
               "count": total, "new": new_n,
               "cover_group": cov.get("cover_group"),
               "cover_work": cov.get("cover_work"),
               "cover_ver": (f"{cov.get('cover_mtime', 0)}-{cov.get('cover_pages', 0)}"
                             if cov.get("cover_mtime") else "")}
        app._apply_artist_cover(rec, f["author"])
        out.append(rec)
    out.sort(key=lambda x: (-x.get("new", 0), -x["count"], x["title"]))
    return out


def fav_list(kind):
    """喜爱页卡片载荷（按层级分派）。返回 (items, total)。"""
    keys = fav_keys(kind)
    if kind == "work":
        items = list_works(keys)
    elif kind == "circle":
        items = list_circles(keys)
    elif kind == "original":
        items = list_originals(keys)
    elif kind == "artist":
        items = list_artists(set(keys))
    else:
        items = []
    return items, len(keys)
