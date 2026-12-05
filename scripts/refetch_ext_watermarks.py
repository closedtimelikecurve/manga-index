# -*- coding: utf-8 -*-
"""scripts/refetch_ext_watermarks.py —— 外部库「含水印」作品批量换源（3.9.16）。

为什么不直接复用 `scripts/deref_watermark.py`：
  * 那个脚本的 `targets()` 读 `works` 表——**外部库作品不在表里**；
  * 它按 key 回写 pages/size，外部库没有对应行；
  * 它只收"标题带汉化"的候选，外部库这批以同人志为主，收紧后大量 0 候选。

判据沿用主库那套（下载 → 验无水印 → 页数不减少 → 分辨率不降低），另外：
  * 候选按「汉化优先、再按相似度」排序；默认允许非汉化，`--hanhua-only` 可收紧；
  * 换完**同步**摘掉水印结论（脚本进程里的异步 worker 不可靠，直接 forget）；
  * 改名走 `refsettle.swap_name`，并记入改名映射（面板里的旧链接仍能对上）；
  * 每部结果落 `_state/wm_ext_refetch.json`，断了能续跑。

用法：
    python scripts/refetch_ext_watermarks.py --dry-run --limit 2   # 只验证不写盘
    python scripts/refetch_ext_watermarks.py --limit 5             # 先跑一小批
    python scripts/refetch_ext_watermarks.py --limit 0             # 全部（十几小时）
    python scripts/refetch_ext_watermarks.py --retry-failed        # 只重跑失败项
"""
import argparse
import json
import os
import re
import sys
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from services import extlib_refetch as ref                    # noqa: E402
from services import refsettle, refswap                       # noqa: E402
from services import watermark as wm                          # noqa: E402

REPORT = os.path.join(APP_DIR, "_state", "wm_ext_refetch.json")
LOCK = os.path.join(APP_DIR, "_state", "wm_ext_refetch.lock")
SKIP_SITES = {"jmcomic"}          # 水印就是它加的，从那儿下回来必然带水印
if os.environ.get("EH_SKIP") == "1":   # E站 不可用（封禁 / 无 GP）时整批跳过，别拿额度硬试
    SKIP_SITES.add("ehentai")
MAX_TRY = 4                       # 每部最多试几个候选（每试一个都要下几十 MB）
HAN = re.compile(r"汉化|漢化|翻訳|翻译|中文|chinese|汉化组|漢化組", re.I)


def ext_root():
    """与 `routes/extlib._extlib_root` 同口径：config 优先，缺省 D:/index_outer。"""
    with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    return str(cfg.get("extlib_root") or "").strip() or "D:/index_outer"


def _load():
    try:
        with open(REPORT, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    tmp = REPORT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, REPORT)


def targets(only=""):
    """外部库里"水印结论仍然有效"的作品（`wm.has` 自带 mtime 校验）。"""
    root = os.path.abspath(ext_root())
    out = []
    for cur, _dirs, files in os.walk(root):
        for fn in files:
            if not fn.lower().endswith((".zip", ".cbz")):
                continue
            if only and only not in os.path.basename(cur):
                continue
            p = os.path.join(cur, fn)
            if not wm.has(p):
                continue
            out.append({"path": p, "group": os.path.basename(cur),
                        "work": os.path.splitext(fn)[0], "pages": 0,
                        "size": os.path.getsize(p)})
    out.sort(key=lambda x: (x["group"], x["work"]))
    return out


def is_hanhua(title):
    return bool(HAN.search(str(title or "")))


def _eh_blocked():
    """E站 是否处于本机 IP 封禁期。封着就别往它派线程：EE 边封边探会续封，
    而且每部都白等一个 30s 超时（3.9.22 起 eh_api 会主动熔断）。"""
    try:
        from crawlers import eh_api
        return eh_api.ban_left() > 0
    except Exception:                                    # noqa: BLE001
        return False


def _check(it, got):
    """(合格?, 说明)：先本地判质量（快），再验水印（OCR，慢）。"""
    pages, _size = ref._zip_stat(got)
    if not pages:
        return False, "包读不出页"
    if it["pages"] and pages < it["pages"]:
        return False, "新包 %d 页，少于原包 %d 页" % (pages, it["pages"])
    ok, note, _hard = ref._verify(it["pages"], it["size"], ref._dims(it["path"]), got)
    if not ok:
        return False, note
    kind, text = wm.probe_zip(got)
    if kind:
        return False, "新源仍带水印（%s %s）" % (kind, str(text)[:16])
    return True, note


