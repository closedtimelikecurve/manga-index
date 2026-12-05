# -*- coding: utf-8 -*-
"""panel/host.py —— "当前真正在跑的应用模块"的兼容取值口（从 routes/host.py 下沉）。

历史：`python app.py` 时本模块是 `__main__`，任何 `import app` 都会把 app.py 再执行一遍
（双 Flask 实例 / 两份状态）。于是全仓统一 `h().xxx` 去 `sys.modules` 按名抓取——
好处是打桩照旧生效（每次调用重新解析，不是按值捕获），代价是依赖图对静态分析完全不可见。

（Stage A「解环」）在 app.py 最顶部把自身登记进 `sys.modules["app"]`，双实例根因消除；
（Stage B）把 `routes/` 343 处、`services/` 608 处、`panel/` 最后 1 处
`h().xxx` 全部改成**函数内 `import app`**。

所以本模块现在**没有业务调用点**，只剩两个用途：
  1. `tests/test_module_alias.py` 用它守"取到的就是真 app 模块、且每次调用重新解析"这条契约；
  2. 外部脚本 / 旧分支里可能还写着 `from panel.host import h`。

新代码一律函数内 `import app`（模块级 import 会成环，见 docs/architecture.md §6.1），
不要再用 `h()`——它已经退化成一层没有价值的间接。
"""
import sys


def h():
    """返回当前进程里真正在跑的应用模块（pytest → `app`；`python app.py` → 同一个模块）。"""
    mod = sys.modules.get("app")
    if mod is not None:
        return mod
    # 只在别名缺失时走到这里（理论上的异常路径）：显式导入，保证拿到的仍是应用模块本身。
    import app as _app
    return _app


__all__ = ["h"]
