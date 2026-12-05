# -*- coding: utf-8 -*-
"""services/identity.py —— 词条身份归一与别名体系（Stage7 从 app.py 抽出）。

负责「文件名里的词条 → 库里的社团/画师/分区」这段收敛：
  * 别名体系（作者 / 社团 / 分区）与已知词条学习（`_known_learn`）；
  * 社团名归一、主社团判定、裸词条反查与词条救援（`resolve_bare_term`）；
  * 已解散社团。

词条比较键 / 印证索引 / 黑名单与白名单已**下沉**到 `services/term_index.py`：
那边是纯底座（只依赖 app.state、DB、config），本模块单向依赖它，不成环。
名字照旧从这里再导出，`app._term_index` 等调用面不变。

取 app 侧的东西一律**函数内 `import app`**：services 是在 app.py 执行到一半时被导入的，
模块级 import 会成环（见 docs/architecture.md §6.1）。
"""
import json
import os
import re
import unicodedata

import djc_parse as _dp
import meta_store as meta

from flask import request

from services.term_index import (                                          # noqa: E402,F401
    _canon_circle, _term_key, _term_index, _terms_from_db, _pick_main_circles,
    _artist_circle_lists, _term_whitelist, _term_blacklist, _term_blacklisted,
)


def _registry_from_lib():
    """从当前扫描结果构建词条库：
    circles: 已知社团名；personal_circles: 作者 -> 其所属社团集合。
    合作作品逐位拆开登记（A & B 各自归入该社团）；笔名别名折叠到正名。"""
    import app
    circles, personal_circles = set(), {}
    for g in app.get_library()["groups"]:
        for w in g["works"]:
            if w.get("circle"):
                circles.add(w["circle"])
                for a in (w.get("personals") or
                          ([w["personal"]] if w.get("personal") else [])):
                    if a:
                        personal_circles.setdefault(_canon_author(a), set()).add(w["circle"])
    return circles, personal_circles

def _main_circle_of(author):
    """画师的主社团。取法按可信度递减，保证跨轮次稳定、不会每轮乱跳：
      1. **作品实证**：该画师名下作品实际落在哪个社团（作品数最多，同数按名称序）——最可信；
      2. artist_circles 里**确实在已知社团集合中存在的**候选；
      3. artist_circles 里第一个非自我映射的候选。
     全程剔除"画师→自己"的脏条目（归一后同名）。"""
    idx = _term_index()
    c = idx["main"].get(author)
    if c:
        return c
    ak = _term_key(author)
    out = ""
    for cand in (idx["ac"].get(author) or []):
        cand = str(cand or "").strip()
        if not cand or _term_key(cand) == ak:
            continue
        if _term_key(cand) in idx["circles"]:
            return cand
        if not out:
            out = cand
    return out

def _canon_circle_resolved(circle):
    """圈子规范名：折叠分隔符变体后取词条库里的**首见规范名**。

    与 `_term_key` 配套——`_term_key` 只用于查表比对，这里把"查到的规范名"回填成
    展示/落盘名，使 TOZAN_BU / TOZAN：BU / TOZANBU / TOZAN-BU / TOZAN-BU 这整串变体
    在任何地方都统一成一个社团，不再各算各的、把画师目录反判成"未定社团"。"""
    circle = _canon_circle(circle)
    if not circle:
        return ""
    idx = _term_index()
    c = idx["circles"].get(_term_key(circle))
    return c if c else circle

def _resolve_bare(bare):
    """待定词条印证：裸 [a] 词条到底是谁？
    返回 None（维持待定）/ {"as": "circle", "name": 社团规范名}
         / {"as": "personal", "circle": 主社团（可能为空）}。
    顺序很关键：**先判社团、再判画师**——一个名字若两种身份都沾边，宁可当社团，
    因为"社团名被当成画师"正是本次要修的错（TOZAN-BU 被列进画师名单）。"""
    idx = _term_index()
    k = _term_key(bare)
    if not k:
        return None
    c = idx["circles"].get(k)
    if c:
        return {"as": "circle", "name": c}
    if k in idx["authors"]:
        return {"as": "personal", "circle": _main_circle_of(idx["authors"][k]) or ""}
    return None

