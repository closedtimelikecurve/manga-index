# -*- coding: utf-8 -*-
"""收件箱「增补信息 ≠ 归档」分离（2026-11-07 用户裁决）的服务端回归：
对收件项做增补信息（逐字段 / 整标题）后，文件只规范化改名、**留在收件箱**；
下一轮 /api/inbox/list 其余项原样在列、改名的项按新名带新提案；
归档只发生在「确认入库」。"""
import json
import os
import sys
import zipfile
sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)
import app  # noqa: E402
from tests.test_inbox import JPG, _make_zip, lib_env  # noqa: E402,F401


def _drop(name, tag=b"A"):
    _make_zip(os.path.join(app._inbox_dir(), name), tag=tag)


def test_inbox_fields_supplement_keeps_and_reproposes(lib_env):
    _drop("[社团A (画师乙)] 作品一.zip", tag=b"A")
    _drop("[社团B (画师丙)] 作品二.zip", tag=b"B")
    client = app.app.test_client()
    j = client.get("/api/inbox/list").get_json()
    assert len(j["items"]) == 2
    it_a = [i for i in j["items"] if i["name"].startswith("[社团A")][0]
    r = client.post("/api/supplement-info", json={
        "group": app.INBOX_GROUP, "work": str(it_a["id"]),
        "fields": {"circle": "社团A", "personal": "画师乙", "title": "作品一"}})
    assert r.status_code == 200 and r.get_json()["ok"], r.get_json()
    assert "仍在收件箱" in r.get_json()["message"]
    j2 = client.get("/api/inbox/list").get_json()
    names = sorted(i["name"] for i in j2["items"])
    assert names == sorted(["[社团A (画师乙)] 作品一.zip", "[社团B (画师丙)] 作品二.zip"]), names
    assert all(i["state"] == "pending" for i in j2["items"])
    prop = [i for i in j2["items"] if i["name"].startswith("[社团A")][0]["proposal"]
    assert prop["circle"] == "社团A" and prop["confidence"] == "high", prop


def test_inbox_title_supplement_keeps_and_confirm_archives(lib_env):
    name = "[社团C (画师丁)] 收件作品 (C102).zip"
    p = os.path.join(app._inbox_dir(), name)
    with zipfile.ZipFile(p, "w") as z:
        for i in range(1, 4):
            z.writestr("%03d.jpg" % i, JPG + b"C" + bytes([i]))
    client = app.app.test_client()
    it = client.get("/api/inbox/list").get_json()["items"][0]
    r = client.post("/api/supplement-title", json={
        "group": app.INBOX_GROUP, "work": str(it["id"]),
        "title": "[社团C (画师丁)] 整标题改的作品 (C102)"})
    assert r.status_code == 200 and r.get_json()["ok"], r.get_json()
    assert "仍在收件箱" in r.get_json()["message"], r.get_json()
    assert not (lib_env / "社团C").exists()          # 整标题模式也没有归档
    j2 = client.get("/api/inbox/list").get_json()
    assert len(j2["items"]) == 1 and "整标题改的作品" in j2["items"][0]["name"]
    # 分离后的归档路径：确认入库
    r3 = client.post("/api/inbox/confirm", json={"id": j2["items"][0]["id"]})
    assert r3.status_code == 200 and r3.get_json()["ok"], r3.get_json()
    moved = list((lib_env / "社团C").glob("*.zip"))
    assert len(moved) == 1 and "整标题改的作品" in moved[0].name


def test_inbox_confirm_migrates_reading_progress(lib_env):
    """3.7.126 需求①：先读后入库的进度要跟着搬进主库——
    收件箱/<id> 的 reading 行在确认入库后迁到 <社团>/<规范名>。"""
    _make_zip(os.path.join(app._inbox_dir(), "[社团A (画师乙)] 作品一.zip"), tag=b"A")
    client = app.app.test_client()
    it = client.get("/api/inbox/list").get_json()["items"][0]
    old_key = f"{app.INBOX_GROUP}/{it['id']}"
    app.meta.reading_set(old_key, 7, True)
    r = client.post("/api/inbox/confirm", json={"id": it["id"]})
    assert r.status_code == 200 and r.get_json()["ok"], r.get_json()
    moved = list((lib_env / "社团A").glob("*.zip"))[0]
    new_key = "社团A/" + moved.stem
    rd = app.meta.reading_get(new_key)
    assert rd and rd["last_page"] == 7 and rd["finished"], rd
    assert app.meta.reading_get(old_key)["last_page"] == 0      # 旧 key 上的进度已迁走


def test_inbox_supplement_rename_keeps_id(lib_env):
    """3.7.126 需求①前置：收件箱增补信息改名后登记行**原位重绑**（id 不变），
    进度继续锚在 收件箱/<id> 上，改名 + 确认入库后进度落到最终 key。"""
    _make_zip(os.path.join(app._inbox_dir(), "[社团A (画师乙)] 作品一.zip"), tag=b"A")
    client = app.app.test_client()
    it = client.get("/api/inbox/list").get_json()["items"][0]
    gid = it["id"]
    old_key = f"{app.INBOX_GROUP}/{gid}"
    app.meta.reading_set(old_key, 3, None)
    r = client.post("/api/supplement-info", json={
        "group": app.INBOX_GROUP, "work": str(gid),
        "fields": {"circle": "社团A", "personal": "画师乙", "title": "改名后"}})
    assert r.status_code == 200 and r.get_json()["ok"], r.get_json()
    row = app.meta.inbox_get(gid)
    assert row is not None and "改名后" in row["name"], row          # id 没换
    assert app.meta.reading_get(old_key)["last_page"] == 3           # 进度锚点没断（id 没换）
    prop = row["proposal"]
    if isinstance(prop, str):
        prop = json.loads(prop)                    # inbox_get 回的是原始 JSON 串
    assert prop["circle"] == "社团A" and prop["confidence"] == "high", prop
    r2 = client.post("/api/inbox/confirm", json={"id": gid})
    assert r2.status_code == 200 and r2.get_json()["ok"], r2.get_json()
    moved = list((lib_env / "社团A").glob("*.zip"))[0]
    rd = app.meta.reading_get("社团A/" + moved.stem)
    assert rd and rd["last_page"] == 3, rd
