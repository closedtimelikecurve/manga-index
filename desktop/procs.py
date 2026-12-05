# -*- coding: utf-8 -*-
"""desktop/procs.py —— 三个服务实例的进程侧操作：探测、拉起、停掉、重启、子进程日志。

这是 3.9.50 从 launcher_proc.py（旧 tkinter 启动面板的进程模块）搬过来的部分——
启动面板整份下线，但**机器侧那四步一行都没重写**，因为它们每一条都是踩坑换来的：

  1. 清旧进程：同端口残留的监听者不先杀掉，新进程绑不上（表现为"点了没反应"）；
  2. 落子进程日志：以前 `Popen` 完全不重定向，子进程的横幅和**失败原因**都扔进虚空，
     "一键重启偶发起不来"因此长期无法定位；
  3. 等端口就绪：`Popen` 返回 ≠ 服务可用，Flask 冷启动要几秒；
  4. 核验监听者确实是本进程：只 `port_open` 不够——端口被别的程序占着时它也是 True。

搬过来时删掉的：`webbrowser`（登录页不再自动弹，改成把 URL 打出来让人自己点）、
tkinter 相关的一切、`open_ts_login` 的自动打开分支。留下的 Tailscale 只做状态探测——
远程实例（8766）仍要走它，那是手机端唯一的通路。

依赖方向单向：本模块只 import `desktop/rt.py`，不反向依赖 `instances` / `svcctl`。
"""
import json
import os
import socket
import subprocess
import time
import urllib.request

import rt

CHILD_LOG_LIMIT = 256 * 1024      # 子进程输出日志的单文件上限，超了轮转成 .old


# ---------------------------------------------------------------- 命令执行

def run_cmd(args, timeout=10):
    """跑一条命令 → (returncode|None, 合并 stderr 的 stdout 文本)。永不抛。"""
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout,
                           creationflags=rt.CREATE_NO_WINDOW)
        out = (r.stdout or b"") + (r.stderr or b"")
        return r.returncode, out.decode("utf-8", errors="replace").strip()
    except Exception as e:                     # noqa: BLE001 —— 命令缺失/超时都要回原文
        return None, str(e)


# ---------------------------------------------------------------- Tailscale

def tailscale_state():
    """Tailscale 后端状态 → (state, ip, msg)。

    state: running / needs-login / stopped / missing / unknown。
    远程实例只认 `running` + 有 IPv4；其余三种都带着一句给人看的原因。
    """
    if not rt.TS_EXE:
        return "missing", "", "Tailscale 未安装（winget install Tailscale.Tailscale）"
    code, out = run_cmd([rt.TS_EXE, "status", "--json"], timeout=12)
    payload, err = _ts_payload(code, out)
    if err:
        return err
    return _ts_verdict(payload, out)


def _ts_payload(code, out):
    """`tailscale status --json` 的输出 → (dict, 错误三元组|None)。"""
    if code is None:
        return None, ("unknown", "", out or "tailscale 命令异常")
    if code != 0:
        return None, ("unknown", "", (out or "tailscale 不可用").splitlines()[0][:80])
    try:
        return json.loads(out), None
    except Exception:                          # noqa: BLE001 —— 输出不是 JSON 就是没装好
        return None, ("unknown", "", "tailscale 输出解析失败")


def _ts_verdict(payload, out):
    bs = str(payload.get("BackendState", "")).lower()
    ip = _first_ipv4(payload.get("Self") or {})
    if bs == "running":
        return "running", ip, ("Tailscale 已连接" if ip else "Tailscale 运行中（无 IPv4）")
    if bs in ("needslogin", "loggedout", "logged out", "stopped"):
        return "needs-login", "", "需要登录 Tailscale（命令行 tailscale up 会给出登录地址）"
    return bs or "unknown", "", "状态：" + (bs or (out or "")[:60])


def _first_ipv4(self_):
    """Self.TailscaleIPs 里第一个不含 ':' 的地址（IPv4）；没有返回 ''。"""
    for x in (self_.get("TailscaleIPs") or []):
        if ":" not in str(x):
            return str(x)
    return ""


