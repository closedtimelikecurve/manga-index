# -*- coding: utf-8 -*-
"""services/watermark.py —— 页脚水印检测（OCR）与结果表。

**为什么用 OCR 而不是图像特征**：水印本身是文字（`jmcomic` / `禁漫天堂 18comic.org`），
而且常常淡到与画面同色。两种"猜"的路子都实测过、都不可用：
  * 规则法（低饱和亮块 + 贴底）：召回 50% / 误报 23%——白色对话框、高光全被当成水印；
  * 模板匹配（拿裁出来的横幅做 matchTemplate）：正负样本分数完全重叠，无可用阈值；
  * OCR：正样本 78% 命中，抽查"误报"逐张看图后**全是真水印**（旧扫描漏检），可以落地。
白字水印印在白底页上本来就看不见（也不需要标），所以渲染成黑白的页偶尔漏检可以接受。

判定分两级：
  * 严格字样（`jmcomic` / `18comic` / `禁漫` / OCR 常见变体 `jmc` `meomic` `1bcomic`）→ 直接算；
  * 宽松的裸 `comic` → 还要求文本框窄而长且贴近页底（画面里出现杂志名不算水印）。

两路检测（3.9.7 起缺一不可）：
  * `probe_page`：页底条带 OCR——认实心/半透明的 `jmcomic`、`禁漫天堂` 横幅；
  * `probe_logo`：页底右下角的**空心描边 logo**（`jmc⊕mic`）边缘模板匹配——那一版
    OCR 完全认不出（五种预处理最好只出 `jmicon` 残片），只能靠图形。

**检测有三个入口**（3.9.9 起"入库即检测"，不再依赖手动跑脚本）：
  * 扫描：`services/db_sync.sync_scan` 把新入库 / mtime 变了的包 `submit()` 进来；
  * 导入：`routes/extlib_import._import_one` 把刚移进主库的包 `submit()`；
  * 替换：`services/extlib_refetch._after_replace` 换源后 `submit()` 重测一次
    （换成干净包要摘角标，换成"另一版照样带水印"的要挂上）。
  离线整库扫仍走 `scripts/scan_watermark.py`（首次建表 / 换检测规则后重扫）。
"""
import json
import logging
import os
import re
import threading
import time
import zipfile

import cv2
import numpy as np

import common

STATE_FILE = os.path.join(common.STATE_DIR, "watermark.json")
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
# 「临时同人分区」的名字：仍带水印、且各站换不到干净源的作品归到这里。
# 它由 work_tags 的 original 标签聚合而成（不写进 config 的 originals 词条库），
# 所以作品一旦被清空/换源干净，分区会自己消失——这正是"临时"的意思。
ZONE = "含水印"
BAND = 0.10          # 只扫页底 10%（水印最上沿约 5% 页高，留一倍余量）
# 抽样页：**必须包含封面（0）**。JM 的水印常常只盖在封面/跨页大图上，
# 只抽 35%/75% 两页内页会整部漏掉（3.9.7 报障：新导入的三部里两部带水印，
# 一部都没报出来——实测那两部的水印分别只在封面和一张跨页上）。
SAMPLE = (0.0, 0.35, 0.75)
REC_SCALE = 2.0      # 候选块放大倍数：识别网络按 48px 高设计，水印原字高只有 20~30px

# 「JM 描边 logo」那一版水印：`jmc⊕mic`（中间是个小眼睛），白色空心描边、
# 贴右下角、约 205×47 px。OCR 对它**完全无解**——raw / top-hat / 填实 / 放大
# 全试过，最好只能认出 `jmicon`、`mcon` 这类残片，而按残片模糊匹配又会把
# 汉化组的灯塔水印误判成 jmcomic（实测「欶澜 ShoreKline」被认成 jmicon）。
# 所以这一版改用**边缘图模板匹配**：固定图形 + 固定位置，实测正样本 0.58~0.98、
# 负样本 ≤0.22（8 部封面 + 各 2 内页），阈值 0.45 有足够间隔。
LOGO_TPL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watermark_logo.png")
LOGO_BAND = 0.15     # logo 上沿约在页高 89% 处，比 OCR 的条带略高一点
LOGO_MIN = 0.45
# 尺度档：模板按 1280 宽页取的。JPEG 重压/页宽不同都会让最优尺度偏 10% 以上
# （实测差 5% 分数就从 0.98 掉到 0.23），所以档位密一些，别只给整倍。
LOGO_SCALES = (0.6, 0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.25, 1.4,
               1.6, 1.8, 2.0, 2.3, 2.6)

