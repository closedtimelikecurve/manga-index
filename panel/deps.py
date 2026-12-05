# -*- coding: utf-8 -*-
"""可选依赖探测（Pillow / rarfile）—— 3.7 结构重构：从 app.py 抽出。

app.py 以 `from panel.deps import ...` 再导出，保持 `app.PIL_OK` / `app.RAR_AVAILABLE`
等既有命名面不变（面板状态接口 `/api/config`、启动横幅与测试都读它）。
"""
import os

PIL_OK = False
PILImage = None
try:
    from PIL import Image as PILImage      # type: ignore  # noqa: F401
    PIL_OK = True
except Exception:
    PILImage = None

RAR_AVAILABLE = False
rarfile = None
try:
    import rarfile                        # type: ignore  # noqa: F401
    RAR_AVAILABLE = True
except Exception:
    rarfile = None


# ---------------------------------------------------------------
# 随包 UnRAR（Windows 安装包内 `runtime\UnRAR.exe`）
#
# rarfile 自己不解析 .rar，它只是 subprocess 调 unrar/unar/7z/bsdtar，
# 全找不到就抛 RarCannotExec("Cannot find working tool")。用户机上
# 大概没装 WinRAR、也不会为看封面去装 —— 所以安装包把 UnRAR.exe 塞进
# `runtime\`，这里在导入时把 rarfile.UNRAR_TOOL 指过去。
#
# 只改 `rarfile.UNRAR_TOOL` 这个模块级变量：rarfile 内部 get_cmdline()
# 走 globals()[cmdline[0]] 取值，赋值即生效，不必去动 UNRAR_CONFIG。
# 找不到随包 exe 就保持默认 "unrar"（走 PATH），源码直跑时行为不变。
# ---------------------------------------------------------------
def _point_rarfile_to_bundled_unrar():
    """把 rarfile.UNRAR_TOOL 指向随包的 `runtime\\UnRAR.exe`（存在才改）。"""
    if rarfile is None:
        return None
    try:
        app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        exe = os.path.join(app_dir, "runtime", "UnRAR.exe")
        if os.path.exists(exe):
            rarfile.UNRAR_TOOL = exe
            return exe
    except Exception:
        return None
    return None


BUNDLED_UNRAR = _point_rarfile_to_bundled_unrar()
