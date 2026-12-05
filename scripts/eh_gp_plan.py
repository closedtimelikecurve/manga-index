# -*- coding: utf-8 -*-
"""scripts/eh_gp_plan.py —— 扫出「只有 E站 有源」的作品，出一份 GP 成本清单。

**只搜不下载。** 搜索走 Clash 轮换出口（每 N 部换一次 IP），不带 cookie，
不碰 robots.txt 的 Disallow（`?f_search=` 本来就不在名单里）。

为什么要这份清单：archiver 单价 20 GP/MiB，一部 40MB 就是 800 GP，而 GP 靠 H@H
上传换（约 1 GB 上传 ≈ 1 GP）。先把「只此一站有」的作品全列出来、算出总价，
再决定值不值得挂机换额度——而不是一上来就一部一部花 GP 试。

用法：
    python scripts/eh_gp_plan.py                     # 扫报告里 no_source + error
    python scripts/eh_gp_plan.py --limit 5           # 先试 5 部
    python scripts/eh_gp_plan.py --rotate-every 1    # 每部换一个出口
    python scripts/eh_gp_plan.py --status no_source  # 只看某一种状态
    python scripts/eh_gp_plan.py --verify-ip         # 换节点后查一次真实出口
"""
import argparse
import json
import math
import os
import sys
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from crawlers import eh_api, eh_vpn                           # noqa: E402
from services import extlib_refetch as ref                    # noqa: E402
from services.refmatch import (_bare_name, _same_work, search_term,  # noqa: E402
                               similarity)

STATE = os.path.join(APP_DIR, "_state")
REPORT_IN = os.path.join(STATE, "wm_ext_refetch.json")
OUT_JSON = os.path.join(STATE, "eh_gp_plan.json")
OUT_MD = os.path.join(STATE, "eh_gp_plan.md")
POOL = os.path.join(STATE, "eh_node_pool.json")
GP_PER_MIB = 20.0        # archiver 单价；捐赠者 15，这里按非捐赠者算（宁高勿低）
PROBE_TERM = "touhou"    # 探针词：结果稳定且量大，够判断「搜索这条路真的通」


def load_items():
    """报告里还没换成的作品（no_source / error）。"""
    with open(REPORT_IN, encoding="utf-8") as f:
        rep = json.load(f)
    return [{"path": p, "state": v.get("status") or "",
             "group": v.get("group") or "", "work": v.get("work") or os.path.basename(p),
             "pages": v.get("pages") or 0, "size": v.get("size") or 0}
            for p, v in rep.items()
            if (v.get("status") or "") in ("no_source", "error")]


def _hit_of(w, m, term, circle):
    """一条候选 → 命中结构；不是同一部返回 None。

    裸化的对象是 `title_jpn`（日文原名）优先，缺了才退回罗马字 title——
    E站 搜索结果里显示的只有罗马字，拿它比日文标题必然 0 分。
    """
    jpn = m.get("title_jpn") or ""
    bare = _bare_name(jpn or m.get("title") or w["title"])
    if not _same_work(term, bare):
        return None
    sc = similarity(term, bare)
    if circle and circle in (jpn + w["title"]):
        sc = min(1.0, sc + 0.06)
    return {"aid": w["gid"], "token": w["token"], "bare": bare, "jpn": jpn,
            "title": m.get("title") or w["title"],
            "pages": int(m.get("pagecount") or 0),
            "size": int(m.get("filesize") or 0),
            "akey": m.get("archiver_key") or "", "score": round(sc, 3)}


