# -*- coding: utf-8 -*-
"""scripts/repair_replace_added.py —— 把「换源替换」误盖掉的入库时间还原。

**症状**（用户 2026-11-14 报障「源文件替换不能被算入入库排序」）：换源替换过几部之后，
那几部所在的社团集体跑到「最近入库」最前面，而它们本来排得很后。

**成因**：替换保留了原路径，但盘上文件名的**大小写写法**变了（`(C107)` → `(c107)`、
`[BLVEFO9 …]` → `[blvefo9 …]`、`@MTコミック` → `@mtコミック`）。Windows 文件系统不区分
大小写，SQLite 的 `path = ?` 却区分，于是扫描认领落空、把这几部当"新作品"INSERT，
`added_at` 被盖成替换那一刻。`services/db_sync._adopt_work_path` 已改成 `COLLATE NOCASE`
（3.9.8），但**已经写坏的历史数据**要单独修。

**还原依据**：`arrivals` 里那条更早的事件还在——事件表「永不做删除」，认领失败只是让
新 key 多了一条"今天入库"的假事件，旧的那条仍留着。同社团 + 名字归一（去空白/连字符、
忽略大小写）相同 + at 更早，就能确定它是同一部作品。

用法：
    python scripts/repair_replace_added.py               # 只列出
    python scripts/repair_replace_added.py --apply       # 写库（先自动快照）
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import meta_store as meta            # noqa: E402
from services import meta_backup     # noqa: E402

_JUNK = re.compile(r"[\s_\-]+")


def _norm(s):
    """名字归一：去空白/下划线/连字符 + 小写。

    故意比 `meta_originals._loose` 更**严**（不做 NFKC 全半角折叠）：这里只用来确认
    "是不是同一部作品"，宁可漏认也不能把两部不同作品并成一条 —— 漏认的后果只是继续
    排错，误认会改错入库时间。
    """
    return _JUNK.sub("", str(s or "")).lower()


def plan(c, since):
    """返回 [(key, group, name, 现值, 还原值)]。"""
    out = []
    rows = c.execute(
        "SELECT key, group_name, name, added_at FROM works"
        " WHERE IFNULL(added_at,0) >= ? ORDER BY added_at DESC", (since,)).fetchall()
    for key, group, name, at in rows:
        want = _norm(name)
        if not want:
            continue
        olds = [r[1] for r in c.execute(
            "SELECT work, at FROM arrivals WHERE circle=? AND at < ?", (group, at))
            if _norm(str(r[0]).split("/", 1)[-1]) == want]
        if olds:
            out.append((key, group, name, int(at), int(min(olds))))
    return out


def apply(c, changes):
    """改 works.added_at，并把**这条作品自己**的事件时间一起拉回去。

    旧 key 那条更早的事件保留（它是原始事实），新的那条只是认领失败的产物——
    把它拉回旧值，社团的 `MAX(arrivals.at)` 才不会被它顶上去。
    """
    for key, _group, _name, _old, new in changes:
        c.execute("UPDATE works SET added_at=? WHERE key=?", (new, key))
        c.execute("UPDATE arrivals SET at=? WHERE work=?", (new, key))
    c.commit()


def main():
    ap = argparse.ArgumentParser(description="还原被换源替换误盖的入库时间")
    ap.add_argument("--apply", action="store_true", help="真的写库（默认只列出）")
    ap.add_argument("--since-days", type=int, default=30, help="只处理最近 N 天（0 = 全库）")
    args = ap.parse_args()
    since = 0 if args.since_days <= 0 else int(time.time()) - args.since_days * 86400
    with meta._LOCK:
        c = meta._connect()
        changes = plan(c, since)
        if not changes:
            print("没有需要还原的作品（范围：%s）"
                  % ("全库" if not since else "最近 %d 天" % args.since_days))
            return 0
        print("需要还原 %d 部（范围：%s）："
              % (len(changes), "全库" if not since else "最近 %d 天" % args.since_days))
        for key, group, name, old, new in changes:
            print("  %-16s %-46s %s → %s" % (
                group[:16], name[:46],
                time.strftime("%m-%d %H:%M", time.localtime(old)),
                time.strftime("%m-%d %H:%M", time.localtime(new))))
        if not args.apply:
            print("（只列出。加 --apply 写库）")
            return 0
        name = meta_backup.snapshot("还原被换源替换误盖的入库时间", force=True)
        apply(c, changes)
        print("已写库：%d 部还原；快照 %s" % (len(changes), name or "（失败，无回滚点）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