# 严格字样：这些字符串只可能来自水印
_STRICT = re.compile(r"(18comic|1bcomic|jbcomic|jmcomic|jmc0mic|jmc|jmeomic|meomic|禁漫)", re.I)
# 宽松的裸 `comic`：**不是见到 comic 就算**，得看到底是不是"站点域名"的写法。
# 旧写法 `re.compile("comic")` 把同人展的封面标识一律算成水印——`20190811COMICKET96`
# （Comic Market 96）、`COMIC CITY 143`、`COMIC MARKET 105`、`COMIC☆24` 全都命中，
# 它们又恰好横排、又贴着页底，宽高比那条门槛拦不住。3.9.17 报障现场就是这部：
# 换源换成干净包后重测，识别文本是 `20190811COMICKET96`，判成 white，
# 于是角标和「含水印」分区都还挂着。
_COMIC = re.compile(r"comic", re.I)

_CACHE = {"stamp": 0.0, "map": {}, "checked": 0.0, "gen": 0, "mt": {}}
_CACHE_TTL = 5.0     # 秒：卡片渲染一次请求要查几千次，不能每次都 stat 文件
_ENGINE = None
_ENGINE_LOCK = threading.Lock()
_TPL = None          # 描边 logo 模板（首次用时读盘，之后进程内共享）


