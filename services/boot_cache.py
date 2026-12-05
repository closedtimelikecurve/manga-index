# -*- coding: utf-8 -*-
"""services/boot_cache.py —— 跨重启文库快照（快速启动）。

## 为什么需要它

系统在个人 PC 上跑，关机再开是常态。运行期早就有 SWR（state.lib 有旧数据就
继续服务、重扫放后台），但**跨进程重启时内存 LIB 归零**：`_initial_scan` 必须完整跑
一轮 `scan_groups → meta.sync_scan → 派生计算 → 23MB 索引写盘`，日志实测冷启动
21.5 秒 / 744 个社团（≈35 个/秒），期间 `/api/library` 只能回「扫描中 x/y」。
本地 8765 与远程 8766 是两个进程，各自扫一遍，慢是双份的。

本模块把 SWR 延伸到跨重启：把**扫描最终结果**整体落盘，启动瞬间恢复成
`state.lib["data"]`，服务一开始就返回完整文库；后台只做一次树指纹校验，
指纹一致就**完全跳过**扫描（含 DB 同步与索引写盘），不一致才后台重扫——
此时用户已经在用旧数据，不阻塞。实测：快照读回 0.19s、树指纹 0.06s。

## 正确性靠什么保证

快照头里存六项判据，任一不符一律丢弃并回退到原全量扫描路径：
`v`（结构版本）、`root`、`norm_v`（身份归一逻辑）、`arrival_v`（入库记账基准）、
`originals_hash`（词条库/黑白名单）、`tree`（文库内容指纹）。

`tree` 是关键：用户完全可能在关机期间往文库里拖了新作品。指纹递归 stat
**磁盘上每个目录与文件**的 (名字, mtime_ns, size)，但不打开压缩包——包内页
不计（本机 12.5 万页几乎都在包里，磁盘上只有 2408 个文件），所以全量 stat 也
只要 0.045s。原先只 stat 目录+压缩包，漏掉了「往文件夹作品里加/换一张散图」：
Windows 的目录 mtime 在同一瞬间可能尚未刷新，测试实测漏检，故改为全量 stat。

**必须排除程序目录**：`_index_save` 每次在 `_state/` 建临时文件再 replace，会改
`_state` 目录 mtime，算进指纹就会让「每次扫描后指纹都变」，快照永远命中不了。

## 与 library_index.json 的关系

两者不合并：索引是**作品级缓存**（页枚举/封面，扫描时逐条命中），快照是
**整轮扫描结果**（社团分组、派生状态、入库排序）。恢复快照时仍会
`_index_load()` 把索引一起读回——`state.index["groups"]` 存着「最近入库」记账，
`_prime_known_registry` 也要从索引建词条库；缺了它们排序会跳变、孤词条认不出。

路径由 `app.SNAPSHOT_FILE` 单点持有；测试在 conftest 里重定向到 tmp_path，
不会读写用户真实快照。写盘沿用 `_index_save` 的原子替换 + PermissionError 重试
（双实例常态下两边都会写）。
"""
import hashlib
import json
import os
import tempfile
import time
import traceback

SNAPSHOT_V = 1
_FP_DEPTH = 12                # 递归上限（防符号链接/异常深层爆栈）；实测 768 目录 / 2408 文件，0.045s
_REPLACE_TRIES = 4

# 本进程恢复成功的快照头（verify 用）。不是权威数据源：磁盘文件才是。
# 模块级单例与 index_cache._SCAN_TLS 同理，测试经 reset() 清掉，避免跨用例残留。
_RESTORED_META = None


def snapshot_path():
    import app
    return str(app.SNAPSHOT_FILE)


def reset():
    """仅供测试：清掉进程内恢复标记。"""
    global _RESTORED_META
    _RESTORED_META = None


def _walk(path, depth, parts, skip):
    """递归登记每个目录/文件的 (名字, mtime_ns, size)；压缩包内部不打开。"""
    if depth > _FP_DEPTH:
        return
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.name in skip or e.name.startswith("."):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        parts.append((depth, "d", e.name, st.st_mtime_ns))
                        _walk(e.path, depth + 1, parts, skip)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        parts.append((depth, "f", e.name, st.st_mtime_ns, st.st_size))
                except OSError:
                    continue
    except OSError:
        return


