# -*- coding: utf-8 -*-
"""services/term_lists.py —— 三份词条名单的出厂种子与同步（3.9.30）。

为什么要独立成文件：`app.py` 已顶到 800 物理行上限，而这一块**自洽且无业务依赖**
（只读 config、只推给解析层），拆走不会成环。app.py 再导出这些名字，调用面不变。

背景（用户 2026-11-15）：「之前一直将好多词条做成内置不可删类型，这个要改成可修改的，
并且要词条块化」。所以：

  * 三份名单（汉化组关键词 / 黑名单 / 豁免）以前是硬编码常量，现在只是**出厂种子**；
  * `seed_term_lists()` 只在 config 里**字段缺席**（None）时写一次；写过之后 config 是
    唯一真相，用户增删改都算数，**删光也不回填**；
  * `apply_term_lists()` 把 config 的值推给解析层（`djc_parse` → `panel.terms`），
    启动时和每次保存后各调一次——解析层用模块级变量（一部作品要判几十次，不能读盘）。
"""
from common import CFG, save_config
import djc_parse as _dp
import hashlib
import json

# 命中即"不视为社团名/个人名/待定词条"（子串、不区分大小写）：
TERM_BLACKLIST_SEED = ["重嵌", "digital", "無邪気", "dl版", "風的工房", "pixiv",
                       # `[AI Generated]` / `[AIGenerated]` / `[AI_Generated]` 是**标签**。
                       # 它一度被学成社团（全库 92 部的 circle 写成 AI Generated），而且会自我强化：
                       # `[ぱんこ] 标题 [AI Generated]` 里 ぱんこ 只是画师，归一阶段便到后面的括号里
                       # 找"已知社团"，把这个标签填成了 circle。三种写法都要拦（子串匹配，
                       # 空格/下划线不会自动等价）。
                       "ai generated", "aigenerated", "ai_generated"]

# 豁免名单：命中豁免词的词条即使撞上黑名单/汉化组关键词也照常采纳
# （如真实社团 Digital Lover 含 "digital" 子串）。
TERM_EXEMPT_SEED = ["digital lover"]

# config 键 → 出厂种子。顺序即界面顺序（判定在前，豁免最后）。
_LIST_KEYS = (("group_keywords", None),           # None = 用 panel.terms 的当前内置表
              ("term_blacklist", TERM_BLACKLIST_SEED),
              ("term_whitelist", TERM_EXEMPT_SEED))


def _seed_of(key, seed):
    """取某份名单的出厂种子；group_keywords 的种子在解析层（它同时是兜底值）。"""
    return list(_dp.group_keywords() if seed is None else seed)


def seed_term_lists():
    """把出厂名单写进 config（只在字段**缺席**时，即尚未初始化的一次）。

    以 None 判"缺席"而不是"空"：`load_config` 对没写的键给 None；用户删光后
    config 里是 `[]`，那是合法状态，绝不能被种子覆盖。返回是否真的写过盘。"""
    changed = False
    for key, seed in _LIST_KEYS:
        if CFG.get(key) is None:
            CFG[key] = _seed_of(key, seed)
            changed = True
    if changed:
        save_config(CFG)
    return changed


def is_exempt_term(t):
    """词条是否在豁免名单（子串、不区分大小写）——注入给解析层的判定钩子。

    `None` 表示还没播种过（首次启动、或 config 里从没写过这个键），这时用出厂种子，
    否则 Digital Lover 这种靠内置豁免存活的名字会在第一步就被黑名单拦掉。"""
    wl = CFG.get("term_whitelist")
    if not isinstance(wl, list):
        wl = TERM_EXEMPT_SEED
    tl = str(t or "").strip().lower()
    return bool(tl) and any(str(w).lower() in tl for w in wl if str(w).strip())


def apply_term_lists():
    """把 config 里的名单同步给解析层（import 时 + 每次保存后各调一次）。

    解析层用模块级变量装着这两样东西（一部作品要判几十次，不能每次读 config），
    所以保存后必须显式推一次，否则"改了名单要重启才生效"。
    `None` = 尚未播种 → 用出厂种子；`[]` = 用户删光了 → 真的什么都不判。"""
    from panel.terms import GROUP_KEYWORDS_SEED
    words = CFG.get("group_keywords")
    _dp.set_group_keywords(GROUP_KEYWORDS_SEED if words is None else words)
    _dp.set_exempt_hook(is_exempt_term)
    return True


def terms_signature():
    """三份名单的短指纹（8 位十六进制）。

    用途：解析结果（收件箱提案、扫描归类）都是"算一次存起来"的，名单改了不会自己变。
    把指纹混进提案版本号，名单一动存量提案就整体过期，下次同步自动重算
    （否则用户在界面里加完豁免，作品还是原来那个错社团名，得手动改名才生效）。"""
    blob = json.dumps([CFG.get(k) for k in ("group_keywords", "term_blacklist",
                                            "term_whitelist")],
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:8]
