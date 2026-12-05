# -*- coding: utf-8 -*-
"""desktop/winz.py —— 窗口层级纠偏。

守的是**不变量**，不是实现细节：这个壳在任何时候都不该有置顶窗口。
用户报的「控制台窗口永远压在面板窗口上面」就是 `WS_EX_TOPMOST` 被某条路径设上去
之后一直生效导致的（详见 `desktop/winz.py` 的 docstring），所以这里断言的是：

1. 入口在拿不到句柄/不在 Windows 上时安静返回，不抛（壳不许因为纠偏失败起不来）；
2. `demote_all()` 不会碰别的进程的窗口（只按 pid 筛）——这条只能靠"句柄 0 不动作"和
   `topmost_windows()` 的结构来间接守；
3. 接线在：`panelwin` 显示面板、`tray` 叫回控制台、`app_shell` 起守护，三处都不能漏。

第 3 条是源码断言。这一层没有单元测试能覆盖的等价物：真置顶要靠 Win32 现场制造，
而 `tests/` 里伪造 HWND 只会造出一个绿得很假的用例（之前假注册表就骗过了
`DeleteValue` 的权限问题，同一个教训）。
"""
import ctypes
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESKTOP = os.path.join(HERE, "desktop")
if DESKTOP not in sys.path:
    sys.path.insert(0, DESKTOP)

import winz  # noqa: E402


def test_hwnd_for_none_is_zero():
    """没有窗口对象时返回 0——调用方用它当"跳过"，不允许多一层 None 判断。"""
    assert winz.hwnd_for(None) == 0


def test_hwnd_for_unknown_window_is_zero():
    """句柄拿不到就等于 0。pywebview 换版本后 `BrowserView.instances` 的键会变，
    这时**不能抛**：面板该照常显示，只是少了纠偏那一层。"""
    class Fake:
        uid = "no-such-uid"

    assert winz.hwnd_for(Fake()) == 0


def test_clear_topmost_ignores_zero():
    """句柄 0 是"没有窗口"，不是错误，也不该去调 Win32。"""
    assert winz.clear_topmost(0) is False


def test_raise_window_ignores_zero():
    assert winz.raise_window(0) is False


def test_show_forward_accepts_none():
    """窗口已销毁时（closed 之后又点了打开）不能抛。"""
    assert winz.show_forward(None) in (True, False)


def test_topmost_windows_is_a_list():
    """返回值类型要稳定：调用方直接 `sum(1 for ...)`，返回 None 会炸。"""
    assert isinstance(winz.topmost_windows(), list)


def test_demote_all_returns_int():
    assert isinstance(winz.demote_all(), int)


def test_pid_is_int():
    assert isinstance(winz._pid(), int)


def test_guard_start_stop_roundtrip():
    """守护线程必须能起、能停，且重复 start 不叠线程（否则每开一次面板多一条循环）。"""
    started = winz.start_guard(interval=0.05)
    try:
        assert isinstance(started, bool)
        if started:
            first = winz._guard_thread()
            assert first is not None
            winz.start_guard(interval=0.05)
            assert winz._guard_thread() is first, "重复 start 叠出了第二条守护线程"
    finally:
        winz.stop_guard()


def test_constants_match_win32():
    """这几个值写错了不会报错，只会静默不生效——钉住它们。"""
    assert winz.HWND_NOTOPMOST == -2
    assert winz.HWND_TOP == 0
    assert winz.GWL_EXSTYLE == -20
    assert winz.WS_EX_TOPMOST == 0x00000008
    assert winz.SWP_NOACTIVATE == 0x0010


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows 上有 user32")
def test_signatures_are_pinned():
    """`_user32()` 必须把 HWND 参数钉成指针宽度。

    这条是本模块最重要的一行测试：HWND 在 64 位上不声明 argtypes 会被按 `c_int`
    截断，`SetWindowPos` 于是作用在一个不存在的窗口上——返回值非 0、exstyle 不变。
    我第一次交付时"探针能清掉、打包版清不掉"就是它：探针自己设了 argtypes，
    而 `ctypes.windll.user32` 是进程级缓存，产品代码沾了探针的光。
    """
    u = winz._user32()
    assert u is not None
    assert u.SetWindowPos.argtypes[0] is ctypes.c_void_p, "HWND 参数没钉成指针宽度"
    assert u.SetWindowPos.argtypes[1] is ctypes.c_void_p
    assert u.GetWindowLongW.argtypes[0] is ctypes.c_void_p
    assert u.EnumWindows.restype is ctypes.c_bool


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows 上有 user32")
def test_clear_topmost_checks_return_value():
    """句柄不存在时必须回 False。以前这里无条件 True，守护线程"在干活"和"白干"
    看起来一模一样，把打包版里的截断 bug 藏了整整一轮。"""
    assert winz.clear_topmost(0x7FFFFFFF) is False


def test_demote_all_stacks_below_a_peer(monkeypatch):
    """清掉置顶位之后必须再压一层——这是用户"永远压在面板上面"的第二半。

    实测：清完 `WS_EX_TOPMOST` 的控制台 exstyle 已经是 `0x50100`，但 z-rank 仍在
    面板之上（清位那一刻它被留在"置顶压回普通层"的最前位）。所以 `demote_all()`
    要在同一个 peer 列表里把这个窗口插到另一个窗口之下。

    这里用假 user32 验证**调用参数**：`hWndInsertAfter` 必须是同进程的另一个窗口；
    没有 peer 时不许动（否则单窗口场景会把控制台沉到浏览器底下）。
    """
    calls = []

    class _FakeU(object):
        def SetWindowPos(self, *a):
            calls.append(a)
            return True

    monkeypatch.setattr(winz, "_user32", lambda: _FakeU())
    peers = [(111, 0x0008), (222, 0x0000)]
    assert winz._restack_below(111, peers) is True
    assert calls[-1][0] == 111 and calls[-1][1] == 222, "没用同进程的另一个窗口当 peer"
    calls[:] = []
    assert winz._restack_below(111, [(111, 0x0008)]) is False, "没有 peer 时不该动"
    assert calls == []


def _read(rel):
    with open(os.path.join(HERE, rel), "r", encoding="utf-8") as fh:
        return fh.read()


@pytest.mark.parametrize("rel,needles", [
    ("desktop/panelwin.py", ["import winz", "winz.show_forward(self._win)", "winz.show_forward(win)"]),
    ("desktop/tray.py", ["import winz", "winz.show_forward(win)"]),
    ("desktop/app_shell.py", ["import winz", "winz.start_guard()", "winz.stop_guard()"]),
])
def test_wiring(rel, needles):
    """三条显示路径都要接上：开面板、切面板、从托盘叫回控制台。

    漏掉任何一条，那个窗口就还是会被置顶的控制台压住——用户的"永远"正是这么来的。
    """
    src = _read(rel)
    for needle in needles:
        assert needle in src, "%s 里缺少 %r" % (rel, needle)


def test_no_topmost_request_anywhere():
    """反向断言：**没有任何地方主动把窗口设成置顶**。

    `on_top=True` 或 `HWND_TOPMOST` 只要出现一处，就会把刚修好的不变量又破坏掉，
    而那种改动看起来非常"合理"（"让控制台不被盖住"），所以钉死。
    """
    targets = ["desktop/panelwin.py", "desktop/tray.py", "desktop/app_shell.py",
               "desktop/pageopts.py"]
    for rel in targets:
        src = _read(rel)
        assert "on_top=True" not in src, rel
        assert "HWND_TOPMOST" not in src, rel
