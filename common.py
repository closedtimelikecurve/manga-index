# -*- coding: utf-8 -*-
"""
common.py —— app.py 与爬虫脚本共用的基础工具
==============================================
设计目标（P2-8）：爬虫/重试脚本只 import 本模块，不再 import app（避免触发
Flask 实例化等副作用）；app.py 也从这里取配置，保证单一来源。

包含：
  * 配置区常量与 config.json 的加载/保存（load_config / save_config / CFG）
  * unique_path：目标已存在时自动加 (2)/(3)… 后缀，绝不覆盖
  * existing_archive_dir：档案目录名沿用规则（同名/规范名一致则沿用）
本模块导入无任何副作用（不启动 Flask、不扫描文库）。
"""
import json
import logging
import os
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True

log = logging.getLogger(__name__)      # 走 root handler（services/appenv.setup_logging 挂 panel.log）

# ===================== 配置区（可修改） =====================
ROOT_DIR = r""          # 文库根目录；留空 = _app 的上级目录（文库根）
PORT = 8765             # 网页端口
LIBRARY_NAME = "禁书目录 Index"
# ===========================================================

APP_DIR = os.path.dirname(os.path.abspath(__file__))
# 程序与文库分目录存放：本程序位于 <文库根>/_app/ 内，默认文库根 = 程序目录的上级
DEFAULT_LIB_ROOT = os.path.dirname(APP_DIR)
CONFIG_FILE = os.path.join(APP_DIR, "config.json")   # 网页“设置”写入此文件

# ===== 运行时产物目录（2026-10-18 结构重构 Stage3）=====
# 程序目录只放代码与用户配置（config.json/用户清单）；日志、断点
# 状态、缓存转码一律归入下划线前缀的功能性目录（`_` 前缀 = 功能目录，与 _app/_inbox
# 同规）。文库扫描会跳过整个 _app（app.IGNORE_DIRS 加入 APP_DIR 基名），故这些目录
# 不会被当成作品——但目录必须由写入方按需创建（本模块导入无副作用，见文件头）。
LOG_DIR = os.path.join(APP_DIR, "_logs")     # panel.log / crawl_log*.txt / *.log
STATE_DIR = os.path.join(APP_DIR, "_state")  # library_index.json / region_covers.json / crawl_state*.json
CACHE_DIR = os.path.join(APP_DIR, "_cache")  # 缩略图 / 低带宽转码 / 上传分块 / 直连整本临时目录


def ensure_dir(path):
    """确保目录存在（幂等、无导入期副作用）。返回 path 便于串联：
    `tempfile.mkstemp(dir=ensure_dir(STATE_DIR))`——临时文件必须与 os.replace
    目标同目录（跨盘 replace 在 Windows 直接 WinError 17）。失败静默，真正的
    写失败由各自调用方的 try/except 记日志兜底。"""
    if path:
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
    return path


# ---------------------------------------------------------------
# 站点无关的爬虫日志 / 控制台工具（从 crawlers/wnacg_base.py 下沉）。
# 为什么放这里：services 层 6 个文件此前顶层 `from crawlers.wnacg_base import log`，
# 导致公开发行版（不含 wnacg 站点适配）连 Flask 都起不来。下沉后 services 只依赖
# common；wnacg_base re-export 这两个名字，crawlers/ 内部与测试零改动。
# ---------------------------------------------------------------
CRAWL_LOG_FILE = os.path.join(LOG_DIR, "crawl_log.txt")
_crawl_log_fp = None


def _crawl_log_rotate():
    """爬虫日志超 5MB 轮转为 .old（原 wnacg_base._log_rotate）。"""
    try:
        if os.path.exists(CRAWL_LOG_FILE) and os.path.getsize(CRAWL_LOG_FILE) > 5 * 1024 * 1024:
            old = CRAWL_LOG_FILE + ".old"
            if os.path.exists(old):
                os.unlink(old)
            os.replace(CRAWL_LOG_FILE, old)
    except OSError:
        pass


