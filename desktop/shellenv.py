# -*- coding: utf-8 -*-
"""desktop/shellenv.py —— 桌面壳的路径解析与运行时基座绑定。

## 它现在干什么

`desktop/app_shell.py`（打包成 `Index Desktop.exe`）需要一组"运行时事实"：
程序根目录、解释器路径、三个实例的端口、三个子进程句柄槽位。这些东西住在
`desktop/rt.py`，而 `rt.py` 要先知道**这道壳在哪个目录**才能定位 `config.json`、
`_state/`、`static/`。

所以分工是：

  * `resolve_root()` / `app_root()` —— 纯函数，回答"项目根在哪"（可单测、无副作用）；
  * `prepare()` —— 把项目根塞进 `sys.path`，好让 `desktop/api.py` 顶层那句
    `from services import roles` 能落地；
  * `bind()` —— `prepare()` 之后 import `rt` / `procs`，返回 `(core, proc)` 这对基座。

## 3.9.50 的下线说明

此前 `bind()` 返回的是 `launcher_core` / `launcher_proc`——旧 tkinter 启动面板
（`Index.exe`）的两个模块。旧启动器整份删除后，壳改成 `desktop/rt.py`（运行时事实）
+ `desktop/procs.py`（进程侧操作），依赖方向单向：`app_shell → instances/svcctl/tray
→ procs → rt`。

**旧代码里那个 `sys.argv[0]` 回填已经不需要了**：`launcher_core.APP_DIR` 取
`os.path.dirname(os.path.abspath(sys.argv[0]))`，而 `PORT`/`PY` 全是导入期求值，
所以必须先回填再 import。`rt.py` 的 `APP_DIR` 直接调 `app_root()`（冻结态取 exe 目录、
源码态向上探测），一次算准，没有那个时序陷阱。

用法：`python desktop/app_shell.py`（源码态）；打包见 `desktop/AppShell.spec`。
"""
import os
import sys

# 向上探测的层数上限：desktop/ → 项目根 只有 1 层，留余量给打包后的 _MEIPASS 布局
_MAX_UP = 6


def resolve_root(start=None):
    """从 start（默认本文件所在目录）向上找到同时含 app.py 与 VERSION 的目录；找不到返回 None。"""
    cur = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    for _ in range(_MAX_UP):
        if (os.path.exists(os.path.join(cur, "app.py"))
                and os.path.exists(os.path.join(cur, "VERSION"))):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
    return None


def app_root():
    """项目根：冻结态取 exe 所在目录（`Index Desktop.exe` 必须与 app.py 同目录），源码态向上探测。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return resolve_root(here) or here


def prepare():
    """把项目根塞进 `sys.path`，返回它。

    必须在**任何** `from services import ...` 之前调用：`desktop/api.py` 顶层就
    `from services import roles`，而 `python desktop/app_shell.py` 时 `sys.path[0]`
    是 `desktop/`、不是项目根，那行会 `ModuleNotFoundError: No module named 'services'`。
    打包态下 `_MEIPASS` 里已经带了 services，塞项目根本身也无害。
    """
    root = app_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


def bind():
    """`prepare()` 之后 import 运行时基座，返回 (rt, procs)。

    两个模块都必须在根目录进 `sys.path` 之后才能 import：`rt` 会 `import shellenv`
    （同级目录，靠 `sys.path[0]` 是 desktop/ 命中），`procs` 会 `import rt`。
    """
    prepare()
    if "desktop" not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import rt
    import procs
    return rt, procs
