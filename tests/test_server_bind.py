# -*- coding: utf-8 -*-
"""端口绑定与"无人值守不能卡死"。

来由（2026-10-31 实测）：点"一键重启"后面板整体消失，8766 直接没人监听。
根因两处叠在一起——
  1. Windows 上 `os.execv` 是"新进程起来 + 旧进程退出"，两者短暂重叠，新进程立刻
     bind 会撞上还没释放的监听 socket；
  2. 撞上之后 `_bind_one` 走 strict 分支，`input("按回车键退出…")` 在后台进程里
     抛 `EOFError`，把进程打崩，连错误都来不及进日志。
本文件钉住"重试能吃掉重叠窗口"和"非交互环境绝不等回车"两条。
"""
import sys

import services.server as server


def test_bind_retries_through_execv_overlap(monkeypatch):
    """前两次 OSError、第三次成功 → 必须重试成功（execv 新旧进程重叠时的真实形态）。"""
    calls = {"n": 0}

    def fake_make(port, host):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError(10048, "address already in use")
        return "SRV"

    monkeypatch.setattr(server, "_make_server", fake_make)
    monkeypatch.setattr(server, "_BIND_WAIT", 0.0)

    assert server._bind_one(8766, "0.0.0.0", strict=True) == "SRV"
    assert calls["n"] == 3, calls


def test_bind_gives_up_after_retries(monkeypatch):
    """端口真的被别的程序占着 → 重试用尽后返回 None（交给调用方退出），且只打印不等待。"""
    def always_busy(port, host):
        raise OSError(10048, "address already in use")

    monkeypatch.setattr(server, "_make_server", always_busy)
    monkeypatch.setattr(server, "_BIND_WAIT", 0.0)
    monkeypatch.setattr(server, "_wait_enter", lambda: None)

    assert server._bind_one(8766, "0.0.0.0", strict=True) is None


def test_wait_enter_never_blocks_without_tty(monkeypatch):
    """非 tty（启动器/execv 拉起的进程）绝不许 input()：EOFError 会把进程打崩。"""
    class NoTTY:
        def isatty(self):
            return False

    def boom(*_a, **_kw):
        raise AssertionError("非交互环境不该调 input()")

    monkeypatch.setattr(sys, "stdin", NoTTY())
    monkeypatch.setattr("builtins.input", boom)
    server._wait_enter()                     # 不抛即通过


def test_wait_enter_swallows_eof(monkeypatch):
    """就算是 tty，input 抛 EOFError（stdin 已关闭）也不能把进程带崩。"""
    class TTY:
        def isatty(self):
            return True

    def eof(*_a, **_kw):
        raise EOFError()

    monkeypatch.setattr(sys, "stdin", TTY())
    monkeypatch.setattr("builtins.input", eof)
    server._wait_enter()
