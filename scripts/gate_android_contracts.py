#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/gate_android_contracts.py —— F009：双端静态契约守门。

为什么是静态契约，而不是给安卓补 JVM 单测：APP 侧没有任何 testImplementation，
而网络层用的是 org.json（Android framework 类）。纯 JVM 单测跑的是 AGP 生成的
mockable android.jar，构造 JSONObject 会抛 "Method ... not mocked"；要真跑得先补
junit 与 org.json、处理类冲突，甚至上 Robolectric。本模块只判「源码里能判定的
一致性」：零新增依赖、零联网、不碰工具链，接进质量闸门后跑全量 pytest 即执行。

守的是同一类事故：后端改了，APP 不知道，而且不报错、只是静默拿到空值。

  1. 端点：APP 里出现的 /api/... 字面量必须在 routes 的 ROUTES 表里注册；
  2. 字段：APP 读写的 JSON 字段名必须在后端生产模块的字面量里有出处；
  3. 语言包：多语言框架的 LAYERS 必须与磁盘上的 I18N_* 定义完全对齐
     （新增一批忘了登记 = 译文写进包但界面查不到，源码注释里记过这个坑）；
  4. 接口级别：APP_API_LEVEL 必须等于 SERVER_API_LEVEL 且不低于 MIN_APP_API。

判定口径（宁可漏报、不可误报）：
  * 端点按前缀匹配，后端路由里的 <name> 参数段与 APP 侧拼接用的尾斜杠都归一；
  * 字段只取调用的第一个字符串参数，optString("kind", "wnacg") 的默认值不算字段；
  * 后端词汇表只收 routes / services / panel 与三个根模块，刻意不含 tests 与
    scripts —— 测试里写过字段名不等于后端真的会返回它。

已知缺口按项目棘轮纪律「只降不升」登记：不许新增同类漂移，修好一项就必须删掉
一项登记；存量缺口已于 APP 3.7.115 清零，两组清单锁死为空，以后新增漂移直接修、
不许再登记豁免。tests/test_gate_android_contracts.py 守着清单不许留下已失效的条目，
并用注入的假漂移验证过滤机制没有失效。

