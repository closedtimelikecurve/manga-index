# -*- coding: utf-8 -*-
"""desktop/api.py —— 控制台页调用的 Python 能力（pywebview 的 `js_api`）。

## 为什么走 js_api 而不是 fetch

全仓**没有任何 CORS 响应头**（`Access-Control-Allow` 0 处、`after_request` 0 处）。
控制台页是 `file://` origin，直接 `fetch('http://127.0.0.1:8765/api/...')` 会被 WebView2
按跨源拦掉。而 pywebview 的 js_api 是进程内的 Python 回调，不受同源策略约束——所以
控制台要读实例状态、起停进程、拉日志、开面板窗口，一律走这里。

## 线程模型（决定了这里的写法）

pywebview 为**每次** js_api 调用起一个独立 `Thread`（源码 `webview/util.py:335`），
所以阻塞调用（`_spawn` 里的等端口最长 30 秒）不会冻住界面；但反过来也意味着
**两个按钮可以在同一秒被点成两次**。因此所有写操作都过一把 `threading.Lock`，
UI 侧同时用 `busy` 标记禁用按钮。

## 两级权限（3.9.41）

开发者方法一律以 `self._need(dev=True)` 开头，**守卫在 Python 侧**：前端把按钮置灰
只是提示，任何人打开 DevTools 都能直接调 `window.pywebview.api.xxx()`。

角色只活在内存里（`self._unlocked`），进程退出即回 `user`；落盘的只有口令哈希
（`services/roles.py`）。所以"上次解锁忘了关"这种事故在结构上不存在。

## 返回值契约

每个方法都返回 dict，且**永不抛异常**——异常在 JS 那边只会变成一句
`pywebviewerror`，用户看不到真正的原因。统一是 `{"ok": bool, "message": str, ...}`。
"""
import threading

import devops
import instances
import prefs
from services import roles


def _err(message):
    return {"ok": False, "message": str(message)}


