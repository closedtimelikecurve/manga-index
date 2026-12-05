# -*- coding: utf-8 -*-
"""desktop/autostart.py —— 登录 Windows 后自动启动控制台（HKCU 的 Run 键）。

## 为什么是注册表 Run，而不是启动文件夹

启动文件夹（`shell:startup`）要落一个 `.lnk`：写快捷方式得走 COM（`win32com`）或者
起一个 `powershell -Command` 子进程。两条路都是为了**一行注册表值**去引一个新依赖／
一个新进程。`HKCU\\...\\CurrentVersion\\Run` 用标准库 `winreg` 三行就能读写，而且
**不需要管理员**——只有 HKLM 才要提权，而这里要的只是"当前用户登录之后启动"。

## 为什么非 `sys.frozen` 一律判不支持

源码态的 `sys.executable` 是 python.exe、`argv[0]` 是 `desktop/app_shell.py`。按这套写进
Run 键，下次登录会闪一个黑框 Python 进程，用户根本认不出那是这个应用——比没有自启更糟。
所以 `state()["supported"]` 在源码态是 False，前端据此说明原因，而不是写一条假的自启。

## 为什么存完整命令行而不是只存 exe 路径

Run 键的值是一整条命令行，Windows 直接拿它 `CreateProcess`。`Index Desktop.exe` 含空格，
不加引号会被拆成 `C:\\index\\_app\\Index` + `Desktop.exe` 两个参数——表现是"登录之后
什么都没发生"，任务管理器里连个错误都看不到。所以 `command()` 负责加引号，`state()`
负责把注册表里的原值与应写的值比一遍：对不上就报 `stale`，让设置面板能提示
"你挪过 exe 位置 / 装了两份，重新勾一次"。
"""
import os
import sys

VALUE_NAME = "Index Desktop"
"""Run 键下的值名。用应用名而不是 `index_desktop`：任务管理器的「启动」标签页里
显示的就是这个名字，用户要关自启时能一眼认出来是自己勾的那条。"""

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
"""HKCU 下的 Run 键。写它不需要管理员权限。"""


def _winreg():
    """拿到 winreg 模块；非 Windows 返回 None（模块本身不存在，不是配置问题）。"""
    try:
        import winreg
    except ImportError:
        return None
    return winreg


def exe_path():
    """当前这个壳的 exe 绝对路径。源码态返回空串——表示"没有可自启的实体"。"""
    if not getattr(sys, "frozen", False):
        return ""
    return os.path.abspath(sys.argv[0])


def command(exe=None):
    """Run 键里该写的整条命令。路径含空格必须加引号，否则会被拆成两个参数。

    `--autostart` 这个开关是给 `app_shell` 认的：只有登录拉起的那一次才允许"直接收进
    托盘"。手动双击时那个参数不存在，所以不会出现"我点开图标，窗口一闪就没了"。
    """
    target = exe if exe is not None else exe_path()
    if not target:
        return ""
    return '"%s" --autostart' % os.path.abspath(target)


def read():
    """注册表里当前的值；没有这条、或者读不了，都返回空串。"""
    reg = _winreg()
    if reg is None:
        return ""
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _kind = reg.QueryValueEx(key, VALUE_NAME)
    except OSError:                        # 值不存在、键不存在、权限问题，一律当"没有"
        return ""
    return str(value or "")


def state(exe=None):
    """给设置面板用的事实：能不能设、现在设没设、注册表里那条指向谁。

    三个字段缺一不可：
      * `on`        —— 注册表那条**就是**当前 exe（不是"有值"就算开）；
      * `stale`     —— 有值但对不上：用户挪过位置或装过两份。这时不能说"已开启"，
                       否则他以为生效了，登录后起的却是另一个（可能已不存在的）路径；
      * `supported` —— 源码态/非 Windows 为 False，前端据此禁用勾选框并给原因。
    """
    target = exe if exe is not None else exe_path()
    want = command(target)
    have = read()
    return {
        "supported": bool(target) and _winreg() is not None,
        "on": bool(want) and have.strip().lower() == want.strip().lower(),
        "stale": bool(have) and bool(want) and have.strip().lower() != want.strip().lower(),
        "value": have,
        "expected": want,
        "exe": target,
        "valueName": VALUE_NAME,
    }


def enable(exe=None):
    """写 Run 键 → (ok, message)。"""
    target = exe if exe is not None else exe_path()
    reg = _winreg()
    if reg is None:
        return False, "这个系统上没有 winreg，无法设置开机自启"
    if not target:
        return False, "只有打包版（Index Desktop.exe）能设开机自启；源码态启动的进程下次登录复现不了"
    cmd = command(target)
    try:
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            reg.SetValueEx(key, VALUE_NAME, 0, reg.REG_SZ, cmd)
    except OSError as e:
        return False, "写入启动项失败：%s" % e
    return True, "已设置开机自启：登录后启动 %s" % os.path.basename(target)


def disable():
    """删 Run 键值 → (ok, message)。本来就没有也算成功——这个操作必须幂等。"""
    reg = _winreg()
    if reg is None:
        return False, "这个系统上没有 winreg"
    try:
        # `OpenKey` 默认只要 KEY_READ，拿这种句柄去 `DeleteValue` 会被拒（WinError 5
        # 拒绝访问）。想删就必须显式要 KEY_SET_VALUE —— 这一步在源码态跑测试是看不出来的，
        # 只有真去删一次才发现，所以这里把权限写死，别省。
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
            try:
                reg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                return True, "本来就没有设置开机自启"
    except OSError as e:
        return False, "删除启动项失败：%s" % e
    return True, "已取消开机自启"


def sync(enabled, exe=None):
    """按开关落一次注册表 → (ok, message)。**永不抛**：它挂在"保存设置"那条路上，
    这里抛出去，用户看到的是"设置没保存"（其实偏好已经写好了）。"""
    try:
        return enable(exe) if enabled else disable()
    except Exception as e:                 # noqa: BLE001
        return False, "同步启动项失败：%s" % e
