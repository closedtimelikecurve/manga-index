# -*- coding: utf-8 -*-
"""services/coop.py —— 合作社团（从 services/scan.py 拆出）。

`[A、B]` / `[A,B]` 这类多社合作作品的处理规则：
  1. `_archive_dir_name`：归档目录名——合作串**整串照抄**（`A,B`）；
  2. `_work_coop_circles`：一部作品该同时归入哪几个社团；
  3. `_build_coop_groups`：把交叉引用并进各社团、给没有档案的子社团建虚拟条目、
     最后摘掉"合成社团"壳——但**只要还有归不走的作品就留壳**，
     宁可留一个空壳，也绝不让作品消失。
"""
import os


def _archive_dir_name(name):
    """归档目录名：合作社团整串照抄（`A、B` → 规范成 `A,B`），其余原样返回。

    （用户 2026-10-31 拍板）：`[A,B (c,d)]` 要落进 `A,B\\` **合成目录**。
    旧口径是"摊进主社团 A\\"（原 `_coop_primary`，删除），本版作废
    ——合成目录正是本轮要引入的东西。展示层不变：作品仍交叉出现在 A 与 B 两个社团页里
    （见 `_build_coop_groups`），合成目录只是**存储位置**。

    分隔符统一成半角逗号；磁盘上已有 `A、B` 之类写法的由 `existing_archive_dir` 沿用。
    """
    import app
    parts = app._dp.split_circles(app._dp.normalize_symbols(name))
    if len(parts) >= 2:
        return ",".join(parts)
    return app._dp.normalize_symbols(name)


def _archive_subdir(circle, name):
    """社团目录下的**画师子目录**名：`[A (b,c)]` → `b,c`；其余一律返回 ""。

    用户 2026-10-31 定的落位规则：社团内多画师合作要单独一层，`[A (b,c)]` 归到
    `A\\b,c\\`，这样同一个社团里"谁和谁合作"在目录上就能看见，单画师作品不必钻进单层。

    判定刻意窄，三种情形都不建子目录：
      * 单画师 / 无画师（`[A (b)]`、`[A]`）——一层目录就是给"合作"用的；
      * 合作社团（`[A,B (c,d)]`）——画师属于整个合作体，落位已归主社团；
      * 名字里查不出 ≥2 个画师（画师被清洗成空、或只是标题里的括注）。

    子目录名 = 各画师**排序后**用半角逗号连接，逐个过 Windows 非法字符清洗
    （画师名可能出现 `?` `:` 之类）。**之所以排序而不照抄原文顺序**：同一对画师在文件名里
    两种先后写法都存在（实测 `[きのこのみ (kino,konomi)]` 与 `[きのこのみ (konomi, kino)]`），
    照抄会把同一个合作对劈成两个目录，同一个文件重新入库时还会换位置。署名顺序留给文件名，
    目录只负责"谁和谁"。空串是正常结果，调用方据此决定要不要多套一层。
    """
    import app
    if not circle or not name:
        return ""
    if len(app._dp.split_circles(app._dp.normalize_symbols(circle))) > 1:
        return ""
    parsed = app.parse_filename(name, app.state.originals, app.state.norm_to_canon)
    raw = parsed.get("personals") or ([parsed["personal"]] if parsed.get("personal") else [])
    names = []
    for a in raw:
        a = app._canon_author(a)
        if a and a not in app._dp.JUNK_AUTHORS and a not in names:
            names.append(a)
    if len(names) < 2:
        return ""
    out = ",".join(app._dp.sanitize_windows_name(a) or a for a in sorted(names))
    return "" if out.strip(" .") in ("", ".") else out


def _work_coop_circles(w, group_name):
    """该作品**另外**还属于哪些合作社团（[A、B] / [A,B] 拆出的子社团），不含其本社团。

    circles 是解析层给出的合作社团列表；少于 2 个说明不是合作作品，无需交叉引用。"""
    cs = [c for c in (w.get("circles") or []) if c]
    if len(cs) < 2:
        return []
    return [c for c in cs if c != group_name]


def _build_coop_groups(raw):
    """合作社团处理：raw = [(社团名, [作品], 目录路径|None)]。

    对应"识别为多社合作 → 各社团交叉引用 → 不再单列一个合成社团"：
      1. 文件名 [A、B] / [A,B] 的作品 → 同时出现在 A 与 B 两个社团下；
         目标社团已存在（真实目录）就并入，不存在就按该社团名建虚拟档案。
      2. 社团名本身是合作串（`A,B` 目录）→ 作品交叉归位后不再作为独立社**团**出现；
         只有"无从归位"的作品仍留在其中（宁可留一个壳，也绝不让作品凭空消失）。
         这个目录是**有意为之的存储位置**（归档就往这儿放），摘壳只影响浏览
         列表，不动磁盘目录。

    结构：交叉引用 `_coop_refs`、合并 `_merge_coop_refs`、摘壳 `_prune_composite_groups`。
    """
    refs = _coop_refs(raw)
    if not refs:
        return raw
    return _prune_composite_groups(_merge_coop_refs(raw, refs))


def _coop_refs(raw):
    """子社团 → 该社团名下所有作品（按 path 去重，保序）。"""
    import app
    refs = {}
    for _name, works, _dir in raw:
        for w in works:
            for c in app._work_coop_circles(w, _name):
                bucket = refs.setdefault(c, [])
                if all(x["path"] != w["path"] for x in bucket):
                    bucket.append(w)
    return refs


def _merge_coop_refs(raw, refs):
    """把交叉引用并进已有社团；尚无档案的子社团按虚拟社团补条目。"""
    out, seen = [], set()
    for name, works, dir_path in raw:
        ws = list(works)
        for w in refs.get(name, []):
            if all(x["path"] != w["path"] for x in ws):
                ws.append(w)
        out.append((name, ws, dir_path))
        seen.add(name)
    for c, ws in refs.items():
        if c not in seen:                 # 合作社团尚无自己的档案 → 建虚拟社团条目
            out.append((c, list(ws), None))
    return out


def _prune_composite_groups(items):
    """合作串命名的社团：作品全部交叉归位后摘掉这个"合成社团"；
    仍有归不走的作品时保留（宁可留壳，也不让作品消失）。

    注意这不等于"删掉 `A,B\\` 目录"——合成目录正是归档落点，摘壳只是让它
    不作为一个额外社团出现在列表里（作品已经在 A、B 两页各出现一次）。"""
    import app
    pruned = []
    for name, works, dir_path in items:
        subs = app._dp.split_circles(name)
        if len(subs) >= 2:
            remaining = [w for w in works if not (set(w.get("circles") or []) & set(subs))]
            if not remaining:
                continue                  # 全部作品已归位 → 不再作为独立社团
            works = remaining
        pruned.append((name, works, dir_path))
    return pruned