def tree_fingerprint(root):
    """文库内容指纹（十六进制 sha1）；root 不存在返回空串。"""
    import app
    if not root or not os.path.isdir(root):
        return ""
    skip = set(app.IGNORE_DIRS)
    skip.add(os.path.basename(app.APP_DIR))
    parts = []
    _walk(root, 0, parts, skip)
    payload = repr(sorted(parts, key=str)).encode("utf-8", "surrogatepass")
    return hashlib.sha1(payload).hexdigest()


def _header(root):
    import app
    return {
        "v": SNAPSHOT_V,
        "root": str(root or ""),
        "norm_v": app.NORM_LOGIC_VERSION,
        "arrival_v": app.ARRIVAL_VERSION,
        "originals_hash": app._originals_hash(),
        "tree": tree_fingerprint(root),
        "saved_at": int(time.time()),
    }


def _valid_head(p):
    """校验头 + 重算树指纹；通过返回头字典，否则 None。"""
    import app
    if not isinstance(p, dict) or p.get("v") != SNAPSHOT_V:
        return None
    if not isinstance(p.get("data"), dict):
        return None
    head = {k: p.get(k) for k in ("v", "root", "norm_v", "arrival_v",
                                  "originals_hash", "tree", "saved_at")}
    root = str(head["root"] or "")
    if not root or root != str(app.CFG.get("root") or ""):
        return None
    if head["norm_v"] != app.NORM_LOGIC_VERSION:
        return None
    if head["arrival_v"] != app.ARRIVAL_VERSION:
        return None
    if head["originals_hash"] != app._originals_hash():
        return None
    if not head["tree"] or head["tree"] != tree_fingerprint(root):
        return None
    return head


def _fix_work(w):
    """JSON 把 tuple 变 list：cover 与 tags 的二元组必须还原，下游按解包取值。"""
    if not isinstance(w, dict):
        return
    if isinstance(w.get("cover"), list):
        w["cover"] = tuple(w["cover"])
    if isinstance(w.get("tags"), list):
        w["tags"] = [tuple(t) if isinstance(t, list) else t for t in w["tags"]]


def _normalize(data):
    """恢复 data 的内部形态；结构不完整返回 None（绝不把半截数据塞进 LIB）。"""
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        return None
    for g in data["groups"]:
        if not isinstance(g, dict):
            return None
        for w in (g.get("works") or []):
            _fix_work(w)
        if isinstance(g.get("cover_work"), dict):
            _fix_work(g["cover_work"])
        for k in ("_derived_cover", "follow_cover"):
            if isinstance(g.get(k), list):
                g[k] = tuple(g[k])
    data["scan_ms"] = int(data.get("scan_ms") or 0)
    data["scanned_at"] = float(data.get("scanned_at") or 0)
    return data


def _atomic_write(path, payload):
    """原子替换 + 双实例冲突重试（与 _index_save 同一套）。失败只记日志，不影响服务。"""
    import app
    fd = tmp = None
    try:
        dir_ = app.ensure_dir(os.path.dirname(path) or app.APP_DIR)
        fd, tmp = tempfile.mkstemp(prefix="library_snapshot_", suffix=".json", dir=dir_)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        fd = None
        for attempt in range(1, _REPLACE_TRIES + 1):
            try:
                os.replace(tmp, path)
                tmp = None
                return True
            except PermissionError:
                if attempt == _REPLACE_TRIES:
                    raise
                time.sleep(0.2)
    except Exception:
        app.log.exception("写入启动快照失败（下次启动将走全量扫描）")
    finally:
        for fh in (fd, tmp):
            if fh is None:
                continue
            try:
                os.close(fh) if isinstance(fh, int) else os.unlink(fh)
            except Exception:
                # F004：新文件冻结额度为 0，不许静默吞异常（哪怕只是收尾清理）
                app.log.debug("启动快照临时文件清理失败", exc_info=True)
    return False


