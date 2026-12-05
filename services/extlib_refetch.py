# -*- coding: utf-8 -*-
"""services/extlib_refetch.py —— 外部库「重新获取」：换到更好的源，下载后替换原包。

为什么单独成模块：`routes/extlib.py` 已经用到行数预算，且这里的匹配/替换逻辑与
HTTP 无关——测试可以直接打桩站点层，不必起 flask。

**两种起法，共用同一套"下载 → 校验 → 替换"**：
  * `start()`（自动，3.9.0）：按裸标题跨站搜一轮，自动挑相似度最高的候选；
  * `start_pick()`（人工，3.9.1）：用户在「搜索下载器」里自己选站点、自己挑源，
    这里只负责把选中的那一个下回来替换——不再替用户判断"像不像"。

自动流程：
  1. 裸标题：`djc_parse.analyze_filename` 的 `title`（已去掉 [社团][翻译组][DL版] 等标签）；
  2. 搜索：按可用站点逐个搜（wnacg 有自己的多域名兜底，其余走 `crawl_probe_sites`）；
  3. 打分：裸标题归一化后算相似度，社团名出现在候选标题里再加分；
  4. 下载：选中的站点整本下到收件箱；
  5. 校验：页数不得少于原包、分辨率不得低于原包（体积只在像素相同时当辅助判据）；
  6. 替换：原包移进 `_rescue/extlib-replace-<时间>/`，新包改名占用原路径。

人工流程（`start_pick`）跳过 2~3：源是用户点出来的，剩下的 4~6 完全一致。校验没过时
不硬换，而是回 `needForce`，前端确认后带 `force` 再下一次（人已经看过卡片，有权拍板）。

只动外部库目录：外部库的作品在主库里没有 works 行，替换不牵动元数据库、不记阅读进度。
若这部同时已在主库（exists），主库那份是独立副本，不受影响——结果里会写明。
"""
import os
import shutil
import threading
import time

import common
from common import crawl_log as log
from common import humanize_net_error
from services import crawl_probe_sites as sites
from services import refswap
# 标题匹配的纯函数在 services/refmatch.py；这里再导出同名面，
# `ref.search_term` / `ref.similarity` 这类既有调用点（含 tests）不用改。
from services.refmatch import (MIN_SCORE, MIN_TITLE_CJK, MIN_TITLE_LEN, _alt_terms,
                               _bare_name, _fragments, _norm, _same_work, _too_generic,
                               search_term, similarity)
from services.refsettle import after_replace as _after_replace
from services.refsettle import name_suffix, remember_rename, swap_name
# 3.9.31：包体检（页数/像素/体积）拆进 services/zipquality.py——主库也接入换源后
# 本文件有效代码顶到 404 行。保留这三个别名，既有调用点与测试打桩面一字不变。
from services import zipquality as _zq
_zip_stat, _dims, _verify = _zq.zip_stat, _zq.dims, _zq.verify
KEEP_RATIO, KEEP_RATIO_MIN = _zq.KEEP_RATIO, _zq.KEEP_RATIO_MIN
MAX_PER_SITE = 30         # 每站只取前 N 条候选：再多也不会更准，只更慢
SEARCH_BUDGET = 45.0      # 四站并行搜索的总时长上限（单站自身还有 30s 超时）
_SEARCH_PAGES = 1
# 同分时优先画质更好的站（E站/N站原图 > wnacg 转载 > JM 重压缩）
_SITE_ORDER = ("ehentai", "nhentai", "wnacg", "jmcomic")
_SITE_LABELS = {"wnacg": "wnacg", "jmcomic": "JM", "nhentai": "N站", "ehentai": "E站"}

# 旧包被阅读器占着时的成功文案：新包已就绪、任务算完成，落地等占用释放（见 services/refswap.py）
PENDING_MSG = "已下载并校验通过（%s）；原文件正被阅读器占用，退出阅读后自动完成替换"

