# -*- coding: utf-8 -*-
"""把主库里的双语标题统一成「中文|日文」。

背景：N站/E站 来源的作品，标题常是「日文标题 中文标题」用空格拼在一起
（或带 `|`，部分写成 `&#124;`）。本次按 rename_plan.csv 重排为 `中文|日文`。

只动"同一标题内已同时存在中日两段"的作品；纯单语标题不碰——
没有对照就没有可信的中文名，硬补只能重新联网查，不在本脚本范围。

流程沿用 scripts/fix_someartist_case.py 的既有做法：
  备份 → 文件 rename → meta.rename_work_key（连带 reading/收藏/FTS）→ 作废扫描索引
"""
import os
import sys
import csv
import time
import sqlite3

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.dont_write_bytecode = True

import meta_store as meta  # noqa: E402

PLAN = r"D:/index_outer_report/rename_plan.csv"


def backup_db():
    dst = os.path.join(PROG_DIR, "backups", f"meta_{time.strftime('%Y%m%d%H%M%S')}.db")
    src = sqlite3.connect(os.path.join(PROG_DIR, "meta.db"))
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    out.close()
    src.close()
    return dst


def apply_one(r):
    """处理一条改名计划。返回 "ok" / "skip" / "fail"（失败已打印原因）。"""
    old_path, new_path = r["旧路径"], r["新路径"]
    old_key, new_key = r["旧key"], r["新key"]
    if not os.path.exists(old_path):
        print(f"  [跳过] 文件不存在 {old_path}")
        return "skip"
    if os.path.exists(new_path):
        print(f"  [跳过] 目标已存在 {new_path}")
        return "skip"
    try:
        os.rename(old_path, new_path)
    except OSError as e:
        print(f"  [失败] {os.path.basename(old_path)}: {e}")
        return "fail"
    try:
        meta.rename_work_key(old_key, new_key)
    except Exception as e:                      # noqa: BLE001
        print(f"  [警告] 文件已改名但 key 迁移失败 {old_key}: {e}")
        return "fail"
    return "ok"


def main():
    if not os.path.exists(PLAN):
        print("缺少改名计划", PLAN)
        return 2
    with open(PLAN, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    print(f"计划 {len(rows)} 部")

    bk = backup_db()
    print(f"已备份数据库 → {bk}")

    ok = skipped = failed = 0
    for r in rows:
        res = apply_one(r)
        if res == "skip":
            skipped += 1
            continue
        if res == "fail":
            failed += 1
            continue
        ok += 1
        if ok % 50 == 0:
            print(f"  已处理 {ok}…", flush=True)

    # 路径全变了，作废扫描缓存，下次启动全量重扫
    for f in ("library_index.json",):
        p = os.path.join(PROG_DIR, "_state", f)
        try:
            os.remove(p)
            print(f"已作废 _state/{f}")
        except OSError:
            print(f"  [提示] _state/{f} 不存在或删不掉（不影响改名结果）")

    print(f"\n完成：改名 {ok} 部，跳过 {skipped} 部，失败 {failed} 部")
    print(f"回滚依据：{PLAN}（按 新→旧 反向 rename 并还原备份库）")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
