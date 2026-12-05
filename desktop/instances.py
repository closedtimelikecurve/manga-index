# -*- coding: utf-8 -*-
"""desktop/instances.py —— 三个面板实例的注册表与生命周期（本地 / 远程 / 测试）。

## 三个实例是什么关系

**它们共用同一份数据**：`config.json`、`meta.db`、`_state/` 全部按 `common.APP_DIR`
定位（`common.py:32`、`meta_store.py:31`、`common.py:43`），不随 `--port` 变化。
所以三者是「同一份文库的三种服务视图」，不是三个独立工作区：

  * **本地 8765** —— 只听 127.0.0.1，全功能，关掉即止；
  * **远程 8766** —— 听 0.0.0.0 走 Tailscale，强制令牌，永不弹浏览器；
  * **测试 8767** —— 带 `--safe-images`，封面/正文一律回占位图（工程纪律 §4.8b
    的实测通道，AI 截图不会泄露文库内容）。

控制台页必须把这句写进文案，否则用户会以为能拿三个实例扫三个不同的文库。

## 为什么复用 desktop/procs.py 而不是自己 Popen

`procs._spawn` 里那四步（清旧进程 → 原子进程日志 → 等端口就绪 → 核验监听者
确实是本进程）每一条都是踩坑换来的，重写一遍只会把坑再踩一次。这里只做三件它不管的事：

  * **状态要区分三种**：端口开着 ≠ 是本面板 ≠ 是本面板的测试模式；
  * **日志要能按实例取**：`procs.child_log_path(port)` 已经是 `_logs/panel_<port>.out.log`。

3.9.50 之前这三个实例由 tkinter 启动面板 `Index.exe` 的卡片拉起，进程侧实活也在
launcher_proc.py；启动器整份下线后，实活搬进 `desktop/procs.py`，入口只剩这道桌面壳。
它一次给全 `PROC` 的 `local`/`remote`/`test` 三槽，所以下面不再有 `ensure_test_slot`。
"""
import os

TEST_PORT = 8767
"""测试实例端口：与 `scripts/test_panel.py` 的 PORT 保持一致（同一个约定，不是巧合）。"""

_LOCAL_ARGS = ["--host", "127.0.0.1", "--no-browser"]
_TEST_ARGS = ["--host", "127.0.0.1", "--port", str(TEST_PORT),
              "--no-browser", "--safe-images"]

SPECS = [
    {"id": "local", "port": None, "host": "127.0.0.1", "label": "本地实例",
     "desc": "只听 127.0.0.1，全功能。日常就是它。", "safe": False},
    {"id": "remote", "port": None, "host": "0.0.0.0", "label": "远程实例",
     "desc": "听 0.0.0.0 走 Tailscale，强制令牌，不弹浏览器。", "safe": False},
    {"id": "test", "port": TEST_PORT, "host": "127.0.0.1", "label": "测试实例",
     "desc": "封面与正文全是占位图，截图不会泄露文库内容。", "safe": True},
]


def spec(core, sid):
    """按 id 取实例规格；端口为 None 的按 core 的实时配置解析（本地端口会因配置漂移）。"""
    for s in SPECS:
        if s["id"] != sid:
            continue
        out = dict(s)
        if out["port"] is None:
            out["port"] = core.PORT if sid == "local" else core.REMOTE_PORT
        return out
    return None


def url(core, sid):
    s = spec(core, sid)
    return "http://127.0.0.1:%d/" % s["port"] if s else ""


def default_args(sid):
    """内置启动参数（未做任何覆盖时用的那份）。开发者面板要拿它显示"默认是什么"。"""
    return list(_TEST_ARGS) if sid == "test" else list(_LOCAL_ARGS)


def _probe(svcctl, port):
    return svcctl.probe(port)


def status(core, proc, svcctl, sid):
    """单个实例的状态。

    `state` 四态必须分开，因为它们的处置完全不同：
      * `stopped`   —— 端口空；
      * `foreign`   —— 端口开着但 `/api/config` 不是本面板（别的程序占着，别去 kill）；
      * `running`   —— 本面板在跑；
      * `starting`  —— 我们自己刚拉起的进程还活着但端口没开（只在启动调用期间出现）。
    """
    s = spec(core, sid)
    if not s:
        return {"id": sid, "state": "unknown"}
    port = s["port"]
    handle = core.PROC.get(sid)
    alive = handle is not None and handle.poll() is None
    out = {"id": sid, "label": s["label"], "desc": s["desc"],
           "port": port, "host": s["host"], "safe": s["safe"],
           "url": "http://127.0.0.1:%d/" % port, "owned": alive,
           "version": "", "importOnly": False, "authRequired": False}
    if not proc.port_open(port=port):
        out["state"] = "starting" if alive else "stopped"
        return out
    info = _probe(svcctl, port)
    if not info:
        out["state"] = "foreign"
        return out
    out["state"] = "running"
    out["version"] = str(info.get("panelVersion") or "")
    out["importOnly"] = bool(info.get("importOnly"))
    out["authRequired"] = bool(info.get("authRequired"))
    return out


def all_status(core, proc, svcctl):
    return [status(core, proc, svcctl, s["id"]) for s in SPECS]


