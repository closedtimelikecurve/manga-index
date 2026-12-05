# -*- coding: utf-8 -*-
"""services/watermark_zone.py —— 「水印检测结论」⇄「含水印」同人分区标签的双向同步。

**为什么需要这个模块**：分区不是一份名单，而是 `work_tags` 里 `original='含水印'`
标签聚合出来的（见 `services/meta_originals.originals_all`）。而标签原本只有离线脚本
`scripts/wm_zone.py` 会写——在线换源（网页/APP「重新获取」）把带水印的包换成干净包后，
检测结论已经变成"干净"（`services/watermark._record` 删掉结果行、角标随之消失），
但标签还在，作品继续挂在分区里。用户看到的就是"换源去水印成功了，却没移出组外"
（2026-11-16 报障）。

**分工**：`services/watermark.py` 只管"这部带不带水印"，本模块只管"带 → 挂分区、
不带 → 摘分区"。检测有三个入口（扫描入库 / 导入 / 换源替换），它们最后都落在
`_record()`，所以同步点放在那里一处即可。

标签一改，分区页读的是索引里的标签，必须 `_lib_touch()` 让下一个请求重扫——
否则要等用户手动刷新才看到作品离开分区。
"""
import logging
import threading
import time

ZONE = "含水印"          # 与 services/watermark.ZONE 同值；import 失败时兜底用


def zone():
    """分区名（优先取检测模块的常量，避免两处各写一份）。"""
    try:
        from services import watermark
        return watermark.ZONE or ZONE
    except Exception:                                        # noqa: BLE001
        return ZONE


def key_of(path):
    """作品路径 → `works.key`；**不在主库**（外部库 / 收件箱 / 已删除）返回空串。

    `path` 用 `COLLATE NOCASE` 比：Windows 上同名不同大小写是同一个文件，
    而 works 里存的是扫描当时的写法。
    """
    p = str(path or "")
    if not p:
        return ""
    import meta_store as meta
    try:
        with meta._LOCK:
            c = meta._connect()
            row = c.execute("SELECT key FROM works WHERE path = ? COLLATE NOCASE",
                            (p,)).fetchone()
    except Exception as e:                                   # noqa: BLE001
        logging.getLogger("djc").info("水印分区：查作品 key 失败 %s", str(e)[:60])
        return ""
    return str(row[0]) if row else ""


def sync(path, hit):
    """按检测结论挂上 / 摘掉「含水印」标签。返回 `"added"` / `"removed"` / `""`（无变化）。"""
    z, key = zone(), key_of(path)
    if not z or not key:
        return ""
    import meta_store as meta
    if hit:
        act = "added" if meta.originals_add(z, [key]) else ""
    else:
        act = "removed" if meta.originals_drop_works(z, [key]) else ""
    if act:
        _log(act, key)
        refresh()
    return act


def drop(path):
    """明确知道这部已经换干净了（换源收尾时先摘，不等 OCR 重测）。

    与 `sync(path, False)` 的区别只在语义：这里是**乐观摘除**——摘掉之后后台仍会
    重测一次，万一新源照样带水印，`sync(path, True)` 会把标签挂回来（最多闪一下）。
    """
    return sync(path, False)


_THROTTLE = 3.0          # 秒：这一窗口内的多次标签改动合并成一次索引失效
_TH = {"at": 0.0, "timer": None, "dirty": False}


def refresh():
    """标签变了 → 让库索引失效（分区页读的是索引里的标签，不刷新要等手动下拉）。

    **必须节流**：每改一部作品的标签就 `_lib_touch()`，而 `_lib_touch` 会踢一轮全库
    重扫（几千部、几十秒）。扫描入库/换源重测一次连着改几十部标签，就是几十轮重扫
    首尾相接——表现正是"换源之后面板一直在扫、进分区数据反复跳"。
    single-flight 只保证不并发，挡不住"一轮接一轮"，所以在这里按窗口合并：
    第一次立即生效（换源收尾那次用户马上要进分区），窗口内的后续改动攒成一次补发。
    """
    now = time.time()
    if now - _TH["at"] >= _THROTTLE:
        _TH["at"] = now
        _kick_index()
        return
    _TH["dirty"] = True
    if _TH["timer"] is None:
        t = threading.Timer(max(0.1, _THROTTLE - (now - _TH["at"])), _flush)
        t.daemon = True
        _TH["timer"] = t
        t.start()


def _flush():
    """节流窗口结束：期间有改动就补一次索引失效。"""
    _TH["timer"] = None
    if not _TH["dirty"]:
        return
    _TH["dirty"] = False
    _TH["at"] = time.time()
    _kick_index()


def _kick_index():
    try:
        import app
        app._lib_touch()
    except Exception as e:                                   # noqa: BLE001
        logging.getLogger("djc").info("水印分区：索引刷新失败（下次扫描会补上）：%s",
                                      str(e)[:60])


def zone_works():
    """分区里的作品 `[(key, path)]`（`path` 用于重测 / 打开）。"""
    import meta_store as meta
    try:
        with meta._LOCK:
            c = meta._connect()
            rows = c.execute(
                "SELECT w.key, w.path FROM work_tags t JOIN works w ON w.key = t.key"
                " WHERE t.type='original' AND t.name=?", (zone(),)).fetchall()
    except Exception as e:                                   # noqa: BLE001
        logging.getLogger("djc").info("水印分区：读取分区作品失败 %s", str(e)[:60])
        return []
    return [(str(r[0]), str(r[1])) for r in rows]


def rescan_zone():
    """把分区里的作品**排队重测一次**；结论经 `watermark._record` 同步回标签。

    用途是补历史账：3.9.16 之前换源成功只摘角标、不摘标签，库里已经积累了一批
    "早就换干净、却还挂在分区里"的作品。标签只会在检测结论变化时被摘，所以
    重测一遍就是最准的修法（比拿文件 mtime 猜可靠）。返回排队部数。
    """
    from services import watermark
    paths = [p for _k, p in zone_works() if p]
    return watermark.submit(paths, "zone-rescan")


def _log(act, key):
    logging.getLogger("djc").info("水印分区：%s「%s」%s",
                                  "挂入" if act == "added" else "摘出", zone(), key[:60])
