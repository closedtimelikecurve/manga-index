# -*- coding: utf-8 -*-
"""services/db_bootstrap.py —— 首启把 config 的三类旧配置搬进 DB（从 meta_store 拆出）。

一次性、幂等：`meta_kv.migrated_config_v1` 打标后不再执行；失败整轮回滚，下次 `_connect()` 重试。
为什么独立成文件：meta_store 已到行数上限（docs/architecture.md §8.1），
这块只被 `_connect()` 调用一次，是最安全的搬移单元。

`meta._migrate_config_once(c)` 仍是唯一入口（转发到 `migrate_config`）。
"""
import logging
import sqlite3
import time

import common
import meta_store as meta

log = logging.getLogger("meta_store")   # 与 meta_store 同源，方便按模块筛日志


def _migrate_config_once(c):
    """首启把 config 三键搬进 DB（一次性、幂等；失败整轮回滚，下次重试）。"""
    try:
        row = c.execute("SELECT v FROM meta_kv WHERE k='migrated_config_v1'").fetchone()
        if row and row[0] == "1":
            return
        cfg = common.CFG or {}
        now = int(time.time())
        _migrate_aliases(c, cfg)
        _migrate_dissolved(c, cfg)
        _migrate_artist_circles(c, cfg)
        c.execute("INSERT OR REPLACE INTO meta_kv(k, v) VALUES('migrated_config_v1','1')")
        c.execute("INSERT OR REPLACE INTO meta_kv(k, v) VALUES('migrated_at',?)", (str(now),))
        c.commit()
        meta._invalidate()
    except Exception:
        _safe_rollback(c)


def _safe_rollback(c):
    """回滚失败不覆盖原始异常：只记 debug（否则真正的迁移错误会被吞掉）。"""
    try:
        c.rollback()
    except Exception:
        log.debug("config→DB 迁移回滚失败", exc_info=True)


def _migrate_aliases(c, cfg):
    """author_aliases：旧正名 → 新正名（INSERT OR REPLACE，DB 权威）。"""
    for alias, canon in (cfg.get("author_aliases") or {}).items():
        a, cn = str(alias).strip(), str(canon).strip()
        if a and cn:
            c.execute("INSERT OR REPLACE INTO author_aliases(alias, canonical) VALUES(?,?)", (a, cn))


def _migrate_dissolved(c, cfg):
    """dissolved_circles → circles.dissolved=1。"""
    for name in (cfg.get("dissolved_circles") or []):
        n = str(name).strip()
        if n:
            c.execute("INSERT OR IGNORE INTO circles(name, dissolved) VALUES(?,1)", (n,))


def _migrate_artist_circles(c, cfg):
    """artist_circles：画师 → 所属社团（列表形态才收，非 list 的直接跳过）。"""
    for artist, cs in (cfg.get("artist_circles") or {}).items():
        if not isinstance(cs, list):
            continue
        for cname in cs:
            a, cn = str(artist).strip(), str(cname).strip()
            if a and cn:
                c.execute("INSERT OR IGNORE INTO artist_circles(author, circle) VALUES(?,?)", (a, cn))


def migrate_config(c):
    """对外的唯一入口（meta_store 转发到这里）。"""
    return _migrate_config_once(c)


# ---------------------------------------------------------------
# 列迁移（从 meta_store 搬来：同属"首启引导"，且那边已到行数上限）
# ---------------------------------------------------------------
def _has_sha1(c):
    return "sha1" in {r[1] for r in c.execute("PRAGMA table_info(works)")}


def _collect_works_columns(c):
    return {r[1] for r in c.execute("PRAGMA table_info(works)")}


# 列名 → 补列语句。新增列时**必须**登记在这里：`CREATE TABLE IF NOT EXISTS`
# 对既有库不补列，漏登记的结果是"新装的库一切正常、老库在很远的地方炸"
# （见 ensure_columns 的 docstring）。
_WORK_COLUMNS = (
    ("sha1", "ALTER TABLE works ADD COLUMN sha1 TEXT"),
    ("added_src", "ALTER TABLE works ADD COLUMN added_src TEXT"),
)

# 一次性回填 `added_src`：把 2026-11-11 之前靠"猜"的关系**写成数据**。
# 旧代码在多处用 `added_at == mtime` 判断"这条时间有没有独立见证"（首建库回填是把
# 文件 mtime 抄进 added_at 的），那是拿两个数相等当判据——猜测。现在它是一列事实：
#   * added_at != mtime  → 扫描时盖的章，说明"什么时候进的库"，可信 → first_seen
#   * added_at == mtime   → 抄自文件 mtime，只说明内容生成时间 → backfill
#   * added_at <= 0       → 根本没时间，任何含义都谈不上 → backfill
_ADDED_SRC_BACKFILL_SQL = """
UPDATE works SET added_src = CASE
    WHEN IFNULL(added_at, 0) <= 0 THEN 'backfill'
    WHEN IFNULL(mtime, 0) <> added_at THEN 'first_seen'
    ELSE 'backfill' END
WHERE added_src IS NULL
"""


def _migrate_added_src(c):
    """回填 added_src（幂等：只碰 `added_src IS NULL` 的行）。返回回填条数。

    **值回填失败不算致命**：读侧把 NULL 当 `backfill`（保守口径），最坏结果只是多用一次
    分区成立时间兜底；补列失败才是必炸（那是结构性缺失，见 ensure_columns）。
    """
    try:
        cur = c.execute(_ADDED_SRC_BACKFILL_SQL)
        n = int(getattr(cur, "rowcount", 0) or 0)
        # **0 行也必须提交**：UPDATE 一执行就开了写事务，不提交会把写锁一直攥在手里，
        # 别的连接（另一个进程、测试里的第二条连接）随后写库就是 `database is locked`。
        c.commit()
        if n:
            log.info("回填 works.added_src：%d 行（first_seen/backfill 由历史形状推定）", n)
        return n
    except sqlite3.Error as e:
        log.warning("回填 works.added_src 失败（读侧按 backfill 处理，不影响排序正确性）：%s", e)
        return 0


def ensure_columns(c):
    """既有 meta.db 的列迁移（`CREATE TABLE IF NOT EXISTS` 不会补旧表的列）。

    原来整段 `except Exception: pass` —— 库被锁（两个进程同时首启、备份或杀软
    短时占用）时 `ALTER TABLE` 失败，连接照样交出去，此后**任何读写 `sha1` 的地方**都会以
    「no such column: sha1」炸在很远的位置（一次扫描跑到一半、或某个面板请求），日志里一个字
    都没有。缺列是**必炸**状态，所以这里改成"补不上就别交连接"：记一条 CRITICAL 再抛出，
    让失败停在 `_connect()` 里，错误直接指向根因（表名 + 列名 + 原始 SQLite 错误）。
    """
    cols = _collect_works_columns(c)
    for name, sql in _WORK_COLUMNS:
        if name in cols:
            continue
        try:
            c.execute(sql)
            c.commit()
        except sqlite3.OperationalError as e:
            # 并发首启：另一个进程恰好把列加上了 —— 复查一次，真有就当成功
            if "duplicate column name" in str(e).lower() and name in _collect_works_columns(c):
                continue
            log.critical("meta.db 的 works 表缺 %s 列，且补列失败（此后所有读写该列的查询都会"
                         "失败）：%s", name, e)
            raise
    _migrate_added_src(c)
