# -*- coding: utf-8 -*-
"""换源替换的「结算」：新包该叫什么名字、换完之后旧路径上的事实往哪搬（3.9.13）。

单列成模块而不是留在 `extlib_refetch` 里：那文件已经贴着有效代码上限（`quality_gate`
F005 的 400 行），而这里两件事与"搜 / 下 / 校验"毫无关系——一个是命名策略，一个是
收尾时的记录迁移。

**为什么要改名**：同一部作品换到别的站常不是同一份东西——汉化组、无修正/修正、DL版、
页数版本都在变，而这些差异恰好写在文件名里。沿用旧名字等于让作品名撒谎。
改名之后旧路径上按路径记着的东西（水印结论、works 行）必须一起搬，否则会留下
"指向已不存在文件的角标"，以及下一次扫描把这部当**新作品**入库（入库时间重置、
阅读进度/收藏/标签全丢）。
"""
import json
import os
import re
import threading

import common
from common import crawl_log as log

RENAME_FILE = os.path.join(common.STATE_DIR, "refetch_names.json")
_NAME_LOCK = threading.Lock()
_MAX_NAMES = 500          # 只留最近的改名，别让历史链接把状态文件撑大

# 站点偶尔只给占位名（`aid123`、`42`）：拿它改名等于把好好的作品名毁掉
_JUNK_STEM = re.compile(r"^(?:aid|jm|eh|nh|nhentai|ehentai|gid)\s*\d+$", re.I)


def _usable_stem(stem):
    """这个文件名像不像"作品名"？不像就别拿来改名（宁可只换包）。"""
    s = str(stem or "").strip()
    if len(s) < 3 or s.isdigit() or _JUNK_STEM.match(s):
        return False
    return s.lower() not in ("download", "untitled", "unknown", "no title")


def swap_name(old_path, got):
    """替换后新包叫什么：**以新源自己的文件名为准**，但要先规范化。

    同名（含只有大小写差异）→ 返回旧路径（就地覆盖）；碰撞同目录另一部作品
    → `(2)` 顺延，绝不覆盖；新名是 `aid123` 这类占位名 → 不改名。

    **为什么要规范化**（3.9.34）：下载器给的名字是站点原始形态——汉化组挂前面、
    原作写日文、`｜` 当分隔符。直接采用等于把外部库/主库的作品名往脏处改，
    而且换一次源就固化一遍：`[山樱汉化] (C91) [Rico-ba] 标题` 永远回不到
    `(C91) [Rico-ba] 标题 【山樱汉化】`。规范化失败（解析不出标题）就退回原 stem，
    宁可名字脏一点也不能把文件挪成空名。
    """
    base = os.path.basename(str(got or ""))
    stem, ext = os.path.splitext(base)
    stem = _normalize_stem(stem)
    if not _usable_stem(stem):
        return old_path
    # 扩展名一律**沿用旧包的**：外部库扫描只认 `.zip`，换成 `.cbz` 会让这部凭空消失；
    # 而下载器偶尔落 .rar（校验读不出页就会被拒，到不了这里）也不该改后缀。
    ext = os.path.splitext(old_path)[1] or ".zip"
    dest = os.path.join(os.path.dirname(old_path), stem + ext)
    if os.path.normcase(dest) == os.path.normcase(old_path):
        return old_path
    return common.unique_path(dest)


def _normalize_stem(stem):
    """下载器给的文件名主干 → 规范名主干。引擎不可用/解析不出时原样返回。"""
    try:
        import app
        norm = app.normalize_filename(stem, "")
        if not norm:
            return stem
        return app._sanitize_full_name(norm + ".zip")[:-4] or stem
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：新文件名规范化失败，沿用原名：%s" % str(e)[:60])
        return stem


def name_suffix(renamed, name_new):
    """成功文案的后缀：只有真改名了才提，别在同名替换时多嘴。"""
    return "，已改名为「%s」" % name_new if renamed else ""


