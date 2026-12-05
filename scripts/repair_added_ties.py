# -*- coding: utf-8 -*-
"""scripts/repair_added_ties.py —— 把「同一秒入库」的并列时间戳拆开。

**为什么需要**：`added_at` 是排序键。一批作品若全落在同一秒（批量导入 / 一次扫描
发现多部），「最近入库」就退化成名称补位——用户看到的顺序与他操作时看到的顺序
毫无关系。3.8.4 修了「从外部库导入」那条写入口，3.9.7 才把**扫描写入口**
（`services/db_sync._scan_sync_works`）也接上顺延；但**已经写进库的历史数据**
不会自己变，得跑一次这个脚本。

拆分规则（可重复执行，幂等）：同一秒的组按 `key` 字典序排，**第一条保留原时间**，
其余依次 +1 秒，遇到已被别的组占用的秒就继续往后找——所以不会把两组合并成一组，
也不会让任何一部作品的时间提前（只往后挪）。

用法：
    python scripts/repair_added_ties.py              # 只列出，不改
    python scripts/repair_added_ties.py --apply      # 写库（先自动快照）
    python scripts/repair_added_ties.py --since-days 0 --apply   # 历史并列也一起拆

`--since-days`（默认 30）只处理"最近这批"：老数据的并列是历史遗留（首建回填把
同一批下载的 mtime 写成同一秒），那时用户早就习惯了这个次序，动它收益小、噪音大。
"""
import argparse
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import meta_store as meta            # noqa: E402
from services import meta_backup     # noqa: E402


def plan(c, since=0):
    """返回 [(key, 旧时间, 新时间)] 与「受影响的组数」。

    `since` 是时间下界（0 = 全库）。注意**占用集合仍取全库**：只处理最近这批，
    也不能把新时间挪到某条老记录头上。
    """
    rows = c.execute("SELECT key, added_at FROM works WHERE IFNULL(added_at,0) > 0"
                     " ORDER BY added_at, key").fetchall()
    taken = {int(r[1]) for r in rows}
    groups = defaultdict(list)
    for key, at in rows:
        groups[int(at)].append(key)
    out = []
    hits = 0
    for at in sorted(groups):
        keys = sorted(groups[at])
        if len(keys) < 2:
            continue
        if at < since:
            continue
        hits += 1
        cur = at
        for key in keys[1:]:
            cur += 1
            while cur in taken:
                cur += 1
            taken.add(cur)
            out.append((key, at, cur))
    return out, hits


def apply(c, changes):
    """写 works.added_at，并把 arrivals 里对应事件的时间一起挪（社团排序也读它）。

    **`arrivals.work` 存的是完整 key**（`circle + "/" + 作品名`），不是作品名——
    按作品名去 UPDATE 会静默改 0 行，脏数据留在事件表里，体检报 G4
    「记账落后于 DB（新作品没顶上）」，而 works 那边看是对的。
    """
    for key, _old, new in changes:
        c.execute("UPDATE works SET added_at=? WHERE key=?", (new, key))
    c.commit()
    return sync_arrivals(c)


def sync_arrivals(c):
    """把**落后**的事件时间对齐到 works（只补，不提前）。

    事件表的常规写法是 `at=MIN(...)`（只往更早修正，防"洗版把社团顶上去"）。但本
    脚本顺延的是**同一件事**的时间，不是新事件，镜像跟不上就会让社团记账与 DB 打架。
    这里只补"arrivals.at < works.added_at"的行——时间相同或更早的行一个都不碰。
    """
    cur = c.execute(
        "UPDATE arrivals SET at=(SELECT w.added_at FROM works w WHERE w.key=arrivals.work)"
        " WHERE EXISTS (SELECT 1 FROM works w WHERE w.key=arrivals.work"
        "               AND w.added_at > arrivals.at)")
    c.commit()
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


def main():
    ap = argparse.ArgumentParser(description="拆开同一秒入库的 added_at 并列")
    ap.add_argument("--apply", action="store_true", help="真的写库（默认只列出）")
    ap.add_argument("--since-days", type=int, default=30,
                    help="只处理最近 N 天（0 = 全库历史）")
    ap.add_argument("--sync-arrivals", action="store_true",
                    help="只把落后的事件时间对齐到 works（不改 added_at）")
    args = ap.parse_args()
    since = 0 if args.since_days <= 0 else int(time.time()) - args.since_days * 86400
    with meta._LOCK:
        c = meta._connect()
        if args.sync_arrivals:
            n = sync_arrivals(c)
            print("事件表对齐：%d 行从 works 追上" % n)
            return 0
        changes, groups = plan(c, since)
        if not changes:
            print("没有同秒并列（范围：%s；库内 %d 部作品）"
                  % ("全库" if not since else "最近 %d 天" % args.since_days,
                     c.execute("SELECT COUNT(*) FROM works WHERE IFNULL(added_at,0)>0").fetchone()[0]))
            return 0
        print("同秒并列 %d 组，需顺延 %d 部（范围：%s）"
              % (groups, len(changes), "全库" if not since else "最近 %d 天" % args.since_days))
        for key, old, new in changes[:20]:
            print("  %-52s %d → %d (+%d)" % (key[:50], old, new, new - old))
        if len(changes) > 20:
            print("  …其余 %d 部" % (len(changes) - 20))
        if not args.apply:
            print("（只列出。加 --apply 写库）")
            return 0
        name = meta_backup.snapshot("修复同秒入库并列", force=True)
        apply(c, changes)
        print("已写库：%d 部作品顺延；快照 %s" % (len(changes), name or "（失败，未回滚点）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
