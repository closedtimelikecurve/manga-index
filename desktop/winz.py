# -*- coding: utf-8 -*-
"""desktop/winz.py —— Win32 窗口层级纠偏：这个壳不许有任何置顶窗口。

## 为什么需要这一层

用户报的现象是「控制台窗口永远压在面板窗口上面」。查下来 pywebview 自己不设
置顶（`create_window(on_top=False)` 是默认，窗口创建后实测 `WS_EX_TOPMOST` 没置位），
但**运行期间这个位会莫名出现**——在用户实际使用的实例上抓到过
`exstyle=0x50108`（0x8 就是 `WS_EX_TOPMOST`）。任务栏右键「总在最前」、某些 shell
扩展、老的残留实例，任何一条路径都能把它置上去；而一旦置上去，**它就一直有效**，
面板再怎么点都翻不过控制台——这正是用户说的「永远」。

所以不追根因（那是个无底洞，而且下次换个来源还会复现），改成**把「本进程没有置顶
窗口」当成不变量来维持**：

  * `start_guard()` 起一条 2 秒一轮的守护线程，把本进程所有顶层窗口的 TOPMOST 位
    清掉——谁设的都不管，反正这个壳不需要置顶；
  * `show_forward()` 在每次显示面板后做一小段密集纠偏，覆盖"刚显示就被某条激活路径
    又顶上去"的窗口期；
  * 清位用 `SetWindowPos(hwnd, HWND_NOTOPMOST, ...)`（不是只改 exstyle——后者绕过窗口
    管理器的记账，某些情况下会被系统在下一次激活时改回去），提层用
    `SetWindowPos(hwnd, HWND_TOP, ...)`，两者都带 `SWP_NOACTIVATE`：不抢焦点、
    不打断用户正在控制台里输入的文本框。

## 拿句柄的两条路

`hwnd_for()` 先走 pywebview 内部（`BrowserView.instances[uid].Handle`，稳定且精确）。
**不按标题匹配**：控制台标题会被页面里的 `document.title` 改掉（`static/js/core.js`
会写成「<文库名> - 本地文库」），按标题匹配在这里没有一条可靠的判据。

## 代价

`demote_all()` 一次 `EnumWindows` + 每个窗口一次 `GetWindowLongW`，本进程只有三四个
顶层窗口，实测一轮不到 1 毫秒。2 秒一轮的常驻开销可以忽略。

## argtypes 必须钉死（这条踩过一次，别再删）

`_user32()` 会给每个用到的 entry point 设 `argtypes`/`restype`。原因是 **HWND 在 64 位上
是指针宽度**，不声明的话 ctypes 按 `c_int` 传，句柄 > 2^31 时被截断——`SetWindowPos`
会对一个不存在的窗口操作，返回值看起来正常、什么也没发生。

更阴的是：`ctypes.windll.user32` 是**进程级缓存对象**，探针脚本里一旦写过
`u.SetWindowPos.argtypes = ...`，产品代码拿到的就是同一份已签好名的对象。于是
「探针能清掉置顶、打包版清不掉」——我第一次就是这么被骗过去的（`demote_all()` 回 3，
但在打包版里 7 个 tick 全是 0）。验证这类 Win32 副作用，必须**只用产品代码自己的函数**
发起调用，不能在外面先改签名。

## 非 Windows

桌面壳只跑 Windows（pywebview + WebView2），但 `tests/` 会 import 这个模块，所以每个
入口在非 win32 上都安静返回 0/False/None，不抛。
"""
import ctypes
import os
import sys
import threading
import time

# Windows 上是 `WINFUNCTYPE`；其它平台没有这个工厂，退回 `CFUNCTYPE` 让 import 永远成立
# （这个模块被 `tests/` import，测试不该因为平台而收集失败）。
_CALLBACK = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

HWND_NOTOPMOST = -2
HWND_TOP = 0
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
GUARD_SECONDS = 2.0

_stop = threading.Event()


