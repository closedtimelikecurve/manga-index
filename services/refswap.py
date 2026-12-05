# -*- coding: utf-8 -*-
"""换源替换的「新包先算数、旧包晚点删」队列（3.9.12）。

**要解决的问题**：Windows 上压缩包一旦被打开，`shutil.move(old, bak)` 直接
WinError 32（另一个程序正在使用此文件）。阅读页恰恰长期握着句柄——
`panel/archive._archive_handles` 是 8 个 LRU 复用的 `ZipFile`，读到一半的线程还持有引用。
实测换源就栽在最后一步：下载、校验全过，move 失败 → 整条任务报错，用户白等几十 MB。

**为什么不能"先删旧包再放新包"**：被占用时连删除都不允许，而且同名文件不可能同时存在。

所以分成两段：
  1. 新包下载 + 校验通过 = **已经确定要换**，界面上就算成功（用户不必重来）；
  2. 落地：先撒手本进程句柄（`archive._archive_quiesce`），再带重试交换；
     仍被占用就把新包放进暂存区登记，等占用结束（用户退出阅读 → `/api/reader/close`，
     或句柄被 LRU 挤出 / 进程退出）再自动完成——**旧包在那之前一直可用**，阅读不受影响。

**为什么不能"后台睡两秒再试就行"**：占用可能持续整个阅读时长（十几分钟），
所以队列要落盘（`_state/refswap/<id>/`：新包 + 一条记录 json），面板重启后接着等。
"""
import hashlib
import json
import logging
import os
import shutil
import threading
import time

import common
from panel import archive

ROOT = os.path.join(common.STATE_DIR, "refswap")
INTERVAL = 3.0            # 后台重试间隔（秒）：占用释放后最多这么久就落地
_LOCK = threading.Lock()  # 队列目录的读—写互斥（worker 与请求线程都会动）
_WORKER = None


def _log(msg):
    logging.getLogger("djc").info("换源替换：%s", msg)


def count():
    """队列里还有几部等着落地（状态接口 / 启动判断用）。"""
    try:
        return len([n for n in os.listdir(ROOT)
                    if os.path.isdir(os.path.join(ROOT, n))])
    except OSError:
        return 0


def swap_or_queue(old, new, bak_root, group="", work="", dest=None, scope="extlib"):
    """尝试当场交换；旧包被占用就把新包入队。返回 `(备份路径, 是否待交换)`。

    `dest` 是**新包最终叫什么名字**（None = 原地覆盖旧路径）。3.9.13 起换源会把作品
    改成新源自己的文件名（汉化组 / 无修正这些差异本来就在名字里），所以落点不再等于
    `old`——延后落地时也必须记着这个落点，否则等半天换回来的还是旧名字。

    `scope`（3.9.31）：`"extlib"` / `"main"`。落地的收尾动作要看归属——主库换完还要
    刷新索引，外部库不用。延后落地可能发生在几十分钟后（用户退出阅读时），所以归属
    必须跟着队列记录一起落盘，不能只存在任务快照里。
    """
    dest = dest or old
    bak = _bak_slot(bak_root, old)
    ok, err = _swap(old, new, bak, dest)
    if ok:
        return bak, False
    if not os.path.exists(new):
        raise OSError("新包不见了：%s" % new)
    _queue(old, new, bak, group, work, err, dest, scope)
    _log("旧包被占用，已登记延后替换：%s（%s）" % (os.path.basename(old), str(err)[:80]))
    return "", True