def start(core, proc, svcctl, sid):
    """启动实例 → (ok, message)。已在跑则直接返回成功（复用，不抢）。"""
    st = status(core, proc, svcctl, sid)
    if st["state"] == "running":
        return True, "%s 已在运行（v%s，直接复用）" % (st["label"], st["version"] or "?")
    if st["state"] == "foreign":
        return False, "端口 %d 被别的程序占着（应答不是本面板），没有动它" % st["port"]
    if sid == "remote":
        ok, msg = proc.remote_launch()
        return ok, msg
    if sid == "test":
        ok, msg = proc._spawn("test", TEST_PORT, _launch_args(core, sid, _TEST_ARGS))
        return ok, msg or "测试实例已就绪（占位图模式）"
    ok, msg = proc.local_launch(_launch_args(core, sid, _LOCAL_ARGS))
    return ok, msg or "本地实例已就绪"


def _launch_args(core, sid, default):
    """拉起参数：开发者在控制台设的自定义命令 > 参数覆盖 > 内置默认。

    `devops` 只在需要时才 import —— 它依赖 `services.roles`，而 `instances` 要能
    在没装服务的环境里被 import（测试就是这么用的）。取不到就退回默认，
    因为漏掉一条自定义参数只会让人"设了没生效"，而不是起不来。
    """
    try:
        import devops
        argv, _src = devops.effective_args(core, sid, default)
        return argv
    except Exception:                      # noqa: BLE001 —— 壳的状态文件坏了不该拦住启动
        return list(default)


def stop(core, proc, svcctl, sid):
    """停止实例 → (ok, message)。远程走 `remote_off()` 以便同时清 Tailscale 状态。"""
    st = status(core, proc, svcctl, sid)
    if st["state"] == "stopped":
        return True, "%s 本来就没在运行" % st["label"]
    if st["state"] == "foreign":
        return False, "端口 %d 不是本面板，拒绝结束它" % st["port"]
    if sid == "remote":
        ok, msg = proc.remote_off()
        return ok, msg
    if sid == "test":
        return bool(proc._stop_proc("test", TEST_PORT)), "测试实例已停止"
    return bool(proc.stop_local()), "本地实例已停止"


def stop_all(core, proc, svcctl, sweep=True):
    """退出应用时用：把三个实例逐个停掉，再兜底清扫孤儿进程。

    「退出后所有进程都关掉」不能只靠 `stop()` 循环：面板自重启走的是
    `os.execv`（`procs.restart_service`），换出来的新进程不在 `core.PROC` 里、
    也未必还在原来那个端口上，端口表扫不到它。所以最后补一次
    `kill_stray_panel_procs()`（按命令行含 `app.py` 清扫），这才是"全关"。

    `foreign`（端口被别的程序占着）不碰——那不是我们的进程，杀了是破坏。
    返回 `[(sid, ok, message)]`，`sid` 可能多出 `"stray"` 一项。
    """
    out = []
    for s in SPECS:
        sid = s["id"]
        st = status(core, proc, svcctl, sid)
        state = st.get("state")
        if state == "stopped":
            out.append((sid, True, "%s 本来就没在运行" % st.get("label", sid)))
            continue
        if state == "foreign":
            out.append((sid, True, "端口 %d 被别的程序占着，没动" % st["port"]))
            continue
        ok, msg = stop(core, proc, svcctl, sid)
        out.append((sid, bool(ok), msg))
    if sweep:
        try:
            if proc.kill_stray_panel_procs():
                out.append(("stray", True, "清扫了残留的 app.py 进程"))
        except Exception as e:                 # noqa: BLE001 —— 收尾不许抛，原因要回给调用方
            out.append(("stray", False, "清扫残留进程失败：%s" % e))
    return out


def restart(core, proc, svcctl, sid):
    """重启 = 停再起。本地实例优先走 `/api/panel/restart`（带新代码 import 自检）。"""
    if sid == "local" and status(core, proc, svcctl, sid)["state"] == "running":
        ok, msg = proc.restart_service()
        if ok:
            return True, msg
    ok, msg = stop(core, proc, svcctl, sid)
    if not ok:
        return False, msg
    return start(core, proc, svcctl, sid)


def tail(core, proc, sid, lines=120):
    """子进程输出尾部（`_logs/panel_<port>.out.log`）。没有日志时返回空列表而不是报错。"""
    s = spec(core, sid)
    if not s:
        return []
    path = proc.child_log_path(s["port"])
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            rows = f.read().splitlines()
    except OSError:
        return []
    return rows[-max(1, min(int(lines or 120), 800)):]


def log_path(core, proc, sid):
    s = spec(core, sid)
    return proc.child_log_path(s["port"]) if s else ""


def verify_safe(core, svcctl, sid="test"):
    """占位图探针：`/cover` 的字节是否等于 `static/img/placeholder.png`。

    这是「测试模式真的生效了」的唯一机器判据（`scripts/test_panel.py` 同款），
    不靠启动参数自觉——参数传对了但静态图被换掉一样会泄露。
    """
    import urllib.request
    s = spec(core, sid)
    if not s:
        return {"ok": False, "message": "未知实例"}
    ph = os.path.join(core.APP_DIR, "static", "img", "placeholder.png")
    try:
        with open(ph, "rb") as f:
            want = f.read()
    except OSError:
        return {"ok": False, "message": "找不到占位图 %s" % ph}
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/cover?group=x&work=y" % s["port"],
                                    timeout=4) as r:
            got = r.read()
    except Exception as e:                      # noqa: BLE001 —— 探针失败原因要原样回给 UI
        return {"ok": False, "message": "取 /cover 失败：%s" % e}
    if got == want:
        return {"ok": True, "message": "占位图逐字节一致（%d 字节）" % len(got)}
    return {"ok": False, "message": "返回的不是占位图（%d 字节，期望 %d）"
            % (len(got), len(want))}
