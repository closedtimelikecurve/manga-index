# -*- coding: utf-8 -*-
"""scripts/check_sort_integrity.py —— 排序数据体检（**纯只读**，不触发扫描）。

为什么需要这个脚本：「排序总是出错」的根因不在比较器，而在**排序键的数据**——
`works.added_at`（首次入库）与 `library_index.json` 里按社团名记账的
`groups{name:{n,at}}`（最近入库）是两套会被扫描改写的状态。任何身份变动
（改名 / 合并 / 搬目录 / 别名归并 / 外部库触发重扫）都可能把它们写坏，而
**没有任何测试会红**——2,084 个测试钉的是函数，不是库里的数据。

本脚本把"排序对不对"变成可数的指标，逐项列出：

  作品级（added_at）
    W1 added_at <= 0          网页 core.js 用 `added_at || 0` → 这些作品**永远沉底**
    W2 added_at == mtime      回填形状（没有独立见证，`_arrival_seed` 会改用 born 兜底）
    W3 added_at 超范围        未来时间 / 早于 2000 年 → 必然顶到榜首或沉底
    W4 key 与身份不一致       key != group_name + "/" + name → `_stamp_added_at` 查不到
    W5 社团内秒级并列         批量入库同秒 → 顺序实际由名称比较器决定（两端口径不同）
    W6 索引缓存与 DB 不一致   缓存里的作品 key 与 DB 对不上（记账/回填会漏）

  社团级（最近入库记账）
    G1 created_at <= 0         born 不可用（改名/合并后 INSERT OR IGNORE 写成 0）
    G2 born 是"今天"但作品都早于它 → 整树复制/重建的形状，会把全库顶到今天
    G3 记账缺失               该社团在 circles 里但 groups 里没有 → 下轮重置为 seed
    G4 记账落后               at < DB 里该社团 max(added_at) → 新作品没能顶上来
    G5 at == created_at        历史病（2026-10-27 那次 742/742 同序的同类）
    G6 记账作品数偏小          n < DB 行数 → 记账没跟上（改名/合并不等扫描）
    G7 大面积并列              多少社团 at 完全相同 → 排序退化成名称序
    G8 幽灵记账                groups 里有、circles 表没有（改名遗留）
    G10 事件缺失               作品有 added_at 却没有 arrivals 事件（镜像没跑/漏写）
    G11 事件表为空             旧库还没迁移：`updated_at` 仍在读旧的 groups 记账

  排序结果（拿真实入库序当基准）
    T1 记账序 vs DB max(added_at) 序：Top-20 重合度 + 最大位次漂移

  其他排序面
    R1 reading.last_read_at <= 0（续读列表乱序）
    R2 works.size <= 0（「按文件大小」沉底）

退出码：0 = 无 P0（W1/W3/W4/W6/G4/G9/G10/G11 为 P0）；1 = 有 P0。便于挂进 CI。

    python scripts/check_sort_integrity.py                  # 体检当前库
    python scripts/check_sort_integrity.py --json           # 机器可读
    python scripts/check_sort_integrity.py --db X --no-mirror --json
        # 体检一份**只有 DB** 的临时库（CI / 测试）：跳过依赖 library_index.json
        # 记账镜像的项（G3/G4/G5/G6/G7/G8/T1/W6），其余照查。临时库若让 W6 去读
        # 生产库的快照，得到的是假告警，所以另有 --snapshot 可显式指定。
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

DB_PATH = os.path.join(APP_DIR, "meta.db")
INDEX_FILE = os.path.join(APP_DIR, "_state", "library_index.json")
SNAPSHOT_FILE = os.path.join(APP_DIR, "_state", "library_snapshot.json")
CFG_FILE = os.path.join(APP_DIR, "config.json")

# 严重到会直接让用户看到错序的项，命中任意一条即视为体检不通过
P0 = {
    "W1": "W1_added_at_missing",
    "W3": "W3_added_at_out_of_range",
    "W4": "W4_key_identity_mismatch",
    "G4": "G4_bookkeep_lagging",
    "G9": "G9_group_arrival_lost",
    "G10": "G10_arrival_missing",     # 3.8.3：事件表是「最近入库」的唯一依据，缺一条就是错序
    "G11": "G11_arrivals_empty",      # 3.8.3：整张事件表空 = 还在用旧记账（或镜像没跑）
    "W6": "W6_snapshot",
}


# ---------------------------------------------------------------
# 只读打开
# ---------------------------------------------------------------
def _open_db(path):
    """只读打开 meta.db。WAL 头不可读时退回复制一份再打开（仍不改原库）。

    运行中的面板常态持有 WAL；`mode=ro` 在 -shm 存在时可读，但设备/权限一变
    就可能报 "unable to open database file"。复制 db+wal+shm 到临时目录再打开，
    既拿得到最新已提交数据，也绝对写不到生产库。"""
    uri = "file:%s?mode=ro" % str(path).replace("\\", "/")
    try:
        c = sqlite3.connect(uri, uri=True)
        c.execute("SELECT count(*) FROM works").fetchone()
        return c, None
    except sqlite3.Error:
        pass
    tmp = tempfile.mkdtemp(prefix="sortchk_")
    dst = os.path.join(tmp, "meta.db")
    shutil.copy2(path, dst)
    for ext in ("-wal", "-shm"):
        if os.path.exists(path + ext):
            shutil.copy2(path + ext, dst + ext)
    c = sqlite3.connect(dst)
    return c, tmp


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _fmt(ts):
    try:
        ts = float(ts)
    except (TypeError, ValueError):
        return "—"
    if ts <= 0:
        return "0"
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


# ---------------------------------------------------------------
# 各项检查
# ---------------------------------------------------------------
def _num(v):
    """SQLite 值 → int（NULL / 字符串数字都收）。"""
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _key(r):
    return r[0]


def _pack(rows, sample, fields):
    """异常行 → {count, samples:[{字段: 值}]}；fields = [(名字, 取值函数)]。"""
    return {"count": len(rows),
            "samples": [{name: f(r) for name, f in fields} for r in rows[:sample]]}


def _sec(items, sample=8, note=""):
    """计数类小节：{count, samples}，可选 note 说明"这意味着什么"。"""
    v = {"count": len(items), "samples": items[:sample]}
    if note:
        v["note"] = note
    return v


def _load_works(c):
    """works 全表（带 added_src）。旧库没有这一列就退回六列 + NULL，脚本要能对着任何一代库跑。"""
    try:
        return c.execute("SELECT key, group_name, name, mtime, added_at, size, added_src "
                         "FROM works").fetchall()
    except sqlite3.Error:
        return [r + (None,) for r in c.execute(
            "SELECT key, group_name, name, mtime, added_at, size FROM works").fetchall()]


def _is_backfill(r):
    """这一行的 added_at 是不是"抄自文件 mtime"（= 没有独立见证）。

    `added_src` 是**事实**（2026-11-11 起）：backfill 是首建库回填抄的文件时间，
    first_seen 是扫描时盖的章。没有这一列的旧库才退回 `added_at == mtime` 的形状判断
    —— 那正是要被替掉的那个猜测。
    """
    src = str(r[6] or "")
    if src:
        return src == "backfill"
    at, mtime = _num(r[4]), _num(r[3])
    return at > 0 and at == mtime


def _work_buckets(rows, now):
    """作品级异常行分桶（W1/W2/W3/W4 + size 缺失）。"""
    return {
        "w1": [r for r in rows if _num(r[4]) <= 0],
        "w2": [r for r in rows if _is_backfill(r)],
        "w3": [r for r in rows if _num(r[4]) > now + 300 or 0 < _num(r[4]) < 946684800],
        "w4": [r for r in rows if r[0] != "%s/%s" % (r[1], r[2])],
        "size": [r for r in rows if _num(r[5]) <= 0],
    }


def _intra_group_ties(rows, sample=8):
    """W5：社团内秒级并列（并列越多，顺序越是由名称比较器决定）。"""
    by_group = {}
    for r in rows:
        at = _num(r[4])
        if at > 0:
            by_group.setdefault(r[1], []).append(at)
    ties = []
    for g, ats in by_group.items():
        cnt = {}
        for a in ats:
            cnt[a] = cnt.get(a, 0) + 1
        mx = max(cnt.values()) if cnt else 0
        if mx >= 3:
            ties.append({"group": g, "works": len(ats), "max_same_second": mx,
                         "tie_seconds": sum(1 for n in cnt.values() if n >= 3)})
    ties.sort(key=lambda x: -x["max_same_second"])
    return {"groups": len(ties), "samples": ties[:sample]}


def check_works(c, out, now, sample=8):
    """作品级：added_at / key / size。"""
    rows = _load_works(c)
    out["works_total"] = len(rows)
    total = max(1, len(rows))
    b = _work_buckets(rows, now)
    out["W1_added_at_missing"] = dict(
        _pack(b["w1"], sample, [("key", _key), ("mtime", lambda r: _fmt(r[3]))]),
        pct=round(100.0 * len(b["w1"]) / total, 1))
    out["W2_added_at_eq_mtime"] = dict(
        _pack(b["w2"], sample, [("key", _key), ("at", lambda r: _fmt(r[4]))]),
        pct=round(100.0 * len(b["w2"]) / total, 1))
    out["W3_added_at_out_of_range"] = _pack(
        b["w3"], sample, [("key", _key), ("at", lambda r: r[4])])
    out["W4_key_identity_mismatch"] = _pack(
        b["w4"], sample, [("key", _key), ("expect", lambda r: "%s/%s" % (r[1], r[2]))])
    out["W6_size_missing"] = {"count": len(b["size"])}
    out["W5_intra_group_ties"] = _intra_group_ties(rows, sample)
    return rows


def _circle_maps(c, idx):
    """circles 档案 + DB 侧的社团聚合（最新入库 / 作品数）+ 索引里的记账。"""
    circ = {r[0]: {"dissolved": _num(r[1]), "created_at": _num(r[2])}
            for r in c.execute("SELECT name, dissolved, created_at FROM circles")}
    db_max = {r[0]: _num(r[1]) for r in c.execute(
        "SELECT group_name, MAX(added_at) FROM works GROUP BY group_name")}
    db_cnt = {r[0]: _num(r[1]) for r in c.execute(
        "SELECT group_name, COUNT(*) FROM works GROUP BY group_name")}
    return circ, db_max, db_cnt, ((idx or {}).get("groups") or {})


def _born_today(born, newest, now):
    """分区是今天才登记的、而最新作品比昨天还旧 —— 整树复制/重建的形状。"""
    return 0 < born and now - born < 86400 and 0 < newest < born - 86400


def _circle_defects(circ, groups, db_max, db_cnt, now):
    """G1/G2/G3/G8/G9：只看 circles 档案与 DB 计数就能判定的几类。"""
    g2 = [{"circle": n, "born": _fmt(v["created_at"]), "newest_work": _fmt(db_max.get(n, 0))}
          for n, v in circ.items()
          if _born_today(v["created_at"], db_max.get(n, 0), now)]
    return {
        "G1_created_at_missing": [n for n, v in circ.items() if v["created_at"] <= 0],
        "G2_born_is_today": g2,
        "G3_bookkeep_missing": [n for n in db_cnt if n not in groups
                                and not circ.get(n, {}).get("dissolved")],
        "G8_ghost_bookkeep": [n for n in groups if n not in circ],
        "G9_group_arrival_lost": sorted(n for n, mx in db_max.items() if mx <= 0),
    }


def _bookkeep_gaps(groups, db_max, db_cnt):
    """G4/G6：记账 at 落后于 DB、记账作品数偏小。"""
    g4, g6 = [], []
    for n, rec in groups.items():
        if not isinstance(rec, dict):
            continue
        at = float(rec.get("at") or 0)
        newest = db_max.get(n, 0)
        if at > 0 and newest > at + 1:
            g4.append({"circle": n, "at": _fmt(at), "db_newest": _fmt(newest),
                       "lag_days": round((newest - at) / 86400.0, 1)})
        if _num(rec.get("n")) < db_cnt.get(n, 0):
            g6.append({"circle": n, "book_n": _num(rec.get("n")), "db_n": db_cnt[n]})
    g4.sort(key=lambda x: -x["lag_days"])
    return g4, g6


def _at_eq_created(groups, circ):
    """G5：记账值恰好等于分区成立时间 —— 「最近入库」与「创建时间」会排出同一个序。"""
    hits = []
    for n, rec in groups.items():
        if not isinstance(rec, dict):
            continue
        at = float(rec.get("at") or 0)
        born = circ.get(n, {}).get("created_at") or 0
        if at > 0 and born and int(at) == int(born):
            hits.append(n)
    return hits


def _at_tie_summary(groups):
    """G7：记账 at 值的并列分布（并列的社团只能靠名称补位）。"""
    cnt = {}
    for rec in groups.values():
        if isinstance(rec, dict):
            a = float(rec.get("at") or 0)
            cnt[a] = cnt.get(a, 0) + 1
    top = sorted(((n, a) for a, n in cnt.items() if n >= 2), reverse=True)[:5]
    # count 用"被并列的时间值个数"（越小越好）；distinct_at 是区分度（越大越好），
    # 打印时用 count 才不会让"数字变大 = 变好"这件事看起来相反。
    return {"count": sum(1 for n in cnt.values() if n >= 2),
            "distinct_at": len(cnt),
            "tied_at_values": sum(1 for n in cnt.values() if n >= 2),
            "largest": [{"at": _fmt(a), "circles": n} for n, a in top]}


def check_circles(c, idx, out, now, sample=8):
    """社团级：circles 档案 + library_index.json 的 groups 记账。"""
    circ, db_max, db_cnt, groups = _circle_maps(c, idx)
    d = _circle_defects(circ, groups, db_max, db_cnt, now)
    g4, g6 = _bookkeep_gaps(groups, db_max, db_cnt)
    out["circles_total"], out["groups_bookkept"] = len(circ), len(groups)
    out["G1_created_at_missing"] = _sec(d["G1_created_at_missing"], sample)
    out["G2_born_is_today"] = _sec(
        d["G2_born_is_today"], sample,
        "整树复制/重建的形状：born 会把这些社团的「最近入库」顶到今天")
    out["G3_bookkeep_missing"] = _sec(
        d["G3_bookkeep_missing"], sample, "下轮扫描会退回 seed（DB max added_at），位次可能跳变")
    out["G4_bookkeep_lagging"] = _sec(
        g4, sample, "记账落后于 DB：新作品没能把社团顶上来")
    out["G5_at_eq_created_at"] = _sec(_at_eq_created(groups, circ), sample)
    out["G6_bookkeep_n_low"] = _sec(g6, sample)
    out["G7_at_ties"] = _at_tie_summary(groups)
    if isinstance(out.get("G7_at_ties"), dict):
        out["G7_at_ties"]["tied_at_values"] = out["G7_at_ties"].get("tied_at_values", 0)
    out["G8_ghost_bookkeep"] = _sec(d["G8_ghost_bookkeep"], sample)
    out["G9_group_arrival_lost"] = _sec(
        d["G9_group_arrival_lost"], sample,
        "整社作品都没有 added_at：该社团的「最近入库」没有任何见证，只能靠 mtime/born")
    return groups, db_max


def check_top_order(groups, db_max, out, top=20):
    """T1：拿「DB 里真实的最大 added_at」当基准，量记账序偏了多少。"""
    rows = []
    for n, rec in groups.items():
        if not isinstance(rec, dict) or not db_max.get(n):
            continue
        rows.append((n, float(rec.get("at") or 0), db_max[n]))
    if len(rows) < top:
        out["T1_top_order"] = {"note": "社团太少，跳过"}
        return
    by_at = [r[0] for r in sorted(rows, key=lambda x: (-x[1], x[0]))][:top]
    by_db = [r[0] for r in sorted(rows, key=lambda x: (-x[2], x[0]))][:top]
    rank_at = {n: i for i, n in enumerate(r[0] for r in
                                        sorted(rows, key=lambda x: (-x[1], x[0])))}
    rank_db = {n: i for i, n in enumerate(r[0] for r in
                                        sorted(rows, key=lambda x: (-x[2], x[0])))}
    drift = sorted(((abs(rank_at[n] - rank_db[n]), n) for n in rank_at), reverse=True)[:5]
    out["T1_top_order"] = {
        "overlap": "%d/%d" % (len(set(by_at) & set(by_db)), top),
        "max_drift": [{"circle": n, "places": d + 1 if d else 0,
                       "rank_book": rank_at[n] + 1, "rank_truth": rank_db[n] + 1}
                      for d, n in drift[:5]],
        "book_top": by_at[:5], "truth_top": by_db[:5]}


def check_other(c, out, sample=8):
    """R1/R2 + G10/G11：其余排序面与事件表一致性。"""
    r1 = c.execute("SELECT count(*) FROM reading WHERE last_read_at <= 0").fetchone()[0]
    out["R1_reading_ts_missing"] = {"count": int(r1 or 0)}
    out.update(_arrival_checks(c, sample))


def _arrival_checks(c, sample=8):
    """G10/G11：`arrivals` 是「最近入库」的**唯一依据**，必须与 works 对齐。

    事件表由 `_scan_sync_arrivals` 按 works 整体镜像（单条 INSERT..SELECT），所以
    "有 added_at 却查不到事件"只有两种成因：面板还没用新代码跑过一轮扫描（旧库），
    或者镜像被绕过（`.added_src` 写空、group_name 为空的作品）。这两种都会让社团
    位置冻在旧值上，用户看到的就是"新作品没把社团顶上来"。
    """
    try:
        n = int(c.execute("SELECT count(*) FROM arrivals").fetchone()[0] or 0)
    except sqlite3.Error:
        return {"G10_arrival_missing": {"note": "库里还没有 arrivals 表（旧库，下轮扫描自动建立）"}}
    miss = ["%s|%s" % (r[0], r[1]) for r in c.execute(
        "SELECT w.group_name, w.name FROM works w"
        "  LEFT JOIN arrivals a ON a.circle = w.group_name AND a.work = w.key"
        " WHERE IFNULL(w.group_name, '') <> '' AND IFNULL(w.added_at, 0) > 0"
        "   AND a.work IS NULL LIMIT ?", (sample,))]
    total_miss = int(c.execute(
        "SELECT count(*) FROM works w"
        "  LEFT JOIN arrivals a ON a.circle = w.group_name AND a.work = w.key"
        " WHERE IFNULL(w.group_name, '') <> '' AND IFNULL(w.added_at, 0) > 0"
        "   AND a.work IS NULL").fetchone()[0] or 0)
    return {
        "G10_arrival_missing": {"count": total_miss, "samples": miss},
        # 空库（一部作品都没有）不算缺陷；只有"有作品却没事件"才算。
        "G11_arrivals_empty": {"count": 1 if (n == 0 and total_miss > 0) else 0, "events": n},
    }


def check_index_cache(c, idx, out, sample=8, snapshot=None):
    """W6：API 真正序列化出去、真的参与排序的那份数据，和 DB 差在哪。

    注意 library_index.json 的 `works` 是**按内容指纹**（`a|mtime_ns|size|path`）
    索引的目录缓存，本体里不含 added_at（实测 2414/2414 都没有）；被序列化出去、
    网页/APP 拿来排序的是 state.lib 的 groups[].works[]，落盘在
    library_snapshot.json 的 data.groups。所以差异只能查 snapshot。

    `snapshot` 可显式指定（CI 里跑临时库时不能让 W6 去读生产库的那份快照）。"""
    if not idx:
        out["W6_snapshot"] = {"note": "读不到 library_index.json"}
        return
    snap = _load_json(snapshot or SNAPSHOT_FILE)
    data = (snap or {}).get("data") if isinstance(snap, dict) else None
    if not isinstance(data, dict):
        out["W6_snapshot"] = {"note": "读不到 library_snapshot.json"}
        return
    n = 0
    miss = []
    nogroup = 0
    for g in data.get("groups") or []:
        for w in g.get("works") or []:
            n += 1
            if not w.get("added_at"):
                miss.append("%s/%s" % (g.get("name"), w.get("name")))
            if not w.get("_group"):
                nogroup += 1
    out["W6_snapshot"] = {
        "groups": len(data.get("groups") or []), "works": n,
        "added_at_missing": len(miss), "samples": miss[:sample],
        "no_group_ref": nogroup,
        "snap_saved_at": _fmt(snap.get("saved_at")),
        "norm_v": idx.get("norm_v"), "arrival_v": idx.get("arrival_v"),
        "note": "缺 added_at 的条目在网页端被 || 0 沉底（与 W1 同源）"}


# ---------------------------------------------------------------
SECTIONS = (
    ("W1", "added_at 缺失（网页端沉底）", "W1_added_at_missing"),
    ("W2", "added_at == mtime（回填形状）", "W2_added_at_eq_mtime"),
    ("W3", "added_at 时间超范围", "W3_added_at_out_of_range"),
    ("W4", "key 与身份不一致", "W4_key_identity_mismatch"),
    ("W5", "社团内秒级并列", "W5_intra_group_ties"),
    ("G1", "circles.created_at 缺失", "G1_created_at_missing"),
    ("G2", "born 是今天（复制/重建形状）", "G2_born_is_today"),
    ("G3", "记账缺失", "G3_bookkeep_missing"),
    ("G4", "记账落后于 DB（新作品没顶上）", "G4_bookkeep_lagging"),
    ("G5", "at == created_at（历史同序病）", "G5_at_eq_created_at"),
    ("G6", "记账作品数偏小", "G6_bookkeep_n_low"),
    ("G7", "大面积并列（退化为名称序）", "G7_at_ties"),
    ("G8", "幽灵记账（改名遗留）", "G8_ghost_bookkeep"),
    ("G9", "整社无 added_at（入库时间全丢）", "G9_group_arrival_lost"),
    ("G10", "事件缺失（作品有 added_at，arrivals 没有）", "G10_arrival_missing"),
    ("G11", "事件表为空（旧库未迁移）", "G11_arrivals_empty"),
    ("R1", "续读时间戳缺失", "R1_reading_ts_missing"),
)


# ---------------------------------------------------------------
def _parse_args(argv):
    ap = argparse.ArgumentParser(description="排序数据体检（只读）")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--index", default=INDEX_FILE)
    ap.add_argument("--snapshot", default=SNAPSHOT_FILE,
                    help="library_snapshot.json 路径（W6 用；CI 跑临时库时别指向生产库）")
    ap.add_argument("--no-mirror", action="store_true",
                    help="跳过依赖「记账镜像」的项（G3/G4/G5/G6/G7/G8/T1/W6）——"
                         "临时库/CI 里没有 library_index.json 的 groups，这些项无从判定")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--top", type=int, default=20)
    return ap.parse_args(argv)


# 依赖 library_index.json 里那份 groups 记账（派生镜像）的检查项。
# 这些项在临时库/CI 里没有意义，必须显式跳过而不是算成"通过"。
MIRROR_KEYS = ("W6_snapshot", "G3_bookkeep_missing", "G4_bookkeep_lagging",
               "G5_at_eq_created_at", "G6_bookkeep_n_low", "G7_at_ties",
               "G8_ghost_bookkeep", "T1_top_order")


def _skip_mirror(out, keys, reason="无记账镜像（CI/临时库），跳过"):
    for k in keys:
        out[k] = {"note": reason, "skipped": True}


def _run_checks(db, index, top, out, now, snapshot=None, mirror=True):
    """把各项检查跑进 out。全程只读，唯一副作用是 WAL 不可读时的临时复制。

    `mirror=False`（`--no-mirror`）时跳过依赖记账镜像的项：临时库里没有
    `library_index.json` 的 groups，拿它判定只会得到"全部缺失"的假噪音。"""
    c, tmp = _open_db(db)
    try:
        idx = _load_json(index) if mirror else {}
        check_works(c, out, now)
        if mirror:
            groups, db_max = check_circles(c, idx, out, now)
            check_top_order(groups, db_max, out, top)
        check_other(c, out)
        if mirror:
            check_index_cache(c, idx, out, snapshot=snapshot)
    finally:
        c.close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    if not mirror:
        _skip_mirror(out, MIRROR_KEYS)


def _verdict(out):
    """P0 命中判定：退出码只看这里（P0 里任何一条有值 = 排序一定是错的）。"""
    bad = []
    for code, key in sorted(P0.items()):
        v = out.get(key) or {}
        if v.get("count") or v.get("added_at_missing"):
            bad.append(code)
    out["verdict"] = "FAIL" if bad else "OK"
    out["p0"] = bad
    return bad


def _print_section(out, code, title, key, extra=""):
    v = out.get(key) or {}
    n = v.get("count", v.get("groups", v.get("distinct_at", 0)))
    flag = "P0" if code in P0 else "  "
    mark = "!!" if (code in P0 and n) else ("--" if n else "ok")
    print("\n%s %s %-36s %s" % (mark, flag, "%s %s" % (code, title), n))
    if extra and n:
        print("      %s" % extra)
    for s in (v.get("samples") or [])[:5]:
        print("      %s" % (json.dumps(s, ensure_ascii=False) if not isinstance(s, str) else s))


def _print_report(out, top):
    print("排序数据体检  %s" % out["at"])
    print("作品 %d 部 / 社团 %d 个 / 记账 %d 条"
          % (out["works_total"], out["circles_total"], out["groups_bookkept"]))
    for code, title, key in SECTIONS:
        _print_section(out, code, title, key)
    t1 = out.get("T1_top_order") or {}
    print("\nT1 记账序 vs 真实入库序  Top-%d 重合 %s" % (top, t1.get("overlap", "—")))
    print("    （`library_index.json` 的记账自 3.8.3 起**已停用**，排序只读 `arrivals` 事件表；")
    print("      此项仅作迁移对照。显示名与归档目录名不同时按名字查不到，位次会假性下沉。）")
    for d in (t1.get("max_drift") or []):
        print("    %-24s 记账第 %d 位 / 真实第 %d 位（漂移 %d 位）"
              % (d["circle"], d["rank_book"], d["rank_truth"], d["places"]))
    w6 = out.get("W6_snapshot") or {}
    print("\nW6 快照 %s 个分区 / %s 部作品，缺 added_at %s 部（快照时间 %s）"
          % (w6.get("groups", "—"), w6.get("works", "—"),
             w6.get("added_at_missing", "—"), w6.get("snap_saved_at", "—")))
    print("\n结论：%s%s" % (out["verdict"],
                          ("（P0：%s）" % ", ".join(out["p0"])) if out["p0"] else "（无 P0）"))


def main(argv=None):
    args = _parse_args(argv)
    now = int(time.time())
    out = {"at": _fmt(now), "db": args.db, "index": args.index,
           "mirror": not args.no_mirror}
    _run_checks(args.db, args.index, args.top, out, now,
                snapshot=args.snapshot, mirror=not args.no_mirror)
    bad = _verdict(out)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1 if bad else 0
    _print_report(out, args.top)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())