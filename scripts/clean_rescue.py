# -*- coding: utf-8 -*-
"""换源备份（`_app/_rescue`）清理：默认只预览，`--apply` 才真删。

换源替换时旧包会被搬进 `_rescue/extlib-replace-<时间>/` 兜底，但没有任何回收机制，
反复换源就会一路涨（2026-11-20 现场：4 批 142 MB）。保留策略见 `services/rescue.py`：
按天数 + 批次数双闸，挂在延后替换队列上的批次不删。

    python scripts/clean_rescue.py                  # 预览
    python scripts/clean_rescue.py --apply          # 按策略清
    python scripts/clean_rescue.py --all --apply    # 全清（不留后悔药）
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import rescue                                          # noqa: E402


def _mb(n):
    return "%.1f MB" % (n / 1048576.0)


def main():
    ap = argparse.ArgumentParser(description="清理换源备份目录 _rescue")
    ap.add_argument("--apply", action="store_true", help="真的删除（默认只预览）")
    ap.add_argument("--days", type=int, default=rescue.KEEP_DAYS, help="保留最近多少天")
    ap.add_argument("--batches", type=int, default=rescue.KEEP_BATCHES, help="最多保留几个批次")
    ap.add_argument("--all", action="store_true", help="无视保留策略，全清")
    a = ap.parse_args()

    rows = rescue.batches()
    if not rows:
        print("备份目录是空的：%s" % rescue.root())
        return 0
    total = sum(r[2] for r in rows)
    print("备份目录：%s" % rescue.root())
    print("共 %d 个批次，%.1f MB" % (len(rows), total / 1048576.0))
    for p, mtime, size in rows:
        print("  %-34s %-18s %s"
              % (os.path.basename(p), time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                 _mb(size)))

    days = -1 if a.all else a.days
    keep = 0 if a.all else a.batches
    res = rescue.sweep(keep_days=days, keep_batches=keep, dry_run=not a.apply)
    print()
    if res["skipped"]:
        print("跳过 %d 个批次（还挂在延后替换队列上）：" % len(res["skipped"]))
        for p in res["skipped"]:
            print("  ", os.path.basename(p))
    if not res["removed"]:
        print("按当前策略没有需要清理的批次。")
        return 0
    verb = "已删除" if a.apply else "将删除"
    print("%s %d 个批次，共 %s" % (verb, len(res["removed"]), _mb(res["freed"])))
    for p in res["removed"]:
        print("  ", os.path.basename(p))
    if not a.apply:
        print("\n[预览] 加 --apply 才会真的删。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
