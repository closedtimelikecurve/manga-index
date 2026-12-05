# -*- coding: utf-8 -*-
"""services/work_identity.py —— 作品身份计算（从 scan.py 拆出）。

scan.py 因 Stage B 给 23 个函数各加了一行 `import app`，从 395 行涨到 418 行（超 400 预算）。
拆出的是「文件名 → 身份字段」这一段：它比「目录遍历 / 压缩包枚举」更底层，只依赖
app 侧的原语（`_term_blacklisted` / `_rescue_personal` / `_merge_orphan_terms` /
`_resolve_bare` / `_canon_*`），**不反向依赖 scan 的任何函数**——所以是单向依赖，
拆走不会成环（判断能不能拆的唯一标准）。

`make_work` 仍留在 scan.py，由它调用这里；名字从 scan 再导出，`app._normalize_identity`
等调用面不变。
"""
import djc_parse as _dp   # noqa: F401  （_identity_personals 经 app._dp 取，这里仅保持同源可读）


def _normalize_identity(name, parsed, path):
    """从解析结果算出作品的身份字段 (circle, personals, bare, circles, loose_group)。

    抽出来是因为它必须**每次都执行**——不仅新作品，增量缓存命中的旧作品也要用最新逻辑重算，
    否则 词条归一/待定印证结果会被 library_index.json 缓存住、长期不收敛
    （TOZAN-BU 被识别成画师、富士やま 沦为未定社团，根因就在这）。

    结构：作者/社团清洗与裸词条印证各自成函数，本函数只表顺序（cc 29→8）。
    """
    import app
    personals = _identity_personals(parsed)
    circle = "" if app._term_blacklisted(parsed["circle"]) else parsed["circle"]
    bare = "" if app._term_blacklisted(parsed.get("bare", "")) else parsed.get("bare", "")
    circles = _identity_circles(parsed)
    if not circle and not personals and not bare:
        rescued = app._rescue_personal(name)
        if rescued:
            personals = [rescued]           # 词条救援：后续括号里的已知个人名顶上
    # 孤词条归并——作者是孤词条就回头认标题里其它已知词条；作者已是已知画师
    # 但裸词条是孤词条，就按该作者的主社团归区（两级都要求能推出社团，否则不动）。
    circle, personals, bare = app._merge_orphan_terms(name, circle, personals, bare)
    circle, personals, bare, loose_group = _resolve_bare_identity(circle, personals, bare, path)
    if circle:
        # 圈子名折叠分隔符变体（TOZAN_BU / TOZAN：BU / TOZANBU / TOZAN-BU …），
        # 归一到同一规范名——否则同一社团会被碎成多个"社团"、画师目录被反判成"未定社团"。
        # 先过**别名链**再回填。`circle_aliases` 收的正是"同一社团的错字与变体"
        # （`矢印キ→`、全角星号版 Sugar＊Berry＊Syrup、被当社团的平台名 Fanbox），
        # 不接这一步，它们每次重扫都会从文件名重新长出来，物理目录永远归不到位。
        circle = app._canon_circle_resolved(app._canon_circle_name(circle))
    return circle, personals, bare, circles, loose_group


def _identity_personals(parsed):
    """作者列表：逐位笔名归一，丢掉空串、垃圾占位词条与黑名单词条（`A & B` 已在解析层拆开）。

    走 `_canon_author_resolved` 而不只是 `_canon_author` —— 后者只折下划线与
    别名，字形变体（JM 台湾繁体「南濱」vs 日文「南浜」）仍是两个画师；前者会回填库里
    已有的写法，同一人的作品才不会被一个字劈成两档。

    `_JUNK_AUTHORS` 挡掉"其他作者"的占位写法。`[社团 (A,B,C, 他)]` 里的
    「他」是"他者"的意思而不是人名，从前会被收成画师并进入归档子目录名
    （实测 `とらいあんぐる!\あゆま紗由,キチロク,三上ミカ,他`）。
    """
    import app
    raw = parsed.get("personals") or ([parsed["personal"]] if parsed["personal"] else [])
    canon = [app._canon_author_resolved(a) for a in raw]
    return [a for a in canon
            if a and a not in app._dp.JUNK_AUTHORS and not app._term_blacklisted(a)]


def _identity_circles(parsed):
    """合作社团列表：去空、去重、去黑名单，保序（顺序影响后续归档的"第一社团"）。"""
    import app
    out = []
    for c in (parsed.get("circles") or []):
        c = str(c).strip()
        if c and c not in out and not app._term_blacklisted(c):
            out.append(c)
    return out


def _resolve_bare_identity(circle, personals, bare, path):
    """待定词条印证：命中的社团/画师决定作品归到哪，并记下需要锚定的归档名。

    只有**根目录散包**才需要锚定原归档名：目录内作品的归档名本来就是目录名
    （印证只改身份、不动归档）；散包的归档名来自词条本身，印证改了 circle 就会改 key。
    """
    import app
    if not bare or circle:
        return circle, personals, bare, ""
    r = app._resolve_bare(bare)
    loose_group = bare if app._is_root_loose(path) else ""
    if r and r["as"] == "circle":
        return r["name"], [], "", loose_group
    if r and r["as"] == "personal" and r["circle"]:
        return r["circle"], personals, "", loose_group
    return circle, personals, bare, ""

