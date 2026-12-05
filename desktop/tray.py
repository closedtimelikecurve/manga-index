# -*- coding: utf-8 -*-
"""desktop/tray.py —— 系统托盘：通知区图标 + 右键菜单 + 「关闭到托盘」。

## 为什么要有托盘

控制台是一个会被最小化/关闭的普通窗口。没有托盘时，把它关掉就等于"整个应用消失"，
而服务还在后台跑——用户只能去任务管理器找。托盘把「窗口」和「应用」解耦：

  * 关控制台窗口 = 收进托盘（进程还在，服务还在）；
  * 托盘右键 = 直接起停三个实例、打开面板窗口、把控制台叫回来；
  * 托盘里点「退出」= 真的退出：**先停掉三个实例**，再销毁所有窗口
    （→ pywebview 事件循环结束 → 进程退出），不留后台进程。

**退出即全关**（3.9.45 起）：`quit()` 先 `instances.stop_all()` 再销毁窗口。只停三个
实例还不够——面板自重启走 `os.execv`，换出来的进程不在 `core.PROC` 里、也未必还在原
端口，所以 `stop_all()` 末尾补一次按命令行含 `app.py` 的清扫，才算"全关"。

## 两条实测结论（别凭直觉改）

1. **`Icon.run()` 要主线程且阻塞，用不了**。pywebview 的主线程在 `webview.start()` 里，
   所以只能在 `webview.start(func=...)` 给的那个线程里调 `Icon.run_detached()`——它内部
   就是 `threading.Thread(target=self._run).start()`，托盘消息循环与 WinForms 消息循环
   各跑各的，互不干扰（实测 `_running`/`visible`/`_hwnd` 三者齐全）。
2. **菜单文字可以随状态变，但必须自己催 `update_menu()`**。pystray 不在弹出菜单时重建
   菜单，所以状态变了要主动通知；这里只在"状态签名"变化时才重建，避免每 2.5 秒把
   HMENU 拆了重建一次（菜单正开着的时候拆，弹窗会闪一下）。

## 关窗拦截

pywebview 的 `closing` 事件是**同步、可取消**的：回调 `return False` 就等于
`args.Cancel = True`。所以「关闭到托盘」不需要 hook 任何 Win32 消息，注册一个回调足够。
真正退出时（`_quitting`）放行，否则窗口全关会触发 `WinForms.Application.Exit()`，
`webview.start()` 返回、进程就没了。
"""
import os
import sys
import threading
import time

from PIL import Image
from pystray import Icon, Menu, MenuItem

import instances
import prefs
import winz

POLL_SECONDS = 2.5
"""托盘状态的轮询间隔。一次 `all_status()` 只会做「连端口 + 一个 JSON GET」，很轻。

控制台的设置面板另有一个 `pollSeconds`（页面轮询间隔），两者互不影响：这个只在
托盘图标存在时才跑，改它要重起托盘，收益不值。"""

_STATE_TEXT = {
    "running": "运行中",
    "stopped": "未启动",
    "starting": "启动中",
    "foreign": "端口被占用",
    "unknown": "未知",
}


def _icon_image(app_dir):
    """优先用项目里的 index.ico（与 exe 图标同一个），缺了就用一块纯色兜底。"""
    path = os.path.join(app_dir, "index.ico")
    try:
        img = Image.open(path)
        img.load()
        return img.convert("RGBA")
    except Exception:                      # noqa: BLE001 —— 图标缺失不该让托盘起不来
        return Image.new("RGBA", (64, 64), (255, 61, 242, 255))


