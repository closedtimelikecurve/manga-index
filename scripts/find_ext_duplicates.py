# -*- coding: utf-8 -*-
"""scripts/find_ext_duplicates.py —— 跨库重复筛查：外部库 ↔ 主库（3.9.37）。

`scripts/find_duplicates.py` 只扫主库内部（页内容指纹），跨库那一半一直是盲区：
外部库里同一部作品往往带着**另一套标题**（中文｜日文、汉化组名位置不同、`_2` 后缀），
所以这里不再只认指纹，而是先按「同社团/同画师」把候选池收窄，再用**日文裸词条**
（`services.refmatch.search_term`）做同一部判定（`_same_work`：相似度 ≥ 0.90 且差异
片段不含中日文/数字——系列作正是靠这一条挡住的）。

判定链（每步都留残缺标记，不做猜测）：
  1. 收窄：外库 zip 的 目录名 / circle / bare / personal 命中主库 circles|works.circle|bare
     或 work_authors → 候选池（空池 = 两库无共同社团画师，直接不进比对）；
  2. 裸词条：两侧都取 `search_term`，再剥掉尾部版本后缀（`_2`、`-2`、`(2)`），
     否则 `…[DL版]_2` 这种名字会被长度惩罚拖到阈值以下；
  3. 同一部：`refmatch._same_work` 硬判定，得分 ≥ `REVIEW` 但被拒的进「待人工复核」；
  4. 内容比对：确认项再读两侧 zip 中央目录指纹，区分「同一份文件」与「同一部作品的两个版本」。

默认只报告；`--apply` 才删**外部库那一份**（主库始终保留），写 `_rescue/` 清单 +
`_logs/delete_audit.log` 审计，与面板删除同一条路。

用法：
    python scripts/find_ext_duplicates.py                    # 只报告
    python scripts/find_ext_duplicates.py --json out.json    # 报告落盘位置
    python scripts/find_ext_duplicates.py --apply            # 真删（外部库那份）
    python scripts/find_ext_duplicates.py --apply --bytes-only   # 只删字节完全相同的
"""
import argparse
import collections
import json
import os
import re
import sys
import time
import zipfile

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

import djc_parse as _dp                                              # noqa: E402
from services import refmatch as _rm                                 # noqa: E402

sys.path.insert(0, os.path.join(APP_DIR, "scripts"))
import find_duplicates as _fd                                        # noqa: E402,E501

DB = os.path.join(APP_DIR, "meta.db")
CONFIG = os.path.join(APP_DIR, "config.json")
DEFAULT_EXT = "D:/index_outer"
REPORT = os.path.join(APP_DIR, "_state", "ext_dup_report.json")
RESCUE_DIR = os.path.join(APP_DIR, "_rescue")

REVIEW = 0.85          # 进「待人工复核」的相似度下限（低于它的不进报告，太吵）
# 尾部版本后缀：`…[DL版]_2` / `…-3` / `…(2)`。不去掉会把同一部误判成两部；
# 只吃"分隔符 + 数字"，`ももかよいつま1` 这种系列号不动（那是作品的正文）。
_VER_SUFFIX = re.compile(r"(?:[_－-]\d+|[（(]\d+[)）])\s*$")


def ext_root():
    """外部库根：优先 config.json 的 extlib_root，与面板同口径。"""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            root = (json.load(f) or {}).get("extlib_root")
    except (OSError, ValueError):
        root = None
    return str(root or DEFAULT_EXT).replace("\\", "/").rstrip("/")


def bare_term(name):
    """日文裸词条（外库/主库同一把尺子）：search_term + 剥尾部版本后缀。"""
    name = _rm.search_term(name)
    for _ in range(2):                      # `… (2)_3` 这类叠了两层
        cut = _VER_SUFFIX.sub("", name).strip()
        if cut == name:
            break
        name = cut
    return name


# ---------------------------------------------------------------- 主库侧