def crawl_log(msg):
    """爬虫共用日志：控制台 + _logs/crawl_log.txt（原 wnacg_base.log）。"""
    global _crawl_log_fp
    line = time.strftime("[%H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        if _crawl_log_fp is None:
            _crawl_log_rotate()
            ensure_dir(os.path.dirname(CRAWL_LOG_FILE) or APP_DIR)
            _crawl_log_fp = open(CRAWL_LOG_FILE, "a", encoding="utf-8")
        _crawl_log_fp.write(line + "\n")
        _crawl_log_fp.flush()
    except Exception:
        logging.getLogger(__name__).debug("crawl_log 写盘失败（不影响爬取）", exc_info=True)


# ---------------------------------------------------------------
# 下载/搜索失败的原因翻译（3.9.4）
# 前端会把失败说明**原样弹出来**（toast / 任务看板）。urllib 的原始文本对用户没有
# 任何用处：`URLError <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred
# in violation of protocol (_ssl.c:1016)>` 既看不出是网络问题，也不知道下一步做什么——
# 用户只会看到"很长的一串代码"。原始文本继续进日志（排查要看），界面只留一句人话。
# ---------------------------------------------------------------
_TLS_BROKEN = "站点连接被中断（TLS 握手失败），稍后重试或换一个站点"
_NET_ERR_HINTS = (
    ("unexpected_eof", _TLS_BROKEN),
    ("eof occurred in violation", _TLS_BROKEN),
    ("timed out", "站点响应超时，稍后重试或换一个站点"),
    ("timeout", "站点响应超时，稍后重试或换一个站点"),
    ("connection reset", "连接被站点重置，稍后重试或换一个站点"),
    ("connection aborted", "连接被站点中断，稍后重试或换一个站点"),
    ("connection refused", "站点拒绝连接，稍后重试或换一个站点"),
    ("getaddrinfo failed", "域名解析失败，检查网络或代理"),
    ("name or service not known", "域名解析失败，检查网络或代理"),
    ("certificate_verify_failed", "站点证书校验失败，检查代理设置"),
    ("proxyerror", "代理不可用，检查代理设置"),
    ("http error 404", "该站点没有这个作品（404），换一个站点"),
    ("http error 403", "站点拒绝了访问（403，可能需要登录或代理）"),
    ("http error 5", "站点服务端出错，稍后重试"),
)


def humanize_net_error(err, limit=44):
    """下载/搜索异常 → 一句中文说明；原始文本请照旧写日志。

    `limit` 是兜底截断长度：认不出来的错误绝不再整段甩给界面。
    """
    raw = " ".join(str(err or "").split())
    if not raw:
        return "下载失败"
    low = raw.lower()
    for key, human in _NET_ERR_HINTS:
        if key in low:
            return human
    return raw if len(raw) <= limit else raw[:limit] + "…"


def utf8_console():
    """把控制台切到 UTF-8；**没有控制台就跳过**（原 wnacg_base.utf8_console）。

    爬虫脚本以前在模块级无条件 `sys.stdout.reconfigure(...)`。面板被
    `Index Desktop.exe`（`console=False` 的打包进程，无 stdout）拉起时 `sys.stdout`
    是 None，那一行就抛
    `AttributeError: 'NoneType' object has no attribute 'reconfigure'` ——
    发生在**导入阶段**，于是面板里"导入即失败"。`print()` 在 sys.stdout 为
    None 时是安全的空操作，所以这里只改编码、不做别的事。
    """
    for fp in (sys.stdout, sys.stderr):
        if fp is None:                                  # 无控制台（GUI 启动）：保持原样
            continue
        try:
            fp.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):             # 已被替换成不可重配置的流
            continue


def display_name(s):
    """展示名解码：Windows 文件名禁 `|`，旧库把它编码成字面 `&#124;` 存盘
    （works.name 现存 6 部；作者/社团/标签名实测无实体）。只用于 JSON 里**纯展示字段**
    （如 /api/pages 的 name）；work/group/key 等标识符字段必须保持原始名，否则查不到库。"""
    return str(s).replace("&#124;", "|")