def _canon_author_resolved(a):
    """画师规范名：笔名归一后回填**库里已有的那个写法**，与 `_canon_circle_resolved` 对称。

    起因：JM 是台湾站，同一个画师会出现「南浜よりこ」（日文新字体）与「南濱よりこ」（繁体）
    两种写法，被当成两个人。`_term_key` 折叠字形后两者同键，这里把新写法落回库内写法。
    **只在名字真含字形变体时回填**：`_term_key` 顺带折叠了大小写，无条件回填会把 `hiten`
    改写成库里的 `Hiten`——那是展示名，不该被归一动作改写。
    """
    a = _canon_author(a)
    if not a or _dp.fold_variants(a) == a:     # 空 / 无字形变体：不做任何回填
        return a
    return _term_index()["authors"].get(_term_key(a)) or a


def _author_aliases():
    """笔名别名表：DB 权威 ∪ config 旧值（3.0 迁移后 config 对应键只读不再写回，
    合并视图保证双轨兼容——测试/旧配置直接喂 CFG 的条目依然生效）。
    作者多名归并（Hydrus siblings）——hiten 与 飛天御姐流 是同一人时，别名一律折叠到正名上。"""
    import app
    try:
        db = meta.author_aliases()
    except Exception:
        db = {}
    raw = app.CFG.get("author_aliases")
    legacy = {}
    if isinstance(raw, dict):
        legacy = {str(k).strip(): str(v).strip() for k, v in raw.items()
                  if str(k).strip() and str(v).strip()}
    out = dict(legacy)
    out.update(db)          # DB 权威：同别名冲突时以 DB 为准
    return out

def _circle_aliases():
    """社团别名表（DB 权威 ∪ config 旧值，与笔名别名同一套双轨合并视图）。"""
    import app
    try:
        db = meta.circle_aliases()
    except Exception:
        db = {}
    raw = app.CFG.get("circle_aliases")
    legacy = {}
    if isinstance(raw, dict):
        legacy = {str(k).strip(): str(v).strip() for k, v in raw.items()
                  if str(k).strip() and str(v).strip()}
    out = dict(legacy)
    out.update(db)
    return out

def _original_aliases():
    """原作别名表（DB 权威 ∪ config 旧值，同笔名/社团的双轨合并视图）。
    原作名写法多样（Fate／Grand Order / FGO…）：别名折叠到规范名，
    解析器据此把变体括号归入同一原作分区。"""
    import app
    try:
        db = meta.original_aliases()
    except Exception:
        db = {}
    raw = app.CFG.get("original_aliases")
    legacy = {}
    if isinstance(raw, dict):
        legacy = {str(k).strip(): str(v).strip() for k, v in raw.items()
                  if str(k).strip() and str(v).strip()}
    out = dict(legacy)
    out.update(db)
    return out

def _canon_circle_name(name):
    """社团名归一：别名沿链归并到正名，visited 防环。
    与 _canon_author 的区别——**只查社团别名表**，不混用笔名别名。"""
    aliases = _circle_aliases()
    cur = _canon_circle(str(name or "").strip())
    if not aliases:
        return cur
    seen = set()
    while True:
        if cur in seen:
            break
        seen.add(cur)
        nxt = aliases.get(cur)
        if not nxt:
            break
        cur = _canon_circle(nxt)
    return cur

def _canon_author(a):
    """作者名规范化：尾下划线折叠 + 笔名别名沿链归并（visited 防环）。
    别名表键按"原始形式"与"下划线折叠后"两种形态查找——
    用户登记『Hiten_』或『Hiten』都能命中同一条。"""
    aliases = _author_aliases()
    if not aliases:
        return _canon_circle(a)
    seen = set()
    cur = str(a or "").strip()
    while True:
        if cur in seen:
            break
        seen.add(cur)
        nxt = aliases.get(cur) or aliases.get(_canon_circle(cur))
        if not nxt:
            break
        cur = _canon_circle(nxt)
    return cur or _canon_circle(a)

def _ensure_known_registry():
    """首次调用补齐全库扫描底座：已知社团 + 画师→社团。

    结构：ac 合并抽到 `_merged_artist_circles`，折叠归一抽到 `_fold_known_sets`。
    """
    import app
    if app.state.known["ready"]:
        return
    circles, pc = _registry_from_lib()
    for artist, cs in _merged_artist_circles().items():
        for c in cs:
            if str(c).strip():
                pc.setdefault(_canon_author(str(artist)), set()).add(str(c))
    app.state.known["circles"], app.state.known["pc"] = _fold_known_sets(circles, pc)
    app.state.known["ready"] = True