_LOCK = threading.Lock()
_EH_WARNED = [False]      # E站 封禁提示只打一次（每部都打会把日志刷满）
_JOB = {
    "running": False, "phase": "", "message": "", "ok": False, "mode": "auto", "needForce": False,
    "group": "", "work": "", "term": "", "site": "", "aid": 0, "score": 0.0,
    "titleNew": "", "pagesOld": 0, "pagesNew": 0,
    "sizeOld": 0, "sizeNew": 0, "backup": "", "candidates": [], "tried": [],
    "bytes": 0, "bytes_total": 0, "cover": "",      # 监视面板：字节进度 + 源封面
    "started": 0, "finished": 0,
    "pendingSwap": False,    # 3.9.12：旧包被占用、新包在暂存区等落地（界面按"已完成"展示）
    "nameNew": "",           # 3.9.13：替换后作品改成的新名字（新源文件名去扩展名）
    "renamed": False,        # 是否真的改名了（同名替换为 False，界面别多嘴）
    "workNow": "",           # 3.9.15：磁盘上**此刻**的名字（改名后 = nameNew，否则 = work）
}


def _reset(path, group, work, term, scope="extlib"):
    _JOB.update({
        "running": True, "phase": "search", "message": "正在搜索同名作品…", "ok": False,
        "mode": "auto", "needForce": False, "scope": scope,
        "group": group, "work": work, "workNow": work, "term": term,
        "site": "", "aid": 0, "score": 0.0,
        "titleNew": "", "pagesOld": 0, "pagesNew": 0, "sizeOld": os.path.getsize(path),
        "sizeNew": 0, "backup": "", "candidates": [], "tried": [],
        "bytes": 0, "bytes_total": 0, "cover": "",
        "started": time.time(), "finished": 0, "pendingSwap": False,
        "nameNew": "", "renamed": False,
    })


def _job_scope():
    """当前任务的归属：`"extlib"`（外部库）/ `"main"`（主库）。收尾动作按它分叉。"""
    with _LOCK:
        return _JOB.get("scope") or "extlib"


def _set(**kw):
    with _LOCK:
        _JOB.update(kw)


def start(path, group, work, only_sites=None, scope="extlib"):
    """启动一次重新获取（立即返回）。同一时刻只允许一个。"""
    import djc_parse as dp
    info = dp.analyze_filename(work)          # 只取社团名（打分加权用）
    term = search_term(work)                  # 词条口径与人工换源一致
    if _too_generic(term):
        return {"ok": False, "message": "标题太短或太泛（「%s」），自动匹配不可靠，"
                                        "请到搜索下载器里手动挑" % term}
    with _LOCK:
        if _JOB["running"]:
            return {"ok": False, "message": "已有一个「重新获取」在跑，请等它结束"}
        _reset(path, group, work, term, scope)
        want = [s for s in (only_sites or _SITE_ORDER) if sites.site_available(s)]
        if not want:
            _JOB["running"] = False
            return {"ok": False, "message": "当前发行版没有任何可用的站点适配"}
        t = threading.Thread(target=_run, args=(path, group, work, term,
                                                info.get("circle") or group, want),
                             daemon=True)
        t.start()
    log("==== 外部库重新获取开始：%s / %s（裸标题「%s」）====" % (group, work, term))
    return {"ok": True, "job": status()}


def status():
    with _LOCK:
        snap = {k: (list(v) if isinstance(v, list) else v) for k, v in _JOB.items()}
    # 已运行/总耗时（与 crawl_pick.status 同口径）：结束后用 finished 冻结，不再一直涨
    started = snap.get("started") or 0
    end = snap.get("finished") or (time.time() if snap.get("running") else 0)
    snap["elapsed"] = max(0, int(end - started)) if started and end else 0
    return snap


def start_pick(path, group, work, cand, force=False, scope="extlib"):
    """按用户在搜索下载器里挑的源替换原包（立即返回，前端轮询 `status()`）。

    与 `start` 只差一处：**不搜、不打分**——源是人选的，替他再判一次"像不像"只会把
    对的源挡在门外。质量校验照做，没过先回 `needForce` 问一句，不硬换。

    `scope`（3.9.31）：`"main"` 表示目标在主库——替换后除了换包还要刷新索引
    （见 `refsettle.after_replace`）。
    """
    aid = str((cand or {}).get("aid") or "")
    if not aid.isdigit():
        return {"ok": False, "message": "没有指定要替换的源"}
    site = sites.site_of(cand.get("site") or "")
    if not sites.site_available(site):
        return {"ok": False,
                "message": "%s 适配未包含在此发行版中" % _SITE_LABELS.get(site, site)}
    one = {"site": site, "aid": int(aid), "title": str(cand.get("title") or ""),
           "pages": int(cand.get("pages") or 0), "token": str(cand.get("token") or ""),
           "cover": str(cand.get("cover") or ""),          # 监视面板的封面卡
           "score": 1.0, "bare": str(cand.get("title") or "")}
    with _LOCK:
        if _JOB["running"]:
            return {"ok": False, "message": "已有一个「重新获取」在跑，请等它结束"}
        _reset(path, group, work, search_term(work), scope)
        _JOB["mode"] = "pick"
        _JOB["cover"] = one["cover"]
        t = threading.Thread(target=_run_pick, args=(path, one, bool(force)), daemon=True)
        t.start()
    log("==== 外部库换源开始：%s / %s ← %s/%s%s ===="
        % (group, work, site, one["aid"], "（强制）" if force else ""))
    return {"ok": True, "job": status()}