def load_config():
    """读 config.json（缺失/损坏时用内置默认），返回内存配置字典。"""
    cfg = {"root": ROOT_DIR or DEFAULT_LIB_ROOT, "port": PORT, "name": LIBRARY_NAME,
           "originals": None, "ignore_files": [], "token": "", "artist_circles": {},
           # 三份词条名单。None = **还没初始化过**，由 app 在启动时把出厂种子写进来
           # （只写一次）；之后它们就是普通配置：用户增删改、删光都算数，程序不回填。
           # 必须在这里出现且进 `_apply_lists` 白名单——否则 config.json 里写了也读不回，
           # 表现就是"黑名单保存成功、重启后全丢"（`_apply_scalars` 注释记过同一个坑）。
           "term_blacklist": None, "term_whitelist": None, "group_keywords": None,
           # 2026-10-15 手机端占用排查：封面缩略图磁盘缓存上限（默认 200MB，防纯本地 APP 膨胀）
           "thumb_max_bytes": 200 * 1024 * 1024,
           # 扫码配对的两个配置项。默认 None = 不写盘，行为同"没配"。
           # pair_url 是手写的远程可达地址（内网穿透域名只能这么给），TLS 入口也靠它；
           # pair_ticket_ttl 是票据有效期（秒），非法值由 pair_tickets.clamp_ttl 兜到 120。
           "pair_url": None, "pair_ticket_ttl": None,
           # 外部库（另一个磁盘目录，结构与主库一致：社团/作品.zip）。空 = 用默认 D:/index_outer。
           "extlib_root": None,
           # 外接下载器工具表 [{name, cmd, timeout}]——{url}/{dest} 占位符
           # 由 crawl_fetch.dl_ext 替换；空表 = 功能未配置（面板给出引导文案）。
           "ext_downloaders": [],
           # 扫描后自动归位（已降级为画师的社团目录整体并入真社团）与其单轮上限；
           # reconcile_idle_minutes = 阅读避让窗口（最近被读过的目录本轮不搬）
           "auto_reconcile": True, "auto_reconcile_max": 20, "reconcile_idle_minutes": 10}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return cfg
    if isinstance(data, dict):
        _apply_config(cfg, data)
    return cfg


def _apply_config(cfg, data):
    """把磁盘配置叠加到默认值上（**只覆盖存在且非空的键**，避免抹掉已有配置）。

    结构：标量 / 列表 / 画师映射 / 两个独立开关各自成函数（cc 16→3）。
    """
    _apply_scalars(cfg, data)
    _apply_lists(cfg, data)
    _apply_ext_downloaders(cfg, data)
    _apply_artist_circles(cfg, data)
    # 测试模式：bool 化（config.json 写成 true/false 或 1/0 皆可）
    _apply_thumb_max(cfg, data)
    _apply_reconcile(cfg, data)


def _apply_reconcile(cfg, data):
    """扫描后自动归位开关与单轮上限。

    **必须进白名单**——`_apply_scalars` 那段注释记的正是同一个坑（`pair_url` 写了也当
    没写）。本项踩过一次：只加了默认值与 config.json，`CFG.get("auto_reconcile")` 仍是
    默认的 True，用户在配置里写 `false` 完全无效，开关等于不存在。
    字符串 "false"/"0"/"off" 按假处理（手写 JSON 时常把布尔写成字符串）。
    """
    if "auto_reconcile" in data:
        v = data["auto_reconcile"]
        cfg["auto_reconcile"] = not (
            v is False or str(v).strip().lower() in ("0", "false", "no", "off"))
    for k in ("auto_reconcile_max", "reconcile_idle_minutes"):
        try:
            if data.get(k) is not None:
                cfg[k] = max(0, int(data[k]))
        except (TypeError, ValueError):
            pass


def _truthy(v):
    """宽松真假判定：bool 原样，字符串只认 true/1/yes/on（其余一律假）。"""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in ("true", "1", "yes", "on")


def _apply_scalars(cfg, data):
    """root / port / name / token / pair_url / pair_ticket_ttl：存在且非空才覆盖。

    **白名单漏项 = 配置静默失效**：`routes/pair.py` 早就在读 `pair_url` 与
    `pair_ticket_ttl`，但两者一直不在这个白名单里，于是"config.json 里写了也当没写"
    （引入 pair_url 起就存在，排查 HTTPS 时才暴露）。新增配置项时
    务必同步这里，否则读的一方永远拿到 None。
    """
    for k in ("root", "port", "name", "token", "pair_url", "pair_ticket_ttl", "extlib_root"):
        if k in data and data[k] not in (None, ""):
            cfg[k] = data[k]


