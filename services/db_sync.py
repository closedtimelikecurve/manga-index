# -*- coding: utf-8 -*-
"""services/db_sync.py —— 扫描结果落库（从 meta_store 拆出）。

一条流水线，五个阶段（顺序即语义，改动前务必先读 tests/test_meta_snapshot.py）：
  收集 `_scan_collect` → works 差异 `_scan_sync_works` → 派生表差异 `_scan_sync_derived`
  → 修剪闸门 `_scan_prune` → FTS 增量 `_scan_fts`；`sync_scan` 只做编排与事务边界。

**三条不变量**
  1. 骤减闸门：库中 ≥50 行而本次 <10%（且 <20 条）时**只 upsert 不删**——2026-10-13
     曾把 works 2263 行删到 1 行，这条闸门就是那次事故的产物；
  2. 用户附加事实表（reading / ratings / favorites）绝不被扫描删除；
  3. 同一物理 path 只落一行（works.path UNIQUE），key 变化时整行连同派生表迁移。

调用方式不变：`meta.sync_scan(groups)` 由 meta_store 的 PEP 562 `__getattr__` 转发；
`monkeypatch.setattr(meta_store, "DB_PATH", ...)` 仍生效（连接取 `meta._connect()`）。
"""
import logging
import os
import time

import meta_store as meta


def _scan_collect(c, groups, initial):
    """扫描阶段一：登记 circles，收集去重后的作品清单，返回 (seen, wanted)。

    同一物理 path 可能重复出现（合作社团作品被挂到多个子社团），works.path 唯一约束下
    只能落一行，去重保留首个（社团交叉引用由 library_index.json 的 groups 承担）；
    同名作品跨社团撞 key（主键）时同理。
    """
    seen, wanted = [], []
    seen_paths, seen_keys = set(), set()
    for g in groups:
        gname = str(g.get("name") or "")
        if not gname:
            continue
        c.execute("INSERT OR IGNORE INTO circles(name, created_at) VALUES(?,?)",
                  (gname, int(g.get("created_at") or 0)))
        _collect_group_works(g, gname, seen, wanted, seen_paths, seen_keys, initial)
    return seen, wanted


def _collect_group_works(g, gname, seen, wanted, seen_paths, seen_keys, initial):
    """一个社团下的作品：按真实归档名算落库 key，去重后进 wanted。

    `added_at` = **首次见到这部作品的时刻**（修正）。只有首次建库回填
    （`initial`）才用文件 mtime 作历史近似——那时没有"见到时刻"这种东西。
    此前两者都写 mtime，于是"最近入库"实际变成了"文件内容最新"：从别处复制、
    下载工具保留服务器时间、从压缩包里解出来的新作品，都会顶着很旧的文件时间
    沉到列表末尾（用户报障，已用 test_new_circle_with_old_file_time_still_sorts_first 复现）。
    """
    for w in g.get("works") or []:
        # 社团别名：并入正名社团展示的作品，仍按**真实所在社团**落 key/group_name
        # （w["_group"]，由 app._merge_alias_circles 打标）。否则别名一登记 key 就从
        # 「社团B/作品二」变成「社团A/作品二」，既撞 works.path 唯一约束，又把阅读进度/收藏甩在身后。
        owner = str(w.get("_group") or gname)
        key = owner + "/" + str(w.get("name") or "")
        if key.endswith("/"):
            continue
        path = str(w.get("path") or "")
        if path in seen_paths or key in seen_keys:
            continue
        seen_paths.add(path)
        seen_keys.add(key)
        seen.append(key)
        mtime0 = int(float(w.get("mtime") or 0))
        # 末位 `time.time()` 兜底不能省：首次回填时若 mtime 与社团时间都读不到，
        # 三元表达式会写出 **added_at = 0**，而 0 是"没有入库时间"，网页按
        # `added_at || 0` 直接沉底（2026-11-11 体检实测 37 部作品落到这个状态）。
        added0 = (mtime0 or int(float(g.get("updated_at") or 0)) or int(time.time())) \
            if initial else int(time.time())
        # added_src 把"这条时间是从哪来的"写成事实，别让下游再去 `added_at == mtime` 猜：
        # 首建回填抄的是文件 mtime（只说明内容生成于何时）→ backfill；
        # 之后的扫描盖的是"首次见到的时刻"（重写内容不推进）→ first_seen。
        src0 = "backfill" if initial else "first_seen"
        wanted.append((key, owner, w, added0, src0))


