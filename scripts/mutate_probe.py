# -*- coding: utf-8 -*-
"""基线探针（`scripts/mutate.py` 的内部件，不单独使用）。

空跑一次测试集，回答两个问题，写成 JSON：

1. **绿不绿**（pytest 退出码）。红的基线会让每个变异体都被记成「杀死」→ 假的 100%；
2. **被测模块有没有真被 import**。测试集压根不加载它时，所有变异体都会「存活」，
   报告却写成「改错了测试也不会红」，看着像测试差、其实是没跑。

为什么单独成文件而不是运行时 `write` 一段代码：字符串里的代码在写错时**只有在跑起来
才报错**，而且质量闸门按行算预算、看不见它的复杂度。独立文件能被 import、能被自测。

用法（由 mutate.py 调用）：python scripts/mutate_probe.py <被测模块路径> <结果JSON> <pytest 参数…>
"""
import json
import os
import sys

import pytest


def _loaded(target):
    """被测模块是否在本次进程里真被导入过（比对 `__file__`，不猜模块名）。"""
    for mod in list(sys.modules.values()):
        f = getattr(mod, "__file__", None)
        if isinstance(f, str) and os.path.normcase(os.path.realpath(f)) == target:
            return True
    return False


def main(argv):
    target = os.path.normcase(os.path.realpath(argv[0]))
    out_json = argv[1]
    here = os.path.dirname(os.path.abspath(__file__))
    # 以脚本方式启动时 sys.path[0] 是 scripts/ 而不是 cwd，与 `python -m pytest` 不等价：
    # 测试里的 `import pkg.mod` 会 ImportError → 基线被误判成"红的"。等价改回来。
    sys.path[:] = [p for p in sys.path if os.path.abspath(p) != here]
    sys.path.insert(0, os.getcwd())
    rc = int(pytest.main(argv[2:]))
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({"rc": rc, "loaded": _loaded(target),
                   "pytest": getattr(pytest, "__version__", "?")}, f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
