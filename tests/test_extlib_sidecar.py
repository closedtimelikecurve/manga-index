# -*- coding: utf-8 -*-
"""换源候选包的旁注清理（3.9.27）。

用户原话："我的收件箱里怎么忽然多了一堆 json 文件和外部库作品"。
换源候选包一律下到收件箱，站点下载器会顺手写一份 `<zip>.meta.json`；包被
判定不合格要删、换成功也要被搬进外部库，两种情况下旁注都没人管——两天堆了
122 个孤儿（全部来自 nhentai）。这里守的就是两条路都必须把旁注一起带走。

站点搜索/下载全部打桩：真跑要联网，且会往真实收件箱落包。
"""
import json
import os
import sys
import time
import zipfile

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import common  # noqa: E402
from services import extlib_refetch as ref  # noqa: E402

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d4944415478da63f8ffff3f0005fe02fea735d1a20000000049454e44ae426082")


def _png(w, h):
    """指定像素尺寸的 PNG（分辨率判据要能测，1×1 的图测不出来）。"""
    import io as _io
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


def _zip(path, pages, size=(1, 1)):
    path = str(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = _PNG if size == (1, 1) else _png(*size)
    with zipfile.ZipFile(path, "w") as z:
        for i in range(pages):
            z.writestr("%03d.png" % (i + 1), data)
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    outer = tmp_path / "outer"
    target = _zip(outer / "社团A" / "[社团A (画师甲)] 夏天的记忆 [中国翻訳].zip", 4)
    monkeypatch.setitem(app.CFG, "root", str(lib))
    monkeypatch.setitem(app.CFG, "extlib_root", str(outer))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setattr(ref, "_rescue_root", lambda: str(tmp_path / "rescue"))
    monkeypatch.setattr(ref, "_after_replace", lambda path, new="", scope="extlib": None)
    monkeypatch.setattr(ref, "_JOB", dict(ref._JOB, running=False))
    from services import refsettle
    monkeypatch.setattr(refsettle, "RENAME_FILE", str(tmp_path / "refetch_names.json"))
    yield {"lib": lib, "outer": outer, "target": str(target), "tmp": tmp_path}
    with ref._LOCK:
        ref._JOB["running"] = False


def _wait_idle(timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        st = ref.status()
        if not st["running"]:
            return st
        time.sleep(0.02)
    return ref.status()


def _dl_with_meta(tmp, pages, size=(1, 1), pad=6000):
    """下包时连旁注一起写——复现真实下载器的行为，这正是孤儿的来源。"""
    def f(cand, on_progress=None):
        p = tmp / "dl" / ("%s.zip" % cand["aid"])
        _zip(p, pages, size)
        with open(str(p), "ab") as fh:          # 让体积可控（页数相同也能比出大小）
            fh.write(b"\0" * pad)
        with open(str(p) + ".meta.json", "w", encoding="utf-8") as fh:
            json.dump({"source": cand["site"], "gid": str(cand["aid"])}, fh)
        return str(p), None
    return f


def _pick(env, monkeypatch, dl, aid, title):
    monkeypatch.setattr(ref, "_download", dl)
    work = os.path.basename(env["target"])[:-4]
    body = {"group": "社团A", "work": work, "site": "wnacg", "aid": aid,
            "title": title, "pages": 6}
    assert app.app.test_client().post("/api/extlib/refetch/pick", json=body).get_json()["ok"]
    return _wait_idle(), env["tmp"] / "dl" / ("%s.zip" % aid)


def test_rejected_candidate_takes_its_meta_away(env, monkeypatch, pick_site):
    """候选包被拒（分辨率更低）时，包和旁注必须一起消失。"""
    import shutil as sh
    hi = env["tmp"] / "hi.zip"
    _zip(hi, 4, (60, 84))
    sh.copyfile(str(hi), env["target"])
    st, got = _pick(env, monkeypatch, _dl_with_meta(env["tmp"], 4, (1, 1), 20000),
                    71, "夏天的记忆 低清")
    assert st["ok"] is False and st["needForce"] is True, st
    assert not os.path.exists(str(got)), "不合格的包不该留在收件箱"
    assert not os.path.exists(str(got) + ".meta.json"), "旁注成了孤儿"


def test_swapped_candidate_takes_its_meta_away(env, monkeypatch, pick_site):
    """换源成功后包被搬进外部库，旁注同样不能留在收件箱。"""
    st, got = _pick(env, monkeypatch, _dl_with_meta(env["tmp"], 6), 72, "夏天的记忆 完全版")
    assert st["ok"] is True, st
    assert not os.path.exists(str(got)), "包应已搬走"
    assert not os.path.exists(str(got) + ".meta.json"), "旁注成了孤儿"


def test_drop_pkg_tolerates_missing_files(tmp_path):
    """两条路都会擦一遍：已经不在的包、没写过旁注都只当无事发生。"""
    ref._drop_pkg("")                              # 空路径
    ref._drop_pkg(str(tmp_path / "不存在.zip"))     # 文件早被搬走
    z = _zip(tmp_path / "a.zip", 2)
    ref._drop_pkg(z)
    assert not os.path.exists(z)


def test_candidate_never_lands_in_the_inbox(tmp_path, monkeypatch):
    """换源候选包下完立刻搬出收件箱——收件箱的语义是「待入库作品」。

    站点下载器只会往收件箱落盘，所以 `_download` 必须自己搬一次；否则候选包
    会和用户真正下载的作品混在一起（这正是 2026-11-14 那 6 个的来历）。
    """
    from services import crawl_pick
    inbox = tmp_path / "inbox"
    monkeypatch.setattr(common, "APP_DIR", str(tmp_path))
    z = _zip(inbox / "候选包.zip", 2)
    with open(z + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump({"source": "wnacg"}, fh)
    monkeypatch.setattr(crawl_pick, "_download",
                        lambda *a, **k: (z, None))
    got, err = ref._download({"site": "wnacg", "aid": 1, "title": "候选"}, None)
    assert err is None and got
    assert os.path.dirname(got) != str(inbox), "候选包不该留在收件箱"
    assert os.path.exists(got + ".meta.json"), "旁注要跟着包走"
    assert not os.path.exists(z), "原位置不该再有残留"


def test_stage_out_falls_back_when_move_fails(tmp_path, monkeypatch):
    """搬不动（文件被占用）时退回原路径，换源本身不能因此失败。"""
    monkeypatch.setattr(common, "APP_DIR", str(tmp_path))
    z = _zip(tmp_path / "inbox" / "占用中.zip", 2)
    monkeypatch.setattr(ref.shutil, "move",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("in use")))
    assert ref._stage_out(z) == z
    assert os.path.exists(z), "搬不动就得原样留着，后续 _drop_pkg 还能清"
