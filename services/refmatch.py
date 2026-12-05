# -*- coding: utf-8 -*-
"""services/refmatch.py —— 换源的「标题匹配」纯函数（3.9.19 从 `services/extlib_refetch.py` 拆出）。

为什么单独成模块：这些函数只做字符串比对——没有网络、没有文件、没有状态，
却是 `extlib_refetch` 里最需要反复调参的部分（阈值、片段权重、泛词下限）。
留在原地会让那个文件顶着有效代码行上限，每调一次阈值都要先想办法腾行数。

依赖方向：本模块不 import `extlib_refetch`，只被它 import（单向）。
命名面对外保持不变——`extlib_refetch` 仍以同名再导出 `search_term` / `similarity` /
`_too_generic`，测试与路由照旧用 `ref.search_term` 这类写法。
"""
import difflib
import re
import unicodedata

# 裸标题相似度下限。**0.55 太松，会换错系列作**（2026-11-15 实测事故）：
#   `(C102) … 閑話 -ふわふわドーム編` ← `(C103) … 閑話 -ハンドメイドの章-`
# 同一社团同一系列的另一篇，相似度 0.667、页数还都是 19 页，旧阈值一路放行，
# 换完等于把作品换成了别的内容。宁可不动手，把选择权交回「搜索下载器」。
MIN_SCORE = 0.90          # 裸标题相似度下限（低于它宁可不动手）
# 标题信息量下限：`OMAKEBON`（附赠本）、`C94`、`omake` 这种通用词在站点上到处都是，
# 光靠字符串相似度必然错配（实测 `C94 Omakebon` 与 `OMAKEBON` 能算到 0.74）。
# 达不到下限就直接拒绝自动替换，把选择权交回「搜索下载器」。
MIN_TITLE_LEN = 12        # 纯拉丁标题的字符数下限
MIN_TITLE_CJK = 6         # 含中日文时按字算（同样信息量，中日文占的字符更少）


def _norm(s):
    """比对用的归一化：全角→半角、小写、去掉空白与标点（中日英字保留）。"""
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    return re.sub(r"[\s\W_]+", "", s)


_CJK = re.compile(r"[぀-ヿ㐀-鿿]")
_KANA = re.compile(r"[ぁ-ゖァ-ヺー]")
# 成对括号标记：社团 [..] / 汉化组 【..】 / 作者与原作 (..) / 中文全角（..）
_BRACKET = re.compile(r"\[[^\]]*\]|【[^】]*】|（[^）]*）|\([^)]*\)")
# 双语标题的分隔符（与网页 `jpBareTitle` 同一个字符集，改一处必须改两处）
# 只按**明确的双语分隔符**切（`｜` `|` `/` `／`）。
# 顿号 `、` 与逗号 `,` `，` 在日文标题里就是正文——`先生、みんなには内緒ですよ？` 曾经
# 被切成 `みんなには内緒ですよ？」`，前半截连同主语一起丢掉（3.9.26 实测）。
_TITLE_SEP = re.compile(r"[｜|/／]+")
# 标题两端的装饰引号不是内容；带着去搜站点会把引号当字面量，反而搜不到。
_QUOTE_EDGE = re.compile(r"^[「『\"'“”]+|[」』\"'“”]+$")


def _bare_name(work):
    """去掉成对括号后的标题（**不**做 djc_parse 那种"清理"）。

    为什么不用 `djc_parse.analyze_filename().title`：它会把编号与副标题一起清掉，
    实测 `IRIS33 熱対策は難しい!` 只剩 `熱対策は難しい!`、`男の娘とこいぬの乱れた性活 2日目`
    只剩前半截。这些恰恰是同一部作品不同版本的区分点，换源词条不能跟着截。
    """
    raw = re.sub(r"\.(zip|cbz|rar|cbr|7z)$", "", str(work or ""), flags=re.I)
    s = re.sub(r"\s+", " ", _BRACKET.sub(" ", raw)).strip()
    s = s or re.sub(r"\s+", " ", raw).strip()
    return _QUOTE_EDGE.sub("", s).strip() or s


