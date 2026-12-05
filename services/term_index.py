# -*- coding: utf-8 -*-
"""services/term_index.py —— 词条索引与名单（从 identity.py 拆出）。

identity.py 到 419 行（超 400 预算）——Stage B 给 21 个函数各加了一行
`import app`，把原本 398 行的文件顶了出去。拆的是这里而不是别处，因为这块本身
就是一个自洽的子系统、且依赖是单向的：

    词条比较键 → 印证索引（DB 实证 + config 旧值）→ 名单过滤（黑/白）
                              ↑
                      identity.py（归一 / 救援 / 别名）

即：**本模块不知道 identity 的存在**，identity 反过来依赖它。拆走不会成环，
这是判断"能不能拆"的唯一标准。

搬过来的函数与职责：
  * `_canon_circle` / `_term_key` —— 词条比较键（折叠分隔符/大小写/尾部下划线）；
  * `_term_index` / `_terms_from_db` / `_pick_main_circles` —— 印证索引（TTL 缓存）；
  * `_artist_circle_lists` —— 画师→社团列表（DB 权威 ∪ config 旧值）；
  * `_term_whitelist` / `_term_blacklist` / `_term_blacklisted` —— 名单过滤。

名字一律从 identity 再导出，`app._term_index` 等调用面不变。
"""
import re
import time

import djc_parse as _dp
import meta_store as meta


def _canon_circle(c):
    """社团名规范化：剥掉结尾的下划线变体。
    站点源标题会带来『HeartBreak_』『林檎のなる木_』这类带尾巴的写法，
    与真实社团『HeartBreak』『林檎のなる木』是同一社团，词条学习/解析一律折叠。"""
    c = str(c or "").strip()
    canon = re.sub(r"_+\s*$", "", c).strip()
    return canon or c


def _term_key(s):
    """词条比较键：**只用于查表比对**，绝不改写展示/落盘名。

    折叠分隔符差异（- _ — ：: , ， 、 . ・ 空格）与大小写、尾部下划线。
    同一个社团在站点/爬虫/各汉化组手里会写出一整串变体——本项目实例：
      TOZANBU / TOZAN_BU / TOZAN：BU / TOZAN BU / TOZAN-BU / TOZAN:BU
    （爬虫日志可证：搜索词条 `[TOZAN:BU (Fujiyama)…]`、落盘 `[TOZAN BU (Fujiyama)…]`、
      站内还有 `[TOZAN：BU (富士やま)]…`）。肉眼同源，字符串上却是六个互不相认的陌生人——
    旧的 `_canon_circle` 只剥**结尾**下划线，对上述变体一律无感，词条库因此碎成一地，
    新出现的写法永远"不认识"，只能停在待定词条。"""
    s = _dp.fold_variants(_canon_circle(str(s or "").strip()))
    return re.sub(r"[\s_\-—－:：,，、.・]+", "", s).lower()


def _term_index(force=False):
    """待定词条印证索引（TTL 缓存）：circles / authors 归一键→规范名、
    ac 画师→社团列表、main 画师→主社团（按作品数取证）。

    结构：DB 取证在 `_terms_from_db`，画师-社团合并（DB ∪ config）在
    `_artist_circle_lists`。**注意这里的 main 是"画师→主社团"字典，不是进程入口**——
    早前搬迁时它被误写成 `app.main`，会把 `app.main` 覆盖成 dict，本轮已修。

    缓存判据从 `cached["circles"]`（**非空**才算建过）改成 `cached["at"]`
    （非零就算建过）。原来空库/新婚库时 circles 恒为空 → **每次调用都重建**，而
    重建要遍历 config 里的 `artist_circles`（本机 1082 条，每条跑两次 `re.sub`）。
    后果是一条 `/cover` 请求扫 2404 部作品时重建 1856 次、白烧 7 秒；库里作品越多越慢。
    扫描期内 DB 是**上一轮**状态（本轮作品还没落库），所以复用缓存与重建结果等价。
    """
    import app
    cached = app.state.terms
    if not force and cached["at"] and (time.time() - cached["at"]) < app._TERMS_TTL:
        return cached
    circles, authors, main_map = _terms_from_db()
    ac = _artist_circle_lists(authors)
    cached.clear()
    cached.update({"at": time.time(), "circles": circles, "authors": authors,
                   "ac": ac, "main": main_map})
    return cached