def after_replace(old, new="", scope="extlib"):
    """替换后收尾：清页名缓存、清收件箱那行幽灵登记、重新检测水印。

    `new` 是新包落地后的路径（改名后可能不等于 `old`）。
    `scope` 是替换目标的归属：`"extlib"`（外部库目录）/ `"main"`（主库，作品在 works 里）。
    主库要多一步——**索引里的大小/页数/封面全是旧的**，不刷新的话界面上这一部还是
    "40 页 12MB"，点进去却是新包，直到下一次全量重扫才对上。

    水印这一步不能省：换源的目标就是"换掉带水印的那份"，但替换来的包是不是真的干净、
    有没有换成另一版照样带水印的，只有重测一次才知道。命中会立刻挂上角标，
    换成干净包则会把角标摘掉（`_record` 里「未命中且有旧记录」就走删除）。
    """
    new = new or old
    moved = os.path.normcase(new) != os.path.normcase(old)
    try:
        from routes import extlib as ex
        ex._forget_pages(old)
        if moved:
            ex._forget_pages(new)
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：清页名缓存失败：%s" % str(e)[:60])
    if moved:
        _move_old_facts(old, new)
    if scope == "main":
        _refresh_main_index(new)
    try:
        import app
        with app.SCAN_LOCK:
            app._inbox_sync()
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：收件箱同步失败（不影响替换本身）：%s" % str(e)[:60])
    # 分区标签必须在**排重测之前**摘：重测是异步的，万一新源照样带水印，
    # `watermark._record` 命中后会把标签挂回来；反过来先 submit 再摘，就可能把
    # 刚挂上的标签又摘掉（角标还在、分区里却没有——两边对不上）。
    _drop_wm_zone(new)
    try:
        from services import watermark
        watermark.submit([new], "replace")
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：水印检测入队失败（不影响替换本身）：%s" % str(e)[:60])


def _drop_wm_zone(new):
    """换源收尾：先把这部从「含水印」同人分区摘掉，不等后台重测（3.9.16 报障修复）。

    之前只做了"重测 → 角标消失"，而分区是 `work_tags` 里的 `original='含水印'` 标签
    聚合出来的，标签没人摘，作品就一直留在分区里。用户看到的正是
    "换源去水印成功了，却没移出组外"。
    """
    try:
        from services import watermark_zone
        watermark_zone.drop(new)
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：同步「含水印」分区失败（不影响替换本身）：%s" % str(e)[:60])


def _refresh_main_index(new):
    """主库作品换了包：把这一部从索引里"重新认一遍"。

    走 `_lib_touch()` 而不是直接改 works 行：页数/封面/作者词条都来自扫描器，
    自己拼一遍必然和扫描口径漂移（3.9.8 就吃过"手写路径迁移漏字段"的亏）。
    SWR 语义下旧数据显示到后台重扫完成，用户最多晚一两秒看到新页数。
    """
    import app
    try:
        app._lib_touch()
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：主库索引刷新失败（文件已替换，下次扫描会补上）：%s" % str(e)[:60])


def _move_old_facts(old, new):
    """改名后把"按路径记着"的事实搬到新路径：水印结论 + works 行（若在主库）。"""
    try:
        from services import watermark
        watermark.forget(old)          # 旧路径已经不对应任何文件，留着只会变成幽灵角标
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：清理旧水印结论失败：%s" % str(e)[:60])
    try:
        from services import db_sync
        db_sync.rename_work_path(old, new)
    except Exception as e:                                   # noqa: BLE001
        log("重新获取：迁移作品行失败（外部库作品本就不入库，可忽略）：%s" % str(e)[:60])


# ---------------------------------------------------------------
# 改名映射（3.9.15）：旧链接跨重启、跨后续任务仍能找到当前文件
# ---------------------------------------------------------------

def _load_names():
    try:
        with open(RENAME_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def remember_rename(group, old, new):
    """换源改名成功后记一笔 `社团/旧名 → 新名`。

    `extlib_refetch._JOB` 只在内存里：面板一重启、或下一部作品开始替换，旧任务快照
    就没了。而浏览器历史 hash、APP 回跳参数里存的还是旧名——届时 term 会 404，
    横幅卡在「读取中…」。落盘一份映射，让这些旧链接始终能对上磁盘上的文件。
    """
    key = "%s/%s" % (str(group or ""), str(old or ""))
    if not old or not new or old == new or key == "/":
        return
    with _NAME_LOCK:
        d = _load_names()
        d[key] = new
        while len(d) > _MAX_NAMES:
            d.pop(next(iter(d)))          # dict 保序：丢最早的一条
        try:
            os.makedirs(os.path.dirname(RENAME_FILE) or ".", exist_ok=True)
            tmp = RENAME_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, sort_keys=True)
            os.replace(tmp, RENAME_FILE)
        except OSError as e:
            log("改名映射写入失败（不影响替换本身）：%s" % str(e)[:60])


def renamed_work(group, old):
    """查旧名对应的现名；没有映射返回空串。"""
    with _NAME_LOCK:
        return _load_names().get("%s/%s" % (str(group or ""), str(old or "")), "")