def _engine():
    """OCR 引擎**进程内共享一份**（首次创建约 1~2 秒）。

    实测三条路：Windows 多进程 3.9s/部（比串行还慢，起子进程要重新加载模型）；
    每线程一份 0.79s/部（每线程都要加载一次模型）；共享一份 + 12 线程 0.65s/部。
    RapidOCR 在 onnxruntime 上并发调用是安全的（同一批文件多线程与串行结果逐条一致），
    这里只加一把创建锁，调用不加锁——加锁就退回串行了。"""
    global _ENGINE
    if _ENGINE is None:
        with _ENGINE_LOCK:
            if _ENGINE is None:
                from rapidocr_onnxruntime import RapidOCR
                try:
                    _ENGINE = RapidOCR(params={
                        "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                        "EngineConfig.onnxruntime.inter_op_num_threads": 1})
                except (TypeError, ValueError):      # 版本不支持这两个键就退回默认
                    _ENGINE = RapidOCR()
    return _ENGINE


def norm(path):
    return os.path.normcase(os.path.abspath(str(path or "")))


# ---------------------------------------------------------------
# 结果表
# ---------------------------------------------------------------
def load():
    """读结果表（文件 mtime 变化才重载；5 秒内直接吃缓存）。

    卡片列表一次请求要查几千次，每次都 `getmtime` + JSON 解析会成为热点；
    扫描任务写完后最多 5 秒就能看到新结果——够用。
    """
    now = time.time()
    if _CACHE["map"] and now - _CACHE["checked"] < _CACHE_TTL:
        return _CACHE["map"]
    _CACHE["checked"] = now
    try:
        stamp = os.path.getmtime(STATE_FILE)
    except OSError:
        return _CACHE["map"]
    if stamp == _CACHE["stamp"]:
        return _CACHE["map"]
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") or {}
    except (OSError, ValueError):
        return _CACHE["map"]
    _CACHE["stamp"] = stamp
    _CACHE["map"] = items
    _CACHE["gen"] = int(data.get("generated") or 0)
    return items


def save(items, scanned=0):
    """整表覆盖写（先写 tmp 再 replace，读端不会读到半个文件）。"""
    _write_data({"version": 1, "generated": int(time.time()), "scanned": int(scanned),
                 "hit": len(items), "items": items})


def _read_data():
    """直接读盘上的整份结果（**绕过 `load()` 的 5 秒缓存**）。

    增量写入必须拿到最新快照：worker 线程与"卡片在查表"是两条并发路径，
    走缓存会把别人的写入覆盖回去。
    """
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_data(data):
    os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, STATE_FILE)
    # 两个缓存位都要清：只清 stamp 的话，`load()` 开头那条 5 秒 TTL 仍会先把旧 map 返回
    # （写完之后卡片还要等 5 秒才更新，入库自动检测时表现为"标了但没角标"）。
    _CACHE["stamp"] = 0.0
    _CACHE["checked"] = 0.0


def kind_of(path):
    """'white' / 'banner' / ''（表里没有也返回空——没扫过就当没有，不阻塞任何接口）。

    **表里有记录、但文件已经不是当初检测的那一份时，同样返回空**：换源替换成功后
    角标要立刻消失，不能等后台重测完（3.9.10 报障：外部库换掉带水印的包，
    角标一直挂着）。旧结论对不上当前文件时顺手排一次后台补测。
    """
    hit = load().get(norm(path))
    if not hit:
        return ""
    kind = str(hit.get("k") or "") if isinstance(hit, dict) else str(hit)
    if kind and _changed(hit, path):
        _stale(path)
        return ""
    return kind


def _changed(hit, path):
    """这条结论是否已经不对应当前文件（被换源替换 / 手工覆盖过）。

    记录里的 `m` 是**检测那一刻**文件的修改时间；对不上就是另一份文件。
    3.9.10 之前写的老记录没有 `m`，退一步拿整表生成时刻兜底：文件比表还新，
    说明它是那次检测之后才换进来的，结论同样不算数。
    """
    cur = _mtime(path)
    if not cur:
        return False        # 读不到文件（离线盘）：沿用旧结论，别让整库角标乱跳
    old = hit.get("m") if isinstance(hit, dict) else None
    if old:
        try:
            return int(old) != cur
        except (TypeError, ValueError):
            # 记录被外部工具改坏（`m` 不是数字）：当过期处理。
            # 这里抛异常会让整页卡片列表 500——一部脏记录不该拖垮整个分区。
            return True
    return cur > int(_CACHE.get("gen") or 0)


def _mtime(path):
    """文件修改时间（5 秒缓存：一次渲染要查几千部，stat 不能每次都做）。"""
    now = time.time()
    key = norm(path)
    box = _CACHE.setdefault("mt", {})   # 测试会把 _CACHE 整体换掉，别假设键都在
    got = box.get(key)
    if got and now - got[1] < _CACHE_TTL:
        return got[0]
    try:
        cur = int(os.path.getmtime(path))
    except OSError:
        cur = 0
    if len(box) > 8000:
        box.clear()          # 别随浏览范围无限长
    box[key] = (cur, now)
    return cur


_STALE = {"at": 0.0, "n": 0}
_STALE_PER_MIN = 20      # 结论过期的补测速率上限


def _stale(path):
    """结论过期：角标先撤（由 `kind_of` 返回空做到），再排一次后台补测。

    限流是必须的——一次渲染会摸上千部，全塞进队列就要跑一个多小时的 OCR，
    还会和阅读抢 CPU。这一分钟没排上的，下次打开页面会再触发。
    """
    now = time.time()
    if now - _STALE["at"] > 60:
        _STALE["at"], _STALE["n"] = now, 0
    if _STALE["n"] >= _STALE_PER_MIN or pending() > 32:
        return
    _STALE["n"] += 1
    submit([path], "stale")


def has(path):
    return bool(kind_of(path))


# ---------------------------------------------------------------
# 单张判定
# ---------------------------------------------------------------
def _band(img):
    """页底条带（**原分辨率、不缩放**：缩小会把 20~30px 的淡字糊掉，实测缩到 900 宽后一条也识别不出）。"""
    h = img.shape[0]
    return img[int(h * (1 - BAND)):]


def _comic_site(plain):
    """裸 `comic` 是不是"站点水印"的写法（而不是同人展标识 / 作品说明）。

    真水印 = `jmcomic` / `18comic` 这一族，以及它们的 OCR 变体（`jncomic`、`mcomic`、
    `i8comic.org`、`sscomic.club`、`Bcomic`）——共同点是 comic **前面最多三两个字符、
    后面要么什么都没有、要么是域名后缀**（`.org` / `.club`，OCR 常把 o 认成 0）。
    反例有两类，都不该判：
      * 同人展标识：`COMICKET` / `COMICCITY143` / `COMICMARKET105` 后面拖着一长串字母；
      * 作品说明：封面右下角 `R-18 ADULT ONLY / ORIGINAL COMIC`、书脊上的
        `ORIGINAL KEMOMIMI COMIC`——OCR 往往只框出最后那个 `COMIC`，**前面什么都没有**。
    所以光秃秃一个 `comic` 一律不判：它是杂志名/说明文字最常见的形态，而当水印用时
    几乎总带着 `jm` / `18` / 域名——那部分由 _STRICT 与下面的前缀/后缀判据覆盖。
    """
    for m in _COMIC.finditer(plain):
        if m.start() > 3:                 # 前缀太长：20190811COMICKET96
            continue
        rest = plain[m.end():]
        if rest and not rest.startswith("."):
            continue                      # 后面还跟着词：COMICKET / ORIGINAL COMIC
        if not rest and m.start() == 0:
            continue                      # 光秃秃的 "comic"
        return True
    return False


def _judge(text, box):
    plain = str(text or "").replace(" ", "")
    if _STRICT.search(plain):
        return "banner" if re.search(r"18comic|1bcomic|禁漫", plain, re.I) else "white"
    if _comic_site(plain) and box[2] / float(max(1, box[3])) > 2.6:
        return "white"
    return ""


def probe_page(img):
    """整条带送识别（检测 + 识别）。不缩放的 10% 条带实测召回最高。"""
    if img is None:
        return "", ""
    band = _band(img)
    # 全白条带：白字水印在上面本来就看不见，识别也没东西可认——直接跳过省时间
    if band.size and float(band.mean()) > 246:
        return "", ""
    res, _e = _engine()(band, use_det=True, use_cls=False, use_rec=True)
    bh = band.shape[0]
    for item in res or []:
        box, text = item[0], str(item[1] or "")
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        hgt, wid = max(ys) - min(ys), max(xs) - min(xs)
        if hgt <= 0 or hgt > bh * 0.55 or wid < 60:
            continue
        if max(ys) < bh * 0.45:            # 水印贴页底：文本框底边必须在条带下半部
            continue
        kind = _judge(text, (0, 0, wid, hgt))
        if kind:
            return kind, text
    return "", ""


def _logo_tpl():
    """加载描边 logo 模板（**边缘图**，只有轮廓，背景图案已被 Canny 滤掉）。"""
    global _TPL
    if _TPL is None:
        tpl = cv2.imread(LOGO_TPL_FILE, cv2.IMREAD_GRAYSCALE)
        _TPL = tpl if tpl is not None and tpl.size else np.zeros((1, 1), np.uint8)
    return _TPL


def probe_logo(img):
    """页底右下角的「JM 描边 logo」——OCR 认不出的那一版水印（见 LOGO_* 注释）。

    为什么用 Canny 而不是灰度：这版 logo 是**白色空心描边**，印在浅灰/浅色卡纸上时
    灰度对比只有 10~20 级，跟背景完全糊在一起；边缘图里"描边的两侧"却始终是两条
    明确的线，模板与目标的相关系数因此能到 0.58 以上，而普通画面角落 ≤0.22。
    """
    tpl = _logo_tpl()
    if img is None or tpl.size <= 1:
        return False
    band = img[int(img.shape[0] * (1 - LOGO_BAND)):]
    if band.shape[0] < 24 or band.shape[1] < tpl.shape[1] * 0.6:
        return False
    eg = cv2.Canny(cv2.cvtColor(band, cv2.COLOR_BGR2GRAY), 40, 120)
    # 只在右下角找：logo 是贴右边、贴底的，全幅搜索只会把左边画面里相似的
    # 线条结构（窗框、栏杆）拉进来，凭空多出误报还慢。
    roi = eg[:, int(eg.shape[1] * 0.55):]
    for sc in LOGO_SCALES:
        t = tpl if abs(sc - 1.0) < 1e-6 else cv2.resize(tpl, None, fx=sc, fy=sc)
        if t.shape[0] > roi.shape[0] or t.shape[1] > roi.shape[1]:
            continue
        if float(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED).max()) >= LOGO_MIN:
            return True
    return False


