# -*- coding: utf-8 -*-
"""services/scan.py —— 文件系统扫描与社团分组（Stage7 从 app.py 抽出，再由
services/library.py 拆出）。

链路：`collect_works_in_dir`（遍历目录、收集压缩包）→ `make_work`
（文件名 → 作品：词条/画师/页码/封面）→ `scan_groups`（社团归并、合作社团交叉引用、
别名合并、排序）。**纯读取**：不改文件、不写 DB（收件箱搬运由 services/inbox.py 负责）。

3.7.124：**只认压缩包作品**。文件夹作品（目录里放散图）整体下线 —— 用户确认文库内
全部是压缩包，两种形态并存只会让扫描/封面/音频/导出各自维护一套分叉。
"""
import os

from common import ensure_dir

# 作品身份计算已下沉到 services/work_identity.py（本文件到 418 行）。
# 那边是更底层的一段（只依赖 app 侧原语），本模块单向依赖它，不成环。
from services.work_identity import (                                       # noqa: E402,F401
    _normalize_identity, _identity_personals, _identity_circles, _resolve_bare_identity,
)


def _reresolve_cached_work(hit, name):
    """增量缓存命中：页枚举/封面很贵（要开压缩包），复用缓存里的 page_files/cover；
    但 circle/bare/personals/tags 这些**身份字段必须按当前逻辑重算**——否则 library_index.json
    里 修复前的旧值会原样返回，绕过词条归一/待定印证（TOZAN-BU 等归一失效就是这么来的）。

    重算结果由调用方 `_index_put_work` **回写索引**。此前只在内存里生效，
    索引文件永远停在首次入库时的身份——于是"修了逻辑、重扫、重启，索引里还是旧值"，
    排查时看到的一直是假象（Wantan Meo 反复"改不过来"有一半是这么来的）。"""
    import app
    path = str(hit.get("path") or "")
    parsed = app.parse_filename(os.path.basename(path), app.state.originals, app.state.norm_to_canon)
    circle, personals, bare, circles, _loose_group = app._normalize_identity(name, parsed, path)
    work = {
        "name": name, "path": path, "kind": "archive",
        "pages": hit.get("pages", 0), "cover": hit.get("cover"),
        "page_files": hit.get("page_files") or [],
        "mtime": hit.get("mtime", 0),
        # 旧索引没有 size（`_work_to_cache` 漏存），命中缓存时按已有 page_files
        # 就地补一次；补出来的值会随本次 _index_save 落盘，之后不再重算。
        "size": int(hit.get("size") or 0) or app._cached_size(path),
        "circle": circle, "circles": circles, "personal": (personals[0] if personals else ""),
        "personals": personals, "bare": bare,
        "tags": parsed["tags"],
    }
    if _loose_group:
        work["_group"] = _loose_group
    return work

def make_work(name, path):
    """
    生成一部作品的元数据。

    **3.7.124 起只剩压缩包一种形态**：文件夹作品（目录里放散图）整体下线——用户确认
    文库内全部是压缩包，混合两种形态只会让分类、导出、播放各段各写一份分叉。

    封面规则：包内第一张图片（webm 无法缩略，不适合 <img> 预览）。
    cover: ("zip", 包, 内部名) | ("rar", 包, 内部名) | None
    page_files: 排序后的全部页面（阅读器用），统一页面描述：
      {"z": zip路径, "n": 包内页名} | {"r": rar路径, "n": 包内页名}
    增量索引：键命中（源未变动）直接复用上次元数据，不再打开压缩包枚举页名。
    """
    import app
    hit, ikey, page_files = _prepare_archive(path, name)
    if hit is not None:
        return hit                       # 增量缓存命中（身份字段已在 _reresolve 里按当前逻辑重算）
    if ikey is None:
        return None                      # stat 不到（文件刚被移走/无权限）

    parsed = app.parse_filename(os.path.basename(path), app.state.originals, app.state.norm_to_canon)
    # 身份字段每轮都按当前逻辑重算；缓存命中时也走 _reresolve_cached_work → 不会
    # 被 library_index.json（修复前）里的旧 circle/bare 值污染，归一才能稳定收敛。
    circle, personals, bare, circles, _loose_group = app._normalize_identity(name, parsed, path)
    work = {
        "name": name, "path": path, "kind": "archive",
        "pages": len(page_files), "cover": _pick_cover(path, page_files),
        "page_files": page_files,
        "mtime": app.work_mtime(path),
        # 「按文件大小排序」用（查重复下载/洗版留下的近似体积条目）
        "size": app._cached_size(path),
        "circle": circle, "circles": circles, "personal": (personals[0] if personals else ""),
        "personals": personals,
        "bare": bare,
        "tags": parsed["tags"],
    }
    if _loose_group:
        work["_group"] = _loose_group        # 真实归档名（落库 key 用），public_work 不会外泄
    app._index_put_work(ikey, work)
    return work


