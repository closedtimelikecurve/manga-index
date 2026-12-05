# -*- coding: utf-8 -*-
"""开机自启（`desktop/autostart.py`）的守卫。

守四件事，每一件在界面上都看不出来、出问题却只能靠"下次登录"发现的：

1. **命令行必须带引号**。`Index Desktop.exe` 含空格，写进 Run 键不加引号会被 Windows
   拆成 `...\\Index` 与 `Desktop.exe` 两个参数，表现是登录后什么都没发生；
2. **`on` 判的是"指向当前 exe"，不是"有值"**。用户挪过目录后，旧路径还在注册表里，
   把它当"已开启"就是在骗人；
3. **`stale` 必须能报出来**。这是唯一能把"我明明勾了"和"实际没起"对上的信号；
4. **源码态不许写**。写进去的是一个 python 进程，登录后闪一个黑框，比没有更糟。

测试替身换掉 `winreg`（`autostart._winreg`），不碰开发机真实的 HKCU\\...\\Run——
那上面可能正挂着用户自己的开机自启项。
"""
import os
import sys

import pytest

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROG_DIR, "desktop"))

import autostart  # noqa: E402 —— 必须在 sys.path 补上 desktop/ 之后


class _FakeKey:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeReg:
    """够 `autostart` 用的一组最小 winreg 语义：一个 dict 存值。"""

    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1
    KEY_SET_VALUE = 2

    def __init__(self):
        self.values = {}
        self.opened = []

    def OpenKey(self, root, path, _reserved=0, access=None):
        if path != autostart.RUN_KEY:
            raise OSError("no key")
        self.opened.append(access)
        return _FakeKey()

    def CreateKeyEx(self, root, path):
        return _FakeKey()

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise OSError("no value")
        return self.values[name], self.REG_SZ

    def SetValueEx(self, key, name, _reserved, _kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


@pytest.fixture()
def reg(monkeypatch):
    fake = _FakeReg()
    monkeypatch.setattr(autostart, "_winreg", lambda: fake)
    return fake


# ---------------------------------------------------------------- 命令行拼装

def test_command_quotes_path_with_spaces():
    """含空格的路径不加引号会被拆成两个参数——登录后静默失败，连报错都没有。"""
    cmd = autostart.command(r"C:\Program Files\Index\Index Desktop.exe")
    assert cmd == '"C:\\Program Files\\Index\\Index Desktop.exe" --autostart'


def test_command_empty_when_not_frozen():
    """源码态没有可自启的实体：返回空串，让 `enable()` 走拒绝分支而不是写个假路径。"""
    assert autostart.command("") == ""


def test_command_carries_autostart_flag():
    """`--autostart` 是"这次是登录拉起"的唯一凭据；没有它，静默启动就无从判断，
    而手动双击时必须正常开窗。"""
    assert autostart.command(r"C:\a\b.exe").endswith(" --autostart")


# ---------------------------------------------------------------- 状态判定

def test_state_not_supported_outside_frozen(monkeypatch, reg):
    monkeypatch.setattr(autostart, "exe_path", lambda: "")
    st = autostart.state()
    assert st["supported"] is False
    assert st["on"] is False


def test_state_off_when_no_value(reg):
    st = autostart.state(exe=r"C:\app\Index Desktop.exe")
    assert st["supported"] is True
    assert st["on"] is False
    assert st["stale"] is False


def test_state_on_after_enable(reg):
    exe = r"C:\app\Index Desktop.exe"
    ok, _msg = autostart.enable(exe)
    assert ok
    st = autostart.state(exe)
    assert st["on"] is True
    assert st["stale"] is False
    assert st["value"] == st["expected"]


def test_state_stale_when_path_moved(reg):
    """换个位置之后旧路径还挂着：这时不能说"已开启"，否则用户以为在跑。"""
    autostart.enable(r"C:\old\Index Desktop.exe")
    st = autostart.state(r"D:\new\Index Desktop.exe")
    assert st["on"] is False
    assert st["stale"] is True
    assert "C:\\old" in st["value"]


def test_enable_rewrites_stale_value(reg):
    """再勾一次就要把旧路径改写成现在的——这是修好 stale 的唯一动作。"""
    autostart.enable(r"C:\old\Index Desktop.exe")
    autostart.enable(r"D:\new\Index Desktop.exe")
    st = autostart.state(r"D:\new\Index Desktop.exe")
    assert st["on"] is True
    assert st["stale"] is False


# ---------------------------------------------------------------- 开关

def test_disable_is_idempotent(reg):
    """本来就没有也算成功：这个动作会被"恢复默认"顺手调一次，不能报错。"""
    ok, msg = autostart.disable()
    assert ok
    assert "本来就没有" in msg
    autostart.enable(r"C:\app\Index Desktop.exe")
    assert autostart.disable()[0] is True
    assert reg.values == {}


def test_enable_refuses_without_exe(reg):
    """源码态/空路径：拒绝并说明原因，不写一条指向 python 的启动项。"""
    ok, msg = autostart.enable("")
    assert ok is False
    assert "源码态" in msg
    assert reg.values == {}


def test_disable_asks_for_write_access(reg):
    """删值必须显式要 KEY_SET_VALUE。

    `OpenKey` 的默认 access 是 `KEY_READ`，用只读句柄去 `DeleteValue` 会回
    `[WinError 5] 拒绝访问`——而这个错在假注册表里永远不会出现，只有在真机上点一次
    「取消开机自启」才会看见。所以这里把 access 记下来断言，别让回归悄悄溜过去。
    """
    autostart.enable(r"C:\app\Index Desktop.exe")
    reg.opened.clear()
    assert autostart.disable()[0] is True
    assert reg.opened == [2]


def test_sync_never_raises(reg, monkeypatch):
    """`sync()` 挂在"保存设置"那条路上，抛出去会让用户以为设置没保存。"""
    def boom(*_a, **_k):
        raise RuntimeError("注册表炸了")

    monkeypatch.setattr(autostart, "enable", boom)
    ok, msg = autostart.sync(True)
    assert ok is False
    assert "注册表炸了" in msg


def test_value_name_is_readable(reg):
    """值名要能在任务管理器「启动」里认出来是谁——用应用名，不用下划线代码名。"""
    assert autostart.VALUE_NAME == "Index Desktop"
    autostart.enable(r"C:\app\Index Desktop.exe")
    assert list(reg.values) == ["Index Desktop"]
