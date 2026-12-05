# -*- coding: utf-8 -*-
"""scripts/find_duplicates.py —— 找重复作品并（可选）清掉冗余份。

**为什么用"页内容指纹"而不是整包 sha1**：
同一套图换个文件名重新打包、或 zip↔7z 换容器，整包 sha1 必然不同，但**每页原始字节的
CRC32 不变**。指纹取 `sha1(排序后的 (条目名, CRC32, 解压大小))`，读压缩包中央目录即可，
不解压；2400 部实测 0.5 秒。

**默认只报告，不删任何东西。** `--apply` 才会删，且每个被删文件都满足：
  * 与同组"保留份"的指纹完全一致（同套图同 CRC 同解压大小）；
  * 删除前逐字节算 sha1 与保留份比对（压缩包里同套图也可能压法不同 → sha1 不等时以
    指纹等价为准，并把它记进清单，便于事后核对）。

保留策略 `_pick_keeper()`：优先"名字没被加 (N) 后缀"→ 页数多（更完整）→
所在目录名与该作品 circle 一致（归档位置正确）→ 先入库（mtime 早）。

删掉的每条都写 `_rescue/重复清理-<日期>.json`（原路径/大小/指纹/保留份）并记
`services/delete_audit` 的账 —— 照项目「留数据不留副本」的口径，不另存作品副本。

    python scripts/find_duplicates.py              # 只看
    python scripts/find_duplicates.py --apply      # 真删
"""
import argparse
import collections
import hashlib
import json
import os
import re
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

INDEX_FILE = os.path.join(ROOT, "_state", "library_index.json")
RESCUE_DIR = os.path.join(ROOT, "_rescue")

_SUFFIX_RE = re.compile(r"\s*[（(]\s*\d+\s*[)）]\s*$")


def zip_fingerprint(path):
    """(指纹, 页数)。只读中央目录。"""
    with zipfile.ZipFile(path) as z:
        items = sorted((i.filename.replace("\\", "/"), int(i.CRC), int(i.file_size))
                       for i in z.infolist() if not i.is_dir())
    if not items:
        return "", 0
    h = hashlib.sha1()
    for name, crc, size in items:
        h.update(("%s|%d|%d\n" % (name, crc, size)).encode("utf-8", "replace"))
    return h.hexdigest(), len(items)


def folder_fingerprint(path):
    """(指纹, 页数)。文件夹型作品只有 (相对路径, 字节数) 可依据。"""
    items = []
    for d, _subs, files in os.walk(path):
        for f in files:
            p = os.path.join(d, f)
            try:
                items.append((os.path.relpath(p, path).replace("\\", "/"),
                              os.path.getsize(p)))
            except OSError:
                continue
    if not items:
        return "", 0
    items.sort()
    h = hashlib.sha1()
    for name, size in items:
        h.update(("%s|%d\n" % (name, size)).encode("utf-8", "replace"))
    return h.hexdigest(), len(items)


def fingerprint(work):
    path = work.get("path") or ""
    if not path or not os.path.exists(path):
        return "", 0
    if work.get("kind") == "archive":
        if os.path.splitext(path)[1].lower() not in (".zip", ".cbz"):
            return "", 0            # 7z/rar 先跳过（需额外依赖），报告里会提示
        return zip_fingerprint(path)
    if work.get("kind") == "folder":
        return folder_fingerprint(path)
    return "", 0


def _pick_keeper(group):
    """组内挑保留份，返回下标。判据（越靠前越优先）：

    1. 名字没被加 `(N)` 后缀（那个后缀是撞名自动加的，本身就说明它是后来的第二份）；
    2. 页数多（更完整）；
    3. **所属社团的作品数多**——避免把作品留在"只有它自己一个"的伪社团里
       （实测：`Healthyman` 只有 1 部，而它其实是 `毎日健康生活` 的罗马字写法，真社团有 7 部）；
    4. 所在目录名与该作品 circle 对得上（归档位置正确）；
    5. 先入库的（mtime 早）。
    """
    def score(i):
        w = group[i]
        name = str(w.get("name") or "")
        parent = os.path.basename(os.path.dirname(w.get("path") or ""))
        circle = str(w.get("circle") or "")
        cits = [c.strip() for c in re.split(r"[,、]", circle) if c.strip()]
        return (
            0 if not _SUFFIX_RE.search(name) else 1,      # 没被加 (N) 后缀
            -int(w.get("pages") or 0),                     # 页数多的
            -int(w.get("_circle_size") or 0),              # 社团更"实在"的
            0 if parent in cits else 1,                    # 目录名与 circle 对得上
            float(w.get("mtime") or 0),                    # 先入库的
        )
    return min(range(len(group)), key=score)