def _land(it, got, res):
    """落地：改名（若新源名字更像作品名）→ 交换/排队 → 摘掉旧结论。"""
    dest = refsettle.swap_name(it["path"], got)
    bak, pending = refswap.swap_or_queue(it["path"], got, ref._rescue_root(),
                                         it["group"], it["work"], dest)
    res["newPath"] = dest
    if pending:
        res["status"] = "pending"          # 文件被阅读器占用：面板的 refswap 线程接手
        return
    new_work = os.path.splitext(os.path.basename(dest))[0]
    if os.path.normcase(dest) != os.path.normcase(it["path"]):
        refsettle.remember_rename(it["group"], it["work"], new_work)
    wm.forget(it["path"])                  # 旧路径结论作废（文件已经不在了）
    wm.forget(dest)                        # 新包刚验过干净：不该留角标
    res.update({"status": "ok", "backup": bak, "newWork": new_work})


def _drop(path):
    """试完的候选包直接删（收件箱里不留垃圾；合格的那个已经搬去作品目录了）。"""
    try:
        os.remove(path)
    except OSError:
        pass


def _candidates(it, term, hanhua_only, failed):
    """跨站搜一轮 → 按「汉化优先、再按相似度」排序的候选。

    E站 处于封禁期时**不派线程**：既避免边封边探续封，也省掉每部一个 30s 超时。
    `failed` 收集"哪些站没搜成"（超时/连接失败），与"确实没有"区分开。
    """
    want = [s for s in ref._SITE_ORDER
            if s not in SKIP_SITES and not (s == "ehentai" and _eh_blocked())]
    cands = ref._collect(term, it["group"], want, failed)
    if hanhua_only:
        cands = [c for c in cands if is_hanhua(c["title"])]
    cands.sort(key=lambda c: (0 if is_hanhua(c["title"]) else 1, -c["score"]))
    return cands, [ref._SITE_LABELS.get(s, s) for s in want]


def _attempt(it, c, apply_it, res):
    """下载并校验一个候选；合格就落地并返回 True（不合格的记进 res["tried"]）。"""
    got, err = ref._download(c)
    if not got:
        res["tried"].append({"site": c["site"], "aid": c["aid"], "why": str(err)[:60]})
        return False
    good, why = _check(it, got)
    res["tried"].append({"site": c["site"], "aid": c["aid"], "why": why,
                         "pages": ref._zip_stat(got)[0]})
    if not good:
        _drop(got)
        return False
    res.update({"site": c["site"], "aid": c["aid"], "why": why,
                "hanhua": is_hanhua(c["title"]),
                "newPages": ref._zip_stat(got)[0],
                "newSize": os.path.getsize(got)})
    if apply_it:
        _land(it, got, res)
    else:
        res["status"] = "dry"
        _drop(got)
    return True


def try_one(it, apply_it, hanhua_only):
    res = {"group": it["group"], "work": it["work"], "oldPath": it["path"],
           "pages": it["pages"], "size": it["size"], "tried": [],
           "at": int(time.time()), "status": "no_source", "why": ""}
    term = ref.search_term(it["work"])
    res["term"] = term
    if ref._too_generic(term):
        res["why"] = "标题太泛（%s），自动匹配不可靠" % term
        return res
    failed = []
    cands, labels = _candidates(it, term, hanhua_only, failed)
    if not cands:
        # 按站点名去重（同一站在主词条与片段搜索里可能各失败一次）
        dead = {lb for lb in labels if any(f.startswith(lb) for f in failed)}
        if dead and len(dead) >= len(labels):
            # 所有站都没搜成：这是网络故障，不是"站上没有这部"，不能记成没源
            res["status"] = "error"
            res["why"] = "搜索全部失败（%s），不是没有源" % "、".join(sorted(dead)[:3])
        else:
            res["why"] = "没有可用候选" + ("（只要汉化）" if hanhua_only else "")
        return res
    for c in cands[:MAX_TRY]:
        if _attempt(it, c, apply_it, res):
            return res
    res["status"] = "error"
    res["why"] = "试了 %d 个候选，都不合格" % len(res["tried"])
    return res