def info(path):
    """「替换目标」的元信息：页数 / 体积 / 首中尾页尺寸（搜索下载器横幅要显示）。"""
    pages, size = _zip_stat(path)
    wh = _dims(path)
    return {"pages": pages, "size": size, "wh": [wh[0], wh[1]]}


def _short_err(e):
    """异常 → 给人看的三四个字（报告里要能一眼看出是网络问题还是别的问题）。"""
    name = type(e).__name__
    if name == "TimeoutError" or "timed out" in str(e).lower() or "timeout" in str(e).lower():
        return "超时"
    if "URLError" in name or "SSL" in str(e) or "Connection" in name:
        return "连接失败"
    return name


def _search_site(site, term):
    """一个站点的候选（统一结构）→ `(候选, 失败原因|None)`。

    失败原因让调用方分得清"这个站挂了"和"这个站确实没有这部"——两者都回空候选，
    不区分就会把网络故障记成"没有源"（3.9.22：31 条 no_source 里混着 N站 超时的）。
    """
    label = _SITE_LABELS.get(site, site)
    try:
        if site == "wnacg":
            from crawlers.wnacg_search import search_works
            _domain, rows, _total = search_works(term, pages=_SEARCH_PAGES)
            return [{"site": site, "aid": w["aid"], "title": w["title"],
                     "pages": int(w.get("pages") or 0), "token": ""}
                    for w in (rows or [])[:MAX_PER_SITE]], None
        d = sites.search(site, term, _SEARCH_PAGES)
        return [{"site": site, "aid": w["aid"], "title": w["title"],
                 "pages": int(w.get("pages") or 0), "token": w.get("token") or ""}
                for w in (d.get("works") or [])[:MAX_PER_SITE]], None
    except Exception as e:                                   # noqa: BLE001
        # E站 被封禁不是"搜不到"：整批都该跳过，日志只提醒一次（否则每部刷一行）
        if type(e).__name__ == "EHBanned":
            if not _EH_WARNED[0]:
                _EH_WARNED[0] = True
                log("重新获取：%s 不可用，本批跳过——%s" % (label, str(e)[:110]))
            return [], None                     # 主动跳过不算失败
        log("重新获取：%s 搜索失败：%s %s" % (label, type(e).__name__, str(e)[:80]))
        return [], "%s%s" % (label, _short_err(e))