def _prepare_archive(path, name):
    """压缩包作品：签名 = (mtime_ns, size)；命中则直接复用缓存元数据。
    返回 (命中作品|None, 缓存键|None, page_files)。"""
    import app
    try:
        st = os.stat(path)
    except OSError:
        return None, None, []
    ikey = f"a|{st.st_mtime_ns}|{st.st_size}|{path}"
    hit = app._index_get_work(ikey)
    if hit is not None:
        w = app._reresolve_cached_work(hit, name)
        app._index_put_work(ikey, w)      # 重算结果回写（见 _reresolve_cached_work 注释）
        return w, None, []
    ext = os.path.splitext(path)[1].lower()
    page_files = app._archive_page_entries(path) if ext in app.ARCHIVE_EXTS else []
    return None, ikey, page_files


def _pick_cover(path, page_files):
    """封面必须是普通图片（webm 无法缩略，也不适合 <img> 预览）：取包内第一张图片页。"""
    import app
    kind = "zip" if os.path.splitext(path)[1].lower() in (".zip", ".cbz") else "rar"
    for pg in page_files:
        if app.is_image_name(pg["n"]):
            return (kind, path, pg["n"])
    return None


def collect_works_in_dir(path, depth=0):
    """
    递归收集目录下的**压缩包**作品（每个压缩包一部，按自然序）。

    **3.7.124 起不再把"目录里放散图"当作品**：文件夹作品整体下线，散图目录直接忽略
    （它们连作品都算不上，扫描时也不进索引）。子目录一律当容器继续往下找压缩包。
    """
    import app
    if depth > app.MAX_DEPTH:
        return []
    archives, subdirs = _scan_dir_entries(path)
    out = _works_from_archives(archives)
    out.extend(_works_from_subdirs(subdirs, depth))
    return out


def _scan_dir_entries(path):
    """一级目录内容分两类（压缩包 / 子目录）；散图不再参与枚举。读不了就当空目录。"""
    import app
    archives, subdirs = [], []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        subdirs.append(e)
                    elif e.is_file(follow_symlinks=False):
                        if os.path.splitext(e.name)[1].lower() in app.ARCHIVE_EXTS:
                            archives.append(e)
                except OSError:
                    pass
    except OSError:
        return [], []
    return archives, subdirs


def _works_from_archives(archives):
    """每个压缩包一部作品（按自然序，保证两次扫描顺序一致）。"""
    import app
    out = []
    for a in sorted(archives, key=lambda e: app.natural_key(e.name)):
        w = app.make_work(os.path.splitext(a.name)[0], a.path)
        if w:
            out.append(w)
    return out


def _works_from_subdirs(subdirs, depth):
    """子目录一律当容器继续递归（3.7.124 起不再判"自己含图就是一部作品"）。"""
    import app
    out = []
    for d in sorted(subdirs, key=lambda e: app.natural_key(e.name)):
        out.extend(app.collect_works_in_dir(d.path, depth + 1))
    return out


