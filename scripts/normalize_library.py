# -*- coding: utf-8 -*-
"""批量规范化作品文件名：默认只预览，`--apply` 才真改。

和 `migrate.py --normalize-names` 的区别：那个只 `os.rename` 文件，**不同步数据库**，
跑完 `works.key/path` 全部对不上——下次扫描会把整库当新作品重登，入库时间、
阅读进度、收藏、标签一起丢。这里走 `app._apply_rename(archive=False)`：
只改名、不归档移动，同时把 works 行与派生表迁到新 key。

    python scripts/normalize_library.py              # 预览（默认主库）
    python scripts/normalize_library.py --apply      # 真的改
    python scripts/normalize_library.py --root D:/index_outer --apply
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app                                                           # noqa: E402
import meta_store as meta                                            # noqa: E402


def _iter_works(root):
    """遍历 `社团/作品.zip`，产出 (社团名, 作品名)。跳过 `_` 开头的内部目录。"""
    for g in sorted(os.listdir(root)):
        d = os.path.join(root, g)
        if not os.path.isdir(d) or g.startswith("_"):
            continue
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(".zip"):
                yield g, f[:-4]


def build_plan(root):
    """[(社团, 原名, 新名)]——只收"确实要改"的。"""
    plan = []
    for g, base in _iter_works(root):
        norm = app.normalize_filename(base, "")
        if not norm or norm == base:
            continue
        safe = app._sanitize_full_name(norm + ".zip")
        new_base = os.path.splitext(safe)[0]
        if new_base and new_base != base:
            plan.append((g, base, new_base))
    return plan


def _report(plan, total, show_all=False):
    by_group = {}
    for g, _b, _n in plan:
        by_group[g] = by_group.get(g, 0) + 1
    print("共 %d 部作品，其中 %d 部与规范名不一致（%.1f%%），涉及 %d 个社团"
          % (total, len(plan), len(plan) * 100.0 / max(1, total), len(by_group)))
    limit = len(plan) if show_all else 20
    print("\n前 %d 条对照：" % limit)
    for g, base, new in plan[:limit]:
        print("  [%s]" % g)
        print("    原:", base[:100])
        print("    规:", new[:100])
    if len(plan) > limit:
        print("  …（其余 %d 条省略，加 --show-all 全看）" % (len(plan) - limit))
    print("\n名称变化最多的社团：")
    for g, n in sorted(by_group.items(), key=lambda kv: -kv[1])[:10]:
        print("  %-36s %d 部" % (g[:36], n))


def _db_group_of(path):
    """磁盘目录名 → works.group_name。合作社团的目录叫 `A,B`，但 DB 里 group_name 只记
    第一个成员（`A`），按目录名去 `find_work` 必然找不到（首轮踩过，7 部全部卡在这里）。"""
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT group_name FROM works WHERE path = ? COLLATE NOCASE",
                        (path,)).fetchone()
    return str(row[0]) if row else ""


def _apply(plan, root):
    """逐部改名（走 `_apply_rename`，works 行连派生表一起迁）。返回 (ok, failed)。"""
    done, failed = 0, []
    for g, base, new in plan:
        gname = _db_group_of(os.path.join(root, g, base + ".zip")) or g
        w = app.find_work(gname, base)
        if not w:
            failed.append("%s/%s：索引里找不到" % (g, base))
            continue
        try:
            ok, msg = app._apply_rename(w, new + ".zip", group_hint=g, archive=False)
        except Exception as e:                                       # noqa: BLE001
            failed.append("%s/%s：%s" % (g, base, str(e)[:60]))
            continue
        if ok:
            done += 1
        else:
            failed.append("%s/%s：%s" % (g, base, msg))
    return done, failed


def main():
    ap = argparse.ArgumentParser(description="批量规范化作品文件名（同步数据库）")
    ap.add_argument("--root", default=None, help="库根目录（默认 app.CFG['root'] 主库）")
    ap.add_argument("--apply", action="store_true", help="真的改名（默认只预览）")
    ap.add_argument("--show-all", action="store_true", help="预览时列出全部条目")
    a = ap.parse_args()

    root = a.root or app.CFG.get("root")
    if not root or not os.path.isdir(root):
        print("库根目录不存在：%s" % root)
        return 2
    if a.root:
        # 外部库没有 works 行，`_apply_rename` 无从下手——那只给主库用
        print("外部库请用面板「规范化整社团」（/api/extlib/normalize），本脚本只处理主库。")
        return 2

    total = sum(1 for _g, _b in _iter_works(root))
    plan = build_plan(root)
    if not plan:
        print("全部 %d 部作品都已是规范名。" % total)
        return 0
    _report(plan, total, a.show_all)
    if not a.apply:
        print("\n[预览] 加 --apply 才会真的改名。")
        return 0

    print("\n开始改名（共 %d 部）…" % len(plan), flush=True)
    done, failed = _apply(plan, root)
    print("完成：%d 部已规范化，%d 部失败。" % (done, len(failed)))
    for f in failed[:20]:
        print("  ", f)
    try:
        app._lib_touch()
    except Exception:                                                # noqa: BLE001
        app.log.exception("规范化后刷新索引失败")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