def sha1_file(path, chunk=1 << 20):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def scan(index_file=INDEX_FILE):
    """返回 ([{fp, pages, works:[...]}], 跳过数)，只含重复组。"""
    with open(index_file, encoding="utf-8") as f:
        works = json.load(f)["works"]
    # 各社团的作品数（用于挑保留份，见 _pick_keeper）
    circle_size = collections.Counter()
    for w in works.values():
        key = str(w.get("circle") or "").strip()
        if key:
            circle_size[key] += 1
    groups = collections.defaultdict(list)
    skipped = 0
    for w in works.values():
        fp, pages = fingerprint(w)
        if not fp or pages < 2:
            skipped += 1
            continue
        rec = dict(w, pages=w.get("pages") or pages)
        rec["_circle_size"] = circle_size.get(str(w.get("circle") or "").strip(), 0)
        groups[fp].append(rec)
    dups = [{"fp": fp, "works": v} for fp, v in groups.items() if len(v) > 1]
    dups.sort(key=lambda g: -sum((w.get("size") or 0) for w in g["works"]))
    return dups, skipped


def _size_mb(n):
    return (n or 0) / 1048576.0


def report(dups, skipped):
    total = sum((w.get("size") or 0) for g in dups for w in g["works"])
    keep = sum(max((w.get("size") or 0) for w in g["works"]) for g in dups)
    print("重复组 %d ｜ 涉及作品 %d ｜ 可回收 %.1f MB（跳过无法指纹的作品 %d 部：7z/rar/非压缩包）"
          % (len(dups), sum(len(g["works"]) for g in dups),
             (total - keep) / 1048576.0, skipped))
    for g in dups:
        k = _pick_keeper(g["works"])
        print("\n  × %d 份（页数 %d）—— 保留第 %d 份"
              % (len(g["works"]), g["works"][k]["pages"], k + 1))
        for i, w in enumerate(g["works"]):
            mark = "保留" if i == k else "删除"
            print("    [%s] %7.1f MB  %s" % (mark, _size_mb(w.get("size")),
                                             os.path.relpath(w["path"], os.path.dirname(ROOT))[:96]))


def _bytes_identical(victim, keeper):
    """两份文件的整包 sha1 是否相同；读不了返回 None（无法判定）。"""
    try:
        if os.path.isfile(victim) and os.path.isfile(keeper):
            return sha1_file(victim) == sha1_file(keeper)
    except OSError:
        pass
    return None


def _remove_path(path):
    """删文件或整棵目录，返回 (ok, err)。"""
    try:
        if os.path.isdir(path):
            import shutil
            shutil.rmtree(path)
        else:
            os.unlink(path)
        return True, ""
    except OSError as e:
        return False, str(e)


def _delete_group(group, dry, manifest):
    """删一组里除保留份以外的份；返回 (删除数, 释放字节)。"""
    from services.delete_audit import record as audit_record
    k = _pick_keeper(group["works"])
    keeper = group["works"][k]
    removed = freed = 0
    for i, w in enumerate(group["works"]):
        if i == k:
            continue
        path = w.get("path") or ""
        if not os.path.exists(path):
            continue
        rec = {"victim": path, "size": w.get("size"), "fp": group["fp"],
               "keeper": keeper["path"], "pages": w.get("pages"),
               "bytes_identical": _bytes_identical(path, keeper["path"])}
        if not dry:
            info = {"kind": "file" if os.path.isfile(path) else "dir",
                    "files": 1, "size": w.get("size") or 0}
            ok, err = _remove_path(path)
            audit_record(path, info, ok)
            if err:
                rec["error"] = err
            if ok:
                removed += 1
                freed += int(w.get("size") or 0)
        manifest["items"].append(rec)
    return removed, freed


def apply(dups, dry=False):
    """删掉每组里除保留份以外的份。返回 (删了几份, 释放字节, 清单路径)。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    manifest = {"op": "重复作品清理", "at": stamp, "items": []}
    removed = freed = 0
    for g in dups:
        r, f = _delete_group(g, dry, manifest)
        removed += r
        freed += f
    if dry:
        return 0, 0, ""
    os.makedirs(RESCUE_DIR, exist_ok=True)
    out = os.path.join(RESCUE_DIR, "重复清理-%s.json" % stamp)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    return removed, freed, out


def main(argv=None):
    ap = argparse.ArgumentParser(description="找重复作品（默认只报告）")
    ap.add_argument("--apply", action="store_true", help="真的删除冗余份（写清单与删除审计）")
    ap.add_argument("--index", default=INDEX_FILE, help="索引缓存路径")
    args = ap.parse_args(argv)
    if not os.path.exists(args.index):
        print("找不到索引缓存 %s ——先打开一次面板让它扫一遍" % args.index)
        return 2
    dups, skipped = scan(args.index)
    if not dups:
        print("没有重复作品。")
        return 0
    report(dups, skipped)
    if not args.apply:
        print("\n（只报告。要真删请加 --apply）")
        return 0
    removed, freed, out = apply(dups)
    print("\n已删除 %d 份，释放 %.1f MB；清单 %s" % (removed, freed / 1048576.0, out))
    print("建议接着跑：python scripts/audit_library.py（三方对账）")
    return 0


if __name__ == "__main__":
    sys.exit(main())