def _temp_lib_writes_real_state(path):
    """写入目标指向真实 `_state/`，而当前库根在系统临时目录 → 判定"测试写穿"。

    2026-11-12 实测发生过：某条用例把 3 个社团的测试库快照写进了用户真实
    `_state/library_snapshot.json`（文件里 `root` 指向 %TEMP%，排序体检的 W6 因此
    读到 3 个分区 / 6 部作品）。载入侧 `_valid_head` 会因为 root 不符而拒绝，
    所以不会真把测试库当正式库启动；但文件被覆盖本身必须喊出来——否则现象是
    "体检报告莫名其妙变了"，没有任何地方会红。
    """
    import app
    try:
        real_dir = os.path.normcase(os.path.abspath(str(app.STATE_DIR)))
        target = os.path.normcase(os.path.abspath(str(path)))
        root = os.path.normcase(os.path.abspath(str(app.CFG.get("root") or "")))
        temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    except Exception:                       # 路径算不出来就不拦，交回正常流程
        return False
    if os.path.dirname(target) != real_dir:
        return False                        # 写到 tmp_path 之类的隔离目录：放行
    return bool(root) and (root == temp or root.startswith(temp + os.sep))


def save(data, ctx=None):
    """一轮扫描结束后落盘快照。ctx 非空时先校验扫描上下文未变，防后台线程写穿。"""
    import app
    global _RESTORED_META
    if not data or not data.get("groups"):
        return False                       # 空库快照没有意义，也不覆盖用户已有快照
    if ctx is not None and app._ctx_stale(ctx):
        return False
    if _temp_lib_writes_real_state(snapshot_path()):
        # 不静默跳过：这是"测试写穿用户真实状态"的形状，必须留痕并带上调用栈。
        app.log.warning("拒绝把临时库的快照写进真实 _state（root=%s）：%s\n%s",
                        app.CFG.get("root"), snapshot_path(),
                        "".join(traceback.format_stack(limit=8)))
        return False
    head = _header(app.CFG.get("root", ""))
    if not head["tree"]:
        return False
    if not _atomic_write(snapshot_path(), dict(head, data=data)):
        return False
    _RESTORED_META = head
    return True


def restore():
    """启动时恢复 LIB。成功返回 data，失败返回 None（调用方回退原全量扫描）。"""
    import app
    global _RESTORED_META
    if app.state.lib["data"] is not None:
        return None
    # 索引与词条库是 LIB 的隐式依赖（入库记账 / 孤词条救援），必须一并就位
    try:
        app._index_load()
        app._prime_known_registry()
    except Exception:
        app.log.exception("恢复启动快照前的索引准备失败")
        return None
    try:
        with open(snapshot_path(), "r", encoding="utf-8") as f:
            p = json.load(f)
    except Exception:
        return None                        # 首次安装 / 文件损坏：静默走全量扫描
    head = _valid_head(p)
    if not head:
        return None
    data = _normalize(p["data"])
    if not data:
        return None
    with app.LIB_LOCK:
        app.state.lib["data"] = data
        app.state.lib["stale"] = False
    _RESTORED_META = head
    return data


def verify():
    """后台校验：快照仍与磁盘一致 → True（可跳过整轮扫描）。

    只比 root + tree：norm_v / arrival_v / originals_hash 已在 restore 判过，
    且都是进程内不会自行变化的值。"""
    import app
    head = _RESTORED_META
    if not head or app.state.lib["data"] is None:
        return False
    if head["root"] != str(app.CFG.get("root") or ""):
        return False
    return head["tree"] == tree_fingerprint(head["root"])


def summary():
    """给启动横幅用的一行说明；无快照时返回空串。"""
    import app
    data = app.state.lib.get("data")
    if not data or not _RESTORED_META:
        return ""
    n_g = len(data.get("groups") or [])
    n_w = sum(len(g.get("works") or []) for g in (data.get("groups") or []))
    return "%d 个社团 / %d 部作品" % (n_g, n_w)
