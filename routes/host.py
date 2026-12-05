# -*- coding: utf-8 -*-
"""routes/host.py —— 兼容再导出（实现已下沉到 `panel/host.py`）。

仓内已无调用点（`routes/`、`services/`、`panel/` 全部改成函数内 `import app`）。
保留它只为不打断外部脚本 / 旧分支里的 `from routes.host import h`；新代码别用。
"""
from panel.host import h

__all__ = ["h"]
