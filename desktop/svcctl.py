# -*- coding: utf-8 -*-
"""desktop/svcctl.py —— 认出"这个端口上到底是谁"的那点逻辑。

壳里只有一件事需要它：**区分「端口开着」和「是本面板」**。`port_open` 只回答前者——
端口被别的程序占着时它同样是 True，据此判断"已经在跑"会把别人的服务当成自己的，
后续 `stop()` 就会去杀一个不该杀的进程。所以多探一次 `/api/config`，
拿得到 `panelVersion` 才算「是本面板」。

`_PROBE_TIMEOUT` 给 3 秒：本地回环首包要等 Flask 冷启动的导入，短了会误判成"不是面板"。

拉起/停掉/重启这些会动进程的事**不在这里**——那是 `desktop/procs.py` 的活
（3.9.50 起从 launcher_proc.py 搬过去的）。本模块只读不写，因此可以放心在
轮询线程里每 3 秒调一次 `status()`。
"""
import json
import urllib.error
import urllib.request

_PROBE_TIMEOUT = 3.0


def panel_url(port):
    """本地面板的根 URL（末尾带斜杠，便于直接拼相对路径）。"""
    return "http://127.0.0.1:%d/" % port


def probe(port, timeout=_PROBE_TIMEOUT):
    """GET /api/config：返回配置 dict（是本面板），否则 None（端口空 / 不是本面板）。"""
    try:
        with urllib.request.urlopen(panel_url(port) + "api/config", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
        return data if isinstance(data, dict) and "panelVersion" in data else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def status(core, proc):
    """{'port','running','owned','version'}：running 只认「端口开 + /api/config 通」。"""
    port = core.PORT
    p = core.PROC.get("local")
    owned = p is not None and p.poll() is None
    if not proc.port_open(port=port):
        return {"port": port, "running": False, "owned": owned, "version": ""}
    info = probe(port)
    return {"port": port, "running": bool(info), "owned": owned,
            "version": str((info or {}).get("panelVersion", ""))}
