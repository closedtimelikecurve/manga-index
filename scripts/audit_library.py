# -*- coding: utf-8 -*-
"""文库三方对账：meta.db / library_index.json / 磁盘实际文件。

**为什么需要它。** 2026-10-30 四部 777~1036 页的作品被静默删除，事后是用户先想起
"确实有这么几部、500 页以上"，才被发现的——系统本身没有任何机制告诉任何人"少了东西"。
对账做的就是这件事：随时能回答「库里的记录和磁盘上的文件，还对不对得上」。

**只读。** 本脚本不移动、不删除、不写库，只打印报告。唯一的副作用是读文件。

用法：

    python scripts/audit_library.py                 # 人类可读报告
    python scripts/audit_library.py --json          # 机器可读（定时任务/CI 用）
    python scripts/audit_library.py --limit 20      # 每类最多列 20 条

退出码：0 = 无丢档；1 = 存在「有记录、没文件」（可用于定时报警）。

**路径一律 normcase 之后再比。** Windows 上 `D:\\<文库根>\\Someartist` 与 `D:\\<文库根>\\SomeArtist`
是同一个目录——用字符串直接比会把满库的文件误报成丢档（反过来也正是删档事故的成因）。
"""
import argparse
import json
import os
import sqlite3
import sys

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"_inbox", "_cache", "_logs", "_state", "_app", "_trash", "backups", ".git"}


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p))) if p else ""


def load_root(explicit=""):
    """确定文库根：显式参数 > config.json。"""
    if explicit:
        return os.path.abspath(explicit)
    for name in ("config.json", os.path.join("_app", "config.json")):
        path = os.path.join(APP_DIR, name)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return os.path.abspath(str(json.load(f).get("root") or ""))
            except (OSError, ValueError):
                continue
    return ""


def db_works(db_path):
    """DB 里的作品：{normcase 路径: {key, size, group}}。path 为空的记录单独计数。"""
    out, no_path = {}, 0
    if not os.path.isfile(db_path):
        return out, no_path
    con = sqlite3.connect("file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True)
    try:
        for key, path, size, group in con.execute(
                "SELECT key, path, size, group_name FROM works"):
            if not path:
                no_path += 1
                continue
            out[_norm(path)] = {"key": key, "size": int(size or 0), "group": group or ""}
    finally:
        con.close()
    return out, no_path


def index_works(index_path):
    """索引缓存里的作品：{normcase 路径: {key, size}}。"""
    out = {}
    if not os.path.isfile(index_path):
        return out
    try:
        with open(index_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return out
    for key, w in (data.get("works") or {}).items():
        path = w.get("path") if isinstance(w, dict) else ""
        if path:
            out[_norm(path)] = {"key": key, "size": int(w.get("size") or 0)}
    return out


def disk_files(root):
    """磁盘上的实际文件：{normcase 路径: 字节数}。跳过程序目录与隐藏目录。"""
    out = {}
    if not os.path.isdir(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if f.startswith("."):
                continue
            p = os.path.join(dirpath, f)
            try:
                out[_norm(p)] = os.stat(p).st_size
            except OSError:
                continue
    return out


def compare(db, idx, disk):
    """四方比对：丢档 / 孤儿 / 大小不符 / 索引不一致。"""
    report = {"missing": [], "orphan": [], "size_mismatch": [], "index_diff": []}
    for p, rec in db.items():
        if p not in disk:
            report["missing"].append({"path": p, "key": rec["key"],
                                      "size": rec["size"], "group": rec["group"]})
        elif int(rec["size"] or 0) and disk[p] != rec["size"]:
            report["size_mismatch"].append({"path": p, "db": rec["size"], "disk": disk[p]})
    for p, size in disk.items():
        if p not in db:
            report["orphan"].append({"path": p, "size": size})
    for p in set(idx) - set(db):
        report["index_diff"].append({"path": p, "why": "索引有、DB 无", "key": idx[p]["key"]})
    for p in set(db) - set(idx):
        report["index_diff"].append({"path": p, "why": "DB 有、索引无", "key": db[p]["key"]})
    return report


def _short(p, root):
    try:
        return os.path.relpath(p, root) if root else p
    except ValueError:
        return p


def render(report, root, counts, limit):
    out = ["=== 文库三方对账 ===",
           "文库根：%s" % (root or "(未知)"),
           "DB 记录 %d 条（另有 %d 条无路径，已跳过） / 索引 %d 条 / 磁盘 %d 个文件"
           % (counts["db"], counts["no_path"], counts["index"], counts["disk"]),
           ""]
    titles = {
        "missing": "[丢档] 有记录、没文件 —— 最严重，先查这里",
        "size_mismatch": "[大小不符] 同名文件内容被换过或记录过期",
        "orphan": "[孤儿] 磁盘有文件、库里没记录（新下载未入库，或索引未刷新）",
        "index_diff": "[索引不一致] 索引缓存与 DB 对不上（通常重扫一次即可）",
    }
    for kind in ("missing", "size_mismatch", "orphan", "index_diff"):
        items = report[kind]
        out.append("%s：%d 条" % (titles[kind], len(items)))
        for it in items[:limit]:
            if kind == "size_mismatch":
                out.append("    %s（DB %d / 磁盘 %d）"
                           % (_short(it["path"], root), it["db"], it["disk"]))
            elif kind == "index_diff":
                out.append("    %s（%s）" % (_short(it["path"], root), it["why"]))
            elif kind == "orphan":
                out.append("    %s（%.1f MB）" % (_short(it["path"], root), it["size"] / 1048576))
            else:
                out.append("    %s（社团「%s」，记录 %.1f MB）"
                           % (_short(it["path"], root), it["group"], it["size"] / 1048576))
        if len(items) > limit:
            out.append("    …还有 %d 条（--limit 调整显示条数）" % (len(items) - limit))
        out.append("")
    if not report["missing"] and not report["size_mismatch"]:
        out.append("结论：文库里没有丢档，记录与磁盘一致。")
    else:
        out.append("结论：存在不一致，见上面的 [丢档] / [大小不符]。")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="文库三方对账（只读）")
    ap.add_argument("--root", default="", help="文库根（默认读 config.json）")
    ap.add_argument("--db", default=os.path.join(APP_DIR, "meta.db"))
    ap.add_argument("--index", default=os.path.join(APP_DIR, "_state", "library_index.json"))
    ap.add_argument("--limit", type=int, default=10, help="每类最多列几条")
    ap.add_argument("--json", action="store_true", help="输出 JSON（机器可读）")
    args = ap.parse_args(argv)

    root = load_root(args.root)
    if not root or not os.path.isdir(root):
        print("文库根不存在：%r（用 --root 指定，或检查 config.json）" % root, file=sys.stderr)
        return 2

    db, no_path = db_works(args.db)
    idx = index_works(args.index)
    disk = disk_files(root)
    report = compare(db, idx, disk)

    if args.json:
        print(json.dumps({
            "root": root,
            "counts": {"db": len(db), "no_path": no_path, "index": len(idx), "disk": len(disk)},
            "summary": {k: len(v) for k, v in report.items()},
            "report": report,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(report, root,
                     {"db": len(db), "no_path": no_path, "index": len(idx), "disk": len(disk)},
                     max(1, args.limit)))
    return 1 if report["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
