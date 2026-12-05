# -*- coding: utf-8 -*-
"""desktop/app_shell.py —— 桌面应用主入口：控制台窗口 + 按需打开的面板窗口。

## 它是什么

3.9.49 之前，用户双击的是 `Index.exe`——tkinter 画出来的启动面板，点卡片开**系统浏览器**看
网页。3.9.50 起启动器与浏览器前端整份下线，入口只剩这一个 exe，窗口是**两个真正的窗口**：

  * **控制台窗口**（启动即出现）—— 本地/远程/测试三个实例的状态、起停、重启、日志、
    「打开窗口」；页面是本地的 `desktop/ui/control.html`，经 pywebview 的 `js_api`
    直接调 Python（见 `desktop/api.py`）；
  * **面板窗口**（点「打开窗口」才建）—— 装某个实例的网页本体，没有地址栏。

底层用 pywebview + 系统已装的 **WebView2 Runtime**（Win10/11 与 Edge 自带，无需下载
Chromium），所以打包只有约 13 MB，而 Electron 同功能要 150 MB 起。

## 为什么这样拼

* **进程管理一行没重写**：`desktop/procs.py` 里 `_spawn` 的四步（"清旧进程 → 原子进程
  日志 → 等端口 → 核验监听者确实是本进程"）每一条都是踩过坑写下的，见 `desktop/instances.py`；
* **基座先算再 import**：`desktop/rt.py` 的 `PORT` / `PY` / `APP_DIR` / `PROC` 都是导入期
  求值，所以先 `desktop/shellenv.prepare()` 把项目根塞进 `sys.path`，再 import 它们；
* **控制台页必须用 `file://`**：`http_server=True` 下 js_api 会整个失效（实测
  `window.pywebview` 为 None，第二窗口 `Main window failed to start`）；
* **关窗 ≠ 停服务，退出 = 全关**：关控制台窗口只是收进托盘（服务照常在跑）；从托盘
  点「退出」才会把三个实例一起停掉，再销毁窗口。两条路都收在 `instances.stop_all()`，
  它末尾会按命令行清扫 `app.py` 孤儿进程——面板自重启（`os.execv`）换出来的那个进程
  不在 `core.PROC` 里、也未必还在原端口，只停三个实例会漏掉它。
* **关窗 ≠ 退出应用**：3.9.44 起关控制台窗口只是收进系统托盘（`desktop/tray.py`），
  托盘右键「退出」才真退。托盘起在 `webview.start(func=...)` 给的线程里（`Icon.run()`
  要主线程且阻塞，只有 `run_detached()` 能与 WinForms 消息循环并存）。

窗口参数与三个必须纠正的 pywebview 默认值都在 `desktop/pageopts.py`。

控制台自己的界面偏好（主题色 / 缩放 / 轮询间隔 / 关窗行为 / 自启哪些实例）存在
`_state/console_prefs.json`，读写都在 `desktop/prefs.py`；这些**不进** `config.json`，
因为那是服务端配置（三个实例共用一份），而偏好只属于这台机器上的这个窗口。
`_auto_start()` 是唯一读它的启动路径：按设置勾选在后台拉起实例，默认全不勾。

用法：python desktop/app_shell.py        （源码态；打包见 `desktop/AppShell.spec`）
"""
import sys
import threading

import webview

import shellenv

# 必须先 prepare() 再 import 其余同级模块：`desktop/api.py` 顶层就 `from services import roles`，
# 而 `python desktop/app_shell.py` 时 sys.path[0] 是 desktop/、不是项目根。
shellenv.prepare()

import api                        # noqa: E402 —— 见上：必须在 prepare() 之后
import instances                  # noqa: E402
import pageopts                   # noqa: E402
import panelwin                   # noqa: E402
import prefs                      # noqa: E402
import svcctl                     # noqa: E402
import tray                       # noqa: E402
import winz                       # noqa: E402


def _boot():
    """绑定运行时基座 → 返回 (core, proc)。不做任何起服务动作，控制台自己决定。"""
    return shellenv.bind()


def _fail_html(note):
    """基座都绑不上时，把原因画在窗口里——静默退出最难排查。"""
    safe = note.replace("&", "&amp;").replace("<", "&lt;")
    return ("<body style='background:%s;color:#eaeaea;font:14px/1.75 sans-serif;padding:48px'>"
            "<h3 style='font-weight:600;margin:0 0 12px'>桌面壳未能启动</h3>"
            "<p style='margin:0'>%s</p></body>" % (pageopts.BG, safe))


def _attach_tray(core, proc, windows, console, box):
    """在 webview 的 func 线程里点火：建托盘 + 注册「关窗收进托盘」。

    `Icon.run()` 必须主线程且阻塞，而主线程在 `webview.start()` 里；`run_detached()`
    另起线程跑自己的消息循环，与 WinForms 那个互不干扰（实测 `_running`/`visible`/`_hwnd`
    三者齐全）。控制台窗口对象在 `create_window()` 返回时就有了，不用等 `shown`。

    `box` 是为了把实例交回 `main()`：`webview.start(func=...)` 会丢掉 func 的返回值，
    而退出后必须显式 `stop()` 托盘，否则进程结束时通知区会留一个"幽灵图标"
    （鼠标划过才消失）。
    """
    t = tray.Tray(core, proc, svcctl, opener=windows, console=console)
    console.events.closing += t.on_console_closing
    t.start()
    box["tray"] = t
    print("[tray] 已就位：关闭控制台窗口只收进托盘，右键图标可退出")
    _start_minimized(core, console)
    _auto_start(core, proc, box)