def _user32():
    """返回 user32 句柄；非 Windows 或加载失败返回 None（调用方据此短路）。

    **必须在这里钉死 argtypes**：HWND 在 64 位上是指针宽度，不声明的话 ctypes 按
    `c_int` 传，句柄 > 2^31 时会被截断——调用看起来"成功"（返回非 0），实际作用在
    一个不存在的窗口上，什么也没发生。这个坑在探针脚本里被脚本自己的
    `argtypes = ...` 掩盖了（`ctypes.windll.user32` 是进程级缓存，谁设谁生效），
    于是"探针能清掉、产品版清不掉"。
    """
    if sys.platform != "win32":
        return None
    try:
        u = ctypes.windll.user32
    except Exception:                      # noqa: BLE001 —— 壳要能降级运行
        return None
    _set_signatures(u)
    return u


_SIGNED = False


def _set_signatures(u):
    """给用到的每个 entry point 钉签名（幂等）。"""
    global _SIGNED
    if _SIGNED:
        return
    try:
        u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SetWindowPos.restype = ctypes.c_bool
        u.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
        u.GetWindowTextLengthW.restype = ctypes.c_int
        u.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u.IsWindowVisible.restype = ctypes.c_bool
        u.EnumWindows.argtypes = [_CALLBACK(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p),
                                  ctypes.c_void_p]
        u.EnumWindows.restype = ctypes.c_bool
        u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        u.GetWindowThreadProcessId.restype = ctypes.c_ulong
    except Exception as exc:               # noqa: BLE001 —— 老系统上少个符号就降级
        _note("signatures", exc)
    _SIGNED = True


_last = ""
"""最近一次纠偏失败的原因。**不 print**：这条路径每 2 秒走一次，刷屏比不报更糟；
但也不能 `except: pass` 静默吞掉（quality_gate F004 会拦，而且真出问题就无从查）。
留在这里，进程内可直接读，排查时看它。"""


def _note(where, exc):
    global _last
    _last = "%s: %s" % (where, exc)


def last_error():
    """最近一次被吞掉的纠偏异常（空串表示一直正常）。"""
    return _last


def hwnd_for(window):
    """pywebview 窗口对象 → 顶层 HWND；拿不到返回 0（调用方当"跳过"处理）。"""
    if window is None:
        return 0
    try:
        from webview.platforms.winforms import BrowserView
        view = BrowserView.instances.get(getattr(window, "uid", "") or "")
        if view is not None:
            return int(view.Handle.ToInt64())
    except Exception as exc:               # noqa: BLE001 —— 换平台/换版本时退回 0
        _note("hwnd_for", exc)
    return 0


def clear_topmost(hwnd):
    """清掉某个窗口的置顶。返回 True 表示 Win32 确认动过它。

    `SetWindowPos` 的返回值必须看：句柄被截断 / 窗口已销毁时它是 0，
    以前这里无条件返回 True，于是"守护线程每 2 秒都在干活"和"什么也没干"看起来一样。
    """
    u = _user32()
    if not u or not hwnd:
        return False
    try:
        ok = u.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
    except Exception as exc:               # noqa: BLE001 —— 窗口已销毁时 Win32 调用会抛
        _note("clear_topmost", exc)
        return False
    if not ok:
        _note("clear_topmost", "SetWindowPos 返回 0（hwnd=%s）" % hwnd)
    return bool(ok)


def _pid():
    """本进程 pid；拿不到返回 0（那样 `EnumWindows` 一条也不会命中，等于不动作）。"""
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.kernel32.GetCurrentProcessId())
    except Exception:                      # noqa: BLE001
        return 0


def _visible_tops():
    """本进程可见顶层窗口 [(hwnd, exstyle)]，顺序即 `EnumWindows` 的 z-order（前 → 后）。"""
    u = _user32()
    pid = _pid()
    if not u or not pid:
        return []
    out = []

    @_CALLBACK(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):
        owner = ctypes.c_ulong()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(hwnd):
            out.append((hwnd, u.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF))
        return True

    try:
        u.EnumWindows(_cb, 0)
    except Exception as exc:               # noqa: BLE001
        _note("visible_tops", exc)
        return []
    return out


def topmost_windows():
    """本进程当前处于置顶状态的顶层窗口句柄列表（给守护线程与测试用）。"""
    return [h for h, ex in _visible_tops() if ex & WS_EX_TOPMOST]