def probe_zip(path):
    """一部作品：抽样 3 页（含封面），任一页命中即判定。

    两路并行的顺序有讲究：先 `probe_logo`（十几毫秒），再 OCR（几百毫秒）——
    命中就整部返回，不用再跑后面几页的识别。
    """
    try:
        with zipfile.ZipFile(path) as z:
            names = sorted(n for n in z.namelist()
                           if os.path.splitext(n)[1].lower() in IMG_EXT)
            if not names:
                return "", ""
            for frac in SAMPLE:
                name = names[min(len(names) - 1, int(len(names) * frac))]
                img = cv2.imdecode(np.frombuffer(z.read(name), np.uint8), cv2.IMREAD_COLOR)
                if probe_logo(img):
                    return "logo", "jmcomic logo"
                kind, text = probe_page(img)
                if kind:
                    return kind, text
    except (OSError, zipfile.BadZipFile, ValueError):
        return "", ""
    return "", ""


# ---------------------------------------------------------------
# 批量扫描（多进程）
# ---------------------------------------------------------------
def _work(path):
    kind, text = probe_zip(path)
    return path, kind, text


def scan(paths, workers=10, on_done=None):
    """并行扫描一组 zip；返回 ({norm_path: {...}}, 实际扫描数)。"""
    from concurrent.futures import ThreadPoolExecutor
    items = {}
    total = len(paths)
    if not total:
        return items, 0
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for path, kind, text in ex.map(_work, paths):
            done += 1
            if kind:
                items[norm(path)] = {"k": kind, "t": text[:40], "m": _mtime_now(path)}
            if on_done:
                on_done(done, total)
    return items, total


