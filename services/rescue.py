# -*- coding: utf-8 -*-
"""换源备份目录（`_app/_rescue`）的保留与清理（3.9.34）。

备份是"换完才发现新包不对"时的后悔药：旧包在替换那一刻被搬进
`_rescue/extlib-replace-<时间>/`，换源本身不做删除。**但也没人回来删**——
换源是一次性成功即弃的动作，于是这个目录只涨不落。2026-11-20 现场：4 次换源
攒了 142 MB，用户直接问"怎么还有内容"。

保留策略两条闸，任一超限就清：
  * `keep_days`：超过 N 天的批次；
  * `keep_batches`：只留最近 N 个批次。
延后替换队列（`_state/refswap/*/item.json` 的 `bak`）还指着某批次时，那批
**一律不动**——删了就等于把这次替换的回滚能力抽掉，而它的新包可能还在排队。
"""
import logging
import os
import shutil
import time

log = logging.getLogger("djc")

KEEP_DAYS = 7
KEEP_BATCHES = 3


def root():
    """备份根目录：`<项目根>/_rescue`（与 `extlib_refetch._rescue_root` 同一个地方）。"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_rescue")


def batches():
    """现有批次 `[(路径, 修改时间戳, 字节数)]`，新的在前。"""
    base = root()
    try:
        names = os.listdir(base)
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(base, n)
        if not os.path.isdir(p):
            continue
        out.append((p, os.path.getmtime(p), _size(p)))
    out.sort(key=lambda x: x[1], reverse=True)
    return out


def _size(path):
    total = 0
    for d, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass
    return total


def pinned():
    """还挂在延后替换队列上的备份文件（绝对路径小写集合）。"""
    from services import refswap
    out = set()
    for item, _folder in refswap._items():
        bak = str(item.get("bak") or "")
        if bak:
            out.add(os.path.normcase(os.path.abspath(bak)))
    return out


def sweep(keep_days=None, keep_batches=None, dry_run=False):
    """按保留策略清理备份批次。返回 `{removed, freed, kept, skipped}`。

    `removed` 是删掉的批次目录列表，`skipped` 是被队列占用而跳过的目录。
    """
    keep_days = KEEP_DAYS if keep_days is None else int(keep_days)
    keep_batches = KEEP_BATCHES if keep_batches is None else int(keep_batches)
    now = time.time()
    keep_set = pinned()
    rows = batches()
    removed, skipped = [], []
    freed = 0
    for idx, (path, mtime, size) in enumerate(rows):
        if _is_pinned(path, keep_set):
            skipped.append(path)
            continue
        too_old = keep_days >= 0 and (now - mtime) > keep_days * 86400
        too_many = keep_batches >= 0 and idx >= keep_batches
        if not (too_old or too_many):
            continue
        if not dry_run:
            try:
                shutil.rmtree(path)
            except OSError as e:
                log.warning("换源备份清理：%s 删不掉（%s），跳过", os.path.basename(path), str(e)[:60])
                continue
        removed.append(path)
        freed += size
    if removed and not dry_run:
        log.info("换源备份清理：删除 %d 个批次，释放 %.1f MB", len(removed), freed / 1048576.0)
    return {"removed": removed, "freed": freed, "kept": len(rows) - len(removed) - len(skipped),
            "skipped": skipped}


def _is_pinned(path, keep_set):
    """该批次里任一文件还被队列指着就算占用。"""
    if not keep_set:
        return False
    prefix = os.path.normcase(os.path.abspath(path)) + os.sep
    return any(p.startswith(prefix) for p in keep_set)


def startup_sweep():
    """启动时顺带清一遍（慢活，失败不影响启动）。"""
    try:
        import app
        cfg = getattr(app, "CFG", {}) or {}
        sweep(cfg.get("rescue_keep_days"), cfg.get("rescue_keep_batches"))
    except Exception:                                        # noqa: BLE001
        log.exception("换源备份清理失败（不影响启动）")
