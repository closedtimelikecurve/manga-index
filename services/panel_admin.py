# -*- coding: utf-8 -*-
"""services/panel_admin.py —— 面板自重启与"代码已更新"检测（Stage7 从 app.py 抽出）。

背景：Python 只在启动时加载代码，改完 app.py 不重启就不生效（曾两次导致"改了没生效"）。
本模块负责：比较磁盘 VERSION / 关键文件 mtime → 判断是否需要重启 → 重启前在子进程里
试 import 一遍新代码（语法错挡住）→ 就地重启。
"""
import os
import subprocess
import sys
import tempfile
import threading
import time

from common import APP_DIR

def _disk_panel_version():
    """磁盘上 VERSION 文件里的面板版本（与本进程 PANEL_VERSION 不同 → 代码已更新但未重启）。"""
    import app
    try:
        with open(os.path.join(app.APP_DIR, "VERSION"), "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return app.PANEL_VERSION

def _panel_needs_restart():
    """本进程代码是否落后于磁盘：比较本进程启动时刻与关键文件 mtime（容忍 1 秒）。"""
    import app
    try:
        newest = max(os.path.getmtime(os.path.join(app.APP_DIR, f)) for f in app._WATCH_FILES)
    except OSError:
        return False
    return newest > app._PROC_START + 1

def _validate_fresh_code(timeout=120):
    """子进程里 import 一遍 app，确认新代码至少能加载 —— 语法/顶层错误挡在重启之前，
    免得"一键重启"把面板重启成一个起不来的进程。输出写临时文件（不用管道，沙箱下更稳）。"""
    import app
    fd, out = tempfile.mkstemp(prefix="panel_check_", dir=app.APP_DIR)
    os.close(fd)
    try:
        with open(out, "w", encoding="utf-8") as fout:
            r = subprocess.run([sys.executable, "-c", "import app"], cwd=app.APP_DIR,
                               stdout=fout, stderr=subprocess.STDOUT, timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            return True, ""
        with open(out, "r", encoding="utf-8", errors="replace") as f:
            tail = [ln for ln in f.read().strip().splitlines() if ln.strip()][-3:]
        return False, (" / ".join(tail) or ("退出码 %d" % r.returncode))
    except Exception as e:
        return False, str(e)
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass

def _child_log_path():
    """重启后进程的输出落点：`_logs/panel_<port>.out.log`。"""
    import app
    port = int(app.CFG.get("port") or app.PORT or 0)
    return os.path.join(app.LOG_DIR, "panel_%d.out.log" % port)

def _redirect_output_to_log():
    """把本进程的 stdout/stderr 接到子进程日志，再 `os.execv`。

    **为什么必须做**：Windows 上 `os.execv` 是"新起进程 + 旧进程退出"，新进程**继承句柄**。
    而面板进程通常是启动器用 `CREATE_NO_WINDOW` 拉起的，stdout/stderr 是个无效句柄——
    重启后的新进程只要在 logging 配置好之前出问题（最典型：端口还没让出来，
    `_bind_one(strict=True)` 打印「[错误] 端口 xxx 被占用」后正常返回），
    那些输出**全部丢失**，表现就是"一键重启之后服务没了，日志里一个字都没有"。
    接到文件后，这类失败第一次就能看见原因。

    返回落点路径；打不开时返回 ""（不阻断重启——重启本身比留痕重要）。
    """
    path = _child_log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    except OSError:
        return ""
    try:
        for target in (1, 2):
            try:
                os.dup2(fd, target)
            except OSError:
                pass
    finally:
        os.close(fd)
    return path

def _exec_self():
    """就地重启：用新代码重新拉起自己。

    **注意（2026-09-23 实测更正）**：Windows 上 os.execv 并不是 POSIX 那种"原地替换进程映像"，
    而是**新起一个进程、旧进程退出** —— PID 会变（实测 8432 → 16844），新进程也不再挂在
    启动器名下。任何一种启动器都会先 terminate 自己的句柄、
    再按端口找监听者 `taskkill`（见 desktop/procs.py::_stop_proc），所以按端口照样能停。
    """
    import app
    for s in (sys.stdout, sys.stderr):
        try:
            s.flush()
        except Exception:
            pass
    _redirect_output_to_log()      # 新进程的输出要有个落点，见该函数
    try:
        os.execv(sys.executable, [sys.executable] + sys.argv)
    except Exception:
        # execv 自己失败（解释器路径被换、杀软拦截、参数异常…）：进程还在，别把服务弄没。
        # 这条路径的异常在重启线程里静默蒸发，用户只看到"服务没了"。
        app.log.exception("自重启失败（os.execv 抛异常），本进程继续提供服务")

def _schedule_exec(delay=0.8):
    """延迟重启：先把 HTTP 响应发完，再换代码（线程不阻塞响应）。"""
    def _run():
        time.sleep(delay)
        _exec_self()
    threading.Thread(target=_run, daemon=True).start()