def _apply_lists(cfg, data):
    """originals / ignore_files / 三份词条名单读回内存：保证 save_config(CFG) 不会抹掉已有配置。

    词条名单（3.9.30 起）是**用户可编辑数据**，空列表必须照样读回——那是"用户把它们
    全删了"的合法状态，不是"没配"。所以 `isinstance(list)` 就收，不做非空判断。"""
    for k in ("originals", "ignore_files", "term_blacklist", "term_whitelist",
              "group_keywords"):
        if isinstance(data.get(k), list):
            cfg[k] = [str(x) for x in data[k] if str(x).strip()]


def _apply_ext_downloaders(cfg, data):
    """外接下载器工具表读回内存（dict 列表，name/cmd 必有，timeout 可选）。

    校验从宽：坏项丢弃但保留好项——用户手写 JSON 打错一个逗号不至于整表消失。
    """
    raw = data.get("ext_downloaders")
    if not isinstance(raw, list):
        return
    out = []
    for t in raw:
        if not isinstance(t, dict):
            continue
        name, cmd = str(t.get("name") or "").strip(), str(t.get("cmd") or "").strip()
        if not name or not cmd or "{url}" not in cmd:
            continue
        try:
            timeout = max(0, int(t.get("timeout") or 0))
        except (TypeError, ValueError):
            timeout = 0
        out.append({"name": name, "cmd": cmd, "timeout": timeout})
    cfg["ext_downloaders"] = out


def _apply_artist_circles(cfg, data):
    """画师→社团 映射（导入学习成果，跨重启保留）。"""
    if not isinstance(data.get("artist_circles"), dict):
        return
    cfg["artist_circles"] = {
        str(a): [str(c) for c in cs if str(c).strip()]
        for a, cs in data["artist_circles"].items() if isinstance(cs, list)}


def _apply_thumb_max(cfg, data):
    """缩略图缓存上限（字节）：config.json 可覆盖默认 200MB。"""
    if not data.get("thumb_max_bytes"):
        return
    try:
        cfg["thumb_max_bytes"] = int(data["thumb_max_bytes"])
    except Exception:
        pass


def save_config(cfg):
    # 原子写：临时文件 + os.replace。临时文件必须与目标**同目录**——os.replace
    # 跨盘符/跨文件系统直接抛错（测试把 CONFIG_FILE 指向 C 盘 tmp 时曾被静默吞掉）。
    try:
        data = {k: v for k, v in cfg.items() if v is not None}
        dst_dir = os.path.dirname(os.path.abspath(CONFIG_FILE)) or APP_DIR
        fd, tmp = tempfile.mkstemp(prefix="config_", suffix=".json", dir=dst_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_FILE)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception:
        # 保存失败绝不能静默：面板会提示"已保存"，而重启后设置全丢（跨盘符 os.replace 曾栽在这）
        log.exception("保存 config.json 失败（本次设置未落盘）：%s", CONFIG_FILE)


CFG = load_config()


def unique_path(path, taken=()):
    """目标已存在（或已被本轮计划占用）→ 追加 (2)/(3)… 后缀，绝不覆盖。"""
    if not os.path.exists(path) and path not in taken:
        return path
    stem, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{stem} ({i}){ext}") or f"{stem} ({i}){ext}" in taken:
        i += 1
    return f"{stem} ({i}){ext}"


def clean_term(term):
    """档案目录/词条名规范化：_ 一律按空格处理（与文件名规范化一致）；
    符号一并归一（全角括号→半角、顿号→半角逗号），使「A、B」与「A,B」归为同一档案名。
    依赖 djc_parse（纯解析模块，无副作用），导入失败时退化为内置规则。"""
    try:
        import djc_parse as _dp
        return _dp.normalize_symbols(_dp.clean_spaces(term))
    except Exception:
        return str(term or "").replace("_", " ").strip()


_SYM_DIR_CACHE = {"root": None, "ts": 0.0, "map": {}}


