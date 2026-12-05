# -*- coding: utf-8 -*-
"""`desktop/procs.py`（三个服务实例的进程侧操作）的判据。

来由：3.9.50 把旧 tkinter 启动面板整份下线，launcher_proc.py 里那套"清旧进程 →
落子进程日志 → 等端口就绪 → 核验监听者"四步搬到了 `desktop/procs.py`。搬动本身
不出 bug，但**这四步每一条都是踩坑换来的**，所以它们连同判据一起搬过来：

1. `_spawn` 必须把子进程 stdout/stderr 接到 `_logs/panel_<port>.out.log`——
   从前 `Popen` 不重定向，端口被占时子进程打印的「端口被占用」全丢进虚空，
   启动器只能说"服务没起来"，重启失败因此长期无法定位；
2. `_spawn_failed` 的提示里必须带日志尾巴——那才是失败的真因；
3. `_netstat_local_addr` 只认本地地址列：整行匹配会把 `0.0.0.0:0` 误算成监听地址；
4. `local_port()` 让位：config 里写成 8766 时本地必须回 8765，否则远程实例绑不上。

渲染类（tkinter 画布、面板卡片、图标）的用例随旧面板一起删除——它们守的东西已经不存在。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "desktop"))

import procs  # noqa: E402
import rt  # noqa: E402


# ---------------- 端口解析 ----------------

def test_local_port_yields_remote_port(monkeypatch):
    """config 里端口写成 8766 时本地必须让位到 8765——两个实例同端口会互相踢。"""
    monkeypatch.setattr(rt, "load_port", lambda: 8766)
    assert rt.local_port() == 8765

    monkeypatch.setattr(rt, "load_port", lambda: 9001)
    assert rt.local_port() == 9001


def test_netstat_local_addr_parsing():
    """只认「TCP … LISTENING」，且取第 2 列（本地地址）。

    整行匹配 `:8765` 会把 `0.0.0.0:0` 这类外部地址列也算进来，
    于是 `listening_pids()` 杀错进程。
    """
    ok = "  TCP    127.0.0.1:8765         0.0.0.0:0              LISTENING       4321"
    ext = "  TCP    127.0.0.1:8765         127.0.0.1:51000        ESTABLISHED     4321"
    assert procs._netstat_local_addr(ok) == "127.0.0.1:8765"
    assert procs._netstat_local_addr(ext) is None
    assert procs._netstat_local_addr("") is None


def test_port_now_reports_config_each_time(monkeypatch):
    """显式端口优先；不传就每次重读 config（端口漂移不能靠导入期的值）。"""
    assert procs._port_now(9002) == 9002
    monkeypatch.setattr(rt, "load_port", lambda: 9100)
    assert procs._port_now() == 9100


# ---------------- 拉起：输出必须有落点 ----------------

def test_spawn_redirects_child_output_to_log(tmp_path, monkeypatch):
    """`_spawn` 必须把子进程 stdout/stderr 接到 `_logs/panel_<port>.out.log`。"""
    captured = {}

    class FakeProc:
        pid = 4242
        returncode = None

        def poll(self):
            return None

        def kill(self):
            pass

    def fake_popen(argv, **kw):
        captured["argv"] = argv
        captured["kw"] = kw
        captured["name"] = getattr(kw.get("stdout"), "name", None)
        return FakeProc()

    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    (tmp_path / "app.py").write_text("# stub\n", encoding="utf-8")   # _spawn 会核这个文件
    monkeypatch.setattr(rt, "PY", "python")
    monkeypatch.setattr(procs, "_stop_proc", lambda *a, **k: None)
    monkeypatch.setattr(procs, "wait_port_ready", lambda *a, **k: True)
    monkeypatch.setattr(procs, "listening_pids", lambda **k: {"4242"})
    monkeypatch.setattr(procs.subprocess, "Popen", fake_popen)

    ok, msg = procs._spawn("local", 8765, ["--port", "8765"])
    assert ok, msg
    assert captured["kw"]["stderr"] is procs.subprocess.STDOUT, "stderr 没并到 stdout，输出会丢一半"
    assert str(captured["name"]).endswith("panel_8765.out.log"), captured["name"]


def test_spawn_rejects_missing_python(tmp_path, monkeypatch):
    """找不到解释器时回人话，不抛——调用方是窗口里的一个按钮。"""
    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    monkeypatch.setattr(rt, "PY", None)

    ok, msg = procs._spawn("local", 8765, [])
    assert not ok and "Python" in msg, msg


def test_spawn_rejects_missing_app_py(tmp_path, monkeypatch):
    """壳与 `app.py` 必须同目录；缺了就直说，别让人对着"点了没反应"猜。"""
    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    monkeypatch.setattr(rt, "PY", "python")

    ok, msg = procs._spawn("local", 8765, [])
    assert not ok and "app.py" in msg, msg


def test_spawn_detects_foreign_listener(tmp_path, monkeypatch):
    """端口上的人不是本进程 → 杀掉并报「被其他程序占用」。

    只 `port_open()` 判不出来：别的程序听着它也是 True。
    """
    class FakeProc:
        pid = 4242
        returncode = None

        def poll(self):
            return None

        def kill(self):
            pass

    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    (tmp_path / "app.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(rt, "PY", "python")
    stopped = []
    monkeypatch.setattr(procs, "_stop_proc", lambda *a, **k: stopped.append(a))
    monkeypatch.setattr(procs, "wait_port_ready", lambda *a, **k: True)
    monkeypatch.setattr(procs, "listening_pids", lambda **k: {"9999"})
    monkeypatch.setattr(procs.subprocess, "Popen", lambda *a, **k: FakeProc())

    ok, msg = procs._spawn("local", 8765, [])
    assert not ok and "占用" in msg, msg
    assert stopped, "发现是别人的监听者却没停手"


# ---------------- 失败提示要带日志尾巴 ----------------

def test_spawn_failed_reports_child_log_tail(tmp_path, monkeypatch):
    """「启动后立即退出」的提示里必须带子进程输出的尾巴——那才是失败的真因。"""
    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    os.makedirs(os.path.join(str(tmp_path), "_logs"), exist_ok=True)
    with open(procs.child_log_path(8765), "w", encoding="utf-8") as f:
        f.write("  禁书目录 Index\n  [错误] 端口 8765 被占用，无法启动。\n")

    class Dead:
        pid = 1
        returncode = 3

        def poll(self):
            return 3

    rt.PROC["local"] = Dead()
    try:
        msg = procs._spawn_failed("local", 8765)
    finally:
        rt.PROC["local"] = None
    assert "code=3" in msg
    assert "8765 被占用" in msg, msg


def test_child_log_rotates_when_oversized(tmp_path, monkeypatch):
    """单文件超过上限就轮转成 `.old`，否则一份日志能长到几十 MB。"""
    monkeypatch.setattr(rt, "APP_DIR", str(tmp_path))
    os.makedirs(os.path.join(str(tmp_path), "_logs"), exist_ok=True)
    path = procs.child_log_path(8765)
    with open(path, "wb") as f:
        f.write(b"x" * (procs.CHILD_LOG_LIMIT + 1))

    procs._open_child_log(8765)[0].close()

    assert os.path.exists(path + ".old")
    assert os.path.getsize(path) == 0


# ---------------- 静态纪律 ----------------

@pytest.mark.parametrize("name", ["stop_local", "stop_remote", "kill_stray_panel_procs",
                                  "stop_service", "local_launch", "remote_launch",
                                  "remote_off", "restart_service", "wait_port_ready",
                                  "child_log_path", "child_log_tail", "port_open",
                                  "listening_pids", "tailscale_state"])
def test_public_api_present(name):
    """`instances.py` / `svcctl.py` / `tray.py` 按名调用这些——少一个就是点了没反应。"""
    assert callable(getattr(procs, name, None)), name


def test_proc_slots_cover_three_instances():
    """`PROC` 必须一次给全三槽：旧 `launcher_core` 只有两个键，测试实例要靠
    `instances.ensure_test_slot` 补——那层多余的东西 3.9.50 删了。"""
    assert set(rt.PROC) == {"local", "remote", "test"}


def test_tailscale_state_without_binary(monkeypatch):
    """没装 Tailscale 时回一句能照做的话，而不是抛 FileNotFoundError。"""
    monkeypatch.setattr(rt, "TS_EXE", None)
    state, ip, msg = procs.tailscale_state()
    assert state == "missing" and ip == "" and "Tailscale" in msg, (state, ip, msg)
