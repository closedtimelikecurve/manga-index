# -*- coding: utf-8 -*-
"""恢复被「搬目录」重置的入库时间（2026-11-11 事故善后）。

**事故**：作品从 `ますく堂` 目录归位到合作社团目录 `N7747,ますく堂` 后，key 与 path
同时变化，落库时两边都认不出是同一部（`services/db_sync.py::_adopt_work_path` 只比 path），
于是 INSERT 出一行"新作品"，`added_at` 被盖成扫描那一刻（11-11 19:16）。该社团首次出现，
「最近入库」的种子直接取到这个新时间 → 顶到首页最前。

代码侧已补同名认领（`_adopt_work_name`，含三条保守判据），本脚本只修**已经写坏的数据**：
把 `works.added_at` 改回历史值。历史值从 `backups/` 里的事故前备份取（那份仍是 09-06）。

**为什么不顺手重建「最近入库」记账**：那张表（`_state/library_index.json`）的权威口径是
扫描时按显示分组算出来的，外部脚本猜不准（合作社团会派生多个显示社团）。改完 added_at
后触发一次重扫（`GET /api/library?refresh=1`）就会按 DB 重建，比脚本硬写可靠。

默认 dry-run，`--apply` 才写库。写入前建议先看一眼 `--list-suspects` 的结果。

用法：
  python scripts/repair_added_at.py --list-suspects
  python scripts/repair_added_at.py --key "N7747/某某.zip" --added-at 1788704359
  python scripts/repair_added_at.py --key "..." --added-at 1788704359 --apply
"""
import argparse
import datetime
import os
import sqlite3
import sys

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(PROG_DIR, "meta.db")
SUSPECT_GAP = 86400 * 3      # 入库时间比文件时间新 3 天以上 → 抬头看人


def ts(v):
    return datetime.datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M") if v else "-"


def connect():
    return sqlite3.connect(DB)


def list_suspects():
    """入库时间明显晚于文件时间的作品（搬目录/重扫复位的高嫌疑名单）。"""
    c = connect()
    try:
        rows = c.execute(
            "SELECT key, added_at, mtime FROM works WHERE added_at - mtime > ?"
            " ORDER BY added_at DESC", (SUSPECT_GAP,)).fetchall()
    finally:
        c.close()
    print("入库时间比文件时间新 3 天以上的作品：%d 部（高嫌疑，但下载工具保留旧 mtime 属正常）" % len(rows))
    for key, added, mtime in rows[:20]:
        print("  %s | added %s | mtime %s | %s" % (ts(added), ts(added), ts(mtime), key[:60]))
    return rows


def fix_one(key, added_at, apply):
    c = connect()
    try:
        row = c.execute("SELECT added_at, mtime, path FROM works WHERE key=?", (key,)).fetchone()
        if not row:
            print("找不到该 key：%s" % key)
            return 2
        print("改前：added_at=%s（%s） mtime=%s\n      %s" % (row[0], ts(row[0]), ts(row[1]), row[2]))
        if apply:
            c.execute("UPDATE works SET added_at=? WHERE key=?", (int(added_at), key))
            c.commit()
            print("已写入：added_at=%s（%s）" % (added_at, ts(added_at)))
            print("下一步：让面板重扫一次（GET /api/library?refresh=1）重建「最近入库」记账")
        else:
            print("dry-run：将改为 added_at=%s（%s）；确认后加 --apply" % (added_at, ts(added_at)))
        return 0
    finally:
        c.close()


def fill_missing(apply):
    """把 `added_at <= 0` 的作品补回历史近似（文件 mtime；mtime 也缺失才用当前时刻）。

    与 `--key/--added-at` 的区别：那一路是**人工认定**单个作品的正确时间（搬目录事故），
    这一路只处理"根本没有时间"的行——它们是任何排序都无法安置的行，先补上一个
    口径明确的近似值，让它们至少落在正确的时间段里。

    2026-11-11 体检：37 部（10-17/10-18 那批先经导入登记、再被扫描认领的作品）。
    注意扫描侧已自带同样的兜底（`services/db_sync._repair_missing_added_at`），
    本模式只为"不想等下一次扫描"时手动补。
    """
    c = connect()
    try:
        rows = c.execute("SELECT key, mtime FROM works WHERE IFNULL(added_at,0) <= 0"
                         " ORDER BY mtime").fetchall()
        if not rows:
            print("没有 added_at 缺失的作品（无需修补）")
            return 0
        print("added_at 缺失的作品：%d 部" % len(rows))
        now = int(datetime.datetime.now().timestamp())
        for key, mtime in rows[:20]:
            print("  %s | 将补 %s（mtime %s）" % (key[:58], ts(mtime or now), ts(mtime)))
        if len(rows) > 20:
            print("  …… 其余 %d 部略" % (len(rows) - 20))
        if not apply:
            print("dry-run：确认后加 --apply")
            return 0
        c.executemany("UPDATE works SET added_at=?, added_src=? WHERE key=?",
                      [((int(m or 0) or now), "backfill" if m else "first_seen", k)
                       for k, m in rows])
        c.commit()
        print("已补 %d 部" % len(rows))
        print("下一步：让面板重扫一次（GET /api/library?refresh=1）重建「最近入库」记账")
        return 0
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser(description="恢复被搬目录重置的入库时间（added_at）")
    ap.add_argument("--key", help="作品的 works.key（社团/作品名）")
    ap.add_argument("--added-at", type=int, help="要恢复的入库时间（epoch 秒）")
    ap.add_argument("--apply", action="store_true", help="真正写库（缺省只报告）")
    ap.add_argument("--list-suspects", action="store_true", help="列出 added_at 明显晚于 mtime 的作品")
    ap.add_argument("--fill-missing", action="store_true",
                    help="把 added_at 缺失（<=0）的作品按 mtime 补齐")
    args = ap.parse_args()

    if args.fill_missing:
        if not os.path.exists(DB):
            print("缺少 meta.db：%s" % DB)
            return 2
        return fill_missing(args.apply)
    if args.list_suspects:
        list_suspects()
        return 0
    if not args.key or args.added_at is None:
        ap.print_help()
        return 2
    if not os.path.exists(DB):
        print("缺少 meta.db：%s" % DB)
        return 2
    return fix_one(args.key, args.added_at, args.apply)


if __name__ == "__main__":
    sys.exit(main())
