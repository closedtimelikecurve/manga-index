# -*- coding: utf-8 -*-
"""android 磁盘预算闸门（F008）与瘦身脚本。

来由：用户 2026-10-31「原先删的地方也一样要加约束，保证以后不会再继续膨胀」。
`android/` 曾长到 1.5GB——安装失败的 platform 残骸 + 每次编译留下的 `app/build`。
这几条现在有机器兜底，不靠人记得清。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import gate_android      # noqa: E402
import prune_android     # noqa: E402


def _mk(tmp, compile_sdk=36, platforms=("android-36",), build=False):
    a = tmp / "android"
    (a / "app").mkdir(parents=True)
    (a / "app" / "build.gradle.kts").write_text(
        "android {\n    compileSdk = %d\n}\n" % compile_sdk, encoding="utf-8")
    for p in platforms:
        d = a / "toolchain" / "android-sdk" / "platforms" / p
        d.mkdir(parents=True)
        (d / "android.jar").write_bytes(b"x" * 100)
    if build:
        (a / "app" / "build").mkdir()
        (a / "app" / "build" / "out.bin").write_bytes(b"x" * 2000)
    return a


def test_absent_android_dir_is_fine(tmp_path):
    """公开版没有 android/ —— 闸门必须直接放行。"""
    assert gate_android.check(str(tmp_path)) == []


def test_clean_tree_passes(tmp_path):
    _mk(tmp_path)
    assert gate_android.check(str(tmp_path)) == []


def test_build_artifact_is_flagged(tmp_path):
    """构建产物留在工作区 → 报（编译完就该清）。"""
    _mk(tmp_path, build=True)
    v = gate_android.check(str(tmp_path))
    assert any("app/build" in msg for _rule, msg in v), v


def test_extra_platform_is_flagged(tmp_path):
    """与 compileSdk 不匹配的 platform（升级残留/安装中断）→ 报。"""
    _mk(tmp_path, compile_sdk=36, platforms=("android-36", "android-37.2"))
    v = gate_android.check(str(tmp_path))
    assert any("android-37.2" in msg for _rule, msg in v), v


def test_build_tools_are_not_judged(tmp_path):
    """`build-tools/` 多版本**不判违规**：AGP 用哪版由它自己决定，删了下次会重下。"""
    a = _mk(tmp_path)
    sdk = a / "toolchain" / "android-sdk"
    for v in ("35.0.0", "36.0.0"):
        (sdk / "build-tools" / v).mkdir(parents=True)
        (sdk / "build-tools" / v / "aapt.exe").write_bytes(b"x" * 50)
    assert gate_android.check(str(tmp_path)) == []


def test_compile_sdk_parsing(tmp_path):
    a = _mk(tmp_path, compile_sdk=36)
    assert gate_android.compile_sdk(str(a)) == "36"
    (a / "app" / "build.gradle.kts").write_text("android { }\n", encoding="utf-8")
    assert gate_android.compile_sdk(str(a)) == ""


def test_prune_collects_build_and_extra_platform(tmp_path):
    """瘦身脚本要能同时认出构建产物与多余 platform。"""
    a = _mk(tmp_path, compile_sdk=36, platforms=("android-36", "android-37.2"), build=True)
    items = prune_android.collect(str(a))
    names = {Path(p).name for p, _s, _w in items}
    assert "build" in names and "android-37.2" in names, names
    assert "android-36" not in names, "当前 compileSdk 的 platform 不能进删除清单"


def test_prune_reports_build_tools_versions(tmp_path):
    """`build-tools/` 只报告不删：要能列出各版本体积，且不进删除清单（删错会被 AGP 下回来）。"""
    a = _mk(tmp_path)
    sdk = a / "toolchain" / "android-sdk"
    for v in ("35.0.0", "36.0.0"):
        (sdk / "build-tools" / v).mkdir(parents=True)
        (sdk / "build-tools" / v / "aapt.exe").write_bytes(b"x" * 50)
    vers = dict(prune_android.build_tools_versions(str(a)))
    assert set(vers) == {"35.0.0", "36.0.0"}
    assert all(p.startswith(str(a)) for p, _s, _w in prune_android.collect(str(a)))
    assert not any("build-tools" in p for p, _s, _w in prune_android.collect(str(a)))
