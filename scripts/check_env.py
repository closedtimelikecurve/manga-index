#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/check_env.py —— 一行看清"这台机器能不能跑这个项目"。

## 为什么要有它

换台机器要重新猜一遍环境：解释器是哪个、flask 装没装、pytest 有没有。
README 里一句 `pip install -r requirements.txt` 能解决大部分，但**装错解释器**
才是最常见、也最难自查的坑——`pip` 指向 3.12、`python` 指向 3.13 时，
表现是"明明刚装过 flask，运行还是 ModuleNotFoundError"。

本脚本只做一件事：把"当前解释器是谁、要的东西有没有"打出来。
**不下判断、不改环境、不装包**——判断交给人。

用法：python scripts/check_env.py   （缺必需依赖时退出码 1，便于脚本调用）
"""
import importlib
import os
import sys

# (导入名, pip 包名, 用途, 是否必需)
DEPS = [
    ("flask", "flask", "Web 后端", True),
    ("waitress", "waitress", "生产 WSGI 服务器（缺则回退 werkzeug）", True),
    ("PIL", "pillow", "封面缩略图（缺则每次现取，页面变慢）", False),
    ("rarfile", "rarfile", ".rar / .cbr 压缩包内封面", False),
    ("pytest", "pytest", "跑回归测试", False),
    ("webview", "pywebview", "桌面壳窗口（desktop/，用系统 WebView2）", False),
    ("clr", "pythonnet", "桌面壳的 .NET 桥（pywebview 在 Windows 上必需）", False),
    ("pystray", "pystray", "桌面壳的系统托盘（3.9.44 起）", False),
]


def _version(mod_name):
    """拿包版本；拿不到就返回 None（新版本 Python 里 `mod.__version__` 常被弃用）。"""
    try:
        import importlib.metadata as md
        return md.version(mod_name)
    except Exception:
        return None


def check():
    """返回 [(导入名, 状态, 版本, 用途, 必需)]。"""
    rows = []
    for mod, pkg, why, required in DEPS:
        try:
            importlib.import_module(mod)
            rows.append((mod, "OK", _version(pkg) or "?", why, required))
        except Exception:
            rows.append((mod, "缺失", "-", why, required))
    return rows


def report(rows):
    print("解释器：%s" % sys.executable)
    print("版本  ：%s" % sys.version.split()[0])
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    print("项目根：%s" % here)
    print()
    print("%-10s %-6s %-10s %s" % ("包", "状态", "版本", "用途"))
    print("-" * 62)
    for mod, state, ver, why, _req in rows:
        print("%-10s %-6s %-10s %s" % (mod, state, ver, why))
    return rows


def main():
    rows = report(check())
    missing = [r for r in rows if r[1] == "缺失"]
    must = [r for r in missing if r[4]]
    print()
    if must:
        print("× 缺少运行必需依赖：%s" % ", ".join(r[0] for r in must))
        print("  pip install -r requirements.txt")
        return 1
    if missing:
        print("! 可选依赖缺失：%s（面板仍可运行，功能有折损）"
              % ", ".join(r[0] for r in missing))
    else:
        print("√ 依赖齐全。")
    has_pytest = all(r[1] == "OK" for r in rows if r[0] == "pytest")
    print("  跑测试：%s" % ("pytest tests/ -q" if has_pytest
                          else "pip install -r requirements-dev.txt 后再跑"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