def _search_all(want, term, failed=None):
    """并行搜所有站点，总时长封顶 SEARCH_BUDGET。

    串行时四个站各自超时会叠加成 2 分钟（实测"正在搜索…"挂 80 秒），
    而它们互不依赖——并行后只等最慢的那个。

    `failed` 传入 list 时收集**搜索失败**的站点名：超时/代理挂掉与"站上确实没有
    这部作品"在候选层面长得一样，不区分就会把网络故障记成"没有源"（3.9.22）。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    rows, pool = [], None
    # 3.9.16：JM 的 merge_pip_common() 会临时把 sys.modules['common'] 换成 pip 版，
    # 窗口期内别的线程 `from common import ...` 会拿到 pip 版并抛 ImportError
    # （实测四站并行时 E站 / N站 / wnacg 全挂，只剩偶尔命中的一路）。这里在
    # **开线程之前**先合并好——单线程窗口，没有并发 import；之后再调是幂等直返。
    if any(s == "jmcomic" for s in want):
        import common as _common
        _common.merge_pip_common()
    try:
        pool = ThreadPoolExecutor(max_workers=max(1, len(want)))
        futs = [pool.submit(_search_site, s, term) for s in want]
        for f in as_completed(futs, timeout=SEARCH_BUDGET):
            try:
                got, err = f.result()
            except Exception as e:                           # noqa: BLE001
                log("重新获取：站点搜索异常 %s" % str(e)[:60])
                continue
            rows += got
            if err and failed is not None:
                failed.append(err)
    except TimeoutError:
        log("重新获取：搜索总时长超过 %.0fs，用已返回的候选继续" % SEARCH_BUDGET)
    finally:
        if pool:
            pool.shutdown(wait=False)
    return rows


def _collect(term, circle, want, failed=None):
    """跨站搜一轮并按相似度排序。整串命中不足 3 条时，再补一轮片段搜索。

    过滤用 `_same_work`（硬判定同作）而不是 `score >= MIN_SCORE`：社团名加分是给
    **排序**用的，不能当成"同一部"的证据——同一社团的系列作，加分与高分都在。

    `failed` 透传给 `_search_all`，收"哪些站没搜成"（见那里的说明）。
    """
    import djc_parse as dp
    out = []
    rows = _search_all(want, term, failed)
    if len(rows) < 3:
        for alt in _alt_terms(term):
            rows += _search_all(want, alt, failed)
    for c in rows:
        bare = dp.analyze_filename(c["title"]).get("title") or c["title"]
        sc = similarity(term, bare)
        if circle and circle in c["title"]:
            sc += 0.06                     # 社团名对上了：同一社团的重名本子极少
        c["score"] = round(min(sc, 1.0), 3)
        c["bare"] = bare
        if _same_work(term, bare):
            out.append(c)
    rank = {s: i for i, s in enumerate(_SITE_ORDER)}
    out.sort(key=lambda c: (-c["score"], -c["pages"], rank.get(c["site"], 9)))
    seen, uniq = set(), []
    for c in out:                       # 同站同 aid 只留一条（搜索偶尔会回重复行）
        if (c["site"], c["aid"]) in seen:
            continue
        seen.add((c["site"], c["aid"]))
        uniq.append(c)
    return uniq


def _download(cand, on_progress=None):
    """下载候选包，返回 (路径|None, 失败原因)。

    站点下载器的落盘目录固定是**收件箱**，但换源的候选包是临时产物——下完立刻
    搬进 `_cache/refetch_stage/`，否则它会混进"待入库作品"里冒充用户下载的东西
    （2026-11-14 攒了 6 个，用户当场质问"我备份到你收件箱了？"）。

    `on_progress(got, total)` 直接透给站点下载器：换源的监视面板要画字节进度，
    与搜索下载器那张看板同一套字段。
    """
    if cand["site"] == "wnacg":
        from services import crawl_pick
        got, err = crawl_pick._download("wnacg", "", cand["aid"], cand["title"],
                                        on_progress=on_progress)
    else:
        got, err = sites.download(cand["site"], cand["aid"], cand["title"],
                                  token=cand.get("token", ""), on_progress=on_progress)
    return (_stage_out(got) if got else got), err


def _stage_out(zip_path):
    """把候选包从收件箱搬进换源暂存目录，返回新路径（搬不动就原样返回）。

    为什么不直接让下载器写别的目录：落盘目录由各站点下载器自己决定（wnacg 走
    `crawl_pick`、其余走 `crawl_probe_sites`），改一处会漏其他。搬一次最省事；
    搬不动（文件被占用）时退回原行为，不让换源因此失败。
    """
    try:
        stage = os.path.join(common.APP_DIR, "_cache", "refetch_stage")
        os.makedirs(stage, exist_ok=True)
        _purge_stage(stage)
        dest = common.unique_path(os.path.join(stage, os.path.basename(zip_path)))
        shutil.move(zip_path, dest)
    except (OSError, shutil.Error):
        log("换源候选包搬进暂存区失败，仍留在收件箱：%s" % zip_path)
        return zip_path
    _move_meta(zip_path, dest)
    return dest


_STAGE_MAX_AGE = 7 * 86400        # 换源被强杀时包会留在暂存区，一周后自动清


def _purge_stage(stage):
    """清掉一周前的暂存残留。正常路径下包非删即搬，留下的一定是异常中断的。"""
    try:
        for ent in os.scandir(stage):
            if ent.is_file() and ent.stat().st_mtime < time.time() - _STAGE_MAX_AGE:
                os.remove(ent.path)
    except OSError:
        pass


def _move_meta(old_zip, new_zip):
    """旁注跟着包一起搬；搬不走就直接删（换源候选的旁注没有保留价值）。"""
    try:
        mp = old_zip + ".meta.json"
        if os.path.isfile(mp):
            shutil.move(mp, new_zip + ".meta.json")
    except (OSError, shutil.Error):
        _drop_meta(old_zip)


def _rescue_root():
    """备份根（`_app/_rescue`）。单独成函数是为了测试能把它指到 tmp——
    替换流程必须真的搬文件，不能只靠打桩假装搬过。"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_rescue")