def _merged_artist_circles():
    """画师→社团映射：DB（3.0 权威存储）∪ config 旧值（迁移遗留只读），双轨合并。"""
    import app
    ac = {}
    try:
        for a, cs in meta.artist_circles().items():
            ac.setdefault(str(a), set()).update(str(c) for c in cs)
    except Exception:
        app.log.exception("初始化已知画师登记表失败")
    for artist, cs in (app.CFG.get("artist_circles") or {}).items():
        if not isinstance(cs, list):
            continue
        ac.setdefault(str(artist), set()).update(str(c) for c in cs if str(c).strip())
    return ac


def _fold_known_sets(circles, pc):
    """全量折叠 `_` 变体 + 笔名别名：同一画师指向『X』与『X_』或不同笔名时不再构成歧义。"""
    known_circles = {_canon_circle(c) for c in circles}
    folded = {}
    for artist, cs in pc.items():
        for c in cs:
            folded.setdefault(_canon_author(str(artist)), set()).add(_canon_circle(c))
    return known_circles, folded

def _known_learn(circle, personal):
    """登记一条 [C (P)] 知识（进程内即时生效）并持久化到元数据库（3.0 起 DB 权威；
    不再全量回写 config.json——那是 2.x"文件系统当数据库"时代的代价）。"""
    import app
    circle = _canon_circle(circle)
    personal = _canon_author(personal)
    if not circle or not personal:
        return
    if _term_blacklisted(circle) or _term_blacklisted(personal):
        return                                 # 词条黑名单：不学习、不进词条库
    # 拒绝"画师 → 自己"的脏学习。裸词条 [広乃あずま] 曾因 bare 被塞进 personals、
    # 又被当成社团学到词条库，于是 artist_circles 里堆了一大片「広乃あずま → 広乃あずま」
    # 这类自我映射——它们既污染词条库，又会让待定词条印证把画师判成社团。
    if _term_key(circle) == _term_key(personal):
        return
    _ensure_known_registry()                   # 首次调用补齐全库扫描底座
    app.state.known["circles"].add(circle)
    owners = app.state.known["pc"].setdefault(personal, set())
    if circle in owners:
        return
    owners.add(circle)
    try:
        meta.learn_artist_circle(personal, circle)
    except Exception:
        app.log.exception("记录画师-社团映射失败（下次扫描需重新学习）")

def _dissolved_circles():
    """已解散社团清单：DB circles 表（dissolved=1，权威）∪ config 旧值（3.0 迁移遗留只读）。"""
    import app
    try:
        db = meta.dissolved_circles()
    except Exception:
        db = set()
    try:
        legacy = {str(x).strip() for x in (app.CFG.get("dissolved_circles") or []) if str(x).strip()}
    except Exception:
        legacy = set()
    return db | legacy

def _pixiv_title(name):
    """[Pixiv] 标题规则：文件名带 [Pixiv] 词条时，剥掉全部括号段后的标题文本
    视为社团名/个人名候选（Pixiv 作品标题即画师名）。返回 "" 表示无可提取。"""
    if not re.search(r"\[\s*pixiv\s*\]", str(name), re.IGNORECASE):
        return ""
    base = os.path.splitext(str(name))[0]              # 先去扩展名，防标题混入 ".zip"
    t = re.sub(r"\[[^\[\]]*\]", " ", base)             # 去 [] 段
    t = re.sub(r"\([^\(\)]*\)", " ", t)               # 去 () 段
    t = re.sub(r"【[^【】]*】", " ", t)                    # 去 【】段
    t = re.sub(r"\s+", " ", t).strip(" -_.～~")
    if not t or len(t) < 2 or re.fullmatch(r"[0-9\s]+", t):
        return ""                                       # 空/单字符/纯数字标题不作候选
    return t[:40]

def _rescue_candidates(name):
    """按出现顺序收集合规候选词条：[] 与 () 内容，排除 跳过词/黑名单/已解散/
    纯数字/含嵌套括号/超长；末尾追加 [Pixiv] 标题规则候选。

    结构：单条是否合规抽到 `_rescue_ok`（规则一屏读完）。
    """
    dis = _dissolved_circles()
    cands = []
    for m in re.finditer(r"(\(|^|\s|】)(\()([^()\[\]]{1,40})(\))", str(name)):
        cands.append(m.group(3).strip())
    cands.extend(x.strip() for x in re.findall(r"\[([^\[\]]*)\]", str(name)))
    title = _pixiv_title(name)
    if title:
        cands.append(title)
    out = []
    for c in cands:
        if c and c not in out and _rescue_ok(c, dis):
            out.append(c)
    return out