# ---------------------------------------------------------------
# 入库即检测（3.9.9）：新作品、被替换的包，进库就排一次队
# ---------------------------------------------------------------
# 为什么放进服务层而不是只留脚本：`scripts/scan_watermark.py` 是"事后整库扫"，
# 用户得自己记得跑；而水印是**入库那一刻**就跟着作品来的，等到下次手动扫之前，
# 卡片上一直是干净的（3.9.5~3.9.8 全部漏检都是这么发生的）。
# 队列是**单线程**的：检测靠 OCR，一部 1~4 秒，多线程只会和引擎抢 CPU；
# 排队本身不阻塞任何请求——导入/扫描把路径扔进来就返回，角标几秒后自己出现。
_INBOX = None
_WORKER = None                       # 后台检测线程（首次 submit 时起，daemon）
_INBOX_LOCK = threading.Lock()
_RECORD_LOCK = threading.Lock()      # 结果表「读—改—写」的互斥（多写者会互相覆盖）
_QUEUED = set()                      # 已在队列里的 path（同一部不重复排）
_COUNTS = {"queued": 0, "done": 0, "hit": 0, "clean": 0, "error": 0}


def invalidate(path):
    """忘掉这个路径的 mtime 缓存。

    入队（`submit`）时顺手调用：入队意味着**调用方知道文件刚变过**（新入库/换源替换），
    不失效的话，`kind_of` 那 5 秒的 mtime 缓存会让角标多挂几秒——正好是用户
    "刚换完刷新页面"的时刻。
    """
    _CACHE.setdefault("mt", {}).pop(norm(path), None)


def submit(paths, reason=""):
    """把新入库 / 被替换的作品交给后台检测；**立刻返回**。

    `reason` 只进日志（`scan` / `import` / `replace`），排查"这部为什么没检测"时有用。
    """
    todo = []
    with _INBOX_LOCK:
        for p in paths or ():
            p = str(p or "")
            if not p:
                continue
            invalidate(p)
            key = norm(p)
            if key in _QUEUED:
                continue
            _QUEUED.add(key)
            todo.append(p)
        if not todo:
            return 0
        q = _inbox()
        for p in todo:
            q.put(p)                 # 存**原路径**：norm 后的小写串在大小写敏感的系统上打不开
        _COUNTS["queued"] += len(todo)
    _ensure_worker()
    _log(reason, len(todo))
    return len(todo)


def _inbox():
    """队列（首次用时创建；`queue` 延迟导入，省得没用到水印的进程也背一份）。"""
    global _INBOX
    if _INBOX is None:
        import queue
        _INBOX = queue.Queue()
    return _INBOX


def _ensure_worker():
    """后台线程只起一次（daemon：进程退出不留它）。"""
    global _WORKER
    if _WORKER is not None and _WORKER.is_alive():
        return
    _WORKER = threading.Thread(target=_worker_loop, name="wm-detect", daemon=True)
    _WORKER.start()