def build_group(name, works, dir_path=None):
    """社团 = 一级分类。封面 = 该社团下修改时间最晚作品的第一张图。
    created_at = 社团档案的创建时间（真实目录 = 目录创建时间；根目录散包构成的虚拟社团
                 取最早一部作品的创建时间）；updated_at = 最新作品的修改时间，
                 也就是"最近入库新作品"的时间。两者供社团排序使用。
    works 为空时返回空档案（未分类可能没有任何作品，此时前端应显示"已清空"而不是报错）。

    结构：创建时间 `_group_created`、封面 `_cover_for_group` 各自独立
    （原函数 53 行，两个 try/OSError 分支是主要复杂度来源）。
    """
    import app
    if not works:
        created = _group_created(dir_path)
        # 记下"当前 0 部作品"：这样这个社团将来第一次入库作品时能被判为"新增"（n 从 0 涨到 1）
        return {"name": name, "works": [], "cover_work": None, "cover_mtime": 0.0,
                "latest_work": "", "created_at": created, "total_bytes": 0,
                "_real_dir": bool(dir_path),
                "updated_at": app._group_arrival(name, [], created, 0.0, commit=False,
                                                 real_dir=bool(dir_path))}
    # 3.8.1：分区内数组顺序也走 sort_name（与两端显示口径同一个键），
    # 否则 api_circle 直接吐出的顺序与客户端「名称」档排出的顺序不一致。
    works.sort(key=lambda w: (app.sort_name(w["name"]), w["name"]))
    latest = max(works, key=lambda w: w["mtime"])
    cover_work, cover_group = _cover_for_group(name, works, latest)
    created = _group_created(dir_path, works)
    arrival = app._group_arrival(name, works, created, latest["mtime"], commit=False,
                                 real_dir=bool(dir_path))
    return {
        "name": name, "works": works,
        # 真实目录 vs 根目录散包拼出来的虚拟社团。只有前者才谈得上"分区成立时间"，
        # `_arrival_seed` 用它决定要不要拿 circles.created_at 兜底（散包的 created 本身就是
        # 作品文件 ctime，兜底等于退回内容时间）。内部字段，public_group 白名单不外泄。
        "_real_dir": bool(dir_path),
        "cover_work": cover_work,
        "cover_group": cover_group,
        # 派生封面坐标留底。封面可以被"单画师社团跟随画师页口径"改成别的社团的
        # 作品（cover_group ≠ name），一旦那个坐标悬空（作品被删/改名/移出文库），
        # `_verify_cover_coords` 就靠这一份退回本社团自己的封面。下划线前缀 = 内部字段，
        # public_group 是白名单，不会外泄。
        "_derived_cover": ((cover_work["name"] if cover_work else ""), cover_group or ""),
        "cover_mtime": latest["mtime"],      # 内容最新（封面/"最新：X" 用），不参与排序
        "latest_work": latest["name"],
        "created_at": created,
        "updated_at": arrival,               # 「最近入库新作品」时间，只有新增作品才前进
        # 「按文件大小排序」的社团汇总（查重时先看哪个社团占得最多）
        "total_bytes": sum(int(w.get("size") or 0) for w in works),
    }


def _group_created(dir_path, works=()):
    """社团档案创建时间：真实目录取目录 ctime；取不到（或虚拟社团）退到
    最早一部作品的 ctime；都没有则 0.0。"""
    if dir_path:
        try:
            created = os.stat(dir_path).st_ctime      # Windows 上 st_ctime 就是创建时间
            if created:
                return created
        except OSError:
            pass
    ts = []
    for w in works:
        try:
            ts.append(os.stat(w["path"]).st_ctime)
        except OSError:
            pass
    return min(ts) if ts else 0.0


def _cover_for_group(name, works, latest):
    """社团封面 = 修改时间最晚作品的第一张图；区域封面覆盖优先（按物理所在社团取图）。"""
    import app
    cover_work = latest if latest.get("cover") else max(
        (w for w in works if w.get("cover")), key=lambda w: w["mtime"], default=None)
    cover_group = name
    ov = app._resolve_region_cover("circle", name)
    if ov:
        owk = app.find_work(ov["group"], ov["work"])
        if owk:
            return owk, ov["group"]       # 用户在社团页设过覆盖：跨引用同理
    return cover_work, cover_group


def _work_belongs(w):
    """这部作品能否归属到某个社团（虚拟档案）？
    有社团词条 / 有待定词条 / 属合作社团 → True（进文库）；完全无词条 → False（应进收件箱待整理）。"""
    import app
    term = w.get("circle") or ""
    if not term and w.get("bare"):
        term = app._clean_term(w["bare"])
    coop = [c for c in (w.get("circles") or []) if c]
    return bool(term) or len(coop) >= 2