def _terms_from_db():
    """从 DB 取「作品实证」的词条：circles / authors 归一键→规范名、main 画师→主社团。

    失败时返回已收集到的部分（并记日志），不抛——扫描热路径不能因为索引失败而中断。
    """
    import app
    circles, authors, main_map = {}, {}, {}      # 失败时保留已收集部分（下面 except 不抛）
    try:
        # 3.9.14：`meta._connect()` 是**全局单例**，而 `meta.close()` 会直接把它关掉。
        # 本函数跑在后台重扫线程里；以前三条 SELECT 在锁外执行，恰好撞上测试/恢复快照
        # 那边的 close()，SQLite C 层就是 use-after-close → Windows access violation
        # （pytest 全量偶发崩溃两次，栈顶都是这里的 line 97）。`close()` 自己也持
        # `meta._LOCK`，把整段查询纳入同一把锁即可互斥；RLock 可重入，扫描线程
        # 后续 `sync_scan` 持同一把锁也不会死锁。
        with meta._LOCK:
            con = meta._connect()
            # 按作品数降序取代表写法：`_term_key` 折叠字形后，一组写法（浜/濱/滨）
            # 可能同时存在多条历史记录。若按 SELECT 的自然顺序 setdefault，代表名就取决于
            # 数据库返回顺序，档案会在两次扫描之间来回跳。以作品最多的写法为准，稳定且符合直觉。
            for c, _n in con.execute(
                    "SELECT circle, COUNT(*) FROM works WHERE circle<>'' "
                    "GROUP BY circle ORDER BY COUNT(*) DESC, circle"):
                c = str(c or "").strip()
                if c and not _term_blacklisted(c):
                    circles.setdefault(_term_key(c), c)
            for a, _n in con.execute(
                    "SELECT author, COUNT(*) FROM work_authors WHERE author<>'' "
                    "GROUP BY author ORDER BY COUNT(*) DESC, author"):
                a = str(a or "").strip()
                if a and not _term_blacklisted(a):
                    authors.setdefault(_term_key(a), a)
            # 画师 → 主社团（**作品实证**：该画师名下作品实际落在哪个社团，按作品数降序）
            # 比 artist_circles 更可靠——后者只在导入/改名时学，扫描期不写，且历史上有脏条目。
            main_map = _pick_main_circles(con.execute(
                "SELECT a.author, w.circle, COUNT(*) FROM work_authors a"
                " JOIN works w ON w.key = a.key WHERE w.circle <> '' GROUP BY a.author, w.circle"))
    except Exception:
        app.log.exception("构建词条索引失败")
    return circles, authors, main_map


def _pick_main_circles(rows):
    """(画师, 社团, 计数) 行 → 画师→主社团。

    取作品数最多者；同数按社团名升序，保证多轮扫描结果一致（不会来回抖）。

    **黑名单词条不作为候选**。这条路是从 `works.circle` 反推的"作品实证"，
    而脏值恰恰能在这里把自己写成证据：`AI Generated` 曾被当社团（92 部），
    于是 `ぱんこ → AI Generated` 被反复"确认"，清一次库下次扫描又长回来。
    """
    best = {}
    for a, c, n in rows:
        a, c = str(a or "").strip(), str(c or "").strip()
        if not a or not c or _term_key(a) == _term_key(c) or _term_blacklisted(c):
            continue                      # 自我映射 / 标签冒充社团都不计
        cur = best.get(a)
        if cur is None or n > cur[1] or (n == cur[1] and c < cur[0]):
            best[a] = (c, n)
    return {a: c for a, (c, _n) in best.items()}


def _artist_circle_lists(authors):
    """画师 → 社团列表（DB 权威 ∪ config 旧值）。
    顺带把只出现在 artist_circles 里的画师补进 authors（否则印记不到他）。"""
    import app
    ac = {}
    try:
        for a, cs in meta.artist_circles().items():
            a = str(a or "").strip()
            if not a:
                continue
            authors.setdefault(_term_key(a), a)
            for c in cs:
                ac.setdefault(a, []).append(str(c))
    except Exception:
        app.log.exception("归并画师-社团关系失败")
    for a, cs in (app.CFG.get("artist_circles") or {}).items():
        if not isinstance(cs, list):
            continue
        a = str(a or "").strip()
        if not a:
            continue
        authors.setdefault(_term_key(a), a)
        ac.setdefault(a, []).extend(str(c) for c in cs if str(c).strip())
    return ac


def _term_whitelist():
    """词条豁免名单（config.term_whitelist）。

    3.9.30 起它是**用户数据**而不是"内置 + 追加"：出厂种子在首次启动时写进 config，
    之后增删改全凭用户，删光也不会自动长回来。
    值为 None（config 里从没写过这个键：老配置 / 测试环境）才退回出厂种子。"""
    import app
    wl = app.CFG.get("term_whitelist")
    if not isinstance(wl, list):
        wl = app._TERM_BLACKLIST_EXEMPT
    return [str(w).strip() for w in wl if str(w).strip()]


def _term_blacklist():
    """词条黑名单（config.term_blacklist）。语义同 `_term_whitelist`。"""
    import app
    bl = app.CFG.get("term_blacklist")
    if not isinstance(bl, list):
        bl = app._TERM_BLACKLIST_BUILTIN
    return [str(b).strip() for b in bl if str(b).strip()]


def _term_blacklisted(t):
    """词条是否命中黑名单（子串、不区分大小写）。"""
    t = str(t or "").strip()
    if not t:
        return False
    tl = t.lower()
    if any(w.lower() in tl for w in _term_whitelist()):
        return False                            # 豁免词优先：真实社团名不因子串撞黑名单被误拦
    return any(b.lower() in tl for b in _term_blacklist())
