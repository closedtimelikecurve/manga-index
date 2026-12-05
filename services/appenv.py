# -*- coding: utf-8 -*-
"""services/appenv.py —— 运行时环境：日志、配置载荷（Stage7 从 app.py 抽出）。

`setup_logging`（panel.log 轮转）、`config_payload`（前端首屏要的全部环境信息）。

3.9.50 删掉了 `_browser_open_suppressed()`：浏览器前端下线后，服务进程不再去
`webbrowser.open()`，三个抑制入口（`--no-browser` / `INDEX_NO_BROWSER` /
`config.no_browser`）自然失去意义。两个命令行参数仍被 `services/server.py` 接受，
但只是空操作——旧脚本与 `scripts/test_panel.py` 还在传。
"""
import logging
import os
from logging.handlers import RotatingFileHandler

from common import APP_DIR, ensure_dir


def client_scope():
    """当前请求来自哪一端：**APP 声明，浏览器默认**。

    APP 在请求头带 `X-Client: app`（见 Api.kt 的 `request_base`）；
    浏览器不会发这个头，一律算 web。拿不到请求上下文时（启动日志里顺带调用）也不炸，
    按 web 处理——那是最保守的一侧，不会给 APP 误开遮挡。
    """
    try:
        from flask import request
        return "app" if (request.headers.get("X-Client") or "").strip().lower() == "app" else "web"
    except Exception:                                   # noqa: BLE001 —— 无请求上下文
        return "web"


def setup_logging():
    import app
    root = logging.getLogger()
    if getattr(root, "_index_configured", False):
        return
    ensure_dir(os.path.dirname(app.LOG_FILE) or APP_DIR)   # _logs/ 首次运行需先建
    handler = RotatingFileHandler(app.LOG_FILE, maxBytes=2 * 1024 * 1024,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    root._index_configured = True

def config_payload():
    import app
    return {
        "ok": True,
        "root": app.CFG.get("root", ""),
        "rootExists": bool(app.CFG.get("root")) and os.path.isdir(app.CFG.get("root", "")),
        "name": app.CFG.get("name", app.LIBRARY_NAME),
        "port": app.CFG_PORT_BIND or app.CFG.get("port", app.PORT),
        "rarAvailable": app.RAR_AVAILABLE,
        "pilAvailable": app.PIL_OK,
        "originals": app.state.originals,
        "importOnly": app.IMPORT_ONLY,
        "version": app.PANEL_VERSION,          # 兼容旧字段（= 面板版本）
        "panelVersion": app.PANEL_VERSION,     # 面板版本（APP 侧展示用）
        "apiLevel": app.SERVER_API_LEVEL,      # 面板当前支持的接口级别
        "minAppApi": app.MIN_APP_API,          # 面板要求 APP 至少达到的接口级别
        "authRequired": bool(app.CFG.get("token")),
        # 代码已更新但本进程还是旧代码？→ 网页据此提示并一键重启（Python 只在启动时加载代码）
        "needsRestart": app._panel_needs_restart(),
        "diskVersion": app._disk_panel_version(),
        # 本发行版可用的爬取任务（公开版无 wnacg/N站/E站适配 → 只剩 jmdl/ext，
        # 双端据此隐藏对应胶囊与站点入口；完整发行版恒为全部 7 个）
        "builtinKinds": app.available_kinds(),
        "clientScope": client_scope(),
    }