def _archive_dest_dir(circle, name=""):
    """入库目标目录的**绝对路径**。

    无法解析出社团词条的归入**收件箱目录**（程序目录内的 _app/_inbox，不进文库），
    而不是在文库根新建一个中文目录——那里只该有真实社团目录。
    调用方据此 Jah mkdir / 拼文件名即可，不要再 join 文库根。

    `name` 是这部作品的文件名（或文件夹名）。社团内**多画师合作**（`[A (b,c)]`）
    要多套一层画师子目录 `A\\b,c\\`——判定在 `services/coop.py::_archive_subdir`，
    与改名那条路共用同一处规则。
    """
    import app
    if not circle:
        return app._inbox_dir()
    base = os.path.join(app.CFG.get("root", ""),
                        app._existing_archive_dir(app._archive_dir_name(circle)))
    sub = app._archive_subdir(circle, name)
    if not sub:
        return base
    return os.path.join(base, app._existing_archive_dir(sub, base))


def _merge_alias_circles(raw):
    """社团别名归并：raw = [(社团名, [作品], 目录路径|None)]。

    登记了「B → A」之后，B 不再作为独立社团出现，其作品并入 A 的档案页；
    作品对象自带真实 path → `find_work(A, 作品名)` 照样命中，打开/删除/续读全部照旧。
    **作品的 key 仍是「真实所在目录/作品名」**，所以合并不会打乱阅读进度与收藏
    （改名那种物理迁移才会动 key，别名是纯展示层归并，随时可撤销）。
    两边目录都存在时作品做 path 去重；别名链 A→B→C 由 _canon_circle_name 沿链解析。
    """
    import app
    aliases = app._circle_aliases()
    if not aliases:
        return raw
    target_of = {}
    for name, _ws, _d in raw:
        c = app._canon_circle_name(name)
        if c and c != name:
            target_of[name] = c
    if not target_of:
        return raw
    buckets, order = {}, []
    for name, ws, d in raw:
        t = target_of.get(name, name)
        if t not in buckets:
            buckets[t] = [[], None]
            order.append(t)
        bucket = buckets[t]
        if name == t:                      # 正名自己的目录（决定社团页/归档路径）
            bucket[1] = d
        for w in ws:
            if all(x["path"] != w["path"] for x in bucket[0]):
                if name != t:
                    # 记住**真实所在社团**：元数据库据此落 key/group_name（"社团B/作品二"），
                    # 展示归到正名社团不改变作品身份 —— 阅读进度/收藏的 key 因此稳如泰山。
                    # public_work 是白名单，这个内部标记不会外泄给前端/安卓。
                    w = dict(w, _group=name)
                bucket[0].append(w)
    return [(n, buckets[n][0], buckets[n][1]) for n in order]

def scan_groups(root):
    """扫描根目录，返回社团列表。进度实时写入 state.scan_state（前端轮询显示）。

    结构：编排只留五个阶段，各阶段独立成函数（本函数 cc 46→4）。
    顺序即语义：一级目录 → 根目录散包（虚拟社团）→ 合作社团交叉引用 → 别名合并
    → 同名合并 → 建组 + 修剪 + 排序。
    """
    import app
    if not root or not os.path.isdir(root):
        return []
    try:
        entries = sorted(os.scandir(root), key=lambda e: app.natural_key(e.name))
    except OSError:
        return []
    app.state.scan_state["running"] = True
    app.state.scan_state["total"] = len(entries)
    app.state.scan_state["done"] = 0
    raw = []
    loose = _scan_entries(entries, raw)
    app.state.scan_state["running"] = False
    if loose:
        _scan_loose(loose, raw)
    # 合作社团（[A、B] / [A,B]）：作品按各自子社团交叉引用，合成名社团随之退场
    raw = app._build_coop_groups(raw)
    # 社团别名：别名的作品并入正名社团，别名自身不再单列
    raw = app._merge_alias_circles(raw)
    raw = _merge_same_name(raw)
    # 默认排序：最近**入库新作品**的社团排前面（同时间按名称自然排序）；
    # 具体排序方式由 /api/library?sort=&order= 决定（sort_groups），客户端的"社团排序"开关用它
    groups = [app.build_group(n, w, d) for n, w, d in raw]
    app._groups_prune({g["name"] for g in groups})     # 清掉已消失社团的入库记录
    return app.sort_groups(groups, "updated", "desc")