def _lock():
    """同一时刻只允许一个批量进程（两份同时跑会互相覆盖同一批文件）。"""
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        return fd
    except FileExistsError:
        return None


def _fmt(sec):
    return "%d:%02d" % (sec // 60, sec % 60)


def _pick_items(rep, a):
    """这一轮要处理哪些：已成功/待交换的跳过，`--retry-failed` 只取上次没换成的，
    `--only-error` 再收窄到「候选都不合格」那批（改判据后单独验证用）。

    `--limit` 统一在末尾切片：旧实现 `--retry-failed` 分支提前 return，`--limit` 对它无效。
    """
    items = targets(a.only)
    if a.retry_failed or a.only_error:
        want = ("error",) if a.only_error else ("no_source", "error")
        items = [x for x in items if (rep.get(x["path"]) or {}).get("status") in want]
    elif not a.dry_run:
        items = [x for x in items if (rep.get(x["path"]) or {}).get("status")
                 not in ("ok", "pending")]
    return items[:a.limit] if a.limit else items


def _result_line(r):
    """一部的结论：成功给源站与页数，失败给原因。"""
    if r["status"] in ("ok", "pending", "dry"):
        return "← %s/aid%s（%s 页%s）" % (r.get("site"), r.get("aid"),
                                         r.get("newPages") or "?",
                                         "，汉化" if r.get("hanhua") else "，非汉化")
    return r.get("why") or ""


def _run_items(items, rep, a):
    """逐部跑并统计。返回 (统计, 总耗时秒)。"""
    stat = {"ok": 0, "pending": 0, "no_source": 0, "error": 0, "dry": 0}
    t0 = time.time()
    for i, it in enumerate(items, 1):
        it["pages"] = ref._zip_stat(it["path"])[0]
        print("\n[%d/%d] %s / %s" % (i, len(items), it["group"], it["work"][:44]), flush=True)
        try:
            r = try_one(it, not a.dry_run, a.hanhua_only)
        except Exception as e:                            # noqa: BLE001
            r = {"group": it["group"], "work": it["work"], "oldPath": it["path"],
                 "status": "error", "why": "%s: %s" % (type(e).__name__, str(e)[:80]),
                 "tried": [], "at": int(time.time())}
        stat[r["status"]] = stat.get(r["status"], 0) + 1
        rep[it["path"]] = r
        if not a.dry_run:
            _save(rep)
        tag = {"ok": "✅", "pending": "⏳", "dry": "🔍"}.get(r["status"], "✖")
        print("%s %s %s" % (tag, r["status"], _result_line(r)[:120]), flush=True)
        used = time.time() - t0
        if i < len(items):
            print("   已用 %s，按均速还需约 %s"
                  % (_fmt(int(used)), _fmt(int(used / i * (len(items) - i)))), flush=True)
    return stat, time.time() - t0


def main():
    ap = argparse.ArgumentParser(description="外部库含水印作品批量换源")
    ap.add_argument("--dry-run", action="store_true", help="只下载验证、不替换")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 部（0 = 全部）")
    ap.add_argument("--only", default="", help="只跑社团目录名包含该串的作品")
    ap.add_argument("--hanhua-only", action="store_true", help="只要汉化版候选")
    ap.add_argument("--retry-failed", action="store_true", help="只重跑上次失败/无源的")
    ap.add_argument("--only-error", action="store_true",
                    help="只重跑「候选都不合格」的（改了质量判据后验证用）")
    ap.add_argument("--force", action="store_true", help="忽略已有进程的锁")
    a = ap.parse_args()

    fd = _lock()
    if fd is None and not a.force:
        print("已有批量换源在跑（%s）。确认没有就加 --force。" % LOCK)
        return 1
    try:
        rep = _load()
        items = _pick_items(rep, a)
        print("待处理 %d 部（%s）" % (len(items), "仅验证" if a.dry_run else "验证并替换"),
              flush=True)
        stat, cost = _run_items(items, rep, a)
        print("\n==== 汇总 ====")
        print("  " + "  ".join("%s=%d" % kv for kv in stat.items()))
        print("  总耗时 %s | 报告 %s" % (_fmt(int(cost)), REPORT))
        return 0
    finally:
        if fd is not None:
            try:
                os.close(fd)
                os.remove(LOCK)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