def load_main(db=DB):
    """返回 (works, authors)：works 是记录列表，authors 是 key -> [画师]。"""
    import sqlite3
    uri = "file:%s?mode=ro" % db.replace("\\", "/")
    con = sqlite3.connect(uri, uri=True, timeout=30)
    try:
        works = [{"key": r[0], "name": r[1] or "", "circle": r[2] or "",
                  "bare": r[3] or "", "path": r[4] or "", "pages": r[5] or 0,
                  "kind": r[6] or ""}
                 for r in con.execute(
                     "SELECT key, name, circle, bare, path, pages, kind FROM works")]
        authors = collections.defaultdict(list)
        for key, author in con.execute("SELECT key, author FROM work_authors"):
            if author:
                authors[key].append(author)
    finally:
        con.close()
    return works, authors


def build_indexes(works, authors):
    """三张归一索引：社团键 / 裸词条键 / 画师键 → 主库记录。"""
    by_circle, by_bare, by_author = {}, {}, {}
    for w in works:
        for field, idx in ((w["circle"], by_circle), (w["bare"], by_bare)):
            k = _dp._norm_key(field)
            if k:
                idx.setdefault(k, []).append(w)
        for author in authors.get(w["key"], ()):
            k = _dp._norm_key(author)
            if k:
                by_author.setdefault(k, []).append(w)
    return by_circle, by_bare, by_author


def candidates(fields, indexes):
    """按外库词条取候选池（去重后按 key 保序）。空池 = 两库没有共同社团/画师。"""
    by_circle, by_bare, by_author = indexes
    pool, hit = {}, []
    for label, value in fields:
        k = _dp._norm_key(value)
        if not k:
            continue
        for idx, tag in ((by_circle, "社"), (by_bare, "裸"), (by_author, "画")):
            for w in idx.get(k, ()):
                pool.setdefault(w["key"], w)
                if tag not in hit:
                    hit.append(tag)
    return list(pool.values()), "".join(sorted(set(hit)))


# ---------------------------------------------------------------- 外库侧

def iter_ext(root):
    """(社团目录, 文件名, 绝对路径)：只认社团子目录下的压缩包，与面板同口径。"""
    for group in sorted(os.listdir(root)):
        gdir = os.path.join(root, group)
        if group.startswith(("_", ".")) or not os.path.isdir(gdir):
            continue
        for name in sorted(os.listdir(gdir)):
            path = os.path.join(gdir, name)
            if os.path.isfile(path) and name.lower().endswith(".zip"):
                yield group, name, path


def zip_fp(path):
    """(指纹, 页数)：直接借 `find_duplicates.zip_fingerprint`——两边同一口径，
    报告才能跟同库去重（`_state/_dup_report.json`）对得上。"""
    try:
        return _fd.zip_fingerprint(path)
    except (OSError, zipfile.BadZipFile):
        return "", 0


def _short_ok(term, cand, hit):
    """短标题能否放行（`_too_generic` 在这条链路上要开一扇门）。

    `_too_generic` 是给**站点搜索**设的闸：那边没有社团/画师可以交叉印证，
    `OMAKEBON` 这种通用词只能靠长度挡。这里候选池已经由同社团/同画师收窄过，
    短标题恰恰是最典型的重复（`色ハ毒`、`桃しっこ娘`、`伊ダ落`——跨库两版只差个
    汉化组），一律挡住等于把最容易命中的那批全漏掉。
    放行条件三条同时成立：池子来自共同社团或画师（不是"仅裸词条"蹭进来的）、
    两侧裸词条归一后**完全相等**、且 `_same_work` 已经过了（调用点在它之后）。
    """
    if "社" not in hit and "画" not in hit:
        return False
    return _rm._norm(term) == _rm._norm(cand)


def _pool_source(group, name, main_idx):
    """这部外库作品靠什么进的候选池（社/裸/画），只用于报告里的收窄统计。"""
    base = _VER_SUFFIX.sub("", os.path.splitext(name)[0])
    parsed = _dp.analyze_filename(base)
    _pool, hit = candidates([("dir", group), ("circle", parsed.get("circle") or ""),
                             ("bare", parsed.get("bare") or ""),
                             ("personal", parsed.get("personal") or "")], main_idx)
    return hit


