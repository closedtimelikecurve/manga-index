# -*- coding: utf-8 -*-
"""services/group_order.py —— 社团「最近入库」记账与排序（从 scan.py 拆出）。

为什么单独成模块：`services/scan.py` 有效代码已顶到 400 行预算（拆出前 419 行），
而这里四件事彼此自洽、且与"扫描文件系统"不是一回事——它们只管**排序语义**：

  * `_group_arrival`  维护每个社团的"最近入库"时间（只有新增作品才前进）；
  * `_arrival_seed`   初始化基准：DB 里的 `works.added_at`，不是目录创建时间；
  * `_groups_prune`   社团消失后清掉它的记录，别留垃圾状态；
  * `sort_groups`     `/api/library?sort=&order=` 的服务端排序（与前端同一套语义）。

历史教训（2026-10-27 用户报障"最近入库的排序绝对出问题了"）：旧实现用**目录创建时间**
做初始化基准，而导入新作品根本不推进目录 ctime，结果 742/742 个社团的 updatedAt 恒等于
createdAt，「最近入库」与「创建时间」排出来一模一样。现在基准取 DB 的 added_at。
"""
import time


def group_arrival(name, works, created, content_mtime, commit=True, real_dir=True):
    """「最近入库」时间 —— 由入库事实**派生**，不再是累加器。

    2026-11-12 起语义彻底变了：以前这是一本有状态的账（library_index.json 里
    `{社团: {"n": 作品数, "at": 时间}}`），规则是"作品数涨了才推进 at，否则原样沿用"。
    那套启发式有三个漏口，实测都踩过：
      * 作品**改名/换归属**（key 变、数量不变）→ 新时间进不来；
      * 账里的 `n` 与真实作品数一旦对不上（历史脏状态），从此再也判不出"新增"；
      * 补了历史 `added_at` 之后账本不会自己追上 —— 2026-11-11 体检实测 5 个社团
        落后 25~47 天（OrangeMaru、K.Y.HIRO、GSUS、23.4ド、風味本舖）。

    现在账本只做**镜像/兼容**（旧索引文件仍能读），真值来自 DB 事件表 `arrivals`：
    `updated_at = MAX(arrivals.at)`，`services/db_sync._scan_sync_arrivals` 在每轮
    扫描后把 `works.added_at` 镜像进去，事件只增不删。于是三条规则都由事实直接保证：
    洗版不前进（不改 added_at → 没有新事件）、删作品不后退（事件不动 → MAX 不变）、
    新作品必上浮（新事件 = 首次见到的时刻）。

    记录仍写回 `library_index.json` 的 "groups"，但那是**派生值**，随时可以由 DB 重算
    （抬高 `ARRIVAL_VERSION` 会清掉它）。

    `commit=False` = 只算出值、不写镜像：扫描阶段（build_group）用它，那时 `sync_scan`
    还没跑，本轮新入库的作品在 DB 事件表里还没有记录。

    `real_dir` = 这是不是一个**真实的归档目录**（不是根目录散包拼出来的虚拟社团）。
    只有真实目录才谈得上"分区成立时间"——散包的 `created_at` 取的是作品文件 ctime，
    拿它兜底等于又退回"内容时间"，正是 修掉的病。
    """
    import app
    at, _born_used = _arrival_seed(name, created, content_mtime, works, real_dir)
    # 整秒：`born`（分区登记时间）带亚秒小数，而 `sort_groups` 的键是 `int(round(...))`。
    # 不取整的话，下发的 updatedAt 会比排序用的数多一点，客户端看到"编辑序不单调"
    # （真库 SAKURAYA 曾比前一项大 0.2 秒却排在后面）。
    at = int(round(float(at or 0.0)))
    if commit:
        with app.INDEX_LOCK:
            bucket = app.state.index.setdefault("groups", {})
            bucket[name] = {"n": len(works), "at": at}
    return at