def next_added_at(c):
    """本次入库可用的 `added_at`：整秒，且不与同一秒里已有的记录并列。

    3.8.4 只修了「从外部库导入」一条路（`routes/extlib_import._stamp_added`），**扫描发现
    新作品**这条路仍在用裸 `int(time.time())`——一次搬进 5 部，5 行 added_at 全落在
    同一秒，「最近入库」只能退化成名称补位（3.9.7 报障「排序怎么又乱了」）。
    两条路现在共用这一处；批量调用方自己对返回值 +1 递增（见本文件的 `seq`）。
    """
    now = int(time.time())
    top = c.execute("SELECT MAX(added_at) FROM works WHERE added_at >= ?", (now,)).fetchone()[0]
    return max(now, int(top or 0) + 1) if top else now


def _scan_sync_works(c, wanted, seen, touched=None):
    """扫描阶段二：works 行只写差异（新行 INSERT；旧行逐字段比对后按需 UPDATE）。

    返回 fts_dirty（需要重建 FTS 行的 key 集合）。
    `touched`（可选 list）：本次**新入库或内容变了**（mtime 变）的作品路径，
    交给调用方排队做水印检测——3.9.9 起"入库即检测"的两个入口之一在这里。
    """
    existing = _existing_works(c, seen)
    seen_set = set(seen)                 # 认领判据要用：本轮扫描结果里的 key 不算"孤儿"
    fts_dirty = set()
    # 本轮新作品的入库时刻起点：同一秒里已记过就顺延（与外部库导入同口径）。
    # 只在**真 INSERT** 时消耗一个号（seq += 1）——被认领/被 UPDATE 的行不该占号。
    seq = next_added_at(c)
    for key, gname, w, added, src in wanted:
        path = str(w.get("path") or "")
        mtime = int(float(w.get("mtime") or 0))
        fields = (gname, str(w.get("name") or ""), path, _archive_size(w, path), mtime,
                  int(w.get("pages") or 0), str(w.get("kind") or ""),
                  str(w.get("circle") or ""), str(w.get("bare") or ""))
        old, adopted = existing.get(key), False
        if old is None:
            # 新 key 先尝试认领既有行（换归属 / 连目录搬走），认不出才当新作品 INSERT。
            old, adopted = _adopt(c, key, path, str(w.get("name") or ""), seen_set, existing,
                                 circle=gname, size=_archive_size(w, path), mtime=mtime)
        if old is None:
            # 新作品：added_at 由本轮的顺延序列发号（`first_seen` 才是"此刻见到"；
            # 首建回填 `backfill` 抄的是文件 mtime，照原值写）。不这么写，一批新作品
            # 会全撞在同一秒 → 「最近入库」退化成名称补位（3.9.7 报障的排序乱）。
            if src == "first_seen":
                added, seq = seq, seq + 1
            c.execute("INSERT INTO works(key, group_name, name, path, size, mtime,"
                      " pages, kind, circle, bare, added_at, added_src)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (key,) + fields + (added, src))
            fts_dirty.add(key)
            _touch(touched, path)
        elif old != fields:
            # mtime 变了 → 内容变了 → 作废已缓存的 sha1（与旧版全量 UPDATE 语义一致）
            c.execute("UPDATE works SET group_name=?, name=?, path=?, size=?, mtime=?, pages=?,"
                      " kind=?, circle=?, bare=?,"
                      " sha1=CASE WHEN works.mtime=? THEN works.sha1 ELSE NULL END WHERE key=?",
                      fields + (mtime, key))
            fts_dirty.add(key)
            # 换源替换走的正是这一支：盘上包换了、mtime 变了 → 要重测水印。
            _touch(touched, path, old, mtime)
        if adopted:
            fts_dirty.add(key)      # key 变过 → FTS 行的 key 必须重建
            # 认领 = 首次进扫描视野（收件箱/下载落盘/连目录搬进来）→ 一律测一次
            _touch(touched, path)
    return fts_dirty


def _touch(touched, path, old=None, mtime=0):
    """这一行要不要排队重测水印：**新入库**，或**内容变了**（mtime 变）。

    只改归属/名字（mtime 没动）就不必重跑 OCR——检测看的是包里的图。
    `touched` 为 None（老调用方没传）时什么也不做。
    """
    if touched is None or not path:
        return
    if old is None or old[4] != mtime:
        touched.append(path)


def _existing_works(c, seen):
    """批量取本轮仍有效的 works 行（去掉 key 列，便于与 fields 直接比较）。"""
    existing = {}
    if not seen:
        return existing
    for chunk in meta._in_chunks(seen):
        q = ",".join("?" * len(chunk))
        for r in c.execute("SELECT key, group_name, name, path, size, mtime, pages,"
                           " kind, circle, bare FROM works WHERE key IN (%s)" % q, chunk):
            existing[r[0]] = r[1:]
    return existing


def _archive_size(w, path):
    """作品文件大小（读不到给 -1，与历史行为一致）。
    3.7.124 起只剩压缩包作品，原先"文件夹作品恒 -1"的分支已无对象。"""
    if not path:
        return -1
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def _merge_reading(c, key, old_key):
    """目标 key 上已经有一条阅读进度行时**先合并**，否则后面的 UPDATE 撞 `reading.key`
    UNIQUE 约束，整轮 `sync_scan` 抛 IntegrityError 回滚。

    触发条件（2026-10-31 实测）：同一份文件换过两次归属（合作社团的主社团变了、社团归并），
    第一次留在新 key、第二次又按旧 key 记录，两条进度行并存。后果不是"丢一条进度"，
    而是**整轮落库回滚**——扫描看上去正常完成，评分/进度/作者/标签一条都没写进 DB。
    合并口径：页数多的赢；同页取更晚那次阅读；读完标记取或（读过就是读过）。
    """
    new = c.execute("SELECT last_page, finished, last_read_at FROM reading WHERE key=?",
                    (key,)).fetchone()
    old = c.execute("SELECT last_page, finished, last_read_at FROM reading WHERE key=?",
                    (old_key,)).fetchone()
    if not new or not old:
        return
    page = max(int(new[0] or 0), int(old[0] or 0))
    finished = int(new[1] or 0) or int(old[1] or 0)
    at = max(int(new[2] or 0), int(old[2] or 0))
    c.execute("UPDATE reading SET last_page=?, finished=?, last_read_at=? WHERE key=?",
              (page, finished, at, key))
    c.execute("DELETE FROM reading WHERE key=?", (old_key,))


def _adopt(c, key, path, name, seen_keys, existing, circle="", size=0, mtime=0):
    """新 key 的认领：按 path（同一文件换了归属）→ 同名（连目录一起搬走）→ 同指纹（改名）。

    三条判据分开写在 `_adopt_work_path` / `_adopt_work_name` / `_adopt_work_fingerprint`
    里，这里只排序；认不出返回 (None, False) —— 调用方按"真新作品"INSERT。
    """
    old, adopted = (None, False)
    if path:
        old, adopted = _adopt_work_path(c, key, path, existing)
    if old is None:
        old, adopted = _adopt_work_name(c, key, name, seen_keys, existing)
    if old is None:
        old, adopted = _adopt_work_fingerprint(c, key, circle, size, mtime, seen_keys, existing)
    return old, adopted


def _adopt_work_path(c, key, path, existing):
    """同一物理文件此前挂在别的 key 下（圈子归并导致 key 变化、path 不变）。

    直接 INSERT 会撞 works.path UNIQUE 令整轮事务回滚，故把整行连同派生事实表
    迁到新 key。返回 (新行|None, 是否发生了迁移)。

    **匹配用 `COLLATE NOCASE`**（3.9.8，用户报「源文件替换不能被算入入库排序」）：
    Windows 的文件系统大小写不敏感，但 SQLite 的 `path = ?` 是**区分**大小写的。
    换源替换后包名若只差大小写（实测 `[BLVEFO9 ...]` → `[blvefo9 ...]`、
    `(C107)` → `(c107)`、`@MTコミック` → `@mtコミック`，5 部一批），认领就落空，
    于是当"新作品"INSERT → `added_at` 变成替换那一刻 → **那个社团被顶到
    「最近入库」最前面**。文件根本没动过，只是名字的大小写写法变了。
    """
    other = c.execute("SELECT key FROM works WHERE path=? COLLATE NOCASE", (path,)).fetchone()
    if not other or other[0] == key:
        return None, False
    return _move_work_row(c, key, other[0], existing)


def _adopt_work_name(c, key, name, seen_keys, existing):
    """同一部作品**连目录一起搬走**时的兜底认领（path 也变了，上面那条管不到）。

    事故（2026-11-11 用户报障「N7747 社团突然跑到序列顶端」）：作品原本在 `ますく堂` 目录，
    归位到合作社团目录 `N7747,ますく堂` 后 key 与 path 同时变化 —— 旧行既没被 UPDATE
    也没被认领，于是 INSERT 出一行"新作品"，`added_at` 被盖成扫描那一刻，社团在
    「最近入库」里直接顶到最前（实测文件 mtime 仍是 9-06，入库时间却成了 11-11 19:16）。

    判据三条同时成立才认领（宁可漏认，也不把两部同名作品并成一部）：
      1. 存在同名、不同 key 的行；
      2. 那行的文件**已经不在磁盘上**（是搬走了，不是并存的副本）；
      3. 候选唯一，且不在本轮扫描结果里（否则它自己会被正常处理）。
    """
    if not name:
        return None, False
    cands = [r[0] for r in c.execute("SELECT key, path FROM works WHERE name=?", (name,))
             if r[0] not in seen_keys and r[0] != key and not (r[1] and os.path.exists(r[1]))]
    if len(cands) != 1:
        return None, False
    return _move_work_row(c, key, cands[0], existing)


def _adopt_work_fingerprint(c, key, circle, size, mtime, seen_keys, existing):
    """**改名**时的兜底认领（key、name、path 全变了，上面两条都认不出）。

    改名不该让社团在「最近入库」里往上跳：用户 2026-10 报障「把作品重新命名之后，
    那个社团突然跑到最前面」。事件表上线后这条更明显 —— 认不出就等于"旧作品消失、
    新作品出现"，`arrivals` 立刻多出一条"今天入库"的事实。

    判据（宁可漏认，也不把两部作品并成一部）：
      1. 同一社团内存在 size 与 mtime（秒）完全一致的行；
      2. 那行的文件**已经不在磁盘上**（是改名，不是并存的另一份）；
      3. 候选唯一，且不在本轮扫描结果里。
    文件内改名（zip 里换一个文件名）也会命中这条：size/mtime 不变即同一份内容。
    """
    if not circle or not size or not mtime:
        return None, False
    cands = [r[0] for r in c.execute(
        "SELECT key, path FROM works WHERE group_name=? AND size=? AND mtime=?",
        (circle, size, mtime))
        if r[0] not in seen_keys and r[0] != key and not (r[1] and os.path.exists(r[1]))]
    if len(cands) != 1:
        return None, False
    return _move_work_row(c, key, cands[0], existing)


def _move_work_row(c, key, old_key, existing):
    """把整行连同派生事实表（阅读进度/收藏/评分/作者/标签/FTS）迁到新 key。

    `added_at` 留在原行不动 —— 它记的是"这部作品什么时候进的库"，与它后来被搬到哪个
    目录无关（搬目录不该让社团上浮）。返回 (新行字段|None, 是否发生了迁移)。
    """
    _merge_reading(c, key, old_key)      # 两边都有进度行时先合并（见该函数）
    for table in ("works", "work_authors", "work_tags", "reading", "ratings",
                  "favorites", "works_fts"):
        c.execute("UPDATE %s SET key=? WHERE key=?" % table, (key, old_key))
    # 入库事件跟着作品走（arrivals 主键是 (circle, work)，列名不叫 key）：认领成功后旧 key
    # 的事件必须换成新 key，否则"旧作品消失、新作品出现"会在事件表里留下一条假入库。
    c.execute("UPDATE OR IGNORE arrivals SET work=? WHERE work=?", (key, old_key))
    c.execute("DELETE FROM arrivals WHERE work=?", (old_key,))
    existing.pop(old_key, None)
    row = c.execute("SELECT key, group_name, name, path, size, mtime, pages,"
                    " kind, circle, bare FROM works WHERE key=?", (key,)).fetchone()
    return (row[1:] if row else None), True


def rename_work_path(old_path, new_path):
    """替换后作品改了文件名：把 works 行连同派生表整行迁到新 key。

    外部库作品**不在** works 表里（那套库只扫盘、入库是另一个动作），所以绝大多数
    情况这里是空操作。写它是为了让"主库作品也走换源"这条路成立：不迁的话，下一次
    扫描会看到"旧 path 没了、新 path 出现"，于是把这部当**新作品**入库——入库时间被
    重置、阅读进度/收藏/标签全丢（3.9.8 踩过一次同类的：只差大小写的改名认领失败）。

    返回新 key；表里没有这部返回 ""。
    """
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT key, group_name FROM works WHERE path = ? COLLATE NOCASE",
                        (old_path,)).fetchone()
        if not row:
            return ""
        old_key, gname = str(row[0]), str(row[1])
        name_new = os.path.splitext(os.path.basename(new_path))[0]
        new_key = "%s/%s" % (gname, name_new)
        if new_key == old_key:
            c.execute("UPDATE works SET path=? WHERE key=?", (new_path, old_key))
        else:
            c.execute("UPDATE works SET name=?, path=? WHERE key=?",
                      (name_new, new_path, old_key))
            _move_work_row(c, new_key, old_key, {})       # 派生表跟着搬（含 arrivals 事件）
        c.commit()
        return new_key