def _replace(old, new, dest=None):
    """原包进 _rescue、新包落到 `dest`（默认旧路径）。返回 `(备份路径, 是否待交换)`。

    旧包被占用（阅读页握着压缩包句柄，Windows 上会挡住改名）时**不再抛异常**：
    新包入队等占用释放，旧包原地继续可读——见 `services/refswap.py`。
    """
    with _LOCK:
        group, work = _JOB.get("group") or "", _JOB.get("work") or ""
        scope = _JOB.get("scope") or "extlib"
    return refswap.swap_or_queue(old, new, _rescue_root(), group, work, dest or old, scope)


def resume_pending():
    """把积压的延后替换推一把（面板启动、用户退出阅读时调用）。返回本次落地条数。"""
    done = refswap.try_all(_after_replace)
    refswap.start(_after_replace)
    return done


def _finish(ok, msg, **kw):
    _set(running=False, ok=ok, message=msg, finished=time.time(), **kw)


def _note_tried(cand, ok, note):
    """记下"这个候选试过、结论是什么"——最终提示要能说清为什么没换。"""
    with _LOCK:
        _JOB["tried"].append({"site": cand["site"], "aid": cand["aid"],
                              "score": cand["score"], "ok": ok, "note": note})


def _drop_meta(zip_path):
    """删掉下载时落在 zip 旁边的 `<zip>.meta.json`（换源候选包的旁注用完即弃）。"""
    if not zip_path:
        return
    try:
        os.remove(zip_path + ".meta.json")
    except OSError:
        pass


def _drop_pkg(zip_path):
    """丢弃换源候选包，连同它旁边的旁注。

    候选包只是临时产物：校验没过要删，换成功也要被搬进外部库，两种情况下
    那张旁注都会变成收件箱里的孤儿（2026-11-15 堆了 122 个 nhentai 的）。
    中央索引 `_state/work_sources.json` 仍有记录，来源追溯不受影响。
    """
    if zip_path:
        try:
            os.remove(zip_path)
        except OSError:
            pass
    _drop_meta(zip_path)


def _try_one(cand, old_pages, old_size, old_wh, path, force=False):
    """试一个候选：下载 → 校验 → 替换。返回 (状态, 说明, 备份路径)；状态 = ok / skip。"""
    label = _SITE_LABELS.get(cand["site"], cand["site"])
    _set(phase="download", site=cand["site"], aid=cand["aid"], score=cand["score"],
         titleNew=cand["title"], bytes=0, bytes_total=0,
         message="正在从 %s 下载（相似度 %.0f%%）…" % (label, cand["score"] * 100))
    got, err = _download(cand, _progress_cb())
    if not got:
        log("重新获取：%s/%s 下载失败：%s" % (cand["site"], cand["aid"], err))   # 原文进日志
        reason = humanize_net_error(err)          # 界面只要一句人话
        _note_tried(cand, False, reason)
        return "skip", reason, ""
    _set(phase="verify", message="正在校验（页数只作提示、不拦）…")
    ok, note, hard = _verify(old_pages, old_size, old_wh, got)
    if not ok and (hard or not force):
        _drop_pkg(got)              # 不合格的包别留在收件箱里（旁注一起删）
        _note_tried(cand, True, note)
        if not hard:
            _set(needForce=True)        # 人工换源：前端确认后可带 force 再来一次
            log("重新获取：%s 校验没过，等用户确认强换：%s" % (cand["site"], note))
        return "skip", note, ""
    if not ok:
        note += "（已确认强制替换）"
    _note_tried(cand, True, "已替换：" + note)
    # 3.9.13：新源可能换了汉化组/修正状态/版本，名字要跟着换（见 swap_name）
    dest = swap_name(path, got)
    renamed = os.path.normcase(dest) != os.path.normcase(path)
    name_new = os.path.splitext(os.path.basename(dest))[0]
    _set(phase="replace", pagesNew=_zip_stat(got)[0], sizeNew=os.path.getsize(got),
         nameNew=name_new if renamed else "", renamed=renamed,
         message="校验通过（%s），正在替换原包…" % note)
    bak, pending = _replace(path, got, dest)
    _drop_meta(got)            # 包已搬进外部库/暂存区，旁注留在收件箱只会变垃圾
    if pending:
        # 新包已经落进暂存区、旧包原地可读：任务算成功，落地交给后台（退出阅读时也会推一把）
        _set(phase="wait",
             message="新包已就绪；原文件正被阅读器占用，退出阅读后自动完成替换")
        return "pending", note + name_suffix(renamed, name_new), ""
    _after_replace(path, dest, _job_scope())
    if renamed:
        # 看板/回跳链接里存的仍是**发起时的旧名**（work）。文件已经改名，之后任何
        # 拿旧名来问"当前包规格"的请求都会 404 → 横幅卡在读取中、看板初始化不了。
        # 另存一份"现在的名字"下发给两端；work 保持旧值供本次任务的页面比对。
        _set(workNow=name_new)
        snap = status()
        remember_rename(snap.get("group"), snap.get("work"), name_new)
    return "ok", "%s 的版本（%s）%s" % (label, note, name_suffix(renamed, name_new)), bak