def _restack_below(hwnd, peers):
    """把 hwnd 插到同进程另一个可见窗口之下。

    **只清掉 `WS_EX_TOPMOST` 不够**：清位的那一刻，窗口仍留在"置顶层被压回普通层"
    的最前位置——实测清完后控制台 z-rank 33、面板 34，控制台照样盖着面板。
    用户报的"永远压在面板上面"就是这么来的（置顶位没了，位置还在最前）。

    所以清完再压一层：插到同进程的另一个可见窗口后面（`hWndInsertAfter=peer` 表示
    "排在该窗口之下"）。只在**确实有第二个本进程窗口**时才动，否则单窗口场景会把
    控制台沉到浏览器底下。
    """
    u = _user32()
    if not u or not hwnd:
        return False
    peer = 0
    for h, _ex in peers:
        if h != hwnd:
            peer = h
            break
    if not peer:
        return False
    try:
        ok = u.SetWindowPos(hwnd, peer, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
    except Exception as exc:               # noqa: BLE001
        _note("restack", exc)
        return False
    return bool(ok)


def demote_all():
    """清掉本进程所有置顶位，并把被清的那个压到同进程其它窗口之下。

    返回真正处理过的窗口数（`SetWindowPos` 确认成功才算）。
    """
    peers = _visible_tops()
    n = 0
    for hwnd, ex in peers:
        if ex & WS_EX_TOPMOST and clear_topmost(hwnd):
            _restack_below(hwnd, peers)
            n += 1
    return n


def raise_window(hwnd):
    """把窗口提到 z-order 顶端（不激活、不改大小位置）。"""
    u = _user32()
    if not u or not hwnd:
        return False
    try:
        ok = u.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
    except Exception as exc:               # noqa: BLE001
        _note("raise_window", exc)
        return False
    return bool(ok)


def _burst(window, seconds, step):
    deadline = time.time() + seconds
    while time.time() < deadline:
        demote_all()
        raise_window(hwnd_for(window))
        time.sleep(step)


def show_forward(window, seconds=1.2, step=0.12):
    """显示面板/控制台之后调用：清置顶 + 提到最前，并在 1 秒多内反复兜住。

    为什么不只做一次：新建窗口的 HWND 是异步出现的（`create_window` 只登记，窗体在
    GUI 线程里建），第一次调用常常拿不到句柄；而"显示"这个动作本身会让某些激活路径
    把窗口重新顶上去。1 秒多之后用户已经在操作了，再动手就是抢焦点。
    """
    if window is None or _user32() is None:
        return False
    threading.Thread(target=_burst, args=(window, seconds, step), daemon=True).start()
    return True


def _guard_loop(interval):
    tick = 0
    while not _stop.wait(interval):
        tick += 1
        try:
            n = demote_all()
        except Exception as exc:           # noqa: BLE001 —— 守护线程不许把进程带走
            _note("guard", exc)
            n = -1
        if os.environ.get("WINZ_DEBUG"):
            _debug("tick=%d demoted=%d err=%r" % (tick, n, _last))


def _debug(line):
    """诊断用：`WINZ_DEBUG=1` 时把守护线程的每轮结果追加到 _state/winz_guard.log。

    正常运行时一次也不写——这条路径每 2 秒走一次，常态落盘会把磁盘写满。
    """
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "_state",
                            "winz_guard.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%.3f %s\n" % (time.time(), line))
    except Exception as exc:               # noqa: BLE001 —— 日志写不了不该影响纠偏
        _note("debug", exc)


def start_guard(interval=GUARD_SECONDS):
    """起置顶守护线程（幂等）。返回 True 表示这条平台上真的起了。"""
    if _user32() is None:
        return False
    if _guard_thread() is not None:
        return True
    _stop.clear()
    t = threading.Thread(target=_guard_loop, args=(interval,), daemon=True,
                         name="winz-guard")
    t.start()
    return True


def _guard_thread():
    for t in threading.enumerate():
        if t.name == "winz-guard" and t.is_alive():
            return t
    return None


def stop_guard():
    """退出前收尾：让守护线程在下一轮醒来时退出（不 join，进程都要没了）。"""
    _stop.set()
