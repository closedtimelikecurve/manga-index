# -*- coding: utf-8 -*-
"""`python app.py` 时模块自登记契约（Stage A「解环」立）。

背景：`python app.py` 启动时本模块 `__name__` 是 `"__main__"`。在 Stage A 之前，
`services/*`、`routes/*` 里任何一句 `import app` 都会**把 app.py 再执行一遍** ——
第二个 Flask 实例、第二份进程内 state、第二次线程启动。全仓于是被迫用
`panel/host.py::h()` 去 `sys.modules` 里按名抓取，881 处 `h().xxx` 对静态分析完全不可见。

现在 app.py 最顶部有两行：

    if __name__ == "__main__":
        sys.modules.setdefault("app", sys.modules["__main__"])

契约：**以 `__main__` 执行 app.py 之后，`sys.modules["app"]` 必须就是那个模块对象**，
且此后 `import app` 返回同一个对象（不二次执行、`state` 共享）。

为什么用子进程而不是在本进程 exec：exec app.py 会在 pytest 进程里再建一个 Flask 实例和
一份 state，污染整个会话（sys.modules 里已有真 app）。子进程隔离是唯一安全做法。
"""
import os
import subprocess
import sys

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 子进程脚本：拦截 main() 避免真起服务，再以 __main__ 语义执行 app.py。
_PROBE = r"""
import sys, types
sys.path.insert(0, {prog!r})

import services.server as _srv

_holder = {{}}

def _probe():
    m = _holder["m"]
    print("MAIN_CALLED")
    print("alias_ok:", sys.modules.get("app") is m)
    import app as again
    print("import_app_same:", again is m)
    print("state_is_shared:", again.state is m.state)
    print("has_flask:", hasattr(m, "app") and type(m.app).__name__ == "Flask")

_srv.main = _probe

m = types.ModuleType("__main__")
m.__file__ = {appfile!r}
_holder["m"] = m
sys.modules["__main__"] = m

exec(compile(open({appfile!r}, encoding="utf-8").read(), {appfile!r}, "exec"), m.__dict__)
"""


def test_main_module_registers_itself_as_app():
    code = _PROBE.format(prog=PROG_DIR, appfile=os.path.join(PROG_DIR, "app.py"))
    r = subprocess.run([sys.executable, "-c", code], cwd=PROG_DIR,
                       capture_output=True, text=True, timeout=120)
    out = r.stdout
    assert "MAIN_CALLED" in out, f"未执行到 main()：stdout={out!r} stderr={r.stderr[-2000:]!r}"
    assert "alias_ok: True" in out, f"app 未登记进 sys.modules：{out!r}"
    assert "import_app_same: True" in out, f"import app 拿到了不同对象（疑似二次执行）：{out!r}"
    assert "state_is_shared: True" in out, f"state 不是同一份（双实例）：{out!r}"
    assert "has_flask: True" in out, f"Flask 实例缺失：{out!r}"


def test_h_resolves_to_the_app_module():
    """`h()` 拿到的必须是真 app 模块（有 app / state），且每次调用重新解析。"""
    import app
    from panel.host import h

    assert h() is app
    # 按名解析的语义不能退化成按值捕获，否则 monkeypatch 会静默失效
    old = app.PANEL_VERSION
    app.PANEL_VERSION = "9.9.9-probe"
    try:
        assert h().PANEL_VERSION == "9.9.9-probe"
    finally:
        app.PANEL_VERSION = old