# ---------------------------------------------------------------- 端口探测

def _port_now(port=None):
    """端口即时解析：显式传入 > config.json（每次重读，端口漂移不误判）。"""
    return port if port is not None else rt.load_port()


def _netstat_local_addr(line):
    """取 netstat 行的"本地地址"列（第 2 列）。非 TCP LISTENING 行返回 None。"""
    parts = line.split()
    if len(parts) >= 4 and parts[0].upper() == "TCP" and "LISTENING" in parts[3].upper():
        return parts[1]
    return None


def listening_pids(port=None):
    """监听该端口的 PID 集合（netstat -ano）。查不到就是空集，不区分原因。"""
    port = _port_now(port)
    code, out = run_cmd(["netstat", "-ano"], timeout=15)
    pids = set()
    if code != 0:
        return pids
    tag = ":%d" % port
    for line in out.splitlines():
        local = _netstat_local_addr(line)
        # 只认本地地址列：整行匹配会把外部地址 0.0.0.0:0 误算进来
        if local and local.lower().endswith(tag):
            pids.add(line.split()[-1])
    return pids


def port_open(port=None, host="127.0.0.1", timeout=0.4):
    """TCP 连得上就是 True。**不要**用它判断"是本面板"——只判断"有人在听"。"""
    port = _port_now(port)
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def wait_port_ready(port, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(port=port):
            return True
        time.sleep(0.2)
    return False


# ---------------------------------------------------------------- 停掉

def _stop_proc(key, port):
    """停掉一个服务进程：terminate 自己启动的句柄 + taskkill 该端口上的残留监听者。"""
    killed = False
    p = rt.PROC.get(key)
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            try:
                p.wait(timeout=3)
            except Exception:                  # noqa: BLE001 —— terminate 无效时只能 kill
                p.kill()
            killed = True
        except Exception as e:                 # noqa: BLE001 —— 句柄已死/权限不足都不该拦
            rt.log_error("stop[%s]: terminate 失败 %r（接着按端口找监听者）" % (key, e))
    rt.PROC[key] = None
    try:
        for pid in listening_pids(port=port):
            run_cmd(["taskkill", "/F", "/PID", pid], timeout=8)
            killed = True
    except Exception as e:                     # noqa: BLE001 —— 同上
        rt.log_error("stop[%s]: 按端口枚举监听者失败 %r" % (key, e))
    for _ in range(10):
        if not port_open(port=port):
            break
        time.sleep(0.3)
    return killed


def stop_local():
    """只停本地服务（127.0.0.1:PORT）——不碰远程进程。"""
    return _stop_proc("local", rt.PORT)


def stop_remote():
    """只停远程服务（0.0.0.0:REMOTE_PORT）——不碰本地进程。"""
    return _stop_proc("remote", rt.REMOTE_PORT)


def _pids_from_cmd(args, timeout):
    """跑一条枚举命令 → (pid 集合, 命令是否成功)。失败/超时 → 空集 + False。"""
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                             creationflags=rt.CREATE_NO_WINDOW)
        return {int(ln.strip()) for ln in (out.stdout or "").splitlines()
                if ln.strip().isdigit()}, True
    except Exception:                          # noqa: BLE001 —— 枚举失败要能区分"没有"与"查不到"
        return set(), False


def _scan_stray_pids():
    """枚举命令行带 app.py 的 python 进程：wmic 优先，Win11 精简版退回 PowerShell。

    两路都**跑不通**才记日志——"没有残留进程"和"查不到"必须分开：
    后者会让退出时的清扫漏掉孤儿进程，用户只看到"服务未在运行"，却查不到原因。
    """
    pids, ok = _pids_from_cmd(
        ["wmic", "process", "where",
         "name like 'py%' and commandline like '%app.py%'",
         "get", "processid"], 12)
    if pids or ok:
        return pids
    pids, ok = _pids_from_cmd(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'py*' "
         "-and $_.CommandLine -like '*app.py*' } | "
         "Select-Object -ExpandProperty ProcessId"], 20)
    if not ok:
        rt.log_error("清扫残留进程失败：wmic 与 PowerShell 均不可用，"
                     "退出时可能漏掉命令行带 app.py 的孤儿进程")
    return pids


