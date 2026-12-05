# -*- coding: utf-8 -*-
"""scripts/rescan_wm_zone.py —— 把「含水印」分区里的作品重测一遍，摘掉早已换干净的。

为什么要有这个脚本：3.9.16 之前换源成功只摘卡片角标、**不摘分区标签**，于是
"换源去水印成功了，作品还留在「含水印」组里"。代码已改成结论一变就同步标签，
但库里已经积累的历史条目不会自己回正——它们的标签要等下一次检测才动。

    python scripts/rescan_wm_zone.py            # 只报告：分区里有几部、排队几部
    python scripts/rescan_wm_zone.py --wait     # 排队并等后台检测跑完（看进度）

检测一部约 0.6~1 秒（OCR），几十部就是半分钟量级；跑完刷新页面即可看到作品离开分区。
不传 `--wait` 时脚本只把活儿交给后台线程就退出——**daemon 线程会随进程消失**，
所以真要它干完就用 `--wait`。
"""
import argparse
import os
import sys
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)


def main(argv=None):
    ap = argparse.ArgumentParser(description="重测「含水印」分区里的作品并回写标签")
    ap.add_argument("--wait", action="store_true", help="等后台检测跑完（默认不等）")
    ap.add_argument("--timeout", type=int, default=1800, help="--wait 的最长等待秒数")
    args = ap.parse_args(argv)

    from services import watermark, watermark_zone
    # **不让本进程去踢索引重扫**：这是离线脚本，`refresh()` 会 `_lib_touch()` → 起一个
    # 后台全量扫描线程，而面板进程多半正开着——两个进程同时写 library_index.json /
    # meta.db 是历史事故（写穿）的老路子。标签本身不进索引，扫描时才并进去：
    # 跑完在面板里下拉刷新一次（或重启面板）即可看到作品离开分区。
    watermark_zone.refresh = lambda: None
    works = watermark_zone.zone_works()
    print("「%s」分区现有 %d 部" % (watermark_zone.zone(), len(works)))
    for key, path in works[:20]:
        print("  %-42s %s" % (key[:42], "存在" if os.path.exists(path) else "文件缺失"))
    if len(works) > 20:
        print("  …另有 %d 部" % (len(works) - 20))
    if not works:
        return 0

    queued = watermark_zone.rescan_zone()
    print("已排队 %d 部（后台单线程检测）" % queued)
    if not args.wait:
        print("提示：不加 --wait 时后台线程会随本进程退出而消失，等于没跑。")
        return 0
    t0 = time.time()
    while watermark.pending() and time.time() - t0 < args.timeout:
        time.sleep(2)
        print("  待检 %d 部…" % watermark.pending(), end="\r")
    print("\n检测完成，用时 %.1f 秒；计数 %s" % (time.time() - t0, watermark.counts()))
    left = watermark_zone.zone_works()
    print("「%s」分区现在 %d 部（摘出 %d 部）"
          % (watermark_zone.zone(), len(left), len(works) - len(left)))
    if len(left) != len(works):
        print("提示：本脚本不踢索引重扫（避免与面板抢写）。到面板里下拉刷新一次，"
              "或在分区页刷新即可看到变化。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