def _rescue_ok(c, dis):
    """一条候选词条是否可用于词条救援（展会/刊号/原作/黑名单/已解散一律排除）。"""
    import app
    if not c or len(c) > 40:
        return False
    if _skip_like_term(c) or _term_blacklisted(c) or c in dis:
        return False
    if _dp.is_platform_term(c):
        return False                            # 平台/版本标记（FANBOX、DLsite…）
    if re.fullmatch(r"[0-9\s]+", c):
        return False
    if re.match(r"(?i)^(C\d+|COMIC)", c) or ("年" in c and "月号" in c):
        return False                                # 展会/刊号词条不作候选
    if c in app.state.originals or _dp._norm(c) in app.state.norm_to_canon:
        return False                                # 原作词条不作候选
    return True

def _rescue_personal(name):
    """词条救援：主词条不可用（空/黑名单/已解散）时，从文件名后续括号与
    [Pixiv] 标题里抢救真实社团名/个人名。词条库已收录的个人名优先（不猜错词），
    其次按出现顺序取第一个合规候选（陌生词条也入候选）。
    例：[無修正] [無邪気無修宇宙分組] X 【無邪気漢化組】 [玉砂糖] → 玉砂糖；
        [Pixiv] 玉砂糖 (17019837) → 玉砂糖（标题规则）。"""
    import app
    if not app.state.known.get("ready"):
        return ""                       # 词条库底座未建（首扫中）：不救援，避免重入扫描
    cands = _rescue_candidates(name)
    for c in cands:                     # 已收录个人名最可信
        if _canon_author(c) in app.state.known.get("pc", {}):
            return c
    return cands[0] if cands else ""

def _author_has_circle(author):
    """该作者在词条库里是否有**社团归属**（`pc`：有社团的作品里出现过的画师）。

    判别力来自数据本身，而不是"这个名字存不存在"：
      * `雲呑めお` 有 7 部作品挂在 `una casita` 名下 → 在 pc 里 → 真画师；
      * `Wantan Meo` 只有它自己那部、且那部没有社团 → 不在 pc 里 → 孤词条。

    为什么不能用"词条库里有没有这个名字"（`_resolve_bare` 那套）：首次入库时把误判的
    名字写进了 `work_authors`，词条库又从那儿建 —— "名字存在"反过来证明"它是画师"，
    闭环，永远改不回来。也不要改用 `artist_circles` 表：那张表只覆盖少数显式映射，
    拿它当判据会让**所有独立画师**都被当成孤词条（实测 4 → 519 部，全挤进救援分支）。

    `pc` 由 `_prime_known_registry()` 在每轮扫描前按当前库建好。
    """
    import app
    pb = app._canon_author(author)
    return bool(pb) and pb in app.state.known.get("pc", {})


def _merge_orphan_terms(name, circle, personals, bare):
    """孤词条归并：复合词条之外"回头认库里已有词条"的两级。

    用户定的归并顺序，第一段在解析层（`[社团 (画师)]` 直接给出 circle），本函数管后两段：

    ① **作者本身是孤词条** → 拿标题里其余括号/方括号词条逐个比对词条库：
       命中库内画师就认他、并按其主社团归区；命中库内社团就直接归该社团。
    ② **作者已是已知画师，但裸词条是孤词条** → 按该画师的主社团归区。

    ② 补的是 ① 管不到的那一半：① 只在"作者也是孤词条"时触发，一旦作者被修成已知
    画师，`_author_has_circle` 立刻为真、整段跳过，**裸词条那个孤零零的归档名就永远留着**。
    实测 `Wantan Meo` 那部：作者早已修正为 雲呑めお（8 部档案），circle 却一直为空，
    `_bucket_by_circle` 于是继续按目录名建出 `Wantan Meo/` 这个假社团。

    判据必须用"有没有社团归属"（`pc`），不能用"词条库里有没有这个名字"：首次误判时
    这个名字已经写进 work_authors，词条库又从那儿建 —— 存在性判断会形成闭环，永远改
    不回来。孤词条凑不出社团，是这条链上唯一没被污染的一环。
    推不出社团就**整条不动**（宁可留待定，也不做半改：半个身份比原样更难排查）。

    返回 (circle, personals, bare)。
    """
    import app
    if circle or len(personals) != 1 or not app.state.known.get("ready"):
        return circle, personals, bare
    nb = _canon_author(personals[0])
    if nb and not app._author_has_circle(nb):
        found = _rescue_by_known_term(name, nb)
        return ((found[0], [found[1]] if found[1] else personals, "") if found
                else (circle, personals, bare))
    if bare and not app._resolve_bare(bare):
        main = app._main_circle_of(nb) if nb else ""
        return (main, personals, "") if main else (circle, personals, bare)
    return circle, personals, bare


