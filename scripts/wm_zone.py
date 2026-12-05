# -*- coding: utf-8 -*-
"""scripts/wm_zone.py —— 给「仍带水印」的主库作品打 original 标签，聚成临时分区。

为什么要这一步：换源（`deref_watermark.py`）只能救回一部分——同名作品里带水印的
和干净的是混在一起的，AI 生成图集更是别处根本没有。换不掉的这些需要一个能被
一眼看到的地方，于是给它们挂一个 `original` 标签「含水印」，由 work_tags 聚合成
同人分区（与手建的"原作分区"同一个机制）。

**不写进 config 的 originals 词条库**：那份是"用户显式维护"的空分区名单，
写进去的话这批换干净之后分区还会空着不走；只靠标签聚合，作品清空即分区消失，
正好是"临时"的意思。

分区固定置顶不在这里做——`routes/originals.py` 的 api_originals 已按名字特判。
"""
import json
import os
import sqlite3
import sys

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from services import watermark as wm                          # noqa: E402
import meta_store as meta                                     # noqa: E402

STATE = os.path.join(APP_DIR, "_state", "watermark.json")
REPORT = os.path.join(APP_DIR, "_state", "wm_deref.json")
DB = os.path.join(APP_DIR, "meta.db")


def _done():
    """换源已经成功的 (社团, 作品)——这些不再是"含水印作品"。"""
    if not os.path.exists(REPORT):
        return set()
    try:
        return {(r.get("group"), r.get("work"))
                for r in json.load(open(REPORT, encoding="utf-8")) if r.get("ok")}
    except (OSError, ValueError):
        return set()


def _keys(paths):
    """path → works.key（打标签要用 key）。"""
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    out = {}
    for p in paths:
        r = c.execute("select key, group_name, name from works"
                      " where lower(replace(path,'/','\\'))=?", (p,)).fetchone()
        if r:
            out[p] = (r["key"], r["group_name"], r["name"])
    c.close()
    return out


def main():
    data = json.load(open(STATE, encoding="utf-8"))
    root = os.path.normcase(os.path.abspath("D:/<文库根>")) + os.sep
    hits = [k for k in sorted(data["items"]) if k.startswith(root)]
    done = _done()
    kmap = _keys(hits)

    keep, dropped = [], []
    for p in hits:
        info = kmap.get(p)
        if not info:
            continue
        if (info[1], info[2]) in done:
            dropped.append(info[2])
            continue
        # 复查一遍：换源后的文件可能已经不在这份清单里了（清单是换源前扫的）
        kind, _text = wm.probe_zip(p)
        if kind:
            keep.append(info)
        else:
            dropped.append(info[2])

    keys = [k[0] for k in keep]
    added = meta.originals_add(wm.ZONE, keys) if keys else 0
    # 换源换干净的那批必须**从分区里摘掉**：以前这里只 add 不 drop，标签一直挂着，
    # 于是"角标没了、作品还在「含水印」分区里"（3.9.16 用户报障的根因之一）。
    keep_keys = set(keys)
    gone = [info[0] for info in kmap.values() if info[0] not in keep_keys]
    removed = meta.originals_drop_works(wm.ZONE, gone) if gone else 0
    print("主库命中 %d 部 → 仍带水印 %d 部、已干净 %d 部" % (len(hits), len(keep), len(dropped)))
    print("「%s」分区：挂入 %d 部（新增标签行 %d）、摘出 %d 部（删除标签行 %d）"
          % (wm.ZONE, len(keep), added, len(gone), removed))
    for k in keep:
        print("  %-18s %s" % (k[1][:18], k[2][:52]))
    _drop_from_state(hits, {k[0] for k in keep}, kmap)


def _drop_from_state(hits, keep_keys, kmap):
    """把换干净的条目从结果表里去掉——否则卡片会一直挂着「含水印」角标。

    `watermark.load()` 按文件 mtime 缓存，写完下一轮请求就是新表。
    """
    keep_paths = {p for p, info in kmap.items() if info[0] in keep_keys}
    if len(keep_paths) == len(hits):
        return
    data = json.load(open(STATE, encoding="utf-8"))
    items = data.get("items") or {}
    for p in list(items):
        if p in hits and p not in keep_paths:
            items.pop(p, None)
    data["items"] = items
    data["hit"] = len(items)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, STATE)
    print("结果表已更新：移除 %d 条，剩 %d 条" % (len(hits) - len(keep_paths), len(items)))


if __name__ == "__main__":
    main()