def _worker_loop():
    q = _inbox()
    while True:
        path = q.get()
        try:
            hit = _check_one(path)
            _COUNTS["done"] += 1
            _COUNTS["hit" if hit else "clean"] += 1
        except Exception:                              # noqa: BLE001
            _COUNTS["error"] += 1
            _log("worker-error:%s" % str(path)[-40:], 0)
        finally:
            with _INBOX_LOCK:
                _QUEUED.discard(norm(path))
            q.task_done()


def _check_one(path):
    """检测一部并落表；返回是否命中。

    命中 → 写入（卡片立刻出角标）；**未命中且表里有旧记录 → 删除**
    （换源换成干净包时角标要跟着消失，否则"换干净了还一直标着"）。
    检测前后文件 mtime 不一致 → 期间被替换过，这次结论对应的是旧文件，丢掉重排。
    """
    if not os.path.exists(path):
        return _record(path, "", "")
    m0 = _mtime_now(path)
    kind, text = probe_zip(path)
    if _mtime_now(path) != m0:
        logging.getLogger("djc").info("水印检测期间文件被替换，结果作废：%s",
                                      os.path.basename(path)[:40])
        _stale(path)
        return False
    return _record(path, kind, text, m0)


def _mtime_now(path):
    """真实 mtime（绕开 `_mtime` 的 5 秒缓存：写表时记的必须是当前那份文件）。"""
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return 0


def _record(path, kind, text, mtime=None):
    """写一条结论（或删掉旧结论）。`mtime` 记的是**这份文件**的修改时间，
    `kind_of` 靠它判断"结论是否还对应当前文件"——替换掉的包不能沿用旧结论。

    **每次检测都同步分区标签**：角标只是卡片上的一行小字，真正让用户找得到这些
    作品的是「含水印」同人分区（由 work_tags 聚合）。只改结果表不改标签，就会出现
    "换源去水印成功、作品还留在分区里"（3.9.16 报障）。同步只在这里做一处——
    扫描入库 / 导入 / 换源替换三个入口最终都落到本函数。
    """
    key = norm(path)
    m = _mtime_now(path) if mtime is None else int(mtime)
    with _RECORD_LOCK:
        data = _read_data()
        items = data.get("items") or {}
        if kind:
            items[key] = {"k": kind, "t": str(text or "")[:40], "m": m}
        elif key in items:
            items.pop(key, None)
        else:
            items = None         # 干净且本来没记录：不写盘（增量路径别制造无谓 IO）
        if items is not None:
            data["items"] = items
            data["hit"] = len(items)
            data["generated"] = int(time.time())
            data.setdefault("version", 1)
            _write_data(data)
    # **无条件同步**，而不是"结论变了才同步"：换源收尾会先 `forget()` 掉旧记录
    # （旧路径已经不对应任何文件），于是"换成干净包后重测"看到的是 `old is None`，
    # 走的是上面"不写盘"那一支——只看结论变化的话标签永远摘不掉（3.9.16 报障的
    # 真实现场）。同步本身是幂等的：标签在就摘、不在就是 0 行，不会制造抖动。
    _sync_zone(path, bool(kind))
    return bool(kind)


def _sync_zone(path, hit):
    """把结论同步到「含水印」分区（失败不影响检测本身：角标照旧）。"""
    try:
        from services import watermark_zone
        watermark_zone.sync(path, hit)
    except Exception as e:                                   # noqa: BLE001
        logging.getLogger("djc").info("水印分区同步失败（角标不受影响）：%s", str(e)[:60])


def pending():
    """队列里还剩几部（面板「正在检测」提示用）。"""
    with _INBOX_LOCK:
        return len(_QUEUED)


def forget(path):
    """把一部作品从结果表里摘掉（换源换成干净包、作品被删掉时用）。返回**是否真的删了**。

    与 `submit()` 的区别：这是**同步**的、且不做检测——调用方已经知道它干净了
    （换源流程里 `_verify` 刚验过），没必要再跑一次 OCR。脚本（离线进程）里用这个：
    异步 worker 是 daemon 线程，进程一退出就没了。
    """
    key = norm(path)
    hit = key in (_read_data().get("items") or {})
    if hit:
        _record(path, "", "")
    return hit


def counts():
    """累计计数快照（只读，调试/诊断用）。"""
    return dict(_COUNTS)


def _log(reason, n):
    logging.getLogger("djc").info("水印检测入队 %d 部（%s），待检 %d",
                                  n, reason or "-", pending())