def _progress_cb():
    """下载字节回调（0.3s 节流）：监视面板每 1.2s 轮询一次，更密的更新没人看。"""
    last = [0.0]

    def cb(got, total):
        now = time.time()
        if now - last[0] < 0.3 and (total or 0) != (got or 0):
            return
        last[0] = now
        _set(bytes=int(got or 0), bytes_total=int(total or 0))
    return cb


def _run(path, group, work, term, circle, want):
    try:
        old_pages, old_size = _zip_stat(path)
        old_wh = _dims(path)
        _set(pagesOld=old_pages)
        if _too_generic(term):
            _finish(False, "标题太短或太泛（「%s」），自动匹配不可靠，"
                           "请到搜索下载器里手动挑" % term)
            return
        cands = _collect(term, circle, want)
        _set(candidates=cands[:8], phase="pick",
             message="命中 %d 个候选，正在挑选…" % len(cands))
        if not cands:
            _finish(False, "没有找到标题一致到可自动替换的作品（搜的是「%s」）；"
                           "请到搜索下载器里手动挑" % term)
            return
        why, best = "", cands[0]
        for cand in cands[:3]:                 # 最多试 3 个：同分时按站点画质排序
            state, note, bak = _try_one(cand, old_pages, old_size, old_wh, path)
            if state == "ok":
                _finish(True, "已用 %s 替换；原包备份在 %s"
                        % (note, os.path.relpath(bak, os.path.dirname(path))))
                return
            if state == "pending":
                _finish(True, PENDING_MSG % note, pendingSwap=True)
                return
            best, why = cand, note
        tried = status()["tried"][:3]
        reasons = "；".join("%s：%s" % (_SITE_LABELS.get(t["site"], t["site"]),
                                       t["note"] or "失败") for t in tried) or (why or "质量不达标")
        _finish(False, "找到 %d 个候选但都不适合替换 —— %s" % (len(cands), reasons),
                site=best["site"], aid=best["aid"], titleNew=best["title"])
    except Exception as e:                                   # noqa: BLE001
        log("重新获取异常终止：%s %s" % (type(e).__name__, str(e)[:120]))
        _finish(False, "重新获取异常终止：%s" % humanize_net_error(e))


def _run_pick(path, cand, force):
    """人工选定的那一个源：下载 → 校验 → 替换。没有候选队列，也不偷偷换人挑的源。"""
    try:
        old_pages, old_size = _zip_stat(path)
        old_wh = _dims(path)
        _set(pagesOld=old_pages)
        if not old_pages:
            _finish(False, "原包读不出页（可能已损坏），先确认原文件再换源")
            return
        state, note, bak = _try_one(cand, old_pages, old_size, old_wh, path, force)
        if state == "ok":
            _finish(True, "已替换：%s" % note, backup=bak)
        elif state == "pending":
            _finish(True, PENDING_MSG % note, pendingSwap=True)
        else:
            # 失败时讲清是哪个站点：看板上只有一条 message，不写站点就不知道换谁
            _finish(False, "%s：%s" % (_SITE_LABELS.get(cand["site"], cand["site"]),
                                       note or "替换失败"))
    except Exception as e:                                   # noqa: BLE001
        log("外部库换源异常终止：%s %s" % (type(e).__name__, str(e)[:120]))
        _finish(False, "换源异常终止：%s" % humanize_net_error(e))
