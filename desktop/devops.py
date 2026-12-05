# -*- coding: utf-8 -*-
"""desktop/devops.py —— 开发者权限才开放的几项破坏性操作。

## 为什么单独成模块

`desktop/api.py` 只该干一件事：把 js_api 调用翻译成函数调用，并把异常收成
`{"ok": False}`。真正会动别人东西的逻辑放这里，好处有两个：

  * `api.py` 保持薄，权限守卫集中在一处（每个方法第一行 `_need(dev=True)`），
    不会出现"某个方法忘了加守卫"这种漏网；
  * 这里的函数全是 `(core, ...) -> dict/tuple`，不 import webview，
    可以脱离窗口直接测。

## 每一项为什么算开发者

判据是「做错了要不要人工去捡」：

  * 改启动参数 —— 参数决定服务视图，改错会让远程实例变成局域网裸奔；
  * 改 config.json —— 一处改三个实例一起变（root/port 都在里面）；
  * 轮换主令牌 —— 所有还在用主令牌的客户端当场掉线；
  * 恢复备份 —— 覆盖 meta.db，虽然会自动先做一次快照，但库内容会回退；
  * 设备权限与吊销 —— 决定哪台手机还能用；
  * 自定义命令行 —— 参数最终交给 `Popen`，等价于任意代码执行。

`foreign` 实例的「强制结束」**不在这里**，也不该存在：那是别人占着端口，
杀了会连累无关程序，没有可回退的做法。

## 写盘/取数都走服务端 HTTP，不直接改文件

`config.json` 的写入有 `save_config` 那一套（含 originals 词条库联动、`_lib_touch`），
`meta.db` 的快照恢复要顺带重扫。在壳里照抄一遍必然漏东西，所以这里一律调用
`127.0.0.1:<port>/api/...` —— 用的是同一个进程里已经跑通的那份实现。
"""
import json
import os

from services import roles


INSTANCES_FILE = "console_instances.json"
"""`_state/console_instances.json` —— 每实例的启动参数覆盖与自定义命令。

为什么不写进 `config.json`：那份是**服务端**的配置，三个实例共用，改它等于改
服务行为；这里只是"控制台下次拉起这个实例时用什么参数"，属于壳自己的状态。
"""

_SAFE_KEYS = ("root", "port", "name")
"""允许从控制台改的 config.json 字段。`token` 走单独的轮换接口，不在这里混。"""


# ---------------------------------------------------------------- 通用小工具

def state_dir(core):
    return os.path.join(core.APP_DIR, "_state")


