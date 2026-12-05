# -*- coding: utf-8 -*-
"""scripts/deref_watermark.py —— 主库「含水印」作品换源：找无水印的汉化版替换原包。

为什么需要"逐个候选试"：同名作品的搜索结果里，带水印的和干净的是**混在一起**的。
实测同一部 `その着せ替え人形はHをする3` 的 4 个候选：
  * 28 页 / 13.3 MB（空気系☆漢化）→ **无水印**，可换；
  * 26 页 / 15.2 MB（[DL版]）    → 无水印，但是日文原版，不是汉化版；
  * 另外两个同页数候选            → 下载超时/带水印。
所以只看第一个候选必然误判——要下载、验水印、验语种，全过才换。

判据（任一不过就换下一个候选）：
  * 新包**检测不到水印**（services.watermark，页底 10% OCR）；
  * 标题带汉化标记（汉化/漢化/翻訳/中文…）——用户要的是"无水印**汉化版**"；
  * 页数不少于原包（缺页不换）；
  * 分辨率不降低、像素相同且体积更小也不换（防换到重采样糊图）。

跳过 jmcomic：水印本身就是它加的，从那儿下回来必然带水印，白白浪费下载时间。

原包一律进 `_rescue/wm-deref-<时间>/`，替换后同步 works 的 pages/size/mtime。
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from services import extlib_refetch as ref                    # noqa: E402
from services import watermark as wm                          # noqa: E402

STATE = os.path.join(APP_DIR, "_state", "watermark.json")
DB = os.path.join(APP_DIR, "meta.db")
REPORT = os.path.join(APP_DIR, "_state", "wm_deref.json")
SKIP_SITES = {"jmcomic"}          # 水印源头，换它等于没换
MAX_TRY = 3                       # 每部最多试几个候选
HAN = re.compile(r"汉化|漢化|翻訳|翻译|中文|chinese|汉化组|漢化組", re.I)


def _db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def targets():
    """主库里检出含水印的作品（顺序稳定，便于断点续跑时对上号）。

    已经换过的不再重复处理：脚本每跑完一部就写 `_state/wm_deref.json`，
    重跑时会跳过里面 ok 的（否则换干净了还会被再下一次）。
    """
    data = json.load(open(STATE, encoding="utf-8"))
    done = set()
    if os.path.exists(REPORT):
        try:
            for r in json.load(open(REPORT, encoding="utf-8")):
                if r.get("ok"):
                    done.add((r.get("group"), r.get("work")))
        except (OSError, ValueError):
            pass
    root = os.path.normcase(os.path.abspath("D:/<文库根>")) + os.sep
    keys = sorted(k for k in data["items"] if k.startswith(root))
    c = _db()
    out = []
    for p in keys:
        r = c.execute("select key, group_name, name, pages, size from works"
                      " where lower(replace(path,'/','\\'))=?", (p,)).fetchone()
        if r and os.path.exists(p) and (r["group_name"], r["name"]) not in done:
            out.append({"path": p, "key": r["key"], "group": r["group_name"],
                        "work": r["name"], "pages": r["pages"] or 0,
                        "size": r["size"] or os.path.getsize(p)})
    c.close()
    return out


def is_hanhua(title):
    """候选标题是否汉化版（日文原版/DL版不算——用户要的是汉化）。"""
    return bool(HAN.search(str(title or "")))


_RESCUE = None


def rescue_dir():
    """本次运行共用一个备份目录（按启动时刻命名，便于整批回滚）。"""
    global _RESCUE
    if _RESCUE is None:
        _RESCUE = os.path.join(APP_DIR, "_rescue",
                               "wm-deref-" + time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(_RESCUE, exist_ok=True)
    return _RESCUE


def _swap(it, new, pages):
    """原包进 _rescue，新包占位，同步 works。返回备份路径。"""
    bak = os.path.join(rescue_dir(), os.path.basename(it["path"]))
    shutil.move(it["path"], bak)
    try:
        shutil.move(new, it["path"])
    except Exception:
        shutil.move(bak, it["path"])          # 回滚
        raise
    size = os.path.getsize(it["path"])
    c = _db()
    c.execute("update works set pages=?, size=?, mtime=? where key=?",
              (pages, size, int(os.path.getmtime(it["path"])), it["key"]))
    c.commit()
    c.close()
    # 新包刚验过无水印 → 同步把结果表里那一条摘掉，卡片角标立刻消失。
    # 这里**不能用 wm.submit()**：异步 worker 是 daemon 线程，脚本跑完进程就退，
    # 排在队里的检测根本没机会跑；而"新包干净"这条事实本文已经验过了。
    wm.forget(it["path"])
    return bak


def _check(it, got):
    """(合格?, 说明)。先判质量（本地，快），再验水印（OCR，慢一点）。

    **页数必须不少于原包**：3.9.3 按用户要求把 `_verify` 的页数限制取消了（人工换源
    时"少几页"可能是拆卷，由人拍板），但这里是**自动批量**——少页等于悄悄丢内容，
    所以在这一层把它拦回来。
    """
    pages, size = ref._zip_stat(got)
    if not pages:
        return False, "包读不出页"
    if pages < it["pages"]:
        return False, "新包 %d 页，少于原包 %d 页" % (pages, it["pages"])
    ok, note, _hard = ref._verify(it["pages"], it["size"], ref._dims(it["path"]), got)
    if not ok:
        return False, note
    kind, text = wm.probe_zip(got)
    if kind:
        return False, "新源仍带水印（%s %s）" % (kind, text[:16])
    return True, note


def try_one(it, apply_it):
    """一部作品：搜候选 → 逐个下载验 → 换。返回结果 dict。"""
    term = ref.search_term(it["work"])
    cands = [c for c in ref._collect(term, it["group"], list(ref._SITE_ORDER))
             if c["site"] not in SKIP_SITES and is_hanhua(c["title"])]
    res = {"group": it["group"], "work": it["work"], "term": term,
           "pages": it["pages"], "size": it["size"], "tried": [], "ok": False}
    if not cands:
        res["msg"] = "没有可用的汉化候选"
        return res
    for c in cands[:MAX_TRY]:
        got, err = ref._download(c)
        if not got:
            res["tried"].append({"site": c["site"], "aid": c["aid"], "why": err})
            continue
        good, why = _check(it, got)
        res["tried"].append({"site": c["site"], "aid": c["aid"], "why": why,
                             "pages": ref._zip_stat(got)[0]})
        if not good:
            try:
                os.remove(got)
            except OSError:
                pass
            continue
        res.update({"ok": True, "site": c["site"], "aid": c["aid"],
                    "note": why, "newPages": ref._zip_stat(got)[0],
                    "newSize": os.path.getsize(got)})
        if apply_it:
            res["backup"] = _swap(it, got, res["newPages"])
        else:
            try:
                os.remove(got)
            except OSError:
                pass
        return res
    res["msg"] = "试了 %d 个候选，都不合格" % len(res["tried"])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只下载验证、不替换")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 部")
    ap.add_argument("--only", default="", help="只跑社团名包含该串的作品")
    a = ap.parse_args()

    items = targets()
    if a.only:
        items = [x for x in items if a.only in x["group"]]
    if a.limit:
        items = items[:a.limit]
    print("待处理 %d 部（%s）" % (len(items), "仅验证" if a.dry_run else "验证并替换"), flush=True)

    out, t0 = [], time.time()
    for i, it in enumerate(items, 1):
        print("\n[%d/%d] %s / %s" % (i, len(items), it["group"], it["work"][:40]), flush=True)
        try:
            r = try_one(it, not a.dry_run)
        except Exception as e:                                # noqa: BLE001
            r = {"group": it["group"], "work": it["work"], "ok": False,
                 "msg": "异常 %s %s" % (type(e).__name__, str(e)[:60])}
        out.append(r)
        print("    → %s" % ("已替换(%s aid=%s) %s" % (r.get("site"), r.get("aid"), r.get("note"))
                            if r["ok"] else r.get("msg")), flush=True)
        json.dump(out, open(REPORT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    ok = sum(1 for r in out if r["ok"])
    print("\n==== 完成：%d 部中换成 %d 部，用时 %.0f 分钟 ====" % (
        len(out), ok, (time.time() - t0) / 60), flush=True)
    print("明细: %s" % REPORT, flush=True)


if __name__ == "__main__":
    main()