def _rescue_by_known_term(name, skip):
    """从标题里按出现顺序找**库里已有**的社团/画师（孤词条救援的"认出是谁"这一步）。

    返回 (circle, personal)：命中社团时 personal 为空（作者保持原样），命中画师时
    两者都给出。返回 None = 没有可用的已收录词条。

    画师候选额外要求 ≥2 部独立历史：只有一条记录的"画师"往往正是上一次误判的产物，
    认了它等于把错误复制一遍。社团不设这条——社团由目录/作品建立，误判成本低得多。
    """
    import app
    for c in _rescue_candidates(name):
        if _canon_author(c) == skip:
            continue
        r = app._resolve_bare(c)
        if r and r["as"] == "circle":
            return r["name"], ""
        if r and r["as"] == "personal" and r["circle"] and meta.author_work_count(c) >= 2:
            return r["circle"], c
    return None


def _skip_like_term(b):
    """与 djc_parse._skip_term 同口径的跳过判定（汉化组/無修正/语言标记/禁漫）。"""
    return _dp.is_group_term(b) or ("無修正" in b) or b in ("中国翻訳", "中国語") or ("禁漫" in b)

def _work_has_author(w, nb):
    """该作品是否属于画师 nb（含"裸词条正好是这位画师"的情况）。"""
    for a in (w.get("personals") or ([w.get("personal")] if w.get("personal") else [])):
        if _canon_author(a) == nb or _canon_circle(w.get("bare") or "") == nb:
            return True
    return False


def resolve_bare_term(name_b):
    """待定词条解析（规则优先级：第3条 > 第2条）：
    返回 ("circle",) 视为社团 | ("personal", 社团) 为其添加社团名 | None 仍未匹配(待定)
    查进程级常驻词条库（扫描 + 即时学习 + config 持久化三者合并，_ 变体与笔名别名已折叠）。
    作者对应多个社团时按文库中该作者名下各社团作品数多数表决（平票/无数据仍返回 None）。
    合作作品待定词条（"A × B"）逐位反查：任一位命中即按其社团归档。

    结构：单作者解析 `_resolve_single_owner`、多社团表决 `_pick_by_owner_tally`
    提为模块级（原为嵌套闭包，函数 52→30 行）。
    """
    import app
    _ensure_known_registry()
    name_b = _canon_circle(name_b)
    if name_b in _dissolved_circles():
        return None   # 已解散的社团词条不再作社团/待定词条（自动降级到其他信息）
    if _term_blacklisted(name_b):
        return None   # 词条黑名单：不作为社团/待定词条反查
    if name_b in app.state.known["circles"]:
        return ("circle",)
    parts = _dp.split_authors(name_b)
    if len(parts) >= 2:                        # 合作作品待定词条：任一位命中即归档
        for p in parts:
            r = _resolve_single_owner(p)
            if r:
                return r
        return None
    return _resolve_single_owner(name_b)


def _resolve_single_owner(nb):
    """单个作者名的社团反查：唯一社团直接定；自引用按个人目录归档；多社团走表决。"""
    import app
    owners = app.state.known["pc"].get(_canon_author(nb))
    if not owners:
        return None
    if len(owners) == 1:
        only = next(iter(owners))
        # 自引用(画师=个人作品目录名)：按个人名目录归档,文件名不带 (P)
        return ("circle",) if only == _canon_author(nb) else ("personal", only)
    return _pick_by_owner_tally(nb, owners)


def _pick_by_owner_tally(nb, owners):
    """多社团歧义：多数表决——数一数文库里该作者在各社团下的作品数。
    平票或全为 0 → None（宁可留待定，也不猜）。"""
    import app
    tally = {c: 0 for c in owners}
    try:
        lib = app.get_library()
        for g in lib["groups"]:
            if g["name"] not in tally:
                continue
            for w in g["works"]:
                if _work_has_author(w, nb):
                    tally[g["name"]] += 1
    except Exception:
        app.log.exception("解析裸词条归属失败")
    best = max(tally.items(), key=lambda kv: kv[1])
    if best[1] > 0 and sum(1 for v in tally.values() if v == best[1]) == 1:
        return ("personal", best[0])
    return None