def find_work(term, circle, by_group=False):
    """搜 → 一次批量 gdata → 用 title_jpn 判同作，按**体积升序**返回。

    为什么不比搜索结果里的 title：E站 的 title 是罗马字/英文
    （`Sensei, Minna ni wa Naisho Desu yo?`），而库里是日文
    （`先生、みんなには内緒ですよ？`），字符串相似度 0.000——照那样比一部都命中不了。
    `title_jpn` 才是日文原名，是跨站匹配唯一可靠的口径（实测同作能到 1.000）。

    `by_group`：短标题（`理想の妹`、`逃避行`）直接搜会把整个站的相关作都翻出来，
    而 E站 的 group tag 比标题稳定得多——`group:"INS-mode"` 能精确圈住那个社团。
    """
    query = ('group:"%s"' % circle.replace('"', "")) if by_group and circle else term
    ws = eh_api.search_page(query, 0).get("works") or []
    if not ws:
        return []
    metas = eh_api.gdata_many([(w["gid"], w["token"]) for w in ws])
    out = []
    for w in ws:
        hit = _hit_of(w, metas.get(int(w["gid"])) or {}, term, circle)
        if hit:
            out.append(hit)
    # 同一部常有多个版本（DL 版 / 翻译版 / 分卷扫图），体积能差五倍——按小的先列，
    # 花 GP 买的是"这一部的内容"，不是最大的那个文件。
    out.sort(key=lambda c: (c["size"] <= 0, c["size"], -c["score"]))
    return out


def gp_of(size):
    """体积（字节）→ GP，向上取整。"""
    return int(math.ceil(size / 1048576.0 * GP_PER_MIB)) if size > 0 else 0


