# -*- coding: utf-8 -*-
"""routes/extlib_fetch.py —— 外部库「重新获取」在搜索下载器里的两个接线端点（3.9.1）。

为什么单列一个路由文件：`routes/extlib.py` 已到 383 行（有效代码上限 400），再塞两个
端点就顶破预算；而这两个端点的职责与"浏览外部库"无关——它们是**搜索下载器的上游**：
  1. `GET  /api/extlib/refetch/term`  取这个词条的日文裸标题 + 原包元信息（横幅要显示）；
  2. `POST /api/extlib/refetch/pick`  用户选定的源 → 下载 → 校验 → 替换原包。

`_resolve` 复用 extlib.py 的路径守卫（只认 extlib_root 内的单层名字），不另写一份——
两份守卫必然漂移，而这里一旦松了就等于把磁盘交出去。
"""
from flask import jsonify, request


def _resolve_refetch(group, work):
    """解析替换目标；返回 `(path, group, work, requested, scope)`。

    `scope`：`"extlib"`（外部库目录）/ `"main"`（主库，作品在 works 里）。

    查找顺序是**外部库 → 改名映射 → 主库**：同一个社团名两边都可能存在（外部库的作品
    常已导入主库一份），先给外部库能保证原有入口行为一字不变；主库只在外部库查不到时
    兜底（3.9.31 用户要求"给主库也接入换源"）。

    改名后的**旧链接**也要能落到当前文件上（3.9.15）：3.9.13 起换源会把作品名一起换掉，
    但任务快照 `work`、APP 回跳参数存的是发起时的旧名。用户从那种链接进来调 term / pick
    时 `_resolve(旧名)` 必然 404 → 横幅卡在「读取中…」、监控面板起不来。
    """
    from routes.extlib import _resolve, _safe_seg
    requested = _safe_seg(work)
    hit = _resolve(group, work)
    if hit[0]:
        return hit + (requested, "extlib")
    alias = _renamed_alias(group, work)
    if alias and alias != work:
        # 第 4 项是**前端发起时的名字**：pick 用它写任务快照，否则刷新页面时
        # probeRefetchResume 拿 r.work 对不上 jb.work，看板又接不上。
        return _resolve(group, alias) + (requested, "extlib")
    main = _resolve_main(group, work)
    if main[0]:
        return main + (requested, "main")
    return hit + (requested, "extlib")


def _renamed_alias(group, work):
    """改名后的旧名 → 现名：任务快照优先，其次落盘映射（面板重启后 `_JOB` 是空的）。"""
    from services import extlib_refetch as ref
    snap = ref.status()
    if (snap.get("group") == group and snap.get("work") == work
            and snap.get("renamed") and snap.get("workNow")
            and snap.get("workNow") != work):
        return snap["workNow"]
    from services import refsettle
    return refsettle.renamed_work(group, work)


def _resolve_main(group, work):
    """主库作品：`find_work` 命中且文件真在盘上 → `(path, group, 现名去扩展名)`。

    名字用**磁盘上的实际文件名**（不是请求参数）：主库作品可能刚被换源改过名，
    请求里带的还是旧的。
    """
    import os
    import app
    w = app.find_work(str(group), str(work))
    path = str((w or {}).get("path") or "")
    if not path or not os.path.isfile(path):
        return "", "", ""
    return path, str(group), os.path.splitext(os.path.basename(path))[0]


def api_extlib_refetch_term():
    """搜索下载器的预填词条与替换目标元信息。"""
    path, g, w, _requested, scope = _resolve_refetch(
        request.args.get("group", ""), request.args.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    from services import extlib_refetch as ref
    meta = ref.info(path)
    return jsonify({"ok": True, "group": g, "work": w, "term": ref.search_term(w),
                    "scope": scope,
                    "pages": meta["pages"], "size": meta["size"], "wh": meta["wh"]})


def api_extlib_refetch_pick():
    """用选定的源替换原包（后台任务，前端轮询 /api/extlib/refetch/status）。

    `force=true` 用于"校验说分辨率不如原包、用户确认仍要换"——硬伤（损坏/缺页）
    在服务层无论如何都不放行。
    """
    from services import extlib_refetch as ref
    body = request.get_json(silent=True) or {}
    path, g, w, requested, scope = _resolve_refetch(
        body.get("group", ""), body.get("work", ""))
    if not path or not w:
        return jsonify({"ok": False, "message": "作品不存在"}), 404
    r = ref.start_pick(path, g, requested or w, body, bool(body.get("force")), scope=scope)
    return jsonify(r), (200 if r.get("ok") else 409)


ROUTES = [
    # 只写外部库目录（替换文件 + 写 _rescue），不碰主库索引，故不登记为 mutating
    ("get", "/api/extlib/refetch/term", api_extlib_refetch_term, False),
    ("post", "/api/extlib/refetch/pick", api_extlib_refetch_pick, False),
]


def register(app):
    for method, rule, fn, is_mut in ROUTES:
        if is_mut:
            from panel.http import mutating
            fn = mutating(fn)
        getattr(app, method)(rule)(fn)
