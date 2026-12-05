# -*- coding: utf-8 -*-
"""scripts/prune_android.py —— 把 `android/` 拉回预算内（闸门 F006 的修复手段）。

清三样东西，都是**可重建**的：
  1. `android/app/build`、`android/.gradle`、`android/.kotlin` —— 构建产物与缓存，
     下次 `assembleDebug` 自动重建；
  2. `platforms/` 里与 `compileSdk` 不匹配的版本 —— 典型来源是 SDK 升级后旧版没删，
     或者安装中断留下的残骸（2026-10-31 就清出两个 `android-37.2` 共 296MB，
     其 `source.properties` 里 `${PLATFORM_VERSION}` 都还是未替换的占位符）；
  3. **只报告** `build-tools/` 的各版本与体积，不自动删——AGP 用哪一版由它自己决定，
     删错版本会被自动下回来。2026-11-01 实测：AGP 8.10.1 只要 35.0.0，同目录的 36.0.0
     是历史残留（137MB，删掉后离线 `assembleDebug` 照常成功）；反之删 35.0.0 会被下回。

默认只报告，`--apply` 才真删。跑完再跑 `python scripts/quality_gate.py` 应当通过。

    python scripts/prune_android.py            # 看会删什么
    python scripts/prune_android.py --apply    # 真删
"""
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gate_android

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_CACHES = ("app/build", ".gradle", ".kotlin")


def _mb(p):
    return gate_android._dir_bytes(p) / 1048576.0


def collect(android_dir):
    """返回 [(路径, 体积MB, 原因)]。"""
    items = []
    for rel in BUILD_CACHES:
        p = os.path.join(android_dir, rel)
        if os.path.isdir(p):
            items.append((p, _mb(p), "构建产物/缓存（可重建）"))
    sdk = os.path.join(android_dir, "toolchain", "android-sdk")
    for rel in gate_android.extra_sdk_dirs(android_dir):
        p = os.path.join(sdk, rel)
        if os.path.isdir(p):
            items.append((p, _mb(p), "与 compileSdk 不匹配的 platform"))
    return items


def build_tools_versions(android_dir):
    """`build-tools/` 下各版本 [(名称, MB)]——**只报告不删**，由人判断哪版是残留。"""
    d = os.path.join(android_dir, "toolchain", "android-sdk", "build-tools")
    if not os.path.isdir(d):
        return []
    return [(n, _mb(os.path.join(d, n))) for n in sorted(os.listdir(d))
            if os.path.isdir(os.path.join(d, n))]


def main(argv=None):
    ap = argparse.ArgumentParser(description="把 android/ 拉回闸门预算内")
    ap.add_argument("--apply", action="store_true", help="真的删除（默认只报告）")
    ap.add_argument("--root", default=ROOT, help="项目根目录（默认脚本上一级）")
    args = ap.parse_args(argv)

    android_dir = os.path.join(args.root, "android")
    if not os.path.isdir(android_dir):
        print("没有 android/ 目录，跳过")
        return 0

    items = collect(android_dir)
    total = _mb(android_dir)
    for name, size in build_tools_versions(android_dir):
        print("  [只报告] %6.1f MB  toolchain/android-sdk/build-tools/%s"
              "（AGP 要哪版由它定，确认是残留再手工删）" % (size, name))
    if not items:
        print("android/ 已经是干净的：%.0f MB" % total)
        return 0

    freed = sum(x[1] for x in items)
    for p, size, why in items:
        print("  %8.1f MB  %-42s %s" % (size, os.path.relpath(p, args.root), why))
    print("\n当前 %.0f MB，可释放 %.0f MB，清理后约 %.0f MB（预算 %d MB）"
          % (total, freed, total - freed, gate_android.BUDGET_MB))

    if not args.apply:
        print("\n（只报告。要真删请加 --apply）")
        return 0
    for p, _size, _why in items:
        shutil.rmtree(p, ignore_errors=True)
    after = _mb(android_dir)
    print("\n已清理，android/ 现在 %.0f MB" % after)
    return 0 if after <= gate_android.BUDGET_MB else 1


if __name__ == "__main__":
    sys.exit(main())