def load_pool():
    """读探测出的可用节点；没有或超过 6 小时就作废（封禁状态一直在变）。"""
    try:
        with open(POOL, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    if time.time() - float(d.get("at") or 0) > 6 * 3600:
        return []
    return [x["node"] for x in (d.get("ok") or []) if x.get("node")]


def _probe_one(node):
    """在已切到的节点上试搜一次，看 E站 认不认这个出口。返回 (状态, 值)。"""
    time.sleep(0.8)                      # 切换要落定：Clash 重建连接有几百毫秒延迟
    eh_api.reset_ban()
    try:
        d = eh_api.search_page(PROBE_TERM, 0)
    except eh_api.EHBanned:
        return "ban", {"node": node, "wait": eh_api.ban_left()}
    except Exception as e:                                     # noqa: BLE001
        return "err", "%s: %s" % (type(e).__name__, str(e)[:46])
    works = len(d.get("works") or [])
    info = eh_vpn.exit_ip() or {}
    val = {"node": node, "ip": info.get("query") or "",
           "country": info.get("country") or "", "works": works}
    if works < 10:
        # 不报封禁、却几乎搜不到东西：E站 对云厂商 IP 段是**静默降级**的
        # （AWS 13.159.x / 54.64.x 实测恒为 0 条，普通机房 IP 同词 25 条）。
        # 这种节点拿来做清单，会把「其实有源」全误判成「E站 也没有」，必须剔除。
        return "empty", val
    return "ok", val


def probe(need=10, limit=0, resume=False):
    """逐个节点试搜一次，凑够 need 个可用出口就停，结果落 POOL。

    机场节点是共享出口，一大半早被别人的请求打到封禁了——按名字顺序轮会一路撞墙，
    先花几分钟探一遍，后面每部都能换到真能用的节点。
    `resume` 接着上次探：已判定的节点不重复测（失败节点一次就是一次被封请求）。
    """
    pool = eh_vpn.nodes()
    if limit:
        pool = pool[:limit]
    ok, bad, empty = [], [], []
    if resume:
        ok, bad, empty = _pool_carry()
        done = {x["node"] for x in ok + bad + empty}
        pool = [n for n in pool if n not in done]
        print("续探：已判定 %d 个，剩 %d 个" % (len(done), len(pool)), flush=True)
    print("探测 %d 个节点，凑够 %d 个可用即停（每个约 6~10 秒）" % (len(pool), need),
          flush=True)
    for i, node in enumerate(pool, 1):
        if len(ok) >= need:
            break
        switched, why = eh_vpn.switch(node)
        if not switched:
            print("[%2d] ✗ 切换失败 %s（%s）" % (i, node[:26], why), flush=True)
            continue
        st, val = _probe_one(node)
        if st == "ok":
            ok.append(val)
            print("[%2d] ✓ %-28s %-15s %-14s %d 条"
                  % (i, node[:28], val["ip"], val["country"], val["works"]), flush=True)
        elif st == "ban":
            bad.append(val)
            print("[%2d] ⊘ %-28s 还需 %.0f 分钟" % (i, node[:28], val["wait"] / 60), flush=True)
        elif st == "empty":
            empty.append(val)
            print("[%2d] ○ %-28s %-15s 只回 %d 条（静默降级，剔除）"
                  % (i, node[:28], val["ip"], val["works"]), flush=True)
        else:
            print("[%2d] ? %-28s %s" % (i, node[:28], val), flush=True)
    _save_pool(ok, bad, empty)
    print("\n可用 %d 个 / 已判定 %d 个 · 池子：%s"
          % (len(ok), len(ok) + len(bad) + len(empty), POOL))
    return len(ok)


def _pool_carry():
    """读上次的判定结果，把 works 太低的从「可用」里剔出去（判据改过时的兜底）。"""
    try:
        with open(POOL, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError, TypeError):
        return [], [], []
    return ([x for x in (old.get("ok") or []) if int(x.get("works") or 0) >= 10],
            list(old.get("banned") or []), list(old.get("empty") or []))


def _save_pool(ok, bad, empty):
    """按出口 IP 去重后再存：节点名不同、IP 相同的只留一个。

    实测「新加坡3」与「新加坡4」都是 203.27.106.146——按名字轮换等于没换，
    而轮换的全部意义就是换 IP。
    """
    seen, uniq = set(), []
    for x in ok:
        ip = x.get("ip") or ""
        if ip and ip in seen:
            continue
        if ip:
            seen.add(ip)
        uniq.append(x)
    with open(POOL, "w", encoding="utf-8") as f:
        json.dump({"at": int(time.time()), "ok": uniq, "banned": bad, "empty": empty},
                  f, ensure_ascii=False, indent=1)


def rotate_node(idx, every, verify=False, pool=None):
    """每 every 部换一次出口；换了节点必须清熔断，否则旧 IP 的封禁记录会继续拒发。"""
    if every <= 0 or (idx - 1) % every:
        return True
    _old, new = eh_vpn.rotate(pool=pool)
    if not new:                                  # 池子里都标过了：清记录再轮一圈
        eh_vpn.clear_banned()
        _old, new = eh_vpn.rotate(pool=pool)
    if not new:
        print("   ⚠ 没有可用节点，沿用当前出口", flush=True)
        return False
    eh_api.reset_ban()
    tip = ""
    if verify:
        info = eh_vpn.exit_ip()
        tip = "（%s %s）" % (info.get("query") or "?", info.get("country") or "")
    print("   ↻ 出口 → %s%s" % (new, tip), flush=True)
    return True


def try_search(term, circle, pool=None, tries=2, by_group=False):
    """搜一次；封禁 / 节点不稳 / **空结果** 都换出口再来。返回 (候选, 错误说明)。

    空结果为什么要复验：E站 对部分机房 IP 是静默降级的——不报封禁、只给空页。
    照单收下就会把「其实有源」记成「E站 也没有」，整份清单直接失真。所以在两个
    不同出口上都拿到空，才算真没有。复验只做一次：池子里的出口是实测过能返回满页的，
    再多试只是白白消耗额度（一个 IP 撑不了几次请求）。
    """
    why, got_empty = "", False
    for k in range(tries):
        try:
            hits = find_work(term, circle, by_group)
        except eh_api.EHBanned as e:
            eh_vpn.mark_banned(eh_vpn.current())
            hits, why = None, "E站 封禁：%s" % str(e)[:60]
        except Exception as e:                                 # noqa: BLE001
            hits, why = None, "%s: %s" % (type(e).__name__, str(e)[:60])
        else:
            if hits:
                return hits, ""
            got_empty, why = True, ""
        if k == tries - 1:
            break
        _old, new = eh_vpn.rotate(pool=pool)
        if not new:
            break
        eh_api.reset_ban()
        print("   ↻ 换出口复验 → %s（%s）" % (new, why or "空结果"), flush=True)
    return [], ("" if got_empty else (why or "搜索未成功"))


def _fill_hit(row, hits):
    """命中：取体积最小的那个版本（`find_work` 已按体积升序排好）。"""
    b = hits[0]
    row.update({"status": "only_eh", "aid": b["aid"], "token": b["token"],
                "akey": b["akey"], "ehTitle": b["title"], "ehJpn": b["jpn"],
                "ehBare": b["bare"], "ehPages": b["pages"], "ehSize": b["size"],
                "score": b["score"], "alts": len(hits), "gp": gp_of(b["size"])})
    return row


def scan_one(it, idx, every, verify=False, pool=None):
    """扫一部：换出口 → 搜 → 取体积最小的同作版本。返回一行结果。"""
    term = search_term(it["work"])
    generic = ref._too_generic(term)
    row = {"group": it["group"], "work": it["work"], "path": it["path"], "term": term,
           "pages": it["pages"], "size": it["size"], "state": it["state"], "byGroup": generic,
           "node": "", "status": "missing", "why": ""}
    if generic and not it["group"]:
        row["status"] = "generic"
        row["why"] = "标题太泛（%s）且没有社团名可退" % term
        return row
    rotate_node(idx, every, verify, pool)
    row["node"] = eh_vpn.current()
    hits, why = try_search(term, it["group"], pool, by_group=generic)
    if why:
        row["status"] = "error"
        row["why"] = why
        return row
    if hits:
        return _fill_hit(row, hits)
    if generic:                      # 短标题只能靠社团圈：搜过了还没有，就别再猜
        row["status"] = "generic"
        row["why"] = "标题太泛（%s），按社团「%s」搜过也没有" % (term, it["group"])
    return row


def summarize(rows):
    only = [r for r in rows if r["status"] == "only_eh"]
    return {"scanned": len(rows), "only_eh": len(only),
            "missing": sum(1 for r in rows if r["status"] == "missing"),
            "generic": sum(1 for r in rows if r["status"] == "generic"),
            "error": sum(1 for r in rows if r["status"] == "error"),
            "nometa": sum(1 for r in rows if r["status"] == "nometa"),
            "gp_total": sum(r.get("gp") or 0 for r in only),
            "mib_total": round(sum(r.get("ehSize") or 0 for r in only) / 1048576.0, 1)}


def _clip(s, n):
    s = str(s or "").replace("|", "/")
    return s if len(s) <= n else s[:n - 1] + "…"


def _md_row(n, r):
    return "| %d | %s | %s | %s→%s | %.1f MB | %s | %s | %d |" % (
        n, _clip(r["work"], 40), _clip(r["group"], 16),
        r.get("pages") or "?", r.get("ehPages") or "?",
        (r.get("ehSize") or 0) / 1048576.0,
        format(r.get("gp") or 0, ","), r.get("aid"), r.get("alts") or 1)


def _table(only):
    L = ["| # | 作品 | 社团 | 页数 | 体积 | GP | E站 aid | 候选 |",
         "|---:|---|---|---:|---:|---:|---|---:|"]
    for n, r in enumerate(only, 1):
        L.append(_md_row(n, r))
    return L


def write_md(rows, stat, elapsed):
    only = sorted((r for r in rows if r["status"] == "only_eh"),
                  key=lambda r: -(r.get("gp") or 0))
    miss = [r for r in rows if r["status"] == "missing"]
    L = ["# 只在 E站 有源的作品 · GP 成本清单", "",
         "扫描 **%d** 部 · 只此一站有 **%d** 部 · 合计约 **%s GP**（%.1f MiB）· 耗时 %d 分钟"
         % (stat["scanned"], stat["only_eh"], format(stat["gp_total"], ","),
            stat["mib_total"], int(elapsed // 60)), "",
         "> 单价 20 GP/MiB（捐赠者 15）。GP 靠 H@H 上传换，约 1 GB 上传 ≈ 1 GP，",
         "> 所以「%s GP」大致等于 %s GB 上传量。90 天未访问的冷门画廊可能上浮三倍，"
         % (format(stat["gp_total"], ","), format(stat["gp_total"], ",")),
         "> 实际扣费以 archiver 确认页显示为准。",
         "> GP 按**体积最小的那个同作版本**算（同一部常有 DL 版/翻译版，体积能差五倍），",
         "> 「候选」是 E站 上判定为同一部的版本数，换别的版本 GP 会跟着变。", ""]
    L += _table(only)
    if miss:
        L += ["", "## E站 也没有（已搜过，确认无源）", ""]
        L += ["- %s / %s" % (_clip(r["group"], 20), _clip(r["work"], 50)) for r in miss]
    gen = [r for r in rows if r["status"] == "generic"]
    if gen:
        L += ["", "## 标题太泛，无法自动判断（到搜索下载器里手动搜）", ""]
        L += ["- %s / %s" % (_clip(r["group"], 20), _clip(r["work"], 50)) for r in gen]
    err = [r for r in rows if r["status"] in ("error", "nometa")]
    if err:
        L += ["", "## 扫描失败（网络 / 解析问题，可重跑）", ""]
        L += ["- %s / %s —— %s" % (_clip(r["group"], 18), _clip(r["work"], 40),
                                   _clip(r["why"], 60)) for r in err]
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def pick_items(a):
    """按 --status / --limit 从报告里挑这一轮要扫的。"""
    items = load_items()
    if a.status:
        items = [x for x in items if x["state"] == a.status]
    return items[:a.limit] if a.limit else items


def _echo(row):
    """打印一部的结论。"""
    tag = {"only_eh": "💰", "missing": "·", "generic": "≈",
           "error": "✖", "nometa": "?"}[row["status"]]
    if row["status"] == "only_eh":
        extra = ("E站 aid%s · %s 页 · %.1f MB · 约 %s GP"
                 % (row.get("aid"), row.get("ehPages"),
                    (row.get("ehSize") or 0) / 1048576.0, format(row.get("gp") or 0, ",")))
    else:
        extra = row.get("why") or "E站 也搜不到"
    print("   %s %s" % (tag, extra[:110]), flush=True)


def run_probe(a):
    """--probe 模式：探完就退出，扫描留给下一次运行。"""
    if not probe(a.need, a.limit, a.resume):
        print("一个可用节点都没探到——E站 可能按机房封了整个段，换节点这条路走不通。")
        return 1
    print("再跑一次本脚本（不带 --probe）即可按这个池子扫。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="扫出「只有 E站 有源」的作品并估算 GP 成本")
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 部（0=全部）")
    ap.add_argument("--rotate-every", type=int, default=3, help="每 N 部换一次出口（0=不换）")
    ap.add_argument("--status", default="", help="只看某状态：no_source / error")
    ap.add_argument("--verify-ip", action="store_true", help="换节点后查一次真实出口 IP")
    ap.add_argument("--probe", action="store_true", help="只探测可用节点，写进池子后退出")
    ap.add_argument("--resume", action="store_true", help="探测接着上次（已判定的不重测）")
    ap.add_argument("--need", type=int, default=10, help="探测凑够几个可用节点（默认 10）")
    a = ap.parse_args()

    if not eh_vpn.available():
        print("Clash 控制接口不可用（%s）。确认 Clash 在跑，且 EH_CLASH_SECRET 正确。"
              % eh_vpn.CTRL)
        return 1
    if a.probe:
        return run_probe(a)
    items = pick_items(a)
    if not items:
        print("报告里没有待扫条目（先跑 scripts/refetch_ext_watermarks.py）。")
        return 1
    pool = load_pool()
    print("待扫 %d 部 | 组 %s | 每 %d 部换出口 | 节点池 %s"
          % (len(items), eh_vpn.GROUP, a.rotate_every,
             "%d 个" % len(pool) if pool else "未探测（按全部节点轮换，建议先 --probe）"),
          flush=True)

    rows, t0 = [], time.time()
    for i, it in enumerate(items, 1):
        print("\n[%d/%d] %s / %s" % (i, len(items), it["group"], it["work"][:42]), flush=True)
        row = scan_one(it, i, a.rotate_every, a.verify_ip, pool)
        rows.append(row)
        _echo(row)

    stat, elapsed = summarize(rows), time.time() - t0
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"stat": stat, "rows": rows, "at": int(time.time())},
                  f, ensure_ascii=False, indent=1)
    write_md(rows, stat, elapsed)
    print("\n==== 汇总 ====")
    print("  扫 %d 部：只此一站有 %d / E站也没有 %d / 标题太泛 %d / 失败 %d"
          % (stat["scanned"], stat["only_eh"], stat["missing"], stat["generic"],
             stat["error"] + stat["nometa"]))
    if stat["only_eh"]:
        print("  合计 %.1f MiB，约 %s GP（≈ %s GB 上传量）"
              % (stat["mib_total"], format(stat["gp_total"], ","),
                 format(stat["gp_total"], ",")))
    print("  清单：%s" % OUT_MD)
    return 0


if __name__ == "__main__":
    sys.exit(main())