def search_term(work):
    """搜索下载器预填的词条：**日文裸标题**。

    规则与服务端 `web/static/js/extlib.js::jpBareTitle` 完全一致（跨语言两份实现，
    样例见 `tests/test_extlib_refetch.py`，改这里必须同步改那边）：
      1. 去掉 `[社团]` `【汉化组】` `(作者/原作)` 与两端的 `「」`、压缩包后缀；
      2. 按 `｜ | /`（中日双语分隔）切段——纯日文或纯中文就原样整串；
      3. 中日混排（`中文｜日文`）只取含假名的那一段：站点上的原题几乎都是日文。
    顿号与逗号**不切**：它们在日文标题里就是正文，切了会丢主语（见 `_TITLE_SEP`）。
    """
    s = _bare_name(work)
    parts = [p.strip() for p in _TITLE_SEP.split(s) if p.strip()]
    if not parts:
        return s
    kana = [p for p in parts if _KANA.search(p)]
    if not kana or len(kana) == len(parts):
        return s
    return max(kana, key=len)


def _fragments(text):
    """标题里"够长到能认人"的片段（按空白/竖线/常见分隔符切）。

    用途：中日双语标题（`小小的新娘 小さな花嫁`）在别的站点常只剩一种写法，
    整串比对会被另一种写法拖到 0.5 上下——片段命中就是给这种"同一部的另一种标题"兜底。

    门槛分两档：CJK 片段 4 字就算（日文标题本来就短），拉丁片段要 6 个字符
    （`only`/`vol`/`new` 这种到处都有，不能当标题特征）。
    """
    out = []
    for part in re.split(r"[\s｜|/、,，:：]+", str(text or "")):
        q = _norm(part)
        if len(q) >= 6 or (len(q) >= 4 and _CJK.search(q)):
            out.append(part)
    return out


# 片段命中能给的最高分：片段只覆盖标题的一部分，**不能**给到"整串相同"的分数。
# 实测教训：`OMAKEBON`（附赠本）这种通用词曾把十几部不相干的本子全托到 0.78，
# 差点把别的作品当成同一部下回来。
_FRAG_BASE = 0.50
_FRAG_GAIN = 0.28


def similarity(target, cand):
    """裸标题相似度：编辑相似 × 长度接近度（避免短标题蹭长标题的高分）。

    双语标题（`小小的新娘 小さな花嫁`）额外算一次"片段命中"，但只在目标确实由
    多段组成时生效——单段标题（`OMAKEBON`）的片段就是整串，再给片段分会变成
    通用词通吃。
    """
    a, b = _norm(target), _norm(cand)
    if not a or not b:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    shorter, longer = sorted((len(a), len(b)))
    score = r * (0.55 + 0.45 * (shorter / longer))
    frags = _fragments(target)
    if len(frags) < 2:
        return score
    for frag in frags:
        nf = _norm(frag)
        if not nf or len(nf) >= len(a) * 0.9:
            continue                       # 片段≈整串：交给上面的整串比对
        if nf in b:
            score = max(score, _FRAG_BASE + _FRAG_GAIN * (len(nf) / len(a)))
    return score


# 差异里出现这些就说明是"另一部"：中日文（篇章名 / 卷次名）或数字（话数、卷号）。
# 只放行纯拉丁差异（`DL`、`Chinese` 这类版本与语言标记），其余一律不当候选。
_SEQ_MARK = re.compile(r"[0-9぀-ヿ㐀-鿿]")


def _same_work(term, cand):
    """硬判定「是不是同一部」：相似度够高，**且**差异部分不含中日文或数字。

    只靠分数不够——系列作（`… -ふわふわドーム編` / `… -ハンドメイドの章-`）的共同前缀
    能占掉大半个串，0.667 这个分数里没有任何一处"不同"被表达出来。所以再比一次差异片段：
    差出中日文或数字就当另一部。宁可漏换（回到搜索下载器人工挑），不可错换。
    """
    a, b = _norm(term), _norm(cand)
    if not a or not b:
        return False
    sm = difflib.SequenceMatcher(None, a, b)
    if sm.ratio() < MIN_SCORE:
        return False
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal" and _SEQ_MARK.search(a[i1:i2] + b[j1:j2]):
            return False
    return True


def _too_generic(term):
    """标题是否短/泛到不该自动匹配。"""
    n = _norm(term)
    if _CJK.search(str(term or "")):
        return len(n) < MIN_TITLE_CJK
    return len(n) < MIN_TITLE_LEN


def _alt_terms(term):
    """整串之外的备选搜索词：最长的 CJK 片段。

    中日双语标题（`小小的新娘 小さな花嫁`）整串丢给站点搜索常常 0 命中——
    站点按词匹配，混排的一长串谁都不认；退一格用中文那半去搜才有结果。
    """
    frags = [f for f in _fragments(term) if _CJK.search(f)]
    if not frags:
        return []
    longest = max(frags, key=len)
    return [] if _norm(longest) == _norm(term) else [longest]
