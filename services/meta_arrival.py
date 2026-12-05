# -*- coding: utf-8 -*-
"""services/meta_arrival.py —— 入库时间读取（从 meta_store 拆出）。

`meta_store.py` 有效代码已顶到 400 行预算（拆出前 405 行），而"作品什么时候进的库"
这一条支线自洽且被两处共用：

  * `works_added_at()`  全库 (key, added_at) —— 扫描后回填 state.lib 的作品字典，
    分区内"新→旧"排序用它（文件 mtime 会被删首页图之类的重写操作推进，added_at 不会）；
  * `group_last_added(group)` 某归档目录最新一部作品的入库时间 —— 社团「最近入库」
    排序的初始化基准（修的那个 bug 就靠它：目录创建时间不能代表入库时间）。

调用方式不变：`meta.works_added_at()` / `meta.group_last_added(...)` 由 meta_store 的
PEP 562 `__getattr__` 惰性转发到这里；连接仍由 `meta._connect()` 提供，
`monkeypatch.setattr(meta_store, "DB_PATH", ...)` 依然生效。
"""
import meta_store as meta


def works_added_at():
    """全部作品的 (key, added_at, added_src, path)（供 _do_scan 回填 state.lib）。

    分区内"新→旧"排序以此为准——文件 mtime 会被删首页图等重写操作推进（作品错误
    顶到"最新"），added_at 首次见到后不再变化（db_sync 的 UPDATE 不写 added_at）。

    3.8.1：连来源与 path 一起取回。path 是**兜底匹配置信链上的第一环**——作品身份
    由 `(社团目录 + 名字)` 拼成的 key 描述，社团改名/合作作品换归属时 key 就变了，
    只按 key 查会让"明明在库里"的作品查不到、`added_at` 回落到 0（实测 14 部）。

    3.8.1：连来源一起取回。`added_src` 是"这个时间从哪来"的事实（first_seen=扫描时盖章 /
    backfill=抄自文件 mtime），客户端不再拿它做排序判断，但 `/api/circle` 会带出去，
    体检与排障时能一眼看出"这个入库时间是猜的"。"""
    with meta._LOCK:
        c = meta._connect()
        return c.execute(
            "SELECT key, added_at, IFNULL(added_src,'backfill'), path FROM works WHERE added_at > 0"
        ).fetchall()


def group_last_added(group_name):
    """某个归档目录里**最新一部作品**的入库时间（秒，没有记录返回 0）。

    社团「最近入库」排序的初始化基准。之前的基准是目录创建时间，
    往里导入新作品并不会推进它，于是「最近入库」与「创建时间」排出来一模一样
    （实测 742/742 个社团两值相等）；added_at 是 db_sync 首次见到该作品时盖的章，
    重写内容/洗版都不推进，才是"作品什么时候进的库"的权威记录。
    单条查询在真库上约 0.07ms（742 个社团全量首扫约 55ms）。"""
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT MAX(added_at) FROM works WHERE group_name=?",
                        (group_name,)).fetchone()
        return int(row[0] or 0) if row else 0


def library_baseline():
    """整库的"建立基线"：所有分区里最早的 `created_at`（秒；没有记录返回 0）。

    用来判断某个分区是不是**后来才出现**的。`circles.created_at` 是"这个目录第一次被
    扫到"的时间，可它有两种来历：

      * 整库第一次建立/整树复制时批量写入 → 全库几百个分区挤在同一天（真库实测
        738 个分区只落在 33 个自然日里），此时它**不能**代表"最近入库"，拿它兜底
        会把几百个社团压成同一个值，排序退化成名称序（2026-10-27「742/742 同序」）；
      * 后来单独新增/导入一个分区 → 明显晚于基线，这才是"这个分区是新的"的真证据。

    所以兜底只在 `born > 基线 + 1 天` 时生效（见 `group_order._arrival_seed`）。
    """
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT MIN(created_at) FROM circles WHERE created_at > 0").fetchone()
    return int(row[0] or 0) if row else 0