def compare(group, name, path, main_idx, main_fp_cache):
    """一部外库作品 ↔ 主库候选池。返回 (确认命中, 待复核, 候选数)。"""
    base = _VER_SUFFIX.sub("", os.path.splitext(name)[0])
    parsed = _dp.analyze_filename(base)
    fields = [("dir", group), ("circle", parsed.get("circle") or ""),
              ("bare", parsed.get("bare") or ""), ("personal", parsed.get("personal") or "")]
    pool, hit = candidates(fields, main_idx)
    if not pool:
        return [], [], 0
    term = bare_term(name)
    short = _rm._too_generic(term)
    hits, review = [], []
    for w in pool:
        cand = bare_term(w["name"])
        if short and not _short_ok(term, cand, hit):
            continue
        score = _rm.similarity(term, cand)
        if score < REVIEW:
            continue
        rec = {"ext_group": group, "ext_name": name, "ext_path": path.replace("\\", "/"),
               "main_path": w["path"].replace("\\", "/"), "main_circle": w["circle"],
               "main_name": w["name"], "term": term, "cand": cand,
               "score": round(score, 3), "hit": hit, "short": bool(short),
               "main_pages": w["pages"]}
        if _rm._same_work(term, cand):
            rec["fp"] = main_fp_cache(w)
            hits.append(rec)
        else:
            review.append(rec)
    return hits, review, len(pool)


def make_fp_cache():
    """主库侧指纹：只在需要时算一次（确认项很少，别为全库付这价）。"""
    cache = {}

    def get(w):
        key = w["path"]
        if key not in cache:
            fp, pages = _fd.fingerprint(w)
            cache[key] = {"fp": fp, "pages": pages}
        return cache[key]

    return get


def settle(hits):
    """给确认项补「内容是否相同」：外库 zip 指纹 vs 主库 zip 指纹。"""
    for rec in hits:
        ext_fp, ext_pages = zip_fp(rec["ext_path"])
        main = rec.get("fp") or {}
        rec["ext_pages"] = ext_pages
        rec["same_bytes"] = bool(ext_fp) and ext_fp == main.get("fp")
        rec["keeper"] = rec["main_path"]
    return hits


# ---------------------------------------------------------------- 报告与删除

def report(hits, review, stats):
    print("收窄：外库 zip %d 部 ｜ 候选池非空 %d 部（%s）｜ 池内平均 %.1f 部"
          % (stats["scanned"], stats["pooled"],
             "同社团 %d / 同画师 %d / 仅裸词条 %d"
             % (stats["by_circle"], stats["by_author"], stats["by_bare_only"]),
             stats["avg_pool"]))
    same = [r for r in hits if r.get("same_bytes")]
    print("确认重复 %d 部（其中内容指纹完全相同 %d 部，同作品不同版本 %d 部）"
          % (len(hits), len(same), len(hits) - len(same)))
    for rec in sorted(hits, key=lambda r: -r["score"]):
        print("\n  ★ %.3f  %s  %s" % (rec["score"], "内容相同" if rec["same_bytes"] else "版本不同",
                                      "命中=%s" % rec["hit"]))
        print("    外库: %s/%s" % (rec["ext_group"], rec["ext_name"][:92]))
        print("    主库: %s" % rec["main_path"][-92:])
        print("    裸词条: %s" % rec["term"][:70])
        print("    页数: 外 %s / 主 %s" % (rec["ext_pages"], rec["main_pages"]))
    if review:
        print("\n待人工复核 %d 条（相似度 ≥ %.2f 但被系列作守卫拒掉）：" % (len(review), REVIEW))
        for rec in sorted(review, key=lambda r: -r["score"])[:20]:
            print("  ? %.3f  %s\n        ↳ %s" % (rec["score"], rec["ext_name"][:86],
                                                 rec["cand"][:60]))


def save_json(hits, review, stats, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "stats": stats,
                   "confirmed": hits, "review": review}, f, ensure_ascii=False, indent=1)
    return path


