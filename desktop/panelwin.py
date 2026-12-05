# -*- coding: utf-8 -*-
"""desktop/panelwin.py —— 面板窗口的开关与复用（控制台点「打开」时用）。

## 为什么要一个类而不是函数

控制台需要知道「现在开着的是哪个实例」，才能在列表里把那个实例的按钮标成「已打开」；
而且用户来回点三个实例时，不该越开越多窗口。所以：

  * 同一时刻**只有一个面板窗口**；切实例 = 换 URL，不新建窗口；
  * 窗口被用户关掉后置空，下次打开重新建（`closed` 事件里复位）；
  * `current` 暴露给控制台页做高亮。

## 线程安全（实测结论，别凭直觉改）

pywebview 为每次 js_api 调用起一个独立线程（`webview/util.py:335`）。沙盒里实测下来，
**从那个线程直接 create_window / evaluate_js / hide / destroy 都是可以的**（运行期建
第二窗口能读到内容，跨窗口 evaluate_js 与 hide/show 全部正常）。所以这里不做"回主线程"
的绕行——绕行反而要引入一个轮询泵和它自己的竞态。**但**串行化仍然必要：两个按钮同一秒
点两次会建出两个窗口。
"""
import threading

import pageopts
import winz


class PanelWindows:
    """`DeskApi(..., opener=PanelWindows(...))`：可调用对象 + `.current` 属性。"""

    def __init__(self, build_url):
        self._build_url = build_url          # build_url(sid) -> str | None
        self._win = None
        self._lock = threading.Lock()
        self.current = ""

    def __call__(self, sid):
        url = self._build_url(sid)
        if not url:
            return {"ok": False, "message": "未知实例 %s" % sid}
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "message": "窗口正在切换，稍等一秒再点"}
        try:
            return self._swap(sid, url)
        except Exception as e:               # noqa: BLE001 —— 建窗失败的原文要给用户看
            self._win = None
            self.current = ""
            return {"ok": False, "message": "开窗失败：%s" % e}
        finally:
            self._lock.release()

    def _swap(self, sid, url):
        import webview
        title = "%s · %s" % (pageopts.PANEL_TITLE, sid)
        if self._win is not None:
            try:
                self._win.load_url(url)
                self._win.set_title(title)
                self._win.show()
                winz.show_forward(self._win)
                self.current = sid
                return {"ok": True, "message": "已切到 %s" % sid, "reused": True}
            except Exception:                # noqa: BLE001 —— 窗口已被用户关掉，走重建
                self._win = None
        win = webview.create_window(title, url=url, **pageopts.panel_kwargs())
        pageopts.attach_shim(win)
        win.events.closed += self._on_closed
        self._win = win
        self.current = sid
        winz.show_forward(win)
        return {"ok": True, "message": "已打开 %s 窗口" % sid, "reused": False}

    def _on_closed(self):
        self._win = None
        self.current = ""

    def close(self):
        """退出时收尾（用户从控制台退出 / 窗口全关）。"""
        win, self._win = self._win, None
        self.current = ""
        if win is None:
            return
        try:
            win.destroy()
        except Exception:                    # noqa: BLE001 —— 已关掉的窗口 destroy 会抛
            self._win = None                 # 视同已关：句柄必须作废，否则下次复用一个死窗口
