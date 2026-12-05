# -*- coding: utf-8 -*-
"""desktop/rt.py —— 桌面壳的运行时基座：程序目录、端口、解释器、进程槽位、故障日志。

## 为什么有这个模块（3.9.50 起）

3.9.49 之前桌面壳把 launcher_core.py / launcher_proc.py 当底座——那是 tkinter
启动面板 `Index.exe` 的两个模块。3.9.50 下线旧启动器与浏览器前端后，那两个模块整份删掉，
壳不能跟着失血：这里把壳**真正用到**的四样东西原样留住——

  * `APP_DIR`（devops / prefs / tray / instances 都拿它定位 `_state/` `static/`）；
  * `PORT` / `REMOTE_PORT`（三个实例的端口来源，本地 8765、远程 8766）；
  * `PROC`（三个实例的 Popen 句柄槽位，`instances.status()` 靠 `poll()` 判 `owned`）。

进程启停那一摊（netstat 探测、`_spawn` 四步、taskkill、子进程日志）搬进
`desktop/procs.py`——它只 import 本模块，依赖方向单向。

## 与旧 `launcher_core` 的三处差异（都是删掉启动面板换来的）

1. `APP_DIR` 不再取 `os.path.dirname(sys.argv[0])`。那个写法是为了让 tkinter 面板冻结后
   找到**同目录**的 `app.py`（冻结后 `__file__` 指向 `_MEIPASS`）。壳这边
   `desktop/shellenv.py::app_root()` 判得更准（冻结态取 exe 目录、源码态向上探测到
   同时含 `app.py` 与 `VERSION` 的那层），直接复用，省掉"先回填 argv[0] 再 import"
   的时序陷阱——旧代码里每一个新模块都要在注释里重复一遍那个陷阱。
2. 日志落点从 `_logs/Index_error.log` 改成 `_logs/shell.log`：前者是旧启动面板的名字，
   壳自己的故障不该写进一个已经不存在的程序的文件里。
3. `PROC` 一次给全 `local` / `remote` / `test` 三槽。旧代码只有前两个键，测试实例每次
   启动前要先 `setdefault("test", None)`（`instances.ensure_test_slot`）——那是"别人的
   字典里少一个键"造成的额外一层，现在没有了。
"""
import json
import os
import shutil
import sys
import traceback

import shellenv

APP_DIR = shellenv.app_root()
"""程序根目录：`Index Desktop.exe` 必须与 `app.py` 同目录（见 `desktop/shellenv.py`）。"""

FROZEN = bool(getattr(sys, "frozen", False))

CREATE_NO_WINDOW = 0x08000000
"""Popen 用：拉起的子服务不要弹黑框（Windows 专用常量，非 Windows 上无害）。"""

REMOTE_PORT = 8766
"""远程服务专用端口（独立进程，与本地并行互不影响）。"""


RUNTIME_DIR_NAME = "runtime"
"""安装包随身解释器的目录名（位于 `APP_DIR` 下，即 `runtime\\python.exe`）。

## 为什么要有这一条（安装包，2026-12-05）

打包版此前的唯一解释器来源是**系统** PATH：`Index Desktop.exe` 装好了，用户机上
没有 Python 3 就整个面板起不来，报「未检测到系统 Python」。安装包既然把依赖也塞进去，
就必须自带解释器；`find_python` 不认它，那份解释器就只是一个占空间的目录。

## 为什么排在 PATH 之前

随包解释器与 `Lib\\site-packages` 里那一套 wheel 是**同一次构建、同一批版本**，它跑
`app.py` 的行为是可复现的；用户机上那个 Python 是未知版本——可能是 3.8（`match`
语法直接崩）、可能是 3.13 但没装 pillow。先试自己带的，才叫"安装包"。

顺序仍是"随包 → PATH → 常见安装位"，不是"只认随包"：源码态的开发者机上没有
`runtime\\` 目录，这条路自己让开；打包版万一被用户删了 `runtime\\`，也还能退回系统
Python，而不是整机报废。
"""


def _bundled_python():
    """随包解释器路径；不存在返回 None（源码态永远是 None）。

    只要 `python.exe`：`pythonw.exe` 在这里不能用——`procs._spawn` 已经把子进程的
    stdout/stderr 接到 `_logs/panel_<port>.out.log` 并用 `CREATE_NO_WINDOW` 隐藏窗口，
    而 `pythonw.exe` 没有控制台、写 stdout 会直接抛 `OSError`，那反而把日志弄丢。
    """
    p = os.path.join(APP_DIR, RUNTIME_DIR_NAME, "python.exe")
    return p if os.path.exists(p) else None


