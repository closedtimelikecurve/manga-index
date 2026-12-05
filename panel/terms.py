# -*- coding: utf-8 -*-
"""panel/terms.py —— 原作词条名单与加载（从 djc_parse.py 拆出）。

只依赖 `json` + `panel.text._norm`，不读业务状态：
  * `DEFAULT_ORIGINALS`：内置常见原作名单（可被 config.json 的 originals 扩展）；
  * `load_originals(config_path)`：返回 (名单, 归一键→规范名映射)；
  * `_skip_term`：该括号是否该跳过（汉化组/無修正/语言标记/带"禁漫"）。
  * 汉化组关键词表：出厂种子 + `set_group_keywords()` 注入（config 为准，可删可改）。

`djc_parse` 再导出 `_skip_term` / `is_group_term`，历史调用点不变。
"""
import json
import logging

log = logging.getLogger(__name__)

from panel.text import _norm

# 汉化组关键词（**出厂种子**）。以前这里是"内置不可删"的硬编码规则，用户 2026-11-15
# 要求改成可维护数据：首次启动把这批写进 config.json 的 group_keywords，之后完全由
# 用户增删改，config 是唯一真相；删光了也不会自动长回来。这里只作初始值。
GROUP_KEYWORDS_SEED = ["汉化", "漢化", "中国翻訳", "中国語", "搬運", "搬运", "個人", "个人"]

# 生效中的关键词表。模块级而非每次读 config：解析一部作品要跑几十次，读盘会拖垮扫描。
_group_keywords = list(GROUP_KEYWORDS_SEED)

# 豁免判定（app 启动时注入 `_term_whitelist` 的命中函数）。
# 用户 2026-11-15 定的规矩：`XXの個人サークル` 这类真实社团名**不改判定规则**去绕过——
# 加一条豁免就行。规则是代码，个案是数据，两者不能混。
_exempt_hook = None


def set_group_keywords(words):
    """注入生效的汉化组关键词表（config 为准；空列表 = 用户全删了，就真的一条都不判）。"""
    global _group_keywords
    _group_keywords = [str(w).strip() for w in (words or []) if str(w).strip()]


def group_keywords():
    """当前生效的汉化组关键词（拷贝，防调用方就地改）。"""
    return list(_group_keywords)


def set_exempt_hook(fn):
    """注入豁免判定 `fn(词条) -> bool`；None = 不启用。"""
    global _exempt_hook
    _exempt_hook = fn


def is_term_exempt(s):
    """词条是否在豁免名单里（未注入判定函数时恒 False）。"""
    return bool(_exempt_hook is not None and _exempt_hook(s))


# 发布平台 / 版本标记。它们既不是社团也不是画师，但在文件名里跟社团一样
# 出现在方括号里（`[FANBOX]`、`[Digital]`、`[DL版]`…）。词条救援会拿所有括号当候选，
# 一旦某条恰好和一 个真实词条撞名（实测 `[FANBOX]` 命中库里叫 "Fanbox" 的条目），
# 作品就被归进一个平台名的分区。这类词一律不作候选。
PLATFORM_TERMS = frozenset((
    "pixiv", "fanbox", "fanza", "dlsite", "dl版", "dl", "digital", "booth", "fantia",
    "patreon", "gumroad", "kindle", "ebook", "epub", "pdf", "同人", "成年コミック", "雑誌",
))


def is_group_term(s):
    """判断是否为汉化组词条（含关键词则视为汉化组，不作社团/个人名）。

    **豁免优先**：`Lithiumの個人サークル` 撞上 `個人` 关键词时，只要它在豁免名单里
    就照常当社团名。关键词表本身也可由用户删改（见 `GROUP_KEYWORDS_SEED` 注释）。
    """
    if _exempt_hook is not None and _exempt_hook(s):
        return False
    return any(k in s for k in _group_keywords)


def is_platform_term(s):
    """是否为发布平台/版本标记（FANBOX、DLsite、DL版…）。不作社团/画师候选。"""
    return _norm(str(s or "")).replace(" ", "").lower() in PLATFORM_TERMS


DEFAULT_ORIGINALS = [
    # 常见原作名单（可扩展：在 config.json 的 "originals" 数组追加，自动去重合并）
    "東方Project", "東方",
    "ブルーアーカイブ", "ブルアカ", "Blue Archive",
    "オリジナル", "原神",
    "Fate", "Fate／Grand Order", "FateGrand Order", "FGO",
    "艦これ", "艦隊これくしょん -艦これ-",
    "アズールレーン", "ローゼンメイデン", "不思議の国のアリス",
    "フラワーナイトガール", "グランブルーファンタジー", "五等分の花嫁",
    "アイドルマスター", "アイドルマスター シンデレラガールズ", "デレマス", "シャニマス",
    "ご注文はうさぎですか",
    "ポケットモンスター", "ウマ娘", "ホロライブ",
    "推しの子", "メイドインアビス", "鬼滅の刃", "呪術廻戦",
    "リコリス・リコイル", "プリコネ", "公主連結", "バンドリ", "ラブライブ",
    "ダンまち", "NIKKE", "ゼンゼロ", "雀魂", "ブルーロック",
    "ぼっち・ざ・ろっく", "孤独摇滚", "シュタインズゲート", "Steins;Gate",
    "干物妹! うまるちゃん", "干物妹！小埋", "エロマンガ先生", "情色漫画老师",
    "かぐや様は告らせたい", "輝夜大小姐", "その着せ替え人形は恋をする", "更衣人偶坠入爱河",
    "プリンセスコネクト", "プリンセスコネクト!Re_Dive", "プリコネ", "公主连结",
]


def load_originals(config_path=None):
    """默认原作名单 + config.json 追加项，返回 (列表, 归一化→规范名映射)。"""
    norm_to_canon = {}
    for x in DEFAULT_ORIGINALS:
        norm_to_canon.setdefault(_norm(x), x)
    if config_path:
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            extra = data.get("originals") or []
            if isinstance(extra, list):
                for x in extra:
                    x = str(x).strip()
                    if x:
                        norm_to_canon.setdefault(_norm(x), x)
        except (OSError, ValueError, AttributeError):
            # config.json 缺失/损坏时继续用内置名单（首启动即这个状态）。
            # 不用 `except Exception: pass`：吞掉一切会让"名单被写坏"完全不可见。
            log.debug("读取 config.json 的 originals 失败，本轮只用内置名单", exc_info=True)
    return list(norm_to_canon.values()), norm_to_canon


def _skip_term(b):
    """该括号是否应跳过（汉化组 / 无修正 / 语言标记 / 带"禁漫"字样的词条）。

    豁免名单**最先**判：名单里的词条原样放行。用户可维护的数据优先于所有内置规则，
    遇到"真实社团名恰好撞上噪声词"时不必改代码。"""
    if is_term_exempt(b):
        return False
    if is_group_term(b) or "無修正" in b or b in ("中国翻訳", "中国語"):
        return True
    if "禁漫" in b:      # 用户规则：带"禁漫"二字的词条不视为社团名/作者名（如 禁漫汉化组）
        return True
    return False