def _scan_entries(entries, raw):
    """遍历根目录一级项：目录交给 _scan_dir_entry，散包文件收集起来稍后处理。
    逐项推进 scan_state.done（前端进度条），单个条目 OSError 不影响其余条目。"""
    import app
    ignore_files = set(app.CFG.get("ignore_files") or [])   # 根目录散落压缩包的忽略名单（config.json）
    loose = []
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False):
                _scan_dir_entry(e, raw)
            elif (e.is_file(follow_symlinks=False)
                  and os.path.splitext(e.name)[1].lower() in app.ARCHIVE_EXTS
                  and e.name not in ignore_files):
                loose.append(e)
        except OSError:
            continue
        finally:
            app.state.scan_state["done"] += 1
    return loose


def _scan_dir_entry(e, raw):
    """一个一级目录：跳过程序/隐藏目录；「未分类」汇入收件箱；其余按圈子分桶进 raw。"""
    import app
    if e.name in app.IGNORE_DIRS or e.name.startswith("."):
        return
    # 遗留的「未分类」目录不再算社团：里面的作品汇入收件箱待整理
    # （由 _inbox_sync 物理搬进 _app/_inbox），目录搬空后会被 _clean_empty_dirs 自动清除
    if e.name == "未分类":
        try:
            for sub in app.collect_works_in_dir(e.path):
                app.state.unfiled_paths.add(sub["path"])
        except OSError:
            pass
        return
    works = app.collect_works_in_dir(e.path)
    if not works:
        return
    for circ, ws in _bucket_by_circle(works, e.name).items():
        if circ:
            # 词条与**目录同名**时它就是本目录的正名，目录信息不能丢。
            # 从前一律 `None`，于是「漫画喫茶瀬戸」这种标准 `[社团 (画师)]` 命名的目录
            # 也被当成"虚拟社团档案"：`_real_dir=False`、「最近入库」拿不到分区成立时间，
            # 三个 10-29 新建的分区里就它一个卡在 10-22 没被修正。
            raw.append((circ, ws, e.path if circ == e.name else None))
        else:
            raw.append((e.name, ws, e.path))


def _bucket_by_circle(works, dir_name):
    """按「解析/印证出的圈子」分桶，空串桶 = 留在本目录名下的作品。

    目录只是存储容器：若不按圈子分桶，会冒出两类错：
      ① 同名圈子因分隔符写法各异碎成多个社团（TOZAN_BU / TOZAN：BU / TOZANBU / TOZAN-BU）；
      ② 画师名目录（如「富士やま」）被当成社团、沦为"未定社团"。
    作品 key 仍锚定真实目录（`_group`=目录名），所以阅读进度/收藏不丢；
    合作作品（circles≥2）不在此预拆，留给 _build_coop_groups 交叉引用。
    """
    buckets = {}
    for w in works:
        circ = (w.get("circle") or "").strip()
        cs = w.get("circles") or []
        if circ and len(cs) < 2:
            buckets.setdefault(circ, []).append(dict(w, _group=dir_name))
        else:
            buckets.setdefault("", []).append(w)
    return buckets


def _scan_loose(loose, raw):
    """根目录平铺压缩包：按文件名 [] 归入社团 / 待定词条建新档；完全无词条 → 收件箱待整理。"""
    import app
    virtual = {}
    for f in sorted(loose, key=lambda e: app.natural_key(e.name)):
        w = app.make_work(os.path.splitext(f.name)[0], f.path)
        if not w:
            continue
        if not app._work_belongs(w):
            app.state.unfiled_paths.add(f.path)      # 无任何词条：不进文库，交给收件箱同步搬进 _app/_inbox
            continue
        term = w.get("circle") or ""
        if not term and w.get("bare"):
            term = app._clean_term(w["bare"])
        # 合作社团：散包同时归入每个子社团（走进各自的虚拟档案），不造"A、B"合成组
        coop = [c for c in (w.get("circles") or []) if c]
        targets = coop if len(coop) >= 2 else [term]
        for t in targets:
            virtual.setdefault(t, []).append(w)
    for cname, ws in virtual.items():
        raw.append((cname, ws, None))


def _merge_same_name(raw):
    """同名社团合并：真实档案目录 + 根目录散包归出的虚拟档案可能同名 → 合成一个。
    同名时以先出现的目录为准（`md or d`），作品按 path 去重。"""
    merged = {}
    for n, ws, d in raw:
        if n not in merged:
            merged[n] = (list(ws), d)
            continue
        mws, md = merged[n]
        for w in ws:
            if all(x["path"] != w["path"] for x in mws):
                mws.append(w)
        merged[n] = (mws, md or d)
    return [(n, ws, d) for n, (ws, d) in merged.items()]