def find_python():
    """找一个能跑 `app.py` 的 Python：源码态就是自己，冻结态优先随包解释器再退系统。

    冻结态下 `sys.executable` 是 `Index Desktop.exe`（不是解释器），拿它起子进程会把
    壳自己再开一遍。找不到返回 None——`procs._spawn` 会把"未检测到系统 Python"
    原样报上去，而不是抛异常。
    """
    if not FROZEN:
        return sys.executable
    bundled = _bundled_python()
    if bundled:
        return bundled
    for name in ("pythonw.exe", "python.exe"):
        p = shutil.which(name)
        if p:
            return p
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", "")):
        if not base:
            continue
        for name in ("pythonw.exe", "python.exe"):
            p = os.path.join(base, "Python", name)
            if os.path.exists(p):
                return p
    return None


PY = find_python()
"""子服务用的解释器路径；None = 这台机器上找不到（打包版才会出现）。"""


def log_error(msg):
    """壳自己的故障日志：`_logs/shell.log`，超过 2 MB 轮转成 `.old`。永不抛。"""
    try:
        path = os.path.join(APP_DIR, "_logs", "shell.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            if os.path.exists(path) and os.path.getsize(path) > 2 * 1024 * 1024:
                os.replace(path, path + ".old")
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(msg.rstrip() + "\n")
    except Exception:                          # noqa: BLE001 —— 记日志失败不能再抛出去
        return


def load_port():
    """config.json 里的 `port`（0 < p < 65536 才算），坏文件/缺键回 8765。"""
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
            p = int(json.load(f).get("port", 8765))
        if 0 < p < 65536:
            return p
    except Exception:                          # noqa: BLE001 —— 配置坏了不该拦住启动
        return 8765
    return 8765


def local_port():
    """本地服务端口：8766 为远程专用，本地固定让位（config 漂移时指回 8765）。"""
    p = load_port()
    return 8765 if p == REMOTE_PORT else p


PORT = local_port()
"""本地服务端口（显示与本地启停检测均用此端口）。"""

PROC = {"local": None, "remote": None, "test": None}
"""三个实例的子进程句柄；`None` = 这台壳没拉起过（不代表端口没在监听）。"""


def load_token():
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
            return str(json.load(f).get("token", "") or "").strip()
    except Exception:                          # noqa: BLE001 —— 没有 token 就是空
        return ""


def _has_paired_devices():
    """`_state/pair_devices.json` 是否有设备记录（主令牌为空时用它决定要不要兜底生成）。"""
    try:
        with open(os.path.join(APP_DIR, "_state", "pair_devices.json"), encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and bool(data)
    except Exception:                          # noqa: BLE001 —— 没配对过就是 False
        return False


def ensure_remote_token():
    """远程模式启动前保证 config.json 已设置 token：为空则自动生成并写回。

    返回 `(token, 是否新生成)`。写入失败不阻塞——`app.py` 侧对 `--host 0.0.0.0`
    仍有兜底（那里会再生成一次并落盘），壳这边只负责"别让手机拿到空口令"。
    """
    tk = load_token()
    if tk:
        return tk, False
    if _has_paired_devices():
        return "", False
    tk = "bks-" + __import__("secrets").token_hex(12)
    try:
        path = os.path.join(APP_DIR, "config.json")
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                cfg = {}
        except Exception:                      # noqa: BLE001 —— 文件坏了就从空字典重写
            cfg = {}
        cfg["token"] = tk
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:                          # noqa: BLE001
        log_error("远程访问令牌写入 config.json 失败（本次令牌仅存在于内存）：\n"
                  + traceback.format_exc())
    return tk, True


TS_EXE = None
for _p in (r"C:/Program Files/Tailscale/tailscale.exe", shutil.which("tailscale")):
    if _p and os.path.exists(_p):
        TS_EXE = _p
        break


ST = {"remote": False, "tail_ip": "", "ts_url": "", "busy": False, "note": ""}
"""远程实例的 Tailscale 状态（只给托盘/控制台文案用，不落盘）。"""