def _start_minimized(core, console):
    """登录自启（`--autostart`）且设置里勾了「静默启动」→ 开窗后立刻收进托盘。

    只认命令行开关，不只看偏好：偏好在手动双击时也是 `True`（用户勾了"登录时静默"），
    如果无条件照它执行，用户双击图标会看到窗口一闪就消失——那是最像"程序坏了"的表现。
    登录拉起那条命令行由 `desktop/autostart.py` 的 `command()` 拼，两处必须对得上。
    """
    if "--autostart" not in sys.argv:
        return
    try:
        if not prefs.start_minimized(core):
            return
    except Exception as e:                   # noqa: BLE001 —— 读偏好失败就正常开窗
        print("[shell] 读静默启动偏好失败，按正常开窗：%s" % e)
        return
    threading.Thread(target=lambda: _hide_quietly(console), daemon=True).start()


def _hide_quietly(console):
    try:
        console.hide()
        print("[shell] 登录自启：已按设置收进托盘")
    except Exception as e:                   # noqa: BLE001 —— 藏窗口失败不该影响启动
        print("[shell] 收进托盘失败：%s" % e)


def _auto_start(core, proc, box):
    """按设置里勾的实例在后台拉起。**必须在托盘起来之后**，且自己一条线程。

    为什么不在这里同步起：`instances.start()` 要等端口就绪（最长 30 秒）。放在这条
    WebView 的 func 线程上，控制台第一屏会被冻住十几秒——用户看到的是一个卡死的窗口。

    为什么默认全不勾：装上新版就凭空多出两个后台进程（其中一个还听 0.0.0.0），
    是最容易被当成"这软件有毛病"的那种升级。想省一步的人自己去设置里勾。
    """
    try:
        want = prefs.auto_start(core)
    except Exception as e:                   # noqa: BLE001 —— 读偏好失败不该拦住启动
        print("[shell] 读自启设置失败：%s" % e)
        return
    if not want:
        return

    def run():
        for sid in want:
            try:
                ok, msg = instances.start(core, proc, svcctl, sid)
                print("[shell] 自启 %s %s：%s" % ("成功" if ok else "失败", sid, msg))
            except Exception as e:           # noqa: BLE001 —— 一个起不来不该拦住后面两个
                print("[shell] 自启 %s 抛错：%s" % (sid, e))
        tray_ = box.get("tray")
        if tray_ is not None:
            tray_._refresh(force=True)      # 菜单立刻反映出真实状态，而不是等下一轮轮询

    threading.Thread(target=run, daemon=True).start()


def _stop_instances(core, proc, why):
    """退出前的兜底：把三个实例停干净（托盘已经停过就跳过）。

    「退出后所有进程自动关闭」不能只依赖托盘那个退出分支——`webview.start()` 还可能
    因为别的原因返回（窗口被外部销毁、异常），这条路一样要收尾。
    """
    try:
        for sid, ok, msg in instances.stop_all(core, proc, svcctl):
            print("[shell] %s %s：%s" % ("已停" if ok else "未停", sid, msg))
    except Exception as e:                   # noqa: BLE001 —— 退出路径不许再抛
        print("[shell] %s时停止实例失败：%s" % (why, e))


def main():
    pageopts.configure()
    try:
        core, proc = _boot()
    except Exception as e:                   # noqa: BLE001 —— 绑不上要把原文显示给用户
        print("[shell] 绑定运行时基座失败：%s" % e)
        webview.create_window(pageopts.CONSOLE_TITLE, html=_fail_html(str(e)),
                              background_color=pageopts.BG, text_select=True,
                              **pageopts.CONSOLE_SIZE)
        return 1

    windows = panelwin.PanelWindows(build_url=lambda sid: instances.url(core, sid))
    desk = api.DeskApi(core, proc, svcctl, opener=windows)
    print("[shell] 控制台就绪：本地 %d / 远程 %d / 测试 %d"
          % (core.PORT, core.REMOTE_PORT, instances.TEST_PORT))

    window = webview.create_window(pageopts.CONSOLE_TITLE, url=pageopts.console_url(),
                                   js_api=desk, **pageopts.console_kwargs())
    box = {}
    # 置顶守护：这个壳不需要任何置顶窗口，2 秒一轮把本进程的 TOPMOST 位清掉。
    # 用户报的「控制台永远压在面板上面」就是那个位在运行期被某条路径设上去之后
    # 一直生效导致的（见 desktop/winz.py 的 docstring）。
    winz.start_guard()
    # 托盘在 start 的 func 线程里起（不能在这里起：Icon 要的是"非主线程"才行）
    webview.start(func=lambda: _attach_tray(core, proc, windows, window, box),
                  gui="edgechromium", private_mode=False)   # private_mode 必须 False，否则 localStorage 每次清空
    winz.stop_guard()
    tray_ = box.get("tray")
    if tray_ is not None:
        tray_.stop()
    if tray_ is None or not tray_.stopped:
        # 托盘自己那条退出路径已经停过了，这里只管"事件循环莫名结束"的情况
        _stop_instances(core, proc, "退出")
    windows.close()
    print("[shell] 已退出（三个实例均已停止）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