def _load_inst(core):
    try:
        with open(os.path.join(state_dir(core), INSTANCES_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_inst(core, data):
    """原子写；临时文件名带 pid（8765/8766 是两个进程，同名 tmp 会互相截断）。"""
    target = os.path.join(state_dir(core), INSTANCES_FILE)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = "%s.%d.tmp" % (target, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, target)


def _listening(port, timeout=0.25):
    """端口上有没有人听。先做这一层是必要的：直接 urllib 打一个**没人听**的端口要等
    满超时（Windows 上 2 秒才回 RST），而开发者面板每切一个 tab 都要走一次
    `_live_ports`——不先筛一遍，四个 tab 就是八秒的白等。"""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _live_ports(core):
    """哪些端口上真有本面板在跑。改动要通过它们写盘——`save_config` 在服务端。"""
    import urllib.request
    out = []
    for port in (getattr(core, "PORT", 8765), getattr(core, "REMOTE_PORT", 8766)):
        if not _listening(port):
            continue
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/config" % port,
                                        timeout=2.5) as r:
                if json.loads(r.read().decode("utf-8")).get("panelVersion"):
                    out.append(port)
        except Exception:                          # noqa: BLE001 —— 探测失败就当它没跑
            continue
    return out


def _post(port, path, payload=None, timeout=20):
    """POST 一个 JSON 到本机实例，返回解析后的 dict（失败返回 None）。"""
    import urllib.request
    body = json.dumps(payload if payload is not None else {}).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=body,
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:                              # noqa: BLE001 —— 失败要能被调用方区分
        return None


def _get(port, path, timeout=8):
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:                              # noqa: BLE001
        return None


# ---------------------------------------------------------------- 启动参数

def args_override(core, sid):
    """这个实例有没有被自定义过参数。没有则返回 None（调用方用内置默认）。"""
    rec = _load_inst(core).get(sid) or {}
    argv = rec.get("args")
    return list(argv) if isinstance(argv, list) and argv else None


def custom(core, sid):
    """完全自定义的命令行（比 args_override 更宽，可含 --root 等）。"""
    rec = _load_inst(core).get(sid) or {}
    argv = rec.get("custom")
    return list(argv) if isinstance(argv, list) and argv else None


def effective_args(core, sid, default):
    """拉起某实例时真正该用的参数：自定义命令 > 参数覆盖 > 内置默认。

    返回 `(argv, source)`，`source` 供日志与 UI 显示"这条是哪来的"。
    """
    c = custom(core, sid)
    if c:
        return c, "custom"
    a = args_override(core, sid)
    if a:
        return a, "override"
    return list(default), "default"


def _check_args(items, forbid_port):
    for item in items:
        if not item.startswith("-"):
            return "参数必须以 - 或 -- 开头：%s" % item
        if forbid_port and item.split("=", 1)[0] == "--port":
            return "端口由实例身份决定，不能通过参数覆盖"
    return ""


def set_args(core, sid, argv):
    """设置/清空某实例的启动参数覆盖 → (ok, message)。

    拒绝 `--port`：端口是实例身份（8765/8766/8767），改了 `stop()` 就找不到进程。
    拒绝裸参数：argparse 会当成位置参数静默忽略，用户以为设了、其实没生效。
    """
    items = [str(x).strip() for x in (argv or []) if str(x).strip()]
    why = _check_args(items, forbid_port=True)
    if why:
        return False, why
    return _write_rec(core, sid, "args", items,
                      "参数已保存，重启该实例后生效：%s" % " ".join(items),
                      "已恢复默认参数，重启该实例后生效")


def set_custom(core, sid, argv):
    """完全自定义命令行（空则清除）。接受它等于接受"能跑任意 python 参数"。"""
    items = [str(x).strip() for x in (argv or []) if str(x).strip()]
    why = _check_args(items, forbid_port=False)
    if why:
        return False, why
    return _write_rec(core, sid, "custom", items,
                      "已保存自定义命令：%s" % " ".join(items), "已清除自定义命令")


def _write_rec(core, sid, key, items, ok_msg, empty_msg):
    """把一条覆盖写进 `_state/console_instances.json`（空列表 = 删掉该键）。"""
    data = _load_inst(core)
    rec = dict(data.get(sid) or {})
    if items:
        rec[key] = items
    else:
        rec.pop(key, None)
    if rec:
        data[sid] = rec
    else:
        data.pop(sid, None)
    try:
        _save_inst(core, data)
    except OSError as e:
        return False, "写入失败：%s" % e
    return True, ok_msg if items else empty_msg


# ---------------------------------------------------------------- config.json

def read_config(core):
    """当前配置的可改字段（**不返回 token**，避免它出现在日志/截图的常规视野里）。"""
    for port in _live_ports(core):
        data = _get(port, "/api/config")
        if data:
            return {k: data.get(k) for k in _SAFE_KEYS}
    return {}


def _validate_config(patch):
    """校验并归一 → (clean, why)。`why` 非空即拒绝。"""
    clean = {k: v for k, v in (patch or {}).items() if k in _SAFE_KEYS}
    if not clean:
        return {}, "没有可改的字段（支持：%s）" % " / ".join(_SAFE_KEYS)
    if "root" in clean:
        root = os.path.abspath(os.path.expanduser(str(clean["root"] or "").strip()))
        if not os.path.isdir(root):
            return {}, "目录不存在：%s" % root
        clean["root"] = root
    if "port" in clean:
        try:
            port = int(clean["port"])
        except (TypeError, ValueError):
            return {}, "端口必须是整数"
        if not 0 < port < 65536:
            return {}, "端口超出范围：%d" % port
        clean["port"] = port
    return clean, ""


def set_config(core, patch):
    """改 root / port / name → (ok, message)。

    **不在这里重启服务**：一个改 root 的操作会触发几万文件的重扫，串在 js_api 里
    会让按钮卡几十秒。调用方（控制台）自己决定要不要顺手重启。
    """
    clean, why = _validate_config(patch)
    if why:
        return False, why
    ports = _live_ports(core)
    if not ports:
        return False, "没有实例在线，改动未能写入（先启动任一实例）"
    done = []
    for port in ports:
        if _post(port, "/api/config", clean, timeout=60) is not None:
            done.append(port)
    if not done:
        return False, "写入失败（服务端没有应答）"
    return True, "已更新 %s（端口 %s 需重启后生效）" % (
        " / ".join(sorted(clean)), "、".join(str(p) for p in done))


# ---------------------------------------------------------------- 令牌

def rotate_token(core):
    """轮换主令牌 → (ok, message, token)。新令牌只在这一次返回里出现。

    设备令牌不受影响（`pair_devices` 是并列凭据），所以已扫码的手机不会掉线——
    这正是当初把它拆开的理由。
    """
    for port in _live_ports(core):
        data = _post(port, "/api/config/rotate-token")
        token = (data or {}).get("token") or ""
        if token:
            return True, "主令牌已轮换（设备令牌不受影响）", token
    return False, "没有实例在线，无法轮换令牌（先启动任一实例）", ""


# ---------------------------------------------------------------- 备份

def backups(core):
    """快照列表。"""
    for port in _live_ports(core):
        data = _get(port, "/api/backup/list")
        if data:
            return {"ok": True, "rows": data.get("backups") or []}
    return {"ok": False, "message": "没有实例在线，读不到备份列表", "rows": []}


def restore(core, name):
    """恢复快照 → (ok, message)。服务端会**先自动快照当前库**再恢复，所以可撤销。"""
    if not str(name or "").strip():
        return False, "没指定要恢复哪个快照"
    for port in _live_ports(core):
        data = _post(port, "/api/backup/restore", {"file": name}, timeout=180)
        if data is None:
            return False, "恢复失败（服务端没有应答或在重扫中）"
        return bool(data.get("ok")), str(data.get("message") or "")
    return False, "没有实例在线，无法恢复"


# ---------------------------------------------------------------- 设备

def devices(core):
    """已配对设备 + 各自角色。"""
    from services import pair_devices
    rows = pair_devices.list_devices(state_dir(core))
    for row in rows:
        row["role"] = role_of(core, row.get("deviceId") or "")
    return {"ok": True, "rows": rows}


def role_of(core, device_id):
    """某台设备的角色。

    **缺省是 dev，不是 user**：升级前签发的记录没有这个字段，若缺省成 user，
    手机端一升级就再也删不了作品——把一次权限改造变成功能回退。
    要收紧就在控制台逐台降级，或一次「全部降成用户」。
    """
    from services import pair_devices
    rec = pair_devices._load(state_dir(core)).get(str(device_id or "")) or {}
    if not isinstance(rec, dict):
        return roles.ROLE_DEV
    return roles.normalize(rec.get("role") or roles.ROLE_DEV)


def set_role(core, device_id, role):
    """改一台设备的角色 → (ok, message)。"""
    from services import pair_devices
    want = roles.normalize(role)
    state = state_dir(core)
    data = pair_devices._load(state)
    key = str(device_id or "")
    if key not in data:
        return False, "设备不存在：%s" % key
    data[key]["role"] = want
    try:
        pair_devices._save(state, data)
    except OSError as e:
        return False, "写入设备表失败：%s" % e
    return True, "已设为%s" % ("开发者" if want == roles.ROLE_DEV else "用户权限")


def demote_all(core):
    """一次把所有设备降成用户权限 → (ok, message)。"""
    from services import pair_devices
    state = state_dir(core)
    data = pair_devices._load(state)
    n = 0
    for rec in data.values():
        if isinstance(rec, dict):
            rec["role"] = roles.ROLE_USER
            n += 1
    if not n:
        return True, "还没有配对设备"
    try:
        pair_devices._save(state, data)
    except OSError as e:
        return False, "写入设备表失败：%s" % e
    return True, "已把 %d 台设备降为用户权限" % n


def revoke(core, device_id):
    """吊销一台设备（它下次请求立刻 401，其它设备不受影响）。"""
    from services import pair_devices
    return pair_devices.revoke(state_dir(core), str(device_id or ""))
