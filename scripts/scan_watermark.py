# -*- coding: utf-8 -*-
"""scripts/scan_watermark.py —— 扫描作品包页脚水印，结果写 `_state/watermark.json`。

用法：
    python scripts/scan_watermark.py --root "D:/<文库根>" --root "D:/index_outer"
    python scripts/scan_watermark.py --root "D:/index_outer" --limit 20 --workers 4

为什么扫完是**整表覆盖**而不是增量合并：库里删掉/换过的包不该继续留在表里
（否则卡片会一直挂着"含水印"）。增量的做法是重跑一次整表——3262 部约 25 分钟，
比维护墓碑位简单可靠。`--only-new` 只补扫表里没有的包，日常更新用。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import watermark as wm            # noqa: E402


def collect(roots, skip_under=True):
    """递归找 zip；跳过 `_xxx` 目录（_app / _cache / _inbox / _rescue 都不算作品库）。"""
    out = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dp, dns, fns in os.walk(root):
            if skip_under:
                dns[:] = [d for d in dns if not d.startswith(("_", "."))]
            for fn in fns:
                if fn.lower().endswith(".zip"):
                    out.append(os.path.join(dp, fn))
    return out


def main():
    ap = argparse.ArgumentParser(description="扫描作品包页脚水印（jmcomic / 禁漫天堂横幅）")
    ap.add_argument("--root", action="append", default=[], help="作品库根目录，可重复")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 部（试跑用）")
    ap.add_argument("--only-new", action="store_true", help="只补扫表里没有的包")
    ap.add_argument("--dry-run", action="store_true", help="只列出将要扫的数量")
    args = ap.parse_args()
    if not args.root:
        ap.error("至少给一个 --root")
    paths = collect(args.root)
    old = wm.load()
    if args.only_new:
        paths = [p for p in paths if wm.norm(p) not in old]
    if args.limit:
        paths = paths[:args.limit]
    print("待扫 %d 部（已有记录 %d 条），workers=%d" % (len(paths), len(old), args.workers))
    if args.dry_run:
        for p in paths[:10]:
            print("  ", p)
        return 0
    t0 = time.time()
    last = [0.0]

    def on_done(done, total):
        if time.time() - last[0] < 2.0 and done != total:
            return
        last[0] = time.time()
        print("  %d/%d  %.0fs" % (done, total, time.time() - t0), flush=True)

    items, _n = wm.scan(paths, workers=args.workers, on_done=on_done)
    if args.only_new:
        merged = dict(old)
        merged.update(items)
        items = merged
    wm.save(items, scanned=len(paths))
    print("完成：扫 %d 部，命中 %d 部（%.0f%%），用时 %.0fs"
          % (len(paths), len(items), len(items) * 100.0 / max(1, len(paths)), time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
