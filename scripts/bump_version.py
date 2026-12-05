#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/bump_version.py —— 三轴版本号的一处真相，手工同步到此为止。

## 为什么要有它

纪律 §3.5 要求面板版号同时出现在 **三处**：`VERSION` 文件、`app.py::PANEL_VERSION`、
`static/index.html` 里 **35 个** `?v=`（1 个 style.css + 34 个 `<script>`）。三处不同步
由 `tests/test_static_boot.py` 拦下，但拦住的是"提交后"，改的时候还是得靠手数。

2026-11 的近 30 天里，**184 个提交**同时改动 `VERSION` 与 `static/index.html`——绝大多数
改动业务上只碰一两个文件，剩下 34 个 `?v=` 纯粹是版号同步的机械扇出。这件事每做一次
就多 34 行 diff、多一次"漏改一个"的机会，而它与改动内容毫无关系。

## 用法

    python scripts/bump_version.py --check          # 只校验三处是否一致（不写文件）
    python scripts/bump_version.py panel 3.9.35     # 面板轴：VERSION + app.py + index.html 35 处
    python scripts/bump_version.py app 3.9.18       # APP 轴：build.gradle.kts 的 versionName
    python scripts/bump_version.py api 2            # 接口轴：app.py 的 SERVER_API_LEVEL

## 判定口径

* **`--check` 一条命令给出结论**，退出码 0 表示三处一致；不一致时逐条打印"谁是多少"，
  而不是抛一个 assert 让调用方去翻测试。
* 面板轴只改**已存在**的 `?v=`，不会凭空插入（`index.html` 的 `<script>` 清单由人维护，
  本脚本不猜）。因此"新加了一个 js 文件但忘记挂 `?v=`"仍由 `test_static_boot` 负责。
* **换行符原样保留**：`VERSION` 是 CRLF（启动器按行读），`app.py` / `index.html` /
  `build.gradle.kts` 是 LF。用二进制读写，不做换行归一化——否则一次升号会把 `VERSION`
  变成 LF，diff 多出一整行噪音。
* APP 轴的 `versionCode` 不碰：它是 `yyMMddHH` 自动时间码（`build.gradle.kts:22` 有说明），
  手工写进去反而会与构建时刻打架。
* 不联网、不装包、不跑构建；改完**不自动提交**，`pytest tests/test_static_boot.py -q`
  留给调用方（脚本末尾提示这一句）。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

VERSION_FILE = os.path.join(ROOT, "VERSION")
APP_PY = os.path.join(ROOT, "app.py")
INDEX_HTML = os.path.join(ROOT, "static", "index.html")
GRADLE = os.path.join(ROOT, "android", "app", "build.gradle.kts")

# `?v=` 的取值口径：以数字开头，允许 a-z0-9.- （与 test_static_boot 的 [0-9A-Za-z.\-]* 对齐）
V_PARAM = re.compile(r"\?v=([0-9][0-9A-Za-z.\-]*)")
PANEL_CONST = re.compile(r'^(PANEL_VERSION\s*=\s*")([^"]*)(")', re.M)
APP_CONST = re.compile(r'^(SERVER_API_LEVEL\s*=\s*)(\d+)', re.M)
GRADLE_NAME = re.compile(r'^(\s*versionName\s*=\s*")([^"]*)(")', re.M)

OK, BAD = 0, 1


def _read(path):
    """按字节读再按 utf-8 解，保留原始换行符。"""
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


def _write(path, text):
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def read_panel_version():
    """面板轴的当前值：以 `VERSION` 文件为准（它是启动器读的那一份）。"""
    return _read(VERSION_FILE).strip()


def read_app_version():
    m = GRADLE_NAME.search(_read(GRADLE))
    return m.group(2) if m else None


def read_api_level():
    m = APP_CONST.search(_read(APP_PY))
    return int(m.group(2)) if m else None