def kill_stray_panel_procs():
    """兜底清扫：结束所有命令行带 app.py 的 python/pythonw 进程。

    覆盖崩溃残留、面板自重启（`os.execv`）竞态孤儿等"不在端口监听表上"的漏网之鱼，
    保证「退出」无论何时都能把面板进程一网打尽。返回是否杀到东西。
    """
    killed = False
    for pid in sorted(_scan_stray_pids()):
        try:
            run_cmd(["taskkill", "/F", "/PID", str(pid)], timeout=8)
            killed = True
        except Exception as e:                 # noqa: BLE001 —— 单个杀不掉继续杀下一个
            rt.log_error("stray: 结束 pid %s 失败 %r" % (pid, e))
    return killed


def stop_service():
    """两个进程全部结束——本地 + 远程**逐一执行不短路**，再按命令行兜底清扫。"""
    r1 = stop_local()
    r2 = stop_remote()
    stray = kill_stray_panel_procs()
    return r1 or r2 or stray


# ---------------------------------------------------------------- 子进程日志

def child_log_path(port):
    """子服务进程的输出落点：`_logs/panel_<port>.out.log`。"""
    return os.path.join(rt.APP_DIR, "_logs", "panel_%d.out.log" % port)


def _open_child_log(port):
    """打开子进程日志（追加）。返回 (文件对象|None, 路径)。"""
    path = child_log_path(port)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > CHILD_LOG_LIMIT:
            os.replace(path, path + ".old")
    except OSError:
        pass
    try:
        return open(path, "ab"), path
    except OSError:
        return None, path


def child_log_tail(port, lines=6):
    """子进程日志的最后几行（失败提示里用，让人一眼看到真正的原因）。"""
    try:
        with open(child_log_path(port), encoding="utf-8", errors="replace") as f:
            tail = [ln.strip() for ln in f.read().strip().splitlines() if ln.strip()]
    except OSError:
        return ""
    return " / ".join(tail[-lines:])


# ---------------------------------------------------------------- 拉起

def _spawn(key, port, args):
    """以指定端口启动一个独立服务进程；就绪后核验监听者确实是本进程。

    失败一律回 `(False, 人话)`，不抛：调用方是窗口里的一个按钮，抛异常等于点了没反应。
    """
    rt.log_error("spawn[%s]: begin args=%s port=%s" % (key, args, port))
    if not rt.PY:
        return False, ("未检测到系统 Python：打包版要靠它拉起服务，"
                       "请安装 Python 3 或把它加进 PATH")
    script = os.path.join(rt.APP_DIR, "app.py")
    if not os.path.exists(script):
        return False, "找不到 app.py（需与 Index Desktop.exe 同目录）"
    _stop_proc(key, port)
    logf, _path = _open_child_log(port)
    try:
        rt.PROC[key] = subprocess.Popen(
            [rt.PY, script] + list(args), cwd=rt.APP_DIR,
            creationflags=rt.CREATE_NO_WINDOW,
            stdout=logf or subprocess.DEVNULL,
            stderr=subprocess.STDOUT if logf else subprocess.DEVNULL)
    except Exception as e:                     # noqa: BLE001 —— 起不来要回原因
        return False, "拉起失败：%s" % e
    finally:
        if logf is not None:
            logf.close()
    if not wait_port_ready(port):
        return False, _spawn_failed(key, port)
    pids = listening_pids(port=port)
    if pids and str(rt.PROC[key].pid) not in pids:
        _stop_proc(key, port)
        return False, "端口 %d 被其他程序占用（监听者不是本次拉起的进程）" % port
    return True, ""