class DeskApi:
    """控制台页的 `window.pywebview.api`。构造后由 `app_shell` 持有。"""

    def __init__(self, core, proc, svcctl, opener=None):
        self._core = core
        self._proc = proc
        self._svc = svcctl
        self._opener = opener                  # opener(sid) -> dict，由 app_shell 注入
        self._lock = threading.Lock()
        self._busy = ""
        self._unlocked = False                 # 开发者会话；只在内存
        self._role_lock = threading.Lock()

    # ---------- 权限 ----------

    @property
    def _state_dir(self):
        return devops.state_dir(self._core)

    def _role(self):
        return roles.console_role(self._unlocked)

    def _need(self, dev=False):
        """守卫。返回 None 表示放行，否则返回该回给前端的错误 dict。

        `dev=True` 的方法在未解锁时**不做任何事就返回**——包括不碰文件、
        不调服务端。顺序很重要：先判权限再干活。
        """
        if not dev or self._unlocked:
            return None
        if not roles.has_secret(self._state_dir):
            return _err("还没有设置开发者口令：先在控制台「开发者」里设一个")
        return _err("需要开发者权限：先解锁（右上角锁图标）")

    def role_info(self):
        """当前角色 + 有没有设过口令。UI 用它决定显示"设置"还是"解锁"。"""
        return {"ok": True, "role": self._role(),
                "hasSecret": roles.has_secret(self._state_dir),
                "minSecret": roles.MIN_SECRET}

    def set_secret(self, text):
        """首次设置开发者口令（已设过则要求先解锁才能改）。"""
        with self._role_lock:
            if roles.has_secret(self._state_dir) and not self._unlocked:
                return _err("已经设过口令了，先解锁再改")
            ok, msg = roles.set_secret(self._state_dir, text)
            if ok:
                self._unlocked = True          # 自己设的口令，顺手进入开发者态
            return {"ok": ok, "message": msg, "role": self._role()}

    def unlock(self, text):
        """用口令进入开发者态（会话级，关窗失效）。"""
        with self._role_lock:
            if roles.check_secret(self._state_dir, text):
                self._unlocked = True
                return {"ok": True, "message": "已进入开发者模式", "role": self._role()}
            return _err("口令不对")

    def lock(self):
        """主动退出开发者态。"""
        with self._role_lock:
            self._unlocked = False
        return {"ok": True, "message": "已回到用户权限", "role": self._role()}

    # ---------- 只读（用户权限也放行） ----------

    def overview(self):
        """一次拿全：三个实例状态 + 版本 + 是否本机自启 + 日志路径。

        UI 每 3 秒轮询一次；轮询整份而不是逐实例，避免三个请求落到不同时刻
        让「运行中/启动中」在界面上左右横跳。
        """
        try:
            rows = instances.all_status(self._core, self._proc, self._svc)
        except Exception as e:                 # noqa: BLE001 —— 状态探测失败也要回给界面
            return _err("读取实例状态失败：%s" % e)
        return {"ok": True, "busy": self._busy, "instances": rows, "role": self._role(),
                "verdict": self._verdict(rows), "shared": self._shared_note()}

    def _verdict(self, rows=None):
        """顶部一句话：现在到底有几个在跑。"""
        rows = rows if rows is not None else instances.all_status(
            self._core, self._proc, self._svc)
        live = [r["label"] for r in rows if r["state"] == "running"]
        if not live:
            return "三个实例都没有在运行"
        return "在运行：" + " / ".join(live)

    def _shared_note(self):
        """必须常驻显示的一句话（见 `desktop/instances.py` 模块 docstring）。"""
        return ("三个实例共用同一份数据（config.json / meta.db / _state/），"
                "只是同一份文库的三种服务视图——不要指望它们各自扫不同的目录。")

    def logs(self, sid="local", lines=120):
        """子进程输出尾部。没有日志时 `rows` 为空数组（不是错误）。"""
        try:
            rows = instances.tail(self._core, self._proc, sid, lines)
        except Exception as e:                 # noqa: BLE001
            return _err("读日志失败：%s" % e)
        return {"ok": True, "sid": sid, "path": instances.log_path(self._core, self._proc, sid),
                "rows": rows}

    # ---------- 写操作（用户权限即可，都过锁） ----------

    def start(self, sid):
        return self._act("启动", sid, instances.start)

    def stop(self, sid):
        return self._act("停止", sid, instances.stop)

    def restart(self, sid):
        return self._act("重启", sid, instances.restart)

    def _act(self, verb, sid, fn):
        """统一的写操作外壳：串行化 + busy 标记 + 结果归一。"""
        if not self._lock.acquire(blocking=False):
            return _err("%s 上一个操作还没结束，稍等一秒" % verb)
        self._busy = "%s %s…" % (verb, sid)
        try:
            ok, msg = fn(self._core, self._proc, self._svc, sid)
            return {"ok": bool(ok), "message": str(msg), "sid": sid}
        except Exception as e:                 # noqa: BLE001 —— 进程操作失败的原文要给用户看
            return _err("%s %s 失败：%s" % (verb, sid, e))
        finally:
            self._busy = ""
            self._lock.release()

    def verify_safe(self, sid="test"):
        """测试实例的占位图探针（逐字节比对）。"""
        try:
            return instances.verify_safe(self._core, self._svc, sid)
        except Exception as e:                 # noqa: BLE001
            return _err("探针失败：%s" % e)

    # ---------- 面板窗口 ----------

    def open_panel(self, sid="local"):
        """把某个实例的网页装进一个真正的桌面窗口（不是系统浏览器）。"""
        if self._opener is None:
            return _err("窗口管理器未就绪")
        try:
            return self._opener(sid)
        except Exception as e:                 # noqa: BLE001
            return _err("打开 %s 窗口失败：%s" % (sid, e))

    def which_panel(self):
        """当前开着的面板窗口是哪个实例（没有则空串）。供 UI 高亮「已打开」按钮。"""
        return {"ok": True, "sid": getattr(self._opener, "current", "")}

    # ---------- 设置（不需要开发者口令） ----------
    #
    # 这几项刻意**不过 `_need(dev=True)`**：`devops.py` 的判据是「做错了要不要人工去捡」，
    # 而主题色、字号、轮询间隔最坏结果是"看着别扭"，点一下「恢复默认」就回来了。
    # 给调字号也上口令，只会把门槛装在不该装的地方。

    def prefs_info(self):
        """当前界面偏好 + 默认值 + 可选档位（设置面板一次渲染要用的全部常量）。

        默认值一起下发，是为了让前端**不抄一份默认值**：抄一份就会在两处漂移，
        而漂移的表现是"点了恢复默认，界面还是上次的样子"。

        `login` 这一段是注册表的**实时**状态（不是偏好里那个布尔值）：偏好说"要自启"
        但注册表里那条指向另一个路径时，界面上必须显示"已失效，重新勾一次"，
        否则用户以为在跑，实际登录后什么也没起。
        """
        try:
            values = prefs.load(self._core)
        except Exception as e:                 # noqa: BLE001 —— 读偏好失败也要能开设置面板
            return _err("读取设置失败：%s" % e)
        return {"ok": True, "values": values, "defaults": dict(prefs.DEFAULTS),
                "accents": [dict(a) for a in prefs.ACCENTS],
                "fontScales": list(prefs.FONT_SCALES),
                "instances": [{"id": s["id"], "label": s["label"],
                               "port": instances.spec(self._core, s["id"])["port"]}
                              for s in instances.SPECS],
                "path": prefs.path(self._core), "shell": self._shell_info(),
                "login": self._login_info()}

    def _login_info(self):
        """开机自启的实时状态：能不能设、注册表里现在是什么、指向哪个 exe。"""
        try:
            import autostart
            return autostart.state()
        except Exception as e:                 # noqa: BLE001 —— 探测失败也要能开面板
            return {"supported": False, "on": False, "stale": False,
                    "value": "", "expected": "", "exe": "",
                    "valueName": "", "error": str(e)}

    def set_run_at_login(self, on):
        """单独开关开机自启，**不等保存**——这个动作要立刻看到注册表的结果。

        为什么不併进 `set_prefs`：注册表可能因为 UAC/组策略/杀软拦下来，那种失败
        必须当场告诉用户。混在"保存设置"里的话，界面上只会看到一句
        "设置已保存"，而登录后什么都没发生。
        """
        try:
            import autostart
            ok, msg = autostart.sync(bool(on))
        except Exception as e:                 # noqa: BLE001
            return _err("设置开机自启失败：%s" % e)
        state = self._login_info()
        if ok:
            try:
                prefs.update_flag(self._core, "runAtLogin", bool(state.get("on")))
            except Exception as e:             # noqa: BLE001 —— 注册表成功就算成功
                return _err("启动项已写，但偏好没落盘：%s" % e)
        return {"ok": bool(ok), "message": msg, "login": state}

    def set_prefs(self, patch):
        """合并保存偏好。外观项前端自己立即应用，这里只负责落盘与校验。"""
        try:
            ok, msg, values = prefs.set_prefs(self._core, patch)
        except Exception as e:                 # noqa: BLE001
            return _err("保存设置失败：%s" % e)
        return {"ok": bool(ok), "message": msg, "values": values}

    def reset_prefs(self):
        """恢复默认。可在 DevTools 里直接调——所以它必须真的能重置，而不是只改界面。"""
        try:
            ok, msg, values = prefs.reset(self._core)
        except Exception as e:                 # noqa: BLE001
            return _err("恢复默认失败：%s" % e)
        return {"ok": bool(ok), "message": msg, "values": values}

    def _shell_info(self):
        """壳自己的环境事实：版本、三个端口、状态目录、当前角色。

        设置面板末尾那一段「关于」显示它们——排障时第一句要问的就是"你装的哪个版本、
        用的哪个端口"，让人从界面里直接抄出来，比让他去翻 exe 属性省事。
        """
        core = self._core
        return {
            "version": str(getattr(core, "PANEL", {}).get("version") or ""),
            "ports": {"local": getattr(core, "PORT", 0),
                      "remote": getattr(core, "REMOTE_PORT", 0),
                      "test": instances.TEST_PORT},
            "appDir": str(getattr(core, "APP_DIR", "")),
            "stateDir": self._state_dir,
            "role": self._role(),
        }

    def reveal_state(self):
        """在资源管理器里打开 `_state/`。有人要自己看一眼 `console_prefs.json` 时用。"""
        target = self._state_dir
        try:
            import os
            os.makedirs(target, exist_ok=True)
            os.startfile(target)               # noqa: S606 —— Windows 专用壳，不涉及命令行拼接
        except Exception as e:                 # noqa: BLE001
            return _err("打开目录失败：%s" % e)
        return {"ok": True, "message": "已打开 %s" % target}

    # ---------- 开发者：启动参数 ----------

    def launch_args(self, sid):
        """某实例的默认参数、覆盖、自定义命令与最终生效值。"""
        if self._need(dev=True):
            return _err("需要开发者权限才能查看启动参数")
        try:
            default, src = devops.effective_args(
                self._core, sid, instances.default_args(sid))
            return {"ok": True, "sid": sid, "default": list(instances.default_args(sid)),
                    "override": devops.args_override(self._core, sid) or [],
                    "custom": devops.custom(self._core, sid) or [],
                    "effective": default, "source": src}
        except Exception as e:                 # noqa: BLE001
            return _err("读取参数失败：%s" % e)

    def set_args(self, sid, argv):
        """设置参数覆盖（空数组 = 恢复默认）。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.set_args(self._core, sid, argv)
        except Exception as e:                 # noqa: BLE001
            return _err("保存参数失败：%s" % e)
        return {"ok": ok, "message": msg, "sid": sid}

    def set_custom(self, sid, argv):
        """设置完全自定义命令（等价于任意代码执行，仅开发者）。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.set_custom(self._core, sid, argv)
        except Exception as e:                 # noqa: BLE001
            return _err("保存自定义命令失败：%s" % e)
        return {"ok": ok, "message": msg, "sid": sid}

    # ---------- 开发者：config / 令牌 ----------

    def config_info(self):
        """可改的 config 字段（**不含 token**）。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            return {"ok": True, "config": devops.read_config(self._core),
                    "fields": list(devops._SAFE_KEYS)}
        except Exception as e:                 # noqa: BLE001
            return _err("读取配置失败：%s" % e)

    def set_config(self, patch):
        """改 root / port / name。不自动重启（改 root 会触发几万文件重扫）。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.set_config(self._core, patch)
        except Exception as e:                 # noqa: BLE001
            return _err("保存配置失败：%s" % e)
        return {"ok": ok, "message": msg}

    def rotate_token(self):
        """轮换主令牌；新令牌只在这一次返回里出现（设备令牌不受影响）。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg, token = devops.rotate_token(self._core)
        except Exception as e:                 # noqa: BLE001
            return _err("轮换令牌失败：%s" % e)
        return {"ok": ok, "message": msg, "token": token}

    # ---------- 开发者：备份 ----------

    def backups(self):
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            return devops.backups(self._core)
        except Exception as e:                 # noqa: BLE001
            return _err("读取备份失败：%s" % e)

    def restore_backup(self, name):
        """恢复快照。服务端会先自动快照当前库，所以可撤销。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.restore(self._core, name)
        except Exception as e:                 # noqa: BLE001
            return _err("恢复备份失败：%s" % e)
        return {"ok": ok, "message": msg}

    # ---------- 开发者：设备 ----------

    def devices(self):
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            return devops.devices(self._core)
        except Exception as e:                 # noqa: BLE001
            return _err("读取设备失败：%s" % e)

    def set_device_role(self, device_id, role):
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.set_role(self._core, device_id, role)
        except Exception as e:                 # noqa: BLE001
            return _err("改设备权限失败：%s" % e)
        return {"ok": ok, "message": msg}

    def demote_devices(self):
        """一次把所有设备降成用户权限。"""
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok, msg = devops.demote_all(self._core)
        except Exception as e:                 # noqa: BLE001
            return _err("批量降级失败：%s" % e)
        return {"ok": ok, "message": msg}

    def revoke_device(self, device_id):
        if self._need(dev=True):
            return self._need(dev=True)
        try:
            ok = devops.revoke(self._core, device_id)
        except Exception as e:                 # noqa: BLE001
            return _err("吊销设备失败：%s" % e)
        return {"ok": bool(ok), "message": "已吊销" if ok else "设备不存在"}