def panel_problems():
    """[(位置, 值)] —— 与 VERSION 不一致的那几处；空列表表示三处一致。"""
    want = read_panel_version()
    out = []
    m = PANEL_CONST.search(_read(APP_PY))
    if not m:
        out.append(("app.py 找不到 PANEL_VERSION 常量", "缺失"))
    elif m.group(2) != want:
        out.append(("app.py: PANEL_VERSION", m.group(2)))
    vals = sorted(set(V_PARAM.findall(_read(INDEX_HTML))))
    for v in vals:
        if v != want:
            n = len(V_PARAM.findall(_read(INDEX_HTML)))
            out.append(("static/index.html: %d 处 ?v=（去重后 %d 个值）" % (n, len(vals)), v))
    return out


def set_panel(ver):
    """把面板轴三处写成 ver，返回改动文件清单。"""
    changed = []
    raw = _read(VERSION_FILE)
    if raw.strip() != ver:
        _write(VERSION_FILE, ver + ("\r\n" if "\r\n" in raw else "\n"))
        changed.append("VERSION")

    src = _read(APP_PY)
    new, n = PANEL_CONST.subn(lambda m: m.group(1) + ver + m.group(3), src)
    if n and new != src:
        _write(APP_PY, new)
        changed.append("app.py (%d 处 PANEL_VERSION)" % n)

    html = _read(INDEX_HTML)
    new, n = V_PARAM.subn(lambda m: "?v=" + ver, html)
    if n and new != html:
        _write(INDEX_HTML, new)
        changed.append("static/index.html (%d 处 ?v=)" % n)
    return changed


def set_app(ver):
    src = _read(GRADLE)
    new, n = GRADLE_NAME.subn(lambda m: m.group(1) + ver + m.group(3), src)
    if not n:
        return []
    if new == src:
        return []
    _write(GRADLE, new)
    return ["android/app/build.gradle.kts (versionName)"]


def set_api(n):
    src = _read(APP_PY)
    new, k = APP_CONST.subn(lambda m: m.group(1) + str(n), src, count=1)
    if not k or new == src:
        return []
    _write(APP_PY, new)
    return ["app.py (SERVER_API_LEVEL)"]


def cmd_check():
    bad = panel_problems()
    panel = read_panel_version()
    print("轴向：面板 VERSION=%s · APP versionName=%s · SERVER_API_LEVEL=%s"
          % (panel, read_app_version(), read_api_level()))
    if not bad:
        print("三处一致：面板 %s / APP %s / API %s" % (panel, read_app_version(), read_api_level()))
        return OK
    print("不一致：")
    for where, val in bad:
        print("  %-46s %s  (应为 %s)" % (where, val, panel))
    return BAD


USAGE = """用法：
  python scripts/bump_version.py --check
  python scripts/bump_version.py panel 3.9.35
  python scripts/bump_version.py app 3.9.18
  python scripts/bump_version.py api 2"""


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(USAGE)
        return OK if len(argv) > 1 else BAD
    if argv[1] == "--check":
        return cmd_check()

    axis = argv[1]
    if len(argv) < 3:
        print(USAGE)
        return BAD
    val = argv[2]
    if axis == "panel":
        if not re.fullmatch(r"\d+\.\d+\.\d+", val):
            print("面板版号要 x.y.z，收到 %r" % val)
            return BAD
        changed = set_panel(val)
    elif axis == "app":
        if not re.fullmatch(r"\d+\.\d+\.\d+", val):
            print("APP 版号要 x.y.z，收到 %r" % val)
            return BAD
        changed = set_app(val)
    elif axis == "api":
        if not re.fullmatch(r"\d+", val):
            print("接口级别要整数，收到 %r" % val)
            return BAD
        changed = set_api(int(val))
    else:
        print(USAGE)
        return BAD

    if not changed:
        print("已经是 %s，无需改动" % val)
        return OK
    for c in changed:
        print("已更新 " + c)
    print("下一步：python -m pytest tests/test_static_boot.py -q")
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
