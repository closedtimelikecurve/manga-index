"""services/reconcile.py —— 归档归位：识别"已降级为画师"的社团目录并自动合并。

「未定词条」的降级场景：某个名字先被当成社团、建了目录，后来 `artist_circles` 证明它
只是画师（目标社团拆开后不含自己），按新归属就该取消该目录、把作品整体并入真社团。

**为什么不能靠改目录名**：`os.rename(src, dst)` 在目标已存在时直接 `WinError 183`
（无论目标空不空）；`shutil.move` 更糟，它会把源目录**塞进**目标里变成 `dst/src/`。
两者都不是资源管理器那种"合并"。真正的合并只能逐文件搬，而这正是
`services/manage.py::merge_circle_core` 已有的能力——重名让位、绝不覆盖、搬空后
删源目录、元数据与封面一并迁移。本模块负责**判定**（`demoted_circles`）与
**自动执行**（`auto_reconcile`），搬运一律复用那条链路。

不再需要人工调用：`_do_scan` 在扫描阶段**之前**跑一次 `auto_reconcile`，
先搬再扫，索引一轮就对。（放在扫描之后的话，本轮 groups 仍按旧路径算，要等下一轮才收敛。）
扫描主体依旧只读，归位是一个独立的前置阶段，可用 `CFG["auto_reconcile"]=false` 关掉。
"""
import json
import os
import threading
import time


_DEFAULT_MAX = 20          # 单轮最多归位几个目录：万一同批误判，也只走一小步而不是全库搬迁
_DEFAULT_IDLE = 10         # 阅读避让窗口（分钟）：最近被读过的目录本轮不搬
_lock = threading.Lock()   # 非阻塞：并发扫描不双搬（_do_scan 的 SCAN_LOCK 之外再兜一层）
TRACE_FILE = ""            # 留痕文件；空 = _app/_state/reconcile_history.jsonl（测试会重定向）


def live_circles():
    """在册（未解散）的社团名。读不出来返回空集合——调用方据此整体跳过，不误判。"""
    import app
    try:
        with app.meta._LOCK:
            con = app.meta._connect()
            return {str(r[0]) for r in con.execute("SELECT name FROM circles WHERE dissolved=0")}
    except Exception:
        app.log.exception("归位：读取社团册失败")
        return set()


def _split_targets(raw):
    """映射值拆成社团名集合（`ESSENTIA、Yan-Yam` 这种合作串要拆开再比）。

    **必须先 `normalize_symbols`**：顿号 `、` 只有归一后才变成半角逗号，直接
    `split_circles` 拆不开，`Yan-Yam` 就会被误判成"只属于 ESSENTIA"而遭合并。
    """
    import app
    out = set()
    for x in raw or ():
        for part in app._dp.split_circles(app._dp.normalize_symbols(str(x or ""))):
            part = part.strip()
            if part:
                out.add(part)
    return out


def _demotion_of(name, root, mapping, live):
    """单个目录的降级判定：返回 (目标社团, 文件数)，不符合返回 None。

    判据见 `demoted_circles` 的说明；这里只按顺序短路，任何一条不成立就放弃。
    """
    path = os.path.join(root, name)
    if name.startswith("_") or not os.path.isdir(path) or name not in live:
        return None
    parts = _split_targets(mapping.get(name))
    if name in parts:                     # 合作串里含自己 → 它是合作方，仍是社团
        return None
    targets = parts - {name}
    if len(targets) != 1:
        return None
    target = next(iter(targets))
    if target not in live or not os.path.isdir(os.path.join(root, target)):
        return None
    files = [f for f in os.listdir(path) if os.path.isfile(os.path.join(path, f))]
    return (target, len(files)) if files else None


def demoted_circles(root=""):
    """已降级为画师的社团目录：[(名字, 目标社团, 文件数)]。

    三条判据缺一不成立：
      1. 目录名**在社团册里**——否则它本来就不是社团，无所谓降级；
      2. `artist_circles[名字]` 拆开后**不含自己**——含自己说明它是合作方之一，
         仍是社团（实测 `Yan-Yam → ESSENTIA、Yan-Yam`，拆开含自己，不能合并）；
      3. 目标**唯一且在册**——多个目标说明归属不明，交给人判断，不自动动。
    """
    import app
    root = root or app.CFG.get("root", "")
    if not os.path.isdir(root):
        return []
    try:
        mapping = app.meta.artist_circles()
    except Exception:
        app.log.exception("归位：读取画师→社团映射失败")
        return []
    live = live_circles()
    if not live:
        return []
    out = []
    for name in sorted(os.listdir(root)):
        got = _demotion_of(name, root, mapping, live)
        if got:
            out.append((name, got[0], got[1]))
    return out


def _trace_file():
    """留痕文件路径（`_app/_state/reconcile_history.jsonl`；测试用 `TRACE_FILE` 重定向）。"""
    import app
    return TRACE_FILE or os.path.join(app.STATE_DIR, "reconcile_history.jsonl")


def _trace(rec):
    """一条归位记录追加到留痕文件（JSONL，一行一条）。写不进去不影响归位本身。

    为什么要单独留痕：自动归位是**无人值守的搬目录**，出问题时用户要能回答
    "什么时候、哪个目录、几部作品被并到了哪里"。日志会被轮转，这份不会。
    """
    import app
    try:
        p = _trace_file()
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        app.log.exception("归位：写留痕失败（不影响归位结果）")


def _cap():
    """单轮上限（config 的 `auto_reconcile_max`，非法/非正数退回默认 20）。"""
    import app
    try:
        n = int(app.CFG.get("auto_reconcile_max") or _DEFAULT_MAX)
    except (TypeError, ValueError):
        return _DEFAULT_MAX
    return n if n > 0 else _DEFAULT_MAX