def _spawn_failed(key, port):
    """启动失败的说明：区分"进程立刻退出"与"起来了但没监听"，都附日志尾巴。"""
    p = rt.PROC.get(key)
    tail = child_log_tail(port)
    hint = ("（进程已退出，code=%s）" % p.returncode) if (p is not None and p.poll() is not None) \
        else "（进程还在，但 %d 秒内没监听端口）" % 30
    return "服务没起来%s；子进程日志 %s：%s" % (hint, child_log_path(port), tail or "（空）")


def local_launch(args):
    """以本地端口拉起服务 → (ok, msg)。**必须显式 --port**：否则 app.py 读 config 的
    漂移端口会撞上另一进程的监听地址。"""
    port = rt.local_port()
    return _spawn("local", port, ["--port", str(port)] + list(args))


def remote_launch():
    """以 0.0.0.0:8766 拉起远程实例（走 Tailscale）→ (ok, msg)。"""
    state, ip, msg = tailscale_state()
    if state == "missing":
        return False, msg + "；远程实例要走 Tailscale，装好后再点"
    if state != "running":
        return False, "Tailscale 不可用：%s" % msg
    _tk, fresh = rt.ensure_remote_token()
    if fresh:
        print("[remote] 已自动生成访问令牌并写入 config.json（手机端扫码即可）")
    rt.ST["tail_ip"], rt.ST["ts_url"] = ip, "http://%s:%d/" % (ip, rt.REMOTE_PORT)
    ok, err = _spawn("remote", rt.REMOTE_PORT,
                     ["--host", "0.0.0.0", "--port", str(rt.REMOTE_PORT), "--no-browser"])
    return ok, err or "远程实例已就绪（%s）" % rt.ST["ts_url"]


def remote_off():
    """停远程实例并清掉 Tailscale 地址（托盘/控制台的"远程"状态要跟着变）。"""
    ok = bool(stop_remote())
    rt.ST["tail_ip"], rt.ST["ts_url"] = "", ""
    return ok, "远程实例已停止"


# ---------------------------------------------------------------- 重启

def http_restart(port):
    """走 `/api/panel/restart` 让面板自己 `os.execv` 换新代码 → (ok, msg)。"""
    body = json.dumps({}).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/panel/restart" % port, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Token": rt.load_token()})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True, "已通知面板重启"
    except Exception as e:                     # noqa: BLE001 —— 端点不存在/连不上都要回原文
        return False, "重启请求失败：%s" % e


def _running_target():
    """哪个端口上有本面板在听（本地优先）→ port|None。"""
    for port in (rt.PORT, rt.REMOTE_PORT):
        if port_open(port=port):
            return port
    return None


def restart_service():
    """重启本地面板：在跑就走 HTTP 自重启，没在跑就重新拉起。

    自重启后旧 PID 换号，`rt.PROC` 里的句柄作废——必须显式清掉，否则下一次
    `status()` 会拿一个死句柄判 `owned`，界面上"停不掉"。
    """
    rt.PORT = rt.local_port()      # config 可能被改过端口
    target = _running_target()
    if target is None:
        ok, msg = local_launch([])
        return ok, msg or "已重新启动本地实例"
    ok, msg = http_restart(target)
    if not ok:
        return False, msg
    for _ in range(50):                        # 旧进程让出端口最多等 15 秒
        if not port_open(port=target):
            break
        time.sleep(0.3)
    if not wait_port_ready(target, 40):
        return False, "重启后面板没在 %d 端口恢复（见 %s）" % (target, child_log_path(target))
    rt.PROC["local"] = None
    rt.PROC["remote"] = None
    return True, "面板已重启（%d 端口）" % target


__all__ = ["run_cmd", "tailscale_state", "listening_pids", "port_open", "wait_port_ready",
           "stop_local", "stop_remote", "kill_stray_panel_procs", "stop_service",
           "child_log_path", "child_log_tail", "local_launch", "remote_launch",
           "remote_off", "restart_service", "http_restart", "_running_target",
           "_scan_stray_pids", "_spawn", "_stop_proc"]