def _scan_sync_derived(c, wanted, seen, fts_dirty):
    """扫描阶段三：work_authors / work_tags 只写差异；fts_dirty 就地更新。"""
    have_authors, have_tags = _existing_derived(c, seen)
    for key, gname, w, _added, _src in wanted:
        _sync_authors(c, key, w, have_authors, fts_dirty)
        _sync_tags(c, key, w, have_tags, fts_dirty)


def _existing_derived(c, seen):
    """批量取既有作者/标签行（按 key 分组成 set）。"""
    have_authors, have_tags = {}, {}
    if not seen:
        return have_authors, have_tags
    for chunk in meta._in_chunks(seen):
        q = ",".join("?" * len(chunk))
        for k, a in c.execute("SELECT key, author FROM work_authors"
                              " WHERE key IN (%s)" % q, chunk):
            have_authors.setdefault(k, set()).add(a)
        for k, t, n in c.execute("SELECT key, type, name FROM work_tags"
                                 " WHERE key IN (%s)" % q, chunk):
            have_tags.setdefault(k, set()).add((t, n))
    return have_authors, have_tags


def _sync_authors(c, key, w, have_authors, fts_dirty):
    """作者行对账：删多、按列表序补缺（rowid 序即展示序）。"""
    authors = w.get("personals")
    if authors is None:
        authors = [w.get("personal")] if w.get("personal") else []
    authors_norm = list(dict.fromkeys(str(x) for x in authors if str(x)))
    want_a = set(authors_norm)
    have_a = have_authors.get(key, set())
    if want_a == have_a:
        return
    for a in have_a - want_a:
        c.execute("DELETE FROM work_authors WHERE key=? AND author=?", (key, a))
    for a in authors_norm:
        if a in want_a - have_a:
            c.execute("INSERT OR IGNORE INTO work_authors(key, author) VALUES(?,?)", (key, a))
    fts_dirty.add(key)


