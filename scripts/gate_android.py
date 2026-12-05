# -*- coding: utf-8 -*-
"""scripts/gate_android.py —— android 工具链的磁盘预算（闸门规则 F008）。

来由（2026-10-31）：`android/` 一度长到 1.5GB，其中 420MB 是**安装失败的 platform 残骸**
和**构建产物**，而且删完还会再长（每次 `assembleDebug` 都产 `app/build` 124MB，
每次升 SDK 都留一套旧 platform）。用户要求「原先删的地方也一样要加约束，保证以后不会再
继续膨胀」——于是把这几条变成闸门规则，而不是靠人记得清。

三道检查：
  1. `android/app/build` 存在 → 构建产物不该留在工作区（编译完就该清）；
  2. `platforms/` 里与 `compileSdk` 不匹配的版本、`build-tools/` 里多出来的版本；
  3. `android/` 总量超过预算。

修复手段统一是 `python scripts/prune_android.py --apply`。
"""
import os
import re

# 3.7.133 提额 640→720：compileSdk 36 起 SDK 合理增长——platforms/android-36(127MB)
# + build-tools 35/36 双版本并存（AGP 默认 35 + compileSdk 36 需 36，实测清后 719MB）。
# SDK 再涨需重审。
BUDGET_MB = 720

RULE = "F008 android 工具链膨胀"


def _dir_bytes(d):
    total = 0
    for cur, _dirs, files in os.walk(d):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(cur, f))
            except OSError:
                continue
    return total


def compile_sdk(android_dir):
    """从 `app/build.gradle.kts` 读 compileSdk；读不到返回 ""。"""
    try:
        with open(os.path.join(android_dir, "app", "build.gradle.kts"), encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return ""
    m = re.search(r"compileSdk\s*=\s*(\d+)", src)
    return m.group(1) if m else ""


def _subdirs(p):
    try:
        return sorted(n for n in os.listdir(p) if os.path.isdir(os.path.join(p, n)))
    except OSError:
        return []


def extra_sdk_dirs(android_dir):
    """与 compileSdk 不匹配的 platform。

    **不管 `build-tools/` 多版本**：AGP 用哪一版 build-tools 由 AGP 自身决定，项目配置
    里看不出来。2026-10-31 实测删掉 `build-tools/35.0.0` 后，下一次 `assembleDebug`
    又把它下回来了（AGP 8.11 的默认值就是 35.0.0，36.0.0 只是顺带装的）。删它等于
    逼着构建重新联网下载 139MB，得不偿失——所以这一项只报告不驱动删除。
    """
    sdk = os.path.join(android_dir, "toolchain", "android-sdk")
    ck = compile_sdk(android_dir)
    if not ck:
        return []
    return ["platforms/" + n for n in _subdirs(os.path.join(sdk, "platforms"))
            if n != "android-" + ck]


def check(root):
    """返回 [(规则名, 说明)]；`android/` 不存在（公开版）时为空。"""
    d = os.path.join(root, "android")
    if not os.path.isdir(d):
        return []
    v = []
    build = os.path.join(d, "app", "build")
    if os.path.isdir(build):
        v.append((RULE, "android/app/build 是构建产物（%.0f MB）——编译完请跑 "
                        "`python scripts/prune_android.py --apply`" % (_dir_bytes(build) / 1048576.0)))
    for x in extra_sdk_dirs(d):
        v.append((RULE, "多余的 SDK 组件：%s ——跑 `python scripts/prune_android.py --apply`" % x))
    total = _dir_bytes(d) / 1048576.0
    if total > BUDGET_MB:
        v.append((RULE, "android/ 现在 %.0f MB，预算 %d MB ——跑 "
                        "`python scripts/prune_android.py --apply`" % (total, BUDGET_MB)))
    return v
