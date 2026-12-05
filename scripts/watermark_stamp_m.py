# -*- coding: utf-8 -*-
"""给老的水印记录补上「检测时文件的 mtime」（`items[*].m`）。

3.9.10 起每条记录都要记住它对的是哪份文件，`kind_of` 才能判出"包被换过了、结论作废"。
那之前写的条目只有 kind/text，只能靠整表的 `generated` 兜底——而 `generated` 会被
**任何一次**检测写表推到"现在"，于是"先换了 A 部、随后检测了 B 部"之后，A 部就再也
判不出过期（假角标会一直挂着）。

补 `m` 的前提是"结论确实对应当前文件"。据以判断的条件：条目在表里，且文件 mtime
不晚于表的生成时刻（晚于就说明是那次检测之后才换进来的，不能补，交给检测重判）。

用法：
    python scripts/watermark_stamp_m.py            # 只报告
    python scripts/watermark_stamp_m.py --apply    # 写回（先备份）
"""
import argparse
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import watermark as wm          # noqa: E402


def plan(data):
    """返回 (可补的 [key, mtime], 已换过要重测的 [key], 文件不在的 [key])。"""
    gen = int(data.get("generated") or 0)
    stamp, missing = [], []
    for key, val in (data.get("items") or {}).items():
        if isinstance(val, dict) and val.get("m"):
            continue                          # 已经带 m
        try:
            cur = int(os.path.getmtime(key))
        except OSError:
            missing.append(key)
            continue
        if cur <= gen:
            stamp.append((key, cur))
        else:
            missing.append(key)               # 比表新：结论对不上，让检测重判
    return stamp, missing


def main():
    ap = argparse.ArgumentParser(description="给老水印记录补 mtime")
    ap.add_argument("--apply", action="store_true", help="真的写回（默认只报告）")
    args = ap.parse_args()
    data = wm._read_data()
    items = data.get("items") or {}
    stamp, stale = plan(data)
    print("表内 %d 条；可补 mtime %d 条；需重测 %d 条（文件不在或比表新）"
          % (len(items), len(stamp), len(stale)))
    for key in stale[:10]:
        print("   待重测:", key[-70:])
    if not args.apply or not stamp:
        return 0
    bak = wm.STATE_FILE + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(wm.STATE_FILE, bak)
    for key, cur in stamp:
        items[key]["m"] = cur
    data["items"] = items
    wm._write_data(data)                      # generated 保持原值：这只是补字段，不是新检测
    print("已写回 %d 条；备份 %s" % (len(stamp), os.path.basename(bak)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
