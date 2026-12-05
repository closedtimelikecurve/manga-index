# -*- coding: utf-8 -*-
"""panel/http.py —— HTTP 门禁的共享登记表（路由拆分前抽出）。

为什么单独成模块：`@mutating` 装饰器现在要同时被 `app.py` 与 `routes/*.py` 使用。
若留在 app.py，routes 只能 `h().mutating` 或 `from app import mutating`（后者是
`__main__` 陷阱的入口），所以把"登记表 + 装饰器"抽到这个模块，两边 import 同一对象。
依赖只有 flask 本身（3.9.17 起要读请求体，见 `json_body`）：绝不 import app / routes，
那才是真正要避开的东西。

**登记表只在原对象上 add，绝不允许整体重新赋值**（`app._MUTATING_ENDPOINTS` 是
同一对象的别名，重新赋值会让门禁读不到新登记项）。
"""
import json

from flask import request

# 变更型端点：整个请求期持有 SCAN_LOCK（见 app._mutate_gate_begin）
MUTATING_ENDPOINTS = set()


def json_body():
    """请求体归一成 dict：JSON 声明优先，最后一招——声明的类型不对时也试着按 JSON 解。

    Werkzeug 的 `get_json(silent=True)` 只认 `application/json` 声明；手机端某个 fetch 封装、
    中转设备或代理把 Content-Type 掉成 `text/plain`，它就返回 None，端点于是像"调用方没传参"
    一样 400，排查会被这层假象带偏（3.9.17 外部库导入报「缺少 group」，这是可能原因之一）。
    """
    body = request.get_json(silent=True)
    if isinstance(body, dict):
        return body
    raw = (request.get_data(cache=True) or b"").lstrip()
    if raw[:1] != b"{":
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def mutating(fn):
    """标记「变更型端点」：整个请求期持有 SCAN_LOCK。

    只对**会搬/改/删文件**的端点使用（调用链上有 `_lib_touch` 的端点）。
    纯 DB 写端点不要加：它们不碰文件，加了反而与内部 `get_library(force=True)` 的加锁自锁
    （普通 Lock 不可重入，#33 踩过）。
    """
    MUTATING_ENDPOINTS.add(fn.__name__)
    return fn


__all__ = ["MUTATING_ENDPOINTS", "json_body", "mutating"]