class Tray:
    """托盘本体。`start()` 之后由 `stop()` 或用户的「退出」结束。

    `console` 是控制台窗口句柄（用来 hide/show），`opener` 是 `panelwin.PanelWindows`
    实例（用来开面板窗口）——两者都只在运行时才存在，所以以参数传入而不是自己创建。
    """

    def __init__(self, core, proc, svc, opener, console, name="Index Desktop"):
        self._core, self._proc, self._svc = core, proc, svc
        self._opener = opener
        self._console = console
        self._name = name
        self._rows = []
        self._sig = None
        self._icon = None
        self._stop_flag = False
        self._quitting = False
        self._work = threading.Lock()
        self._notified = False
        self._title = ""
        self.stopped = False
        """退出流程是否已经停过实例（`main()` 收尾据此决定要不要再补一次）。"""

    # ---------- 生命周期 ----------

    def start(self):
        """在工作线程里点火（`webview.start(func=...)` 那个线程），不阻塞。"""
        self._icon = Icon(self._name, _icon_image(self._core.APP_DIR),
                          self._name, self._menu())
        self._icon.run_detached()
        threading.Thread(target=self._poller, daemon=True).start()

    def stop(self):
        """停掉托盘：图标消失、消息循环结束。已经停过多次也安全。"""
        self._stop_flag = True
        icon, self._icon = self._icon, None
        if icon is None:
            return
        try:
            icon.stop()
        except Exception as e:             # noqa: BLE001 —— 退出路径不许再抛
            self._log("[tray] 停止托盘失败：%s" % e)

    # ---------- 菜单 ----------

    def _menu(self):
        rows = [
            MenuItem("打开控制台", self.show_console, default=True),
            Menu.SEPARATOR,
        ]
        for r in self._rows:
            rows.append(MenuItem(self._label(r), Menu(*self._row_items(r))))
        if not self._rows:
            rows.append(MenuItem("（正在读取实例状态…）", None, enabled=False))
        rows.append(Menu.SEPARATOR)
        rows.append(MenuItem("退出 %s" % self._name, self.quit))
        return Menu(*rows)

    def _label(self, row):
        return "%s  %d · %s" % (row["label"], row["port"], self._state_text(row))

    @staticmethod
    def _state_text(row):
        text = _STATE_TEXT.get(row["state"], row["state"])
        if row["state"] == "running" and row["version"]:
            return "%s v%s" % (text, row["version"])
        return text

    def _row_items(self, row):
        sid = row["id"]
        running = row["state"] == "running"
        busy = row["state"] == "starting"
        return [
            MenuItem("打开窗口", self._bind(sid, "open"), enabled=running),
            MenuItem("启动", self._bind(sid, "start"), enabled=not running and not busy),
            MenuItem("停止", self._bind(sid, "stop"), enabled=running and not busy),
            MenuItem("重启", self._bind(sid, "restart"), enabled=running),
        ]

    def _bind(self, sid, verb):
        def handler(icon=None, item=None):
            self.act(sid, verb)
        return handler

    # ---------- 动作 ----------

    def act(self, sid, verb):
        """菜单动作一律丢到工作线程：启停要等端口，占着托盘线程会让菜单僵住。"""
        if not self._work.acquire(blocking=False):
            self._notify("上一个操作还没结束，稍等")
            return
        threading.Thread(target=self._act_run, args=(sid, verb), daemon=True).start()

    def _act_run(self, sid, verb):
        try:
            ok, msg = self._dispatch(sid, verb)
            self._refresh(force=True)
            self._notify(msg)
            if not ok:
                self._log("[tray] %s %s 失败：%s" % (verb, sid, msg))
        finally:
            self._work.release()

    def _dispatch(self, sid, verb):
        if verb == "open":
            res = self._opener(sid) if self._opener else None
            if not isinstance(res, dict):
                return False, "窗口管理器未就绪"
            return bool(res.get("ok")), str(res.get("message") or "")
        fn = {"start": instances.start, "stop": instances.stop,
              "restart": instances.restart}.get(verb)
        if fn is None:
            return False, "未知动作 %s" % verb
        return fn(self._core, self._proc, self._svc, sid)

    def show_console(self, icon=None, item=None):
        """托盘左键 / 菜单首项：把控制台叫回来（收进托盘时它就是 hide 状态）。"""
        win = self._console
        if win is None:
            return
        threading.Thread(target=self._show_win, args=(win,), daemon=True).start()

    def _show_win(self, win):
        try:
            win.show()
            win.restore()
            winz.show_forward(win)         # 控制台回来时也要压过面板，否则「叫不回来」
        except Exception as e:             # noqa: BLE001 —— 窗口已销毁时 show 会抛
            self._log("[tray] 显示控制台失败：%s" % e)

    # ---------- 关窗到托盘 ----------

    def on_console_closing(self, *_):
        """`closing` 回调：返回 False 取消关闭 → 收进托盘；退出流程中返回真值放行。

        设置面板里可以把「关窗收进托盘」关掉。那时关闭按钮就该真的关掉应用，
        否则用户在设置里关了一个开关，界面上什么也没发生——这类"设置看起来没生效"
        比功能本身更伤信任。所以这一支直接走 `quit()`（它会先停三个实例再销毁窗口），
        并**返回 True**：让窗口真关，事件循环随之结束。
        """
        if self._quitting:
            return True
        if not self._close_to_tray():
            self.quit()
            return True
        threading.Thread(target=self._hide_console, daemon=True).start()
        return False

    def _close_to_tray(self):
        """实时读偏好（不缓存）：改完立刻生效，不需要重起托盘。"""
        try:
            return prefs.close_to_tray(self._core)
        except Exception as e:             # noqa: BLE001 —— 读偏好失败按"收进托盘"处理
            self._log("[tray] 读关窗偏好失败，按收进托盘处理：%s" % e)
            return True

    def _hide_console(self):
        win = self._console
        if win is None:
            return
        try:
            win.hide()
        except Exception as e:             # noqa: BLE001
            self._log("[tray] 收进托盘失败：%s" % e)
        if not self._notified:
            self._notified = True
            self._notify("窗口已收进托盘，服务照常在跑；右键托盘图标可以再打开或退出。")

    # ---------- 退出 ----------

    def quit(self, icon=None, item=None):
        """真的退出：**先停三个实例**，再销毁窗口 → 事件循环结束 → 进程退出。"""
        self._quitting = True
        self._stop_flag = True
        threading.Thread(target=self._quit_run, daemon=True).start()

    def _quit_run(self):
        import webview

        # 先把窗口藏起来：停三个实例最长要十几秒（每个都要等端口释放），
        # 让窗口一直停在"点了退出但没反应"的样子比直接消失更让人怀疑。
        for win in list(getattr(webview, "windows", []) or []):
            try:
                win.hide()
            except Exception as e:         # noqa: BLE001 —— 已关掉的窗口 hide 会抛
                self._log("[tray] 隐藏窗口失败（可能已关）：%s" % e)
        self._notify("正在停止实例…")
        try:
            results = instances.stop_all(self._core, self._proc, self._svc)
        except Exception as e:             # noqa: BLE001 —— 停服务失败也必须能退出窗口
            results = []
            self._log("[tray] 停止实例失败：%s" % e)
        for sid, ok, msg in results:
            self._log("[tray] %s %s：%s" % ("已停" if ok else "未停", sid, msg))
        self.stopped = True
        for win in list(getattr(webview, "windows", []) or []):
            try:
                win.destroy()
            except Exception as e:         # noqa: BLE001 —— 已关掉的窗口 destroy 会抛
                self._log("[tray] 销毁窗口失败（可能已关）：%s" % e)
        self._log("[tray] 已退出（三个实例已停止）")

    # ---------- 轮询 ----------

    def _poller(self):
        while not self._stop_flag:
            self._refresh()
            time.sleep(POLL_SECONDS)

    def _refresh(self, force=False):
        icon = self._icon
        if icon is None:
            return
        try:
            rows = instances.all_status(self._core, self._proc, self._svc)
        except Exception as e:             # noqa: BLE001 —— 轮询线程不许死
            self._log("[tray] 取实例状态失败：%s" % e)
            return
        sig = tuple((r["id"], r["state"], r["version"]) for r in rows)
        if force or sig != self._sig:
            self._sig = sig
            self._rows = rows
            try:
                icon.menu = self._menu()   # setter 内部就会 update_menu()
            except Exception as e:         # noqa: BLE001 —— 菜单正开着时重建可能失败
                self._log("[tray] 重建菜单失败：%s" % e)
        self._set_title(rows)

    def _set_title(self, rows):
        alive = [r["label"].replace("实例", "") for r in rows if r["state"] == "running"]
        text = "%s · %s" % (self._name, " / ".join(alive) if alive else "全部未启动")
        if text == self._title:
            return
        self._title = text
        icon = self._icon
        if icon is None:
            return
        try:
            icon.title = text
        except Exception as e:             # noqa: BLE001 —— 标题是装饰，失败不影响开窗
            self._log("[tray] 改标题失败：%s" % e)

    # ---------- 杂项 ----------

    def _notify(self, message):
        icon = self._icon
        if icon is None or not message:
            return
        if not self._notify_on():
            return
        try:
            icon.notify(str(message), self._name + " · 托盘")
        except Exception as e:             # noqa: BLE001 —— 通知受系统设置限制（免打扰），不是故障
            self._log("[tray] 气泡通知未送达：%s" % e)

    def _notify_on(self):
        """气泡通知开关（设置面板可关）。读失败就照旧弹——少一条提示比静默好。"""
        try:
            return prefs.notify_on(self._core)
        except Exception as e:             # noqa: BLE001
            self._log("[tray] 读通知偏好失败，按开启处理：%s" % e)
            return True

    @staticmethod
    def _log(text):
        """打包后 `sys.stdout` 是 None（`console=False`），`print` 会抛 AttributeError。

        这里用**判断**而不是 try/except：托盘已经在给用户干活了，日志只是诊断，
        没有可写的地方就安静跳过，不能让它变成第二个故障。
        """
        if sys.stdout is None:
            return
        print(text)