def _idle_minutes():
    """阅读避让窗口（分钟）：这段时间内被读过的目录本轮不搬。0 = 不避让。"""
    import app
    try:
        return max(0, int(app.CFG.get("reconcile_idle_minutes", _DEFAULT_IDLE)))
    except (TypeError, ValueError):
        return _DEFAULT_IDLE


def _recent_read_circles(minutes):
    """最近 `minutes` 分钟内有阅读记录的社团名（`reading.key` = "社团/作品"）。

    归位要避让它们：作品被搬走时，阅读器下一页请求带的还是**旧社团名**，
    `/api/page` 会 404「作品不存在」（阅读进度靠 key 迁移能保住，但当前这次阅读会被
    当场打断、退出重进才能续上）。所以这类目录本轮跳过，等记录过期后的下一轮扫描再搬。
    """
    import app
    since = int(time.time()) - max(0, int(minutes)) * 60
    try:
        with app.meta._LOCK:
            rows = app.meta._connect().execute(
                "SELECT key FROM reading WHERE last_read_at>=?", (since,)).fetchall()
    except Exception:
        app.log.exception("归位：读取最近阅读记录失败（本轮不避让，按正常流程走）")
        return set()
    return {str(k or "").split("/", 1)[0] for (k,) in rows if k}


def _drop_recently_read(rows):
    """剔除"最近还在读"的目录，返回 (保留的 rows, 被跳过的名字)。"""
    import app
    idle = _idle_minutes()
    if idle <= 0 or not rows:
        return rows, []
    busy = _recent_read_circles(idle)
    if not busy:
        return rows, []
    skipped = [r[0] for r in rows if r[0] in busy]
    if skipped:
        app.log.info("归位：%s 最近 %d 分钟内有阅读记录，本轮跳过（读完自动搬）",
                     "、".join(skipped), idle)
    return [r for r in rows if r[0] not in busy], skipped


def _merge_one(name, target, root):
    """执行单个目录的归位：目录内全部作品交给社团合并搬走。返回记录 dict，不抛异常。

    作品列表由 `collect_works_in_dir` 现枚举（与扫描同一套识别规则），不依赖上一轮
    索引——归位发生在扫描**之前**，此刻 `state.lib` 里还没有本轮数据。
    """
    import app
    src = os.path.join(root, name)
    dst = os.path.join(root, target)
    try:
        works = app.collect_works_in_dir(src)
    except Exception:
        app.log.exception("归位：枚举「%s」的作品失败", name)
        return {"from": name, "to": target, "ok": False, "moved": 0, "message": "枚举作品失败"}
    if not works:
        return {"from": name, "to": target, "ok": False, "moved": 0, "message": "未识别到作品，跳过"}
    app._archive_quiesce([w["path"] for w in works])
    res = app.merge_circle_core(name, target, src, dst, works)
    rec = {"at": int(time.time()), "from": name, "to": target,
           "ok": bool(res.get("ok")), "moved": int(res.get("moved") or 0),
           "failed": list(res.get("failed") or []), "message": str(res.get("message") or "")}
    _trace(rec)
    return rec


def _merge_rows(rows, root):
    """逐个执行归位，返回全部记录。单个失败不影响其余（下轮扫描会再判一次）。

    动手前**强制**快照一次 meta.db：自动搬目录是无人值守的结构变更，没有回滚点就不动。
    快照失败（磁盘满/DB 被占用）时整轮放弃——宁可这轮不归位。
    """
    import app
    try:
        app.meta.snapshot("扫描前自动归位", force=True)
    except Exception:
        app.log.exception("归位：快照失败，本轮放弃（没有回滚点就不动文件）")
        return []
    out = []
    for name, target, _files in rows:
        try:
            rec = _merge_one(name, target, root)
        except Exception:
            app.log.exception("归位：合并「%s」→「%s」异常", name, target)
            rec = {"from": name, "to": target, "ok": False, "moved": 0, "message": "合并异常，详见日志"}
        if rec.get("moved"):
            app.log.info("归位：%s", rec.get("message") or (name + " → " + target))
        else:
            app.log.warning("归位：%s → %s 未搬动作品（%s）", name, target, rec.get("message", ""))
        out.append(rec)
    return out


def auto_reconcile(root="", limit=0):
    """扫描前自动归位：把已降级为画师的社团目录整体并入真社团。返回执行记录列表。

    挂在 `_do_scan` 的扫描阶段**之前**：先搬、再扫，索引一轮就对。

    安全阀（都不可绕过地生效）：
      - `CFG["auto_reconcile"]` 为 false → 整个跳过（用户可关，测试默认关）；
      - 单轮最多 `CFG["auto_reconcile_max"]`（默认 20）个目录，其余留到下一轮；
      - 动手前强制快照，快照失败就整轮放弃；
      - 持锁非阻塞，上一轮没结束就跳过（`_do_scan` 另有 SCAN_LOCK 兜底）；
      - **阅读避让**：最近 `reconcile_idle_minutes`（默认 10）分钟内被读过的目录本轮不动。
    """
    import app
    root = root or app.CFG.get("root", "")
    if not app.CFG.get("auto_reconcile", True) or not os.path.isdir(root):
        return []
    rows = demoted_circles(root)
    rows, _skipped = _drop_recently_read(rows)      # 正在读的社团先别动
    if not rows:
        return []
    cap = limit or _cap()
    if len(rows) > cap:
        app.log.info("归位：本轮待合并 %d 个目录，先处理前 %d 个，其余下轮继续", len(rows), cap)
    if not _lock.acquire(blocking=False):
        app.log.info("归位：上一轮尚未结束，本轮跳过")
        return []
    try:
        return _merge_rows(rows[:cap], root)
    finally:
        _lock.release()