回归：tests/test_gate_android_contracts.py。
"""
import argparse
import ast
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE = "F009 双端契约漂移"
KT_DIR = os.path.join("android", "app", "src", "main", "java", "com", "biblioteca", "reader")

# 后端"会产出/消费 API 字段"的模块。不含 tests 与 scripts 是有意的，见模块 docstring。
BACKEND_GLOBS = ("routes/*.py", "services/*.py", "panel/*.py")
BACKEND_ROOT_FILES = ("app.py", "common.py", "meta_store.py")

FIELD_CALL = re.compile(r"\.(?:opt\w+|isNull|put)\(\s*\"([^\"]+)\"")
ENDPOINT = re.compile(r"[\"'](/api/[A-Za-z0-9_/-]+)[\"']")
ROUTES_BLOCK = re.compile(r"^ROUTES\s*=\s*\[(.*?)^\]", re.S | re.M)
ROUTE_PATH = re.compile(r"['\"](/api/[^'\"]+)['\"]")
LAYERS_BLOCK = re.compile(r"private val LAYERS\s*=\s*listOf\((.*?)\)", re.S)
IDENT = re.compile(r"\b(I18N_[A-Z0-9_]+)\b")
I18N_DEF = re.compile(r"^\s*(?:internal|private|public)?\s*val\s+(I18N_[A-Z0-9_]+)\s*:", re.M)
KT_API_LEVEL = re.compile(r"^const val APP_API_LEVEL\s*=\s*(\d+)", re.M)
PY_LEVEL = re.compile(r"^(SERVER_API_LEVEL|MIN_APP_API)\s*=\s*(\d+)", re.M)

# 存量漂移（本机路径导入下线后遗留的 2 端点 / 3 字段）已于 APP 3.7.115 清理。
# 两组清单锁死在零：以后出现新漂移一律直接修，不许再登记豁免。
# 参数仍接收外部注入，是为了让测试能验证过滤机制本身没有失效。
KNOWN_ENDPOINT_GAPS = {}
KNOWN_FIELD_GAPS = {}


def read(root, path):
    """读 UTF-8 源码；path 为绝对路径时 os.path.join 会直接采用它。"""
    with open(os.path.join(root, path), encoding="utf-8", errors="replace") as f:
        return f.read()


def read_if(root, rel):
    p = os.path.join(root, rel)
    return read(root, p) if os.path.exists(p) else ""


def kt_sources(root):
    d = os.path.join(root, KT_DIR)
    return sorted(glob.glob(os.path.join(d, "Api*.kt")))


def scan_kt(paths, root):
    """(字段名集合, 端点集合)：只看调用的第一个字符串参数。"""
    fields, ends = set(), set()
    for p in paths:
        src = read(root, p)
        fields.update(FIELD_CALL.findall(src))
        ends.update(ENDPOINT.findall(src))
    return fields, ends


def backend_routes(root):
    """routes/*.py 的 ROUTES 表里登记的路径，离线可跑、不读 app.url_map。"""
    out = set()
    for p in glob.glob(os.path.join(root, "routes", "*.py")):
        m = ROUTES_BLOCK.search(read(root, p))
        if m:
            out.update(ROUTE_PATH.findall(m.group(1)))
    return out


def backend_words(root):
    """后端生产源码里出现过的字符串字面量，作为字段名的出处词汇表。"""
    paths = []
    for g in BACKEND_GLOBS:
        paths.extend(glob.glob(os.path.join(root, g)))
    paths.extend(os.path.join(root, p) for p in BACKEND_ROOT_FILES)
    words = set()
    for p in paths:
        if not os.path.exists(p):
            continue
        try:
            tree = ast.parse(read(root, p))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                words.add(n.value)
    return words


def route_covers(path, routes):
    """APP 常把前缀拼成 ".../gallery/" + name，后端注册的是 "<name>" 参数段。"""
    p = path.rstrip("/")
    for r in routes:
        base = r.split("<")[0].rstrip("/")
        if p == base or p.startswith(base + "/"):
            return True
    return False


def raw_drift(root):
    """未经已知缺口过滤的实测数据，供闸门判定与棘轮守卫共用。"""
    paths = kt_sources(root)
    fields, ends = scan_kt(paths, root)
    routes, words = backend_routes(root), backend_words(root)
    return {"kt_files": paths, "routes": routes, "words": words,
            "fields_all": fields, "ends_all": ends,
            "fields": set(f for f in fields if f not in words),
            "endpoints": set(e for e in ends if not route_covers(e, routes))}


def layers_from_src(src):
    """多语言框架的 LAYERS 列表（保序，重复项也要看得见）。"""
    m = LAYERS_BLOCK.search(src)
    return IDENT.findall(m.group(1)) if m else []


def i18n_defs(root):
    """磁盘上真实定义了哪些语言包常量。"""
    out = set()
    for p in glob.glob(os.path.join(root, KT_DIR, "Strings*.kt")):
        out.update(I18N_DEF.findall(read(root, p)))
    return out


def check_layers(layers, defs):
    """集合相等 + 不许重复；两侧都扫到了才判，避免正则失效造成假绿。"""
    if not layers or not defs:
        return ["LAYERS 或语言包定义没扫到（正则失效或文件缺失），F009 不判定"]
    out = []
    dup = sorted({x for x in layers if layers.count(x) > 1})
    if dup:
        out.append("LAYERS 有重复项：" + ", ".join(dup))
    missing = sorted(set(defs) - set(layers))
    if missing:
        out.append("定义了语言包却没登记进 LAYERS（译文写了界面查不到）：" + ", ".join(missing))
    ghost = sorted(set(layers) - defs)
    if ghost:
        out.append("LAYERS 引用了不存在的语言包：" + ", ".join(ghost))
    return out


def api_levels(root):
    """(APP_API_LEVEL, SERVER_API_LEVEL, MIN_APP_API)，读不到为 None。"""
    m = KT_API_LEVEL.search(read_if(root, os.path.join(KT_DIR, "Api.kt")))
    app_level = int(m.group(1)) if m else None
    kv = {k: int(v) for k, v in PY_LEVEL.findall(read_if(root, "app.py"))}
    return app_level, kv.get("SERVER_API_LEVEL"), kv.get("MIN_APP_API")


def check_levels(app_level, server_level, min_app):
    if None in (app_level, server_level, min_app):
        return ["接口级别常量读不到（APP_API_LEVEL / SERVER_API_LEVEL / MIN_APP_API）"]
    out = []
    if app_level != server_level:
        out.append("APP_API_LEVEL=%d 与 SERVER_API_LEVEL=%d 不一致" % (app_level, server_level))
    if app_level < min_app:
        out.append("APP_API_LEVEL=%d 低于面板要求的 MIN_APP_API=%d" % (app_level, min_app))
    return out


def violations(d, layers, defs, levels, known_ep=None, known_field=None):
    """纯判定：给定各侧集合，返回问题描述列表。便于测试直接注入漂移。"""
    known_ep = KNOWN_ENDPOINT_GAPS if known_ep is None else known_ep
    known_field = KNOWN_FIELD_GAPS if known_field is None else known_field
    if not d["kt_files"] or not d["routes"] or not d["words"]:
        return ["安卓网络层 / routes / 后端词汇表有一侧为空，F009 无法判定"]
    out = []
    for e in sorted(d["endpoints"] - set(known_ep)):
        out.append("APP 调用了未注册的端点 " + e + "（后端 ROUTES 里找不到）")
    for f in sorted(d["fields"] - set(known_field)):
        out.append("APP 读写的字段 " + f + " 在后端源码里没有出处")
    out.extend(check_layers(layers, defs))
    out.extend(check_levels(*levels))
    return out


def collect(root):
    """把四侧事实收齐，check 与 CLI 报告共用同一份数据，不会各算各的。"""
    d = raw_drift(root)
    layers = layers_from_src(read_if(root, os.path.join(KT_DIR, "AppI18n.kt")))
    return d, layers, i18n_defs(root), api_levels(root)


def check(root):
    """返回 [(规则名, 说明)]，由 quality_gate.check() 调用。"""
    d, layers, defs, levels = collect(root)
    return [(RULE, msg) for msg in violations(d, layers, defs, levels)]


def summary(root, d, layers, defs, levels, bad):
    lines = ["双端静态契约（F009）",
             "  网络层文件 %d · APP 字段 %d · APP 端点 %d" % (
                 len(d["kt_files"]), len(d["fields_all"]), len(d["ends_all"])),
             "  后端注册端点 %d · 后端字面量 %d" % (len(d["routes"]), len(d["words"])),
             "  语言包 LAYERS %d / 磁盘定义 %d · 接口级别 APP %s / 面板 %s / 下限 %s" % (
                 len(layers), len(defs), levels[0], levels[1], levels[2]),
             "  已知缺口：端点 %d / 字段 %d（只降不升）" % (
                 len(KNOWN_ENDPOINT_GAPS), len(KNOWN_FIELD_GAPS))]
    if bad:
        lines.append("  未通过（%d 项）：" % len(bad))
        lines.extend("    - " + msg for _, msg in bad)
    else:
        lines.append("  通过：无新增漂移")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="双端静态契约检查（零依赖、不联网）")
    ap.add_argument("--root", default=ROOT, help="仓库根，默认本脚本上级目录")
    args = ap.parse_args(argv)
    d, layers, defs, levels = collect(args.root)
    bad = check(args.root)
    print(summary(args.root, d, layers, defs, levels, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
