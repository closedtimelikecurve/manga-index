# -*- coding: utf-8 -*-
"""重复作品检测回归：指纹口径与"该留哪一份"的判据。

为什么钉这两条：
  * 指纹必须**跨打包**一致（同一套图换压缩率/换容器仍算同一份），否则清不干净；
  * 保留份必须偏向"真社团 + 正式名字"，否则会把作品留在只有一个作品的伪社团里
    （实测 Healthyman 只有 1 部，其实是 毎日健康生活 的罗马字写法，那个社团有 7 部）。
"""
import json
import os
import sys
import zipfile

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
sys.path.insert(0, os.path.join(PROG_DIR, "scripts"))

import find_duplicates as fd  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"x" * 500


def _mk_zip(path, pages, names=None, compress=zipfile.ZIP_STORED):
    names = names or ["%02d.jpg" % (i + 1) for i in range(len(pages))]
    with zipfile.ZipFile(str(path), "w", compression=compress) as z:
        for n, data in zip(names, pages):
            z.writestr(n, data)
    return path


def test_fingerprint_same_pages_different_compression(tmp_path):
    """同一套图换压缩率 → 指纹一致（整包 sha1 会不同，这正是不能用它的原因）。"""
    a = _mk_zip(tmp_path / "a.zip", [JPG, JPG + b"1"], compress=zipfile.ZIP_STORED)
    b = _mk_zip(tmp_path / "b.zip", [JPG, JPG + b"1"], compress=zipfile.ZIP_DEFLATED)
    fa, na = fd.zip_fingerprint(str(a))
    fb, nb = fd.zip_fingerprint(str(b))
    assert na == nb == 2
    assert fa == fb
    assert os.path.getsize(a) != os.path.getsize(b)      # 两个包体积确实不同


def test_fingerprint_separates_different_pages(tmp_path):
    a = _mk_zip(tmp_path / "a.zip", [JPG, JPG])
    b = _mk_zip(tmp_path / "b.zip", [JPG, JPG + b"different"])
    assert fd.zip_fingerprint(str(a))[0] != fd.zip_fingerprint(str(b))[0]


def test_scan_reports_pair_and_skips_singletons(tmp_path):
    _mk_zip(tmp_path / "a.zip", [JPG, JPG + b"1"])
    _mk_zip(tmp_path / "a (2).zip", [JPG, JPG + b"1"])
    _mk_zip(tmp_path / "solo.zip", [JPG, b"zzz"])
    idx = {"v": 3, "works": {
        "k1": {"name": "本子甲", "path": str(tmp_path / "a.zip"), "kind": "archive",
               "pages": 2, "size": 10, "circle": "甲社", "mtime": 100},
        "k2": {"name": "本子甲 (2)", "path": str(tmp_path / "a (2).zip"), "kind": "archive",
               "pages": 2, "size": 10, "circle": "甲社", "mtime": 200},
        "k3": {"name": "本子乙", "path": str(tmp_path / "solo.zip"), "kind": "archive",
               "pages": 2, "size": 10, "circle": "乙社", "mtime": 100},
    }}
    f = tmp_path / "index.json"
    f.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    dups, skipped = fd.scan(str(f))
    assert len(dups) == 1 and len(dups[0]["works"]) == 2
    names = {w["name"] for w in dups[0]["works"]}
    assert names == {"本子甲", "本子甲 (2)"}          # 单独那份不进任何重复组
    assert skipped == 0                              # skipped 只统计"算不出指纹"的作品


def test_pick_keeper_prefers_plain_name_then_bigger_circle():
    """保留份判据：无 (N) 后缀优先；同分时看社团作品数。"""
    group = [
        {"name": "本子甲 (2)", "path": "/x/甲社/本子甲 (2).zip", "pages": 10,
         "circle": "甲社", "_circle_size": 5, "mtime": 1},
        {"name": "本子甲", "path": "/x/甲社/本子甲.zip", "pages": 10,
         "circle": "甲社", "_circle_size": 5, "mtime": 9},
    ]
    assert fd._pick_keeper(group) == 1

    # 名字都干净、页数相同 → 留社团更"实在"的那份（Healthyman vs 毎日健康生活 的真实案例）
    group2 = [
        {"name": "Watashi no Otou-san", "path": "/x/Healthyman/w.zip", "pages": 20,
         "circle": "Healthyman", "_circle_size": 1, "mtime": 1},
        {"name": "「わたしのおとーさん」", "path": "/x/毎日健康生活/w.zip", "pages": 20,
         "circle": "毎日健康生活", "_circle_size": 7, "mtime": 9},
    ]
    assert fd._pick_keeper(group2) == 1

    # 页数不同则以"更完整"为准，哪怕它在小社团里
    group3 = [
        {"name": "A", "path": "/x/小社/a.zip", "pages": 40,
         "circle": "小社", "_circle_size": 1, "mtime": 5},
        {"name": "B", "path": "/x/大社/b.zip", "pages": 12,
         "circle": "大社", "_circle_size": 99, "mtime": 1},
    ]
    assert fd._pick_keeper(group3) == 0