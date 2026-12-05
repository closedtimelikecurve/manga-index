# -*- mode: python ; coding: utf-8 -*-
"""desktop/AppShell.spec —— 打包桌面壳（`Index Desktop.exe`）。

**这是唯一的启动器**。3.9.50 起旧 tkinter 启动面板（`Index.spec` 产出的 `Index.exe`）
与浏览器前端一起下线，本 spec 的产物就是用户双击的那个 exe。真服务永远是 `app.py`，
壳只负责起停它、给三个实例（本地 8765 / 远程 8766 / 测试 8767）开窗口。

三个必须项（少一个都出不了窗）：

  * `hiddenimports=['clr', 'clr_loader']`：pywebview 在 Windows 上靠 pythonnet 走 WebView2。
    PyInstaller 的静态分析看不到 `clr` 是运行时 `importlib` 进来的，漏掉就是
    `ModuleNotFoundError: No module named 'clr'`（裸打过 9.4 MB 的那次就是这样死的）。
  * `collect_data_files('webview')`：`webview/lib` 里有两个原生 DLL
    （`Microsoft.Web.WebView2.Core.dll`、`WebView2Loader.dll`），不带进包里必然启动失败。
  * `console=False` + `--onefile`：双击不弹黑窗；`desktop/` 下的模块是本地导入，
    pathex 必须含 `desktop`，否则 `import shellenv` / `import rt` 在打包期解析不到。

第四项：`desktop/ui/` 那几个文件（控制台页 + 开发者面板 + 设置面板）必须显式进 datas——
PyInstaller 只跟踪 Python 导入，不认 `file://` 引用。漏掉的表现是控制台窗口一片空白
（漏 `devpanel.js` 则是右上角角色按钮点了没反应；漏 `settings.js` 是「设置」点了没反应）。
`pageopts.ui_dir()` 在冻结态按 `_MEIPASS/desktop/ui` 与 `_MEIPASS/ui` 两处找，所以这里按
`desktop/ui` 的目标路径打进去。

第五项不用手写：`pystray`（3.9.44 起的系统托盘）自带 PyInstaller 钩子
（`_pyinstaller_hooks_contrib` 的 `hook-pystray.py` 会 `collect_submodules`），
漏了会在托盘起来那一刻报 `ModuleNotFoundError: No module named 'pystray.backends'`。

第六项：`excludes` 里的 `tkinter` 现在只是"别再进包"的兜底——旧启动面板删掉后壳里
已经没有 tkinter 引用了，但 `pystray`/`PIL` 的间接依赖里仍可能出现，留着这条能省 8 MB。

构建：python -m PyInstaller desktop/AppShell.spec --noconfirm --distpath dist --workpath build\\shell
产物：dist/Index Desktop.exe（约 13 MB；托盘带来的 PIL.Image 会顺手拉进 numpy 与 AVIF 解码器，已在 excludes 里排掉）
"""
import os

from PyInstaller.utils.hooks import collect_data_files

HERE = os.path.dirname(os.path.abspath(SPEC))          # noqa: F821 —— SPEC 由 PyInstaller 注入
ROOT = os.path.dirname(HERE)

UI_FILES = ("control.html", "control.css", "control.js", "devpanel.js", "settings.js")

datas = collect_data_files("webview")
datas += [(os.path.join(HERE, "ui", name), os.path.join("desktop", "ui")) for name in UI_FILES]

a = Analysis(
    [os.path.join(HERE, "app_shell.py")],
    pathex=[HERE, ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=["clr", "clr_loader"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter",          # 桌面壳不画 tkinter 面板，排掉省 8 MB
              "numpy",            # PIL 只是"如果装了就用"（可选加速），带着它要多吃 20 MB openblas
              "scipy", "pandas", "matplotlib", "yaml", "setuptools",
              "PIL._avif", "PIL._webp"],   # 托盘只读 index.ico（BMP/PNG 编码），AVIF/WebP 白背 8 MB
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Index Desktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[os.path.join(ROOT, "index.ico")],
)