def try_all(on_done=None):
    """把队列里现在能落地的都落地；返回成功条数。

    `on_done(old_path, new_path, scope)` 在每次落地后回调——三个参数都给，因为改名替换
    之后收尾要清的是**新路径**的缓存、旧路径的记录，而收尾动作本身按 scope 分叉
    （主库要刷新索引，外部库不用）。
    """
    done = 0
    for item, folder in _items():
        old = item["old"]
        dest = item.get("dest") or old
        if dest != old:
            # 等待期间这个名字可能被别的文件占走了：这里先定下落点，回调拿到的才是真路径
            # （`_swap` 内部还会再顺延一次，那是兜底，不该成为常态）
            dest = common.unique_path(dest)
        ok, _err = _swap(old, item["new"], item["bak"], dest)
        if not ok:
            continue
        with _LOCK:
            shutil.rmtree(folder, ignore_errors=True)
        done += 1
        _log("延后替换已落地：%s" % os.path.basename(dest))
        if on_done:
            try:
                on_done(old, dest, item.get("scope") or "extlib")
            except Exception as e:                         # noqa: BLE001
                _log("落地后收尾失败（不影响文件）：%s" % str(e)[:80])
    return done


def start(on_done):
    """起后台重试线程（幂等）。队列空的时候不起，免得白占一个线程。"""
    global _WORKER
    if _WORKER is not None and _WORKER.is_alive():
        return
    if count() == 0:
        return
    _WORKER = threading.Thread(target=_loop, args=(on_done,), name="refswap", daemon=True)
    _WORKER.start()


def _loop(on_done):
    while count() > 0:
        try:
            try_all(on_done)
        except Exception as e:                             # noqa: BLE001
            _log("后台重试异常：%s" % str(e)[:80])
        time.sleep(INTERVAL)


def _swap(old, new, bak, dest=None):
    """一次交换：撒手句柄 → 旧包进备份 → 新包落到 `dest`（任一步被占用都回滚）。

    `dest != old` 时这是"边换包边改名"：新包直接落到新名字上，少一次搬动；
    落点被别的文件占了就顺延 `(2)`，**绝不覆盖**同目录里的另一部作品。
    """
    dest = dest or old
    archive._archive_quiesce([old], timeout=3.0)
    os.makedirs(os.path.dirname(bak) or ".", exist_ok=True)
    ok, err = archive._move_with_retry(old, bak, tries=2)
    if not ok:
        return False, err
    if dest != old:
        dest = common.unique_path(dest)
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    ok2, err2 = archive._move_with_retry(new, dest, tries=2)
    if not ok2:
        archive._move_with_retry(bak, old, tries=3)        # 绝不能出现"旧包没了、新包也没进"
        return False, err2
    return True, ""


def _bak_slot(bak_root, old):
    """备份位置：`_rescue/extlib-replace-<时间>/<原文件名>`（与旧实现同一套命名）。"""
    folder = os.path.join(bak_root, "extlib-replace-" + time.strftime("%Y%m%d-%H%M%S"))
    return os.path.join(folder, os.path.basename(old))


def _queue(old, new, bak, group, work, err, dest=None, scope="extlib"):
    """新包移进暂存区并落一条记录（面板重启后靠它接着等）。"""
    qid = time.strftime("%Y%m%d-%H%M%S-") + hashlib.sha1(
        old.encode("utf-8", "ignore")).hexdigest()[:6]
    folder = os.path.join(ROOT, qid)
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, "new.zip")
    shutil.move(new, dst)                                  # 可能跨盘（缓存 → _state），不能用 os.replace
    item = {"old": old, "new": dst, "bak": bak, "group": group, "work": work,
            "at": int(time.time()), "why": str(err)[:200], "scope": scope}
    if dest and dest != old:
        item["dest"] = dest                                # 老记录没有这个键：落地按 old（原地覆盖）
    with open(os.path.join(folder, "item.json"), "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False)


def _items():
    """读出全部待交换记录 `[(item, folder)]`；坏记录跳过（不能因为一条烂数据卡住全部）。"""
    out = []
    try:
        names = sorted(os.listdir(ROOT))
    except OSError:
        return out
    for n in names:
        folder = os.path.join(ROOT, n)
        try:
            with open(os.path.join(folder, "item.json"), "r", encoding="utf-8") as f:
                out.append((json.load(f), folder))
        except (OSError, ValueError):
            continue
    return out