def _arrival_seed(name, created, content_mtime, works=(), real_dir=True):
    """「最近入库」时间的下限（索引里还没有这个社团时就是全部依据）。

    **首选 DB 事件表 `arrivals` 里该社团的 MAX(at)**（入库事件，只增不删，所以
    删掉作品不会让社团沉下去）。事件由 `services/db_sync._scan_sync_arrivals` 从
    `works.added_at` 镜像而来——那是"作品什么时候进的库"唯一的权威记录。

    查 DB 要用**真实归档名**（DB 的 arrivals.circle 是目录名），而 `name`
    是词条归一后的社团名——归并出来的虚拟社团两者不同，只用 name 查永远落空。
    所以把作品上记的 `_group` 一并拿来查，取最大值。

    `added_at` 是否可信由 **`added_src`** 判定（`first_seen` = 扫描盖的章，可信；
    `backfill` = 抄的文件 mtime，只说明内容生成时间）。2026-11-11 之前这里靠
    `added_at == mtime` 两个数相等来反推——那是猜测，同一个值被别的流程改写过就猜错。

    返回 `(时间, born_used)`：`born_used=True` 表示这个值**被"分区首次登记时间"推后过**
    （即事件里的时间只是回填抄写的文件时间，而分区其实是后来才成立的）。
    """
    import app
    names = {name}
    for w in works:
        g = w.get("_group")
        if g:
            names.add(g)
    best, best_src, born = 0, "backfill", 0
    for g in names:
        try:
            ev = app.meta.group_seed(g)
        except Exception:                       # DB 未建表/未同步：不阻断扫描
            app.log.exception("读取社团「最近入库」基准失败（DB）")
            continue
        if ev["added"] > best:
            best, best_src = ev["added"], ev.get("src") or "backfill"
        if ev["born"] > born:
            born = ev["born"]
    if best:
        # 扫描时盖的章：就是"什么时候进的库"，原样用。
        if best_src == "first_seen":
            return float(best), False
        # 抄来的 mtime：没有独立见证 → 用分区成立时间兜底。**只对真实目录**：
        # 散包虚拟社团的 created 本身就是作品文件 ctime，拿它兜底等于退回内容时间。
        #
        # 兜底还要看这个分区是不是**后来才出现的**（`library_baseline`）：整库首次建立
        # 或整树复制时，几百个分区的 created_at 是同一天批量写进去的，拿它兜底就会把
        # 它们压成同一个值、排序退化成名称序——正是 2026-10-27「742/742 同序」那次病。
        # 只有明显晚于基线的分区，成立时间才是"这个社团新出现"的证据。
        if real_dir and born > best and _born_is_late(born):
            return float(born), True
        return float(best), False
    return float(content_mtime or created or 0.0), False


def _born_is_late(born):
    """分区成立时间能不能当"这次入库"的证据。两个条件都要满足：

    1. `born` 明显晚于整库基线（+1 天）—— 整库首次建立/整树复制时，几百个分区
       在同一天被登记，那时成立的"分区"不代表任何一次入库；
    2. 同一天登记的分区**不超过 3 个** —— 真库实测的批量登记是 288/238/94/38/16/11 个，
       手工新建、单独导入的分区通常是 1~3 个。批量里的一员拿成立时间兜底，
       等于把几十个社团压成同一个值，排序退化成名称序（2026-10-27 那次病）。

    查不到基线（空库/DB 未就绪）时返回 True —— 保持旧行为，宁可多兜底一次。
    """
    import app
    try:
        base = app.meta.library_baseline()
        if base and born <= base + 86400:
            return False
        return app.meta.born_batch_size(born) <= 3
    except Exception:                       # DB 未建表/未同步：不阻断扫描
        app.log.exception("读取分区登记分布失败（DB）")
        return True


def groups_prune(names):
    """清理已消失社团的入库记录（目录被删/改名后不再占用状态）。"""
    import app
    with app.INDEX_LOCK:
        bucket = app.state.index.setdefault("groups", {})
        for k in [k for k in bucket if k not in names]:
            bucket.pop(k, None)


def sort_groups(groups, mode="updated", order="desc"):
    """社团排序：updated=最近**入库新作品**的时间（默认，只有作品数量增加才前进）/
    created=档案创建时间 / count=作品数量。
    默认由新到旧、由多到少（desc）；order="asc" 即倒序（由旧到新 / 由少到多）。

    **删掉 touched（最近更新）档**。它与 updated 只差"洗版算不算入库"，
    两档并排放在同一个排序条里，用户实际分不清哪个才是"我刚下载的排在前面"，
    明确要求彻底移除（前端档位、后端分支、文案一并吃掉；收到 touched 也按 updated 处理，
    旧前端缓存不会因此排错）。

    **删掉 size（文件大小）档**。用户明确要求"作品大小排序只需要在分区内部
    存在即可，社团排序不需要这个"——查重是逐部作品比体积，把整个社团按总字节排一遍
    没有任何使用场景。收到 size 也按 updated 处理（旧前端缓存不会因此排错）。

    名称升序作为补位：先按名称排一遍再稳定排序，所以同值时（含倒序）仍按名称升序，
    列表不会在刷新之间跳来跳去。

    补位键是 **(sortName, 原名)** 两段（3.8.2）：`sortName` 是两端口唯一口径，但归一后
    同名的两项（`ＡＢＣ` / `abc`）光比 `sortName` 分不出先后，得再比原名——网页
    `cmpStr(sortKeyOf) || cmpStr(name)`、APP `SortName.compare` 都是这两段，
    服务端若只用 `sortName`，同一秒并列时那两项的顺序就与两端相反。
    判据见 `tests/fixtures/sort_vectors.json`。

    时间档改为**按整秒比较**。原先补位只在时间戳完全相等时生效，可首扫同一批
    新社团的「最近入库」取 now()，彼此只差几微秒——等于永不相等，兜底形同虚设，
    顺序随扫描顺序抖（`test_corrupt_index_falls_back` 的顺序依赖就是这么暴露出来的）。
    取整后同一秒内按名称升序，同一份文库两次全量扫描得到同一个顺序。
    """
    import app
    if mode == "created":
        key = lambda g: int(round(g.get("created_at", 0.0)))
    elif mode == "count":
        key = lambda g: len(g["works"])
    else:
        key = lambda g: int(round(g.get("updated_at", g.get("cover_mtime", 0.0))))
    out = sorted(groups, key=lambda g: (app.sort_name(g["name"]), g["name"]))
    out.sort(key=key, reverse=(str(order).lower() != "asc"))
    return out