def apply(hits, dry=False, bytes_only=False):
    """删外部库那一份。返回 (删除数, 释放字节, 清单路径)。"""
    from services.delete_audit import record as audit_record
    victims = [r for r in hits if r.get("same_bytes") or not bytes_only]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    manifest = {"op": "跨库重复清理", "at": stamp, "items": []}
    removed = freed = 0
    for rec in victims:
        path = rec["ext_path"]
        if not os.path.isfile(path):
            continue
        item = {"victim": path, "keeper": rec["keeper"], "score": rec["score"],
                "same_bytes": rec["same_bytes"], "bytes": _size(path)}
        if not dry:
            try:
                os.unlink(path)
                item["ok"] = True
                removed += 1
                freed += item["bytes"]
            except OSError as e:
                item["ok"], item["error"] = False, str(e)
            if item.get("ok"):
                item["pruned"] = _prune_dir(path)
            audit_record(path, {"kind": "file", "files": 1, "size": item["bytes"]},
                         bool(item.get("ok")))
        manifest["items"].append(item)
    if dry:
        return 0, 0, ""
    os.makedirs(RESCUE_DIR, exist_ok=True)
    out = os.path.join(RESCUE_DIR, "跨库重复清理-%s.json" % stamp)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    return removed, freed, out


def _prune_dir(path):
    """删空的社团目录（外库的目录名就是社团名，删空后留个空壳会在面板里显幽灵社团）。"""
    d = os.path.dirname(path)
    try:
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            return True
    except OSError:
        pass
    return False


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def scan(root=None, db=DB):
    """全流程：返回 (确认项, 待复核, 统计)。纯读，不写盘。"""
    root = root or ext_root()
    if not os.path.isdir(root):
        raise SystemExit("外部库不存在：%s" % root)
    works, authors = load_main(db)
    main_idx = build_indexes(works, authors)
    fp_cache = make_fp_cache()
    hits, review = [], []
    stats = {"scanned": 0, "pooled": 0, "by_circle": 0, "by_author": 0,
             "by_bare_only": 0, "avg_pool": 0.0, "root": root, "db": db}
    pools, sources = 0, []
    for group, name, path in iter_ext(root):
        stats["scanned"] += 1
        h, r, n = compare(group, name, path, main_idx, fp_cache)
        if n:
            stats["pooled"] += 1
            pools += n
            sources.append(_pool_source(group, name, main_idx))
        hits += h
        review += r
    stats["avg_pool"] = round(pools / stats["pooled"], 1) if stats["pooled"] else 0.0
    for tag in sources:
        if "画" in tag:
            stats["by_author"] += 1
        elif "社" in tag or "裸" in tag:
            stats["by_circle"] += 1
        else:
            stats["by_bare_only"] += 1
    return settle(hits), review, stats


def main(argv=None):
    ap = argparse.ArgumentParser(description="外部库 ↔ 主库 重复筛查（默认只报告）")
    ap.add_argument("--apply", action="store_true", help="真删外部库那一份（写清单与审计）")
    ap.add_argument("--bytes-only", action="store_true", help="只删内容指纹完全相同的")
    ap.add_argument("--root", default=None, help="外部库根（默认读 config.json）")
    ap.add_argument("--db", default=DB, help="主库 meta.db 路径")
    ap.add_argument("--json", default=REPORT, help="报告落盘路径")
    ap.add_argument("--dry-run", action="store_true", help="与 --apply 同跑流程但不写盘")
    args = ap.parse_args(argv)
    hits, review, stats = scan(args.root, args.db)
    report(hits, review, stats)
    save_json(hits, review, stats, args.json)
    print("\n报告：%s" % args.json)
    if not args.apply:
        print("（只报告。要真删外部库那一份请加 --apply；保守起见可加 --bytes-only）")
        return 0
    removed, freed, out = apply(hits, dry=args.dry_run, bytes_only=args.bytes_only)
    if args.dry_run:
        print("（--dry-run：未删除）")
        return 0
    print("已删除 %d 份，释放 %.1f MB；清单 %s" % (removed, freed / 1048576.0, out))
    print("接着跑：python scripts/audit_library.py --root %s" % stats["root"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
