# -*- coding: utf-8 -*-
"""services/inbox_import.py —— 收件箱的「入库流水线」（从 services/inbox.py 拆出）。

职责（）：把用户提交的一批文件**落进收件箱**——按魔数补类型、清 Windows
非法字符、重名让位，逐条返回结果。命名解析 / 内容去重 / 洗版判定全部留到「确认入库」
那一步（`services/inbox.py`），本模块不再直接入库。

删掉 改造后遗留的 8 个死函数（`_import_archive` / `_import_single` /
`_import_group` / `_import_resolve_folder` / `_import_sort` / `_import_status` /
`_safe_subpaths` / `_find_batch_dup`，共 154 行）——它们在生产代码里 0 调用点，
变异测试的 26 个存活点里有 19 个落在这片死代码上。`_sanitize_note` 不在此列：
它在 `services/inbox.py` 的确认入库路径上。

跨模块调用一律**函数内 `import app`**（Stage B）。`_inbox_dir` 等被 conftest 与
20+ 处测试打桩，所以必须每次调用重新从 `app` 取（写 `app._inbox_dir()`）；写成
`from app import _inbox_dir` 是按值捕获，打桩会静默失效。
"""
import os


def _circle_authors(g, limit=30):
    """社团内作者聚合：[{name, count}] 按作品数降序（合作作品每位作者各计 1）。"""
    import app
    tally = {}
    for w in g["works"]:
        for a in set(app._work_authors(w)):
            tally[a] = tally.get(a, 0) + 1
    return [{"name": n, "count": c} for n, c in
            sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def _other_info_of(a):
    """「其他信息」栏的初始值 = 整标题里**除**展会/社团/画师/名称/原作/汉化组之外的
    **全部**有效内容，裸词条、空格分隔（保存时按原形态回写成 [词条] 或 (词条)）。

    前这一栏只有 bare（待定词条），语言标记 [中国翻訳]、其余 [] 段、其余 () 段
    都既看不见也改不了——等于整标题的一部分内容在逐字段模式里凭空消失。
    顺序：语言标记 → 其他方括号 → 待定词条 → 其他圆括号（贴合原文件名里的层次）。"""
    out = []
    for key in ("cn_lang", "other_brackets"):
        out.extend(x for x in (a.get(key) or []) if x)
    if a.get("bare"):
        out.append(a["bare"])
    out.extend(x for x in (a.get("other_parens") or []) if x)
    return " ".join(dict.fromkeys(out))


def _sanitize_note(note):
    """导入落盘名兜底清洗：Windows 非法字符 → 空格（保留扩展名）。

    `services/inbox.py` 的「确认入库」走这条路（`app._sanitize_note(note)`），
    不是本模块私有工具——清理死代码时一度误删，靠全量 grep 才发现。
    """
    import app
    if note.get("new_name"):
        b, e = os.path.splitext(note["new_name"])
        sb = app._dp.sanitize_windows_name(b)
        if sb:
            note["new_name"] = sb + e
    if note.get("new_base"):
        sb = app._dp.sanitize_windows_name(note["new_base"])
        if sb:
            note["new_base"] = sb
    return note


def _import_resolve_and_name(base, ext, embed):
    """导入文件名规范化 + 待定词条解析（规则2/3/4）。
    返回 (circle, note)；note.new_name / new_base 为最终落盘名。
    待定词条无法匹配到已知社团/个人时 → 直接以其本身新建档（不再进未分类）。"""
    import app
    parsed = app.parse_filename(base, app.state.originals, app.state.norm_to_canon)
    if parsed["circle"]:                       # [C (P)]：社团明确
        app._known_learn(parsed["circle"], parsed["personal"])   # 即时学习，同批后续文件可用
        return parsed["circle"], {"new_name": app.normalize_filename(base, ext) or base + ext, "new_base": app.normalize_filename(base, "") or base}
    if parsed["bare"]:                         # 裸 [a]：待定词条 → 与词条库比对
        # （2026-09-25 作废"自动补社团名"）待定词条一律按词条本身新建个人目录
        term = app._clean_term(parsed["bare"])
        if embed:
            return term, {"new_name": app.normalize_filename(base, ext) or base + ext,
                          "action": "new-archive", "term": term}
        return term, {"new_base": app.normalize_filename(base, "") or base,
                      "action": "new-archive", "term": term}
    return "", {"new_name": app.normalize_filename(base, ext) or base + ext,
                "new_base": app.normalize_filename(base, "") or base}


def _import_process(entries):
    """手动导入 / 上传 → **一律先落收件箱**，不直接入库。

    用户 2026-10-31 的要求：「在各个分区内设置的下载器入口，会将下载好的作品直接放入该
    分区内，也就是直接入库了……一旦下错了作品那就太麻烦了，还是改为一律进入收件箱吧，
    还有手动导入的作品也是一样。」

    从前本函数解析文件名后直接 `_archive_dest_dir(circle)` 落进社团目录，等于"上传即入库"：
    下错/导错的作品要逐个分区去翻。现在只做**落盘 + 登记收件箱**，命名解析、内容去重、
    洗版判定全部留到用户点「确认入库」那一步（那条路仍走 `services/inbox.py`）。

    status 仍以「已导入」开头：前端 `import.js` 的渲染与"导入并删源"都按这个字面量判断，
    改文案会静默让删源功能失效（源文件反而越攒越多）。
    """
    import app
    inbox = app._inbox_dir()
    os.makedirs(inbox, exist_ok=True)
    results, saved = [], 0
    for f, rel, _tmp in entries:
        raw = str(rel or f.filename or "").replace("\\", "/")
        name = os.path.basename(raw) or "unnamed"
        name, _ext = _import_sniff_ext(f, name)   # 无扩展名按魔数补，否则收件箱里认不出类型
        name = app._dp.sanitize_windows_name(name) or name
        dst = app.unique_path(os.path.join(inbox, name))
        try:
            f.save(dst)
        except Exception as e:
            results.append({"file": str(f.filename or ""), "status": "失败",
                            "message": str(e)[:120], "rel": str(rel or "")})
            continue
        saved += 1
        results.append({"file": str(f.filename or ""), "status": "已导入（收件箱）",
                        "message": "待确认入库", "rel": str(rel or "")})
    if saved:
        try:
            app._inbox_sync()
        except Exception:
            app.log.exception("导入：收件箱登记失败（文件已落盘，重开面板会补登记）")
        try:
            app.meta.snapshot("导入前")
        except Exception:
            app.log.exception("导入：快照失败，本次操作没有回滚点")
    return app.jsonify({"ok": True, "imported": saved, "results": results})


def _import_sniff_ext(f, orig):
    """返回 (文件名, 小写扩展名)。无扩展名/未知扩展名时按魔数补类型——
    爬虫下载常不带扩展名，不嗅探就会被当"不支持的类型"跳过。"""
    import app
    ext = os.path.splitext(orig)[1].lower()
    if ext in app.ARCHIVE_EXTS or ext in app.PAGE_EXTS:
        return orig, ext
    head = b""
    try:
        f.stream.seek(0)
        head = f.stream.read(16)
        f.stream.seek(0)
    except Exception:
        head = b""
    sniffed = app._sniff_ext(head)
    if sniffed:
        return orig + sniffed, sniffed
    return orig, ext
