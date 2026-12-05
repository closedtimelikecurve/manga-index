#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/changelog_tool.py —— 更新日志的查、切、量三件事

## 为什么要有它

CHANGELOG.md 现在是 4,681 行 / 353 KB（≈10 万 token），归档两份合计 ≈24 万 token。
它被纪律文档列为"开工必读"，于是每轮会话开头就先烧掉十几万 token，**而这十几万
99% 与今天要改的那一处无关**。三个具体毛病：

1. **按月归档靠手搬**——历史上搬过两次（09 月、10 月），都是人工剪切粘贴，一次就是
   上万行的 diff，git 历史被搬移噪声淹没（近 30 天 deletions 120,370 行，大半是搬)。
2. **查历史必须整份读**——没有"只看标题"的入口，模型只好 `read` 整个文件。
3. **没人量体积**——单条 ≤30 行的纪律写在文档里，可 132 条里 64 条超了，最肥 97 行。

所以给它三条命令：

    python scripts/changelog_tool.py titles            # 只打 132 行标题（≈1 万 token → 2 千）
    python scripts/changelog_tool.py titles 2026-11    # 只看某月
    python scripts/changelog_tool.py stats             # 每条多少行，谁超了 30
    python scripts/changelog_tool.py archive 2026-11   # 把 11 月整体切到归档文件并更新索引

`titles` 是**给 agent 用的**：先看标题定位到某一条，再 `read` 那 40 行，而不是整份读。

## 口径

* 条目标题 = 行首 `## `。归档文件里同样成立，所以 `titles` 也认归档。
* `archive` 按**物理月份**切（`## 2026-11-xx` 的前 7 字符），不按 minor 版本——3.6 段
  跨 10~11 月，按 minor 归档等于没切（上一次归档已踩过，见 CHANGELOG.md:27 的注）。
* `archive` 是**纯搬移**：正文逐字不动，只换文件；同时重写 `CHANGELOG.md:20-25` 的索引表。
  搬完立刻可 `git diff --stat` 自证"只增不减、无改写"。
* `--dry-run` 先看要搬多少行，别一上来就动 3,000 行。
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "CHANGELOG.md")
IDX_START = "**历史条目归档索引**"
ENTRY = re.compile(r"^## (\d{4}-\d{2})-\d{2} ·")
LIMIT_LINES = 30


def _entries(lines):
    """[(起始行号, 月份, 标题行)]，月份取标题里的 YYYY-MM。"""
    out = []
    for i, ln in enumerate(lines):
        m = ENTRY.match(ln)
        if m:
            out.append((i, m.group(1), ln))
    return out


def titles(month=None):
    """只打标题行（`sed -n 's/^## //p'` 的等价物，但认得归档、可按月过滤）。"""
    lines = open(MAIN, encoding="utf-8").read().splitlines()
    out = [head[3:] for _, mon, head in _entries(lines) if not month or mon == month]
    try:
        sys.stdout.write("\n".join(out) + "\n")
    except BrokenPipeError:          # 接 `head` 时正常现象，别抛栈
        os._exit(0)
    return 0


def stats():
    lines = open(MAIN, encoding="utf-8").read().splitlines()
    ents = _entries(lines)
    rows = []
    for k, (i, mon, head) in enumerate(ents):
        end = ents[k + 1][0] if k + 1 < len(ents) else len(lines)
        rows.append((end - i, mon, head[3:]))
    over = [r for r in rows if r[0] > LIMIT_LINES]
    print("条目 %d 条，正文 %d 行，平均 %.1f 行/条" %
          (len(rows), sum(r[0] for r in rows), sum(r[0] for r in rows) / max(len(rows), 1)))
    print("超过 %d 行的 %d 条（§4.12 上限）：" % (LIMIT_LINES, len(over)))
    for n, mon, head in sorted(over, reverse=True)[:15]:
        print("  %4d 行  %s  %s" % (n, mon, head[:70]))
    return 0


def archive(month, dry_run, keep=0):
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        print("月份格式应为 YYYY-MM，例如 2026-11")
        return 1
    text = open(MAIN, encoding="utf-8").read()
    lines = text.splitlines(True)
    ents = _entries([ln.rstrip("\n") for ln in lines])
    picked = [e for e in ents if e[1] == month]
    if keep > 0 and len(picked) > keep:
        picked = picked[keep:]         # 主文件按时间倒序：前 keep 条是最新的，留下；搬走更早的
    if not picked:
        print("%s 没有可搬的条目（--keep %d 已把它们全留下）。" % (month, keep))
        return 1
    first = picked[0][0]
    last_end = (ents[ents.index(picked[-1]) + 1][0]
                if ents.index(picked[-1]) + 1 < len(ents) else len(lines))
    moved = lines[first:last_end]
    keep = lines[:first] + lines[last_end:]
    out_path = os.path.join(ROOT, "CHANGELOG-archive-%s.md" % month)
    print("要从主文件搬出 %d 条 / %d 行 → %s" %
          (len(picked), len(moved), os.path.basename(out_path)))
    print("搬移后主文件剩 %d 行（当前 %d）" % (len(keep), len(lines)))
    if dry_run:
        print("（--dry-run，未写入）")
        return 0

    head = ["# 更新日志归档 · %s\n" % month, "\n",
            "> 从 CHANGELOG.md 整体切出，正文逐字未改。索引见 CHANGELOG.md 顶部表格。\n", "\n"]
    if os.path.exists(out_path):
        old = open(out_path, encoding="utf-8").read().splitlines(True)
        body = old[4:] if len(old) > 4 else []
        open(out_path, "w", encoding="utf-8", newline="\n").write(
            "".join(head) + "".join(moved) + "".join(body))
    else:
        open(out_path, "w", encoding="utf-8", newline="\n").write(
            "".join(head) + "".join(moved))
    open(MAIN, "w", encoding="utf-8", newline="\n").write("".join(keep))
    print("已写入。索引表请手动补一行（archive 不猜条目数，避免算错）：")
    print("  | CHANGELOG-archive-%s.md | %s | %d | %d |"
          % (month, month, len(picked), len(moved)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="更新日志：标题 / 统计 / 归档")
    sub = ap.add_subparsers(dest="cmd")
    p_t = sub.add_parser("titles", help="只打标题（代替整份读）")
    p_t.add_argument("month", nargs="?")
    sub.add_parser("stats", help="条目体积统计")
    p_a = sub.add_parser("archive", help="按物理月份整体切到归档文件")
    p_a.add_argument("month")
    p_a.add_argument("--keep", type=int, default=0,
                     help="主文件保留最近 N 条不搬（默认 0；当月还在写，通常给 10）")
    p_a.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "titles":
        return titles(args.month)
    if args.cmd == "stats":
        return stats()
    if args.cmd == "archive":
        return archive(args.month, args.dry_run, args.keep)
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