def born_batch_size(born):
    """和该分区**同一天登记**（±1 天）的分区有几个 —— 批量导入/整树复制的指纹。

    真库实测的"同一天登记"分布：288 / 238 / 94 / 38 / 16 / 11 / 5 / 5 / 3 / 3 / 3 …
    也就是说建立时间绝大多数来自几次**整批登记**，只有少数是手工一个个新建的分区。
    这个数用来区分"这个分区的成立时间算不算一次真实的入库事件"（见
    `group_order._born_is_late`）：整批登记里的一员不算，孤零零新建的才算。
    """
    if born <= 0:
        return 0
    with meta._LOCK:
        c = meta._connect()
        row = c.execute("SELECT COUNT(*) FROM circles WHERE created_at >= ? AND created_at <= ?",
                        (int(born) - 86400, int(born) + 86400)).fetchone()
    return int(row[0] or 0) if row else 0


def group_seed(group_name):
    """「最近入库」要用的证据：事件表 `arrivals` 里该社团的 MAX(at) / 它的来源 / 分区首次登记时间。

    2026-11-12 起基准来自**事件表**（`meta.arrival_last`），不再从 `works` 现算：
    作品被删之后 `MAX(works.added_at)` 会掉下来，社团无故下沉；事件表是一份只增不删的
    日志，删作品不影响它（用户明确要求"删作品别乱动排序"）。作品名下的 `added_at`
    仍然是事件的来源，`_scan_sync_arrivals` 每次扫描把它镜像进来。

    `src` 是**事实**（2026-11-11 起才有）：`first_seen` = 扫描时盖的章，说明"什么时候
    进的库"；`backfill` = 首建库回填时抄的文件 mtime，只说明"文件内容是什么时候生成的"。
    此前这里靠 `added_at == mtime` 两个数相等来反推，那是猜测——回填的形状会变
    （同一个 added_at 后来被别的流程改写过就再也对不上），猜错的代价是整库"最近入库"
    的基准错位。

    为什么要区分：`added_at` 在**首建库回填**时是直接抄文件 mtime 的
    （`services/db_sync._collect_group_works` 的 `initial` 分支），这时它说明不了
    "什么时候进的库"。实测 2026-10-29 用户报障的三个新分区：

    | 分区 | 分区首次登记 | added_at | 文件 mtime |
    |---|---|---|---|
    | あるるも | 10-29 14:20 | 10-22 13:18 | 10-22 13:18 |
    | 漫画喫茶瀬戸 | 10-29 01:00 | 10-22 12:44 | 10-22 12:44 |
    | スミヅミ | 10-29 00:45 | 10-22 12:42 | 10-22 12:42 |

    这三行就是 `backfill` 形状；拿 `circles.created_at`（分区第一次被扫描到的时间，
    `INSERT OR IGNORE` 只写一次、复制文库也不会被改写）兜底后，它们才排在 10-25 的
    WASABI 之后而不是 10-22。
    """
    last = meta.arrival_last(group_name)
    with meta._LOCK:
        c = meta._connect()
        cir = c.execute("SELECT created_at FROM circles WHERE name=?", (group_name,)).fetchone()
    return {
        "added": int(last["at"] or 0),
        # 老库补事件之前/并发写入方绕过镜像时可能没有来源 → 当 backfill：
        # 宁可多用一次 born 兜底，也不要把抄来的 mtime 当入库时间。
        "src": str(last.get("src") or "backfill"),
        "born": int(cir[0] or 0) if cir else 0,
    }


def author_work_count(author):
    """某画师名下有**几部**作品（work_authors 实时计数，）。

    用途是给"词条救援"降噪：孤词条回头认库内画师时，候选至少要有 2 部独立历史——
    只有一条记录的"画师"往往正是上一次误判的产物，认了它等于把错误复制一遍。
    不放进内存词条库：那是启动时的快照，误判写进 work_authors 后快照会把它当成
    真画师，形成闭环。
    """
    try:
        with meta._LOCK:
            c = meta._connect()
            return int(c.execute("SELECT COUNT(*) FROM work_authors WHERE author=?",
                                 (str(author or ""),)).fetchone()[0])
    except Exception:                                   # noqa: BLE001
        return 0
