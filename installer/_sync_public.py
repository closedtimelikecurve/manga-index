# -*- coding: utf-8 -*-
"""把主库内容就地铺进**已存在**的公开仓库（覆盖写，不重建 git 历史）。

`make_public_snapshot.py` 的 main() 见到目标已存在就退出，适合首次生成；
日常同步（改了几行、想推上去）需要就地覆盖，所以这里直接复用它的
`_copy_tree` / `_write_public_extras` / `_scan` 三个函数，不复制任何清洗逻辑。

用法
----
    python installer/_sync_public.py [目标目录]
    python installer/_sync_public.py --dry      # 只报告，不写文件

目标默认 `<主库上级>/index-public/_app`，与 make_public_snapshot 的约定一致。
"""
import os
import sys

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROG_DIR, "scripts"))
sys.path.insert(0, PROG_DIR)

import make_public_snapshot as M  # noqa: E402


def default_dest():
    """默认同步目标：与主库平级（或再上一级）的公开仓库 _app 目录。"""
    base = os.path.dirname(PROG_DIR)
    for cand in (os.path.join(base, "index-public", "_app"),
                 os.path.join(os.path.dirname(base), "index-public", "_app")):
        if os.path.isdir(cand):
            return cand
    return os.path.join(base, "index-public", "_app")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv[1:]
    dest = os.path.abspath(args[0]) if args else default_dest()
    if not os.path.isdir(dest):
        raise SystemExit("目标不存在（首次请用 scripts/make_public_snapshot.py）：%s" % dest)
    if dry:
        print("目标：%s（--dry，不写文件）" % dest)
        return 0
    copied, skipped = M._copy_tree(dest)
    for rel in M._write_public_extras(dest) or []:
        copied.append(rel)
    print("复制 %d 个文件，剔除 %d 个" % (len(copied), len(skipped)))
    findings = M._scan(dest)
    if findings:
        print("⚠ 扫描发现 %d 条（人工确认后再提交）：" % len(findings))
        for f in findings[:40]:
            print("   ", f)
    else:
        print("扫描干净：无 token / 私人路径残留")
    return 0


if __name__ == "__main__":
    sys.exit(main())