def _symbol_dir_map(root):
    """顶层档案目录的「符号归一 → 实际存在的目录名」映射（1 秒缓存，避免反复 scandir）。"""
    import time
    now = time.time()
    if _SYM_DIR_CACHE["root"] == root and now - _SYM_DIR_CACHE["ts"] < 1.0:
        return _SYM_DIR_CACHE["map"]
    m = {}
    try:
        import djc_parse as _dp
        for e in os.scandir(root):
            if e.is_dir():
                m.setdefault(_dp.normalize_symbols(e.name), e.name)
    except Exception:
        pass
    _SYM_DIR_CACHE.update({"root": root, "ts": now, "map": m})
    return m


def existing_archive_dir(term, root=None):
    """若根目录已有同名/规范名（_→空格、符号归一）一致的档案夹则沿用，否则返回规范名。
    app.py 的导入归档与爬虫归档共用此规则。
    符号变体命中：磁盘上已存在「A、B」而待落位名是「A,B」时沿用前者，
    不再另建一个仅符号不同的兄弟目录（真实库里 きのこのみ 那对目录即因此分裂）。"""
    root = root if root is not None else CFG.get("root", "")
    clean = clean_term(term)
    if not root:
        return clean
    for c in (term, clean):
        if c and os.path.isdir(os.path.abspath(os.path.join(root, c))):
            return c
    hit = _symbol_dir_map(os.path.abspath(root)).get(clean)
    if hit:
        return hit
    return clean or "未分类"


_MERGE_LOCK = threading.Lock()
# 已合并成功过的 pip common 路径。**按路径记、不是"合并过一次就永远算数"**：
# sys.path 是可以变的（脚本自己插目录、测试用 tmp 假包），拿一个布尔量当缓存
# 会让"换了来源却还在返回上一次的结论"——2026-11-15 全量测试红了三条就是这么来的。
_MERGED = set()


def _pip_common_file():
    """site-packages 下那个同名 `common`（找不到回 None）。只认 site-packages。"""
    for sp in list(sys.path):
        if not sp or 'site-packages' not in sp.replace(os.sep, '/').lower():
            continue
        for cand in (os.path.join(sp, 'common', '__init__.py'),
                     os.path.join(sp, 'common.py')):
            if os.path.isfile(cand):
                return cand
    return None


def merge_pip_common():
    """jm 系脚本（crawl_jm_ids / crawl_jm_direct）import jmcomic 前必须调用。
    jmcomic 自带顶层工具包 `common`（time_stamp/field_cache/ProxyBuilder…），
    会被本文件（项目同名模块，脚本目录恒在 sys.path[0]）遮蔽——这里从
    site-packages 加载 pip 版，把公开 API 合并进本模块，两包共用一个模块名。
    本文件自己的公开名不被覆盖；jmcomic 的公开名仅在本文件没有同名时并入。

    3.9.16：**幂等 + 加锁**。合并期间 `sys.modules['common']` 会临时指向 pip 版
    （pip 包内部是 `from .util import *` 这类相对导入，必须让根名解析到自己）；
    若此时别的线程正好执行 `from common import crawl_log`，就会拿到 pip 版并抛
    ImportError——多站并行搜索时实测 E站/N站/wnacg 全挂。合并成功一次后直接返回，
    调用方（`_search_all`）在开线程**之前**先热身，窗口内就没有并发 import 了。
    """
    import importlib.util
    src = _pip_common_file()
    if src is None:
        return False
    if src in _MERGED:                      # 同一个来源已合并过：直返，别再抢锁
        return True
    with _MERGE_LOCK:
        if src in _MERGED:
            return True
        src_spec = importlib.util.spec_from_file_location('common', src)
        pip_mod = importlib.util.module_from_spec(src_spec)
        saved = sys.modules.get('common')
        sys.modules['common'] = pip_mod        # pip common 内部的绝对自导入需解析到自己
        try:
            src_spec.loader.exec_module(pip_mod)
        except Exception:
            return False
        finally:
            sys.modules['common'] = saved
        for name in dir(pip_mod):
            if not name.startswith('_') and name not in globals():
                globals()[name] = getattr(pip_mod, name)
        _MERGED.add(src)
        return True
