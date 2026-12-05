# -*- coding: utf-8 -*-
"""desktop/pageopts.py —— pywebview 的窗口参数与必须纠正的三个默认值。

## 为什么单独一个模块

`desktop/app_shell.py`（控制台窗口）与 `desktop/api.py`（按需打开的面板窗口）都要开窗，
两边必须**用同一套参数**，否则「控制台里打开的窗口」和「启动时那个窗口」行为不一致
（能不能下载、点了链接去哪、能不能选中文字，全在这里决定）。

## 三个必须显式纠正的默认值

逐条对照过 pywebview 6.2.1（webview/__init__.py 与 platforms/edgechromium.py）：

  * `ALLOW_DOWNLOADS=False`（默认）→ `on_download_starting` 首句就把下载 Cancel 掉，
    面板的备份导出与图片另存会**静默失败**。置 True 后走 WinForms 原生「另存为」。
  * `OPEN_EXTERNAL_LINKS_IN_BROWSER=True`（默认）→ `on_new_window_request` 把任何
    `window.open` 甩给系统浏览器，桌面应用立刻"漏气"。置 False 并**自己接管**
    （见 `OPEN_SHIM`，把弹窗改成本窗口内下载）。
  * `create_window(text_select=False)`（函数默认）→ 注入 `user-select:none`，
    「复制令牌」「选文件名」这类操作全部失效。显式传 True。

另：`private_mode` 是 `start()` 的**参数**，不在 `settings` 里——写错会在启动时抛 KeyError。
"""
import os
import sys

# 与面板深色底一致，页面首帧到达前不闪白（`static/style.css` 的 --bg 是 #08060f）
BG = "#0b0b0b"
PANEL_TITLE = "Index Desktop"
CONSOLE_TITLE = "Index Desktop · 控制台"

# 面板窗口的标题由页面自己写（`static/js/core.js:398` 设成「<文库名> - 本地文库」），
# 而系统里显示的应该是**应用名**。所以给 document.title 套一层前缀：
# 页面写什么，窗口标题就是「Index Desktop · 什么」。用属性描述符而不是轮询或
# MutationObserver——标题是小字符串，拦截写入最省事，也不会与页面自己的赋值打架。
TITLE_PREFIX = "Index Desktop"
TITLE_SHIM = """
(function () {
  if (window.__indexShellTitle) { return; }
  window.__indexShellTitle = true;
  var d = Object.getOwnPropertyDescriptor(Document.prototype, 'title');
  if (!d || !d.set) { return; }
  Object.defineProperty(document, 'title', {
    configurable: true,
    get: function () { return d.get.call(document); },
    set: function (v) {
      var s = String(v == null ? '' : v);
      d.set.call(document, s ? '%s · ' + s : '%s');
    }
  });
  // 安装时页面往往已经把标题写好了（core.js 在首屏就设），这里补一次前缀，
  // 否则用户要等到下一次导航才看见应用名。
  var cur = d.get.call(document);
  if (cur && cur.indexOf('%s') !== 0) {
    d.set.call(document, '%s · ' + cur);
  }
})();
""" % (TITLE_PREFIX, TITLE_PREFIX, TITLE_PREFIX, TITLE_PREFIX)

# 控制台：左列表右详情，1080 宽够放下 200 行日志；min_size 兜住窄屏
CONSOLE_SIZE = dict(width=1080, height=720, min_size=(860, 560))
PANEL_SIZE = dict(width=1280, height=900, min_size=(900, 600))

# 接管 window.open：面板里只有一处（`static/js/panel.js` 的备份导出，URL 指向
# /api/backup/export?token=...）。WebView2 的 NewWindowRequested 被
# OPEN_EXTERNAL_LINKS_IN_BROWSER=False 改成"本窗口内跳转"，那会把整个面板顶掉换成一段
# JSON；所以改成用 <a download> 触发一次真正的下载，交给 ALLOW_DOWNLOADS 的另存为。
OPEN_SHIM = """
(function () {
  if (window.__indexShellOpen) { return; }
  window.__indexShellOpen = true;
  var orig = window.open;
  window.open = function (u) {
    if (!u) { return orig.apply(window, arguments); }
    var a = document.createElement('a');
    a.href = u; a.download = ''; a.rel = 'noopener';
    a.style.display = 'none';
    document.body.appendChild(a); a.click(); a.remove();
    return null;
  };
})();
"""


def configure():
    """纠正 pywebview 的两个全局默认值（第三个 text_select 是逐窗口参数）。"""
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False


def ui_dir():
    """控制台静态页目录：打包后取 _MEIPASS 里的副本，源码态取 desktop/ui。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        for cand in (os.path.join(base, "desktop", "ui"), os.path.join(base, "ui")):
            if os.path.isdir(cand):
                return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")


def console_url():
    """控制台页的 file:// URL——**不能用 http_server=True 托管**（实测 js_api 会整个失效）。"""
    path = os.path.join(ui_dir(), "control.html")
    return "file:///" + path.replace("\\", "/")


def console_kwargs():
    return dict(background_color=BG, text_select=True, **CONSOLE_SIZE)


def panel_kwargs():
    return dict(background_color=BG, text_select=True, **PANEL_SIZE)


def attach_shim(window):
    """给窗口挂上 window.open 与 document.title 两个垫片（loaded 事件里 evaluate_js）。"""
    window.events.loaded += lambda: window.evaluate_js(OPEN_SHIM + TITLE_SHIM)