def _sync_tags(c, key, w, have_tags, fts_dirty):
    """标签行对账：解析产出 ∪ 用户手动 original（折叠到正名后），删多补缺。"""
    tags_norm = list(dict.fromkeys((str(t), str(n)) for t, n in (w.get("tags") or [])
                                   if str(t) and str(n)))
    # 手动「添加原作」写进的 original 标签是用户附加事实（见 originals_add），
    # 重扫不得删除；解析器产出的 original 本就在 tags_norm 内，殊路同归不冲突。
    #
    # 用户报障（"改名之后旧分区依旧复活"）：此前把**所有**既有 original 行
    # 无条件放行，于是分区改名留下的旧名标签永远不会消失；而 old 通常还在内置名单里，
    # 解析器继续产出旧名，旧分区就常驻列表。更糟的是同一作品同时挂新旧两行，
    # 两个分区各算一部（实测 95 + 94）。
    # 修法：既有 original 行先按**别名链折叠到正名**再对账——别名链外的 manual
    # 标签原样保留（用户附加事实语义不变），别名链上的旧行被折成正名并去重。
    have_t = have_tags.get(key, set())
    manual_orig = {(t, meta._fold_original(n)) for t, n in have_t if t == "original"}
    want_t = set(tags_norm) | manual_orig
    if want_t == have_t:
        return
    for row in have_t - want_t:
        c.execute("DELETE FROM work_tags WHERE key=? AND type=? AND name=?", (key,) + row)
    # 遍历 want_t - have_t（而不是 tags_norm）：折叠后的 manual 正名可能不在解析产出里，
    # 也要补插，否则作品会被"折掉旧标签却没写新标签"。
    for row in want_t - have_t:
        c.execute("INSERT OR IGNORE INTO work_tags(key, type, name) VALUES(?,?,?)", (key,) + row)
    fts_dirty.add(key)


