# -*- coding: utf-8 -*-
"""收件箱端点的 HTTP 语义。

来由：`routes/inbox.py` 首次进变异测试，38 个变异体只杀死 17 个（45%）。存活点几乎全是
**HTTP 层**的东西——而这一层恰恰是用户唯一看得见的地方：

- `jsonify({"ok": False, ...})` 里的 `False` 被翻成 `True`：**失败却回"成功"**，
  前端按 `ok` 判断，界面显示"已入库/已删除"而实际什么都没发生。
- 状态码与 `ok` 不一致（400/404/500 配 `ok=True`）：脚本与 APP 两边读的东西不一样。
- `request.get_json(silent=True)` 的 `silent` 被去掉：没有 body 的 POST 直接抛异常，
  返回 HTML 错误页而不是 `{"ok": false, "message": ...}`。
- `max_age_h` 的保留条件（`max_age > 0 and age < max_age`）：反了就会把**刚下到一半**
  的文件删掉，或者一个都不删。
- `ROUTES` 里的 `is_mut` 标志：它决定这个端点是否在整个请求期持有扫描锁。
  删除/清半成品**不**该持锁（它们不动文库结构），入库类必须持锁。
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
from routes import inbox as route_inbox  # noqa: E402
from services import inbox as inbox_svc  # noqa: E402

JPG = b"\xff\xd8\xff\xe0 fake-jpg"
_ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)


@pytest.fixture()
def lib_env(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setattr(app, "INDEX_FILE", str(tmp_path / "library_index.json"))
    monkeypatch.setitem(app.CFG, "root", str(root))
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "term_blacklist", [])
    monkeypatch.setitem(app.CFG, "dissolved_circles", [])
    app.state.index_loaded = False
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    saved_known = dict(app.state.known)
    yield root
    app.state.known.clear()
    app.state.known.update(saved_known)
    app.state.index_keys.clear()


def _drop(name, tag=b"A", proposal=None, mtime_age_h=0):
    """在收件箱放一个 zip；给 proposal 时直接登记（绕过同步，便于构造特定提案）。"""
    p = os.path.join(app._inbox_dir(), name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(zipfile.ZipInfo("001.jpg", date_time=_ZIP_DATE_TIME), JPG + tag)
    if mtime_age_h:
        ts = time.time() - mtime_age_h * 3600
        os.utime(p, (ts, ts))
    if proposal is not None:
        app.meta.inbox_upsert(os.path.abspath(p), name, os.path.getsize(p),
                              int(os.path.getmtime(p)), app._sha1_file(p),
                              json.dumps(proposal, ensure_ascii=False))
    return p


def _client():
    return app.app.test_client()


def _prop(circle="社团甲", dup=None, kind="archive", new_name=None):
    # `v` 必须带上当前提案版本：没有版本戳的手写提案会被 `_inbox_sync` 当成
    # "旧规则算的"而重算一遍（circle/dup 全按真实文件重来，构造的意图就没了）。
    return {"v": inbox_svc._proposal_ver(), "kind": kind, "circle": circle, "bare": "",
            "new_name": new_name or "作品.zip",
            "action": "", "confidence": "high", "dup": dup}


# ---------------- 失败必须回 ok=False，且状态码与 ok 一致 ----------------

def test_confirm_without_body_returns_json_not_html(lib_env):
    """没有 body 的 POST 也要回 JSON（`silent=True` 去掉会抛 415/400 的 HTML 页）。"""
    r = _client().post("/api/inbox/confirm")

    body = r.get_json()
    assert body is not None, "回的不是 JSON，前端解析不了"
    assert body["ok"] is False, body
    assert r.status_code in (400, 404), (r.status_code, body)


def test_confirm_with_non_numeric_id_is_400(lib_env):
    """id 不是数字 → 明确回"缺少 id"（不能回 ok=True）。"""
    r = _client().post("/api/inbox/confirm", json={"id": "不是数字"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少 id" in body["message"], body


def test_confirm_unknown_id_is_404(lib_env):
    r = _client().post("/api/inbox/confirm", json={"id": 999999})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)
    assert "不存在" in body["message"], body


def test_confirm_already_confirmed_is_400(lib_env):
    _drop("作品.zip", proposal=_prop())
    client = _client()
    iid = client.get("/api/inbox/list").get_json()["items"][0]["id"]
    first = client.post("/api/inbox/confirm", json={"id": iid})
    assert first.get_json()["ok"] is True, first.get_json()

    r = client.post("/api/inbox/confirm", json={"id": iid})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "已入库" in body["message"], body


def test_delete_unknown_id_is_404(lib_env):
    r = _client().post("/api/inbox/delete", json={"id": 999999})

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_delete_reports_busy_file_as_500(lib_env, monkeypatch):
    """文件删不掉（被占用）→ 500 且 ok=False；回 ok=True 会让用户以为清干净了。"""
    _drop("作品.zip", proposal=_prop())
    client = _client()
    iid = client.get("/api/inbox/list").get_json()["items"][0]["id"]
    monkeypatch.setattr(app, "_delete", lambda p: False)

    r = client.post("/api/inbox/delete", json={"id": iid})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "删除失败" in body["message"], body


# ---------------- 列表：pending 只数"还在等且文件还在"的 ----------------

def test_list_pending_counts_only_pending_items(lib_env):
    """`pending` 只数"还在等"的项：`state == "pending" and exists` 的 and 改成 or，
    已入库的项也会被算进去，角标永远不会清。

    文件已消失的那类由 `_inbox_sync` 直接清掉（另一条测试覆盖），这里用 confirmed 构造。
    """
    _drop("在等待.zip", proposal=_prop(new_name="在等待.zip"))
    _drop("已入库.zip", proposal=_prop(new_name="已入库.zip"))
    client = _client()
    items = {it["name"]: it for it in client.get("/api/inbox/list").get_json()["items"]}
    app.meta.inbox_set_state(items["已入库.zip"]["id"], "confirmed")

    body = client.get("/api/inbox/list").get_json()

    assert body["total"] == 2, body
    assert body["pending"] == 1, "已入库的项被算进待确认数了"


def test_list_drops_registered_items_whose_file_is_gone(lib_env):
    """登记的源文件消失 → 同步时摘掉登记（否则收件箱永远挂一条打不开的项）。"""
    gone = _drop("没了的.zip", proposal=_prop(new_name="没了的.zip"))
    os.remove(gone)

    body = _client().get("/api/inbox/list").get_json()

    assert body["total"] == 0 and body["pending"] == 0, body


def test_list_survives_broken_proposal_json(lib_env, monkeypatch):
    """提案 JSON 坏掉不能让整页 500（历史数据/手工改坏都可能）。"""
    p = _drop("坏提案.zip", proposal=_prop(new_name="坏提案.zip"))
    monkeypatch.setattr(app, "_inbox_sync", lambda: None)      # 别让同步把它重写回正常值
    con = app.meta._connect()
    con.execute("UPDATE inbox SET proposal='{坏数据' WHERE src=?", (os.path.abspath(p),))
    con.commit()

    body = _client().get("/api/inbox/list").get_json()

    assert body["ok"] is True and body["total"] == 1, body
    assert body["items"][0]["proposal"] == {}, body["items"][0]


# ---------------- 清半成品：max_age_h 的保留条件 ----------------

def test_purge_parts_respects_max_age(lib_env):
    """max_age_h=2 时：3 小时前的删掉、刚建的保留。

    条件写成 `and` 的任一侧反了，都会变成"全删"或"全留"。
    """
    old = _drop("旧.zip.part", mtime_age_h=3)
    fresh = _drop("新.zip.part", mtime_age_h=0)

    body = _client().post("/api/inbox/purge-parts", json={"max_age_h": 2}).get_json()

    assert body["removed"] == 1 and body["kept"] == 1, body
    assert not os.path.exists(old), "过期的半成品没删"
    assert os.path.exists(fresh), "刚下到一半的文件被删了"


def test_purge_parts_without_age_removes_all(lib_env):
    """不传 max_age_h（或 0）= 全部清理。"""
    a = _drop("甲.zip.part", mtime_age_h=5)
    b = _drop("乙.zip.part", mtime_age_h=0)

    body = _client().post("/api/inbox/purge-parts", json={}).get_json()

    assert body["removed"] == 2 and body["kept"] == 0, body
    assert not os.path.exists(a) and not os.path.exists(b)


# ---------------- 一键入库：unsupported 与疑似重复的区别 ----------------

def test_confirm_all_skips_unsupported_and_dup(lib_env):
    """unsupported **不计数**（它不是待裁决项）；疑似重复计入 skipped，留给人工。

    疑似重复这一项必须是**真的**重复：`_inbox_proposal_live` 会按当前状态复核 dup，
    指向空气的假 dup 一律清掉——它修的正是"对方删了还一直提示重复"。
    """
    _drop("不支持.zip", proposal=_prop(kind="unsupported", new_name="不支持.zip"))
    # 库里先放一份同内容作品，收件项才算真·库内重复
    libp = os.path.join(str(lib_env), "社团X", "旧的.zip")
    os.makedirs(os.path.dirname(libp), exist_ok=True)
    with zipfile.ZipFile(libp, "w") as z:
        z.writestr(zipfile.ZipInfo("001.jpg", date_time=_ZIP_DATE_TIME), JPG + b"D")
    app.meta.work_register_sha1("社团X/旧的", libp, os.path.getsize(libp),
                                app._sha1_file(libp))
    _drop("疑似重复.zip", tag=b"D",
          proposal=_prop(dup={"scope": "library", "name": "社团X/旧的"},
                         new_name="疑似重复.zip"))
    _drop("[社团甲] 正常.zip", proposal=_prop(new_name="[社团甲] 正常.zip"))

    body = _client().post("/api/inbox/confirm-all", json={}).get_json()

    assert body["confirmed"] == 1, body
    assert body["skipped"] == 1, body
    assert "跳过疑似重复 1 项" in body["message"], body["message"]
    assert os.path.exists(os.path.join(app._inbox_dir(), "不支持.zip")), "不支持的类型被搬走了"


# ---------------- ROUTES 的扫描锁语义 ----------------

def test_route_mutating_flags(lib_env):
    """入库类端点必须持扫描锁（会动文库结构）；删除/清半成品不持锁。

    `is_mut` 翻错不会让功能坏掉，但会让"删一个收件项"整段时间卡住扫描，
    或者反过来——入库边搬文件边被扫描读到半截状态。
    """
    flags = {rule: is_mut for _m, rule, _fn, is_mut in route_inbox.ROUTES}

    assert flags == {
        "/api/inbox/list": True,
        "/api/inbox/confirm": True,
        "/api/inbox/confirm-all": True,
        "/api/inbox/delete": False,
        "/api/inbox/purge-parts": False,
    }, flags


# ---------------- 无 body / 非数字 id：解析路径一个都不能少 ----------------

def test_delete_with_non_numeric_id_is_400(lib_env):
    r = _client().post("/api/inbox/delete", json={"id": "不是数字"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "缺少 id" in body["message"], body


def test_delete_without_body_returns_json(lib_env):
    """无 body 的删除请求也回 JSON（`silent=True` 去掉会变成 415 的 HTML 页）。"""
    r = _client().post("/api/inbox/delete")

    body = r.get_json()
    assert body is not None, "回的不是 JSON"
    assert body["ok"] is False, body
    assert r.status_code in (400, 404), (r.status_code, body)


def test_purge_parts_without_body_returns_json(lib_env):
    """无 body = 清理全部半成品，且必须回 JSON 回执。"""
    r = _client().post("/api/inbox/purge-parts")

    body = r.get_json()
    assert body is not None and r.status_code == 200, (r.status_code, body)
    assert body["ok"] is True and body["removed"] == 0, body


def test_confirm_all_leaves_confirmed_items_alone(lib_env):
    """已入库（confirmed）的项不该被一键入库再处理一次。

    `state != "pending" or not isfile` 的 or 写成 and，已确认项会漏过筛子被再搬一遍
    （产生 `(2)` 副本或直接失败）。
    """
    p = _drop("[社团甲] 已确认.zip", proposal=_prop(new_name="[社团甲] 已确认.zip"))
    client = _client()
    iid = client.get("/api/inbox/list").get_json()["items"][0]["id"]
    app.meta.inbox_set_state(iid, "confirmed")

    body = client.post("/api/inbox/confirm-all", json={}).get_json()

    assert body["confirmed"] == 0, body
    assert os.path.exists(p), "已确认的项又被搬了一次"