def _scan_prune(c, seen):
    """扫描阶段四：删除兜底闸门 + 派生表修剪。返回 removed（被删除的 key 列表）。

    骤减闸门：本次扫描相对库中现有记录骤减（库里 ≥50 条而本次不足其 10%、
    且少于 20 条）→ 判定为异常扫描（文库根临时不可见/外接盘掉线/扫描被中断/跨线程拿错库…），
    **只 upsert 不删**。正常删作品是逐步发生的，永远不会一轮掉九成；而「整表清空」一旦
    发生就是不可逆事故（2026-10-13 实测把 works 2263 行删到 1 行）。代价只是暂留若干
    幽灵行，下一轮正常扫描即清理。用户附加事实表绝不动。
    """
    existing_total = c.execute("SELECT count(*) FROM works").fetchone()[0]
    prune = not (existing_total >= 50 and len(seen) < max(20, existing_total // 10))
    if not prune:
        logging.getLogger("meta_store").warning(
            "sync_scan 拒绝派生表修剪：库中 %d 行，本次扫描仅 %d 行（疑似异常扫描，只更新不删）",
            existing_total, len(seen))

    # 派生表修剪：扫描里已消失的作品行删除（用户附加事实表绝不动）
    removed = []
    if prune:
        c.execute("CREATE TEMP TABLE IF NOT EXISTS _seen(key TEXT PRIMARY KEY)")
        c.execute("DELETE FROM _seen")
        c.executemany("INSERT OR IGNORE INTO _seen(key) VALUES(?)", [(k,) for k in seen])
        removed = [r[0] for r in c.execute(
            "SELECT key FROM works WHERE key NOT IN (SELECT key FROM _seen)")]
        c.execute("DELETE FROM works WHERE key NOT IN (SELECT key FROM _seen)")
        c.execute("DELETE FROM work_authors WHERE key NOT IN (SELECT key FROM _seen)")
        c.execute("DELETE FROM work_tags WHERE key NOT IN (SELECT key FROM _seen)")
        c.execute("DROP TABLE IF EXISTS _seen")
    return removed


def _scan_fts(c, seen, fts_dirty):
    """扫描阶段五：FTS 增量更新（3.3.0）。只重建变化 key；大比例变更（首填/词条库变化/
    清空）仍走全量重建，避免逐 key 扫 FTS 的 O(n²) 退化。"""
    if len(fts_dirty) > max(len(seen) // 2, 64):
        meta._fts_rebuild(c)
    elif fts_dirty:
        for k in fts_dirty:
            c.execute("DELETE FROM works_fts WHERE key=?", (k,))
        for chunk in meta._in_chunks(sorted(fts_dirty)):
            q = ",".join("?" * len(chunk))
            c.execute("INSERT INTO works_fts(key, title, authors, tags, circle)"
                      " SELECT w.key, w.name,"
                      " IFNULL((SELECT GROUP_CONCAT(a.author,' ') FROM work_authors a WHERE a.key=w.key),''),"
                      " IFNULL((SELECT GROUP_CONCAT(t.name,' ') FROM work_tags t WHERE t.key=w.key),''),"
                      " IFNULL(w.group_name,'')"
                      " FROM works w WHERE w.key IN (%s)" % q, chunk)


def _repair_missing_added_at(c):
    """修补 `added_at <= 0` 的作品行，返回修补条数。

    为什么单列一个阶段：`added_at` 是**排序键**（网页/APP/画师页/原作页全按它排
    "新→旧"），但它的写入方不止 `sync_scan` 一处——`inbox_db.work_register_sha1`
    （导入即时登记）、历史版本的首建回填（mtime 与社团时间都读不到时会算出 0）、
    外部库导入都写过 `works` 行。占位行一旦建立，扫描按 path/key 认领到既有行后
    **有意不更新** added_at（那是"首次见到"的章，见 `_collect_group_works`），
    于是 0 会永久留存：2026-11-11 体检实测 37 部（10-17/10-18 那批导入）如此，
    网页上它们全部沉到列表末尾，其中 6 个社团只有这一批作品 → 整社"最近入库"
    完全没有见证。回填口径只能取文件 mtime（唯一的历史近似），mtime 也缺失才用
    当前时刻；幂等，正常情况下一条 UPDATE 命中 0 行。
    """
    rows = c.execute("SELECT key, mtime FROM works WHERE IFNULL(added_at, 0) <= 0").fetchall()
    if not rows:
        return 0
    now = int(time.time())
    # 补的时间是从文件 mtime 抄来的（或干脆是 now），**不是**"首次见到的时刻"：
    # 来源必须记成 backfill，否则下游会把它当成有独立见证的入库时间用
    # （`services/group_order._arrival_seed` 就是这么分岔的）。
    c.executemany("UPDATE works SET added_at=?, added_src=? WHERE key=?",
                  [((int(m or 0) or now), "backfill" if m else "first_seen", k)
                   for k, m in rows])
    logging.getLogger("djc").warning("修补 added_at：%d 部作品缺入库时间，已按 mtime 回填",
                                     len(rows))
    return len(rows)


def _scan_sync_arrivals(c):
    """把入库事实镜像进事件表 `arrivals`，返回影响行数（0 = 本轮没有新事实）。

    为什么单列一个阶段，而不是在 `_scan_sync_works` 的循环里顺手写：作品的写入方有
    四处（扫描、收件箱登记、外部库导入、派生表恢复），逐条写必然漏一处，漏掉的那批
    作品所在的社团就**永远拿不到入库事件**，位置冻在旧值上。这里以 `works` 为唯一
    事实源整体对齐一次（真库约 2400 行，单条语句、毫秒级），谁写的行都能覆盖到。

    `DO UPDATE SET at=MIN(arrivals.at, excluded.at)`：事件只允许往**更早**修正。
    补历史 added_at（`_repair_missing_added_at`、`scripts/repair_added_at.py`）把作品
    时间改早时，事件跟着变早；而同一部作品后来被重扫/改名，`added_at` 本身不变，
    所以**洗版、改名都不会把社团顶上去**——这正是原先靠"作品数有没有上涨"猜的那条规则，
    现在由事实直接给出。

    事件**永不删除**：作品删掉之后，社团不该因此沉下去（用户明确要求"删作品别乱动排序"）。
    """
    cur = c.execute(
        "INSERT INTO arrivals(circle, work, at, src)"
        " SELECT group_name, key, added_at, IFNULL(added_src, 'backfill')"
        "   FROM works"
        "  WHERE IFNULL(group_name, '') <> '' AND IFNULL(added_at, 0) > 0"
        " ON CONFLICT(circle, work) DO UPDATE SET"
        # 时间只往更早修正（补历史 added_at 时事件跟着变早）；**来源要跟着一起改**，
        # 否则事件描述的是"更早那次"、src 却还留着原先那次的，读侧就会拿错的依据去
        # 决定要不要用分区成立时间兜底（test_added_src_decides_not_the_shape 的 B 案）。
        # 条件是 `<=` 而不是 `<`：时间相同也得以 works 那一行为准——首建回填把 added_at
        # 写成 mtime 之后，事件与事实可能秒数相同、来源却是 backfill，读侧会误判成
        # "没有独立见证"而拿分区成立时间顶掉真实入库时间（test_group_sort 的 asc 反序）。
        "   src=CASE WHEN excluded.at <= arrivals.at THEN excluded.src ELSE arrivals.src END,"
        "   at=MIN(arrivals.at, excluded.at)")
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


def _submit_watermark(paths):
    """把待检测的包交给水印队列（**局部导入**：cv2/onnx 只在真要检测时才加载，
    不能让每次扫描都背一份 300MB 的运行时）。失败只记日志，绝不影响扫描本身。"""
    if not paths:
        return
    try:
        from services import watermark
        watermark.submit(paths, "scan")
    except Exception:                                  # noqa: BLE001
        logging.getLogger("djc").exception("水印检测入队失败（%d 部）：卡片不会挂角标",
                                           len(paths))


def sync_scan(groups):
    """groups = build_group 产物列表。每次扫描后调用：
    upsert works/work_authors/work_tags + circles 登记 + FTS 增量更新 + 派生表修剪。
    3.3.0 起增量化：与库中现状逐字段比对，只写有变化的行、只重建变化 key 的 FTS 行
    （此前每轮扫描全量 DELETE/INSERT 派生表并全量重建 FTS，任何一次改名/导入都伴随
    上万条无谓写入）。首次回填（meta_kv.backfill_done 未打标）时 added_at 取历史值：
    文件 mtime，缺失则退回社团「最近入库」时间；此后新作品 added_at = 首次见到时刻。

    原 183 行 / 圈复杂度 67 的单体（历史事故重灾区）拆成五个具名阶段，
    本函数只负责编排顺序与事务边界，各阶段逻辑逐行等价。
    """
    with meta._LOCK:
        c = meta._connect()
        initial = meta._kv_get(c, "backfill_done") != "1"
        seen, wanted = _scan_collect(c, groups, initial)
        touched = []                     # 新入库 / 内容变了的包 → 排队做水印检测（3.9.9）
        fts_dirty = _scan_sync_works(c, wanted, seen, touched)
        _scan_sync_derived(c, wanted, seen, fts_dirty)
        fts_dirty.update(_scan_prune(c, seen))
        _repair_missing_added_at(c)      # 兜底：任何写入方留下的 added_at=0 都补回来
        _scan_sync_arrivals(c)           # 入库事实 → 事件表（社团「最近入库」的派生依据）
        _scan_fts(c, seen, fts_dirty)
        c.commit()
        if initial:
            meta._kv_set(c, "backfill_done", "1")
            c.commit()
    _submit_watermark(touched)
